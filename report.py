"""Turn trusted TSP structure into a local report. Guest strings are text only."""

from html import escape
from functools import lru_cache
import re
from rendering import button_label, label, clean, syntax


def text(v):
    return escape(clean(label(v)))


def token(v):
    return v if isinstance(v, str) and v.replace("-", "").isalnum() else ""


def tag(kind, cls, content, attrs=""):
    return f'<{kind} class="{cls}" {attrs}>{content}</{kind}>'


def bar(p):
    parts = p.get("parts") or [dict(value=p.get("value", 0), token="accent")]
    inside = ""
    for part in parts:
        value = part.get("value")
        if isinstance(value, (float, int)) and 0 < value <= 1:
            inside += tag(
                "i", token(part.get("token")), "", f'style="width:{value * 100:.3f}%"'
            )
    return tag("div", "bar", inside)


@lru_cache(maxsize=12)
def highlight(source, lang, path):
    """Lex the entire excerpt to preserve multiline strings and comments."""
    lines = source.splitlines()
    if (lang or path) and len(source) < 64000:
        try:
            from pygments.lexers import get_lexer_by_name, get_lexer_for_filename
            from pygments.token import Name, Keyword, String, Number, Comment
            from pygments.util import ClassNotFound
        except ImportError:
            pass
        else:
            try:
                lexer = (
                    get_lexer_by_name(lang) if lang else get_lexer_for_filename(path)
                )
            except ClassNotFound:
                pass
            else:
                groups = (
                    (Comment, "muted"),
                    (Keyword, "violet"),
                    (String, "success"),
                    (Number, "pending"),
                    (Name.Function, "accent"),
                    (Name.Class, "type"),
                    (Name.Builtin, "type"),
                    (Name, "variable"),
                )
                out = [""]
                for _, kind, value in lexer.get_tokens_unprocessed(source):
                    tone = next(
                        (tone for group, tone in groups if kind in group), "base"
                    )
                    for index, part in enumerate(value.split("\n")):
                        if index:
                            out.append("")
                        if part:
                            out[-1] += tag("span", tone, text(part))
                return out[: len(lines)]
    return [
        "".join(tag("span", s.fg, text(s.text)) for s in syntax(line, "code"))
        for line in lines
    ]


def code(p):
    marks = {m["line"]: m.get("tone") for m in p.get("marks", []) if "line" in m}
    out = ""
    contents = highlight(
        label(p).expandtabs(4).replace("\r\n", "\n"),
        label(p.get("lang")),
        label(p.get("path")),
    )
    for n, content in enumerate(contents, int(p.get("start", 1))):
        tone = marks.get(n, "muted")
        bg = {"success": "hit", "pending": "stop", "error": "miss"}.get(tone, "")
        gutter = (
            tag("span", "num " + token(tone), ("→ " if bg == "stop" else "") + str(n))
            if p.get("numbers")
            else ""
        )
        out += tag(
            "div",
            "line " + bg,
            gutter + tag("span", "", content or " "),
            "data-center" if bg in ("stop", "miss") else "",
        )
    return tag("pre", "", out)


def article(p, action):
    from markdown_it import MarkdownIt

    def fence(src, lang, attrs):
        return "\n".join(highlight(src, lang, ""))

    md = MarkdownIt("commonmark", {"html": False, "highlight": fence}).enable("table")

    def link(tokens, idx, *_):
        href = tokens[idx].attrGet("href") or ""
        attrs = action({"href": href}) if href.startswith("elide://help?") else ""
        return f'<span class="doc-link" {attrs}>'

    md.renderer.rules["link_open"] = link
    md.renderer.rules["link_close"] = lambda *_: "</span>"
    md.renderer.rules["image"] = lambda tokens, i, *_: text(tokens[i].content)
    return md.render(label(p))


def partition(items, x=0, y=0, w=100, h=100):
    """Binary treemap. Split the longer axis close to half the measured lines."""
    if not items:
        return
    if len(items) == 1:
        yield items[0], x, y, w, h
        return
    total = sum(i[0] for i in items)
    n = 1
    size = items[0][0]
    while n < len(items) - 1 and abs(total - 2 * (size + items[n][0])) < abs(
        total - 2 * size
    ):
        size += items[n][0]
        n += 1
    if w * 2 >= h:
        cut = w * size / total
        yield from partition(items[:n], x, y, cut, h)
        yield from partition(items[n:], x + cut, y, w - cut, h)
    else:
        cut = h * size / total
        yield from partition(items[:n], x, y, w, cut)
        yield from partition(items[n:], x, y + cut, w, h - cut)


