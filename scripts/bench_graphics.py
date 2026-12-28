"""Benchmark changed frames from input through the Kitty stream, excluding client presentation."""

import argparse
from contextlib import contextmanager
from pathlib import Path
from statistics import mean
import sys
from time import perf_counter
import tty
import termios
from unittest.mock import patch

from graphics import Graphics
from surface import View, write


def sample():
    v = View()
    v.sf = "surface"
    v.graphical = True
    rows = [
        dict(
            id=str(i),
            cells=dict(
                name=f"Checkout {i} · applies the correct tier",
                status="Passed",
                duration=f"{i}.0 ms",
                file="shop.test.mjs",
            ),
        )
        for i in range(16)
    ]
    columns = [
        dict(id=name, head=name.title(), grow=name == "name")
        for name in rows[0]["cells"]
    ]
    v.add(
        dict(
            id="main",
            k="col",
            c=[
                dict(id="title", k="text", p=dict(text="Tests 100", s="title")),
                dict(id="results", k="table", p=dict(cols=columns, rows=rows)),
            ],
        ),
        v.sf,
        None,
    )
    return v


def measure(g, height, emit, output):
    view = sample()

    def draw():
        return g.draw(view, height, 118)

    def run(name, step):
        times = []
        for i in range(65):
            start = perf_counter()
            frame = step(i)
            if not frame:
                raise RuntimeError(f"{name} frame {i} did not change")
            emit(frame)
            if i >= 5:
                times.append(1000 * (perf_counter() - start))
        print(
            f"1652×{height * 28:<4}  {name:10} {1000 / mean(times):6.1f} fps   mean {mean(times):5.1f} ms   p95 {sorted(times)[56]:5.1f} ms",
            file=output,
            flush=True,
        )

    emit(draw())
    points = g.page.eval_on_selector_all(
        "tbody tr",
        "els => els.slice(0,6).map(e=>{const r=e.getBoundingClientRect();return [r.x+8,r.y+r.height/2]})",
    )
    moves = [
        f"\033[<35;{int(x / 7) + 1};{int(y / 14) + 1}M".encode() for x, y in points
    ]

    def focus(i):
        view.input(b"\x0e" if i % 10 < 5 else b"\x10", height)
        return draw()

    def update(i):
        view.apply(["set", "title", {"text": f"Tests {101 + i}"}])
        return draw()

    run("hover", lambda i: g.motion(moves[i % len(moves)]))
    run("focus", focus)
    run("update", update)

    view.remove("main")
    article = "\n".join(
        f"### Task {i}\n\nRun the task with `elide run` and open its output.\n"
        for i in range(70)
    )
    view.add(
        dict(
            id="main",
            k="row",
            p=dict(role="help-body"),
            c=[
                dict(
                    id="nav",
                    k="scroll",
                    p=dict(key="navpane"),
                    c=[dict(id="topics", k="text", p=dict(text="Topics"))],
                ),
                dict(
                    id="doc",
                    k="scroll",
                    p=dict(role="help-doc"),
                    c=[dict(id="md", k="md", p=dict(text=article))],
                ),
            ],
        ),
        view.sf,
        None,
    )
    emit(draw())

    def scroll(i):
        view.doc_scroll.append("line-down")
        return draw()

    run("scroll", scroll)


@contextmanager
def terminal(log):
    if log is None:
        yield sys.stdout, lambda frame: None
        return
    previous = termios.tcgetattr(0)
    with log.open("w") as out:
        try:
            tty.setraw(0)
            write(1, b"\033[?1049h\033[?25l")
            yield out, lambda frame: write(1, frame)
        finally:
            termios.tcsetattr(0, termios.TCSADRAIN, previous)
            write(1, b"\033[?25h\033[?1049l")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tty-log",
        type=Path,
        help="Write frames to an isolated terminal and report timings to this file",
    )
    args = parser.parse_args()
    g = Graphics()
    try:
        with terminal(args.tty_log) as (out, emit):
            print(
                "Includes PTY writes" if args.tty_log else "Renderer only",
                file=out,
                flush=True,
            )
            for height in (34, 73):
                with patch("graphics.pixels", return_value=(1652, height * 28)):
                    measure(g, height, emit, out)
    finally:
        g.close()


if __name__ == "__main__":
    main()
