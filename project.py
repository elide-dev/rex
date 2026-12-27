"""Short-lived project attachments for Rex and local automation."""

import json
import subprocess
from layout import LUA


def request(broker, state, op, **fields):
    result = subprocess.run(
        [broker, "request", str(state)],
        input=json.dumps(dict(op=op, **fields)),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if result.returncode:
        raise SystemExit(result.stderr)
    reply = json.loads(result.stdout)
    if not reply["ok"]:
        raise SystemExit(reply["error"])
    return reply["result"]


def summary(broker, state, root, runtime):
    if not (root / "elide.pkl").is_file():
        raise SystemExit("Open a directory containing elide.pkl")
    binding = request(broker, state, "project_attach", root=str(root), runtime=runtime)
    try:
        return request(broker, state, "project_summary", binding=binding)
    finally:
        request(broker, state, "project_detach", binding=binding)


def source(root, filename):
    path = (root / filename).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise SystemExit("Choose a file inside the current project")
    return str(path)


def legacy_socket(broker, state):
    """Elide 1.6.3 connects at STATE/broker.sock after the initial request."""
    # The broker validates ownership and permissions before returning a path.
    target = subprocess.check_output([broker, "socket", str(state)], text=True).rstrip(
        "\n"
    )
    alias = state / "broker.sock"
    try:
        alias.symlink_to(target)
    except FileExistsError:
        if not alias.is_symlink() or str(alias.readlink()) != target:
            raise SystemExit("Conflicting broker.sock in ELIDE_REX_STATE")


def link_command(root, tools, url):
    parsed = subprocess.run(
        [LUA, str(tools), "link", url], capture_output=True, text=True
    )
    if parsed.returncode:
        raise SystemExit("Invalid Elide link")
    action, base, path, line, col, topic, target, tool, overlay, _ = (
        parsed.stdout.split("\0")
    )
    if action == "help":
        return ["help", topic]
    if not (root / "elide.pkl").is_file() or (base and base != str(root)):
        raise SystemExit("Link does not belong to the current Elide project")
    if path:
        path = source(root, path)
    if action == "source":
        return ["source", path, line, col]
    if action == "debug":
        return ["debug", path]
    if action == "build":
        return ["build", target]
    if action == "tests":
        return ["tests"]
    if action == "toolchain":
        return ["toolchain", "list"]
    return ["project", "info"]


def discover(broker, state, sdk):
    if not sdk:
        raise ValueError(
            "Set ELIDE_REX_SDK to an extracted SDK containing embedder.json"
        )
    from pathlib import Path

    session = request(broker, state, "open", sdk=str(Path(sdk).resolve()))["session"]
    try:
        return request(broker, state, "discover", session=session)
    finally:
        request(broker, state, "close", session=session)


def tool(broker, state, root, runtime, data):
    """Project-scoped automation. Never accept a caller-supplied binding or executable."""
    if not (root / "elide.pkl").is_file():
        raise ValueError("Open an Elide project first")
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    fields = dict(data)
    op = fields.pop("op", None)
    allowed = {
        "summary": set(),
        "snapshot": {"after"},
        "debug_snapshot": set(),
        "coverage_page": {"run", "file", "offset", "limit"},
        "test": {"command", "subject", "options"},
        "cancel": {"run"},
    }
    if not isinstance(op, str) or op not in allowed or fields.keys() - allowed[op]:
        raise ValueError("Invalid operation or arguments")
    if op == "debug_snapshot":
        fields["compact"] = True
    if op == "coverage_page":
        size = fields.setdefault("limit", 50)
        if type(size) is not int or not 1 <= size <= 200:
            raise ValueError("Page limit must be between 1 and 200")
    binding = request(broker, state, "project_attach", root=str(root), runtime=runtime)
    try:
        return request(broker, state, "project_" + op, binding=binding, **fields)
    finally:
        request(broker, state, "project_detach", binding=binding)
