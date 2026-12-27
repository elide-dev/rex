"""Observe the project debugger without taking control or evaluating expressions."""

import curses
import json
import os
from pathlib import Path
import select
import subprocess
import sys

from inspector import Document, launch, move, put
from project import request, source


def selected(debug):
    if not debug or debug["state"] != "stopped":
        return None, []
    frames = debug["frames"]
    frame = next((f for f in frames if f["id"] == debug.get("selected_frame")), None)
    if frame is None and frames and debug.get("selected_frame") is None:
        frame = frames[0]
    if not frame or not frame.get("path"):
        return None, []
    values = debug.get("locals")
    if (
        not values
        or values["stop_epoch"] != debug["stop_epoch"]
        or values["frame"] != frame["id"]
        or frame["id"] != debug.get("selected_frame")
        or (values.get("path") and values["path"] != frame["path"])
    ):
        return frame, []
    return frame, values["variables"]


def display(win, root, watch):
    win.timeout(125)
    buf = bytearray()
    current = None
    doc = None
    line = 1
    variables = []
    marks = set()
    message = "Waiting for a debug session"
    dirty = True
    while True:
        while select.select([watch.stdout], [], [], 0)[0]:
            chunk = os.read(watch.stdout.fileno(), 65536)
            if not chunk:
                raise SystemExit("Debugger watch ended")
            buf.extend(chunk)
            while b"\n" in buf:
                end = buf.index(b"\n")
                reply = json.loads(buf[:end])
                del buf[: end + 1]
                if not reply["ok"]:
                    raise SystemExit(reply["error"])
                debug = (reply["result"] or {}).get("debug")
                frame, variables = selected(debug)
                dirty = True
                if not frame:
                    current = doc = None
                    message = (
                        "Debugger · " + debug["state"]
                        if debug
                        else "Waiting for a debug session"
                    )
                    continue
                key = (
                    debug["generation"],
                    debug["stop_epoch"],
                    frame["id"],
                    frame["path"],
                    frame["line"],
                )
                if current != key:
                    current = doc = None
                    try:
                        path = Path(source(root, frame["path"]))
                        doc = Document.load(root, path)
                    except (SystemExit, OSError, ValueError) as exc:
                        message = str(exc)
                        continue
                    current = key
                    line = max(1, min(frame["line"], len(doc.lines)))
                marks = {
                    bp["line"] or bp["requested_line"]
                    for bp in debug["breakpoints"]
                    if bp["path"] == str(path)
                }
                message = f"Paused   {path.relative_to(root)}:{frame['line']}   {frame['name']}"
        if dirty:
            dirty = False
            win.erase()
            h, w = win.getmaxyx()
            put(win, 0, message, curses.A_BOLD)
            if doc:
                slots = min(h // 3, len(variables)) if variables else 1
                page = max(1, h - slots - 3)
                start = max(1, min(line - page // 2, len(doc.lines) - page + 1))
                for i in range(start, min(start + page, len(doc.lines) + 1)):
                    marker = "▶" if i == frame["line"] else "●" if i in marks else " "
                    put(
                        win,
                        i - start + 1,
                        f"{marker} {i:4}  {doc.lines[i - 1].expandtabs(4)}",
                        curses.A_REVERSE if i == line else 0,
                    )
                put(
                    win,
                    h - slots - 2,
                    f"Locals · {len(variables)} available",
                    curses.A_BOLD,
                )
                for i, var in enumerate(variables[:slots]):
                    put(win, h - slots - 1 + i, f"{var['name']} = {var['value']}")
            put(
                win,
                h - 1,
                "q close   j/k scroll   p paused line   read-only",
                curses.A_DIM,
            )
        key = win.getch()
        if key in (ord("q"), 27):
            return
        if key != -1:
            dirty = True
            if doc:
                line = (
                    frame["line"]
                    if key == ord("p")
                    else move(line, key, len(doc.lines), page)
                )


def observe(broker, state, root, runtime):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit("Use a terminal to observe the paused source")
    if not (root / "elide.pkl").is_file():
        raise SystemExit("No elide.pkl in this project")
    binding = request(broker, state, "project_attach", root=str(root), runtime=runtime)
    try:
        with subprocess.Popen(
            [broker, "watch", str(state), "300"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as watch:
            data = dict(op="project_debug_snapshot", binding=binding, compact=True)
            try:
                watch.stdin.write(json.dumps(data).encode() + b"\n")
                watch.stdin.flush()
                curses.wrapper(launch, display, root, watch)
            finally:
                watch.stdin.close()
                watch.stdout.close()
                try:
                    watch.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    watch.terminate()
    finally:
        request(broker, state, "project_detach", binding=binding)
