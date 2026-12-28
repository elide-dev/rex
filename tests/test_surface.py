import json
import os
from pathlib import Path
import pty
import select
import shutil
import subprocess
import tempfile
import termios
import time
import unittest

from project import source
from surface import View, packet, packets

ROOT = Path(__file__).resolve().parents[1]


class SurfaceTests(unittest.TestCase):
    def test_notebook_picker(self):
        view = View()
        view.sf = "s"
        options = [
            dict(value="js", label="JavaScript"),
            dict(value="cel", label="CEL", detail="Expressions"),
        ]
        view.add(
            dict(
                id="menu",
                k="select",
                p=dict(
                    label="Language",
                    options=options,
                    value="js",
                    active="cel",
                    open=True,
                ),
            ),
            "s",
            None,
        )
        text = view.render(12, 80).decode()
        self.assertIn("Language  ·  JavaScript", text)
        self.assertIn("› CEL   Expressions", text)
        view.apply(["set", "menu", {"open": False}])
        self.assertNotIn("Expressions", view.render(12, 80).decode())
        view.add(dict(id="history", k="text", p=dict(text="old\n" * 30)), "s", None)
        view.add(
            dict(
                id="editor",
                k="editor",
                p=dict(text="42", prompt="js ❯ ", sendable=True),
            ),
            "s",
            None,
        )
        self.assertIn("js ❯ 42", view.render(10, 80).decode())
        view.input(b"\033[5~", 10)
        self.assertNotIn("js ❯ 42", view.render(10, 80).decode())

    def test_split_packets(self):
        buf = bytearray()
        output = []
        for byte in b"ok" + packet(b"q", q="hello"):
            buf.append(byte)
            output.extend(packets(buf))
        self.assertEqual(output, [(None, b"o"), (None, b"k"), (b"q", b'{"q":"hello"}')])
        self.assertFalse(buf)

    def test_frame(self):
        view = View()
        view.receive(b"o", b'{"id":"s1"}', 80)
        node = dict(
            k="col",
            id="root",
            c=[
                dict(k="button", id="r", p=dict(text="Rerun")),
                dict(k="text", id="a", p=dict(text="a🌱b")),
            ],
        )
        msg = json.dumps(
            dict(
                sf="s1",
                s=1,
                ops=[
                    ["add", "root", "s1", None, node],
                    ["splice", "a", 1, 2, "x"],
                    ["move", "a", "root", "r"],
                ],
            )
        ).encode()
        self.assertIsNone(view.receive(b"f", b"c=x;m=1;" + msg[:10], 80))
        self.assertIn(b'"ack"', view.receive(b"f", b"c=x;" + msg[10:], 80))
        view.render(12, 60)
        self.assertEqual(view.lines[0][0], "axb")
        view.input(b"\x0e", 12)
        self.assertIn(b'"act":"click"', view.input(b"\r", 12))
        view.apply(["del", "root"])
        self.assertFalse(view.nodes)

    def test_source_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder).resolve()
            (project / "outside").symlink_to(Path(__file__).resolve())
            with self.assertRaises(SystemExit):
                source(project, "outside")

    def test_pipe(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = Path(folder) / "elide"
            runtime.write_text("#!/bin/sh\nprintf 'raw output'\nexit 7\n")
            runtime.chmod(0o700)
            result = subprocess.run(
                [ROOT / "elide-rex", "test"],
                capture_output=True,
                env={**os.environ, "ELIDE_RUNTIME": str(runtime)},
            )
            self.assertEqual((result.stdout, result.returncode), (b"raw output", 7))

    @unittest.skipUnless(shutil.which("elide"), "Elide required")
    def test_live_surface(self):
        with tempfile.TemporaryDirectory() as folder:
            master, slave = pty.openpty()
            termios.tcsetwinsize(slave, (30, 100))
            with subprocess.Popen(
                [ROOT / "elide-rex", "help", "test"],
                cwd=folder,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                env={**os.environ, "TERM": "xterm-256color"},
            ) as proc:
                try:
                    end = time.monotonic() + 12
                    out = b""
                    while (
                        time.monotonic() < end
                        and b"Run tests, or only those" not in out
                    ):
                        if select.select([master], [], [], 0.2)[0]:
                            out += os.read(master, 65536)
                    self.assertIn(b"Run tests, or only those", out)
                    self.assertNotIn(b"\x1b_tsp;", out)
                    termios.tcsetwinsize(slave, (16, 42))
                    resized = b""
                    end = time.monotonic() + 3
                    while b"\x1b[16;1H" not in resized and time.monotonic() < end:
                        if select.select([master], [], [], 0.2)[0]:
                            resized += os.read(master, 65536)
                    self.assertIn(b"\x1b[16;1H", resized)
                    os.write(master, b"q")
                    end = time.monotonic() + 4
                    while proc.poll() is None and time.monotonic() < end:
                        if select.select([master], [], [], 0.1)[0]:
                            os.read(master, 65536)
                    self.assertEqual(proc.poll(), 0)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    os.close(slave)
                    os.close(master)


class LayoutTests(unittest.TestCase):
    def test_wrapped_controls_reorder(self):
        view = View()
        view.sf = "s"
        view.add(
            dict(
                k="row",
                id="tools",
                c=[
                    dict(k="button", id=k, p=dict(text=k))
                    for k in ("One", "Two", "Three")
                ],
            ),
            "s",
            None,
        )
        view.render(10, 60)
        self.assertEqual(view.positions, [0, 0, 0])
        view.input(b"\x0e", 10)
        view.input(b"\x0e", 10)
        view.apply(["move", "Three", "tools", "One"])
        view.render(10, 10)
        self.assertEqual(view.positions, [0, 1, 2])
        self.assertIn(b'"id":"Two"', view.input(b"\r", 10))

    def test_safe_cells(self):
        from rendering import clipped, cells

        self.assertEqual(clipped("é中👩‍💻x", 5), "é中👩‍💻")
        self.assertEqual(cells("é中👩‍💻"), 5)
        v = View()
        v.sf = "s"
        v.add(dict(k="text", id="a", p=dict(text="\033[2Jbad\x9d")), "s", None)
        self.assertNotIn(b"\033[2J", v.render(6, 30))
        self.assertNotIn(b"\033", v.scrollback())

    def test_code_marks_survive_wrap(self):
        from rendering import source_rows, width

        rows = list(
            source_rows(
                "k",
                dict(
                    text="return square(42)\nend",
                    start=34,
                    numbers=True,
                    marks=[dict(line=34, tone="pending")],
                ),
                15,
            )
        )
        self.assertIn("▶ 34", rows[0][0].text)
        self.assertGreater(len(rows), 2)
        self.assertTrue(all(width(r) == 15 for r in rows))
        self.assertEqual(rows[1][0].bg, "pending")
        self.assertIn("35", rows[-1][0].text)

    def test_run_picker_change(self):
        v = View()
        v.sf = "s"
        v.add(
            dict(
                k="select",
                id="runs",
                p=dict(
                    label="Run",
                    role="project-runs",
                    value="a",
                    options=[
                        dict(value="a", label="One"),
                        dict(value="b", label="Two"),
                    ],
                ),
            ),
            "s",
            None,
        )
        v.render(16, 70)
        v.input(b"\x0e", 16)
        self.assertFalse(v.input(b"\r", 16))
        v.render(16, 70)
        v.input(b"\033[B", 16)
        v.input(b"\033[B", 16)
        self.assertIn(b'"value":"b"', v.input(b"\r", 16))
        self.assertIsNone(v.menu)
