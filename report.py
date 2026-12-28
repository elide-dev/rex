"""Turn trusted TSP structure into a local report. Guest strings are text only."""

from html import escape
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
            tag("span", "num " + token(tone), ("▶ " if bg == "stop" else "") + str(n))
            if p.get("numbers")
            else ""
        )
        content = "".join(tag("span", s.fg, text(s.text)) for s in syntax(line, "code"))
        out += tag("div", "line " + bg, gutter + tag("span", "", content or " "))
    return tag("pre", "", out)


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

        def cells(r):
            out = ""
            for c in cols:
                cls = "end " if c.get("align") == "end" else ""
                if c.get("grow"):
                    cls += "grow "
                if r is not None and c.get("mono"):
                    cls += "mono"
                value = c.get("head", "") if r is None else r["cells"].get(c["id"], "")
                out += tag("th" if r is None else "td", cls, self.spans(value))
            return out

        rows = tag("thead", "", tag("tr", "", cells(None)))
        for r in p.get("rows", []):
            ev = dict(ev="select", id=k, item=r["id"])
            rows += tag(
                "tr",
                "current" if r["id"] == p.get("selected") else "",
                cells(r),
                self.action(ev),
            )
        return tag(
            "div",
            "scroll",
            tag("table", "", rows) if p.get("rows") else text(p.get("empty")),
        )

    def node(self, k):
        kind, p = self.v.nodes[k]
        if p.get("hidden"):
            return ""
        role = token(p.get("role"))
        children = list(self.v.children.get(k, []))
        cls = token(kind) + " " + role
        body = attr = ""
        if kind == "text":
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
                "play": "▶",
                "pause": "Ⅱ",
                "stop": "■",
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
                    self.action(ev),
                )
        elif kind == "stats":
            for i in p["items"]:
                body += tag(
                    "div",
                    "stat",
                    tag("span", "muted", text(i["label"]))
                    + tag("b", token(i.get("tone")), text(i["value"]))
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
        if role in ("coverage-layout", "test-layout") or p.get("key") == "frames-split":
            cls += " split"
        return tag("div", cls, body + "".join(self.node(i) for i in children), attr)

    def html(self):
        main = "".join(
            self.node(k) for k in self.v.children.get(self.v.sf, []) if k != "dock"
        )
        dock = self.node("dock") if "dock" in self.v.nodes else ""
        return tag("main", "", main) + tag("footer", "", text(self.v.notice) or dock)
