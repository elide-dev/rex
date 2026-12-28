import unittest
from importlib.util import find_spec

from report import Report, article
from surface import View


class HelpTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("markdown_it"), "optional Markdown renderer")
    def test_doc(self):
        html = article(
            {
                "text": """# Project

| Command | Purpose |
| --- | --- |
| `info` | Read |

<img src=x> ![alt](http://example.com/image)
[unsafe](javascript:run)

~~~js
const x = '<script>';
~~~"""
            },
            lambda e: "",
        )
        self.assertIn("<table>", html)
        self.assertNotIn("<img", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("href=", html)

    def test_help_section(self):
        v = View()
        v.sf = "root"
        v.graphical = True
        v.add(
            dict(
                k="section",
                id="sec",
                p=dict(head=[{"t": "Topics"}], collapsible=True, collapsed=True),
                c=[
                    dict(
                        k="list",
                        id="nav",
                        p=dict(selected="nav.p1"),
                        c=[
                            dict(
                                k="item",
                                id="main.nav.p1",
                                p=dict(key="p1", label="Project"),
                            )
                        ],
                    )
                ],
            ),
            "root",
            None,
        )
        v.render(40, 80)
        self.assertNotIn("Project", Report(v).html())
        v.activate({"section": "sec"}, None)
        v.render(40, 80)
        self.assertIn("current", Report(v).html())
        v.apply(["scroll", "main.body.page.doc", "page-down"])
        self.assertEqual(v.doc_scroll, ["page-down"])
        self.assertEqual(v.activate({"search": True}, None), b"/")
