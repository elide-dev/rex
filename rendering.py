"""Cell-based layout for Elide surfaces. Only the final paint pass emits VT."""

from dataclasses import dataclass, replace
from itertools import zip_longest
import re
import unicodedata


def label(value):
    if isinstance(value, list):
        return "".join(map(label, value))
    if isinstance(value, dict):
        return next(
            (
                label(value[k])
                for k in ("t", "spans", "text", "label", "value", "title", "name")
                if k in value
            ),
            "",
        )
    return "" if value is None else str(value)


def clean(text):
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", " ", text)


def clusters(text):
    """Keep accents, emoji modifiers, flags and joined emoji on one line."""
    group = ""
    size = 0
    for ch in text:
        regional = "🇦" <= ch <= "🇿"
        if unicodedata.category(ch) in ("Mn", "Me", "Cf") or "🏻" <= ch <= "🏿":
            group += ch
            if ch == "\ufe0f" and size:
                size = 2
        elif group.endswith("\u200d") or (
            regional and len(group) == 1 and "🇦" <= group <= "🇿"
        ):
            group += ch
            size = 2
        else:
            if group:
                yield group, size
            group = ch
            size = (
                2 if regional or unicodedata.east_asian_width(ch) in ("W", "F") else 1
            )
    if group:
        yield group, size


def cells(text):
    return len(text) if text.isascii() else sum(n for _, n in clusters(text))


def clipped(text, cols):
    if text.isascii():
        return text[: max(0, cols)]
    result = []
    for group, n in clusters(text):
        if n > cols:
            break
        result.append(group)
        cols -= n
    return "".join(result)


# Opaque pairs keep Rex's surrounding theme from changing text contrast.
INK = dict(
    rule="424651",
    base="fcfbfe",
    muted="9a99a0",
    dim="8295af",
    title="ffffff",
    strong="f5f8ff",
    accent="c4b5fd",
    key="c4b5fd",
    path="c4b5fd",
    success="83af91",
    error="f87171",
    pending="e5c07b",
    warning="e5c07b",
    violet="6cb0ff",
    dark="101825",
)
PAPER = dict(
    base="0a0a10",
    panel="0e0d15",
    button="1e1d26",
    active="241d38",
    error="361e27",
    pending="382c18",
    success="14201b",
    focus="c4b5fd",
    code="141419",
)


def rgb(mode, value):
    return str(mode) + ";2;" + ";".join(str(n) for n in bytes.fromhex(value))


@dataclass(frozen=True)
class Span:
    text: str
    fg: str = "base"
    bg: str = "base"
    event: dict | None = None
    key: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "text", clean(self.text).replace("\n", " "))

    @property
    def width(self):
        return cells(self.text)


def width(line):
    return sum(s.width for s in line)


def pad(line, w, bg="base", right=False):
    blank = [Span(" " * (w - width(line)), bg=bg)]
    return blank + line if right else line + blank


def fit(line, w):
    if width(line) <= w:
        return line
    out = []
    for s in line:
        if s.width >= w:
            if w > 0:
                out.append(replace(s, text=clipped(s.text, w - 1) + "…"))
            break
        out.append(s)
        w -= s.width
    return out


def wrap(line, w):
    row = []
    left = w
    for s in line:
        text = s.text
        while cells(text) > left:
            part = clipped(text, left)
            if " " in part.strip() and text[len(part)] != " ":
                part = part[: part.rfind(" ") + 1]
            if not part and not row:
                part = text[:1]
            if part:
                row.append(replace(s, text=part))
            yield row
            row = []
            left = w
            text = text[len(part) :]
        if text:
            row.append(replace(s, text=text))
        left -= cells(text)
    if row or not line:
        yield row


