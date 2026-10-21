import json
import os
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from typing import Callable

AUDIO_FORMAT = "bestaudio/best"
VIDEO_FORMAT = "bestvideo[height<=?1080]+bestaudio/best"
OBSERVED = ("playlist-pos", "pause", "time-pos", "duration", "idle-active", "volume")


class Player:
    def __init__(self, on_change: Callable[[str, object], None] | None = None, cookies_browser: str | None = None):
        self.on_change = on_change or (lambda name, value: None)
        self.video = False
        self.state: dict[str, object] = {}
        runtime = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
        self.sock_path = str(Path(runtime) / f"ytnv-mpv-{os.getpid()}.sock")
        log_dir = Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "ytnv"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / "mpv.log"
        args = [
            "mpv",
            "--idle=yes",
            "--no-terminal",
            "--vid=no",
            "--force-window=no",
            f"--input-ipc-server={self.sock_path}",
            f"--ytdl-format={AUDIO_FORMAT}",
            "--keep-open=no",
            "--prefetch-playlist=yes",
            "--msg-level=ytdl_hook=v",
            f"--log-file={self.log_path}",
        ]
        if cookies_browser:
            args.append(f"--ytdl-raw-options-append=cookies-from-browser={cookies_browser}")
        venv_bin = str(Path(sys.prefix) / "bin")
        env = dict(os.environ)
        env["PATH"] = os.pathsep.join(d for d in env.get("PATH", "").split(os.pathsep) if d != venv_bin)
        self.proc = subprocess.Popen(
            args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self.sock = self._connect()
        self._req = 0
        self._pending: dict[int, Future] = {}
        self._lock = threading.Lock()
        threading.Thread(target=self._reader, daemon=True).start()
        for i, name in enumerate(OBSERVED, 1):
            self._send({"command": ["observe_property", i, name]})

    def _connect(self) -> socket.socket:
        deadline = time.monotonic() + 5
        while True:
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(self.sock_path)
                return s
            except (FileNotFoundError, ConnectionRefusedError):
                if time.monotonic() > deadline or self.proc.poll() is not None:
                    raise RuntimeError("mpv did not start")
                time.sleep(0.05)

    def _reader(self) -> None:
        buf = b""
        while True:
            try:
                chunk = self.sock.recv(65536)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if "request_id" in msg and msg["request_id"] in self._pending:
                    self._pending.pop(msg["request_id"]).set_result(msg)
                elif msg.get("event") == "property-change":
                    self.state[msg["name"]] = msg.get("data")
                    if msg["name"] != "time-pos":
                        self.on_change(msg["name"], msg.get("data"))
                elif msg.get("event"):
                    self.on_change("event:" + msg["event"], msg)

    def _send(self, payload: dict) -> Future:
        with self._lock:
            self._req += 1
            payload["request_id"] = self._req
            fut: Future = Future()
            self._pending[self._req] = fut
            try:
                self.sock.sendall(json.dumps(payload).encode() + b"\n")
            except OSError:
                self._pending.pop(self._req, None)
                fut.set_exception(RuntimeError("mpv connection lost"))
        return fut

    def command(self, *args, wait: bool = False):
        fut = self._send({"command": list(args)})
        if wait:
            return fut.result(timeout=5).get("data")
        return None

    def get(self, name: str):
        return self.command("get_property", name, wait=True)

    def set(self, name: str, value) -> None:
        self.command("set_property", name, value)

    def append(self, url: str) -> None:
        self.command("loadfile", url, "append")

    def insert_next(self, url: str) -> None:
        pos = self.state.get("playlist-pos")
        if pos is None or pos < 0:
            self.command("loadfile", url, "append-play")
        else:
            self.command("loadfile", url, "insert-at", pos + 1)

    def replace_all(self, urls: list[str], start: int = 0) -> None:
        self.command("playlist-clear")
        self.command("stop")
        for url in urls:
            self.append(url)
        if urls:
            self.play_index(start)

    def play_index(self, index: int) -> None:
        self.command("playlist-play-index", index)

    def remove(self, index: int) -> None:
        self.command("playlist-remove", index)

    def move(self, src: int, dst: int) -> None:
        self.command("playlist-move", src, dst)

    def clear(self) -> None:
        self.command("playlist-clear")
        self.command("stop")

    def toggle_pause(self) -> None:
        self.command("cycle", "pause")

    def seek(self, seconds: float) -> None:
        self.command("seek", seconds, "relative")

    def seek_to(self, seconds: float) -> None:
        self.command("seek", seconds, "absolute")

    def set_volume(self, value: float) -> None:
        self.set("volume", max(0, min(100, value)))

    def next(self) -> None:
        self.command("playlist-next", "force")

    def prev(self) -> None:
        self.command("playlist-prev", "force")

    def volume(self, delta: int) -> None:
        self.command("add", "volume", delta)

    def toggle_video(self) -> bool:
        self.video = not self.video
        self.set("ytdl-format", VIDEO_FORMAT if self.video else AUDIO_FORMAT)
        self.set("vid", "auto" if self.video else "no")
        self.set("force-window", "yes" if self.video else "no")
        pos = self.state.get("playlist-pos")
        if isinstance(pos, int) and pos >= 0:
            url = self.get(f"playlist/{pos}/filename")
            t = self.state.get("time-pos") or 0
            self.command("loadfile", url, "insert-at-play", pos + 1, f"start={int(t)}")
            self.remove(pos)
        return self.video

    def quit(self) -> None:
        try:
            self.command("quit")
            self.proc.wait(timeout=2)
        except Exception:
            self.proc.kill()
        try:
            os.unlink(self.sock_path)
        except FileNotFoundError:
            pass
