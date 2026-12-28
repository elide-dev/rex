"""Install an unpacked release and register its Rex actions."""

import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

from layout import ROOT

MARKER = b'-- elide-rex managed actions\nrequire("elide_actions")\n'
HEADER = b"-- Managed by elide-rex setup\n"


def write(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    os.chmod(tmp.name, mode)
    os.replace(tmp.name, path)


def link(path, target):
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        staging = Path(temp) / "link"
        staging.symlink_to(target)
        staging.replace(path)


def install(root, config, base, command, remove=False, reload=True):
    """Switch versions and config together. Restore the old state on failure."""
    current = base / "current"
    versions = base / "versions"
    entry = current / "elide-rex"
    modules = {
        config.parent / "elide_actions.lua": "plugin.lua",
        config.parent / "elide_board.lua": "elide_board.lua",
        config.parent / "elide_serve.lua": "elide_serve.lua",
    }
    if config in modules or config.is_symlink():
        raise ValueError("Set REX_CONFIG to the real path of your Rex configuration")
    for path in modules:
        if path.is_symlink() or (
            path.exists() and not path.read_bytes().startswith(HEADER)
        ):
            raise ValueError(f"Refusing to replace unmanaged module {path}")
    if os.path.lexists(command) and (
        not command.is_symlink() or command.readlink() != entry
    ):
        raise ValueError(f"Refusing to replace existing command {command}")
    if os.path.lexists(current) and (
        not current.is_symlink() or current.readlink().parent != versions
    ):
        raise ValueError(f"Refusing to replace unmanaged path {current}")
    before = {}
    for path in [config, *modules]:
        if path.exists():
            before[path] = (path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
    original = before.get(config, (b"", 0o600))[0]
    if b"elide-rex managed actions" in original and MARKER not in original:
        raise ValueError(
            "The managed Elide block was edited. Restore it before continuing."
        )
    previous = {p: p.readlink() for p in [current, command] if p.is_symlink()}
    if (
        remove
        and not previous
        and not any(p in before for p in modules)
        and MARKER not in original
    ):
        return
    if not shutil.which("rex"):
        raise ValueError("Install Rex and put rex on PATH first")
    if not remove:
        if not (root / "version.json").is_file():
            raise ValueError("Run setup from an unpacked release")
        subprocess.run([root / "elide-rex", "--version"], check=True)
        if (
            subprocess.check_output(
                [root / "dist/elide-rex-broker", "protocol"], text=True
            ).strip()
            != "2"
        ):
            raise ValueError("Incompatible broker")
        versions.mkdir(parents=True, exist_ok=True)
        command.parent.mkdir(parents=True, exist_ok=True)
        config.parent.mkdir(parents=True, exist_ok=True)
    installed = None
    changed_server = False
    try:
        if remove:
            for path in [*modules, command, current]:
                path.unlink(missing_ok=True)
            updated = original.replace(MARKER, b"")
        else:
            if root.parent == versions:
                installed = root
            else:
                installed = Path(tempfile.mkdtemp(prefix="release-", dir=versions))
                shutil.copytree(root, installed, symlinks=True, dirs_exist_ok=True)
            link(current, installed)
            link(command, entry)
            for path, name in modules.items():
                src = (root / name).read_text()
                quoted = json.dumps(str(entry), ensure_ascii=False)
                src = src.replace(
                    'local launcher = "elide-rex"', "local launcher = " + quoted, 1
                )
                write(path, HEADER + src.encode())
            updated = original if MARKER in original else MARKER + original
        if updated != original:
            write(config, updated, before.get(config, (None, 0o600))[1])
        if config.exists():
            subprocess.run(
                ["rex", "config", "check", str(config)],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        if reload:
            changed_server = True
            subprocess.run(["rex", "config", "reload"], check=True)
    except BaseException:
        for path in [current, command]:
            if path in previous:
                link(path, previous[path])
            elif path.is_symlink():
                path.unlink()
        for path in [config, *modules]:
            if path in before:
                write(path, *before[path])
            else:
                path.unlink(missing_ok=True)
        if changed_server:
            subprocess.run(["rex", "config", "reload"], check=False)
        if installed and installed != root:
            shutil.rmtree(installed, ignore_errors=True)
        raise
    # Keep one previous release for processes using it during an upgrade.
    keep = set() if remove else {previous.get(current), installed}
    for old in versions.glob("release-*"):
        if (
            old not in keep
            and not old.is_symlink()
            and (old / "version.json").is_file()
            and (old / "elide-rex").is_file()
        ):
            shutil.rmtree(old)


def configure(args):
    parser = argparse.ArgumentParser(prog="elide-rex " + args[0])
    parser.add_argument(
        "--no-reload",
        action="store_true",
        help="check config without reloading the running server",
    )
    opts = parser.parse_args(args[1:])
    home = Path.home()
    base = (
        Path(os.getenv("XDG_DATA_HOME", home / ".local/share")).absolute() / "elide-rex"
    )
    config = Path(
        os.getenv(
            "REX_CONFIG",
            Path(os.getenv("XDG_CONFIG_HOME", home / ".config")) / "rex/init.lua",
        )
    ).absolute()
    command = home / ".local/bin/elide-rex"
    remove = args[0] == "uninstall"
    try:
        install(ROOT, config, base, command, remove, not opts.no_reload)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            f"Setup failed while running {exc.cmd[0]}. Check Rex configuration and try again."
        ) from exc
    if remove:
        print("Removed Elide actions and launcher. Project state was preserved.")
    else:
        print(f"Installed {command}. Choose Elide in the Rex command palette.")
        if not shutil.which("elide"):
            print("Install Elide or set ELIDE_RUNTIME to its executable.")
        if str(command.parent) not in os.get_exec_path():
            print("For terminal use add $HOME/.local/bin to PATH.")
    if opts.no_reload:
        print("Run rex config reload when ready.")
    return 0
