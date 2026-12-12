"""Click through MESE using a disposable server or an isolated desktop QA session."""

import argparse
import contextlib
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from movie import POINTER, Screen
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("lab", "devices", "controls", "data")


def get(url):
    with urllib.request.urlopen(url, timeout=8) as response:
        return json.load(response)


@contextlib.contextmanager
def local_server(desktop):
    with tempfile.TemporaryDirectory(prefix="MESE-qa-") as data:
        base = Path(data)
        live = base / "live"
        live.touch()
        ready = base / ("window.json" if desktop else "ready.json")
        if desktop:
            cmd = [str(desktop.resolve()), "--qa", data, "--debug-port", "9877"]
        else:
            cmd = [
                sys.executable,
                "-m",
                "mese",
                "--port",
                "0",
                "--no-probe",
                "--data",
                data,
                "--lifetime",
                str(live),
                "--ready",
                str(ready),
            ]
        si = None
        if os.name == "nt":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
        with subprocess.Popen(cmd, cwd=ROOT, startupinfo=si) as proc:
            try:
                begin = time.monotonic()
                while not ready.is_file():
                    if proc.poll() is not None or time.monotonic() - begin > 120:
                        raise RuntimeError("launch failed")
                    time.sleep(0.15)
                info = json.loads(ready.read_bytes())
                url = info["url"]
                assert info["pid"] == proc.pid or not desktop
                assert get(url + "api/v1/state")["hardware"]["mode"] == "off"
                yield info
            finally:
                live.unlink(missing_ok=True)
                if desktop and ready.is_file() and proc.poll() is None:
                    import ctypes

                    hwnd = ctypes.c_void_p(int(json.loads(ready.read_bytes())["hwnd"]))
                    ctypes.windll.user32.PostMessageW(hwnd, 0x10, 0, 0)
                try:
                    code = proc.wait(timeout=18)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait()
                    raise
                if code:
                    raise RuntimeError(f"server exited with {code}")


