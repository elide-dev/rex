"""Read a bounded view of artifacts linked by the active Elide test run."""

from functools import lru_cache
import json
from pathlib import Path
import re
from urllib.parse import urlsplit, unquote

FILES = {
    "results.tap": "TAP",
    "progress.log": "Runner log",
    "coverage.json": "Coverage JSON",
}


def artifacts(props):
    # Accept only Elide's test-run artifacts directly below this project.
    files = {}
    for span in props.get("spans", []):
        if not isinstance(span, dict) or not str(span.get("href", "")).startswith(
            "file:///"
        ):
            continue
        try:
            path = Path(unquote(urlsplit(span["href"]).path)).resolve(strict=True)
            relative = path.relative_to(Path.cwd() / ".dev/reports/tests/tern")
            if (
                len(relative.parts) == 2
                and re.fullmatch(r"run-[\w-]+", relative.parts[0])
                and path.name in FILES
                and path.is_file()
            ):
                files[path.name] = path
        except (ValueError, RuntimeError, OSError):
            continue
    return files


def choices(files):
    if not files:
        return []
    return [("Overview", "overview")] + [(FILES[k], k) for k in files]


@lru_cache(maxsize=4)
def read(path, mtime, size):
    from inspector import bounded

    return bounded(Path.cwd() / ".dev/reports/tests/tern", path, 2 << 20)


def contents(path):
    st = path.stat()
    return read(path, st.st_mtime_ns, st.st_size)


def timeline(raw):
    """Use event timestamps, preserve unfinished tasks and omit duplicate build counters."""
    start = None
    spans = []
    active = {}
    for line in raw.splitlines():
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        when = event.get("time")
        if type(when) is not int or not 0 <= when < 2**53:
            continue
        if start is None:
            start = when
        kind = event.get("type")
        if kind not in (
            "step-started",
            "step-finished",
            "task-started",
            "task-finished",
        ):
            continue
        key = (str(event.get("task", "")), str(event.get("step", "")))
        if kind.endswith("started"):
            name = key[1] or event.get("message") or key[0]
            active[key] = len(spans)
            spans.append([max(0, when - start), name, None, "", bool(key[1])])
        elif key in active:
            row = spans[active.pop(key)]
            row[2] = max(0, when - start - row[0])
            row[3] = str(event.get("outcome", ""))
    return spans


def outcomes(raw):
    """Associate TAP v1 metadata only when a test label identifies one case."""
    by_name = {}
    for line in raw.splitlines():
        if not line.startswith("# elide-test: "):
            continue
        try:
            case = json.loads(line[14:])
        except (ValueError, RecursionError):
            continue
        if not isinstance(case, dict) or case.get("version") != 1:
            continue
        key = case.get("label") or case.get("name")
        if not isinstance(key, str):
            continue
        status = case.get("status")
        by_name[key] = (
            ""
            if key in by_name
            else {
                "pass": "Passed",
                "fail": "Failed",
                "abort": "Aborted",
                "skip": "Skipped",
            }.get(str(status), "")
        )
    return by_name


def render(report, reports, children):
    from report import highlight, quantity, tag, text

    files = artifacts(report.v.nodes[reports][1])
    if not files:
        return "".join(report.node(i) for i in children)
    active = report.v.output if report.v.output in files else "overview"
    controls = "".join(
        tag(
            "span",
            "report-choice" + (" chosen" if name == active else ""),
            title,
            report.action({"report": name})
            + (f' data-page="{text(name)}"' if name == active else ""),
        )
        for title, name in choices(files)
    )
    toolbar = tag("div", "row output-tools", controls)
    if active != "overview":
        try:
            raw = contents(files[active])
            if active == "coverage.json":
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
        report.node(i)
        for i in children
        if i != reports and report.v.nodes[i][0] != "empty"
    )
    try:
        spans = (
            timeline(contents(files["progress.log"])) if "progress.log" in files else []
        )
    except (OSError, ValueError):
        spans = []
    if console:
        console = tag("div", "console", tag("div", "strong", "Console") + console)
    if not spans:
        return toolbar + (
            console or "".join(report.node(i) for i in children if i != reports)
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
    title = "Run activity" if len(spans) <= 200 else "Run activity · last 200 entries"
    return (
        toolbar
        + console
        + tag(
            "div",
            "activity",
            tag("div", "strong", title) + tag("div", "scroll", tag("table", "", rows)),
        )
    )
