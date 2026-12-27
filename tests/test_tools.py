import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import project


class Tools(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "elide.pkl").touch()

    def invoke(self, **data):
        return project.tool("broker", "state", self.root, "runtime", data)

    @patch("project.request")
    def test_scoped(self, call):
        for data in (
            dict(op="summary", binding="x"),
            dict(op="coverage_page", limit=201),
            dict(op="debug_takeover"),
        ):
            with self.assertRaises(ValueError):
                self.invoke(**data)
        call.assert_not_called()
        call.side_effect = ["lease", ValueError("gone"), {}]
        with self.assertRaises(ValueError):
            self.invoke(op="debug_snapshot")
        self.assertTrue(call.call_args_list[1].kwargs["compact"])
        call.assert_called_with("broker", "state", "project_detach", binding="lease")

    @patch("project.request")
    def test_sdk_cleanup(self, call):
        call.side_effect = [{"session": "sdk"}, ValueError("unavailable"), {}]
        with self.assertRaises(ValueError):
            project.discover("broker", "state", self.root)
        call.assert_called_with("broker", "state", "close", session="sdk")
