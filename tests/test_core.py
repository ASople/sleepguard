"""Unit tests for SleepGuard trigger engine and action executor."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sleepguard.core import (
    ActionExecutor,
    CpuTrigger,
    DownloadTrigger,
    IdleTrigger,
    PowerAction,
    ProcessTrigger,
    SystemSnapshot,
    TimerTrigger,
    format_duration,
    format_speed,
)
from sleepguard.system import get_asset_path


class FormattersTests(unittest.TestCase):
    def test_format_speed(self) -> None:
        self.assertEqual(format_speed(0), "0 KB/s")
        self.assertEqual(format_speed(500), "500 KB/s")
        self.assertEqual(format_speed(1024), "1.0 MB/s")
        self.assertEqual(format_speed(1536), "1.5 MB/s")

    def test_format_duration(self) -> None:
        self.assertEqual(format_duration(0), "00:00")
        self.assertEqual(format_duration(65), "01:05")
        self.assertEqual(format_duration(3661), "01:01:01")


class DownloadTriggerTests(unittest.TestCase):
    def test_ignores_warmup_none_tick(self) -> None:
        trig = DownloadTrigger(threshold_kbps=500, hold_seconds=10)
        res = trig.update(SystemSnapshot(download_kbps=None), dt_seconds=5)
        self.assertFalse(res.triggered)
        self.assertEqual(trig.low_seconds, 0.0)

    def test_triggers_after_continuous_low_speed(self) -> None:
        trig = DownloadTrigger(threshold_kbps=500, hold_seconds=10)
        res1 = trig.update(SystemSnapshot(download_kbps=200), dt_seconds=6)
        self.assertFalse(res1.triggered)
        self.assertAlmostEqual(res1.remaining_seconds or 0.0, 4.0)

        res2 = trig.update(SystemSnapshot(download_kbps=100), dt_seconds=4)
        self.assertTrue(res2.triggered)
        self.assertEqual(res2.progress_ratio, 1.0)

    def test_resets_when_speed_recovers(self) -> None:
        trig = DownloadTrigger(threshold_kbps=500, hold_seconds=10)
        trig.update(SystemSnapshot(download_kbps=100), dt_seconds=7)
        self.assertEqual(trig.low_seconds, 7.0)

        res_high = trig.update(SystemSnapshot(download_kbps=2500), dt_seconds=1)
        self.assertFalse(res_high.triggered)
        self.assertEqual(trig.low_seconds, 0.0)

    def test_wait_for_activity_mode(self) -> None:
        trig = DownloadTrigger(threshold_kbps=500, hold_seconds=5, wait_for_activity=True)
        res_idle = trig.update(SystemSnapshot(download_kbps=10), dt_seconds=10)
        self.assertFalse(res_idle.triggered)
        self.assertEqual(trig.low_seconds, 0.0)

        trig.update(SystemSnapshot(download_kbps=4000), dt_seconds=1)
        res_done = trig.update(SystemSnapshot(download_kbps=50), dt_seconds=5)
        self.assertTrue(res_done.triggered)


class ProcessTriggerTests(unittest.TestCase):
    def test_stays_idle_while_running_and_triggers_after_grace(self) -> None:
        trig = ProcessTrigger(process_name="Steam.exe", grace_seconds=15)
        res_run = trig.update(SystemSnapshot(running_processes={"steam.exe", "explorer.exe"}), 5)
        self.assertFalse(res_run.triggered)
        self.assertTrue(trig.was_running)

        res_wait = trig.update(SystemSnapshot(running_processes={"explorer.exe"}), 10)
        self.assertFalse(res_wait.triggered)

        res_done = trig.update(SystemSnapshot(running_processes={"explorer.exe"}), 5)
        self.assertTrue(res_done.triggered)

    def test_resets_grace_if_process_restarts(self) -> None:
        trig = ProcessTrigger(process_name="blender.exe", grace_seconds=10)
        trig.update(SystemSnapshot(running_processes={"blender.exe"}), 1)
        trig.update(SystemSnapshot(running_processes=set()), 8)
        self.assertEqual(trig.absent_seconds, 8.0)

        trig.update(SystemSnapshot(running_processes={"Blender.exe"}), 1)
        self.assertEqual(trig.absent_seconds, 0.0)


class CpuTriggerTests(unittest.TestCase):
    def test_triggers_after_low_cpu_and_resets_on_spike(self) -> None:
        trig = CpuTrigger(threshold_percent=10, hold_seconds=20)
        trig.update(SystemSnapshot(cpu_percent=5.0), 12)
        self.assertEqual(trig.low_seconds, 12.0)

        trig.update(SystemSnapshot(cpu_percent=42.0), 1)
        self.assertEqual(trig.low_seconds, 0.0)

        res1 = trig.update(SystemSnapshot(cpu_percent=8.0), 10)
        self.assertFalse(res1.triggered)
        res2 = trig.update(SystemSnapshot(cpu_percent=3.0), 10)
        self.assertTrue(res2.triggered)


class TimerTriggerTests(unittest.TestCase):
    def test_duration_countdown(self) -> None:
        trig = TimerTrigger.from_duration(90)
        res1 = trig.update(SystemSnapshot(), 30)
        self.assertFalse(res1.triggered)
        self.assertAlmostEqual(res1.remaining_seconds or 0.0, 60.0)

        res2 = trig.update(SystemSnapshot(), 60)
        self.assertTrue(res2.triggered)

    def test_clock_time_today_and_next_day(self) -> None:
        now = datetime(2026, 12, 14, 22, 0, 0)
        trig_today = TimerTrigger.from_clock_time(23, 30, now=now)
        self.assertAlmostEqual(trig_today.total_seconds, 5400.0)

        trig_tomorrow = TimerTrigger.from_clock_time(1, 0, now=now)
        self.assertAlmostEqual(trig_tomorrow.total_seconds, 3 * 3600.0)


class IdleTriggerTests(unittest.TestCase):
    def test_idle_threshold(self) -> None:
        trig = IdleTrigger(idle_threshold_seconds=300)
        res_below = trig.update(SystemSnapshot(idle_seconds=299), 1)
        self.assertFalse(res_below.triggered)

        res_hit = trig.update(SystemSnapshot(idle_seconds=300), 1)
        self.assertTrue(res_hit.triggered)


class ActionExecutorTests(unittest.TestCase):
    def test_dry_run_never_calls_runner(self) -> None:
        called: list[PowerAction] = []

        def fake_runner(action: PowerAction) -> str:
            called.append(action)
            return "REAL"

        executor = ActionExecutor(dry_run=True, runner=fake_runner)
        msg = executor.execute(PowerAction.SHUTDOWN)
        self.assertEqual(called, [])
        self.assertIn("[DRY RUN]", msg)
        self.assertIn(PowerAction.SHUTDOWN.label, msg)

    def test_live_calls_injected_runner(self) -> None:
        called: list[PowerAction] = []

        def fake_runner(action: PowerAction) -> str:
            called.append(action)
            return f"OK:{action.key}"

        executor = ActionExecutor(dry_run=False, runner=fake_runner)
        msg = executor.execute(PowerAction.SLEEP)
        self.assertEqual(called, [PowerAction.SLEEP])
        self.assertEqual(msg, "OK:sleep")


class AssetsTests(unittest.TestCase):
    def test_custom_icons_exist(self) -> None:
        self.assertTrue(get_asset_path("sleepguard.png").is_file())
        self.assertTrue(get_asset_path("sleepguard.ico").is_file())


if __name__ == "__main__":
    unittest.main()
