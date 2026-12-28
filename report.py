"""Turn trusted TSP structure into a local report. Guest strings are text only."""

from html import escape
import re
from rendering import label, clean, syntax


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


def code(p):
    marks = {m["line"]: m.get("tone") for m in p.get("marks", []) if "line" in m}
    out = ""
    for n, line in enumerate(
        label(p).expandtabs(4).splitlines(), int(p.get("start", 1))
    ):
        tone = marks.get(n, "muted")
        bg = {"success": "hit", "pending": "stop", "error": "miss"}.get(tone, "")
        gutter = (
            tag("span", "num " + token(tone), ("→ " if bg == "stop" else "") + str(n))
            if p.get("numbers")
            else ""
        )
        content = "".join(tag("span", s.fg, text(s.text)) for s in syntax(line, "code"))
        out += tag("div", "line " + bg, gutter + tag("span", "", content or " "))
    return tag("pre", "", out)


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
    m = re.fullmatch(r"([0-9.,]+)\s*(%|ms|s|µs)", label(value))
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
        self.focus = view.lines[view.cursor][1] if view.cursor is not None else None

    def action(self, event):
        if not event:
            return ""
        self.events.append(event)
        return (
            f'data-id="{len(self.events) - 1}"'
            + (" data-focus" if event == self.focus else "")
            + (" data-link" if "href" in event else "")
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
                if r and c["id"] in ("name", "file", "frame"):
                    cls += " identifier"
                out += tag("th" if r is None else "td", cls, content)
            return out

        rows = tag("thead", "", tag("tr", "", cells(None)))
        entries = []
        segments = []
        for r in p.get("rows", []):
            ev = dict(ev="select", id=k, item=r["id"])
            attr = self.action(ev)
            entries.append((r, attr))
            if tests:
                status = r["cells"].get("status")
                tone = (
                    token(status[0].get("s"))
                    if isinstance(status, list)
                    and status
                    and isinstance(status[0], dict)
                    else ""
                )
                segments.append(tag("div", "segment " + tone, "", attr))
            rows += tag(
                "tr",
                "current" if r["id"] == p.get("selected") else "",
                cells(r),
                attr + f' data-row="{text(r["id"])}"',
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
                tag("span", "coverage-caption", "Line coverage by file")
                + tag(
                    "span",
                    "row muted",
                    "0" + tag("i", "scale eld-coverage-scale", "") + "100%" + toggle,
                ),
            )
            return tag(
                "div", "eld-coverage", title + (table if self.v.file_list else chart)
            )
        if segments:
            return tag("div", "outcomes", "".join(segments)) + table
        return table

    def node(self, k):
        kind, p = self.v.nodes[k]
        if p.get("hidden"):
            return ""
        role = token(p.get("role"))
        children = list(self.v.children.get(k, []))
        cls = token(kind) + " " + role
        body = attr = ""
        if kind == "section" and p.get("head") in children:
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
            return tag("pre", "output", text(raw))
        elif kind == "progress":
            body = tag("span", "muted", text(p.get("text"))) + bar(p)
        elif kind == "item":
            attr = self.action(dict(ev="select", id=self.v.parents[k], item=k))
            body = text(p.get("label"))
            if self.v.nodes[self.v.parents[k]][1].get("selected") == k:
                cls += " current"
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
                return tag(
                    "div",
                    "source-actions",
                    "".join(
                        tag("span", "destination", text(title), self.action(event))
                        for title, event in actions
                    ),
                )
            ev = next(self.v.rows(k, descend=False))[2]
            attr = self.action(ev)
            cls += (
                " "
                + token(p.get("variant"))
                + (" disabled" if p.get("disabled") else "")
            )
            icon = {
                "open": "↗",
                "repeat": "↻",
                "play": "→",
                "pause": "∥",
                "stop": "□",
                "redo": "↷",
                "arrow-up": "↑",
                "arrow-down": "↓",
                "pin": "⌖",
            }.get(p.get("icon"), "")
            body = icon + " " + text(p.get("text") or p.get("aria") or p.get("title"))
            if p.get("keys"):
                body += tag(
                    "kbd", "", text("+".join(p["keys"]).replace("shift+", "⇧").upper())
                )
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
                    self.action(ev) + f' data-tab="{text(i["id"])}"',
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
            if p.get("end") in children:
                children.remove(p["end"])
                head += self.node(p["end"])
            body = tag("div", "head", head)
        elif kind == "row" and p.get("justify") == "between":
            cls += " between"
        elif kind not in ("col", "row", "buttons", "scroll", "icon"):
            for _, value, event in self.v.rows(k, descend=False):
                body += tag("div", "text", text(value), self.action(event))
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
        main = "".join(
            self.node(k) for k in self.v.children.get(self.v.sf, []) if k != "dock"
        )
        dock = self.node("dock") if "dock" in self.v.nodes else ""
        return tag("main", "", main) + tag("footer", "", text(self.v.notice) or dock)
