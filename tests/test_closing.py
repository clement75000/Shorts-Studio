"""Ctrl+C must close the app, whatever the browser is doing."""

import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

APP = """
import sys
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from starlette.responses import FileResponse

from shorts_studio.dashboard import run

async def video(scope, receive, send):
    if scope["type"] == "http":
        await FileResponse(sys.argv[1])(scope, receive, send)

run.create_app = lambda *_, **__: video
run._serve(Path(), int(sys.argv[2]), SimpleNamespace(is_alive=bool), False, False, None, {}, [])
"""


def test_a_paused_video_does_not_keep_the_app_open(tmp_path: Path) -> None:
    video = tmp_path / "video.mp4"
    video.write_bytes(bytes(60_000_000))  # much more than the browser takes at once
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    windows = sys.platform == "win32"
    app = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", APP, str(video), str(port)],
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        with _connect(port) as browser:
            browser.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            assert browser.recv(8) == b"HTTP/1.1"  # then it stops reading, as when paused
            app.send_signal(signal.CTRL_BREAK_EVENT if windows else signal.SIGINT)
            _, said = app.communicate(timeout=15)
        assert "CancelledError" not in said
        assert "graceful" not in said
    finally:
        app.kill()
        app.communicate()


def _connect(port: int) -> socket.socket:
    end = time.monotonic() + 30
    while True:
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=10)
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.1)
