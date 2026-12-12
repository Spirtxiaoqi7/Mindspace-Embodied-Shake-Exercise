"""Start with python -m mese or launch the desktop bundle."""

import argparse
import asyncio
import json
import logging
import mimetypes
import os
import signal
from pathlib import Path

from aiohttp import web

from .api import RT, make_app


def options():
    p = argparse.ArgumentParser(description="MESE Research")
    p.add_argument("--port", type=int, default=8848, help="0 chooses a free loopback port")
    p.add_argument(
        "--data",
        type=Path,
        default=Path(os.getenv("LOCALAPPDATA", Path.home())) / "Mindspace" / "MESE" / "data",
    )
    p.add_argument("--no-probe", action="store_true", help="start without serial detection")
    p.add_argument("--ready", type=Path, help=argparse.SUPPRESS)
    p.add_argument("--lifetime", type=Path, help=argparse.SUPPRESS)
    p.add_argument("--parent", type=int, help=argparse.SUPPRESS)
    return p.parse_args()


async def serve(args):
    mimetypes.init()
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    mimetypes.add_type("application/json", ".json")
    args.data.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=args.data / "mese.log",
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )
    app = make_app(args.data, not args.no_probe)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=2)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", args.port)
        await site.start()
        url = f"http://127.0.0.1:{runner.addresses[0][1]}/"
        if args.ready:
            tmp = args.ready.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"url": url, "run": app[RT].run, "pid": os.getpid()}), encoding="utf-8"
            )
            tmp.replace(args.ready)
        print(f"MESE Research  {url}", flush=True)
        end = asyncio.Event()
        if os.name != "nt":
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, end.set)
        while not end.is_set():
            if args.lifetime and not args.lifetime.exists():
                break
            if args.parent and os.getppid() != args.parent:
                break
            await asyncio.sleep(0.2)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(serve(options()))
    except KeyboardInterrupt:
        pass
    except Exception:
        logging.exception("Could not start MESE")
        raise
