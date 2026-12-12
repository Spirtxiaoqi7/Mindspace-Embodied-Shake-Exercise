"""Build the three full-body contact figures used in the project introduction.

Run with python -m tools.build_contact. No running workbench or physical device is used.
The same MuJoCo kinematic tree supplies both windows of each figure.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from mese.body import BodyWorld

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets"
PITCH = "right_shoulder_pitch_joint"


def experiment():
    body = BodyWorld()
    body.fixture(True)
    spec = body.spec()
    index = next(i for i, j in enumerate(spec["joints"]) if j["name"] == PITCH)
    frames, measurements = [], []
    for key, target in [("near", -0.2), ("touch", -0.27), ("release", -0.2)]:
        body.apply({PITCH: target})
        body.step(0.6, [0.0] * 6)
        snapshot = body.snapshot()
        frames.append(snapshot)
        post = [c for c in snapshot["contacts"] if "fixture" in (c["a"], c["b"])]
        measurements.append(
            dict(
                key=key,
                time=snapshot["time"],
                target=target,
                actual=snapshot["q"][index],
                fixture=snapshot["fixture"],
                contacts=post,
            )
        )
    assert [len(row["contacts"]) for row in measurements] == [0, 2, 0]
    assert {v["b"] if v["a"] == "fixture" else v["a"] for v in measurements[1]["contacts"]} == {
        "rh_index_distal",
        "rh_middle_distal",
    }
    return dict(spec=spec, frames=frames), measurements


def provide(route):
    # All requests are fulfilled from this checkout, without opening a listening port.
    path = urlparse(route.request.url).path
    if path == "/":
        return route.fulfill(content_type="text/html", body="<html lang='en'></html>")
    assets = {
        "/three.js": ROOT / "mese/hand/web/vendor/three.module.js",
        "/figure.js": ROOT / "tools/render_contact.mjs",
        "/body/view.js": ROOT / "mese/body/view.js",
    }
    file = assets.get(path)
    if not file:
        prefix, _, name = path.lstrip("/").rpartition("/")
        if (
            prefix not in ("model", "body/assets")
            or Path(name).name != name
            or not name.endswith((".mesh", ".json"))
        ):
            return route.abort()
        file = ROOT / "mese" / ("hand/model" if prefix == "model" else prefix) / name
    route.fulfill(
        path=file,
        content_type="text/javascript"
        if file.suffix in (".mjs", ".js")
        else "application/octet-stream",
    )


def main():
    job, table = experiment()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge" if os.name == "nt" else None,
            headless=True,
            args=["--enable-unsafe-swiftshader"],
        )
        try:
            page = browser.new_page()
            page.route("**/*", provide)
            page.goto("https://mese.test/")
            images = page.evaluate("async data => (await import('/figure.js')).render(data)", job)
        finally:
            browser.close()
    for entry, src in zip(table, images, strict=True):
        image = base64.b64decode(src.split(",", 1)[1])
        assert image.startswith(b"\x89PNG") and len(image) > 40000
        (OUT / f"body-{entry['key']}.png").write_bytes(image)
    (OUT / "body-contact.json").write_text(
        json.dumps(table, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        "G1 shoulder perturbation and return | fixture contact pairs",
        [len(t["contacts"]) for t in table],
    )


if __name__ == "__main__":
    main()
