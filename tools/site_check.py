"""Verify the public research page, including playback in a real browser."""

from __future__ import annotations

import argparse
import contextlib
import functools
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from movie import POINTER, Screen
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


@contextlib.contextmanager
def serve():
    handler = functools.partial(QuietHandler, directory=str(DOCS))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join(3)


def check(browser, url, out, record):
    context = browser.new_context(viewport={"width": 1440, "height": 920}, locale="zh-CN")
    page = context.new_page()
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    page.goto(url, wait_until="load", timeout=60000)
    page.wait_for_function("() => !document.querySelector('#play').disabled")
    page.wait_for_function(
        "() => document.querySelector('video').readyState>=2 && !document.querySelector('video').seeking"
    )
    page.evaluate(POINTER)
    screen = Screen(page, out / "site.mp4", every=1) if record else None
    log = []
    delay = page.wait_for_timeout

    def click(selector, after=260):
        target = page.locator(selector)
        target.scroll_into_view_if_needed()
        box = target.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=12)
        target.click()
        log.append(selector)
        delay(after)

    def shot(name):
        page.screenshot(path=out / f"{name}.png")

    def current():
        return int(page.locator("#seek").input_value())

    def match(i):
        assert current() == i
        page.wait_for_function("() => !document.querySelector('video').seeking")
        snap = page.evaluate("""() => ({t:document.querySelector('video').currentTime,
        data:['prox','dist','aim','joint'].map(k=>document.getElementById(k).textContent)})""")
        assert abs(snap["t"] - i / 200) < 0.006, snap
        values = json.loads((DOCS / "assets/trace.json").read_text())["samples"][i]
        assert list(map(int, snap["data"][:2])) == values[1:3]
        assert all(
            abs(float(a[:-1]) - 100 * b) <= 0.051
            for a, b in zip(snap["data"][2:], values[3:5], strict=True)
        )

    try:
        delay(450)
        shot("cover")
        assert page.locator("img.cover").evaluate("(el)=>el.naturalWidth>1200")
        assert page.locator("main a[href$='.exe']").count() == 1
        assert page.locator("main a[href$='.mp4']").count() == 1
        assert page.locator("main a[href$='.zip']").count() == 2
        assert page.locator("video").evaluate("(v)=>v.paused && !v.autoplay")
        expect(page.locator("h1")).to_have_text("能思考，能接触，能行动。")
        match(760)
        click("nav a[href='#body']", 930)
        page.wait_for_selector("#bodySelect[data-ready=true]")
        measurements = json.loads((DOCS / "assets/body-contact.json").read_text())
        for row in measurements:
            key = row["key"]
            click(f'[data-pose="{key}"]', 500)
            expect(page.locator(f'[data-pose="{key}"]')).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#pairsQ")).to_have_text(str(len(row["contacts"])))
            expect(page.locator("#actualQ")).to_have_text(
                f"{row['actual']:.3f} rad".replace("-", "−")
            )
            expect(page.locator("#targetQ")).to_have_text(
                f"{row['target']:.3f} rad".replace("-", "−")
            )
            page.wait_for_function(
                "(key)=>{const f=document.querySelector('#bodyFigure');return f.complete && f.naturalWidth===1600 && f.src.endsWith('body-'+key+'.png')}",
                arg=key,
            )
            if key == "touch":
                shot("body")
        click("nav a[href='#hand']", 950)
        page.locator("#openHand img").evaluate("i=>i.decode()")
        shot("instrument")
        click("#openHand", 220)
        page.wait_for_selector("body[data-ready=true]", timeout=24000)
        page.evaluate(POINTER)
        delay(530)
        shot("assembly")
        assert page.locator("[data-part]").count() == 50
        for direction in ["top", "side", "bottom", "iso"]:
            click('[data-view="' + direction + '"]', 390)
            expect(page.locator('[data-view="' + direction + '"]')).to_have_attribute(
                "aria-pressed", "true"
            )
        click('[data-group="3"]', 320)
        click("#explode", 720)
        expect(page.locator("#count")).to_contain_text("8 件")
        click('[data-part="3-6-H"]', 370)
        expect(page.locator("#detail")).to_contain_text("P09 → C8")
        assert page.locator("#detail a").get_attribute("href").endswith("/3-6-H.stl")
        shot("index-drawing")
        click("#solo", 450)
        expect(page.locator("#solo")).to_have_text("显示同组")
        click("#solo")
        click("#hardware")
        expect(page.locator("#legend")).to_be_hidden()
        click("#hardware")
        click("#reset")
        expect(page.locator("#explode")).not_to_be_checked()
        expect(page.locator("#hardware")).to_be_checked()
        for i, count in enumerate([50, 8, 8, 8, 8, 13, 3, 2]):
            click(f'[data-group="{i}"]', 280)
            assert page.locator("[data-part]").count() == count
        click('[data-group="6"]')
        click("#explode", 740)
        shot("carrier")
        click("#reset", 320)
        chart = page.locator("#chart canvas").bounding_box()
        x = chart["x"] + chart["width"] * 0.45
        y = chart["y"] + chart["height"] * 0.51
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 92, y - 41, steps=12)
        page.mouse.up()
        page.mouse.wheel(0, -95)
        delay(320)
        click("#reset")
        click("a.back", 380)
        page.wait_for_function("() => !document.querySelector('#play').disabled", timeout=35000)
        page.evaluate(POINTER)
        match(760)
        assert page.locator("video").evaluate("v=>v.paused")
        click("nav a[href='#trace']", 950)
        shot("trace")
        for i in [307, 480, 760, 1500]:
            click(f"[data-frame='{i}']", 590)
            match(i)
        page.locator("#seek").focus()
        page.keyboard.press("Home")
        match(0)
        page.keyboard.press("ArrowRight")
        match(1)
        click("#play", 2750)
        assert current() > 220, current()
        click("#play")
        old = current()
        delay(300)
        assert current() == old and old < 1659
        chart = page.locator("#chart")
        bounds = chart.bounding_box()
        page.mouse.move(
            bounds["x"] + bounds["width"] * 0.71, bounds["y"] + bounds["height"] * 0.4, steps=8
        )
        page.mouse.down()
        page.mouse.move(
            bounds["x"] + bounds["width"] * 0.35, bounds["y"] + bounds["height"] * 0.5, steps=28
        )
        page.mouse.up()
        assert abs(current() - 1659 * 0.35) < 5, current()
        match(current())
        click("[data-frame='1500']")
        click("#play", 1200)
        assert current() == 1659
        expect(page.locator("#play")).to_have_attribute("aria-label", "播放")
        click("#play", 600)
        assert 0 < current() < 1000
        click("[data-frame='480']")
        click("nav a[href='#lab']", 900)
        page.locator("#screens").evaluate("(node)=>node.scrollIntoView({block:'start'})")
        delay(690)
        tabs = page.locator("#screens button")
        tabs_count = tabs.count()
        for i in range(tabs_count):
            view = tabs.nth(i).get_attribute("data-view")
            click(f"[data-view='{view}']", 470)
            page.wait_for_function(
                "(key)=>{const i=document.querySelector('#shot');return i.src.endsWith('/'+key+'.png')&&i.complete&&i.naturalWidth===1440}",
                arg=view,
            )
            assert page.locator("#screens [aria-selected=true]").count() == 1
            if i == 1:
                shot("gallery")
                click("#full")
                expect(page.locator("#zoom")).to_be_visible()
                shot("large")
                page.keyboard.press("Escape")
                expect(page.locator("#zoom")).to_be_hidden()
            if i == 5:
                click("#full")
                click("#zoom button")
                expect(page.locator("#zoom")).to_be_hidden()
        page.keyboard.press("ArrowRight")
        expect(tabs.nth(0)).to_have_attribute("aria-selected", "true")
        page.keyboard.press("ArrowLeft")
        expect(tabs.nth(tabs.count() - 1)).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Home")
        expect(tabs.nth(0)).to_have_attribute("aria-selected", "true")
        page.locator("#results").scroll_into_view_if_needed()
        delay(880)
        shot("results")
        click("nav a[href='#run']", 870)
        shot("resources")
        click("header .brand", 1250)
        assert not errors, errors
    finally:
        if screen:
            screen.stop()
    widths = [320, 360, 390, 430, 700, 780, 900, 1080, 1280, 1440, 1920]
    page.emulate_media(reduced_motion="reduce")
    for width in widths:
        page.set_viewport_size({"width": width, "height": 844})
        delay(80)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        if width in [390, 780, 1280]:
            shot(f"top-{width}")
            click("nav a[href='#body']", 140)
            click('[data-pose="touch"]', 160)
            shot(f"body-{width}")
            click("nav a[href='#hand']", 150)
            shot(f"hand-{width}")
            click("nav a[href='#trace']", 120)
            click("[data-frame='307']", 220)
            match(307)
            assert page.evaluate("""() => {
             const el = (q)=>document.querySelector(q).getBoundingClientRect()
             return el('video').top>=el('header').bottom-1 && el('.jump').bottom<=innerHeight+1
            }"""), width
            shot(f"trace-{width}")
            click("nav a[href='#lab']", 120)
            click("[data-view='wearer']", 180)
            page.locator("#shot").evaluate("(i)=>i.decode()")
            shot(f"lab-{width}")
            click("header .brand", 100)
    page.goto(url.rstrip("/") + "/hand/", wait_until="load", timeout=60000)
    page.wait_for_selector("body[data-ready=true]", timeout=24000)
    for width in widths:
        page.set_viewport_size({"width": width, "height": 844})
        delay(100)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
            "assembly",
            width,
        )
        if width in (390, 780):
            click('[data-group="3"]', 200)
            click('[data-part="3-3-C-H"]', 160)
            expect(page.locator("#detail")).to_contain_text("P08 → C7")
            shot(f"assembly-{width}")
            click("#reset")
    # Keep the PDF available when a browser cannot initialise WebGL.
    fallback = context.new_page()
    fallback.add_init_script("HTMLCanvasElement.prototype.getContext = function(){return null}")
    fallback.goto(url.rstrip("/") + "/hand/", timeout=60000)
    fallback.wait_for_selector("body[data-ready=fallback]")
    expect(fallback.locator("aside a[href='MESE-R73.pdf']")).to_be_visible()
    fallback.close()
    assert not errors, errors
    result = {
        "checks": "pass",
        "clicks": log,
        "widths": widths,
        "errors": errors,
        "keyframes": [307, 480, 760, 1500],
        "views": tabs_count,
        "modelViews": 4,
        "parts": 50,
        "bodyStates": 3,
        "webglFallback": True,
    }
    if screen:
        result.update(seconds=round(screen.duration, 2), capturedFrames=len(screen.frames))
        screen.encode()
    (out / "site.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        "verified",
        len(log),
        "clicks and",
        len(widths),
        "widths",
        result.get("seconds", ""),
        flush=True,
    )
    context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / ".work" / "site")
    parser.add_argument("--url")
    parser.add_argument("--no-record", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    if args.url and urlparse(args.url).scheme not in {"http", "https"}:
        parser.error("Pass an HTTP or HTTPS address")
    with contextlib.nullcontext(args.url) if args.url else serve() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge" if os.name == "nt" else None,
            headless=True,
            args=["--enable-unsafe-swiftshader"],
        )
        try:
            check(browser, url, args.out, not args.no_record)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
