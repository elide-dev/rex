import base64
import os
import re
import struct
import unittest
from unittest.mock import patch

from graphics import Graphics, pixels, transmit
from report import Report
from surface import View


def sample():
    v = View()
    v.sf = "root"
    v.add(
        dict(
            k="col",
            id="main",
            c=[
                dict(
                    k="tabs",
                    id="tabs",
                    p=dict(
                        active="tests",
                        items=[
                            dict(id="tests", label="Tests"),
                            dict(id="output", label="Output"),
                        ],
                    ),
                ),
                dict(k="button", id="go", p=dict(text="Resume", keys=["f5"])),
                dict(k="button", id="disabled", p=dict(text="Pause", disabled=True)),
                dict(
                    k="table",
                    id="files",
                    p=dict(
                        cols=[
                            dict(id="file", head="File", grow=1),
                            dict(id="pct", head="Lines", mono=True, align="end"),
                        ],
                        selected="a",
                        rows=[dict(id="a", cells=dict(pct="66.6%", file="test.js"))],
                    ),
                ),
                dict(
                    k="code",
                    id="source",
                    p=dict(
                        text="return 1;\n</span><img src=x>",
                        start=23,
                        numbers=True,
                        marks=[dict(line=24, tone="error")],
                    ),
                ),
                dict(k="text", id="long", p=dict(text="long\n" * 100)),
            ],
        ),
        "root",
        None,
    )
    v.render(40, 100)
    return v


