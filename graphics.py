"""Optional 2x report renderer for terminals supporting Kitty graphics."""

import base64
import fcntl
import importlib.util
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


def transmit(encoded, cols, rows, ident):
    """Chunk the browser’s base64 PNG directly into a double-buffered placement."""
    yield b"\033[?2026h\033[H"
    for i in range(0, len(encoded), 4096):
        cmd = f"a=T,f=100,i={ident},q=2,C=1,c={cols},r={rows}," if not i else ""
        more = int(i + 4096 < len(encoded))
        yield f"\033_G{cmd}m={more};".encode() + encoded[i : i + 4096] + b"\033\\"
    yield f"\033_Ga=d,d=I,i={3 - ident},q=2;\033\\\033[?2026l".encode()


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
                chromium_sandbox=True, executable_path=os.getenv("ELIDE_REX_CHROMIUM")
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
            self.page.evaluate("""() => {
              const scheme = matchMedia('(prefers-color-scheme: dark)');
              const set = () => document.documentElement.dataset.theme = scheme.matches ? 'dark' : 'light';
              set();
              scheme.addEventListener('change', set);
              return Promise.all(Array.from(document.fonts, font => font.load()));
            }""")
        except Exception:
            self.driver.stop()
            raise
        self.doc_scroll = []
        self.hover_changed = False
        self.last = None
        self.ident = 2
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
        if (
            state == self.last
            and not self.scroll
            and not self.hover_changed
            and not self.doc_scroll
        ):
            return b""
        if self.last is None or self.last[1:] != state[1:]:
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

        self.page.evaluate(
            """([html, delta, pointer, commands]) => {
              if (html !== null) {
                const old = document.querySelector('main');
                const active = old?.querySelector('.tab.active')?.dataset.tab;
                const filename=old?.querySelector('[data-source]')?.dataset.source;
                const choice = old?.querySelector('.report-choice.chosen')?.textContent;
                const regions = Array.from(old?.querySelectorAll('.scroll') || [], el => el.scrollTop);
                const topic=old?.querySelector('.help-nav .current')?.textContent;
                const selected = old?.querySelector('tr.current')?.dataset.row;
                const stop = old?.querySelector('.stop,.miss')?.textContent;
                const focused = old?.querySelector('[data-focus]')?.textContent;
                const top = old?.scrollTop || 0;
                document.body.innerHTML = html;
                for (const el of document.querySelectorAll('[data-fraction]')) {
                  const mark = coverageMark(Number(el.dataset.fraction), {low: .5, high: .8});
                  for (const [key, value] of Object.entries(mark)) el.style.setProperty(key, value);
                }
                const main = document.querySelector('main');
                const same = main.querySelector('.tab.active')?.dataset.tab === active;
                if (same && main.querySelector('.report-choice.chosen')?.textContent === choice) {
                  main.scrollTop = top;
                  main.querySelectorAll('.scroll').forEach((el,i) => el.scrollTop = regions[i] || 0);
                }
                const preview=main.querySelector('[data-source]');
                if (preview && preview.dataset.source!==filename) preview.scrollTop=0;
                for (const area of main.querySelectorAll('.navpane,.help-results')) {
                  const row=area.querySelector('.current');
                  if (row && (row.textContent!==topic || area.classList.contains('help-results')))
                    row.scrollIntoView({block:'nearest',container:'nearest'});
                }
                const focus = document.querySelector('[data-focus]');
                const current = main.querySelector('tr.current');
                if (focus && (!same || focus.textContent !== focused)) {
                  focus.scrollIntoView({block:'nearest'});
                } else if (!focus && current && (!same || current.dataset.row !== selected)) {
                  current.scrollIntoView({block:'nearest', container:'nearest'});
                }
                const mark = main.querySelector('.stop,.miss');
                const region = mark?.closest('.scroll');
                if (!focus && region && (!same || mark.textContent !== stop || selected !== current?.dataset.row))
                  region.scrollTop += mark.getBoundingClientRect().top
                    - region.getBoundingClientRect().top - region.clientHeight/2;
              }
              const doc=document.querySelector('.help-doc');
              if (doc) for (const cmd of commands) {
                const amount={'start':-doc.scrollHeight,'end':doc.scrollHeight,'page-down':doc.clientHeight*.9,'page-up':-doc.clientHeight*.9,'line-up':-30,'line-down':30};
                doc.scrollTop+=amount[cmd] || 0;
              }
              if (delta) {
                const region = pointer ? document.elementFromPoint(...pointer)?.closest('.scroll') : doc;
                const top = region?.scrollTop;
                if (region) region.scrollTop += delta;
                if (!region || region.scrollTop === top) document.querySelector('main').scrollTop += delta;
              }
            }""",
            [
                content if state != self.last else None,
                self.scroll,
                self.pointer,
                self.doc_scroll,
            ],
        )
        self.scroll = 0
        self.pointer = None
        self.hover_changed = False
        self.last = state
        return self.capture()

    def capture(self):
        _, h, w, x, y = self.last
        self.hover_changed = False
        # Capture the precise backing rectangle, without rounding to full cells.
        shot = self.cdp.send(
            "Page.captureScreenshot",
            dict(
                format="png",
                optimizeForSpeed=True,
                clip=dict(
                    x=0,
                    y=0,
                    width=x / self.scale,
                    height=y / self.scale,
                    scale=self.scale,
                ),
            ),
        )
        self.ident = 3 - self.ident
        return b"".join(transmit(shot["data"].encode("ascii"), w, h, self.ident))

    def hover(self, point):
        self.hover_changed |= self.page.evaluate(
            """([x,y]) => {
                      const prev = document.querySelector('[data-hover]');
                      const next = document.elementFromPoint(x,y)?.closest('[data-id],.line');
                      if ((prev || null) === (next || null)) return false;
                      prev?.removeAttribute('data-hover');
                      next?.setAttribute('data-hover','');
                      const title = document.querySelector('.coverage-caption');
                      if (title) title.textContent = next?.dataset.summary || 'Line coverage by file';
                      return true;
                    }""",
            point,
        )

    def motion(self, data):
        """Coalesce successive moves. A hover never changes Elide's layout."""
        if not self.last or not re.fullmatch(rb"(?:\033\[<35;\d+;\d+M)+", data):
            return None
        x, y = data.rsplit(b";", 2)[1:]
        self.hover([(int(x) - 0.5) * self.cell[0], (int(y[:-1]) - 0.5) * self.cell[1]])
        return self.capture() if self.hover_changed else b""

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
