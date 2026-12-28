"""Local destinations for project-validated source links."""

import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from urllib.parse import parse_qs, quote, urlsplit


def editor():
    return shlex.split(os.getenv("VISUAL") or os.getenv("EDITOR") or "code") or ["code"]


def command(filename, line="", column="", vscode=False):
    cmd = ["code"] if vscode else editor()
    name = Path(cmd[0]).name
    if name == "code" and not shutil.which(cmd[0]) and sys.platform == "darwin":
        return [
            "open",
            "vscode://file" + quote(filename) + f":{line or 1}:{column or 1}",
        ]
    if line:
        if name in ("vi", "vim", "nvim", "nano", "emacs"):
            cmd.append("+" + line)
        elif name in ("code", "code-insiders", "cursor", "windsurf"):
            cmd.append("--goto")
            filename += f":{line}:{column or 1}"
        elif name in ("zed", "subl"):
            filename += f":{line}:{column or 1}"
    return [*cmd, filename]


def github(root, path, line=""):
    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(root), *args],
            stderr=subprocess.DEVNULL,
            timeout=1,
            text=True,
        ).strip()

    try:
        remote = git("config", "--get", "remote.origin.url")
        match = re.fullmatch(
            r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?",
            remote,
        )
        if not match:
            return
        filename = Path(path).resolve(strict=True)
        relative = filename.relative_to(root)
        git("--literal-pathspecs", "ls-files", "--error-unmatch", "--", str(relative))
        repo_path = filename.relative_to(Path(git("rev-parse", "--show-toplevel")))
        commit = git("rev-parse", "HEAD")
        return (
            f"https://github.com/{match[1]}/blob/{commit}/{quote(str(repo_path))}"
            + (f"#L{line}" if line else "")
        )
    except (ValueError, OSError, subprocess.SubprocessError):
        return


def destinations(href):
    params = parse_qs(urlsplit(href).query)
    path = params.get("path", [""])[0]
    if shutil.which("vim") or shutil.which("nvim"):
        yield "Edit", "edit"
    if github(Path.cwd(), path):
        yield "GitHub", "github"
    name = Path(editor()[0]).name
    if name != "code":
        yield (
            {"cursor": "Cursor", "zed": "Zed", "nvim": "Neovim", "vim": "Vim"}.get(
                name, name
            ),
            "editor",
        )
    yield "VS Code", "vscode"
