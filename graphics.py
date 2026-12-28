"""Optional 2x report renderer for terminals supporting Kitty graphics."""

import base64
import fcntl
import importlib.util
from math import ceil
from typing import NamedTuple
import struct
import termios
import os
from pathlib import Path
import re
from report import Report


def enabled():
    mode = os.getenv("ELIDE_REX_GRAPHICS", "auto")
    return mode == "1" or (
        mode == "auto"
        and os.getenv("REX_BLOCK")
        and importlib.util.find_spec("playwright") is not None
    )


ASSETS = Path(__file__).resolve().parent / "third_party/components"


def stylesheet():
    """Read only local design assets. Standalone installs retain CSS fallbacks."""
    root = Path(__file__).resolve().parent
    components = Path(
        os.getenv("ELIDE_REX_COMPONENTS", root.parent / "elide-components")
    )
    tokens = components / "packages/tokens"
    css = (ASSETS / "tokens.css").read_text()
    for name in ("inter", "geist", "google-sans-flex", "jetbrains-mono"):
        for parent in (root / ".dev/graphics/fonts", tokens, components):
            font = (
                parent
                / "node_modules/@fontsource-variable"
                / name
                / "files"
                / f"{name}-latin-wght-normal.woff2"
            )
            if font.is_file():
                family = {
                    "inter": "Inter",
                    "geist": "Geist",
                    "google-sans-flex": "Google Sans Flex",
                    "jetbrains-mono": "JetBrains Mono",
                }[name]
                data = base64.b64encode(font.read_bytes()).decode()
                css += f"@font-face{{font-family:'{family} Variable';font-weight:100 900;src:url(data:font/woff2;base64,{data}) format('woff2')}}"
                break
    return (
        css + (root / "report.css").read_text() + (ASSETS / "coverage.css").read_text()
    )


def placement(encoded, cols, rows, ident, top, left=0):
    """A Kitty placement in terminal cells, with an exact backing-pixel PNG."""
    yield f"\033[{top + 1};{left + 1}H".encode()
    for i in range(0, len(encoded), 4096):
        cmd = f"a=T,f=100,i={ident},q=2,C=1,c={cols},r={rows}," if not i else ""
        more = int(i + 4096 < len(encoded))
        yield f"\033_G{cmd}m={more};".encode() + encoded[i : i + 4096] + b"\033\\"


