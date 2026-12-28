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
    base="dce5f1",
    muted="a0b0c7",
    dim="8295af",
    title="ffffff",
    strong="f5f8ff",
    accent="80caff",
    key="85d9ff",
    path="80dafa",
    success="65e2ae",
    error="ff8897",
    pending="ffd078",
    warning="ffd078",
    violet="c6a5ff",
    dark="101825",
)
PAPER = dict(
    base="101722",
    panel="1a2535",
    button="2b3c54",
    active="234766",
    error="472533",
    pending="453823",
    success="163b37",
    focus="97dbff",
    code="141e2c",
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
                        "1" if fg in ("title", "strong", "key", "dark") else "22",
                        rgb(38, INK.get(fg, INK["base"])),
                        rgb(48, PAPER.get(bg, PAPER["base"])),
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
        yield Span("━" * (end - pos), part.get("token", "accent"))
        pos = end
    yield Span("─" * (w - pos), "dim")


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
        for r in [None, *rows]:
            selected = r is not None and r["id"] == p.get("selected")
            bg = "panel" if r is None else "active" if selected else "base"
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
        if (
            kind == "table"
            and p.get("cols")
            and all(
                isinstance(r.get("cells"), dict) and "id" in r
                for r in p.get("rows", [])
            )
        ):
            return self.table(k, p, w)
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
            return list(pack(groups, w, 1 if kind in ("tabs", "segmented") else 3))
        if kind == "meter":
            return [list(meter(p, min(14, w)))]
        if kind == "button":
            _, _, ev = next(self.v.rows(k, descend=False))
            title = label(
                p.get("text") or p.get("aria") or p.get("title") or p.get("icon")
            )
            keys = "+".join(p.get("keys", [])).replace("shift+", "⇧").upper()
            tone = {"primary": "success", "danger": "error"}.get(
                p.get("variant"), "strong"
            )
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
            kind == "row"
            and len(children) == 2
            and all(self.v.nodes[a][0] == "col" for a in children)
            and w >= 76
        ):
            left = int(w * 0.4)
            a, b = children
            return [
                pad(x, left) + [Span(" │ ", "dim")] + y
                for x, y in zip_longest(
                    self.build(a, left), self.build(b, w - left - 3), fillvalue=[]
                )
            ]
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
                    or role in ("test-layout", "coverage-layout")
                    or k == "main"
                    and len(blocks) > 1
                )
            ):
                out.append([])
            out.extend(block)
        return out
