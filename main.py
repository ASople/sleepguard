"""SleepGuard entry point."""

from __future__ import annotations

import argparse
import tkinter as tk

from sleepguard.system import enable_dpi_awareness, set_windows_app_user_model_id
from sleepguard.ui import SleepGuardApp


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="SleepGuard — Smart PC Auto-Shutdown utility for Windows."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Launch in safe dry-run mode (no real shutdown/sleep executed).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    set_windows_app_user_model_id()
    enable_dpi_awareness()
    root = tk.Tk()
    SleepGuardApp(root, dry_run=args.dry_run)
    root.mainloop()


if __name__ == "__main__":
    main()
