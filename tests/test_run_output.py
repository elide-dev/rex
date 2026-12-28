from contextlib import chdir
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from report import Report
from surface import View
from run_output import artifacts, timeline, outcomes


class OutputTests(unittest.TestCase):
    def test_run_scoping(self):
        with TemporaryDirectory() as tmp, chdir(tmp):
            root = Path.cwd()
            other = root / "progress.log"
            other.touch()
            v = View()
            v.sf = "sf"
            v.graphical = True
            v.add(
                dict(
                    k="col",
                    id="output",
                    p=dict(role="run-output"),
                    c=[dict(k="text", id="files", p=dict(key="reports"))],
                ),
                v.sf,
                None,
            )
            for name in ["a", "b"]:
                run = root / ".dev/reports/tests/tern" / ("run-" + name)
                run.mkdir(parents=True)
                log = run / "progress.log"
                log.write_text(
                    json.dumps(dict(type="step-started", step=name + "<test>", time=8))
                )
                spans = [dict(href=log.as_uri()), dict(href=other.as_uri())]
                v.apply(["set", "files", dict(spans=spans)])
                v.render(30, 80)
                v.activate({"report": "overview"}, None)
                report = Report(v)
                self.assertIn(name + "&lt;test&gt;", report.html())
                self.assertEqual(len(report.events), 2)
                v.activate(report.events[-1], None)
                self.assertIn("step-started", Report(v).html())
                log.unlink()
                log.symlink_to(other)
                self.assertFalse(artifacts(dict(spans=spans)))

    def test_timing_and_ambiguous_results(self):
        self.assertEqual(
            timeline(
                'log\n{"type":"step-started","step":"test","time":5}\n{"type":"step-finished","step":"test","time":8}'
            ),
            [[0, "test", 3, "", True]],
        )
        case = '# elide-test: {"version":1,"label":"test","status":"fail"}\n'
        self.assertEqual(outcomes(case)["test"], "Failed")
        self.assertFalse(outcomes(case * 2)["test"])
