"""Keyboard-driven source inspection for a Rex split."""

import curses
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import textwrap

from project import source
from surface import clean, clipped

BROKER = Path(__file__).resolve().parent / "dist/elide-rex-broker"
MAX_SOURCE = 2 << 20


def bounded(root, path, limit):
    path = path.resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Expected a regular file inside this project")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit or b"\0" in data:
        raise ValueError(f"File is binary or exceeds {limit} bytes")
    return data.decode("utf-8")


def coverage(root, selected=None, run=None):
    base = root / ".dev/reports/tests/tern"
    if not base.resolve().is_relative_to(root):
        raise ValueError("Invalid reports directory")
    if run is None:
        reports = [
            p
            for p in base.glob("run-*/coverage.json")
            if not p.parent.is_symlink() and p.is_file() and not p.is_symlink()
        ]
        if not reports:
            return None
        run = max(reports, key=lambda p: p.stat().st_mtime_ns).parent.name
    if not re.fullmatch(r"run-[a-zA-Z0-9_-]+", run) or (base / run).is_symlink():
        raise ValueError("Invalid test run")
    args = [BROKER, "coverage-report", base / run / "coverage.json"]
    if selected:
        args.append(selected)
    if not BROKER.exists():
        raise ValueError("Build coverage support with make broker")
    result = subprocess.run(args, capture_output=True, timeout=8)
    if result.returncode:
        raise ValueError(clean(result.stderr.decode(errors="replace")).strip())
    report = json.loads(result.stdout)
    report["run"] = run
    return report


def ratio(covered, total):
    return f"{covered}/{total}  {100 * covered / total:.1f}%" if total else "0/0  —"


def totals(report):
    s = report["summary"]
    counts = ratio(s["covered_lines"], s["total_lines"])
    branches = (
        ratio(s["covered_branches"], s["total_branches"])
        if s["branch_lines_known"]
        else "unknown"
    )
    if s["branch_lines_known"] and s["branch_lines_unknown"]:
        branches += " (partial)"
    prefix = "" if report["complete"] else "Incomplete · "
    return f"{prefix}{counts} lines · branches {branches} · {report['run']}"


def measurements(report, relative, text):
    if not report:
        return {}, "No coverage report"
    rows = [f for f in report["files"] if f["path"] == relative]
    if not rows:
        return {}, "File not measured"
    if len(rows) > 1:
        return {}, "Multiple engines measured this file"
    row = rows[0]
    digest = row["digest"]
    if not digest or digest["algorithm"] != "sha256-utf16be":
        return {}, "Unverified source · coverage hidden"
    if hashlib.sha256(text.encode("utf-16-be")).hexdigest() != digest["value"].lower():
        return {}, "Source changed · coverage hidden"
    marks = {}
    for entry in row["lines"]:
        branches = entry.get("branches")
        partial = branches and branches["covered"] < branches["total"]
        symbol = "-" if not entry["covered"] else "~" if partial else "+"
        note = f"{branches['covered']}/{branches['total']} branches" if branches else ""
        marks[entry["line"]] = (symbol, note)
    prefix = "" if report["complete"] else "Incomplete · "
    return marks, prefix + ratio(row["covered"], row["total"]) + " · " + report["run"]


def diagnostics(root, path):
    directory = root / ".dev/reports/build/tern"
    try:
        run = bounded(root, directory / "latest", 256).strip()
        if not re.fullmatch(r"run-[a-zA-Z0-9_-]+", run):
            return {}
        report = json.loads(
            bounded(root, directory / run / "diagnostics.json", 8 << 20)
        )
    except (OSError, ValueError):
        return {}
    result = {}
    entries = report.get("diagnostics") if isinstance(report, dict) else None
    if not isinstance(entries, list):
        return {}
    for row in entries[:500]:
        if not isinstance(row, dict) or row.get("severity") not in (
            "error",
            "warning",
            "note",
        ):
            continue
        line = row.get("line")
        if type(line) is not int or line < 1 or not isinstance(row.get("path"), str):
            continue
        try:
            if (root / row["path"]).resolve() != path:
                continue
        except (OSError, ValueError, RuntimeError):
            continue
        label = " ".join(
            str(row[k]) for k in ("severity", "tool", "code") if row.get(k)
        )
        result.setdefault(line, []).append(f"{label} · {row.get('message', '')}")
    return result


@dataclass
class Document:
    lines: list
    marks: dict
    findings: dict
    status: str

    @classmethod
    def load(cls, root, path, run=None):
        text = bounded(root, path, MAX_SOURCE)
        relative = str(path.relative_to(root))
        try:
            report = coverage(root, relative, run)
            marks, status = measurements(report, relative, text)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            marks, status = {}, str(exc)
        return cls(text.splitlines() or [""], marks, diagnostics(root, path), status)


def put(win, y, text, attr=0):
    height, width = win.getmaxyx()
    if not 0 <= y < height or width < 2:
        return
    try:
        win.addstr(y, 0, clipped(clean(text).replace("\n", " "), width - 1), attr)
    except curses.error:
        pass


def move(line, key, count, page):
    if key in (ord("g"), curses.KEY_HOME):
        return 1
    if key in (ord("G"), curses.KEY_END):
        return count
    delta = {
        ord("j"): 1,
        ord("k"): -1,
        curses.KEY_UP: -1,
        curses.KEY_DOWN: 1,
        curses.KEY_NPAGE: page,
        curses.KEY_PPAGE: -page,
    }.get(key, 0)
    return min(count, max(1, line + delta))


