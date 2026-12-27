"""Render Elide's structured PTY output in a Rex terminal block."""

import errno
import json
import os
import pty
import re
import select
import signal
import termios
import textwrap
import tty
import unicodedata

PREFIX = b"\x1b_tsp;"
END = b"\x1b\\"
LIMIT = 16 << 20


def packet(verb, **payload):
    return (
        PREFIX + verb + b";" + json.dumps(payload, separators=(",", ":")).encode() + END
    )


def packets(buffer):
    """Keep partial APCs between reads, including a split introducer."""
    while buffer:
        start = buffer.find(PREFIX)
        if start == -1:
            keep = next(
                (
                    i
                    for i in range(len(PREFIX) - 1, 0, -1)
                    if buffer.endswith(PREFIX[:i])
                ),
                0,
            )
            start = len(buffer) - keep
        if start:
            yield None, bytes(buffer[:start])
            del buffer[:start]
            continue
        stop = buffer.find(END)
        if stop < 0:
            if len(buffer) > LIMIT:
                raise ValueError("Oversized surface packet")
            return
        verb, _, body = bytes(buffer[len(PREFIX) : stop]).partition(b";")
        del buffer[: stop + 2]
        yield verb, body


def label(value):
    if isinstance(value, list):
        return "".join(map(label, value))
    if isinstance(value, dict):
        return next(
            (
                label(value[k])
                for k in ("t", "spans", "text", "label", "value", "title", "name")
                if k in value
            ),
            "",
        )
    return "" if value is None else str(value)


def clean(text):
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", " ", text)


def clipped(text, cols):
    for i, ch in enumerate(text):
        cols -= 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if cols < 0:
            return text[:i]
    return text


class View:
    def __init__(self):
        self.nodes = {}
        self.children = {}
        self.parents = {}
        self.title = "Elide"
        self.sf = None
        self.offset = 0
        self.lines = []
        self.cursor = None
        self.chunks = bytearray()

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
                return packet(
                    b"r",
                    r="hello",
                    v=1,
                    term="rex",
                    cols=cols,
                    credits=2,
                    kinds="row col text button table list item tabs input picker scroll stats badge code markdown".split(),
                )
            if msg.get("q") == "blobs":
                return packet(b"r", r="blobs", have=[])
        elif verb == b"o":
            self.__init__()
            self.sf = msg["id"]
            self.title = msg.get("title", "Elide")
        elif verb == b"f":
            for op in msg["ops"]:
                self.apply(op)
            return packet(b"e", ev="ack", sf=msg["sf"], s=msg["s"])

    def rows(self, key, depth=0):
        kind, p = self.nodes.get(key, ("root", {}))
        if p.get("hidden"):
            return
        event = None
        text = label(p.get("spans")) or label(p.get("text")) or label(p.get("label"))
        if kind == "button":
            text = "[" + (text or label(p.get("title") or p.get("icon"))) + "]"
            if not p.get("disabled"):
                event = dict(ev="action", id=key, act="click")
        if kind == "item":
            event = dict(ev="select", id=self.parents[key], item=key)
        if kind in ("input", "editor", "textarea"):
            text = "> " + (text or label(p.get("placeholder")))
        if kind in ("code", "markdown", "log", "ansi", "pre"):
            text = text or label(p.get("source") or p.get("value") or p.get("content"))
        if kind == "progress":
            text += " " + label(p.get("value"))
        if text:
            yield key, text, event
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
                            "label",
                            "title",
                            "name",
                            "text",
                            "value",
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
        children = self.children.get(key, [])
        # Help includes a long topic index. Show the requested article first.
        for child in sorted(children, key=lambda k: k.endswith(".navpane")):
            yield from self.rows(child, depth + 1)

    def render(self, height, width):
        size = max(1, height - 2)
        cols = max(1, width - 3)
        self.lines = []
        for key, text, event in self.rows(self.sf):
            if key == getattr(self, "target", None):
                self.offset = len(self.lines)
                self.target = None
            for line in clean(text).splitlines():
                for part in textwrap.wrap(line, cols, replace_whitespace=False) or [""]:
                    self.lines.append((clipped(part, cols), event))
        self.offset = max(0, min(self.offset, len(self.lines) - size))
        header = f" Elide   /   {clean(self.title)}   ·   {self.offset + 1}/{len(self.lines)}"
        result = ["\033[H\033[2J\033[1;36m" + clipped(header, width - 1) + "\033[0m"]
        for i, (line, event) in enumerate(
            self.lines[self.offset : self.offset + size], self.offset
        ):
            prefix = "› " if i == self.cursor else "· " if event else "  "
            result.append(
                ("\033[7m" if i == self.cursor else "") + prefix + line + "\033[0m"
            )
        footer = " PgUp/Dn scroll   ^N/P choose   Enter activate   ^] quit   Other keys → Elide"
        return (
            "\r\n".join(result)
            + f"\033[{height};1H\033[2m"
            + clipped(footer, width - 1)
            + "\033[0m"
        ).encode()

    def input(self, data, height):
        if data in (b"\033[5~", b"\033[6~"):
            self.offset += (height - 2) * (1 if data == b"\033[6~" else -1)
            self.cursor = None
        elif data in (b"\x0e", b"\x10"):
            step = 1 if data == b"\x0e" else -1
            start = self.cursor if self.cursor is not None else self.offset - step
            for n in range(len(self.lines)):
                i = (start + step * (n + 1)) % len(self.lines)
                if self.lines[i][1]:
                    self.cursor = i
                    if not self.offset <= i < self.offset + height - 2:
                        self.offset = i
                    break
        elif (
            data == b"\r" and self.cursor is not None and self.cursor < len(self.lines)
        ):
            event = self.lines[self.cursor][1]
            self.cursor = None
            if event:
                return packet(b"e", sf=self.sf, **event)
        else:
            self.cursor = None
            return data
        return b""


