"""Bounded view models for the preview Lua block and local project tools."""

import gzip
import json
import zlib
import math
import os
from pathlib import Path
import re
import subprocess

from inspector import bounded, coverage, ratio, totals
from layout import DIST
from project import source
from surface import clean


def row(title, *command, detail="", **actions):
    item = dict(
        title=clean(str(title)).replace("\n", " ")[:240],
        detail=clean(str(detail)).replace("\n", " ")[:500],
    )
    if command:
        item["open"] = command
    return dict(item, **actions)


def location(root, name, line=1, col=1):
    if not name:
        return {}
    try:
        filename = source(root, name)
        args = [filename, str(max(1, int(line or 1))), str(max(1, int(col or 1)))]
        return dict(open=["inspect", *args], edit=["edit", *args])
    except (SystemExit, OSError, ValueError, RuntimeError):
        return {}


def read(root, path):
    return json.loads(bounded(root, path, 16 << 20))


def latest(root, kind):
    directory = root / ".dev/reports/runs"
    if not directory.resolve().is_relative_to(root):
        raise ValueError("Invalid report directory")
    paths = (
        p
        for p in directory.glob("*/" + kind + "/report.json")
        if not p.parent.parent.is_symlink() and p.is_file()
    )
    return max(paths, key=lambda p: p.stat().st_mtime_ns, default=None)


def files(root):
    count = 0
    for path, dirs, names in os.walk(root):
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d
            not in ("node_modules", "target", "build", "dist", "vendor", "__pycache__")
        )
        for name in sorted(names):
            if (
                name.startswith(".")
                or Path(name).suffix.lower()
                not in ".ts .tsx .js .jsx .mjs .cjs .java .kt .kts .pkl .py .rs .go .html .css .lua .luau .md .json .toml .yaml .yml .swift .c .h .cpp .rb .sql".split()
            ):
                continue
            relative = str((Path(path) / name).relative_to(root))
            actions = location(root, relative)
            if actions:
                if name.endswith(".kt"):
                    actions["preview"] = ["preview", relative]
                yield row(relative, **actions)
                count += 1
                if count >= 3000:
                    yield row("Source list limited to 3000 files")
                    return


def test_rows(root):
    yield row(
        "Run with coverage and JSON report", "test", "--coverage", "--report", "json"
    )
    path = latest(root, "tests")
    if not path:
        return
    report = read(root, path)
    for case in report["tests"]["tests"]:
        state = case["outcome"].removeprefix("TEST_OUTCOME_")
        name = " › ".join([*case.get("suite", {}).get("items", []), case["name"]])
        actions = location(root, case.get("file"))
        if actions:
            actions["run"] = ["tests", actions["open"][1]]
        yield row(
            f"{state}  {name}",
            detail=f"{case.get('durationMs', 0)} ms · {case.get('file', '')} · {path.parent.parent.name}",
            **actions,
        )


def coverage_rows(root):
    report = coverage(root)
    if not report:
        yield row("Collect coverage", "test", "--coverage")
        return
    yield row(totals(report), "coverage")
    for file in report["files"]:
        actions = location(root, file["path"])
        if actions:
            actions["open"] = ["measured", file["path"], report["run"]]
        yield row(f"{ratio(file['covered'], file['total'])}  {file['path']}", **actions)


def timeline(spans, explicit=False, *, timing=False):
    """Position spans on one time axis and infer nesting separately per thread."""
    spans = sorted(
        (float(a), -float(b), str(lane), str(title), str(detail))
        for a, b, lane, title, detail in spans
        if math.isfinite(a) and math.isfinite(b) and b >= a
    )
    if not spans:
        return
    start = spans[0][0]
    scale = 24 / max(0.001, max(-r[1] for r in spans) - start)
    stacks = {}
    for a, neg, lane, title, detail in spans:
        b = -neg
        stack = stacks.setdefault(lane, [])
        while stack and (stack[-1] <= a or stack[-1] < b):
            stack.pop()
        depth = 0 if explicit else min(8, len(stack))
        left = min(23, int((a - start) * scale))
        width = max(1, min(24 - left, round((b - a) * scale)))
        bar = (" " * left + "█" * width).ljust(24)
        item = row(
            f"{'  ' * depth}{title}  {b - a:.2f} ms",
            detail=f"{bar}  +{a - start:.2f} ms · {lane} · {detail}",
        )
        if timing:
            item.update(
                start=a - start,
                duration=b - a,
                lane=lane,
                depth=(len(title) - len(title.lstrip())) // 2
                if explicit
                else len(stack),
                name=title.strip(),
                category=detail,
            )
        yield item
        if not explicit:
            stack.append(b)


