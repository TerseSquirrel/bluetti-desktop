"""Reading history: every sample for the last hour, one-minute averages for 24 hours.

Kept in memory and saved as JSON in the app data folder, so the 24 h chart
survives restarts.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Sample:
    t: float
    power_in: float
    power_out: float
    soc: float | None


RAW_SECONDS = 3600
MINUTE_SECONDS = 24 * 3600


class History:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.raw: list[Sample] = []
        self.minutes: list[Sample] = []
        self._bucket: list[Sample] = []
        self._bucket_start: float | None = None
        if path:
            self.load()

    def add(self, power_in: float, power_out: float, soc: float | None, t: float | None = None) -> None:
        t = time.time() if t is None else t
        s = Sample(t, power_in, power_out, soc)
        self.raw.append(s)
        minute = t - t % 60
        if self._bucket_start is not None and minute != self._bucket_start:
            self._flush_bucket()
        self._bucket_start = minute
        self._bucket.append(s)
        self._trim(t)

    def series(self, seconds: float, now: float | None = None) -> list[Sample]:
        """Samples for the last ``seconds``: raw up to an hour, minute averages beyond."""
        now = time.time() if now is None else now
        start = now - seconds
        if seconds <= RAW_SECONDS:
            return [s for s in self.raw if s.t >= start]
        current = [self._average(self._bucket)] if self._bucket else []
        return [s for s in self.minutes + current if s.t >= start]

    def _flush_bucket(self) -> None:
        if self._bucket:
            self.minutes.append(self._average(self._bucket))
        self._bucket = []

    @staticmethod
    def _average(samples: list[Sample]) -> Sample:
        n = len(samples)
        socs = [s.soc for s in samples if s.soc is not None]
        return Sample(
            t=samples[0].t - samples[0].t % 60 + 30,
            power_in=sum(s.power_in for s in samples) / n,
            power_out=sum(s.power_out for s in samples) / n,
            soc=sum(socs) / len(socs) if socs else None,
        )

    def _trim(self, now: float) -> None:
        if self.raw and self.raw[0].t < now - RAW_SECONDS:
            self.raw = [s for s in self.raw if s.t >= now - RAW_SECONDS]
        if self.minutes and self.minutes[0].t < now - MINUTE_SECONDS:
            self.minutes = [s for s in self.minutes if s.t >= now - MINUTE_SECONDS]

    # ----------------------------------------------------------- persistence

    def save(self) -> None:
        if not self.path:
            return
        data = {
            "version": 1,
            "raw": [[s.t, s.power_in, s.power_out, s.soc] for s in self.raw],
            "minutes": [[s.t, s.power_in, s.power_out, s.soc] for s in self.minutes + (
                [self._average(self._bucket)] if self._bucket else [])],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, self.path)

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text())
            self.raw = [Sample(*row) for row in data.get("raw", [])]
            self.minutes = [Sample(*row) for row in data.get("minutes", [])]
        except (OSError, ValueError, TypeError):
            self.raw, self.minutes = [], []
        self._trim(time.time())
