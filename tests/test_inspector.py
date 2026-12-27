import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from inspector import BROKER, Document, coverage, totals
from surface import View, chart_rows, packets


@unittest.skipUnless(BROKER.is_file(), "Run make broker for native report validation")
class Reports(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.path = self.root / "calc.mjs"
        self.text = "// 👋\r\nreturn 42;\r\n"
        self.path.write_bytes(self.text.encode())
        self.reports = self.root / ".dev/reports"
        self.artifact = self.reports / "tests/tern/run-old/coverage.json"
        self.artifact.parent.mkdir(parents=True)
        self.file = dict(
            path="calc.mjs",
            engine="js",
            sourceDigest=dict(
                algorithm="sha256-utf16be",
                value=hashlib.sha256(self.text.encode("utf-16-be")).hexdigest(),
            ),
            lines=[
                dict(line=1, covered=True, branches={"covered": 1, "total": 2}),
                dict(line=2, covered=False),
            ],
        )
        self.save()

    def save(self):
        self.artifact.write_text(
            json.dumps(
                dict(
                    version=1,
                    complete=False,
                    files=[
                        self.file,
                        dict(
                            path="b.mjs",
                            engine="js",
                            lines=[dict(line=1, covered=True)],
                        ),
                    ],
                )
            )
        )

    def test_weighted_summary_and_partial(self):
        result = coverage(self.root)
        self.assertEqual(
            totals(result),
            "Incomplete · 2/3  66.7% lines · branches 1/2  50.0% (partial) · run-old",
        )
        self.assertNotIn("lines", result["files"][0])
        self.assertEqual(result["files"][0]["first_miss"], 2)
        doc = Document.load(self.root, self.path)
        self.assertEqual(doc.marks, {1: ("~", "1/2 branches"), 2: ("-", "")})
        self.path.write_text("new source")
        doc = Document.load(self.root, self.path)
        self.assertFalse(doc.marks)
        self.assertIn("changed", doc.status)

    def test_unverified(self):
        self.file.pop("sourceDigest")
        self.save()
        self.assertFalse(Document.load(self.root, self.path).marks)

    def test_corrupt_report(self):
        self.file["lines"][1]["line"] = 1
        self.save()
        with self.assertRaisesRegex(ValueError, "ordered"):
            coverage(self.root)
        self.assertEqual(len(Document.load(self.root, self.path).lines), 2)

    def test_diagnostics(self):
        directory = self.reports / "build/tern"
        (directory / "run-a").mkdir(parents=True)
        (directory / "latest").write_text("run-a\n")

        def item(code):
            return dict(
                path=str(self.path),
                line=2,
                severity="error",
                tool="javac",
                code=code,
                message="problem",
            )

        (directory / "run-a/diagnostics.json").write_text(
            json.dumps({"diagnostics": [item("A"), item("B")]})
        )
        self.assertEqual(
            Document.load(self.root, self.path).findings,
            {2: ["error javac A · problem", "error javac B · problem"]},
        )
        (directory / "latest").write_text("../run-a")
        self.assertFalse(Document.load(self.root, self.path).findings)


class Rendering(unittest.TestCase):
    def test_source_navigation(self):
        view = View()
        view.sf = "main"
        link = "elide://source?path=%2Fwork%2Ftest.js&line=2"
        view.add(
            dict(
                id="file",
                k="button",
                p=dict(text="Open", href=link, actions=dict(click="open")),
            ),
            "main",
            None,
        )
        view.add(
            dict(
                id="location",
                k="text",
                p=dict(spans=[dict(t="failure", href=link + "&col=7")]),
            ),
            "main",
            None,
        )
        view.render(20, 80)
        opened = []
        view.input(b"\x0f", 20, opened.append)
        view.input(b"\x0e", 20)
        view.input(b"\r", 20, opened.append)
        self.assertEqual(opened, [link + "&col=7", link])

    def test_status_splits(self):
        status = b"\033]7501;state=working:app=elide\033\\"
        buf = bytearray()
        messages = []
        for ch in status:
            buf.append(ch)
            messages.extend(packets(buf))
        self.assertEqual(messages, [(b"status", status)])

    def test_chart_keeps_peak_and_identity(self):
        points = [dict(id=str(i), y=50 if i == 3 else 0) for i in range(100)]
        rows = list(
            chart_rows("latency", dict(kind="scatter", points=points, yUnit="ms"), 24)
        )
        self.assertLessEqual(len(rows[1][1]), 20)
        self.assertIn("█", rows[1][1])
        self.assertIn("max 50ms", rows[2][1])
        self.assertEqual(rows[6][2], dict(ev="select", id="latency", item="3"))

    def test_scroll_output(self):
        view = View()
        view.receive(b"o", b'{"id":"a","mode":"flow"}', 50)
        view.add(dict(id="f", k="text", p=dict(text="first\nsecond\033[H")), "a", None)
        self.assertTrue(view.flow)
        self.assertEqual(view.scrollback(), b"first\r\nsecond [H\r\n")


class DebugView(unittest.TestCase):
    def test_paused_frame_validity(self):
        from paused import selected

        frame = dict(id=17, path="/project/file.js", line=3)
        local = dict(name="x", value="1")
        values = dict(stop_epoch=3, frame=17, path=frame["path"], variables=[local])
        debug = dict(
            state="stopped",
            selected_frame=17,
            stop_epoch=3,
            frames=[frame],
            locals=values,
        )
        self.assertEqual(selected(debug), (frame, [local]))
        self.assertEqual(selected(dict(debug, state="running")), (None, []))
        for change in [dict(frame=18), dict(stop_epoch=2), dict(path="/other")]:
            self.assertEqual(
                selected(dict(debug, locals=dict(values, **change))), (frame, [])
            )
        self.assertEqual(selected(dict(debug, selected_frame=19)), (None, []))

    def test_last_close_keeps_inline_failure(self):
        import os
        import pty
        import select
        import subprocess
        import termios
        import time
        import shutil

        if not shutil.which("elide"):
            self.skipTest("Elide required")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "elide.pkl").write_text(
                'amends "elide:project.pkl"\nname = "inline"\n'
            )
            (root / "bad.test.mjs").write_text(
                'import {test} from "node:test";test("example",()=>{throw Error("inline failure")});\n'
            )
            master, slave = pty.openpty()
            termios.tcsetwinsize(slave, (30, 120))
            binary = Path(__file__).resolve().parents[1] / "elide-rex"
            with subprocess.Popen(
                [binary, "test", "--surface=inline"],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                cwd=root,
                env={**os.environ, "TERM": "xterm-256color"},
            ) as child:
                try:
                    out = bytearray()
                    end = time.monotonic() + 12
                    while time.monotonic() < end:
                        if select.select([master], [], [], 0.15)[0]:
                            out.extend(os.read(master, 65536))
                        elif child.poll() is not None:
                            break
                    self.assertEqual(child.poll(), 1)
                    self.assertIn(b"\033[?1049l", out)
                    self.assertIn(b"inline failure", out.split(b"\033[?1049l")[-1])
                    self.assertNotIn(b"\033_tsp;", out)
                finally:
                    if child.poll() is None:
                        child.kill()
                    os.close(master)
                    os.close(slave)
