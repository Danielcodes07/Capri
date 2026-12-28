"""Start, health-check, reuse and stop llama-server instances.

Shared by the assistant, the benchmark and setup's self-test, so all three use
one start-up path. A server this process did not start is never stopped.
"""
from __future__ import annotations

import atexit
import json
import logging
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from core import assets, config
from core.errors import CapriError, Code

log = logging.getLogger("capri.model_server")

POLL_INTERVAL_S = 0.1
STOP_GRACE_S = 5.0
WATCHDOG_CODE = (
    "import os, signal, sys\n"
    "sys.stdin.buffer.read()\n"
    "try:\n    os.kill(int(sys.argv[1]), signal.SIGTERM)\nexcept OSError:\n    pass\n"
)


@dataclass(frozen=True)
class ServerSpec:
    name: str
    model: Path
    port: int
    context: int
    mmproj: Path | None = None
    extra_args: tuple[str, ...] = ()

    @property
    def base_url(self) -> str:
        return f"http://{config.HOST}:{self.port}"


def vision_spec(gpu: bool = False) -> ServerSpec:
    return ServerSpec(
        name="vision",
        model=assets.VISION_MODEL.path,
        mmproj=assets.VISION_MMPROJ.path,
        port=config.VISION_PORT,
        context=config.VISION_CONTEXT,
        extra_args=(
            "--image-min-tokens", str(config.IMAGE_MIN_TOKENS),
            "--image-max-tokens", str(config.IMAGE_MAX_TOKENS),
            "-ngl", "99" if gpu else "0",
        ),
    )


def planner_spec(gpu: bool = False) -> ServerSpec:
    return ServerSpec(
        name="planner",
        model=assets.PLANNER_MODEL.path,
        port=config.PLANNER_PORT,
        context=config.PLANNER_CONTEXT,
        extra_args=("-ngl", "99" if gpu else "0"),
    )


def _get_json(url: str, timeout: float = 2.0) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            body = json.loads(error.read() or b"{}")
        except json.JSONDecodeError:
            body = {}
        return error.code, body
    except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError, OSError):
        return 0, {}


def port_is_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((config.HOST, port)) == 0


def running_model_path(spec: ServerSpec) -> str | None:
    status, body = _get_json(f"{spec.base_url}/props")
    if status != 200:
        return None
    return str(body.get("model_path", ""))


def is_ready(spec: ServerSpec) -> bool:
    status, _ = _get_json(f"{spec.base_url}/health")
    return status == 200


