"""Render Elide's structured PTY output in a Rex terminal block."""

import errno
import json
import math
import os
import pty
import re
import select
import signal
import subprocess
import termios
import tty
from rendering import Layout, Span, clean, label, paint, width as cells_used

PREFIX = b"\x1b_tsp;"
END = b"\x1b\\"
LIMIT = 16 << 20


def packet(verb, **payload):
    return (
        PREFIX + verb + b";" + json.dumps(payload, separators=(",", ":")).encode() + END
    )


STATUS = b"\x1b]7501;"


def packets(buffer):
    """Keep split APC and OSC 7501 packets between reads."""
    while buffer:
        starts = [buffer.find(p) for p in (PREFIX, STATUS)]
        start = min((idx for idx in starts if idx >= 0), default=-1)
        if start < 0:
            keep = max(
                (
                    i
                    for p in (PREFIX, STATUS)
                    for i in range(1, len(p))
                    if buffer.endswith(p[:i])
                ),
                default=0,
            )
            start = len(buffer) - keep
        if start:
            yield None, bytes(buffer[:start])
            del buffer[:start]
            continue
        if not buffer.startswith((STATUS, PREFIX)):
            return
        if buffer.startswith(STATUS):
            end = re.search(rb"\x07|\x1b\\", buffer)
            if not end:
                if len(buffer) > 4096:
                    del buffer[: len(STATUS)]
                    continue
                return
            status = bytes(buffer[: end.end()])
            del buffer[: end.end()]
            if len(status) <= 4096:
                yield b"status", status
            continue
        stop = buffer.find(END)
        if stop < 0:
            if len(buffer) > LIMIT:
                raise ValueError("Oversized surface packet")
            return
        verb, _, body = bytes(buffer[len(PREFIX) : stop]).partition(b";")
        del buffer[: stop + 2]
        yield verb, body


def chart_rows(key, props, width):
    data = props.get("points") or props.get("series") or []
    values = [p.get("value", p.get("y")) if isinstance(p, dict) else p for p in data]
    values = [
        v if isinstance(v, (float, int)) and math.isfinite(v) else None for v in values
    ]
    numbers = [v for v in values if v is not None]
    if not numbers:
        return
    minimum, maximum = min(numbers), max(numbers)
    unit = props.get(
        "yUnit", props.get("unit", "ms" if props.get("role") == "latency-spark" else "")
    )
    yield key, label(props.get("summary")) or "Chart", None
    # Bucket by peak so one slow request remains visible in a narrow pane.
    size = max(1, width - 4)
    step = max(1, math.ceil(len(values) / size))
    bars = []
    for i in range(0, len(values), step):
        peak = max((v for v in values[i : i + step] if v is not None), default=None)
        bars.append(
            " "
            if peak is None
            else "▁▂▃▄▅▆▇█"[round(7 * (peak - minimum) / (maximum - minimum or 1))]
        )
    yield key, "".join(bars), None
    yield (
        key,
        f"min {minimum:g}{unit}   max {maximum:g}{unit}   last {numbers[-1]:g}{unit}",
        None,
    )
    if props.get("kind") == "scatter":
        for point, value in zip(data, values):
            if value is None or not isinstance(point, dict) or "id" not in point:
                continue
            ident = point["id"]
            marker = "● " if ident == props.get("selected") else "  "
            yield (
                key,
                marker + str(point.get("label") or ident) + f"  {value:g}{unit}",
                dict(ev="select", id=key, item=ident),
            )


