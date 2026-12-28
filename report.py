"""Turn trusted TSP structure into a local report. Guest strings are text only."""

from html import escape
from functools import lru_cache
import re
from rendering import Element, button_label, label, clean, syntax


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
    html, links = markdown(label(p))

    # Only generated tags match. Markdown HTML is disabled and code is escaped.
    def bind(match):
        return '<span class="doc-link" ' + action({"href": links[int(match[1])]}) + ">"

    return (
        re.sub(r'<span class="doc-link" data-ref="(\d+)">', bind, html)
        if links
        else html
    )


@lru_cache(maxsize=4)
def markdown(source):
    """Reuse parsed articles across scroll and focus changes. Event IDs are frame-local."""
    from markdown_it import MarkdownIt

    links = []

    def fence(src, lang, attrs):
        return "\n".join(highlight(src, lang, ""))

    md = MarkdownIt("commonmark", {"html": False, "highlight": fence}).enable("table")

    def link(tokens, idx, *_):
        href = tokens[idx].attrGet("href") or ""
        attrs = ""
        if href.startswith("elide://help?"):
            attrs = f'data-ref="{len(links)}"'
            links.append(href)
        return f'<span class="doc-link" {attrs}>'

    md.renderer.rules["link_open"] = link
    md.renderer.rules["link_close"] = lambda *_: "</span>"
    md.renderer.rules["image"] = lambda tokens, i, *_: text(tokens[i].content)
    return md.render(source), tuple(links)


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

    def table(self, el):
        if not el.table:
            return self.fallback(el)
        k, p = el.key, el.props
        cols = el.columns()
        coverage = el.role == "coverage-files"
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

    def children(self, keys):
        return "".join(self.node(key) for key in keys)

    def container(self, el, body="", attrs="", *, extra="", children=None):
        """Apply layout once, including to custom headings and controls."""
        p = el.props
        kind = "col" if el.split else token(el.kind)
        layout = {"navpane": "scroll navpane", "frames-split": "split"}.get(
            p.get("key")
        )
        if el.role == "help-doc":
            attrs += " data-document"
        cls = " ".join(
            filter(
                None,
                (
                    kind,
                    token(el.role),
                    layout,
                    extra,
                    "between" if p.get("justify") == "between" else "",
                ),
            )
        )
        return tag(
            "div",
            cls,
            body + self.children(el.children if children is None else children),
            attrs,
        )

    def fallback(self, el):
        body = "".join(
            tag("div", "text", text(value), self.action(event))
            for _, value, event in self.v.rows(el.key, descend=False)
        )
        return self.container(el, body)

    def raw(self, el):
        raw = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", label(el.props))
        return tag("pre", "output", text(raw.strip("\n")))

    def section(self, el):
        head, toggle, children = el.section(self.v)
        if head is None:
            return self.container(el)
        inline = isinstance(head, list)
        title = self.spans(head) if inline else self.node(head)
        if toggle:
            indicator = "›" if self.v.collapsed(el.key) else "⌄"
            title = tag(
                "div",
                "nav-head" if inline else "row section-control",
                indicator + ("　" if inline else "") + title,
                self.action(toggle),
            )
        return self.container(
            el, title, extra="" if inline else "col", children=children
        )

    def card(self, el):
        p = el.props
        head = tag(
            "div", "row", text(p.get("head")) + tag("span", "meta", text(p.get("meta")))
        )
        end = [
            i
            for i in el.children
            if i == p.get("end") or self.v.nodes[i][1].get("role") == "test-actions"
        ]
        return self.container(
            el,
            tag("div", "head", head + self.children(end)),
            children=[i for i in el.children if i not in end],
        )

    def item(self, el):
        p = el.props
        parent = self.v.parents[el.key]
        attr = self.action(dict(ev="select", id=parent, item=el.key))
        body = text(p.get("label"))
        if p.get("detail"):
            body += tag("div", "muted search-detail", text(p["detail"]))
        selected = self.v.nodes[parent][1].get("selected", "")
        current = selected and (
            selected == el.key or selected.rsplit(".", 1)[-1] == p.get("key")
        )
        if current:
            attr += f' data-reveal="{text(el.key)}"'
        return self.container(el, body, attr, extra="current" if current else "")

    def picker(self, el):
        choices = self.v.rows(el.key, descend=False)
        _, summary, ev = next(choices)
        body = tag("div", "select", text(summary) + "　⌄", self.action(ev))
        options = "".join(
            tag("div", "option", text(t), self.action(event)) for _, t, event in choices
        )
        return tag(
            "div",
            "picker",
            body + (tag("div", "choices scroll", options) if options else ""),
        )

    def button(self, el):
        p = el.props
        if actions := self.v.source_actions(p):
            return self.destinations(actions)
        ev = next(self.v.rows(el.key, descend=False))[2]
        variant = token(p.get("variant")) + (" disabled" if p.get("disabled") else "")
        title, keys = button_label(p)
        body = text(title) + (tag("kbd", "", text(keys)) if keys else "")
        return self.container(el, body, self.action(ev), extra=variant)

    def choices(self, el):
        crumb = el.kind == "breadcrumb"
        parts = []
        for item, event, active in el.choices():
            attr = self.action(event)
            if crumb:
                parts.append(tag("span", "crumb", text(item), attr))
            else:
                if active:
                    attr += f' data-page="{text(item["id"])}"'
                parts.append(
                    tag("div", "tab active" if active else "tab", text(item), attr)
                )
        return self.container(el, ("　›　" if crumb else "").join(parts))

    def stats(self, el):
        return self.container(
            el,
            "".join(
                tag(
                    "div",
                    "stat",
                    tag("span", "muted", text(i["label"]))
                    + tag("b", token(i.get("tone")), quantity(i["value"]))
                    + tag("div", "sub", text(i.get("sub"))),
                )
                for i in el.props["items"]
            ),
        )

    def facts(self, el):
        return tag(
            "dl",
            "",
            "".join(
                tag("dt", "", text(i["k"])) + tag("dd", "", self.spans(i["v"]))
                for i in el.props["items"]
            ),
        )

    def empty(self, el):
        return self.container(
            el,
            tag("span", "strong", text(el.props.get("title")))
            + tag("div", "muted", text(el.props.get("text"))),
        )

    def search(self, el):
        p = el.props
        return self.container(
            el,
            tag("span", "search-text", text(p.get("text") or p.get("placeholder")))
            + tag("kbd", "", "/"),
            self.action({"search": True}),
        )

    def member(self, el):
        opener = next(
            (
                i
                for i in el.children
                if self.v.nodes[i][1].get("role") == "info-member-open"
            ),
            None,
        )
        if not opener or self.v.nodes[opener][1].get("hidden"):
            return self.container(el)
        ev = next(self.v.rows(opener, descend=False))[2]
        body = self.children(i for i in el.children if i != opener)
        return tag(
            "div", "member-row", body + tag("span", "muted", "→"), self.action(ev)
        )

    def diagnostics(self, el):
        trace = [
            i
            for i in el.children
            if self.v.nodes[i][0] == "code" and not self.v.nodes[i][1].get("hidden")
        ]
        if not trace:
            return self.container(el)
        body = self.children(i for i in el.children if i not in trace)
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
        return self.container(el, body, children=[])

    def results(self, el):
        children = el.children
        if any(
            self.v.nodes[i][1].get("role") == "test-diagnostics"
            for j in children
            for i in self.v.children.get(j, ())
        ):
            children = sorted(
                children, key=lambda j: self.v.nodes[j][1].get("role") != "test-detail"
            )
        return self.container(el, children=children)

    def output(self, el):
        from run_output import render

        reports = next(
            (i for i in el.children if self.v.nodes[i][1].get("key") == "reports"), None
        )
        if not reports:
            return self.container(el)
        return tag("div", "col test-output", render(self, reports, el.children))

    # Explicit dispatch keeps guest-provided kinds away from Python attributes.
    primitives = dict.fromkeys(
        ("row", "col", "buttons", "scroll", "icon"), container
    ) | {
        "section": section,
        "card": card,
        "item": item,
        "button": button,
        "tabs": choices,
        "segmented": choices,
        "breadcrumb": choices,
        "stats": stats,
        "kv": facts,
        "empty": empty,
        "log": raw,
        "ansi": raw,
        "pre": raw,
        "md": lambda self, e: tag("article", "article", article(e.props, self.action)),
        "text": lambda self, e: self.container(e, self.spans(e.props)),
        "badge": lambda self, e: self.container(
            e, text(e.props), extra=token(e.props.get("tone"))
        ),
        "progress": lambda self, e: self.container(
            e, tag("span", "muted", text(e.props.get("text"))) + bar(e.props)
        ),
        "meter": lambda self, e: bar(e.props),
        "code": lambda self, e: code(e.props),
        "table": table,
    }
    # Elide roles compose the same primitives, independent of the active command.
    roles = {
        "help-search": search,
        "info-member": member,
        "run-output": output,
        "project-runs": picker,
        "test-diagnostics": diagnostics,
        "test-layout": results,
        "test-list": lambda self, e: self.container(
            e,
            children=[
                i for i in e.children if self.v.nodes[i][1].get("key") != "about"
            ],
        ),
        "test-duration": lambda self, e: tag(
            "div",
            "test-facts muted",
            " · ".join(self.spans(i["v"]) for i in e.props["items"]),
        ),
        "request-detail": lambda self, e: (
            "" if e.props.get("head") == "No request selected" else self.card(e)
        ),
    }

    def node(self, key):
        el = Element(self.v, key)
        if el.props.get("hidden"):
            return ""
        render = self.roles.get(el.role) or self.primitives.get(
            el.kind, Report.fallback
        )
        return render(self, el)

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
