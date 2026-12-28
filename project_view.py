"""Local project navigation for the Project Info surface."""

import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlencode

from inspector import bounded
from report import code, tag, text

SKIP = {"node_modules", "vendor", "__pycache__", "build", "target", "dist"}
PAGE = 40


class ProjectBrowser:
    def __init__(self, root):
        self.root = root
        self.directory = root
        self.file = root / "elide.pkl"
        self.model = False
        self.page = 0
        self.update()

    def update(self):
        self.error = ""
        self.body = ""
        self.entries = []
        try:
            if not self.directory.resolve(strict=True).is_relative_to(self.root):
                raise ValueError("Directory is outside this project")
            entries = []
            for path in self.directory.iterdir():
                if path.name.startswith(".") or path.is_symlink():
                    continue
                folder = path.is_dir()
                if folder and path.name in SKIP:
                    continue
                if folder or path.is_file():
                    entries.append((folder, path.name))
            self.entries = sorted(
                entries, key=lambda e: (e[1] != "elide.pkl", not e[0], e[1].casefold())
            )
            self.page = min(self.page, max(0, (len(entries) - 1) // PAGE))
            if self.model:
                result = subprocess.run(
                    [
                        os.getenv("ELIDE_RUNTIME", "elide"),
                        "project",
                        "export",
                        "--format=json",
                    ],
                    cwd=self.root,
                    timeout=5,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                )
                if result.returncode or len(result.stdout) > 1 << 20:
                    raise ValueError(
                        "Elide could not export a preview of this project."
                    )
                self.body = json.dumps(
                    json.loads(result.stdout), ensure_ascii=False, indent=2
                )
            elif self.file:
                self.body = bounded(self.root, self.file, 256 << 10)
        except (
            OSError,
            ValueError,
            subprocess.TimeoutExpired,
            RuntimeError,
            RecursionError,
        ) as exc:
            self.error = str(exc)[:160]

    def activate(self, action):
        if action == "model":
            self.model = not self.model
        elif action in ("next", "previous"):
            self.page = max(0, self.page + (1 if action == "next" else -1))
        elif action == "up" and self.directory != self.root:
            self.directory = self.directory.parent
            self.page = 0
        elif action.startswith("entry:"):
            name = action[6:]
            if not any(entry == name for _, entry in self.entries):
                return
            path = self.directory / name
            if path.is_symlink() or not path.resolve().is_relative_to(self.root):
                return
            self.model = False
            if path.is_dir():
                self.directory = path
                self.page = 0
                self.file = (
                    path / "elide.pkl" if (path / "elide.pkl").is_file() else None
                )
            else:
                self.file = path
        self.update()

    def controls(self):
        yield ("Source" if self.model else "Resolved manifest"), "model"
        yield "↻ Refresh", "refresh"
        if self.directory != self.root:
            yield "↑ Parent", "up"
        if self.page:
            yield "← Previous", "previous"
        for folder, name in self.entries[self.page * PAGE : (self.page + 1) * PAGE]:
            yield ("›  " if folder else "") + name, "entry:" + name
        if (self.page + 1) * PAGE < len(self.entries):
            yield "Next →", "next"

    def actions(self, view):
        if self.model or not self.file or self.error:
            return []
        href = "elide://source?" + urlencode(
            {"root": str(Path.cwd()), "path": str(self.file)}
        )
        return view.source_actions(dict(role="project-source", href=href))

    def render(self, report):
        controls = ""
        items = ""
        for title, key in self.controls():
            attr = report.action({"project": key})
            if key in ("model", "refresh"):
                controls += tag("span", "project-tool", text(title), attr)
            else:
                active = (
                    self.file
                    and not self.model
                    and key == "entry:" + self.file.name
                    and self.file.parent == self.directory
                )
                items += tag(
                    "div", "entry current" if active else "entry", text(title), attr
                )
        directory = str(self.directory.relative_to(self.root))
        path = self.root.name if directory == "." else directory
        header = tag(
            "div",
            "row between",
            tag("span", "strong", "Files") + tag("span", "row muted", controls),
        )
        tree = tag(
            "div",
            "file-tree",
            tag("div", "mono muted directory", text(path))
            + tag("div", "scroll", items or "No files"),
        )
        title = (
            "Resolved manifest"
            if self.model
            else str(self.file.relative_to(self.root))
            if self.file
            else "Choose a file"
        )
        buttons = "".join(
            tag("span", "destination", text(t), report.action(ev))
            for t, ev in self.actions(report.v)
        )
        heading = tag(
            "div",
            "row between",
            tag("span", "mono", text(title)) + tag("span", "source-actions", buttons),
        )
        lines = self.body.splitlines()
        snippet = "\n".join(lines[:300])[:32000]
        content = (
            text(self.error)
            if self.error
            else code(
                dict(
                    text=snippet,
                    numbers=True,
                    path=title,
                    lang="json" if self.model else "",
                )
            )
        )
        if len(snippet) < len(self.body.rstrip()):
            content += tag(
                "div", "muted", "Preview truncated · open the file for the full source"
            )
        preview = tag(
            "div",
            "source-preview",
            heading + tag("div", "scroll", content, f' data-source="{text(title)}"'),
        )
        return tag(
            "section",
            "project-browser",
            header + tag("div", "project-split", tree + preview),
        )
