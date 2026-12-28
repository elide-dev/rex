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
