import gzip
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import workspace as ui
from editor import script
from inspector import Document


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.file = self.root / "first.kt"
        self.file.write_text("val i=0\n")

    def test_files(self):
        for i in range(42):
            (self.root / f"test{i}.py").touch()
        (self.root / "escape.py").symlink_to(Path(__file__).resolve())
        self.assertEqual(len(ui.page(self.root, ["files", "8"])["rows"]), 3)
        page = ui.page(self.root, ["files", "0", "FIRST"])
        self.assertEqual(page["rows"][0]["preview"], ["preview", "first.kt"])
        self.assertEqual(page["total"], 1)
        self.assertEqual(ui.location(self.root, "escape.py"), {})

    def test_reports(self):
        run = self.root / ".dev/reports/runs/abc"

        def write(kind, data):
            (run / kind).mkdir(parents=True)
            (run / kind / "report.json").write_text(json.dumps({kind: data}))

        write(
            "tests",
            dict(
                tests=[
                    dict(
                        name="one",
                        file="first.kt",
                        outcome="TEST_OUTCOME_FAILED",
                        suite=dict(items=["Suite"]),
                    )
                ]
            ),
        )
        self.assertIn("FAILED  Suite › one", list(ui.test_rows(self.root))[1]["title"])
        step = dict(
            label="compile",
            id="k",
            attempts=[dict(status="failed", intervals=[dict(startMs=5, endMs=8)])],
        )
        finding = dict(
            severity="FINDING_SEVERITY_ERROR",
            tool="kotlinc",
            path="first.kt",
            line=1,
            rule="a",
            message="bad type",
        )
        write(
            "build",
            dict(
                state="failed",
                timeline=dict(steps=[step]),
                diagnostics=dict(findings=dict(items=[finding])),
            ),
        )
        rows = list(ui.build_rows(self.root))
        self.assertEqual(rows[2]["open"][1], str(self.file))
        self.assertIn("3.00 ms", rows[3]["title"])

    def test_trace(self):
        events = [
            dict(ph="B", ts=0, name="outer"),
            dict(ph="X", ts=100, dur=250, name="inner"),
            dict(ph="X", ts=200, dur=55, tid=2, name="parallel"),
            dict(ph="E", ts=1000),
        ]
        rows = list(ui.trace_rows(events))
        self.assertTrue(rows[1]["title"].startswith("  inner"))
        self.assertTrue(rows[2]["title"].startswith("parallel"))
        span = dict(
            name="fetch", traceId="A", startTimeUnixNano="0", endTimeUnixNano="2000000"
        )
        self.assertIn(
            "2.00 ms",
            next(
                ui.trace_rows(
                    dict(resourceSpans=[dict(scopeSpans=[dict(spans=[span])])])
                )
            )["title"],
        )
        (self.root / "bad").write_text('[{"ph":"X"}]')
        with self.assertRaises(ValueError):
            ui.page(self.root, ["trace", "0", "", "bad"])

    def test_otlp_concurrency(self):
        def span(name, parent, start, end):
            return dict(
                traceId="x",
                spanId=name,
                parentSpanId=parent,
                name=name,
                startTimeUnixNano=start,
                endTimeUnixNano=end,
            )

        spans = [
            span("inner", "outer", 2, 5),
            span("parallel", "", 1, 8),
            span("outer", "", 0, 10),
        ]
        data = dict(resourceSpans=[dict(scopeSpans=[dict(spans=spans)])])
        path = self.root / "capture.json.gz"
        path.write_bytes(gzip.compress(json.dumps(data).encode()))
        rows = list(ui.panel(self.root, "trace", path.name))
        self.assertTrue(rows[1]["title"].startswith("parallel"))
        self.assertTrue(rows[2]["title"].startswith("  inner"))
        path.write_bytes(gzip.compress(bytes((16 << 20) + 1)))
        with self.assertRaises(ValueError):
            ui.load_trace(self.root, path)

    def test_devices(self):
        sim = dict(udid="boot", state="Booted", name="Phone")
        off = dict(udid="off", state="Shutdown", name="Phone")
        rows = list(
            ui.devices(
                "ios",
                dict(
                    simulators=[sim, off],
                    devices=[dict(name="Physical", identifier="usb")],
                ),
            )
        )
        self.assertEqual(rows[0]["run"], ["run", "--device=boot"])
        self.assertNotIn("run", rows[1])
        self.assertIn("--start", rows[1]["open"])
        self.assertNotIn("open", rows[2])
        rows = list(
            ui.devices(
                "android",
                dict(
                    avds=[dict(name="Pixel")],
                    devices=[dict(serial="D1", state="device")],
                ),
            )
        )
        self.assertIn("--start", rows[0]["open"])
        self.assertEqual(rows[1]["run"], ["run", "--device=D1"])

    def test_debug(self):
        debug = dict(state="running", variables=[dict(name="old", value="value")])
        self.assertEqual(len(list(ui.debug_rows(self.root, dict(debug=debug)))), 1)
        debug.update(
            state="stopped",
            frames=[dict(id=1, line=1, path="first.kt", name="work")],
            stop_epoch=2,
        )
        rows = list(ui.debug_rows(self.root, dict(debug=debug)))
        self.assertEqual(rows[2]["edit"][1], str(self.file))

    @unittest.skipUnless(shutil.which("vim"), "Vim required")
    def test_signs(self):
        path = self.root / "a.pkl"
        path.write_text('amends "elide:project.pkl"\nname = "example"\n')
        doc = Document(["a", "b"], {1: ("+", ""), 2: ("-", "")}, {2: ["error"]}, "")
        startup = self.root / "test.vim"
        startup.write_text(
            "\n".join(script(doc, 2, 1))
            + """
call assert_equal(2, line('.'))
call assert_equal(2,len(sign_getplaced(bufnr(),{'group':'Elide'})[0].signs))
normal! Atest
doautocmd TextChanged
call assert_equal(0,len(sign_getplaced(bufnr(),{'group':'Elide'})[0].signs))
undo
if !empty(v:errors) | cquit | endif
qa!
"""
        )
        subprocess.run(
            ["vim", "-u", "NONE", "-i", "NONE", "-es", "-S", startup, "--", path],
            check=True,
            timeout=5,
        )