def pack(groups, w, gap=1):
    """Flow whole controls together, wrapping a group only when necessary."""
    row = []
    for group in groups:
        if not group:
            continue
        if row and width(row) + gap + width(group) > w:
            yield row
            row = []
        if width(group) > w:
            yield from wrap(group, w)
        else:
            if row:
                row.append(Span(" " * gap))
            row += group
    if row:
        yield row


def paint(line, w, focus):
    pieces = []
    last = None
    for s in pad(fit(line, w), w):
        if not s.text:
            continue
        fg, bg = s.fg, s.bg
        if focus and s.event == focus:
            fg, bg = "dark", "focus"
        style = (fg, bg)
        if style != last:
            pieces.append(
                "\033["
                + ";".join(
                    (
                        "7" if bg == "focus" else "27",
                        "1" if fg in ("title", "strong", "key", "dark") else "22",
                        "39"
                        if bg in ("button", "focus", "active")
                        or (
                            bg == "base"
                            and fg
                            in ("base", "title", "strong", "key", "accent", "path")
                        )
                        else rgb(38, INK.get(fg, INK["base"])),
                        "49"
                        if bg in ("base", "button", "focus", "active")
                        else rgb(48, PAPER.get(bg, PAPER["base"])),
                    )
                )
                + "m"
            )
            last = style
        pieces.append(s.text)
    return "".join(pieces) + "\033[0m"


def meter(p, w):
    parts = p.get("parts") or [dict(value=p.get("value", 0), token="accent")]
    pos = 0
    total = 0
    for part in parts:
        value = part.get("value")
        if not isinstance(value, (float, int)) or not 0 < value <= 1:
            continue
        total += value
        end = min(w, round(total * w))
        yield Span(
            "━" * (end - pos),
            part.get("token", "accent"),
        )
        pos = end
    yield Span("─" * (w - pos), "dim")


# Lex individual source lines only. The runtime owns line numbers and marks.
TOKEN = re.compile(
    r"""(?P<muted>//.*|\#.*)|(?P<success>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`[^`]*`)"""
    r"|(?P<violet>\b(?:import|from|export|function|class|let|var|const|return|if|else|for|while|new|throw|async|await|fun|val|def|in|as|try|catch|true|false|null)\b)"
    r"|(?P<pending>\b\d+(?:\.\d+)?\b)|(?P<accent>\b\w+(?=\s*\())"
)


def syntax(text, bg):
    start = 0
    for match in TOKEN.finditer(text):
        if match.start() > start:
            yield Span(text[start : match.start()], "base", bg)
        yield Span(match.group(), match.lastgroup, bg)
        start = match.end()
    if start < len(text):
        yield Span(text[start:], "base", bg)


def source_rows(k, p, w):
    start = int(p.get("start", 1))
    lines = (
        label(p.get("text") or p.get("source") or p.get("value") or p.get("content"))
        .expandtabs(4)
        .splitlines()
    )
    digits = len(str(start + len(lines) - 1))
    marks = {
        mark["line"]: mark.get("tone") for mark in p.get("marks", []) if "line" in mark
    }
    numbered = p.get("numbers") and w >= digits + 7
    gutter = digits + 6 if numbered else 0
    for n, text in enumerate(lines, start):
        tone = marks.get(n, "dim")
        bg = tone if tone in ("pending", "error", "success") else "code"
        sign = {"success": "+", "pending": "→", "error": "−", "warning": "~"}.get(
            tone, " "
        )
        tokens = (
            list(syntax(text, bg))
            if numbered or p.get("lang")
            else [Span(text, "base", bg)]
        )
        for i, part in enumerate(list(wrap(tokens, w - (gutter or 1))) or [[]]):
            prefix = []
            if numbered:
                prefix = [
                    Span(
                        " " + sign + " " + str(n).rjust(digits) + " │"
                        if not i
                        else " " * (gutter - 2) + "│",
                        tone,
                        bg,
                        key=k,
                    )
                ]
            yield pad(prefix + [Span(" ", bg=bg, key=k)] + part, w, bg)


