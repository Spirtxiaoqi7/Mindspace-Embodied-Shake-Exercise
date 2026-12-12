"""Record the actual desktop WebView or Chromium surface, including CSS transitions."""

from __future__ import annotations

import base64
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


class Screen:
    """Save received JPEGs and retain their real timing in a constant-rate H.264 file."""

    def __init__(self, page, destination, every=2):
        self.target = destination
        self.temp = tempfile.TemporaryDirectory(prefix="MESE-frames-")
        self.frames = []
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self.frame)
        self.start = time.perf_counter()
        self.cdp.send(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": 89,
                "maxWidth": 1536,
                "maxHeight": 960,
                "everyNthFrame": every,
            },
        )

    def frame(self, item):
        now = time.perf_counter() - self.start
        self.cdp.send("Page.screencastFrameAck", {"sessionId": item["sessionId"]})
        path = Path(self.temp.name) / f"{len(self.frames)}.jpg"
        path.write_bytes(base64.b64decode(item["data"]))
        self.frames.append((now, path))

    def stop(self):
        self.duration = time.perf_counter() - self.start
        self.cdp.send("Page.stopScreencast")
        self.cdp.detach()

    def encode(self, fps=24):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            from imageio_ffmpeg import get_ffmpeg_exe

            ffmpeg = get_ffmpeg_exe()
        if not self.frames:
            raise RuntimeError("no video frames")
        self.target.parent.mkdir(parents=True, exist_ok=True)
        args = [
            ffmpeg,
            "-loglevel",
            "error",
            "-y",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "-r",
            str(fps),
            "-i",
            "pipe:0",
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2:flags=lanczos",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-threads",
            "4",
            "-crf",
            "17",
            "-movflags",
            "+faststart",
            str(self.target),
        ]
        with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
            index, cached, data = 0, None, None
            for i in range(round(fps * self.duration)):
                while index + 1 < len(self.frames) and self.frames[index + 1][0] <= i / fps:
                    index += 1
                if index != cached:
                    cached = index
                    data = self.frames[index][1].read_bytes()
                proc.stdin.write(data)
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("failed to encode")
        self.temp.cleanup()


# A pointer dot and a click ring in QA recordings only. The app supplies all content.
POINTER = """
() => {
 const node=document.createElement('span')
 node.id='qa-pointer'
 node.style.cssText='pointer-events:none;position:fixed;top:-40px;left:-40px;width:13px;height:13px;border:2px solid white;box-shadow:0 1px 5px #50230044;background:#ee6326;border-radius:20px;z-index:2147483647;transform:translate(-50%,-50%)'
 document.body.appendChild(node)
 const move=e=>{
   const parent=document.querySelector('dialog[open]')||document.body
   if(node.parentNode!==parent)parent.appendChild(node)
   node.style.left=e.clientX+'px'
   node.style.top=e.clientY+'px'
 }
 document.addEventListener('pointermove',move,{capture:true})
 document.addEventListener('pointerdown',e=>{
   move(e)
   node.animate([{boxShadow:'0 0 0 3px #ef622ba9'},{boxShadow:'0 0 0 23px #ef622b00'}],{duration:480})
 },{capture:true})
}
"""