def quantity(value):
    m = re.fullmatch(r"([+]?[0-9.,]+)\s*(%|ms|s|µs)", label(value))
    if not m:
        return text(value)
    return text(m[1]) + tag("small", "unit", text(m[2]))


def coverage_map(rows, selected):
    files = []
    for r, attr in rows:
        cells = r["cells"]
        match = re.fullmatch(r"(\d+)\s*/\s*(\d+)", label(cells.get("lines")))
        if not match:
            continue
        covered, total = map(int, match.groups())
        if total and 0 <= covered <= total:
            files.append((total, covered, cells, attr))
    if not files:
        return ""
    tiles = []
    for (total, covered, cells, attr), x, y, w, h in partition(
        sorted(files, key=lambda i: -i[0])
    ):
        fraction = covered / total
        style = f"left:{x:.5f}%;top:{y:.5f}%;width:{w:.5f}%;height:{h:.5f}%"
        attr += f' data-fraction="{fraction}"'
        attr += f' data-summary="{text(cells["file"])} · {covered} of {total} lines · {total - covered} missed"'
        if cells is selected:
            attr += " data-current"
        tile = tag("span", "file", text(cells["file"]))
        if covered < total:
            tile += tag(
                "span",
                "value eld-coverage-ink" if fraction < 0.8 else "value",
                quantity(cells["pct"]),
            )
        tiles.append(
            tag(
                "div",
                "tile eld-coverage-mark eld-coverage-tile",
                tile,
                attr + f' style="{style}"',
            )
        )
    return tag("div", "treemap", "".join(tiles))


