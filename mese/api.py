"""Loopback HTTP surface. Data paths and renderer never cross the event loop."""

import asyncio
import contextlib
import json
import logging
import re
import tempfile
from pathlib import Path

from aiohttp import web

from . import __version__
from .camera import VIEWS, Camera
from .capture.store import encoded
from .commands import command
from .controls.router import Conflict
from .runtime import Runtime

HERE = Path(__file__).parent
VERSION = "/api/v1"
RT = web.AppKey("runtime", Runtime)
CAM = web.AppKey("camera", Camera)
LOG = logging.getLogger("mese.api")


def response(value, status=200):
    return web.Response(
        body=encoded(value),
        content_type="application/json",
        status=status,
        headers={"Cache-Control": "no-store"},
    )


@web.middleware
async def boundary(request, handler):
    host = request.headers.get("Host", "")
    if not re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]+)?", host, re.I):
        return response({"error": "仅支持本机地址"}, 403)
    origin = request.headers.get("Origin")
    if origin and origin != "http://" + host:
        return response({"error": "仅允许同源请求"}, 403)
    try:
        if request.method == "POST" and request.content_type != "application/json":
            return response({"error": "请求须使用 application/json"}, 415)
        resp = await handler(request)
        if not resp.prepared:
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Referrer-Policy"] = "no-referrer"
            resp.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' blob: data:; connect-src 'self' ws://"
                + host
                + "; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
            )
        return resp
    except web.HTTPException:
        raise
    except Conflict as exc:
        return response({"error": str(exc)}, 409)
    except FileNotFoundError:
        return response({"error": "没有这条记录"}, 404)
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, IndexError) as exc:
        return response({"error": str(exc)[:240] or "请检查参数"}, 400)
    except Exception:
        LOG.exception("request failed")
        return response({"error": "服务请求失败，详情见本机日志"}, 500)


def no_constant(_):
    raise ValueError("JSON 不接受非有限数字")


async def mutate(req):
    rt = req.app[RT]
    data = json.loads(await req.read(), parse_constant=no_constant)
    if not isinstance(data, dict):
        raise ValueError("需要 JSON 对象")
    action = req.match_info["endpoint"]
    with rt.lock:
        if action == "act":
            result = {"accepted": rt.submit(data)}
        elif action == "sensors":
            result = {"id": rt.sensors.push(data)}
        else:
            result = command(rt, data)
        return response({**result, "observation": rt.ref()})


async def overview(req):
    rt = req.app[RT]
    with rt.lock:
        return response(
            {
                "name": "MESE",
                "version": __version__,
                "run": rt.run,
                "api": VERSION,
                "seq": rt.seq,
                "paused": rt.paused,
                "error": rt.error,
            }
        )


async def status(req):
    rt = req.app[RT]
    with rt.lock:
        kind = req.match_info["what"]
        if kind == "profile":
            return response(rt.hardware.export_profile())
        if kind == "events":
            after = int(req.query.get("after", "0"))
            return response(
                {
                    "events": [r for r in rt.router.log if r["id"] > after],
                    "latest": rt.router.event_id,
                }
            )
        if kind == "spec":
            return response(rt.config())
        if kind == "state":
            return response(rt.state())
        frame = rt.frame
        ref = {k: frame[k] for k in ("run", "epoch", "seq")}
        payload = {"observation": ref, "frame": frame, "paused": rt.paused}
    view = req.query.get("view")
    if view is not None:
        payload["image"] = await observe_image(req, frame, view)
    return response(payload)


async def observe_image(req, frame, view, png=False):
    if view not in VIEWS:
        raise ValueError("相机支持 body / wrist / hand / side")
    camera = req.app[CAM]
    method = camera.render if png else camera.pair
    return await asyncio.get_running_loop().run_in_executor(
        camera.pool, method, frame, view, req.query.get("depth") == "1"
    )


async def camera_image(req):
    rt = req.app[RT]
    if "episode" in req.query:
        rows = await asyncio.to_thread(
            rt.archive.window, req.query["episode"], int(req.query.get("i", 0))
        )
        if not rows:
            raise FileNotFoundError()
        frame = rows[0]
    else:
        with rt.lock:
            frame = rt.frame
    result = await observe_image(req, frame, req.query.get("view", "hand"), True)
    return web.Response(
        body=result,
        content_type="image/png",
        headers={"Cache-Control": "no-store", "X-MESE-Seq": str(frame["seq"])},
    )