class Rect(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int

    def overlaps(self, other):
        x, y, r, b = other
        return x < self.right and r > self.left and y < self.bottom and b > self.top


def tiles(rows, cols, width, height, scale, region):
    """Carve out the largest scrollport. Keep sidebars and toolbars independent."""
    if height % rows or width % cols:
        yield Rect(0, 0, cols, rows)
        return

    def bands(left, top, right, bottom):
        if right > left:
            for row in range(top, bottom, 10):
                yield Rect(left, row, right, min(row + 10, bottom))

    if not region:
        yield from bands(0, 0, cols, rows)
        return
    x, y, r, b = region
    dx, dy = width / cols / scale, height / rows / scale
    left, top = max(0, int(x / dx)), max(0, int(y / dy))
    right, bottom = min(cols, ceil(r / dx)), min(rows, ceil(b / dy))
    # Merge narrow gutters to avoid tiny edge placements.
    if left < 6:
        left = 0
    if cols - right < 6:
        right = cols
    if left >= right or top >= bottom or right - left == cols:
        yield from bands(0, 0, cols, rows)
        return
    yield from bands(0, 0, cols, top)
    yield from bands(0, top, left, bottom)
    yield Rect(left, top, right, bottom)
    yield from bands(right, top, cols, bottom)
    yield from bands(0, bottom, cols, rows)


class ImageGrid:
    """Retain unchanged tiles and swap changed placements in a single frame."""

    def __init__(self):
        self.images = {}
        self.geometry = None
        self.region = None

    def paint(self, geometry, scale, dirty, capture):
        rows, cols, width, height = geometry
        current = {}
        chunks = []
        damage = (
            None
            if dirty is None
            else [tuple(v * scale for v in rect) for rect in dirty]
        )
        for index, tile in enumerate(tiles(*geometry, scale, self.region)):
            left, top, right, bottom = tile
            bounds = Rect(
                left * width // cols,
                top * height // rows,
                right * width // cols,
                bottom * height // rows,
            )
            old = self.images.get(index)
            same = old and old[0] == tile and self.geometry == geometry
            if same and damage is not None and not any(map(bounds.overlaps, damage)):
                current[index] = old
                continue
            png = capture(bounds)
            if same and old[2] == png:
                current[index] = old
                continue
            base = 2 * index + 1
            ident = base + int(bool(old and old[1] == base))
            current[index] = tile, ident, png
            chunks.extend(placement(png, right - left, bottom - top, ident, top, left))
        for index, (_, ident, _) in self.images.items():
            if index not in current or current[index][1] != ident:
                chunks.append(f"\033_Ga=d,d=I,i={ident},q=2;\033\\".encode())
        self.images, self.geometry = current, geometry
        if not chunks:
            return b""
        return b"".join([b"\033[?2026h", *chunks, b"\033[H\033[?2026l"])


def pixels(rows, cols):
    """Rex puts backing pixels (including display scale) in the PTY winsize."""
    try:
        height, width, x, y = struct.unpack(
            "HHHH", fcntl.ioctl(0, termios.TIOCGWINSZ, b"\0" * 8)
        )
        if (rows, cols) == (height, width) and x and y:
            return x, y
    except OSError:
        pass
    return cols * 16, rows * 32


class Graphics:
    enable = b"\033[?1003h\033[?1006h\033[?2031h\033[?996n"
    disable = b"\033[?1003l\033[?1006l\033[?2031l"

    def __init__(self):
        from playwright.sync_api import sync_playwright

        self.driver = sync_playwright().start()
        try:
            self.browser = self.driver.chromium.launch(
                # Headless captures are demand driven. Do not wait for virtual vsync.
                args=["--disable-frame-rate-limit", "--disable-gpu-vsync"],
                chromium_sandbox=True,
                executable_path=os.getenv("ELIDE_REX_CHROMIUM"),
            )
            self.scale = 2
            self.page = self.browser.new_page(
                device_scale_factor=1,
                color_scheme=os.getenv("ELIDE_REX_THEME", "dark"),
            )
            self.cdp = self.page.context.new_cdp_session(self.page)
            self.cdp.send(
                "Emulation.setDefaultBackgroundColorOverride",
                {"color": {"r": 0, "g": 0, "b": 0, "a": 0}},
            )
            self.page.set_default_timeout(3000)
            self.page.set_content(
                """<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; font-src data:">"""
            )
            self.page.add_style_tag(content=stylesheet())
            self.page.evaluate((ASSETS / "coverage.js").read_text())
            self.page.evaluate(Path(__file__).with_name("renderer.js").read_text())
        except Exception:
            self.driver.stop()
            raise
        self.doc_scroll = []
        self.dirty = []
        self.last = None
        self.grid = ImageGrid()
        self.focus = None
        self.events = []
        self.scroll = 0
        self.pointer = None

    def close(self):
        self.driver.stop()

    def draw(self, view, h, w):
        view.width, view.size = w, h
        self.doc_scroll, view.doc_scroll = view.doc_scroll, []
        return self.render(Report(view), h, w)

    def render(self, report, h, w):
        content = report.html()
        self.events = report.events
        x, y = pixels(h, w)
        state = content, h, w, x, y
        focus = getattr(report, "focus_id", None)
        if (
            state == self.last
            and not self.scroll
            and self.dirty == []
            and self.focus == focus
            and not self.doc_scroll
        ):
            return b""
        reset = self.last is None or self.last[1:] != state[1:]
        if reset:
            # A CSS pixel is a point on Retina displays. Keep the physical
            # output exact even when an odd pixel is left at the right edge.
            self.scale = 2 if y / h >= 22 else 1
            self.cell = (x / w / self.scale, y / h / self.scale)
            self.page.set_viewport_size(
                dict(
                    width=(x + self.scale - 1) // self.scale,
                    height=(y + self.scale - 1) // self.scale,
                )
            )

        ranges, region = self.page.evaluate(
            "args => viewport.update(args)",
            [
                content if state != self.last else None,
                focus,
                self.scroll,
                self.pointer,
                self.doc_scroll,
                reset,
            ],
        )
        if ranges is None:
            self.grid.region = region
        self.invalidate(ranges)
        self.scroll = 0
        self.doc_scroll = []
        self.pointer = None
        self.focus = focus
        self.last = state
        return self.capture()

    def invalidate(self, ranges):
        if ranges is None:
            self.dirty = None
        elif self.dirty is not None:
            self.dirty.extend(ranges)

    def capture(self):
        result = self.grid.paint(self.last[1:], self.scale, self.dirty, self.snapshot)
        self.dirty = []
        return result

    def snapshot(self, bounds):
        left, top, right, bottom = bounds
        return self.cdp.send(
            "Page.captureScreenshot",
            dict(
                format="png",
                optimizeForSpeed=True,
                clip=dict(
                    x=left / self.scale,
                    y=top / self.scale,
                    width=(right - left) / self.scale,
                    height=(bottom - top) / self.scale,
                    scale=self.scale,
                ),
            ),
        )["data"].encode("ascii")

    def hover(self, point):
        self.invalidate(self.page.evaluate("point => viewport.hover(point)", point))

    def motion(self, data):
        """Coalesce successive moves. A hover never changes Elide's layout."""
        if not self.last or not re.fullmatch(rb"(?:\033\[<35;\d+;\d+M)+", data):
            return None
        x, y = data.rsplit(b";", 2)[1:]
        self.hover([(int(x) - 0.5) * self.cell[0], (int(y[:-1]) - 0.5) * self.cell[1]])
        return self.capture() if self.dirty != [] else b""

    def input(self, view, data, h, follow):
        for scheme in re.findall(rb"\x1b\[\?997;([12])n", data):
            if not os.getenv("ELIDE_REX_THEME"):
                self.page.emulate_media(
                    color_scheme="light" if scheme == b"2" else "dark"
                )
                self.page.evaluate(
                    "document.documentElement.dataset.theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'"
                )
                self.last = None
        data = re.sub(rb"\x1b\[\?997;[12]n", b"", data)
        if not data:
            return b""
        if data in (b"\033[5~", b"\033[6~"):
            self.scroll = (
                max(1, h - 5) * self.cell[1] * (1 if data == b"\033[6~" else -1)
            )
            return b""
        if b"\033[<" in data:
            keys = re.sub(rb"\033\[<\d+;\d+;\d+[mM]", b"", data)
            for button, x, y in re.findall(rb"\033\[<(\d+);(\d+);(\d+)M", data):
                point = [(int(x) - 0.5) * self.cell[0], (int(y) - 0.5) * self.cell[1]]
                if button in (b"64", b"65"):
                    self.pointer = point
                    self.scroll += 48 if button == b"65" else -48
                if button == b"35":
                    self.hover(point)
                if button != b"0":
                    continue
                index = self.page.evaluate(
                    "([x,y])=>document.elementFromPoint(x,y)?.closest('[data-id]')?.dataset.id",
                    point,
                )
                if index is not None:
                    event = self.events[int(index)]
                    return view.activate(event, follow) + (
                        view.input(keys, h, follow) if keys else b""
                    )
            return view.input(keys, h, follow) if keys else b""
        return view.input(data, h, follow)