class Walk:
    def __init__(self, page, out, record=True):
        self.p, self.out = page, out
        self.journal = []
        self.errors = []
        self.checks = []
        self.screen = None
        self.p.set_default_timeout(7700)
        self.p.on("pageerror", lambda e: self.errors.append(str(e)))
        self.p.on(
            "response",
            lambda r: (
                self.errors.append([r.status, r.url.split("/api/")[-1]])
                if r.status >= 400
                else None
            ),
        )
        self.p.wait_for_selector("#link.online")
        expect(page.locator("#loading")).to_be_hidden(timeout=25000)
        self.p.wait_for_timeout(350)
        self.base = self.p.url + "api/v1/"
        self.start = time.perf_counter()
        if record:
            self.p.evaluate(POINTER)
            self.screen = Screen(page, out / "interaction.mp4")
            self.start = self.screen.start

    def mark(self, action):
        row = {"s": round(time.perf_counter() - self.start, 3), "action": action}
        self.journal.append(row)
        print(row["s"], action, flush=True)

    def verify(self, what, test):
        if not test:
            raise AssertionError(what)
        self.checks.append(what)

    def state(self):
        return get(self.base + "state")

    def wait(self, ms=175):
        self.p.wait_for_timeout(ms)

    def expect(self, fn):
        end = time.perf_counter() + 15
        while time.perf_counter() < end:
            if self.p.evaluate(fn):
                return
            self.wait(85)
        raise AssertionError("timed out: " + fn)

    def move(self, loc):
        loc.scroll_into_view_if_needed()
        box = loc.bounding_box()
        if box:
            self.p.mouse.move(
                box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5, steps=4
            )

    def click(self, key, ms=180):
        if key in PAGES:
            sel = f"nav [data-tab={key}]"
        elif key in ("hand", "wearer", "body"):
            sel = f"[data-view={key}]"
        elif key[0] in "#.[":
            sel = key
        else:
            sel = f"[data-do={key}]"
        node = self.p.locator(sel).first
        self.move(node)
        self.mark(key)
        node.click()
        self.wait(ms)
        if key in PAGES:
            expect(self.p.locator("#" + key)).to_be_visible()

    def select(self, key, value, ms=240):
        node = self.p.locator(key)
        self.move(node)
        self.mark(key + "=" + str(value))
        node.select_option(str(value))
        self.wait(ms)

    def set(self, key, value):
        self.mark("edit " + key)
        field = self.p.locator(key).first
        self.move(field)
        field.fill(str(value))
        field.press("Tab")
        self.wait(230)

    def slide(self, key, fraction):
        loc = self.p.locator(key).first
        self.move(loc)
        rect = loc.bounding_box()
        self.mark(f"range {key} {fraction:.3f}")
        self.p.mouse.down()
        self.p.mouse.move(
            rect["x"] + rect["width"] * fraction, rect["y"] + rect["height"] / 2, steps=6
        )
        self.p.mouse.up()
        self.wait(280)

    def shot(self, key):
        self.mark("evidence " + key)
        self.p.screenshot(path=self.out / (key + ".png"))

    def collect(self, selector, filename):
        with self.p.expect_download(timeout=18000) as found:
            self.click(selector)
        path = self.out / filename
        found.value.save_as(path)
        self.verify("download " + filename, path.stat().st_size > 100)
        return path

    def body(self):
        self.shot("whole")
        self.click("about")
        self.expect("document.querySelector('#modal img')?.naturalWidth>900")
        self.shot("identity")
        if self.p.locator("#installShortcut").count():
            self.click("installShortcut")
            expect(self.p.locator("#installShortcut")).to_have_text("已添加到桌面", timeout=14000)
            self.verify("desktop shortcut created in isolated profile", True)
        self.click("#modal .dialogFoot [data-do=dismiss]")
        self.click("help")
        self.p.keyboard.press("Escape")
        self.click("diagnostics")
        self.click("#modal .dialogHead button")
        self.verify(
            "desktop starts still",
            self.state()["paused"] and self.state()["frame"]["mode"] == "manual",
        )
        f = self.state()["frame"]
        self.click("advance")
        self.verify("step", self.state()["frame"]["seq"] == f["seq"] + 1)
        self.p.keyboard.press("Space")
        self.wait(190)
        self.verify("space resumes", not self.state()["paused"])
        self.click("grid")
        self.click("grid")
        self.click("axes")
        self.click("cameraPreset", 520)
        self.click("frame", 480)
        self.click("expand", 410)
        self.p.keyboard.press("Escape")
        self.verify(
            "leave focus",
            "expanded" not in (self.p.locator("body").get_attribute("class") or "").split(),
        )
        for part in ["left_arm", "waist", "right_leg", "left_leg", "right_arm"]:
            self.click(f"[data-group='{part}']")
            self.click("[data-do='locate']", 90)
            self.slide("[data-input=joint]", 0.42)
            self.verify("controlled " + part, len(self.state()["frame"]["body"]["target"]) == 29)
        self.set("[data-change=angle]", "-12.5")
        self.verify(
            "numeric target", abs(self.state()["frame"]["body"]["target"][22] + 0.21816616) < 1e-4
        )
        self.click("home", 280)
        self.click("axes")
        self.click("postParams")
        self.slide("[data-key='height']", 0.55)
        self.click("#post")
        self.verify("fixture", self.state()["frame"]["body"]["fixture"]["enabled"])
        self.click("#post")
        self.click("postParams")
        self.click("testPost", 1350)
        s = self.state()["frame"]
        self.verify(
            "fixture touch", any("fixture" in (c["a"], c["b"]) for c in s["body"]["contacts"])
        )
        self.click("pairs")
        self.shot("post")
        self.click("pairs")
        self.click("clearPost", 630)
        self.verify("fixture cleared", not self.state()["frame"]["body"]["fixture"]["enabled"])
        self.p.keyboard.press("f")
        area = self.p.locator("#render").bounding_box()
        x, y = area["x"] + area["width"] / 2, area["y"] + area["height"] / 2
        self.p.mouse.move(x, y)
        self.p.mouse.down()
        self.p.mouse.move(x + 72, y, steps=10)
        self.p.mouse.up()
        self.p.mouse.wheel(0, -90)
        self.wait(380)
        self.p.mouse.dblclick(x + 90, y + 32)
        self.wait(520)
        self.mark("orbit / zoom / restore")
        self.collect("snapshot", "model.png")
        self.select("#trackSelect", 8)
        self.select("#timeWindow", 8)
        self.p.locator("#scope").hover()
        self.wait()
        self.select("#trackSelect", 9)
        self.select("#timeWindow", 4)

    def hand(self):
        self.click("hand")
        self.click("defaultHand")
        self.select("#simHz", 55)
        self.select("#simSpeed", 2)
        for key in ["turn", "fast", "pause"]:
            self.select("#mode", key, 150)
            self.verify(
                "choosing a demo does not play " + key, self.state()["frame"]["mode"] == "manual"
            )
            self.click("demoPlay", 350)
            self.verify("mode " + key, self.state()["frame"]["mode"] == key)
            self.click("demoPlay")
            self.verify("demo stopped " + key, self.state()["frame"]["mode"] == "manual")
        self.click("openHand")
        self.click("closeHand", 480)
        for key in ["all", "0", "1", "2", "3", "4", "5", "lift"]:
            self.slide(f"[data-input=dial][data-key='{key}']", 0.42)
        self.click("contacts")
        self.click("hulls")
        self.shot("hulls")
        self.click("hulls")
        self.click("contacts")
        self.click("defaultHand")
        for item in ["box", "ball", "can"]:
            self.click(f"[data-item={item}]")
            self.verify("object " + item, self.state()["frame"]["world"]["item"] == item)
        for case in ["rated-slew", "half-torque", "lateral-offset", "nominal"]:
            self.select("#condition", case, 400)
            self.verify("condition " + case, self.state()["frame"]["world"]["condition"] == case)
            if case == "lateral-offset":
                self.shot("offset")
        self.click("restart")
        self.select("#mode", "grasp")
        self.click("demoPlay")
        self.expect("document.querySelector('#sceneFacts').textContent.includes('已抬起')")
        self.shot("grasp")
        self.expect("document.querySelector('#sceneFacts').textContent.includes('放回')")
        self.expect("document.querySelector('#demoPlay').textContent==='播放一次'")
        self.verify(
            "demo stops after one pass",
            self.state()["paused"] and self.state()["frame"]["cycle"] == 1,
        )
        self.click("wearer")
        self.select("#trackSelect", 9)
        for port in (7, 8, 9):
            self.click(f"[data-pick-port='{port}']")
            self.verify(
                f"middle role P{port:02d}",
                self.p.locator("#trackSelect").input_value() == str(port),
            )
        self.click("showPorts")
        self.verify("roles hidden", self.p.locator("#sensorOverlay").is_hidden())
        self.click("showPorts")
        self.select("#trackSelect", 13)
        self.verify(
            "four thumb role annotations", self.p.locator("#sensorOverlay button").count() == 4
        )
        self.select("#trackSelect", 9)
        for k in range(4):
            self.slide(f"[data-input=splay][data-key='{k}']", 0.66)
        self.shot("wearer")
        self.click("goSignals")

    def devices(self):
        self.click("devices")
        self.click("resetInputs")
        for p in [1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, 15, 16, 9]:
            self.click(f"[data-port='{p}']", 55)
        self.verify("all ports selectable", self.p.locator(".channel").count() == 16)
        self.slide("[data-input=fixedAdc]", 0.3)
        self.set("#adcValue", 1234)
        self.verify("one ADC fixed", self.state()["frame"]["simAdc"][8] == 1234)
        self.click("#lockAdc")
        self.click("curve")
        self.set("#curve-span", 320)
        self.set("#curve-peak", 57.5)
        self.set("#curve-fall", 70)
        self.click("setCurve")
        self.click("#setupSignal summary")
        self.slide("[data-input=noise]", 0.24)
        self.slide("[data-input=skewMs]", 0.6)
        self.select("#swapWith", "16")
        self.click("swap")
        self.verify("remap", self.state()["frame"]["input"]["mapping"][8] == 16)
        self.click("resetInputs")
        self.verify(
            "canonical map", self.state()["frame"]["input"]["mapping"] == list(range(1, 17))
        )
        self.select("#hubMode", "manual")
        self.select("#hubMode", "off")
        self.select("#hubMode", "demo")
        self.p.wait_for_selector("[data-do=declinePorts]")
        self.shot("prompt")
        self.click("declinePorts")
        self.verify("decline maintains simulation", not self.state()["hardware"]["selected"])
        self.verify(
            "raw preview before consent",
            self.p.locator("[data-do=rawADC]").get_attribute("aria-pressed") == "true"
            and int(self.p.locator("[data-port='1'] .adc").inner_text()) < 50,
        )
        self.click("mixedADC")
        self.verify(
            "sim fallback separate from ADC",
            int(self.p.locator("[data-port='1'] .adc").inner_text()) > 50,
        )
        self.click("rawADC")
        self.verify("preview is passive", not self.state()["hardware"]["selected"])
        self.click("useAvailable")
        self.wait(360)
        self.verify("3 input", len(self.state()["hardware"]["active"]) == 3)
        self.click("selectOne")
        self.verify("deselect one", 9 not in self.state()["hardware"]["selected"])
        self.click("selectOne")
        self.wait(340)
        self.shot("channels")
        self.click("mixedADC")
        self.shot("hybrid")
        self.select("#pattern", "drop", 760)
        self.verify("missing channel fallback", 8 not in self.state()["hardware"]["active"])
        self.shot("drop")
        self.select("#pattern", "middle", 1300)
        self.verify("eligible recovery", 8 in self.state()["hardware"]["active"])
        self.select("#pattern", "raw")
        self.p.wait_for_selector("[data-do=acceptPorts]")
        # A previous installation can have a valid but unusable curve. Keep
        # the prompt passive while showing why all three ports need attention.
        old_curve = get(self.base + "profile")
        old_curve["name"] = "试验设备 · 旧量程"
        old_curve["sensors"][8].update(values=[1100 + 3 * i for i in range(41)], enabled=True)
        path = self.out / "stale-test.json"
        path.write_text(json.dumps(old_curve), encoding="utf-8")
        with self.p.expect_file_chooser() as picker:
            self.click("loadProfile")
        picker.value.set_files(path)
        expect(self.p.locator("#devicePrompt")).to_contain_text("P09 超出旧曲线")
        self.verify(
            "previous profile range checked before consent",
            "P07、P08 待标定" in self.p.locator("#devicePrompt").inner_text()
            and not self.state()["hardware"]["selected"],
        )
        self.shot("old-range")
        self.click("acceptPorts")
        expect(self.p.locator("#tunePane")).to_be_visible()
        self.verify("unqualified until calibrated", not self.state()["hardware"]["active"])
        self.click("autoCal")
        self.click("calAbort")
        self.verify(
            "cancelled attempt persists",
            self.state()["hardware"]["calibration"]["stage"] == "cancelled",
        )
        if not self.state()["paused"]:
            self.click("pause")
        self.shot("setup")
        self.click("autoCal", 1720)
        self.verify(
            "exclusive while collecting",
            self.p.locator("#capture").is_disabled() and self.p.locator("#pause").is_disabled(),
        )
        self.shot("automatic")
        self.p.wait_for_selector(".tuneInfo[data-stage=saved]")
        self.wait(320)
        snapshot = self.state()
        self.verify(
            "auto exits pause and commits both",
            not snapshot["paused"]
            and snapshot["hardware"]["active"] == [8, 9]
            and snapshot["frame"]["mode"] == "manual",
        )
        self.verify("P09 fold", snapshot["hardware"]["calibration"]["rows"][1]["folded"])
        self.shot("following")
        poses = []
        for _ in range(24):
            poses.append(self.state()["frame"])
            self.wait(98)
        for what, fun, minimum in [
            ("wearer tip", lambda f: f["wearer"]["points"][12][1], 40),
            ("O6 axis", lambda f: f["target"][3], 0.6),
            ("O6 measured", lambda f: f["world"]["measured"][3], 0.25),
        ]:
            values = list(map(fun, poses))
            self.verify(
                "live movement after calibration " + what, max(values) - min(values) > minimum
            )
        self.click("nextGroup")
        self.click("manualCal", 720)
        self.click("[data-point=start]")
        self.slide("#testPose", 0.50)
        self.wait(550)
        self.click("[data-point=middle]")
        self.slide("#testPose", 1)
        self.wait(550)
        self.shot("manual")
        self.click("[data-point=end]", 580)
        self.verify("calibration", len(self.state()["hardware"]["active"]) == 3)
        self.shot("tracked")
        self.click("calClose")
        self.verify(
            "physical middle dial protected",
            self.p.locator('[data-input=dial][data-key="3"]').is_disabled(),
        )
        self.click("hand")
        self.click("demoPlay")
        self.click("demoPlay", 440)
        self.verify(
            "stop demo preserves live control",
            self.state()["frame"]["input"]["active"] == [7, 8, 9] and not self.state()["paused"],
        )
        self.click("devices")
        self.click("watchHand")
        self.click("calDevices")
        self.click("spread")
        self.click("calClose")
        self.click("devices")
        self.click("flex")
        self.click("calDevices")
        profile = self.collect("saveProfile", "profile.json")
        with self.p.expect_file_chooser() as picker:
            self.click("loadProfile")
        picker.value.set_files(profile)
        self.wait(480)
        self.click("#calibrate summary")
        self.click("useSim")
        for pattern in ["none", "partial", "all", "noisy"]:
            self.select("#pattern", pattern, 1300)
            if self.p.locator("[data-do=declinePorts]").is_visible():
                self.click("declinePorts")
        self.select("#hubMode", "off")
        self.click("trace")
        self.verify(
            "open wearer from ports",
            self.p.locator("button[data-view=wearer]").get_attribute("aria-pressed") == "true",
        )

    def controls(self):
        self.click("controls", 520)
        self.click("rules")
        self.click("#modal .dialogFoot button")
        for v in ["wrist", "body", "side", "hand"]:
            self.select("#obsView", v, 500)
        self.click("freezeImage")
        self.verify(
            "frozen picture is read only", self.p.locator("[data-do=sendAction]").is_disabled()
        )
        self.click("obsDetails")
        self.collect("exportJSON", "frame.json")
        self.click("#modal .dialogFoot .dark")
        self.click("freezeImage")
        for k in ["imu", "gps", "radar", "vision"]:
            self.click("[data-sensor=" + k + "]")
            self.click("#allow")
            self.click("sendSample")
            self.verify("sensor " + k, self.state()["inputs"][k]["sample"]["device"] == "ui-demo")
            self.click("#allow")
            self.click("#modal .dialogFoot button")
        self.click("lab")
        self.click("hand")
        self.click("openHand")
        self.click("controls")
        self.select("#ttl", 3000)
        # Isolate clipboard I/O from the host user's clipboard, but exercise
        # the same button, JSON serializer and observation reference.
        self.p.evaluate(
            """() => Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async t=>{window.qaClipboard=t}}})"""
        )
        self.click("copyCall")
        copied = self.p.evaluate("() => JSON.parse(window.qaClipboard)")
        self.verify(
            "copy action includes observation",
            copied["adapter"] == "vla" and copied["observation"]["seq"] > 0,
        )
        self.p.evaluate("() => {delete navigator.clipboard; delete window.qaClipboard}")
        self.set("#payload", "{")
        self.click("sendAction")
        self.verify(
            "invalid payload message", "JSON" in self.p.locator("#requestState").inner_text()
        )
        self.click("example")
        for adapter in ["vla", "wam", "llm", "agent"]:
            self.click("[data-adapter=" + adapter + "]")
            self.click("sendAction", 1200 if adapter == "wam" else 320)
            self.verify(
                "adapter " + adapter, "已接收" in self.p.locator("#requestState").inner_text()
            )
            self.verify(
                "adapter owner " + adapter,
                any(k["owner"].startswith(adapter + "/") for k in self.state()["leases"].values()),
            )
            if adapter == "wam":
                self.verify("prediction", self.state()["score"]["errorMm"] >= 0)
                self.shot("control")
            if adapter == "vla":
                self.click("[data-adapter=wam]")
                with self.p.expect_response(lambda r: r.url.endswith("/api/v1/act")) as rejected:
                    self.click("sendAction")
                self.verify("expected HTTP 409 on domain conflict", rejected.value.status == 409)
                self.errors.remove([409, "v1/act"])
                self.verify(
                    "collision of model owners is visible",
                    "控制" in self.p.locator("#requestState").inner_text()
                    and self.state()["leases"]["hand"]["owner"].startswith("vla/"),
                )
            self.click("release")
        self.click("events")
        self.click("#modal .dialogFoot .dark")

    def archive(self):
        self.click("data")
        self.click("refresh")
        self.click("capture")
        self.set("#task", "手部连续采集 · 本地演示")
        self.click("beginRecord", 620)
        self.click("capture", 510)
        self.p.wait_for_selector(".session")
        self.click("recordCycle")
        self.set("#task", "抓取圆罐并直立放回")
        self.click("beginRecord")
        self.expect("document.querySelector('#capture').classList.contains('recording')")
        self.expect("!document.querySelector('#capture').classList.contains('recording')")
        self.wait(320)
        self.click("data", 580)
        self.set("#filter", "圆罐")
        self.click(".session")
        self.shot("episodes")
        self.click(".previewImages button")
        self.click("prevFrame")
        self.click("nextFrame")
        self.slide("[data-input=scrub]", 0.51)
        self.select("[data-change=replaySpeed]", 2)
        self.click("playPause")
        self.wait(280)
        self.shot("playback")
        self.click("endReplay")
        self.click("data")
        self.click("playRecord")
        index = self.p.locator("[data-input=scrub]").input_value()
        self.wait(590)
        self.verify(
            "opening an episode stays still",
            self.p.locator("[data-input=scrub]").input_value() == index == "0",
        )
        self.click("playPause", 380)
        self.verify("explicit replay", self.p.locator("[data-input=scrub]").input_value() != "0")
        self.click("playPause")
        self.click("body")
        self.click("[data-group='left_arm']")
        self.verify(
            "inspect other joints during replay",
            self.p.locator("[data-input=joint]").first.is_disabled()
            and self.p.locator("[data-group='left_arm']").get_attribute("aria-pressed") == "true",
        )
        self.p.keyboard.press("Escape")
        self.click("data")
        path = self.collect("#details [download]", "session.zip")
        with zipfile.ZipFile(path) as z:
            meta = json.loads(z.read("manifest.json"))
            rows = z.read("frames.jsonl")
            csv_data = list(csv.reader(io.StringIO(z.read("signals.csv").decode())))
            self.verify("data SHA-256", hashlib.sha256(rows).hexdigest() == meta["framesSha256"])
            self.verify(
                "1660 synchronized samples",
                len(rows.splitlines()) == meta["n"] == 1660 == len(csv_data) - 1,
            )
            self.verify(
                "complete episode", meta["complete"] and meta["placed"] and meta["uprightPlaced"]
            )
            f = json.loads(rows.splitlines()[780])
            self.verify(
                "recorded state",
                len(f["body"]["q"]) == 29 and len(f["adc"]) == 16 and len(f["target"]) == 6,
            )
        self.click("lab")

    def run(self, parts):
        self.shot("initial")
        try:
            for name in parts:
                getattr(self, name)()
                print("PASS", name, flush=True)
            self.verify("no JS or HTTP errors", not self.errors)
        except Exception:
            self.shot("failure")
            print(
                self.p.locator("#toast").inner_text(),
                self.p.locator("#dialogError").all_text_contents(),
            )
            raise
        finally:
            if self.screen:
                self.screen.stop()
            item = {"checks": self.checks, "errors": self.errors, "steps": self.journal}
            if self.screen:
                item.update(
                    seconds=round(self.screen.duration, 3), capturedFrames=len(self.screen.frames)
                )
            (self.out / "walk.json").write_text(
                json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(
                len(self.checks), "checks,", len(self.errors), "errors", self.errors[:4], flush=True
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--desktop", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / ".work" / "ui")
    parser.add_argument("--parts", default="body hand devices controls archive")
    parser.add_argument("--fast", action="store_true", help="skip video encoding while developing")
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--size", default="1440x930")
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    width, height = map(int, args.size.split("x"))
    walk = None
    try:
        with local_server(args.desktop) as info, sync_playwright() as pw:
            if args.desktop:
                browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{info['debugPort']}")
                page = next(p for c in browser.contexts for p in c.pages if p.url == info["url"])
                page.set_viewport_size({"width": width, "height": height})
            else:
                flags = ["--disable-webgl"] if args.cpu else ["--enable-unsafe-swiftshader"]
                browser = pw.chromium.launch(
                    channel="msedge" if os.name == "nt" else None, headless=True, args=flags
                )
                page = browser.new_page(
                    viewport={"width": width, "height": height}, accept_downloads=True
                )
                page.goto(info["url"], wait_until="domcontentloaded")
            walk = Walk(page, args.out, not args.fast)
            walk.run(args.parts.split())
            if not args.desktop:
                browser.close()
    finally:
        if walk and walk.screen:
            walk.screen.encode()
    print("OK", len(walk.journal), "interactions and visual checkpoints")


if __name__ == "__main__":
    main()
