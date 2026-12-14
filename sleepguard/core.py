"""Pure, unit-testable trigger engine and power action executor for SleepGuard."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Callable


class PowerAction(Enum):
    """Supported Windows power actions."""

    SHUTDOWN = ("shutdown", "Shut Down PC")
    SLEEP = ("sleep", "Sleep")
    HIBERNATE = ("hibernate", "Hibernate")
    LOCK = ("lock", "Lock Screen")

    def __init__(self, key: str, label: str) -> None:
        self.key = key
        self.label = label


@dataclass(frozen=True)
class SystemSnapshot:
    """Single-tick snapshot of system metrics."""

    download_kbps: float | None = None
    cpu_percent: float = 0.0
    running_processes: set[str] = field(default_factory=set)
    idle_seconds: float = 0.0


@dataclass(frozen=True)
class TriggerStatus:
    """Trigger state after an update tick."""

    triggered: bool
    reason: str
    status_text: str
    progress_ratio: float = 0.0
    remaining_seconds: float | None = None


def format_speed(kbps: float) -> str:
    """Formats download speed in KB/s or MB/s."""
    safe_kbps = max(0.0, float(kbps))
    if safe_kbps >= 1024.0:
        return f"{safe_kbps / 1024.0:.1f} MB/s"
    return f"{safe_kbps:.0f} KB/s"


def format_duration(seconds: float) -> str:
    """Formats a duration into MM:SS or HH:MM:SS."""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


class DownloadTrigger:
    """Fires when download speed stays below a threshold for a given duration."""

    def __init__(
        self,
        threshold_kbps: float,
        hold_seconds: float,
        wait_for_activity: bool = False,
    ) -> None:
        if threshold_kbps < 0:
            raise ValueError("threshold_kbps cannot be negative")
        if hold_seconds <= 0:
            raise ValueError("hold_seconds must be greater than 0")
        self.threshold_kbps = float(threshold_kbps)
        self.hold_seconds = float(hold_seconds)
        self.wait_for_activity = bool(wait_for_activity)
        self.low_seconds = 0.0
        self.saw_activity = not self.wait_for_activity

    def reset(self) -> None:
        self.low_seconds = 0.0
        self.saw_activity = not self.wait_for_activity

    def update(self, snapshot: SystemSnapshot, dt_seconds: float) -> TriggerStatus:
        dt = max(0.0, float(dt_seconds))
        kbps = snapshot.download_kbps
        if kbps is None:
            return TriggerStatus(
                triggered=False,
                reason="",
                status_text="Measuring network speed...",
                progress_ratio=0.0,
                remaining_seconds=None,
            )

        if kbps > self.threshold_kbps:
            self.saw_activity = True
            self.low_seconds = 0.0
            return TriggerStatus(
                triggered=False,
                reason="",
                status_text=(
                    f"Downloading: {format_speed(kbps)} "
                    f"(threshold < {format_speed(self.threshold_kbps)})"
                ),
                progress_ratio=0.0,
                remaining_seconds=None,
            )

        if not self.saw_activity:
            return TriggerStatus(
                triggered=False,
                reason="",
                status_text=(
                    f"Waiting for download activity (> {format_speed(self.threshold_kbps)}), "
                    f"current: {format_speed(kbps)}"
                ),
                progress_ratio=0.0,
                remaining_seconds=None,
            )

        self.low_seconds += dt
        remaining = max(0.0, self.hold_seconds - self.low_seconds)
        ratio = min(1.0, self.low_seconds / self.hold_seconds)

        if self.low_seconds >= self.hold_seconds:
            reason = (
                f"Download speed stayed below {format_speed(self.threshold_kbps)} "
                f"for {format_duration(self.hold_seconds)}"
            )
            return TriggerStatus(
                triggered=True,
                reason=reason,
                status_text="Download finished — preparing action",
                progress_ratio=1.0,
                remaining_seconds=0.0,
            )

        return TriggerStatus(
            triggered=False,
            reason="",
            status_text=(
                f"Low speed ({format_speed(kbps)}): "
                f"{format_duration(remaining)} left of {format_duration(self.hold_seconds)}"
            ),
            progress_ratio=ratio,
            remaining_seconds=remaining,
        )


class ProcessTrigger:
    """Fires after a selected process exits (with a grace period)."""

    def __init__(self, process_name: str, grace_seconds: float = 20.0) -> None:
        cleaned = process_name.strip()
        if not cleaned:
            raise ValueError("Process name cannot be empty")
        if grace_seconds <= 0:
            raise ValueError("grace_seconds must be greater than 0")
        self.process_name = cleaned
        self._target_lower = cleaned.lower()
        self.grace_seconds = float(grace_seconds)
        self.absent_seconds = 0.0
        self.was_running = False

    def reset(self) -> None:
        self.absent_seconds = 0.0
        self.was_running = False

    def update(self, snapshot: SystemSnapshot, dt_seconds: float) -> TriggerStatus:
        dt = max(0.0, float(dt_seconds))
        running_lower = {p.lower() for p in snapshot.running_processes}

        if self._target_lower in running_lower:
            self.was_running = True
            self.absent_seconds = 0.0
            return TriggerStatus(
                triggered=False,
                reason="",
                status_text=f"Process '{self.process_name}' is running...",
                progress_ratio=0.0,
                remaining_seconds=None,
            )

        self.absent_seconds += dt
        remaining = max(0.0, self.grace_seconds - self.absent_seconds)
        ratio = min(1.0, self.absent_seconds / self.grace_seconds)

        if self.absent_seconds >= self.grace_seconds:
            reason = (
                f"Process '{self.process_name}' exited "
                f"(absent for {format_duration(self.grace_seconds)})"
            )
            return TriggerStatus(
                triggered=True,
                reason=reason,
                status_text=f"Process '{self.process_name}' finished",
                progress_ratio=1.0,
                remaining_seconds=0.0,
            )

        prefix = (
            f"'{self.process_name}' closed"
            if self.was_running
            else f"'{self.process_name}' not found"
        )
        return TriggerStatus(
            triggered=False,
            reason="",
            status_text=f"{prefix} — verifying: {format_duration(remaining)}",
            progress_ratio=ratio,
            remaining_seconds=remaining,
        )


class CpuTrigger:
    """Fires when CPU usage stays at or below a threshold for a given duration."""

    def __init__(self, threshold_percent: float, hold_seconds: float) -> None:
        if not (0.0 <= threshold_percent <= 100.0):
            raise ValueError("threshold_percent must be between 0 and 100")
        if hold_seconds <= 0:
            raise ValueError("hold_seconds must be greater than 0")
        self.threshold_percent = float(threshold_percent)
        self.hold_seconds = float(hold_seconds)
        self.low_seconds = 0.0

    def reset(self) -> None:
        self.low_seconds = 0.0

    def update(self, snapshot: SystemSnapshot, dt_seconds: float) -> TriggerStatus:
        dt = max(0.0, float(dt_seconds))
        cpu = float(snapshot.cpu_percent)

        if cpu > self.threshold_percent:
            self.low_seconds = 0.0
            return TriggerStatus(
                triggered=False,
                reason="",
                status_text=f"CPU load: {cpu:.0f}% (threshold <= {self.threshold_percent:.0f}%)",
                progress_ratio=0.0,
                remaining_seconds=None,
            )

        self.low_seconds += dt
        remaining = max(0.0, self.hold_seconds - self.low_seconds)
        ratio = min(1.0, self.low_seconds / self.hold_seconds)

        if self.low_seconds >= self.hold_seconds:
            reason = (
                f"CPU load stayed <= {self.threshold_percent:.0f}% "
                f"for {format_duration(self.hold_seconds)}"
            )
            return TriggerStatus(
                triggered=True,
                reason=reason,
                status_text="CPU load dropped — preparing action",
                progress_ratio=1.0,
                remaining_seconds=0.0,
            )

        return TriggerStatus(
            triggered=False,
            reason="",
            status_text=(
                f"CPU {cpu:.0f}% (<= {self.threshold_percent:.0f}%): "
                f"{format_duration(remaining)} left"
            ),
            progress_ratio=ratio,
            remaining_seconds=remaining,
        )


class TimerTrigger:
    """Countdown timer by duration or until a specific clock time."""

    def __init__(self, total_seconds: float, label: str = "") -> None:
        if total_seconds <= 0:
            raise ValueError("total_seconds must be greater than 0")
        self.total_seconds = float(total_seconds)
        self.remaining_seconds = float(total_seconds)
        self.label = label

    @classmethod
    def from_duration(cls, total_seconds: float) -> TimerTrigger:
        return cls(total_seconds=total_seconds, label="Timer")

    @classmethod
    def from_clock_time(
        cls,
        hour: int,
        minute: int,
        now: datetime | None = None,
    ) -> TimerTrigger:
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("Invalid time of day")
        current = now or datetime.now()
        target = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= current:
            target += timedelta(days=1)
        delta = (target - current).total_seconds()
        return cls(total_seconds=max(1.0, delta), label=f"Scheduled for {hour:02d}:{minute:02d}")

    def reset(self) -> None:
        self.remaining_seconds = self.total_seconds

    def update(self, snapshot: SystemSnapshot, dt_seconds: float) -> TriggerStatus:
        dt = max(0.0, float(dt_seconds))
        self.remaining_seconds = max(0.0, self.remaining_seconds - dt)
        elapsed = self.total_seconds - self.remaining_seconds
        ratio = min(1.0, elapsed / self.total_seconds)

        if self.remaining_seconds <= 0.0:
            reason = (
                f"{self.label} elapsed"
                if self.label
                else f"Timer elapsed ({format_duration(self.total_seconds)})"
            )
            return TriggerStatus(
                triggered=True,
                reason=reason,
                status_text="Time is up — preparing action",
                progress_ratio=1.0,
                remaining_seconds=0.0,
            )

        prefix = f"{self.label}: " if self.label else "Remaining: "
        return TriggerStatus(
            triggered=False,
            reason="",
            status_text=f"{prefix}{format_duration(self.remaining_seconds)} left",
            progress_ratio=ratio,
            remaining_seconds=self.remaining_seconds,
        )


class IdleTrigger:
    """Fires when mouse and keyboard idle time exceeds the threshold."""

    def __init__(self, idle_threshold_seconds: float) -> None:
        if idle_threshold_seconds <= 0:
            raise ValueError("idle_threshold_seconds must be greater than 0")
        self.idle_threshold_seconds = float(idle_threshold_seconds)

    def reset(self) -> None:
        return None

    def update(self, snapshot: SystemSnapshot, dt_seconds: float) -> TriggerStatus:
        idle = max(0.0, float(snapshot.idle_seconds))
        ratio = min(1.0, idle / self.idle_threshold_seconds)
        remaining = max(0.0, self.idle_threshold_seconds - idle)

        if idle >= self.idle_threshold_seconds:
            reason = (
                f"PC has been idle for {format_duration(idle)} "
                f"(threshold {format_duration(self.idle_threshold_seconds)})"
            )
            return TriggerStatus(
                triggered=True,
                reason=reason,
                status_text="Idle threshold reached — preparing action",
                progress_ratio=1.0,
                remaining_seconds=0.0,
            )

        return TriggerStatus(
            triggered=False,
            reason="",
            status_text=(
                f"Idle time: {format_duration(idle)} / "
                f"{format_duration(self.idle_threshold_seconds)}"
            ),
            progress_ratio=ratio,
            remaining_seconds=remaining,
        )


class ActionExecutor:
    """Executes Windows power actions with safe dry-run support."""

    def __init__(
        self,
        dry_run: bool = False,
        runner: Callable[[PowerAction], str] | None = None,
    ) -> None:
        self.dry_run = bool(dry_run)
        self._runner = runner

    def execute(self, action: PowerAction) -> str:
        if self.dry_run:
            return f"[DRY RUN] Would execute action: {action.label}"
        if self._runner is not None:
            return self._runner(action)
        from .system import perform_power_action

        return perform_power_action(action)
