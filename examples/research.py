"""Run with python -m examples.research --help. All actions target the simulator."""

from __future__ import annotations

import argparse
import json
import logging
import struct
import zlib
from collections.abc import Callable, Iterator
from time import monotonic

from .client import DEFAULT_URL, APIError, Client, Observation


def _center_pixel(png: bytes, *, depth: bool):
    """Read one pixel of MESE's filter-0 RGB8/gray16 PNG. Not a general PNG decoder."""
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Expected a PNG")
    width, height, bits, mode = struct.unpack_from(">IIBB", png, 16)
    if (bits, mode) != ((16, 0) if depth else (8, 2)):
        raise ValueError("Expected MESE RGB8 or depth16")
    offset, blocks = 8, []
    while offset + 12 <= len(png):
        size, kind = struct.unpack_from(">I4s", png, offset)
        if kind == b"IDAT":
            blocks.append(png[offset + 8 : offset + 8 + size])
        offset += size + 12
    raw = zlib.decompress(b"".join(blocks))
    pixel_size = 2 if depth else 3
    row_size = 1 + width * pixel_size
    row = height // 2 * row_size
    if len(raw) != row_size * height or raw[row] != 0:
        raise ValueError("Expected unfiltered MESE PNG rows")
    pos = row + 1 + width // 2 * pixel_size
    return struct.unpack_from(">H" if depth else ">BBB", raw, pos)


def demo_policy(instruction: str, obs: Observation) -> dict:
    """A transparent input/output check. No learned weights or grasp-performance claim."""
    image = obs.image
    if image is None or image.depth_mm_png is None:
        raise ValueError("The example callback requires RGB-D")
    rgb = _center_pixel(image.rgb_png, depth=False)
    (depth_mm,) = _center_pixel(image.depth_mm_png, depth=True)
    if instruction == "open":
        return {"hand": [0.0] * 6}
    if instruction != "pinch-if-near":
        raise ValueError("Expected open or pinch-if-near")
    # This illustrative threshold only tests the data path. A nearby surface
    # can be the hand itself, the tabletop or an object.
    if max(rgb) > 10 and 0 < depth_mm < 500:
        return {"hand": [0.42, 0.62, 0.48, 0.12, 0.09, 0.09]}
    return {"hand": [0.0] * 6}


def vla_steps(
    client: Client,
    policy: Callable[[str, Observation], dict],
    *,
    instruction: str,
    steps: int,
    view: str = "hand",
    ttl_ms: int = 1200,
) -> Iterator[tuple[Observation, dict, Observation]]:
    """One current RGB-D observation per callback. The next frame becomes the next input."""
    if steps < 1:
        raise ValueError("steps must be positive")
    # The server stamps the physics snapshot *before* rendering. On software
    # OpenGL the first shader compilation can consume the whole observation
    # lifetime. Discard that read before inference, without retrying any write.
    for attempt in range(2):
        started = monotonic()
        obs = client.observe(view, depth=True)
        age = monotonic() - started
        if age < 2.0:
            break
        if attempt:
            raise TimeoutError(f"RGB-D capture took {age:.3f}s twice in a row. No action sent.")
        logging.getLogger(__name__).warning(
            "Discarding cold RGB-D observation captured in %.3fs. Reading a fresh frame.", age
        )
    for _ in range(steps):
        action = policy(instruction, obs)
        event = client.act("vla", obs, {"action": action}, ttl_ms=ttl_ms)
        after = client.feedback(event, view, depth=True)
        yield obs, event, after
        obs = after


def wam(client: Client):
    """Persistence baseline. Predict the same measured object height 200 ms later."""
    obs = client.observe()
    event = client.act(
        "wam",
        obs,
        {
            "action": {"lift": 0.10},
            "prediction": {"heightMm": obs.frame["world"]["height"], "afterMs": 200},
        },
        ttl_ms=500,
    )
    return client.prediction(event)


def llm(client: Client, intent="point", strength=None):
    """Submit a structured intent supplied by an external parser or model."""
    payload = {"intent": intent}
    if strength is not None:
        payload["strength"] = strength
    event = client.act("llm", client.observe(), payload, ttl_ms=500)
    after = client.feedback(event)
    return {"accepted": event, "feedback": after.ref}


def agent(client: Client):
    """Demonstrate an outbox event. The server has no infrared or Wi-Fi driver."""
    payload = {
        "task": "Label a simulated observation",
        "output": {"transport": "infrared", "device": "virtual.sensor", "event": "mark"},
    }
    event = client.act("agent", client.observe(), payload)
    return {"id": event["id"], "task": event["task"], "outbox": event["output"]}


def _show(value):
    print(json.dumps(value, ensure_ascii=False, allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    endpoint = parser.add_mutually_exclusive_group()
    endpoint.add_argument("--url", default=DEFAULT_URL)
    endpoint.add_argument("--desktop", action="store_true", help="Use the running Windows EXE")
    parser.add_argument("--client", default="research-cli")
    commands = parser.add_subparsers(dest="example", required=True)
    commands.add_parser("discover", help="Read live capabilities")
    commands.add_parser("manual", help="Explicitly switch the simulated glove to manual mode")
    commands.add_parser("episodes", help="List completed captures")
    v = commands.add_parser("vla", help="Run the RGB-D callback example")
    v.add_argument("--steps", type=int, default=3)
    v.add_argument("--instruction", choices=["open", "pinch-if-near"], default="pinch-if-near")
    commands.add_parser("wam", help="Score one delayed height prediction")
    language = commands.add_parser("llm", help="Submit one structured intent")
    language.add_argument(
        "--intent", choices=["point", "close", "open", "home", "pinch"], default="point"
    )
    language.add_argument("--strength", type=float)
    commands.add_parser("agent", help="Log an example virtual output event")
    args = parser.parse_args()
    try:
        client = (
            Client.desktop(client=args.client)
            if args.desktop
            else Client(args.url, client=args.client)
        )
        if args.example == "discover":
            spec = client.discover()
            _show(
                {
                    "server": client.health(),
                    "hz": spec["hz"],
                    "axes": spec["axes"],
                    "joints": len(spec["body"]["joints"]),
                    "adapters": list(spec["examples"]),
                }
            )
        elif args.example == "manual":
            _show(client.command("mode", mode="manual"))
        elif args.example == "episodes":
            _show(client.episodes())
        elif args.example == "vla":
            for obs, event, after in vla_steps(
                client,
                demo_policy,
                instruction=args.instruction,
                steps=args.steps,
                ttl_ms=500,
            ):
                _show(
                    {
                        "observationSeq": obs.ref["seq"],
                        "actionId": event["id"],
                        "acceptedAtSeq": event["seq"],
                        "feedbackSeq": after.ref["seq"],
                        "target": after.frame["target"],
                        "measured": after.frame["world"]["measured"],
                    }
                )
        elif args.example == "wam":
            _show(wam(client))
        elif args.example == "llm":
            _show(llm(client, args.intent, args.strength))
        elif args.example == "agent":
            _show(agent(client))
    except (APIError, OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
