"""Small synchronous client for the loopback MESE v1 API. Python 3.11+, no packages."""

from __future__ import annotations

import base64
import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

DEFAULT_URL = "http://127.0.0.1:8848"


class APIError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"HTTP {status} · {message}")
        self.status = status


class Conflict(APIError):
    """Stale input, paused scene or competing controller. Never blindly replay a write."""


@dataclass(frozen=True)
class Image:
    """PNG file bytes plus calibration metadata. Depth stores uint16 millimetres."""

    rgb_png: bytes
    depth_mm_png: bytes | None
    metadata: dict

    @classmethod
    def from_wire(cls, value):
        metadata = {k: v for k, v in value.items() if k not in ("rgbPng", "depthMmPng")}
        depth = value.get("depthMmPng")
        return cls(
            base64.b64decode(value["rgbPng"], validate=True),
            base64.b64decode(depth, validate=True) if depth else None,
            metadata,
        )


@dataclass(frozen=True)
class Observation:
    ref: dict
    frame: dict
    paused: bool
    image: Image | None


class Client:
    """One external controller. Network calls are explicit and writes never auto-retry."""

    def __init__(self, url=DEFAULT_URL, *, client="python-example", timeout=10.0):
        parts = urlsplit(url)
        if (
            parts.scheme != "http"
            or parts.hostname not in ("127.0.0.1", "localhost")
            or parts.username is not None
            or parts.password is not None
            or parts.path.rstrip("/") not in ("", "/api/v1")
            or parts.query
            or parts.fragment
        ):
            raise ValueError("Expected the MESE loopback address, e.g. http://127.0.0.1:8848")
        self.base = f"http://{parts.netloc}/api/v1"
        self.client = client
        self.timeout = timeout
        self._opener = build_opener(ProxyHandler({}))

    @classmethod
    def desktop(cls, *, ready=None, **options):
        """Locate a running Windows desktop session, including its dynamic port."""
        if ready is None:
            local = os.environ.get("LOCALAPPDATA")
            if not local:
                raise OSError("LOCALAPPDATA is unset. Pass a ready file or use Client(url).")
            ready = Path(local) / "Mindspace" / "MESE" / "run" / "ready.json"
        session = json.loads(Path(ready).read_text(encoding="utf-8"))
        api = cls(session["url"], **options)
        if api.health()["run"] != session["run"]:
            raise Conflict(409, "Desktop session changed. Reconnect before using it.")
        return api

    def _open(self, path, *, query=None, data=None):
        url = self.base + path
        if query:
            url += "?" + urlencode(query)
        body = json.dumps(data, allow_nan=False).encode() if data is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        try:
            return self._opener.open(Request(url, data=body, headers=headers), timeout=self.timeout)
        except HTTPError as exc:
            with exc:
                try:
                    message = json.load(exc)["error"]
                except (ValueError, KeyError, TypeError):
                    message = exc.reason
            error = Conflict if exc.code == 409 else APIError
            raise error(exc.code, message) from exc

    def _json(self, path, **kwargs):
        with self._open(path, **kwargs) as result:
            return json.load(result)

    def health(self):
        return self._json("/health")

    def discover(self):
        """Query the running server for axis order, joint ranges, examples and assets."""
        return self._json("/spec")

    def state(self):
        return self._json("/state")

    def observe(self, view=None, *, depth=False) -> Observation:
        if depth and not view:
            raise ValueError("Choose a camera view for depth")
        params = {"view": view, "depth": int(depth)} if view else None
        data = self._json("/observe", query=params)
        ref, frame = data["observation"], data["frame"]
        if any(ref[k] != frame[k] for k in ("run", "epoch", "seq")):
            raise Conflict(409, "Observation and simulator frame differ")
        image = Image.from_wire(data["image"]) if "image" in data else None
        return Observation(ref, frame, data["paused"], image)

    def act(self, adapter: str, observation: Observation, payload: dict, *, ttl_ms=1200):
        """Submit one action tied to one observation. Return the accepted event."""
        packet = {
            "adapter": adapter,
            "client": self.client,
            "observation": observation.ref,
            "payload": payload,
            "ttlMs": ttl_ms,
        }
        return self._json("/act", data=packet)["accepted"]

    def feedback(self, event, view=None, *, depth=False, timeout=2.0) -> Observation:
        """Wait for a later frame that still attributes the command to this event."""
        deadline = time.monotonic() + timeout
        while True:
            obs = self.observe(view, depth=depth)
            if any(obs.ref[k] != event["observation"][k] for k in ("run", "epoch")):
                raise Conflict(409, "Scene changed after acceptance")
            if obs.ref["seq"] > event["seq"]:
                for key in event["action"]:
                    lease = obs.frame["leases"].get(key)
                    if not lease or lease["event"] != event["id"]:
                        raise Conflict(409, f"Lost {key} control before feedback")
                return obs
            if obs.paused or time.monotonic() >= deadline:
                raise TimeoutError("No subsequent simulation frame")
            time.sleep(0.005)

    def events(self, after=0):
        return self._json("/events", query={"after": after})

    def prediction(self, event, *, timeout=6.0):
        """Correlate one WAM prediction with its delayed evaluation or cancellation."""
        if "prediction" not in event:
            raise ValueError("Expected a WAM event")
        deadline = time.monotonic() + timeout
        cursor = event["id"]
        while time.monotonic() < deadline:
            page = self.events(cursor)
            rows = page["events"]
            if page["latest"] < cursor or (rows and rows[0]["id"] != cursor + 1):
                raise Conflict(409, "Event history interrupted")
            for row in rows:
                if row.get("actionId") == event["id"]:
                    if row["kind"] == "prediction_cancelled":
                        raise Conflict(409, "Prediction cancelled by scene change")
                    if row["kind"] == "prediction":
                        if self.health()["run"] != event["observation"]["run"]:
                            raise Conflict(409, "Server changed while awaiting WAM feedback")
                        return row
            cursor = page["latest"]
            time.sleep(0.01)
        raise TimeoutError("No WAM result before timeout")

    def command(self, op, **fields):
        """Explicit workbench operation, e.g. command('record', mode='start', task='test')."""
        return self._json("/command", data={"op": op, **fields})

    def sensors(self, kind, device, value, *, t_us, frame="sensor"):
        """Send an already-enabled observation stream. Supply source microseconds."""
        sample = {"kind": kind, "device": device, "value": value, "tUs": t_us, "frame": frame}
        return self._json("/sensors", data=sample)

    def episodes(self):
        return self._json("/episodes")

    @staticmethod
    def _path(episode):
        return "/episodes/" + quote(episode, safe="")

    def episode(self, episode):
        return self._json(self._path(episode))

    def frames(self, episode, *, start=0, count=1, stride=1):
        params = {"from": start, "count": count, "stride": stride}
        return self._json(self._path(episode) + "/frames", query=params)

    def camera_png(self, episode, i, *, view="hand", depth=False):
        """Re-render a committed frame. Return its original sequence number and PNG bytes."""
        params = {"episode": episode, "i": i, "view": view, "depth": int(depth)}
        with self._open("/camera.png", query=params) as result:
            return int(result.headers["X-MESE-Seq"]), result.read()

    def download(self, episode, destination):
        """Stream a ZIP to a new file, avoiding a full-episode allocation."""
        path = Path(destination)
        with self._open(self._path(episode) + "/download") as source, path.open("xb") as target:
            shutil.copyfileobj(source, target, length=128 * 1024)
            expected = source.headers.get("Content-Length")
            if expected is not None and target.tell() != int(expected):
                raise OSError("Incomplete archive download")
        return path