def write(fd, data):
    while data:
        data = data[os.write(fd, data) :]


def run(command):
    if (
        not all(os.isatty(n) for n in (0, 1, 2))
        or os.getenv("TERM") == "dumb"
        or "--surface=off" in command
    ):
        os.execvp(command[0], command)
    old = termios.tcgetattr(0)
    pid, fd = pty.fork()
    if not pid:
        os.environ["ELIDE_TERN_SURFACE"] = "screen"
        try:
            os.execvp(command[0], command)
        except OSError as exc:
            print(exc, flush=True)
            os._exit(127)
    view = View()
    buf = bytearray()
    active = probing = False
    dimensions = None
    try:
        tty.setraw(0)
        while True:
            current = termios.tcgetwinsize(0)
            height, width = (max(3, current[0]), max(8, current[1]))
            dirty = dimensions != current
            if dirty:
                dimensions = current
                termios.tcsetwinsize(fd, current)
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
                    if verb is None:
                        if not probing:
                            write(1, body)
                        else:
                            for status in re.findall(
                                rb"\x1b\]7501;[^\x1b\x07]+(?:\x1b\\|\x07)", body
                            ):
                                write(1, status)
                        continue
                    probing = True
                    reply = view.receive(verb, body, width)
                    if reply:
                        write(fd, reply)
                    if view.sf and not active:
                        active = True
                        write(1, b"\033[?1049h\033[?25l")
                    dirty |= verb == b"f"
            if 0 in ready:
                data = os.read(0, 4096)
                if not data or data == b"\x1d":
                    os.killpg(pid, signal.SIGHUP)
                    break
                write(fd, view.input(data, height) if active else data)
                dirty = True
            if active and dirty:
                write(1, view.render(height, width))
    finally:
        termios.tcsetattr(0, termios.TCSADRAIN, old)
        if active:
            write(1, b"\033[0m\033[?25h\033[?1049l")
        os.close(fd)
        _, status = os.waitpid(pid, 0)
    result = os.waitstatus_to_exitcode(status)
    return result if result >= 0 else 128 - result