async def stream(req):
    rt = req.app[RT]
    ws = web.WebSocketResponse(max_msg_size=4096, heartbeat=20, compress=False)
    await ws.prepare(req)

    async def watch():
        async for message in ws:
            if message.type == web.WSMsgType.ERROR:
                break

    reader = asyncio.create_task(watch())
    revision, since, wire = None, 0, 0
    try:
        while not ws.closed and not reader.done():
            started = asyncio.get_running_loop().time()
            with rt.lock:
                state = rt.state(revision, since)
                state["deviceRows"] = rt.hardware.raw_since(wire)
                wire = state["hardware"]["wireId"]
            revision, since = state["revision"], state["frame"]["seq"]
            await asyncio.wait_for(ws.send_str(encoded(state).decode()), timeout=3)
            await asyncio.sleep(max(0.001, 1 / 35 - asyncio.get_running_loop().time() + started))
    except (ConnectionResetError, TimeoutError, ConnectionError):
        pass
    finally:
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reader
        await ws.close()
    return ws


async def episodes(req):
    runtime = req.app[RT]
    archive = runtime.archive
    name = req.match_info.get("name")
    with runtime.lock:
        runtime._check_writer()
        current = runtime.recorder.id if runtime.recorder else ""
    if not name:
        return response(await asyncio.to_thread(archive.listing, current))
    if name == current:
        raise Conflict("记录写入中")
    mode = req.match_info.get("mode")
    if mode == "frames":
        values = [int(req.query.get(k, v)) for k, v in (("from", 0), ("count", 1), ("stride", 1))]
        return response(await asyncio.to_thread(archive.window, name, *values))
    if mode != "download":
        return response(await asyncio.to_thread(archive.manifest, name))
    with tempfile.TemporaryDirectory(prefix="mese-export-") as directory:
        path = Path(directory) / "episode.zip"
        await asyncio.to_thread(archive.export, name, path)
        resp = web.StreamResponse(
            headers={
                "Content-Type": "application/zip",
                "Content-Length": str(path.stat().st_size),
                "Content-Disposition": f'attachment; filename="MESE-{name}.zip"',
            }
        )
        await resp.prepare(req)
        with path.open("rb") as f:
            while chunk := f.read(128 * 1024):
                await resp.write(chunk)
        await resp.write_eof()
        return resp


async def resources(app):
    app[RT].start()
    try:
        yield
    finally:
        app[RT].close()
        app[CAM].close()


def make_app(data, discover=True):
    app = web.Application(client_max_size=384 * 1024, middlewares=[boundary])
    app[RT], app[CAM] = Runtime(data, discover, standby=True), Camera()
    app.cleanup_ctx.append(resources)
    routes = app.router
    routes.add_get(VERSION + "/health", overview)
    routes.add_get(VERSION + "/{what:observe|state|events|spec|profile}", status)
    routes.add_get(VERSION + "/camera.png", camera_image)
    routes.add_post(VERSION + "/{endpoint:act|command|sensors}", mutate)
    routes.add_get(VERSION + "/stream", stream)
    routes.add_get(VERSION + "/episodes", episodes)
    routes.add_get(VERSION + "/episodes/{name}", episodes)
    routes.add_get(VERSION + "/episodes/{name}/{mode:frames|download}", episodes)

    async def page(_):
        return web.FileResponse(HERE / "web/index.html", headers={"Cache-Control": "no-cache"})

    async def body_view(_):
        return web.FileResponse(HERE / "body/view.js", headers={"Content-Type": "text/javascript"})

    async def cover(_):
        return web.FileResponse(HERE.parent / "docs/assets/mese-cover.png")

    routes.add_get("/", page)
    routes.add_get("/ui/cover.png", cover)
    routes.add_get("/body/view.js", body_view)
    routes.add_static("/body/assets", HERE / "body/assets")
    routes.add_static("/model", HERE / "hand/model")
    routes.add_static("/vendor", HERE / "hand/web/vendor")
    routes.add_static("/ui", HERE / "web")
    return app
