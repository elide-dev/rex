"""Interactive elapsed-time flame chart for Chrome and OTLP spans."""

import os
import select
import termios
import tty

from graphics import Graphics, pixels
from report import tag, text
from surface import write


def tracks(rows):
    """Place overlapping siblings on separate tracks within their lane."""
    from heapq import heappush, heappop

    lanes = {}
    output = []
    for i, r in enumerate(rows):
        depths = lanes.setdefault(r["lane"], {})
        heap, levels = depths.setdefault(r["depth"], ([], []))
        if heap and heap[0][0] <= r["start"]:
            _, index = heappop(heap)
        else:
            index = len(levels)
            levels.append([])
        levels[index].append(i)
        heappush(heap, (r["start"] + r["duration"], index))
    for lane, depths in lanes.items():
        output.append((lane, [level for d in sorted(depths) for level in depths[d][1]]))
    return output


class Trace:
    def __init__(self, rows, name):
        self.rows = rows
        self.name = name
        self.selected = 0
        self.zoom = None
        self.total = max(r["start"] + r["duration"] for r in rows)
        self.lanes = tracks(rows)
        self.events = []

    def activate(self, event, follow):
        if event == "zoom":
            self.zoom = None if self.zoom is not None else self.selected
        else:
            self.selected = event
        return b""

    def input(self, data, h, follow):
        if data in (b"\r", b"z"):
            return self.activate("zoom", None)
        step = {
            b"j": 1,
            b"k": -1,
            b"\033[B": 1,
            b"\033[A": -1,
            b"g": -len(self.rows),
            b"G": len(self.rows),
        }.get(data, 0)
        if step:
            self.selected = min(len(self.rows) - 1, max(0, self.selected + step))
            self.zoom = None
        return b""

    def html(self):
        self.events = [*range(len(self.rows)), "zoom"]
        span = self.rows[self.selected]
        lo, duration = 0, self.total
        if self.zoom is not None:
            lo = self.rows[self.zoom]["start"]
            duration = self.rows[self.zoom]["duration"]
        duration = max(duration, 0.000001)
        head = tag(
            "div",
            "row between",
            tag(
                "div",
                "row",
                tag("span", "title", "Trace") + tag("span", "muted", text(self.name)),
            )
            + tag(
                "div",
                "button",
                "Reset zoom" if self.zoom is not None else "Zoom to span",
                f'data-id="{len(self.rows)}"',
            ),
        )
        ruler = tag(
            "div",
            "row between mono muted",
            "".join(
                tag("span", "", f"{lo + duration * i / 4:.2f} ms") for i in range(5)
            ),
        )
        chart = []
        for lane, levels in self.lanes:
            lines = []
            for level in levels:
                bars = []
                for i in level:
                    r = self.rows[i]
                    x = (r["start"] - lo) / duration
                    end = x + r["duration"] / duration
                    if end < 0 or x >= 1:
                        continue
                    left = max(0, x)
                    size = max(0, min(1, end) - left)
                    cls = "flame"
                    if r["category"].startswith("ERROR"):
                        cls += " failed"
                    if i == self.selected:
                        cls += " chosen"
                    attrs = f'data-id="{i}" style="left:{left * 100:.6f}%;width:{size * 100:.6f}%"'
                    bars.append(tag("div", cls, text(r["name"]), attrs))
                if bars:
                    lines.append(tag("div", "track", "".join(bars)))
            if lines:
                chart.append(
                    tag("div", "lane", tag("div", "muted", text(lane)) + "".join(lines))
                )
        facts = [
            ("Start", f"{span['start']:.3f} ms"),
            ("Duration", f"{span['duration']:.3f} ms"),
            ("Lane", span["lane"]),
            ("Detail", span["category"]),
        ]
        detail = tag(
            "div",
            "card",
            tag("div", "strong", text(span["name"]))
            + tag(
                "dl",
                "",
                "".join(
                    tag("dt", "", k) + tag("dd", "mono", text(v)) for k, v in facts if v
                ),
            ),
        )
        footer = f"{self.selected + 1} / {len(self.rows)} spans　　↑ ↓ select　　Enter zoom　　q close"
        return tag("main", "", head + ruler + "".join(chart) + detail) + tag(
            "footer", "", footer
        )


def show(rows, name):
    try:
        renderer = Graphics()
    except Exception:
        return False
    old = termios.tcgetattr(0)
    try:
        tty.setraw(0)
        write(1, b"\033[?1049h\033[?25l" + renderer.enable)
        trace = Trace(rows, name)
        previous = None
        while True:
            h, w = termios.tcgetwinsize(0)
            state = h, w, pixels(h, w), trace.selected, trace.zoom
            if previous != state or renderer.scroll or renderer.last is None:
                write(1, renderer.render(trace, h, w))
                previous = state
            if select.select([0], [], [], 0.15)[0]:
                data = os.read(0, 4096)
                if data in (b"", b"q", b"\033", b"\035", b"\003"):
                    return True
                motion = renderer.motion(data)
                if motion is not None:
                    write(1, motion)
                else:
                    renderer.input(trace, data, h, None)
    finally:
        termios.tcsetattr(0, termios.TCSADRAIN, old)
        write(1, renderer.disable + b"\033[?25h\033[?1049l")
        renderer.close()
