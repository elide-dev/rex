"""Local Compose gallery. Keep the private session URL out of terminal history."""

import base64
import json
import os
import re
import select
import shutil
import subprocess
import sys
import termios
import tty

from rendering import clean, clipped


def endpoint(text):
    url = json.loads(text).get("url", "")
    match = re.fullmatch(r"(http://127\.0\.0\.1:[0-9]{1,5})/[a-f0-9]{64}/", url)
    if not match:
        raise ValueError("Expected a local Elide preview session")
    return url.replace("http:", "ws:", 1) + "events", match[1]


def pixels(data, cols, rows, pointer=None):
    import png
    import zlib

    raw = base64.b64decode(data, validate=True)
    reader = png.Reader(bytes=raw)
    try:
        reader.preamble()
        if (
            reader.width * reader.height > 16_777_216
            or max(reader.width, reader.height) > 16384
        ):
            raise ValueError("Oversized preview")
        width, height, scanlines, _ = reader.asRGBA8()
        scale = min(1, min(cols, 320) / width, min(rows * 2, 320) / height)
        w, h = max(1, int(width * scale)), max(1, int(height * scale))
        offsets = [4 * (x * width // w) for x in range(w)]
        rgb = []
        for i, scan in enumerate(scanlines):
            if i == len(rgb) * height // h:
                rgb.append([tuple(scan[j : j + 3]) for j in offsets])
        if len(rgb) != h:
            raise ValueError("Incomplete preview")
    except (png.Error, zlib.error) as exc:
        raise ValueError("Invalid preview PNG") from exc
    for y in range(0, h, 2):
        line = []
        for x in range(w):
            if (
                pointer
                and x == int(pointer[0] * w)
                and y // 2 == int(pointer[1] * h) // 2
            ):
                line.append("\033[97;41m+")
                continue
            fg = rgb[y][x]
            bg = rgb[min(y + 1, h - 1)][x]
            line.append("\033[38;2;%d;%d;%d;48;2;%d;%d;%dm▀" % (*fg, *bg))
        yield "".join(line) + "\033[0m"


class Gallery:
    def __init__(self):
        self.epoch = None
        self.ids = []
        self.frames = {}
        self.status = "Connecting…"
        self.cursor = 0
        self.live = set()
        self.pos = [0.5, 0.5]

    def pointer(self, key):
        if not self.ids or self.ids[self.cursor] not in self.live:
            return []
        card = self.frames.get(self.ids[self.cursor])
        if not card or not card.get("data") or card.get("error"):
            return []
        if key in (b"w", b"a", b"s", b"d"):
            axis = 0 if key in (b"a", b"d") else 1
            self.pos[axis] = max(
                0,
                min(
                    0.99999, self.pos[axis] + (0.025 if key in (b"d", b"s") else -0.025)
                ),
            )
        if key == b" ":
            return [
                dict(
                    type="pointer",
                    action=action,
                    id=card["id"],
                    x=int(self.pos[0] * card["width"]),
                    y=int(self.pos[1] * card["height"]),
                )
                for action in ("down", "up")
            ]
        return []

    def update(self, msg):
        kind = msg["type"]
        if kind in ("invalidate", "reset", "gallery"):
            if kind != "gallery" or self.epoch != msg["epoch"]:
                self.frames.clear()
            self.epoch = msg["epoch"]
            self.live = set(msg.get("live", []))
            self.ids = msg.get("ids", [])[:64]
            self.frames = {k: v for k, v in self.frames.items() if k in self.ids}
            self.cursor = min(self.cursor, max(0, len(self.ids) - 1))
        elif kind == "image" and msg["epoch"] == self.epoch:
            image = msg["image"]
            if image["id"] in self.ids:
                self.frames[image["id"]] = image
                if (
                    sum(len(v.get("data") or "") for v in self.frames.values())
                    > 64 << 20
                ):
                    raise ValueError("Preview gallery exceeds 64 MiB")
        elif kind == "status":
            self.status = msg["phase"] + "  " + (msg.get("message") or "")

    def draw(self, size):
        cols, rows = size

        def safe(value):
            return clipped(clean(str(value)).replace("\n", " "), max(1, cols - 1))

        card = self.frames.get(self.ids[self.cursor], {}) if self.ids else {}
        lines = [
            safe("Compose  /  " + self.status),
            safe(
                f"{self.cursor + 1 if self.ids else 0}/{len(self.ids)}   "
                + card.get("name", "")
            ),
            safe(card.get("error") or card.get("detail", "")),
        ]
        if card.get("data") and rows > 5 and cols > 1:
            pointer = self.pos if card.get("id") in self.live else None
            lines.extend(pixels(card["data"], cols - 1, rows - 5, pointer))
        lines.append(safe("j/k cards   wasd aim   Space tap   r refresh   q stop"))
        return "\033[H\033[2J" + "\r\n".join(lines)


def show(command):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Open previews in a terminal")
    try:
        from websockets.sync.client import connect
        from websockets.exceptions import WebSocketException
        import png  # noqa: F401
    except ImportError:
        raise ValueError("Install PyPNG and websockets from scripts/requirements.txt")
    result = subprocess.run(command, capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError(
            "Compose failed. Check ELIDE_REX_KOMODO, the project and JDK 17+."
        )
    url, origin = endpoint(result.stdout)
    gallery = Gallery()
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        with connect(
            url, origin=origin, proxy=None, max_size=24 << 20, close_timeout=1
        ) as ws:
            tty.setcbreak(fd)
            sys.stdout.write("\033[?1049h\033[?25l")
            ws.send(json.dumps(dict(type="visibility", hidden=False)))
            previous = None
            dirty = True
            try:
                while True:
                    size = shutil.get_terminal_size()
                    if dirty or previous != size:
                        sys.stdout.write(gallery.draw(size))
                        sys.stdout.flush()
                        previous, dirty = size, False
                    if select.select([fd], [], [], 0)[0]:
                        key = os.read(fd, 1)
                        if not key or key in (b"q", b"\x1b"):
                            break
                        if key in (b"w", b"a", b"s", b"d", b" "):
                            for event in gallery.pointer(key):
                                ws.send(json.dumps(event))
                            dirty = True
                        if key == b"r":
                            ws.send('{"type":"refresh"}')
                        if gallery.ids and key in (b"j", b"k"):
                            gallery.cursor = (
                                gallery.cursor + (1 if key == b"j" else -1)
                            ) % len(gallery.ids)
                            dirty = True
                    try:
                        gallery.update(json.loads(ws.recv(timeout=0.1)))
                        dirty = True
                    except TimeoutError:
                        pass
            finally:
                ws.send('{"type":"stop"}')
    except (WebSocketException, OSError):
        raise ValueError("Compose session disconnected") from None
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write("\033[0m\033[?25h\033[?1049l")
        sys.stdout.flush()