class View:
    def __init__(self):
        self.nodes = {}
        self.children = {}
        self.parents = {}
        self.title = "Elide"
        self.sf = None
        self.width = 80
        self.flow = False
        self.offset = 0
        self.lines = []
        self.cursor = None
        self.notice = ""
        self.menu = None
        self.chunks = bytearray()
        self.follow_editor = True
        self.destinations = {}
        self.file_list = False
        self.graphical = False
        self.doc_scroll = []
        self.project_browser = None
        self.sections = {}
        self.output = "overview"
        self.trace_open = False

    def collapsed(self, key):
        return self.sections.get(key, self.nodes[key][1].get("collapsed", False))

    def source_actions(self, p):
        href = p.get("href", "")
        if (
            not str(p.get("role", "")).endswith("-source")
            or p.get("disabled")
            or not str(href).startswith("elide://source?")
        ):
            return []
        from source_actions import destinations

        if href not in self.destinations:
            self.destinations[href] = [
                (title, dict(href=href, destination=target))
                for title, target in destinations(href)
            ]
        return self.destinations[href]

    def attach(self, key, parent, before):
        if parent == key:
            raise ValueError("Invalid surface parent")
        if key in self.parents:
            self.children[self.parents[key]].remove(key)
        self.parents[key] = parent
        siblings = self.children.setdefault(parent, [])
        siblings.insert(
            siblings.index(before) if before in siblings else len(siblings), key
        )

    def remove(self, key):
        for child in self.children.pop(key, [])[:]:
            self.remove(child)
        self.nodes.pop(key, None)
        self.sections.pop(key, None)
        if self.parents.get(key) and key.endswith(".failure"):
            self.trace_open = False
        if key in self.parents:
            parent = self.parents.pop(key)
            if parent in self.children:
                self.children[parent].remove(key)

    def add(self, node, parent, before):
        key = node["id"]
        if key in self.nodes:
            self.remove(key)
        self.nodes[key] = (node["k"], node.get("p", {}))
        self.attach(key, parent, before)
        for child in node.get("c", []):
            self.add(child, key, None)

    def apply(self, op):
        name, *args = op
        if not args:
            return
        key, *args = args
        if name == "add":
            self.add(args[2], args[0], args[1])
        elif name == "del":
            self.remove(key)
        elif name == "scroll" and key == "main.body.page.doc" and self.graphical:
            self.doc_scroll.append(args[0])
        elif key in self.nodes:
            props = self.nodes[key][1]
            if name == "move":
                self.attach(key, *args)
            elif name == "set":
                for k, v in args[0].items():
                    if v is None:
                        props.pop(k, None)
                    else:
                        props[k] = v
            elif name == "text":
                props["text"] = (
                    props.get("text", "") if args[0] == "append" else ""
                ) + args[1]
            elif name == "splice":
                at, count, replacement = args
                old = props.get("text", "").encode("utf-16-le")
                props["text"] = (
                    old[: 2 * at]
                    + replacement.encode("utf-16-le")
                    + old[2 * (at + count) :]
                ).decode("utf-16-le")
            elif name in ("reveal", "focus"):
                self.target = key
            elif name == "scroll":
                self.offset = {"start": 0, "end": 10**9}.get(
                    args[0],
                    self.offset
                    + {
                        "line-up": -1,
                        "line-down": 1,
                        "page-up": -10,
                        "page-down": 10,
                    }.get(args[0], 0),
                )

    def receive(self, verb, body, cols):
        if verb not in (b"q", b"o", b"f"):
            return
        more = False
        while re.match(rb"^[a-z]+=[^;]*;", body):
            param, _, body = body.partition(b";")
            more |= param == b"m=1"
        self.chunks.extend(body)
        if len(self.chunks) > LIMIT:
            raise ValueError("Oversized surface frame")
        if more:
            return
        msg = json.loads(self.chunks)
        self.chunks.clear()
        if verb == b"q":
            if msg.get("q") == "hello":
                from graphics import enabled
                import importlib.util

                extra = (
                    ["md", "breadcrumb"]
                    if enabled() and importlib.util.find_spec("markdown_it")
                    else []
                )
                return packet(
                    b"r",
                    r="hello",
                    v=1,
                    term="rex",
                    cols=cols,
                    credits=2,
                    features=["flow"],
                    kinds="row col text button table chart list item tabs input picker scroll stats badge code markdown ansi card empty section progress meter kv".split()
                    + extra,
                )
            if msg.get("q") == "blobs":
                return packet(b"r", r="blobs", have=[])
        elif verb == b"o":
            self.__init__()
            self.sf = msg["id"]
            self.flow = msg.get("mode") == "flow"
            self.title = msg.get("title", "Elide")
        elif verb == b"f":
            for op in msg["ops"]:
                self.apply(op)
            return packet(b"e", ev="ack", sf=msg["sf"], s=msg["s"])

    def rows(self, key, depth=0, descend=True):
        kind, p = self.nodes.get(key, ("root", {}))
        if p.get("hidden"):
            return
        if kind == "chart":
            yield from chart_rows(key, p, self.width)
            return
        event = None
        text = label(p.get("spans")) or label(p.get("text")) or label(p.get("label"))
        if kind == "select":
            options = p.get("options") or []
            current = next(
                (label(opt) for opt in options if opt.get("value") == p.get("value")),
                label(p.get("value")),
            )
            local = p.get("role") == "project-runs"
            yield key, f"{text}  ·  {current}", {"menu": key} if local else None
            if p.get("open") or self.menu == key:
                for opt in options:
                    active = opt.get("value") == p.get("active", p.get("value"))
                    hint = label(opt.get("detail"))
                    yield (
                        key,
                        ("  › " if active else "    ")
                        + label(opt)
                        + ("   " + hint if hint else ""),
                        dict(ev="change", id=key, value=opt["value"])
                        if local
                        else None,
                    )
            return
        if kind == "button":
            text = "[" + (text or label(p.get("title") or p.get("icon"))) + "]"
            if not p.get("disabled"):
                action = (p.get("actions") or {}).get("click", "click")
                if action == "open" and str(p.get("href", "")).startswith("elide://"):
                    event = {"href": p["href"]}
                else:
                    event = dict(ev="action", id=key, act=action)
        if p.get("role") == "help-search":
            event = {"search": True}
        if kind == "item":
            event = dict(ev="select", id=self.parents[key], item=key)
        if kind in ("input", "editor", "textarea"):
            text = (p.get("prompt") or "> ") + (text or label(p.get("placeholder")))
        if kind in ("code", "markdown", "log", "ansi", "pre"):
            text = text or label(p.get("source") or p.get("value") or p.get("content"))
        if kind == "progress":
            text += " " + label(p.get("value"))
        if text:
            yield key, text, event
        if not p.get("disabled"):
            for span in p.get("spans") or []:
                if isinstance(span, dict) and str(span.get("href", "")).startswith(
                    "elide://"
                ):
                    yield key, "↳ " + label(span), {"href": span["href"]}
        for field in ("items", "rows", "parts", "series", "frames", "lines"):
            values = p.get(field)
            if not isinstance(values, list):
                continue
            for index, entry in enumerate(values):
                if not isinstance(entry, dict):
                    yield key, label(entry), None
                    continue
                ident = entry.get("id", str(index))
                cells = entry.get("cells")
                if cells:
                    row = "  │  ".join(
                        label(c)
                        for c in (cells.values() if isinstance(cells, dict) else cells)
                    )
                else:
                    row = "  ".join(
                        label(entry.get(k))
                        for k in (
                            "k",
                            "v",
                            "label",
                            "title",
                            "name",
                            "text",
                            "value",
                            "sub",
                            "detail",
                            "subtitle",
                        )
                        if k in entry
                    )
                if kind in (
                    "table",
                    "tabs",
                    "picker",
                    "list",
                    "stacktrace",
                    "segmented",
                ):
                    selected = "● " if ident == p.get("selected") else "  "
                    yield (
                        key,
                        selected + (row or str(ident)),
                        dict(ev="select", id=key, item=ident),
                    )
                elif row:
                    yield key, row, None
        if not descend:
            return
        children = self.children.get(key, [])
        # Help includes a long topic index. Show the requested article first.
        for child in sorted(children, key=lambda k: k.endswith(".navpane")):
            yield from self.rows(child, depth + 1)

    def scrollback(self):
        lines = [clean(text).replace("\n", "\r\n") for _, text, _ in self.rows(self.sf)]
        return ("\r\n".join(lines) + "\r\n").encode()

    def project_controls(self, body):
        from pathlib import Path

        title = next(
            (
                p.get("title")
                for _, p in self.nodes.values()
                if p.get("role") == "info-title"
            ),
            None,
        )
        if not title or not isinstance(title, str):
            self.project_browser = None
            return
        root = Path(title)
        if (
            not root.is_absolute()
            or not root.is_relative_to(Path.cwd())
            or root.resolve() != root
            or not (root / "elide.pkl").is_file()
        ):
            self.project_browser = None
            return
        from project_view import ProjectBrowser

        if not self.project_browser or self.project_browser.root != root:
            self.project_browser = ProjectBrowser(root)
        for name, key in self.project_browser.controls():
            body.append([Span(name, event={"project": key})])
        for name, event in self.project_browser.actions(self):
            body.append([Span(name, event=event)])

    def render(self, height, width):
        self.width = width
        inset = 2 if width >= 84 else 1
        w = max(2, width - 2 * inset)
        heading = any(
            p.get("role") in ("test-heading", "debug-heading")
            for _, p in self.nodes.values()
        )
        layout = Layout(self, height)
        selected = (
            self.lines[self.cursor][1]
            if self.cursor is not None and self.cursor < len(self.lines)
            else None
        )
        body = []
        dock = []
        for child in sorted(
            self.children.get(self.sf, []), key=lambda k: k.endswith(".navpane")
        ):
            (dock if child == "dock" else body).extend(layout.build(child, w))
        if len(dock) > height // 4:
            body += dock
            dock = []
        if self.graphical:
            self.project_controls(body)
        self.size = size = max(1, height - 2 - len(dock))
        self.lines = []
        self.positions = []
        seen = set()
        for y, line in enumerate(body + dock):
            if getattr(self, "target", None) and any(
                s.key == self.target for s in line
            ):
                self.offset = y
                self.target = None
            events = [s.event for s in line if s.event]
            for ev in events or [None]:
                if ev:
                    ident = json.dumps(ev, sort_keys=True)
                    if ident in seen:
                        continue
                    seen.add(ident)
                self.lines.append(("".join(s.text for s in line).rstrip(), ev))
                self.positions.append(y)
        self.cursor = next(
            (i for i, (_, ev) in enumerate(self.lines) if selected and ev == selected),
            None,
        )
        if self.cursor is not None:
            y = self.positions[self.cursor]
            if y < len(body) and not self.offset <= y < self.offset + size:
                self.offset = y
        elif self.follow_editor and any(
            kind == "editor" and props.get("sendable") and not props.get("hidden")
            for kind, props in self.nodes.values()
        ):
            self.offset = len(body) - size
        self.offset = max(0, min(self.offset, len(body) - size))
        header = (
            []
            if heading
            else [
                Span(" Elide ", "dark", "focus"),
                Span("  " + self.title, "title", "panel"),
            ]
        )
        if len(body) > size:
            count = f" {self.offset + 1}–{self.offset + size} / {len(body)} "
            header.extend(
                [
                    Span(" " * (width - cells_used(header) - len(count)), bg="panel"),
                    Span(count, "muted", "panel"),
                ]
            )
        header.append(
            Span(" " * (width - cells_used(header)), bg="base" if heading else "panel")
        )
        visible = body[self.offset : self.offset + size]
        visible += [[]] * (size - len(visible))
        footer = self.notice or (
            " ^N/P choose   Enter activate   ^O source   PgUp/Dn scroll   ^] quit"
            if width >= 68
            else " ^N/P focus  ↵ act  ^O source  ^] quit"
        )
        if heading and not self.notice and width >= 72:
            footer = "  ^N/P choose    Enter activate    ^O source    PgUp/Dn scroll    ^] quit"
        rows = (
            [header]
            + [[Span(" " * inset)] + line for line in visible + dock]
            + [[Span(footer.ljust(width), "muted", "panel")]]
        )
        return "".join(
            f"\033[{i};1H" + paint(row, width, selected)
            for i, row in enumerate(rows, 1)
        ).encode()

    def activate(self, event, follow):
        self.cursor = None
        self.notice = ""
        if "project" in event and self.project_browser:
            self.project_browser.activate(event["project"])
            return b""
        if "search" in event:
            return b"/"
        if "report" in event:
            self.output = event["report"]
            return b""
        if "stack" in event:
            self.trace_open = not self.trace_open
            return b""
        if "section" in event:
            key = event["section"]
            self.sections[key] = not self.collapsed(key)
            return b""
        if "file_list" in event:
            self.file_list = not self.file_list
            return b""
        if "menu" in event:
            self.menu = event["menu"] if self.menu != event["menu"] else None
            return b""
        self.menu = None
        if "href" not in event:
            return packet(b"e", sf=self.sf, **event)
        if follow:
            try:
                if "destination" in event:
                    follow(event["href"], event["destination"])
                else:
                    follow(event["href"])
            except (SystemExit, ValueError, OSError, subprocess.TimeoutExpired) as exc:
                self.notice = clean(str(exc)).replace("\n", " ")
        return b""

    def input(self, data, height, follow=None):
        self.notice = ""
        if self.menu:
            if data == b"\x1b":
                self.menu = self.cursor = None
                return b""
            if data in (b"\033[A", b"\033[B"):
                choices = [
                    i
                    for i, (_, ev) in enumerate(self.lines)
                    if ev and ev.get("ev") == "change" and ev.get("id") == self.menu
                ]
                if choices:
                    i = choices.index(self.cursor) if self.cursor in choices else -1
                    self.cursor = choices[
                        (i + (1 if data.endswith(b"B") or i == -1 else -1))
                        % len(choices)
                    ]
                return b""
        if data == b"\x0f":
            links = [
                ev["href"]
                for _, ev in self.lines
                if ev and ev.get("href", "").startswith("elide://source?")
            ]
            if links:
                return self.activate(
                    {
                        "href": next(
                            (link for link in links if "&col=" in link), links[0]
                        )
                    },
                    follow,
                )
            self.notice = "No source link in this view"
            return b""
        if data in (b"\033[5~", b"\033[6~"):
            self.follow_editor = False
            self.offset += self.size * (1 if data == b"\033[6~" else -1)
            self.cursor = None
        elif data in (b"\x0e", b"\x10"):
            step = 1 if data == b"\x0e" else -1
            start = (
                self.cursor
                if self.cursor is not None
                else next(
                    (i for i, y in enumerate(self.positions) if y >= self.offset), 0
                )
                - step
            )
            for n in range(len(self.lines)):
                i = (start + step * (n + 1)) % len(self.lines)
                if self.lines[i][1]:
                    self.cursor = i
                    if not self.offset <= self.positions[i] < self.offset + self.size:
                        self.offset = self.positions[i]
                    break
        elif (
            data == b"\r" and self.cursor is not None and self.cursor < len(self.lines)
        ):
            event = self.lines[self.cursor][1]
            self.cursor = None
            if event:
                return self.activate(event, follow)
        else:
            self.cursor = None
            self.follow_editor = True
            return data
        return b""