def inspect(win, root, name, line=1, column=1, run=None):
    path = Path(source(root, name))
    doc = Document.load(root, path, run)
    line = max(1, min(line, len(doc.lines)))
    horizontal = 0
    while True:
        h, w = win.getmaxyx()
        win.erase()
        _, note = doc.marks.get(line, (" ", ""))
        detail = "   ".join(filter(None, [note, *doc.findings.get(line, [])]))
        notes = textwrap.wrap(clean(detail), max(1, w - 2))[: min(4, max(0, h - 5))]
        page = max(1, h - 3 - len(notes))
        start = max(1, min(line - page // 2, len(doc.lines) - page + 1))
        digits = len(str(len(doc.lines)))
        put(win, 0, f"{line}:{column}  {path.relative_to(root)}", curses.A_BOLD)
        put(
            win,
            1,
            f"{doc.status} · {sum(map(len, doc.findings.values()))} findings",
            curses.A_DIM,
        )
        for n in range(start, min(len(doc.lines) + 1, start + page)):
            sym = doc.marks.get(n, (" ", ""))[0]
            warning = "!" if n in doc.findings else " "
            text = doc.lines[n - 1].expandtabs(4)[horizontal:]
            put(
                win,
                2 + n - start,
                f"{sym}{warning}{n:>{digits}}  {text}",
                curses.A_REVERSE if n == line else 0,
            )
        for i, note in enumerate(notes):
            put(win, h - 1 - len(notes) + i, note, curses.A_BOLD)
        put(
            win,
            h - 1,
            "q back   e edit   n/N findings   ]/[ missed   r reload   ←/→ pan",
            curses.A_DIM,
        )
        key = win.getch()
        if key in (ord("q"), 27):
            return
        if key in (ord("e"), ord("r")):
            if key == ord("e"):
                curses.def_prog_mode()
                curses.endwin()
                try:
                    subprocess.run(
                        [
                            str(Path(__file__).with_name("elide-rex")),
                            "source",
                            str(path),
                            str(line),
                            str(column),
                        ],
                        cwd=root,
                    )
                finally:
                    curses.reset_prog_mode()
                    win.clearok(True)
            doc = Document.load(root, path, run)
            line = min(line, len(doc.lines))
            continue
        if key in (curses.KEY_LEFT, curses.KEY_RIGHT):
            horizontal = max(0, horizontal + (12 if key == curses.KEY_RIGHT else -12))
            continue
        old = line
        if key in map(ord, "nN[]"):
            direction = 1 if key in map(ord, "n]") else -1
            targets = (
                doc.findings
                if key in map(ord, "nN")
                else [i for i, v in doc.marks.items() if v[0] in "-~"]
            )
            ordered = sorted(
                (i for i in targets if i <= len(doc.lines)), reverse=direction < 0
            )
            line = next(
                (i for i in ordered if (i - line) * direction > 0),
                ordered[0] if ordered else line,
            )
        else:
            line = move(line, key, len(doc.lines), page)
        if old != line:
            column = 1


def browse(win, root, report):
    rows = report["files"]
    line = 1
    message = ""
    while True:
        h, _ = win.getmaxyx()
        page = max(1, h - 3)
        start = max(1, line - page + 1)
        win.erase()
        put(win, 0, totals(report), curses.A_BOLD)
        for i, row in enumerate(rows[start - 1 : start - 1 + page], start):
            put(
                win,
                i - start + 1,
                f"{row['covered']:>4}/{row['total']:<4} {row['path']}",
                curses.A_REVERSE if i == line else 0,
            )
        put(
            win,
            h - 2,
            message or (rows[line - 1]["path"] if rows else "No measured files"),
        )
        put(win, h - 1, "Enter inspect   j/k move   q quit", curses.A_DIM)
        key = win.getch()
        if key in (ord("q"), 27):
            return
        message = ""
        if not rows:
            continue
        if key in (10, 13, curses.KEY_ENTER):
            row = rows[line - 1]
            try:
                inspect(
                    win, root, row["path"], row["first_miss"] or 1, run=report["run"]
                )
            except (SystemExit, OSError, ValueError) as exc:
                message = str(exc)
        line = move(line, key, len(rows), page)


def launch(win, callback, *args):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    callback(win, *args)


def show(root, args):
    terminal = (
        sys.stdin.isatty() and sys.stdout.isatty() and os.getenv("TERM") != "dumb"
    )
    if args[0] == "coverage":
        report = coverage(root)
        if not report:
            raise SystemExit("No coverage report. Run elide-rex test --coverage first.")
        if args[1:] == ["--json"]:
            print(json.dumps(report))
        elif args[1:]:
            raise SystemExit("Usage: elide-rex coverage [--json]")
        elif terminal:
            curses.wrapper(launch, browse, root, report)
        else:
            print(totals(report))
            for row in report["files"]:
                print(ratio(row["covered"], row["total"]), clean(row["path"]))
    else:
        if not 2 <= len(args) <= 4:
            raise SystemExit("Usage: elide-rex inspect FILE [LINE [COLUMN]]")
        line, col = ([max(1, int(x or 1)) for x in args[2:]] + [1, 1])[:2]
        if terminal:
            curses.wrapper(launch, inspect, root, args[1], line, col)
        else:
            doc = Document.load(root, Path(source(root, args[1])))
            print(clean(doc.status))
            for i, text in enumerate(doc.lines, 1):
                print(doc.marks.get(i, (" ", ""))[0], i, clean(text))
                for item in doc.findings.get(i, []):
                    print("  ", clean(item))
