from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from project_view import ProjectBrowser, PAGE
from surface import View
from report import Report


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.root = Path.cwd()
        (self.root / "elide.pkl").write_text('name = "example"')

    def test_page_and_file_boundary(self):
        for i in range(PAGE + 1):
            (self.root / f"{i}.js").touch()
        (self.root / "node_modules").mkdir()
        (self.root / "escape").symlink_to(self.root.parent)
        view = ProjectBrowser(self.root)
        self.assertEqual(len(view.entries), PAGE + 2)
        view.activate("next")
        self.assertEqual(view.page, 1)
        view.activate("entry:escape")
        view.activate("entry:..")
        self.assertEqual(view.directory, self.root)

    def test_project_navigation(self):
        folder = self.root / "source"
        folder.mkdir()
        (folder / "main.js").write_text("const name = '<script>'")
        v = View()
        v.graphical = True
        v.sf = "sf"
        v.add(
            dict(id="root", k="text", p=dict(role="info-title", title=str(self.root))),
            "sf",
            None,
        )
        for target in ("entry:source", "entry:main.js"):
            v.render(40, 90)
            report = Report(v)
            report.html()
            event = {"project": target}
            self.assertIn(event, report.events)
            self.assertIn(event, [ev for _, ev in v.lines])
            v.activate(event, None)
        v.render(40, 90)
        html = Report(v).html()
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("VS Code", html)
        with patch("project_view.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = b'{"dependencies":["zod"]}'
            v.activate({"project": "model"}, None)
            self.assertIn("zod", Report(v).html())
            self.assertEqual(run.call_args.kwargs["cwd"], self.root)
        v.activate({"project": "up"}, None)
        self.assertEqual(v.project_browser.directory, self.root)