def write(fd, data):
    while data:
        data = data[os.write(fd, data) :]


def run(command, follow=None):
    if (
        not all(os.isatty(n) for n in (0, 1, 2))
        or os.getenv("TERM") == "dumb"
        or "--surface=off" in command
    ):
        os.execvp(command[0], command)
    old = termios.tcgetattr(0)
    pid, fd = pty.fork()
    if not pid:
        os.environ["ELIDE_TERN_SURFACE"] = os.getenv("ELIDE_REX_SURFACE", "screen")
        try:
            os.execvp(command[0], command)
        except OSError as exc:
            print(exc, flush=True)
            os._exit(127)
    view = View()
    buf = bytearray()
    active = probing = False
    graphics = None
    from graphics import enabled

    want_graphics = enabled()
    dimensions = None
    previous = []
    try:
        tty.setraw(0)
        while True:
            current = termios.tcgetwinsize(0)
            height, width = (max(3, current[0]), max(8, current[1]))
            if want_graphics:
                from graphics import pixels

                current = (*current, *pixels(height, width))
            dirty = dimensions != current
            if dirty:
                dimensions = current
                previous = []
                termios.tcsetwinsize(fd, current[:2])
                if active:
                    write(
                        fd,
                        packet(b"e", ev="resize", sf=view.sf, cols=width, visible=True),
                    )
            ready = select.select([0, fd], [], [], 0.15)[0]
            if fd in ready:
                try:
                    data = os.read(fd, 65536)
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
                if not data:
                    break
                buf.extend(data)
                for verb, body in packets(buf):
                    if verb == b"status":
                        write(1, body)
                        continue
                    if verb is None:
                        if not probing:
                            write(1, body)
                        continue
                    if verb == b"x" and active:
                        close = json.loads(body)
                        if close.get("id") == view.sf:
                            if graphics:
                                write(1, graphics.disable)
                                graphics.close()
                                graphics = None
                            write(1, b"\033[0m\033[?25h\033[?1049l")
                            if view.flow and close.get("keep"):
                                write(1, view.scrollback())
                            view = View()
                            active = False
                        continue
                    probing = True
                    reply = view.receive(verb, body, width)
                    if reply:
                        write(fd, reply)
                    if view.sf and not active:
                        active = True
                        previous = []
                        write(1, b"\033[?1049h\033[?25l")
                    dirty |= verb == b"f"
            if 0 in ready:
                data = os.read(0, 4096)
                if not data or data == b"\x1d":
                    os.killpg(pid, signal.SIGHUP)
                    break
                if graphics and not dirty:
                    motion = graphics.motion(data)
                    if motion is not None:
                        write(1, motion)
                        continue
                if graphics:
                    data = graphics.input(view, data, height, follow)
                elif active:
                    data = view.input(data, height, follow)
                write(fd, data)
                dirty = True
            if active and dirty:
                view.graphical = bool(want_graphics and not view.flow)
                frame = view.render(height, width)
                if view.graphical and view.nodes:
                    try:
                        if not graphics:
                            from graphics import Graphics

                            graphics = Graphics()
                            write(1, graphics.enable)
                        write(1, graphics.draw(view, height, width))
                        continue
                    except Exception as exc:
                        view.graphical = want_graphics = False
                        if graphics:
                            graphics.close()
                        graphics = None
                        write(
                            1,
                            b"\033[?1003l\033[?1006l\033[?2031l\033_Ga=d,d=A,q=2;\033\\",
                        )
                        view.notice = clean(str(exc))[:width]
                        frame = view.render(height, width)
                rows = re.split(rb"(?=\x1b\[\d+;1H)", frame)
                changes = b"".join(
                    row
                    for i, row in enumerate(rows)
                    if i >= len(previous) or row != previous[i]
                )
                if changes:
                    write(1, b"\033[?2026h" + changes + b"\033[?2026l")
                previous = rows
    finally:
        if graphics:
            write(1, graphics.disable)
            graphics.close()
        termios.tcsetattr(0, termios.TCSADRAIN, old)
        if active:
            write(1, b"\033[0m\033[?25h\033[?1049l")
        os.close(fd)
        _, status = os.waitpid(pid, 0)
    result = os.waitstatus_to_exitcode(status)
    return result if result >= 0 else 128 - result