def load_trace(root, path):
    if path.suffix != ".gz":
        return read(root, path)
    path = path.resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Expected a regular trace inside the project")
    limit = 16 << 20
    if path.stat().st_size > limit:
        raise ValueError("Trace archive exceeds 16 MiB")
    try:
        with gzip.open(path, "rb") as stream:
            raw = stream.read(limit + 1)
    except (EOFError, zlib.error) as exc:
        raise ValueError("Invalid compressed trace") from exc
    if len(raw) > limit:
        raise ValueError("Expanded trace exceeds 16 MiB")
    return json.loads(raw)


def otlp_spans(data):
    # A concurrent sibling can be wholly contained within another sibling.
    # Use explicit parent links, even if the child arrived first.
    items = [
        span
        for resource in data["resourceSpans"]
        for scope in resource.get("scopeSpans", [])
        for span in scope.get("spans", [])
    ]
    parents = {
        (span["traceId"], span["spanId"]): span.get("parentSpanId")
        for span in items
        if span.get("spanId")
    }
    for span in items:
        trace = span["traceId"]
        parent = span.get("parentSpanId")
        seen = set()
        while (
            parent
            and (trace, parent) in parents
            and len(seen) < 8
            and parent not in seen
        ):
            seen.add(parent)
            parent = parents[trace, parent]
        status = span.get("status", {})
        state = status.get("code", "")
        if state in (2, "STATUS_CODE_ERROR"):
            state = "ERROR"
        detail = f"{state} {status.get('message', '')} · {span.get('spanId', '')}"
        yield (
            int(span["startTimeUnixNano"]) / 1e6,
            int(span["endTimeUnixNano"]) / 1e6,
            trace,
            "  " * len(seen) + span["name"],
            detail,
        )


def trace_rows(data, *, timing=False):
    spans = []
    active = {}
    if isinstance(data, dict) and "resourceSpans" in data:
        yield from timeline(otlp_spans(data), explicit=True, timing=timing)
        return
    else:
        for event in data.get("traceEvents", []) if isinstance(data, dict) else data:
            ph = event.get("ph")
            if ph not in ("B", "E", "X"):
                continue
            lane = str(event.get("pid", 0)) + "/" + str(event.get("tid", 0))
            time = float(event["ts"]) / 1000
            if ph == "B":
                active.setdefault(lane, []).append((time, event["name"]))
            elif ph == "E" and active.get(lane):
                start, name = active[lane].pop()
                spans.append((start, time, lane, name, ""))
            elif ph == "X":
                spans.append(
                    (
                        time,
                        time + float(event["dur"]) / 1000,
                        lane,
                        event["name"],
                        event.get("cat", ""),
                    )
                )
    yield from timeline(spans, timing=timing)


def build_rows(root):
    yield row("Build with JSON report", "build", "--report", "json")
    path = latest(root, "build")
    if path:
        build = read(root, path)["build"]
        yield row(
            f"{build['state']} · {build.get('durationMs', 0)} ms",
            detail=path.parent.parent.name,
        )
        for finding in (
            build.get("diagnostics", {}).get("findings", {}).get("items", [])
        ):
            yield row(
                finding["severity"].removeprefix("FINDING_SEVERITY_")
                + "  "
                + finding["message"],
                detail=f"{finding['tool']} {finding['rule']} · {finding['path']}:{finding['line']}",
                **location(root, finding["path"], finding["line"]),
            )
        yield from timeline(
            (
                part["startMs"],
                part["endMs"],
                step["id"],
                step["label"],
                attempt.get("detail", attempt["status"]),
            )
            for step in build.get("timeline", {}).get("steps", [])
            for attempt in step["attempts"]
            for part in attempt.get("intervals", [])
        )
    directory = root / ".dev/reports/build/tern"
    if not (directory / "latest").exists():
        return
    run = bounded(root, directory / "latest", 256).strip()
    if not re.fullmatch(r"run-[a-zA-Z0-9_-]+", run):
        raise ValueError("Invalid build run")
    data = read(root, directory / run / "diagnostics.json")
    for finding in data.get("diagnostics", []):
        yield row(
            f"{finding.get('severity', '')}  {finding.get('message', '')}",
            detail=finding.get("path", ""),
            **location(
                root, finding.get("path"), finding.get("line"), finding.get("column")
            ),
        )
    if data.get("trace"):
        yield from trace_rows(load_trace(root, root / data["trace"]))


