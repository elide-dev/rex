import base64
import importlib.util
import io
import json
import os
import pty
import select
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from gallery import Gallery, endpoint


class Compose(unittest.TestCase):
    def test_endpoint(self):
        for host in ["localhost", "example.org", "127.0.0.1@example.org"]:
            with self.assertRaises(ValueError):
                endpoint(json.dumps({"url": f"http://{host}:1234/" + ("b" * 64) + "/"}))

    def test_pointer(self):
        ui = Gallery()
        ui.update(dict(type="gallery", epoch=1, ids=["a"], live=["a"]))
        ui.update(
            dict(
                type="image",
                epoch=1,
                image=dict(id="a", width=120, height=60, data="image"),
            )
        )
        for _ in range(30):
            ui.pointer(b"d")
        down, up = ui.pointer(b" ")
        self.assertEqual((down["x"], down["y"], up["action"]), (119, 30, "up"))
        ui.update(dict(type="invalidate", epoch=2))
        self.assertFalse(ui.pointer(b" "))

    def test_stale_images(self):
        ui = Gallery()
        ui.update(dict(type="gallery", epoch=1, ids=["a"]))
        ui.update(dict(type="invalidate", epoch=2))
        ui.update(dict(type="image", epoch=1, image={"id": "a"}))
        self.assertEqual(ui.frames, {})

    @unittest.skipUnless(
        importlib.util.find_spec("websockets") and importlib.util.find_spec("png"),
        "Install release requirements",
    )
    def test_session(self):
        import png
        from websockets.sync.server import serve

        buf = io.BytesIO()
        png.Writer(3, 4, greyscale=False).write(buf, [[10, 20, 30] * 3] * 4)
        messages = []

        def handle(ws):
            messages.append(json.loads(ws.recv(timeout=10))["type"])
            ws.send(json.dumps(dict(type="gallery", epoch=3, ids=["a"])))
            ws.send(
                json.dumps(
                    dict(
                        type="image",
                        epoch=3,
                        image=dict(
                            id="a", data=base64.b64encode(buf.getvalue()).decode()
                        ),
                    )
                )
            )
            for _ in range(2):
                messages.append(json.loads(ws.recv(timeout=10))["type"])

        with (
            serve(handle, "127.0.0.1", 0) as server,
            tempfile.TemporaryDirectory() as directory,
        ):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.shutdown)
            port = server.socket.getsockname()[1]
            root = Path(directory)
            (root / "elide.pkl").touch()
            (root / "test.kt").touch()
            runtime = root / "elide"
            token = "b" * 64
            runtime.write_text(f"""#!/bin/sh
echo '{{"url":"http://127.0.0.1:{port}/{token}/"}}'
""")
            runtime.chmod(0o700)
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            cli = os.environ.get(
                "TEST_LAUNCHER", Path(__file__).resolve().parents[1] / "elide-rex"
            )
            with subprocess.Popen(
                [cli, "preview", "test.kt"],
                cwd=root,
                env=dict(
                    os.environ,
                    ELIDE_RUNTIME=str(runtime),
                    ELIDE_REX_STATE=str(root / "state"),
                    PATH=str(Path(sys.executable).parent) + ":" + os.environ["PATH"],
                ),
                stdin=slave,
                stdout=slave,
                stderr=slave,
            ) as child:
                try:
                    output = b""
                    end = time.monotonic() + 10
                    while b"38;2;10;20;30" not in output and time.monotonic() < end:
                        if select.select([master], [], [], 0.2)[0]:
                            output += os.read(master, 65536)
                        elif child.poll() is not None:
                            break
                    self.assertNotIn(token.encode(), output)
                    self.assertIn(b"38;2;10;20;30", output)
                    os.write(master, b"rq")
                    self.assertEqual(child.wait(5), 0)
                    self.assertEqual(messages, ["visibility", "refresh", "stop"])
                finally:
                    if child.poll() is None:
                        child.kill()
