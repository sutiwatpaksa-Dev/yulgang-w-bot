"""Command-line runner: wires the bot together and runs it until a halt, a failure or a stop.

Exit codes: 0 stopped by signal / stop file, 1 Halt from the policy, 2 driver failure,
3 config error. Never logs config contents or paths, frames, or text read from the screen.
"""
from __future__ import annotations

import argparse
import functools
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from bot.brain import DRIVER_FAILURE_PREFIX, Brain, StepResult
from bot import notify
from bot.config import BotConfig, ConfigError, load_config
from bot.driver.adb import DriverError
from bot.stats import Stats
from bot.stopper import Stopper

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
log = logging.getLogger("bot.runner")

EXIT_STOPPED, EXIT_HALT, EXIT_DRIVER, EXIT_CONFIG = 0, 1, 2, 3


def resolve_path(p: str | Path) -> Path:
    """Relative paths are taken against the repo root, not the current directory."""
    path = Path(p)
    return path if path.is_absolute() else REPO_ROOT / path


def build(cfg: BotConfig, stopper: Stopper, clock: Callable[[], float],
          templates_dir: str | Path = "assets/templates",
          capture_dir: str | Path = "captures") -> Brain:
    # Imported here so the CLI (and its tests) don't need cv2/numpy until a real run.
    from bot.driver.adb import AdbDriver
    from bot.states.detector import Detector
    from bot.states.executor import Executor
    from bot.states.policy import Policy
    from bot.vision.templates import TemplateLibrary

    driver = AdbDriver(cfg)
    detector = Detector(TemplateLibrary(str(templates_dir)), cfg.package)
    policy = Policy(cfg, clock)
    executor = Executor(driver, sleep=stopper.wait, capture_dir=capture_dir,
                        should_stop=lambda: stopper.stopped)
    return Brain(cfg, driver, detector, policy, executor, sleep=stopper.wait)


class StepLogger:
    """Logs a step only when the state changes or actions were taken."""

    def __init__(self):
        self._prev: str | None = None

    def observe(self, result: StepResult) -> None:
        new = result.snapshot.state.name
        if new != self._prev or result.actions:
            msg = f"{self._prev or 'start'} -> {new}"
            if result.actions:
                msg += " " + repr(result.actions)
            log.info(msg)
        self._prev = new


def describe_snapshot(snap) -> str:
    return (f"state={snap.state.name} app={snap.app} hp={snap.hp} mp={snap.mp} "
            f"matches={sorted(snap.matches)}")


def _setup_logging(log_dir: Path) -> list[logging.Handler]:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter(LOG_FORMAT)
    file_h = RotatingFileHandler(log_dir / "bot.log", maxBytes=5 * 1024 * 1024, backupCount=5,
                                 encoding="utf-8")
    console_h = logging.StreamHandler(sys.stderr)
    root = logging.getLogger("bot")
    root.setLevel(logging.INFO)
    handlers = [file_h, console_h]
    for h in handlers:
        h.setFormatter(fmt)
        root.addHandler(h)
    return handlers


def _teardown_logging(handlers: list[logging.Handler]) -> None:
    root = logging.getLogger("bot")
    for h in handlers:
        root.removeHandler(h)
        h.close()


def main(argv: list[str] | None = None, build=None, make_channels=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bot")
    ap.add_argument("--config", required=True)
    ap.add_argument("--log-dir", default="logs")
    ap.add_argument("--capture-dir", default="captures")
    ap.add_argument("--stop-file", default=None)
    ap.add_argument("--templates", default="assets/templates")
    args = ap.parse_args(argv)

    handlers = _setup_logging(resolve_path(args.log_dir))
    restore_signals = None
    try:
        stopper = Stopper(resolve_path(args.stop_file) if args.stop_file else None)
        if threading.current_thread() is threading.main_thread():
            restore_signals = stopper.install_signals()
        clock = time.monotonic
        started = clock()
        stats = Stats(clock)
        step_logger = StepLogger()
        last: list = [None]
        monitor: list = [None]  # notify.Monitor, created once the config is loaded (D31)

        def on_step(result: StepResult) -> None:
            last[0] = result.snapshot
            step_logger.observe(result)
            stats.observe(result)
            stats.maybe_flush()
            if monitor[0] is not None:
                monitor[0].on_step(result)

        reason: str | None = None
        code = EXIT_STOPPED
        try:
            cfg = load_config(resolve_path(args.config))
            try:
                channels, status = (make_channels or notify.build_channels)(
                    cfg, resolve_path(args.log_dir), clock)
                monitor[0] = notify.Monitor(cfg, channels, status, clock)
            except Exception as e:  # notifications are never worth a crash
                log.warning("notifications unavailable (%s)", type(e).__name__)
            builder = build if build is not None else functools.partial(
                globals()["build"], templates_dir=resolve_path(args.templates),
                capture_dir=resolve_path(args.capture_dir))
            brain = builder(cfg, stopper, clock)
            reason = brain.run(should_stop=lambda: stopper.stopped, on_step=on_step)
            if reason is None:
                code = EXIT_STOPPED
            elif reason.startswith(DRIVER_FAILURE_PREFIX):
                code = EXIT_DRIVER
            else:
                code = EXIT_HALT
        except ConfigError as e:
            log.error("config error")  # the message may name a path: stderr only
            print(f"CONFIG ERROR: {e}", file=sys.stderr)
            return EXIT_CONFIG
        except DriverError as e:
            reason = f"{DRIVER_FAILURE_PREFIX}{e}"
            code = EXIT_DRIVER

        if reason is not None:
            log.error("halt: %s", reason)
            print(f"HALT: {reason}", file=sys.stderr)
        if last[0] is not None:
            log.info("last snapshot: %s", describe_snapshot(last[0]))
        log.info("stats: %s", stats.summary())
        if monitor[0] is not None:
            # Halt / driver failure / stop are ALWAYS announced, whatever the event toggles say.
            kind = {EXIT_HALT: "halt", EXIT_DRIVER: "driver_failure"}.get(code, "stopped")
            detail = reason if kind == "halt" and reason else ""  # fixed text only for the rest
            try:
                monitor[0].finish(kind, code, state=last[0].state.name if last[0] else "",
                                  detail=detail)
            except Exception as e:
                log.warning("final notification failed (%s)", type(e).__name__)
        log.info("exit=%d run_seconds=%.0f", code, clock() - started)
        return code
    finally:
        if restore_signals is not None:
            restore_signals()
        _teardown_logging(handlers)
