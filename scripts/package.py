"""Assemble a standalone macOS arm64 release from a locked helper build."""

import argparse
import gzip
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LUA_SHA = "4f18ddae154e793e46eeab727c59ef1c0c0c2b744e7b94219710d76f530629ae"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def build_lua(work, package):
    archive = work / "lua.tar.gz"
    subprocess.run(
        [
            "curl",
            "-fsSL",
            "--retry",
            "3",
            "https://www.lua.org/ftp/lua-5.4.8.tar.gz",
            "-o",
            archive,
        ],
        check=True,
    )
    if hashlib.sha256(archive.read_bytes()).hexdigest() != LUA_SHA:
        raise SystemExit("Unexpected Lua source checksum")
    subprocess.run(["tar", "-xzf", archive, "-C", work], check=True)
    tree = work / "lua-5.4.8"
    subprocess.run(["make", "-C", tree / "src", "-j4", "macosx"], check=True)
    shutil.copy2(tree / "src/lua", package / "dist/lua")
    shutil.copy2(tree / "doc/readme.html", package / "licenses/Lua.html")


def package_release(work, args):
    revision = git("rev-parse", "HEAD")
    epoch = int(git("show", "-s", "--format=%ct", "HEAD"))
    version = "nightly." + revision[:12] if args.tag == "nightly" else args.tag
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onedir",
            "--name",
            "elide-rex",
            "--specpath",
            work,
            "--workpath",
            work / "build",
            "--distpath",
            work / "output",
            "--paths",
            ROOT,
            "--exclude-module",
            "tkinter",
            ROOT / "elide-rex",
        ],
        check=True,
    )
    package = work / "output/elide-rex"
    for folder in ["dist", "plugin/lib", "licenses"]:
        (package / folder).mkdir(parents=True)
    for name in [
        "plugin.lua",
        "elide_board.lua",
        "elide_serve.lua",
        "plugin/tools.lua",
        "plugin/lib/links.luau",
        "plugin/lib/diagnostics.luau",
        "LICENSE",
        "README.md",
    ]:
        shutil.copy2(ROOT / name, package / name)
    for name in ["broker", "worker"]:
        binary = "elide-rex-" + name
        shutil.copy2(args.broker_dir / binary, package / "dist" / binary)
    for name in ["android", "ios", "ios-screen", "ios-screen.LICENSE"]:
        binary = "elide-rex-" + name
        shutil.copy2(ROOT / "dist" / binary, package / "dist" / binary)
    build_lua(work, package)
    shutil.copy2(ROOT / "third_party/README.md", package / "licenses/NOTICE.md")
    shutil.copy2(ROOT / "ios/screen/LICENSE", package / "licenses/Apache-2.0.txt")
    shutil.copy2(
        Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        package / "licenses/Python.txt",
    )
    pyinstaller = importlib.metadata.distribution("pyinstaller")
    license_path = next(p for p in pyinstaller.files if p.name == "COPYING.txt")
    shutil.copy2(
        pyinstaller.locate_file(license_path), package / "licenses/PyInstaller.txt"
    )
    sockets = importlib.metadata.distribution("websockets")
    license_path = next(p for p in sockets.files if p.name == "LICENSE")
    shutil.copy2(sockets.locate_file(license_path), package / "licenses/websockets.txt")
    # The pinned PyPNG wheel embeds its MIT notice in the module header.
    module = importlib.metadata.distribution("pypng").locate_file("png.py")
    notice = module.read_text().split('"""', 1)[0]
    if "LICENCE (MIT)" not in notice:
        raise ValueError("PyPNG license header missing")
    (package / "licenses/PyPNG.txt").write_text(notice)
    manifest = dict(
        version=version,
        commit=revision,
        platform="macos-arm64",
        runtime_revision=(ROOT / ".elide-revision").read_text().strip(),
        broker_protocol=2,
    )
    (package / "version.json").write_text(json.dumps(manifest, indent=2) + "\n")
    subprocess.run([package / "elide-rex", "--version"], check=True)
    if (
        subprocess.check_output(
            [package / "dist/elide-rex-broker", "protocol"], text=True
        ).strip()
        != "2"
    ):
        raise SystemExit("Unexpected broker version")

    def attrs(info):
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mtime = epoch
        return info

    args.out.mkdir(parents=True, exist_ok=True)
    archive = args.out / "elide-rex-macos-arm64.tar.gz"
    with (
        archive.open("wb") as raw,
        gzip.GzipFile(
            filename="", fileobj=raw, mode="wb", mtime=epoch, compresslevel=6
        ) as gz,
        tarfile.open(mode="w", fileobj=gz) as tar,
    ):
        tar.add(package, arcname="elide-rex", filter=attrs)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (args.out / "SHA256SUMS").write_text(f"{digest}  {archive.name}\n")
    print(archive, digest)


if __name__ == "__main__":
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("Run this build on Apple Silicon macOS")
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", default="nightly")
    parser.add_argument("--out", type=Path, default=Path("dist/release"))
    parser.add_argument("--broker-dir", type=Path, default=Path("target/release"))
    with tempfile.TemporaryDirectory() as tmp:
        package_release(Path(tmp), parser.parse_args())