class Layout:
    def __init__(self, view, height):
        self.v = view
        self.height = height

    def table(self, k, p, w):
        rows = p.get("rows", [])
        cols = list(p["cols"])
        if not rows:
            return [[Span(label(p.get("empty")), "muted")]]
        if (
            p.get("role") == "coverage-files"
            and not any(c["id"] == "lines" for c in cols)
            and w >= 36
        ):
            cols.insert(1, dict(id="lines", head="Lines", align="end", priority=6))

        def value(r, c):
            return r["cells"].get(c["id"], {})

        def natural(c):
            return max(
                [cells(label(c.get("head")))]
                + [
                    12 if isinstance(v, dict) and "meter" in v else cells(label(v))
                    for v in (value(r, c) for r in rows)
                ]
            )

        sizes = [natural(c) for c in cols]
        gap = 2 if w >= 46 else 1
        while cols:
            flex = next((i for i, c in enumerate(cols) if c.get("grow")), 0)
            sizes[flex] += w - 2 - sum(sizes) - gap * (len(cols) - 1)
            if sizes[flex] >= 8 or len(cols) == 1:
                break
            i = min(
                (j for j in range(len(cols)) if j != flex),
                key=lambda j: cols[j].get("priority", 0),
            )
            cols.pop(i)
            sizes.pop(i)
        result = []
        if p.get("role") == "coverage-files" and self.v.graphical:
            result.append([Span("Files", "accent", event={"file_list": True}, key=k)])
        for r in [None, *rows]:
            selected = r is not None and r["id"] == p.get("selected")
            bg = "base" if r is None else "active" if selected else "base"
            event = dict(ev="select", id=k, item=r["id"]) if r else None
            line = [Span("› " if selected else "  ", "accent")]
            for i, (c, size) in enumerate(zip(cols, sizes)):
                if i:
                    line.append(Span(" " * gap))
                v = c.get("head", "") if r is None else value(r, c)
                if isinstance(v, dict) and "meter" in v:
                    part = list(meter(v["meter"], size))
                else:
                    part = self.spans(v, "muted" if r is None else "base")
                line += pad(fit(part, size), size, right=c.get("align") == "end")
            result.append([replace(s, event=event, bg=bg, key=k) for s in line])
        return result

    def spans(self, value, tone="base"):
        out = []
        for item in value if isinstance(value, list) else [value]:
            p = item if isinstance(item, dict) else {}
            href = p.get("href")
            event = {"href": href} if str(href).startswith("elide://") else None
            style = p.get("s", "path" if event else tone)
            t = label(item)
            if style == "key":
                t = {"up": "↑", "down": "↓"}.get(t, t)
            out.append(Span(t, style, event=event))
        return out

    def build(self, k, w):
        kind, p = self.v.nodes.get(k, ("root", {}))
        if p.get("hidden"):
            return []
        children = sorted(
            self.v.children.get(k, []), key=lambda a: a.endswith(".navpane")
        )
        role = p.get("role", "")
        if self.v.graphical and p.get("key") == "reports":
            from run_output import choices, artifacts

            options = choices(artifacts(p))
            if options:
                return list(
                    pack(
                        [
                            [Span(title, "key", event={"report": name}, key=k)]
                            for title, name in options
                        ],
                        w,
                    )
                )
        if (
            self.v.graphical
            and role == "test-diagnostics"
            and any(self.v.nodes[i][0] == "code" for i in children)
        ):
            return [
                line
                for i in children
                if self.v.nodes[i][0] != "code"
                for line in self.build(i, w)
            ] + [[Span("Stack trace", "key", event={"stack": True}, key=k)]]
        if (
            kind == "table"
            and p.get("cols")
            and all(
                isinstance(r.get("cells"), dict) and "id" in r
                for r in p.get("rows", [])
            )
        ):
            return self.table(k, p, w)
        if kind == "section" and isinstance(p.get("head"), list):
            closed = self.v.collapsed(k)
            line = [
                Span(
                    ("› " if closed else "⌄ ") + label(p["head"]),
                    "strong",
                    event={"section": k},
                    key=k,
                )
            ]
            return [line] + (
                [] if closed else [row for j in children for row in self.build(j, w)]
            )
        if kind == "breadcrumb":
            return list(
                pack(
                    [
                        [
                            Span(
                                label(i),
                                "path",
                                event=dict(ev="select", id=k, item=i["id"]),
                                key=k,
                            )
                        ]
                        for i in p["items"]
                    ],
                    w,
                )
            )
        if kind == "section" and p.get("head") in children:
            head = p["head"]
            children.remove(head)
            lines = self.build(head, w - 2)
            if p.get("collapsible"):
                collapsed = self.v.collapsed(k)
                lines = [
                    [
                        Span(
                            "› " if collapsed else "⌄ ",
                            "accent",
                            event={"section": k},
                            key=k,
                        ),
                        *line,
                    ]
                    for line in lines
                ]
                if collapsed:
                    return lines
            return lines + [line for child in children for line in self.build(child, w)]
        if kind == "code":
            return list(source_rows(k, p, w))
        if kind == "stats" and p.get("items") and self.height >= 30:
            items = p["items"]
            rows = [[], [], []]
            for item in items:
                values = [label(item.get(key)) for key in ("label", "value", "sub")]
                unit = max(9, *map(cells, values))
                for row, t, fg in zip(
                    rows, values, ("muted", item.get("tone", "strong"), "muted")
                ):
                    if row:
                        row.append(Span("   │   ", "rule"))
                    row.extend(pad([Span(t, fg, key=k)], unit))
            if width(rows[0]) <= w:
                return rows if any(i.get("sub") for i in items) else rows[:2]
        if kind in ("stats", "kv", "tabs", "segmented"):
            groups = []
            for item in p.get("items", []):
                if kind in ("tabs", "segmented"):
                    active = item["id"] == p.get("active", p.get("selected"))
                    ev = dict(ev="select", id=k, item=item["id"])
                    groups.append(
                        [
                            Span(
                                " " + label(item) + " ",
                                "dark" if active else "base",
                                "focus" if active else "panel",
                                ev,
                                k,
                            )
                        ]
                    )
                else:
                    groups.append(
                        [
                            Span(
                                label(item.get("label", item.get("k"))) + " ",
                                "muted",
                                key=k,
                            ),
                            Span(
                                label(item.get("value", item.get("v"))),
                                item.get("tone", "strong"),
                            ),
                        ]
                    )
            if kind == "tabs":
                out = []
                for row in pack(groups, w):
                    out.append(
                        [
                            replace(
                                s,
                                bg="base",
                                fg="strong" if s.bg == "focus" else "muted",
                            )
                            for s in row
                        ]
                    )
                    if self.height >= 24:
                        out.append(
                            [
                                Span("━" * s.width, "path", event=s.event, key=k)
                                if s.bg == "focus"
                                else Span("─" * s.width, "rule")
                                for s in row
                            ]
                            + [Span("─" * (w - width(row)), "rule")]
                        )
                    else:
                        out[-1] = [
                            replace(s, bg="active", fg="key") if s.bg == "focus" else s
                            for s in row
                        ]
                return out
            return list(pack(groups, w, 3))
        if kind == "meter":
            return [list(meter(p, min(14, w)))]
        if kind == "button":
            if actions := self.v.source_actions(p):
                return list(
                    pack(
                        [
                            [Span(" " + title + " ", "strong", "button", event, k)]
                            for title, event in actions
                        ],
                        w,
                    )
                )
            _, _, ev = next(self.v.rows(k, descend=False))
            title = label(
                p.get("text") or p.get("aria") or p.get("title") or p.get("icon")
            )
            keys = "+".join(p.get("keys", [])).replace("shift+", "⇧").upper()
            tone = {"primary": "success", "danger": "error"}.get(
                p.get("variant"), "strong"
            )
            icon = {
                "repeat": "↻",
                "open": "↗",
                "play": "→",
                "stop": "□",
                "pause": "∥",
                "redo": "↷",
                "arrow-down": "↓",
                "arrow-up": "↑",
            }.get(p.get("icon"))
            if icon and w >= 48:
                title = icon + " " + title
            group = [Span(" " + title + " ", tone, "button", ev, k)]
            if keys:
                group.append(Span(keys + " ", "key", "button", ev, k))
            if p.get("disabled"):
                group = [replace(s, fg="dim", bg="panel") for s in group]
            return [fit(group, w)]
        if kind == "badge":
            tone = p.get("tone", "accent")
            return [
                [
                    Span(
                        " ● " + label(p) + " ",
                        tone,
                        tone if tone in PAPER else "panel",
                        key=k,
                    )
                ]
            ]
        if kind == "text" and "\n" not in label(p):
            line = self.spans(p.get("spans") or p)
            if p.get("href", "").startswith("elide://"):
                line = [replace(s, event={"href": p["href"]}, fg="path") for s in line]
            return list(wrap([replace(s, key=k) for s in line], w))
        if (
            (kind == "row" or role in ("test-layout", "coverage-layout"))
            and len(children) == 2
            and all(self.v.nodes[a][0] in ("col", "card") for a in children)
            and w >= (97 if role in ("test-layout", "coverage-layout") else 76)
        ):
            left = int(
                w * (0.48 if role in ("test-layout", "coverage-layout") else 0.4)
            )
            a, b = children
            return [
                pad(x, left) + [Span("   ")] + y
                for x, y in zip_longest(
                    self.build(a, left), self.build(b, w - left - 3), fillvalue=[]
                )
            ]
        if kind == "card" and w >= 32 and self.height >= 28:
            lines = self.contents(k, w - 4, kind, p, children, role)

            return [[Span(" ")] + line for line in lines]
        return self.contents(k, w, kind, p, children, role)

    def contents(self, k, w, kind, p, children, role):
        out = []
        if kind == "card":
            head = [Span(" " + label(p.get("head")) + " ", "title", "panel", key=k)]
            if p.get("meta"):
                head.append(Span("  " + label(p["meta"]), "muted", "panel"))
            end = p.get("end")
            if end in children:
                children.remove(end)
                actions = self.build(end, w)
                if len(actions) == 1 and width(head) + 1 + width(actions[0]) <= w:
                    head = pad(head, w - width(actions[0]), "panel") + actions[0]
                    actions = []
            else:
                actions = []
            out = [pad(fit(head, w), w, "panel"), *actions]
        elif kind not in ("root", "col", "row", "buttons", "scroll"):
            for _, t, ev in self.v.rows(k, descend=False):
                for part in clean(t).splitlines():
                    out.extend(wrap([Span(part, event=ev, key=k)], w) if part else [[]])
        blocks = [self.build(child, w) for child in children]
        blocks = [b for b in blocks if b]
        if kind in ("row", "buttons") and all(len(b) == 1 for b in blocks):
            groups = [b[0] for b in blocks]
            gap = 1 if p.get("gap") == "sm" else 2
            if p.get("justify") == "between" and len(groups) > 1:
                gap = max(gap, (w - sum(map(width, groups))) // (len(groups) - 1))
            return list(pack(groups, w, gap))
        for i, block in enumerate(blocks):
            if (
                i
                and self.height >= 24
                and (
                    p.get("gap") == "lg"
                    or self.height >= 32
                    and (kind == "card" or p.get("gap") == "md" and kind == "col")
                    or role in ("test-layout", "coverage-layout")
                    or k == "main"
                    and len(blocks) > 1
                )
            ):
                out.append([])
            out.extend(block)
        return out
