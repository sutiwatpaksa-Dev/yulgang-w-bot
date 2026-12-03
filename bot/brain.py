"""Brain: the poll loop wiring screencap -> detect -> decide -> execute (design §2, D14)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from bot.config import BotConfig
from bot.driver.adb import DriverError
from bot.states.types import Action, Snapshot


DRIVER_FAILURE_PREFIX = "driver failure: "


@dataclass(frozen=True)
class StepResult:
    snapshot: Snapshot
    actions: list[Action]
    halt: str | None
    # timing of this step in ms (run log); not part of the result's identity
    step_ms: float = field(default=0.0, compare=False)
    screencap_ms: float = field(default=0.0, compare=False)


class Brain:
    def __init__(self, cfg: BotConfig, driver, detector, policy, executor,
                 sleep: Callable[[float], None] = time.sleep,
                 timer: Callable[[], float] = time.perf_counter):
        self._timer = timer
        self._cfg = cfg
        self._driver = driver
        self._detector = detector
        self._policy = policy
        self._executor = executor
        self._sleep = sleep

    @property
    def driver(self):
        return self._driver

    @property
    def executor(self):
        return self._executor

    def step(self) -> StepResult:
        t0 = self._timer()
        frame = self._driver.screencap()
        t1 = self._timer()
        app = self._driver.current_app()
        snapshot = self._detector.detect(frame, app)
        actions = self._policy.decide(snapshot)
        halt = self._executor.execute(actions, frame)
        t2 = self._timer()
        return StepResult(snapshot, actions, halt, round((t2 - t0) * 1000.0, 3),
                          round((t1 - t0) * 1000.0, 3))

    def run(self, should_stop: Callable[[], bool] | None = None,
            on_step: Callable[[StepResult], None] | None = None) -> str | None:
        """Poll until a Halt, a driver failure, or `should_stop()`. Returns the halt reason."""
        while True:
            if should_stop is not None and should_stop():
                return None
            try:
                result = self.step()
            except DriverError as e:
                return f"{DRIVER_FAILURE_PREFIX}{e}"
            if on_step is not None:
                on_step(result)
            if result.halt:
                return result.halt
            self._sleep(self._cfg.poll_interval_s)