def devices(platform, inventory):
    android = platform == "android"
    for warning in inventory.get("warnings", []):
        yield row(warning)
    for physical, items in [
        (False, inventory.get("avds" if android else "simulators", [])),
        (True, inventory.get("devices", [])),
    ]:
        for device in items:
            name = device.get("name") or device.get("model") or device.get("serial")
            ident = device.get(
                "serial" if android else "identifier" if physical else "udid"
            )
            status = device.get("state", "")
            actions = {}
            if ident and (android or not physical):
                flag = "--serial" if android else "--udid"
                actions["open"] = [platform, "display", flag, ident]
                if not android and status == "Shutdown":
                    actions["open"].append("--start")
                if status in ("running", "device", "Booted"):
                    actions["run"] = ["run", "--device=" + ident]
            elif android and not physical and name and status in ("", "stopped"):
                actions["open"] = ["android", "display", "--name", name, "--start"]
            yield row(f"{name}  {status}", detail=ident or "Stopped", **actions)


def panel(root, kind, filename=None):
    if kind in ("android", "ios"):
        result = subprocess.run(
            [DIST / ("elide-rex-" + kind), "list", "--json"],
            capture_output=True,
            text=True,
            timeout=12,
        )
        if result.returncode:
            raise ValueError(result.stderr.strip() or "Device discovery failed")
        rows = devices(kind, json.loads(result.stdout))
    elif kind == "trace" and filename:
        rows = trace_rows(load_trace(root, root / filename))
    else:
        render = {
            "files": files,
            "tests": test_rows,
            "coverage": coverage_rows,
            "build": build_rows,
        }.get(kind)
        if not render:
            raise ValueError(
                "Choose files, tests, coverage, build, android, ios or trace FILE"
            )
        rows = render(root)
    return rows


