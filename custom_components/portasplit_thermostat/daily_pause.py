"""Daily appliance pause in Home Assistant's local time."""

from dataclasses import dataclass
from datetime import datetime, time


@dataclass(frozen=True)
class DailyPause:
    """A local-time range, including ranges that cross midnight."""

    start: time
    end: time

    @property
    def settings(self) -> list[str]:
        return [self.start.isoformat(), self.end.isoformat()]

    def contains(self, local: datetime) -> bool:
        current = local.time()
        if self.start == self.end:
            return False
        if self.start < self.end:
            return self.start <= current < self.end
        return current >= self.start or current < self.end
