"""Build the Windows x64 single-file desktop application with CPython 3.13."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK = ROOT / ".work" / "desktop"
CACHE = WORK / "cache"
PYTHON = CACHE / "embed-31315.zip"
EMBED_URL = "https://www.python.org/ftp/python/3.13.15/python-3.13.15-embed-amd64.zip"
EMBED_HASH = "d1f04d990aee1253d8569e8e5104e30fa9f5fa830899f14843448872d936a2cf"
LOCK = HERE / "requirements.lock"
PROJECT = HERE / "MESE.csproj"
BUNDLE = WORK / "payload.zip"
OUTPUT = ROOT / "dist" / "MESE.exe"
SKIP = {
    "__pycache__",
    "build",
    "dist",
    "private",
    "raw",
    "node_modules",
    "runs",
    "user_data",
    "sessions",
    "recordings",
    "credentials",
    "secrets",
    "cache",
    "logs",
    "test-results",
}
OMIT = {
    ".pyc",
    ".pyo",
    ".map",
    ".tmp",
    ".log",
    ".pdb",
    ".pem",
    ".key",
    ".sqlite",
    ".db",
    ".env",
    ".zip",
    ".whl",
    ".exe",
    ".mp4",
    ".webm",
    ".csv",
    ".jsonl",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*cmd):
    subprocess.run([str(x) for x in cmd], cwd=ROOT, check=True)


def fetch(force):
    CACHE.mkdir(parents=True, exist_ok=True)
    wheels = CACHE / "wheels"
    wheels.mkdir(exist_ok=True)
    if force or not PYTHON.exists():
        print("Downloading the CPython embeddable distribution", flush=True)
        with urllib.request.urlopen(EMBED_URL, timeout=100) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != EMBED_HASH:
            raise ValueError("Unexpected CPython archive")
        PYTHON.write_bytes(data)
    if digest(PYTHON) != EMBED_HASH:
        raise ValueError("Unexpected CPython archive. Rebuild the cache with --fetch")
    expected = {
        line.split("--hash=sha256:")[1]
        for line in LOCK.read_text().splitlines()
        if "--hash=sha256:" in line
    }
    found = {digest(path) for path in wheels.glob("*.whl")}
    if force or not expected <= found:
        run(
            sys.executable,
            "-m",
            "pip",
            "download",
            "--disable-pip-version-check",
            "--only-binary=:all:",
            "--require-hashes",
            "--dest",
            wheels,
            "-r",
            LOCK,
        )
    verified = {digest(path): path for path in wheels.glob("*.whl")}
    if not expected <= verified.keys():
        raise ValueError("A Windows wheel is missing or does not match the lockfile")
    return sorted(verified[sha] for sha in expected)


def restore():
    os.environ.update(
        {
            "DOTNET_CLI_HOME": str(WORK / "dotnet"),
            "NUGET_PACKAGES": str(WORK / "packages"),
            "NUGET_HTTP_CACHE_PATH": str(WORK / "nuget"),
            "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
            "DOTNET_GENERATE_ASPNET_CERTIFICATE": "false",
            "DOTNET_NOLOGO": "1",
        }
    )
    run("dotnet", "restore", PROJECT, "--locked-mode")


def notices():
    # Keep redistributable notices with the installed software even when
    # published as one EXE. The wheel .dist-info trees are retained as well.
    manifest = json.loads((HERE / "obj/project.assets.json").read_bytes())
    folders = WORK / "packages"
    for package in (
        "microsoft.web.webview2",
        "microsoft.netcore.app.runtime.win-x64",
        "microsoft.windowsdesktop.app.runtime.win-x64",
    ):
        if package == "microsoft.web.webview2":
            full = next(
                k.lower() for k in manifest["libraries"] if k.lower().startswith(package + "/")
            )
            source = folders / full
        else:
            deps = manifest["project"]["frameworks"]
            versions = next(iter(deps.values()))["downloadDependencies"]
            item = next(d for d in versions if d["name"].lower() == package)
            source = folders / package / item["version"].split(",")[0].strip("[ ]")
        files = [
            p
            for p in source.iterdir()
            if p.name.upper().startswith(("LICENSE", "NOTICE", "THIRD-PARTY-NOTICES"))
        ]
        if not files:
            raise FileNotFoundError(f"Missing runtime notices for {package}")
        for path in files:
            yield f"notices/{package}/{path.name}", path


def sources():
    entries = dict(notices())
    for name in (
        "requirements.txt",
        "desktop/requirements.lock",
        "docs/desktop.md",
        "docs/hardware.md",
        "docs/controllers.md",
        "docs/dataset.md",
        "docs/architecture.md",
        "docs/body.md",
        "docs/hand-physics.md",
        "docs/assets/mese-cover.png",
        "docs/assets/illustration.md",
    ):
        path = ROOT / name
        if path.is_file():
            entries[name] = path
    for parent in (ROOT, ROOT / "docs"):
        for f in parent.iterdir():
            if f.is_file() and f.name.upper().startswith(("LICENSE", "NOTICE", "THIRD_PARTY")):
                entries[f.relative_to(ROOT).as_posix()] = f
    for f in (ROOT / "mese").rglob("*"):
        rel = f.relative_to(ROOT)
        if any(part.startswith(".") or part.casefold() in SKIP for part in rel.parts):
            continue
        if f.is_symlink() or not f.resolve().is_relative_to(ROOT / "mese"):
            raise ValueError(f"Unexpected link inside package: {rel}")
        if f.is_file() and f.suffix.casefold() not in OMIT:
            entries[rel.as_posix()] = f
    required = (
        "docs/assets/mese-cover.png",
        "mese/__main__.py",
        "mese/web/index.html",
        "mese/body/assets/LICENSE",
        "mese/hand/model/LICENSE",
        "mese/hand/web/vendor/LICENSE.txt",
    )
    for item in required:
        if item not in entries:
            raise FileNotFoundError(item)
    return entries


def runtime_members(wheels):
    """Verified wheels in this lock place modules at the root of each ZIP.

    Keep native libraries as files. The 2,800+ pure Python OpenGL modules
    can be imported directly from a single archive. Windows finds the
    accompanying optional DLLs on the process-local search path.
    """
    with ZipFile(PYTHON) as embedded:
        for item in embedded.infolist():
            if not item.is_dir() and item.filename != "python313._pth":
                yield "runtime/" + item.filename, embedded.read(item)
    yield "runtime/python313._pth", b"python313.zip\n.\nopengl.zip\npackages\n..\n"
    library = io.BytesIO()
    with ZipFile(library, "w") as modules:
        for file in wheels:
            with ZipFile(file) as wheel:
                for item in wheel.infolist():
                    name = item.filename
                    if ".data/" in name:
                        raise ValueError("Wheel requires a data installer: " + file.name)
                    if item.is_dir() or "/tests/" in name or name.endswith(("_test.py", ".pyc")):
                        continue
                    if name.startswith("OpenGL/") and name.endswith(".py"):
                        modules.writestr(
                            ZipInfo(name), wheel.read(item), compress_type=ZIP_DEFLATED
                        )
                    else:
                        yield "runtime/packages/" + name, wheel.read(item)
    yield "runtime/opengl.zip", library.getvalue()


def payload(wheels):
    locked = {
        line.split()[0].lower()
        for line in LOCK.read_text().splitlines()
        if line and not line.startswith("#")
    }
    required = {
        line.strip().lower()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    if not required <= locked:
        raise ValueError(f"Update requirements.lock for {sorted(required - locked)}")
    with tempfile.TemporaryDirectory(prefix="stage_", dir=WORK) as temp:
        files = sources()
        checksums = {}
        candidate = Path(temp) / "payload.zip"
        with ZipFile(candidate, "w") as archive:

            def put(name, data):
                if name in checksums or ".." in Path(name).parts or Path(name).is_absolute():
                    raise ValueError("Unexpected bundle path: " + name)
                archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED, compresslevel=5)
                checksums[name] = hashlib.sha256(data).hexdigest()

            for name, path in sorted(files.items()):
                put(name, path.read_bytes())
            for name, data in runtime_members(wheels):
                put(name, data)
            archive.writestr(
                ZipInfo("checksums.json"),
                json.dumps(checksums).encode(),
                compress_type=ZIP_DEFLATED,
            )
        candidate.replace(BUNDLE)
    print(f"Embedded {len(checksums)} files · SHA-256 {digest(BUNDLE)}", flush=True)


def verify_runtime():
    """Smoke test extracted payload with an isolated PATH and no serial probe."""
    with tempfile.TemporaryDirectory(prefix="qa_", dir=WORK) as temp:
        root = Path(temp) / "离线 测试"
        with ZipFile(BUNDLE) as archive:
            archive.extractall(root)
            for name, expected in json.loads(archive.read("checksums.json")).items():
                if digest(root / name) != expected:
                    raise RuntimeError(f"Payload integrity check failed for {name}")
        life, ready = root / "lifetime", root / "ready.json"
        life.touch()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV"))}
        env["PATH"] = os.pathsep.join(
            (str(root / "runtime/packages/OpenGL/DLLS"), str(Path(env["SYSTEMROOT"]) / "System32"))
        )
        with (root / "smoke.log").open("w+b") as output:
            process = subprocess.Popen(
                [
                    str(root / "runtime/python.exe"),
                    "-X",
                    "utf8",
                    "-B",
                    "-m",
                    "mese",
                    "--port",
                    "0",
                    "--ready",
                    str(ready),
                    "--lifetime",
                    str(life),
                    "--data",
                    str(root / "data"),
                    "--no-probe",
                    "--parent",
                    str(os.getpid()),
                ],
                cwd=root,
                env=env,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                for _ in range(250):
                    if process.poll() is not None:
                        output.seek(0)
                        raise RuntimeError(output.read().decode("utf-8", errors="replace"))
                    if ready.exists():
                        break
                    time.sleep(0.1)
                else:
                    raise TimeoutError("Embedded runtime did not start")
                info = json.loads(ready.read_bytes())
                with urllib.request.urlopen(info["url"] + "api/v1/state", timeout=8) as response:
                    state = json.load(response)
                if state["hardware"]["enabled"] or len(state["frame"]["adc"]) != 16:
                    raise RuntimeError("Unexpected state in no-probe mode")
                with urllib.request.urlopen(info["url"], timeout=8) as response:
                    if b"MESE" not in response.read():
                        raise ValueError("Missing web application")
                with urllib.request.urlopen(info["url"] + "ui/cover.png", timeout=8) as response:
                    if not response.read(8).startswith(b"\x89PNG"):
                        raise ValueError("Missing about-screen illustration")
                with urllib.request.urlopen(
                    info["url"] + "api/v1/camera.png?view=hand", timeout=12
                ) as response:
                    if not response.read(8).startswith(b"\x89PNG"):
                        raise ValueError("The MuJoCo camera did not produce a PNG")
            finally:
                life.unlink(missing_ok=True)
                try:
                    rc = process.wait(12)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
            if rc:
                raise RuntimeError(f"Embedded server ended with code {rc}")
        print("Payload verification passed · 16 ADC inputs · no USB · clean exit", flush=True)


def publish(output=OUTPUT):
    target = WORK / "publish"
    run(
        "dotnet",
        "publish",
        PROJECT,
        "-c",
        "Release",
        "--no-restore",
        "-o",
        target,
        "-p:ContinuousIntegrationBuild=true",
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    candidate = target / "MESE.exe"
    if not candidate.is_file():
        raise FileNotFoundError(candidate)
    candidate.replace(output)
    print(f"{output} · {output.stat().st_size:,} bytes · SHA-256 {digest(output)}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Refresh the runtime download cache")
    parser.add_argument("--check", action="store_true", help="Exercise the embedded backend first")
    parser.add_argument("--payload-only", action="store_true", help="Skip .NET publishing")
    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT,
        help="Path to stage a new build while a previous version is running",
    )
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 13) or os.name != "nt" or platform.machine().lower() != "amd64":
        raise RuntimeError("Build with Windows x64 CPython 3.13")
    if not shutil.which("dotnet"):
        raise RuntimeError("Install the x64 .NET 8 SDK")
    WORK.mkdir(exist_ok=True, parents=True)
    restore()
    payload(fetch(args.fetch))
    if args.check:
        verify_runtime()
    if not args.payload_only:
        publish(args.output)


if __name__ == "__main__":
    main()
