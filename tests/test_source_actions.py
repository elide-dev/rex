import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from source_actions import command, github
from surface import View
from report import Report


class Sources(unittest.TestCase):
    def test_destination_events(self):
        v = View()
        v.sf = "s"
        url = "elide://source?path=example.js&line=42"
        v.add(
            dict(
                id="open",
                k="button",
                p=dict(
                    href=url,
                    text="Open in Elide source",
                    role="coverage-source",
                    actions=dict(click="open"),
                ),
            ),
            "s",
            None,
        )
        with (
            patch.dict(os.environ, {"EDITOR": "", "VISUAL": ""}),
            patch("source_actions.shutil.which", return_value="/usr/bin/vim"),
        ):
            v.render(24, 80)
            r = Report(v)
            html = r.html()
            self.assertNotIn("Elide source", html)
            self.assertIn("VS Code", html)
            self.assertIn("Edit", html)
            self.assertEqual(r.events, [ev for _, ev in v.lines if ev])
            calls = []
            v.activate(r.events[-1], lambda *args: calls.append(args))
            self.assertEqual(calls, [(url, "vscode")])
            self.assertEqual(command("a b", "4", "2"), ["code", "--goto", "a b:4:2"])
        with patch.dict(os.environ, {"VISUAL": "nvim -f"}):
            self.assertEqual(command("/tmp/a b", "2"), ["nvim", "-f", "+2", "/tmp/a b"])

    def test_github(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()

            def git(*args):
                return subprocess.check_output(
                    ["git", "-C", tmp, *args], text=True
                ).strip()

            git("init", "-q")
            path = root / "test #1.js"
            path.touch()
            git("add", ".")
            git(
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.org",
                "commit",
                "--no-gpg-sign",
                "-qm",
                "test",
            )
            git("remote", "add", "origin", "git@github.com:some/project.git")
            self.assertEqual(
                github(root, path, "7"),
                f"https://github.com/some/project/blob/{git('rev-parse', 'HEAD')}/test%20%231.js#L7",
            )
            git(
                "remote", "set-url", "origin", "https://github.com.example.org/test/foo"
            )
            self.assertIsNone(github(root, path))