class ReportTests(unittest.TestCase):
    def test_safe_markup_and_events(self):
        r = Report(sample())
        html = r.html()
        self.assertIn("&lt;img", html)
        self.assertNotIn("<img", html)
        self.assertIn("line miss", html)
        self.assertIn(">24<", html)
        self.assertEqual([e["id"] for e in r.events], ["tabs", "tabs", "go", "files"])
        self.assertIn('class="current"', html)

    def test_graphical_focus_follows_visible_actions_without_cell_layout(self):
        v = sample()
        v.graphical = True
        v.size = 40
        with patch("surface.Layout", side_effect=AssertionError):
            Report(v).html()
            for _ in range(3):
                v.input(b"\x0e", 40)
            self.assertEqual(v.focused_event["id"], "go")
            v.nodes["tabs"][1]["hidden"] = True
            html = Report(v).html()
            self.assertIn('data-id="0" data-focus', html)
            self.assertEqual(v.cursor, 0)
            self.assertIn(b'"id":"go"', v.input(b"\r", 40))
            v.input(b"\x0e", 40)
            v.nodes["go"][1]["disabled"] = True
            self.assertNotIn("data-focus", Report(v).html())
            self.assertIsNone(v.cursor)

    def test_physical_pixels(self):
        with patch(
            "graphics.fcntl.ioctl",
            return_value=struct.pack("HHHH", 73, 118, 1652, 2044),
        ):
            self.assertEqual(pixels(73, 118), (1652, 2044))
            self.assertEqual(pixels(24, 80), (1280, 768))

    def test_chunks(self):
        chunks = list(transmit(b"x" * 4100, 80, 24, 1))
        self.assertIn(b"c=80,r=24,m=1;", chunks[1])
        self.assertIn(b"m=0;xxxx", chunks[2])
        self.assertIn(b"d=I,i=2", chunks[-1])

    @unittest.skipUnless(
        os.getenv("ELIDE_REX_TEST_GRAPHICS"), "optional Chromium renderer"
    )
    def test_live_report(self):
        import png

        g = Graphics()
        self.addCleanup(g.close)
        v = sample()
        # Exercise the actual Elements color function and token stylesheet.
        v.nodes["files"][1].update(
            role="coverage-files",
            rows=[
                dict(
                    id=str(i),
                    cells=dict(file=f"module{i}.js", lines=f"{i} / 100", pct=f"{i}%"),
                )
                for i in (0, 25, 50, 80, 90, 100)
            ],
        )
        with patch("graphics.pixels", return_value=(1652, 2044)):
            g.draw(v, 73, 118)
        marks = g.page.eval_on_selector_all(
            ".eld-coverage-tile",
            """els => els.map(e=>[
            e.style.getPropertyValue('--eld-coverage-mix'),getComputedStyle(e).backgroundColor])""",
        )
        self.assertEqual(
            [m[0] for m in marks],
            ["0.00%", "50.00%", "0.00%", "65.00%", "82.50%", "100.00%"],
        )
        self.assertEqual(len(set(m[1] for m in marks)), 6)
        self.assertFalse(g.page.locator("table").count())
        rect = g.page.locator(".tile").first.bounding_box()
        move = f"\033[<35;{int((rect['x'] + 12) / 7) + 1};{int((rect['y'] + 12) / 14) + 1}M".encode()
        self.assertTrue(g.motion(move * 10))
        self.assertEqual(g.motion(move), b"")
        self.assertIsNone(g.motion(move + b"j"))
        self.assertEqual(g.input(v, move + b"j", 73, None), b"j")
        self.assertIn("module0.js", g.page.locator(".coverage-caption").inner_text())
        self.assertIsNone(v.cursor)
        v.activate({"file_list": True}, None)
        g.draw(v, 73, 118)
        self.assertEqual(g.page.locator("table tr").count(), 7)
        self.assertFalse(g.page.locator(".tile").count())
        v = sample()
        for theme in ["light", "dark"]:
            with patch.dict(os.environ, ELIDE_REX_THEME=""):
                g.input(
                    v,
                    b"\033[?997;2n" if theme == "light" else b"\033[?997;1n",
                    40,
                    None,
                )
            self.assertEqual(
                g.page.evaluate("document.documentElement.dataset.theme"), theme
            )
            for w, h in [(118, 73), (44, 27), (80, 32)]:
                with patch("graphics.pixels", return_value=(14 * w, 28 * h)):
                    frame = g.draw(v, h, w)
                    self.assertFalse(g.draw(v, h, w))
                encoded = b"".join(re.findall(rb"m=[01];([A-Za-z0-9+/=]+)", frame))
                self.assertEqual(
                    struct.unpack(">II", base64.b64decode(encoded)[16:24]),
                    (w * 14, h * 28),
                )
                _, _, rows, _ = png.Reader(bytes=base64.b64decode(encoded)).asRGBA8()
                self.assertEqual(next(iter(rows))[3], 0)
                self.assertFalse(g.page.locator("img").count())
                self.assertFalse(
                    g.page.evaluate(
                        "document.querySelector('main').scrollWidth>innerWidth"
                    )
                )
                rect = g.page.locator(".button").first.bounding_box()
                click = f"\033[<0;{int((rect['x'] + 10) / 7) + 1};{int((rect['y'] + 10) / 14) + 1}M".encode()
                self.assertIn(b'"id":"go"', g.input(v, click, h, None))
                g.input(v, b"\033[6~", h, None)
                with patch("graphics.pixels", return_value=(14 * w, 28 * h)):
                    g.draw(v, h, w)
                self.assertGreater(
                    g.page.evaluate("document.querySelector('main').scrollTop"), 0
                )
                g.input(v, b"\033[5~", h, None)
                with patch("graphics.pixels", return_value=(14 * w, 28 * h)):
                    g.draw(v, h, w)


class TraceTests(unittest.TestCase):
    def test_overlap_zoom_and_lane_identity(self):
        from trace_report import Trace
        from workspace import trace_rows

        events = [
            dict(ph="X", ts=a, dur=b, name=name)
            for a, b, name in [
                (0, 2000, "outer"),
                (10, 200, "<first>"),
                (100, 500, "second"),
            ]
        ]
        trace = Trace(list(trace_rows(events, timing=True)), "example.json")
        self.assertEqual(trace.lanes[0][1], [[0], [1], [2]])
        self.assertIn("&lt;first&gt;", trace.html())
        trace.input(b"j", 20, None)
        trace.activate("zoom", None)
        self.assertIn("Reset zoom", trace.html())