@dataclass
class ManagedServer:
    spec: ServerSpec
    process: subprocess.Popen | None = None
    started_by_us: bool = False
    log_path: Path | None = None
    restarts: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def ensure_running(self, timeout: float = config.SERVER_START_TIMEOUT_S) -> None:
        with self._lock:
            if self._reuse_existing():
                return
            self._launch()
            self._wait_until_ready(timeout)

    def _reuse_existing(self) -> bool:
        if self.process is not None and self.process.poll() is None and is_ready(self.spec):
            return True
        if not port_is_open(self.spec.port):
            return False
        model_path = running_model_path(self.spec)
        if model_path is None:
            status, _ = _get_json(f"{self.spec.base_url}/health")
            if status == 503:
                log.info("%s server on port %s is still loading; waiting for it", self.spec.name, self.spec.port)
                self._wait_until_ready(config.SERVER_START_TIMEOUT_S)
                return True
            raise CapriError(Code.PORT_TAKEN, f"port {self.spec.port}")
        if Path(model_path).name != self.spec.model.name:
            raise CapriError(Code.PORT_TAKEN, f"port {self.spec.port} serves {Path(model_path).name}")
        log.info("reusing running %s server on port %s", self.spec.name, self.spec.port)
        return True

    def _command(self) -> list[str]:
        binary = assets.llama_server_executable()
        if binary is None:
            raise CapriError(Code.SERVER_BINARY_MISSING)
        missing = [p.name for p in (self.spec.model, self.spec.mmproj) if p is not None and not p.is_file()]
        if missing:
            raise CapriError(Code.MODEL_FILES_MISSING, ", ".join(missing))
        command = [
            str(binary),
            "-m", str(self.spec.model),
            "--host", config.HOST,
            "--port", str(self.spec.port),
            "-c", str(self.spec.context),
            "-t", str(config.cpu_threads()),
            "--jinja",
            "--chat-template-kwargs", json.dumps({"enable_thinking": False}),
            "--temp", str(config.TEMPERATURE),
            "--seed", str(config.SEED),
            "--no-webui",
            "-np", "1",
            "--prio", str(config.SERVER_PRIORITY),
            "--cache-ram", str(config.PROMPT_CACHE_MIB),
        ]
        if self.spec.mmproj is not None:
            command += ["--mmproj", str(self.spec.mmproj)]
        return command + list(self.spec.extra_args)

    def _launch(self) -> None:
        command = self._command()
        config.ensure_dir(config.LOGS_DIR)
        self.log_path = config.LOGS_DIR / f"server_{self.spec.name}.log"
        log_handle = self.log_path.open("w", encoding="utf-8", errors="replace")
        # no console window: Capri itself may run without one (pythonw)
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        log.info("starting %s server: %s", self.spec.name, " ".join(command))
        self.process = subprocess.Popen(
            command,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=creation_flags,
            cwd=str(assets.PROJECT_ROOT),
        )
        self.started_by_us = True
        self._start_watchdog()
        _register_for_cleanup(self)

    def _start_watchdog(self) -> None:
        """Stop the server even if this process is killed: the watchdog exits on pipe EOF."""
        assert self.process is not None
        try:
            self.watchdog = subprocess.Popen(
                [sys.executable, "-c", WATCHDOG_CODE, str(self.process.pid)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        except OSError:
            log.warning("could not start the server watchdog; the server is still stopped on normal exit")
            self.watchdog = None

    def _wait_until_ready(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process is not None and self.process.poll() is not None:
                raise CapriError(Code.SERVER_FAILED_TO_START, self._log_tail())
            if is_ready(self.spec):
                log.info("%s server ready on port %s", self.spec.name, self.spec.port)
                return
            time.sleep(POLL_INTERVAL_S)
        self.stop()
        raise CapriError(Code.SERVER_START_TIMEOUT, f"after {timeout:.0f}s")

    def _log_tail(self, lines: int = 15) -> str:
        if self.log_path is None or not self.log_path.exists():
            return ""
        text = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        tail = " | ".join(text[-lines:])
        if "failed to allocate" in tail or "out of memory" in tail.lower():
            return "out of memory: " + tail
        return tail

    def restart_once_after_crash(self) -> None:
        if self.restarts >= 1:
            raise CapriError(Code.SERVER_CRASHED, "it already restarted once")
        self.restarts += 1
        log.warning("%s server crashed; restarting once", self.spec.name)
        self.stop()
        self.ensure_running()

    def is_alive(self) -> bool:
        if self.started_by_us:
            return self.process is not None and self.process.poll() is None
        return is_ready(self.spec)

    def stop(self) -> None:
        if not self.started_by_us or self.process is None:
            return
        watchdog = getattr(self, "watchdog", None)
        if watchdog is not None and watchdog.poll() is None:
            watchdog.kill()
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=STOP_GRACE_S)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=STOP_GRACE_S)
        log.info("%s server stopped", self.spec.name)
        self.process = None
        self.started_by_us = False


_managed: list[ManagedServer] = []
_cleanup_installed = False


def _stop_all(*_args: object) -> None:
    for server in list(_managed):
        try:
            server.stop()
        except Exception:
            log.exception("failed to stop %s server", server.spec.name)


def _signal_handler(signum: int, _frame: object) -> None:
    _stop_all()
    raise SystemExit(128 + signum)


def _register_for_cleanup(server: ManagedServer) -> None:
    global _cleanup_installed
    if server not in _managed:
        _managed.append(server)
    if _cleanup_installed:
        return
    atexit.register(_stop_all)
    if threading.current_thread() is threading.main_thread():
        for name in ("SIGINT", "SIGTERM", "SIGBREAK", "SIGHUP"):
            sig = getattr(signal, name, None)
            if sig is not None:
                try:
                    signal.signal(sig, _signal_handler)
                except (ValueError, OSError):
                    pass
    _cleanup_installed = True


def stop_all() -> None:
    _stop_all()