def page(root, args, snapshot=None):
    if not 1 <= len(args) <= 4:
        raise ValueError("Expected panel NAME [PAGE [FILTER [FILE]]]")
    kind, index, query, filename = [*args, *["0", "", ""][len(args) - 1 :]]
    index = max(0, int(index))
    try:
        if kind == "debug":
            rows = debug_rows(root, snapshot("debug_snapshot"))
        elif kind == "live":
            rows = live_rows(root, snapshot("snapshot"))
        else:
            rows = panel(root, kind, filename)
        matches = [
            r
            for r in rows
            if query.casefold() in (r["title"] + " " + r["detail"]).casefold()
        ]
    except (
        KeyError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as error:
        raise ValueError(f"Invalid {kind} report") from error
    index = min(index, max(0, (len(matches) - 1) // 40))
    return dict(
        root=str(root),
        page=index,
        total=len(matches),
        rows=matches[index * 40 : index * 40 + 40],
    )


def debug_rows(root, snapshot):
    from paused import selected

    debug = (snapshot or {}).get("debug")
    yield row(
        "Debugger controls",
        "debug",
        detail=debug["state"] if debug else "No active session",
    )
    if not debug or debug["state"] != "stopped":
        return
    yield row("Follow paused source", "paused", detail=f"Pause {debug['stop_epoch']}")
    for frame in debug["frames"]:
        yield row(
            frame["name"],
            detail=f"{frame.get('path')}:{frame['line']}",
            **location(root, frame.get("path"), frame["line"], frame.get("column")),
        )
    _, locals_ = selected(debug)
    for value in locals_ or debug.get("variables", []):
        yield row(
            value["name"] + " = " + value["value"],
            detail=value.get("type_name") or value.get("scope", ""),
        )


def trace_view(win, rows):
    import curses
    from inspector import put, move

    line = 1
    while True:
        h, w = win.getmaxyx()
        win.erase()
        count = max(1, h - 3)
        start = max(1, line - count + 1)
        put(win, 0, f"Trace   {line}/{len(rows)}   elapsed time →", curses.A_BOLD)
        for i, item in enumerate(rows[start - 1 : start - 1 + count], start):
            prefix = item["detail"][:24] + "  " if w > 46 else ""
            put(
                win,
                i - start + 1,
                prefix + item["title"],
                curses.A_REVERSE if line == i else 0,
            )
        put(win, h - 2, rows[line - 1]["detail"][24:])
        put(win, h - 1, "j/k select   PgUp/PgDn scroll   q close", curses.A_DIM)
        key = win.getch()
        if key in (27, ord("q")):
            break
        line = move(line, key, len(rows), count)


def live_rows(root, snapshot):
    yield row("Project tests and controls", "tests")
    for run in reversed(snapshot["runs"]):
        result = run["result"]
        yield row(
            f"{run['status']}  {result['passed']} passed  {result['failed']} failed  {result['skipped']} skipped",
            detail=run["subject"],
        )
        for test in result["tests"]:
            meta = test.get("metadata") or {}
            actions = location(root, meta.get("file"))
            if actions:
                actions["run"] = ["tests", actions["open"][1]]
            yield row(
                f"  {test['status']}   {test['label']}",
                detail=test.get("diagnostics")
                or test.get("output")
                or f"{meta.get('durationMs', '—')} ms",
                **actions,
            )


def browse(win, fetch):
    """Keyboard panel for stable Rex. Return a single explicit action to the launcher."""
    import curses
    from inspector import put, move

    index, cursor, query = 0, 1, ""
    typing = False
    draft = ""
    data = None
    while True:
        if data is None:
            data = fetch(index, query)
            index = data["page"]
        rows = data["rows"]
        h, w = win.getmaxyx()
        count = max(1, h - 4)
        start = max(1, cursor - count + 1)
        win.erase()
        put(
            win,
            0,
            f"Elide  /  {data['total']} {'match' if data['total'] == 1 else 'matches'}   page {index + 1}   {query}",
            curses.A_BOLD,
        )
        for n, item in enumerate(rows[start - 1 : start - 1 + count], start):
            put(
                win,
                n - start + 1,
                item["title"],
                curses.A_REVERSE if cursor == n else 0,
            )
        row = rows[cursor - 1] if rows else {}
        put(win, h - 3, row.get("detail", ""))
        actions = {
            "\n": ("open", "Enter open"),
            "e": ("edit", "e edit"),
            "u": ("run", "u run"),
            "p": ("preview", "p preview"),
        }
        put(
            win,
            h - 2,
            "   ".join(label for field, label in actions.values() if field in row),
            curses.A_BOLD,
        )
        put(
            win,
            h - 1,
            "Filter › " + draft + "_"
            if typing
            else "j/k select   / filter   [ ] pages   r refresh   q close",
            curses.A_DIM,
        )
        key = win.get_wch()
        if typing:
            if key == "\x1b":
                typing = False
            elif key in ("\n", "\r", curses.KEY_ENTER):
                query = draft
                typing = False
                data, index, cursor = None, 0, 1
            elif key in ("\b", "\x7f", curses.KEY_BACKSPACE):
                draft = draft[:-1]
            elif isinstance(key, str) and key.isprintable():
                draft += key
            continue
        if key in ("q", "\x1b"):
            return
        if key in ("\r", curses.KEY_ENTER):
            key = "\n"
        if key in actions:
            command = row.get(actions[key][0])
            if command:
                return command
        elif key == "/":
            typing = True
            draft = query
        elif key == "r":
            data, cursor = None, 1
        elif (key == "[" and index > 0) or (
            key == "]" and (index + 1) * 40 < data["total"]
        ):
            index += 1 if key == "]" else -1
            data, cursor = None, 1
        elif rows:
            cursor = move(
                cursor, ord(key) if isinstance(key, str) else key, len(rows), count
            )
