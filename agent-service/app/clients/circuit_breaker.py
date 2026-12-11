"""A circuit breaker per model.

When a model keeps failing (rate limits, 5xx, timeouts), calling it again
only adds latency and load. After `threshold` consecutive failures the
breaker OPENS: calls skip that model immediately (the AI client tries the
fallback model, or reports "AI temporarily unavailable"). After `cooldown`
seconds it goes HALF-OPEN and lets exactly one trial call through: success
closes it, failure opens it for another cooldown.

    closed --N failures--> open --cooldown--> half-open --success--> closed
                                                  \\--failure--> open

State is per process (each worker or API process learns on its own), which
is enough to stop one process from hammering a struggling provider.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.observability import BREAKER_STATE


@dataclass
class CircuitBreaker:
    name: str
    threshold: int = 5
    cooldown_seconds: float = 30.0
    clock: Callable[[], float] = time.monotonic
    failures: int = 0
    state: str = "closed"  # closed, open, half_open
    opened_at: float = 0.0
    _trial_in_flight: bool = field(default=False, repr=False)

    def _set(self, state: str) -> None:
        self.state = state
        BREAKER_STATE.labels(model=self.name).set({"closed": 0, "half_open": 1, "open": 2}[state])

    def allow(self) -> bool:
        """May a call go to this model now?"""
        if self.state == "closed":
            return True
        if self.state == "open":
            if self.clock() - self.opened_at < self.cooldown_seconds:
                return False
            self._set("half_open")
            self._trial_in_flight = False
        # half-open: exactly one trial call at a time
        if self._trial_in_flight:
            return False
        self._trial_in_flight = True
        return True

    def record_success(self) -> None:
        self.failures = 0
        self._trial_in_flight = False
        if self.state != "closed":
            self._set("closed")

    def record_failure(self) -> None:
        self._trial_in_flight = False
        if self.state == "half_open":
            self._open()
            return
        self.failures += 1
        if self.failures >= self.threshold:
            self._open()

    def _open(self) -> None:
        self.opened_at = self.clock()
        self.failures = 0
        self._set("open")