class Report:
    def __init__(self, view):
        self.v = view
        self.events = []
        self.focus_id = None

    def action(self, event):
        if not event:
            return ""
        index = len(self.events)
        if event == self.v.focused_event and self.focus_id is None:
            self.focus_id = index
        self.events.append(event)
        return f'data-id="{index}"' + (" data-link" if "href" in event else "")

    def destinations(self, actions):
        return tag(
            "span",
            "source-actions",
            "".join(
                tag("span", "destination", text(title), self.action(event))
                for title, event in actions
            ),
        )

    def spans(self, v):
        if isinstance(v, list):
            return "".join(self.spans(item) for item in v)
        if not isinstance(v, dict):
            return text(v)
        if v.get("dot"):
            return tag("span", token(v["dot"]), text(v))
        if "meter" in v:
            return bar(v["meter"])
        href = v.get("href", "")
        attr = self.action({"href": href}) if str(href).startswith("elide://") else ""
        return tag(
            "span",
            token(v.get("s")),
            self.spans(v["spans"]) if "spans" in v else text(v),
            attr,
        )

    def table(self, k, p):
        cols = list(p["cols"])
        if p.get("role") == "coverage-files" and not any(
            c["id"] == "lines" for c in cols
        ):
            cols.append(dict(id="lines", head="Lines", align="end"))

        coverage = p.get("role") == "coverage-files"
        tests = any(c["id"] == "status" for c in cols) and any(
            c["id"] == "name" for c in cols
        )
        if tests:
            cols = [c for c in cols if c["id"] != "share"]
        if coverage:
            cols = [c for c in cols if c["id"] != "meter"]

        def cells(r):
            out = ""
            for c in cols:
                cls = "end " if c.get("align") == "end" else ""
                if c.get("grow"):
                    cls += "grow "
                if r is not None and c.get("mono"):
                    cls += "mono"
                value = c.get("head", "") if r is None else r["cells"].get(c["id"], "")
                content = self.spans(value)
                if r and c["id"] in ("pct", "duration", "lines", "branches"):
                    cls = "value end"
                    content = quantity(value)
                if tests and c["id"] == "status" and r:
                    status = label(value)
                    symbol = {"Passed": "✓", "Failed": "×", "Skipped": "–"}.get(
                        status, ""
                    )
                    content = tag(
                        "span",
                        "error" if status == "Failed" else "muted",
                        symbol + " " + text(status),
                    )
                if tests and c["id"] == "file":
                    cls += " result-file"
                if r and c["id"] in ("name", "file", "frame"):
                    cls += " identifier"
                out += tag("th" if r is None else "td", cls, content)
            return out

        rows = tag("thead", "", tag("tr", "", cells(None)))
        entries = []
        for r in p.get("rows", []):
            ev = dict(ev="select", id=k, item=r["id"])
            attr = self.action(ev)
            entries.append((r, attr))
            rows += tag(
                "tr",
                "current" if r["id"] == p.get("selected") else "",
                cells(r),
                attr
                + (
                    f' data-reveal="{text(r["id"])}"'
                    if r["id"] == p.get("selected")
                    else ""
                ),
            )
        table = tag(
            "div",
            "scroll",
            tag("table", "", rows) if p.get("rows") else text(p.get("empty")),
        )

        if coverage and entries:
            selected = next(
                (r["cells"] for r, _ in entries if r["id"] == p.get("selected")), None
            )
            chart = coverage_map(entries, selected)
            if not chart:
                return table
            toggle = tag(
                "span",
                "coverage-toggle",
                "Show map" if self.v.file_list else f"List {len(entries)} files",
                self.action({"file_list": True}),
            )
            title = tag(
                "div",
                "row between",
                tag(
                    "span",
                    "coverage-caption",
                    "Line coverage by file",
                    'data-caption="Line coverage by file"',
                )
                + tag(
                    "span",
                    "row muted",
                    "0" + tag("i", "scale eld-coverage-scale", "") + "100%" + toggle,
                ),
            )
            return tag(
                "div", "eld-coverage", title + (table if self.v.file_list else chart)
            )
        return table

    def output(self, reports, children):
        from run_output import artifacts, choices, contents, outcomes, timeline

        files = artifacts(self.v.nodes[reports][1])
        if not files:
            return "".join(self.node(i) for i in children)
        active = self.v.output if self.v.output in files else "overview"
        controls = "".join(
            tag(
                "span",
                "report-choice" + (" chosen" if name == active else ""),
                title,
                self.action({"report": name})
                + (f' data-page="{text(name)}"' if name == active else ""),
            )
            for title, name in choices(files)
        )
        toolbar = tag("div", "row output-tools", controls)
        if active != "overview":
            try:
                raw = contents(files[active])
                if active == "coverage.json":
                    import json

                    raw = json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
                if active in ("progress.log", "coverage.json") and len(raw) < 64000:
                    detail = tag(
                        "pre", "output syntax", "\n".join(highlight(raw, "json", ""))
                    )
                else:
                    detail = tag("pre", "output", text(raw))
            except (OSError, ValueError, RecursionError):
                detail = tag(
                    "div",
                    "muted",
                    "Preview unavailable. Reports must be UTF-8 text up to 2 MiB.",
                )
            return toolbar + tag("div", "scroll report-preview", detail)
        console = "".join(
            self.node(i)
            for i in children
            if i != reports and self.v.nodes[i][0] != "empty"
        )
        try:
            spans = (
                timeline(contents(files["progress.log"]))
                if "progress.log" in files
                else []
            )
        except (OSError, ValueError):
            spans = []
        if console:
            console = tag("div", "console", tag("div", "strong", "Console") + console)
        if not spans:
            return toolbar + (
                console or "".join(self.node(i) for i in children if i != reports)
            )
        rows = ""
        results = {}
        if (
            "results.tap" in files
            and files["results.tap"].parent == files["progress.log"].parent
        ):
            try:
                results = outcomes(contents(files["results.tap"]))
            except (OSError, ValueError):
                pass
        for offset, name, duration, outcome, step in spans[-200:]:
            if step:
                outcome = results.get(name) or outcome
            status = "error" if outcome in ("failure", "Failed", "Aborted") else "muted"
            rows += tag(
                "tr",
                "step" if step else "task",
                tag("td", "value muted end", quantity(f"+{offset} ms"))
                + tag("td", "grow", text(name))
                + tag("td", status, text(outcome))
                + tag(
                    "td",
                    "value end",
                    quantity(f"{duration} ms") if duration is not None else "…",
                ),
            )
        title = (
            "Run activity" if len(spans) <= 200 else "Run activity · last 200 entries"
        )
        return (
            toolbar
            + console
            + tag(
                "div",
                "activity",
                tag("div", "strong", title)
                + tag("div", "scroll", tag("table", "", rows)),
            )
        )

    def node(self, k):
        kind, p = self.v.nodes[k]
        if p.get("hidden"):
            return ""
        role = token(p.get("role"))
        children = list(self.v.children.get(k, []))
        cls = token(kind) + " " + role
        body = attr = ""
        if role == "info-member":
            opener = next(
                (
                    i
                    for i in children
                    if self.v.nodes[i][1].get("role") == "info-member-open"
                ),
                None,
            )
            if opener:
                children.remove(opener)
                ev = next(self.v.rows(opener, descend=False))[2]
                return tag(
                    "div",
                    "member-row",
                    "".join(self.node(i) for i in children) + tag("span", "muted", "→"),
                    self.action(ev),
                )
        if role == "run-output":
            reports = next(
                (i for i in children if self.v.nodes[i][1].get("key") == "reports"),
                None,
            )
            if reports:
                return tag("div", "col test-output", self.output(reports, children))
        if role == "test-diagnostics":
            trace = [i for i in children if self.v.nodes[i][0] == "code"]
            if trace:
                body = "".join(self.node(i) for i in children if i not in trace)
                body += tag(
                    "div",
                    "trace-toggle muted",
                    "⌄ Hide stack trace" if self.v.trace_open else "› Stack trace",
                    self.action({"stack": True}),
                )
                if self.v.trace_open:
                    body += "".join(
                        tag("pre", "output", text(self.v.nodes[i][1])) for i in trace
                    )
                return tag("div", "col test-diagnostics", body)
        if role == "test-list":
            children = [i for i in children if self.v.nodes[i][1].get("key") != "about"]
        if kind == "md":
            return tag("article", "article", article(p, self.action))
        if kind == "breadcrumb":
            trail = []
            previous = None
            for item in p["items"]:
                if label(item) != previous:
                    trail.append(
                        tag(
                            "span",
                            "crumb",
                            text(item),
                            self.action(dict(ev="select", id=k, item=item["id"])),
                        )
                    )
                previous = label(item)
            body = "　›　".join(trail)
        elif role == "help-search":
            body = tag(
                "span", "search-text", text(p.get("text") or p.get("placeholder"))
            ) + tag("kbd", "", "/")
            attr = self.action({"search": True})
        elif kind == "section" and isinstance(p.get("head"), list):
            closed = self.v.collapsed(k)
            body = tag(
                "div",
                "nav-head",
                ("›　" if closed else "⌄　") + self.spans(p["head"]),
                self.action({"section": k}),
            )
            if closed:
                children = []
        elif kind == "section" and p.get("head") in children:
            head = p["head"]
            children.remove(head)
            body = self.node(head)
            cls += " col"
            if p.get("collapsible"):
                closed = self.v.collapsed(k)
                body = tag(
                    "div",
                    "row section-control",
                    ("›" if closed else "⌄") + body,
                    self.action({"section": k}),
                )
                if closed:
                    children = []
        elif kind == "empty":
            body = tag("span", "strong", text(p.get("title"))) + tag(
                "div", "muted", text(p.get("text"))
            )
        elif kind in ("ansi", "log", "pre"):
            raw = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", label(p))
            return tag("pre", "output", text(raw.strip("\n")))
        elif kind == "progress":
            body = tag("span", "muted", text(p.get("text"))) + bar(p)
        elif kind == "item":
            attr = self.action(dict(ev="select", id=self.v.parents[k], item=k))
            body = text(p.get("label"))
            if p.get("detail"):
                body += tag("div", "muted search-detail", text(p["detail"]))
            selected = self.v.nodes[self.v.parents[k]][1].get("selected", "")
            if selected and (
                selected == k or selected.rsplit(".", 1)[-1] == p.get("key")
            ):
                cls += " current"
                attr += f' data-reveal="{text(k)}"'
        elif kind == "text":
            body = self.spans(p)
        elif kind == "select" and role == "project-runs":
            choices = self.v.rows(k, descend=False)
            _, summary, ev = next(choices)
            body = tag("div", "select", text(summary) + "　⌄", self.action(ev))
            options = "".join(
                tag("div", "option", text(t), self.action(event))
                for _, t, event in choices
            )
            if options:
                body += tag("div", "choices scroll", options)
            cls = "picker"
        elif kind == "button":
            if actions := self.v.source_actions(p):
                return self.destinations(actions)
            ev = next(self.v.rows(k, descend=False))[2]
            attr = self.action(ev)
            cls += (
                " "
                + token(p.get("variant"))
                + (" disabled" if p.get("disabled") else "")
            )
            title, keys = button_label(p)
            body = text(title)
            if keys:
                body += tag("kbd", "", text(keys))
        elif kind == "badge":
            cls += " " + token(p.get("tone"))
            body = text(p)
        elif kind == "tabs":
            for i in p["items"]:
                ev = dict(ev="select", id=k, item=i["id"])
                body += tag(
                    "div",
                    "tab active" if i["id"] == p.get("active") else "tab",
                    text(i),
                    self.action(ev)
                    + (
                        f' data-page="{text(i["id"])}"'
                        if i["id"] == p.get("active")
                        else ""
                    ),
                )
        elif kind == "stats":
            for i in p["items"]:
                body += tag(
                    "div",
                    "stat",
                    tag("span", "muted", text(i["label"]))
                    + tag("b", token(i.get("tone")), quantity(i["value"]))
                    + tag("div", "sub", text(i.get("sub"))),
                )
        elif kind == "kv":
            if role == "test-duration":
                return tag(
                    "div",
                    "test-facts muted",
                    " · ".join(self.spans(i["v"]) for i in p["items"]),
                )
            return tag(
                "dl",
                "",
                "".join(
                    tag("dt", "", text(i["k"])) + tag("dd", "", self.spans(i["v"]))
                    for i in p["items"]
                ),
            )
        elif kind == "meter":
            return bar(p)
        elif kind == "code":
            return code(p)
        elif kind == "table" and p.get("cols"):
            return self.table(k, p)
        elif kind == "card":
            if role == "request-detail" and p.get("head") == "No request selected":
                return ""
            head = tag(
                "div",
                "row",
                text(p.get("head")) + tag("span", "meta", text(p.get("meta"))),
            )
            if role == "test-detail":
                for i in children[:]:
                    if self.v.nodes[i][1].get("role") == "test-actions":
                        children.remove(i)
                        head += self.node(i)
            if p.get("end") in children:
                children.remove(p["end"])
                head += self.node(p["end"])
            body = tag("div", "head", head)
        elif kind == "row" and p.get("justify") == "between":
            cls += " between"
        elif kind not in ("col", "row", "buttons", "scroll", "icon"):
            for _, value, event in self.v.rows(k, descend=False):
                body += tag("div", "text", text(value), self.action(event))
        if role == "help-doc":
            attr += " data-document"
        if p.get("key") == "navpane":
            cls += " scroll navpane"
        if p.get("key") == "frames-split":
            cls += " split"
        if role in ("test-layout", "coverage-layout"):
            cls = "col " + role
        if role == "test-layout" and any(
            self.v.nodes[i][1].get("role") == "test-diagnostics"
            for j in children
            for i in self.v.children.get(j, [])
        ):
            children.sort(key=lambda j: self.v.nodes[j][1].get("role") != "test-detail")
        return tag("div", cls, body + "".join(self.node(i) for i in children), attr)

    def html(self):
        self.focus_id = None
        self.v.sync_project()
        self.events = []
        main = "".join(
            self.node(k) for k in self.v.children.get(self.v.sf, []) if k != "dock"
        )
        if self.v.project_browser:
            main += self.v.project_browser.render(self)
        dock = self.node("dock") if "dock" in self.v.nodes else ""
        html = tag("main", "", main) + tag("footer", "", text(self.v.notice) or dock)
        if self.v.graphical:
            # The emitted order handles reordered children and omitted controls.
            # Guest text is escaped and cannot introduce attributes.
            self.v.bind(
                (0, "", self.events[int(i)])
                for i in re.findall(r' data-id="([0-9]+)"', html)
            )
        return html
