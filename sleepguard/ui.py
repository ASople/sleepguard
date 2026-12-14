"""Modern dark tkinter GUI for SleepGuard with live charts and topmost warning dialog."""

from __future__ import annotations

import collections
from datetime import datetime
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from . import APP_NAME, APP_VERSION
from .core import (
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
from .system import (
    SystemMonitor,
    apply_window_icon,
    apply_windows_dark_titlebar,
    get_asset_path,
)

BG_APP = "#0D1117"
BG_CARD = "#161B22"
BG_SUBTLE = "#21262D"
BG_INPUT = "#0D1117"
BORDER = "#30363D"
ACCENT = "#10B981"
ACCENT_HOVER = "#059669"
CYAN = "#38BDF8"
AMBER = "#F59E0B"
DANGER = "#EF4444"
DANGER_HOVER = "#DC2626"
TEXT_PRIMARY = "#F0F6FC"
TEXT_SECONDARY = "#8B949E"

FONT_FAMILY = "Segoe UI"


class LiveChart(tk.Canvas):
    """Live 60-second area/line chart (network speed or CPU %) on Canvas."""

    def __init__(
        self,
        parent: tk.Widget,
        accent_color: str = CYAN,
        fill_color: str = "#132F3F",
        threshold_color: str = AMBER,
        unit_formatter: Callable[[float], str] | None = None,
        min_ceil: float = 100.0,
        height: int = 128,
    ) -> None:
        super().__init__(
            parent,
            height=height,
            bg=BG_INPUT,
            highlightthickness=1,
            highlightbackground=BORDER,
            bd=0,
        )
        self.accent_color = accent_color
        self.fill_color = fill_color
        self.threshold_color = threshold_color
        self.unit_formatter = unit_formatter or (lambda v: f"{v:.0f}")
        self.min_ceil = float(min_ceil)
        self.values: collections.deque[float] = collections.deque([0.0] * 60, maxlen=60)
        self.threshold: float | None = None
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_threshold(self, value: float | None) -> None:
        self.threshold = value
        self.redraw()

    def push(self, value: float) -> None:
        self.values.append(max(0.0, float(value)))
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 40 or h < 40:
            return

        pad_l, pad_r, pad_t, pad_b = 10, 10, 18, 12
        plot_w = max(1, w - pad_l - pad_r)
        plot_h = max(1, h - pad_t - pad_b)

        peak_val = max(self.values) if self.values else 0.0
        max_y = max(self.min_ceil, peak_val * 1.15)
        if self.threshold is not None:
            max_y = max(max_y, self.threshold * 1.25)

        for frac in (0.25, 0.5, 0.75):
            gy = pad_t + plot_h * frac
            self.create_line(pad_l, gy, w - pad_r, gy, fill="#1B222C", dash=(2, 4))

        if self.threshold is not None and max_y > 0:
            ty = pad_t + plot_h * (1.0 - min(1.0, self.threshold / max_y))
            self.create_line(
                pad_l,
                ty,
                w - pad_r,
                ty,
                fill=self.threshold_color,
                dash=(5, 4),
                width=1.5,
            )
            self.create_text(
                w - pad_r - 2,
                max(pad_t + 6, ty - 8),
                text=f"Threshold: {self.unit_formatter(self.threshold)}",
                fill=self.threshold_color,
                anchor="e",
                font=(FONT_FAMILY, 8),
            )

        pts = list(self.values)
        n = len(pts)
        if n >= 2:
            step_x = plot_w / (n - 1)
            coords: list[float] = []
            for idx, val in enumerate(pts):
                x = pad_l + idx * step_x
                y = pad_t + plot_h * (1.0 - min(1.0, val / max_y))
                coords.extend((x, y))

            poly_coords = [pad_l, pad_t + plot_h, *coords, pad_l + plot_w, pad_t + plot_h]
            self.create_polygon(*poly_coords, fill=self.fill_color, outline="")
            self.create_line(*coords, fill=self.accent_color, width=2, smooth=False)

        current_val = pts[-1] if pts else 0.0
        self.create_text(
            pad_l + 2,
            8,
            text=f"Now: {self.unit_formatter(current_val)}   |   Peak (60s): {self.unit_formatter(peak_val)}",
            fill=TEXT_SECONDARY,
            anchor="w",
            font=(FONT_FAMILY, 8, "bold"),
        )


class WarningDialog(tk.Toplevel):
    """Topmost countdown warning window with Cancel, +15 Minutes, and Execute Now."""

    def __init__(
        self,
        parent: tk.Misc,
        reason: str,
        action: PowerAction,
        countdown_seconds: int,
        dry_run: bool,
        on_cancel: Callable[[], None],
        on_snooze: Callable[[], None],
        on_execute: Callable[[], None],
    ) -> None:
        super().__init__(parent)
        self.reason = reason
        self.action = action
        self.total_seconds = max(5, int(countdown_seconds))
        self.remaining = self.total_seconds
        self.dry_run = dry_run
        self.on_cancel = on_cancel
        self.on_snooze = on_snooze
        self.on_execute = on_execute
        self._after_id: str | None = None
        self._closed = False

        self.title(f"{APP_NAME} — Action Confirmation")
        self.configure(bg=BG_APP)
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.transient(parent.winfo_toplevel())
        self.protocol("WM_DELETE_WINDOW", self._handle_cancel)
        self.bind("<Escape>", lambda _e: self._handle_cancel())

        self._build_ui()
        self._center_on_screen()
        apply_window_icon(self)
        apply_windows_dark_titlebar(self)

        try:
            import winsound

            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass

        self._tick()

    def _build_ui(self) -> None:
        wrap = tk.Frame(self, bg=BG_APP, padx=22, pady=18)
        wrap.pack(fill="both", expand=True)

        header = tk.Frame(wrap, bg=BG_APP)
        header.pack(fill="x")

        title_lbl = tk.Label(
            header,
            text=f"Upcoming action: {self.action.label}",
            bg=BG_APP,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 13, "bold"),
        )
        title_lbl.pack(side="left")

        if self.dry_run:
            badge = tk.Label(
                header,
                text="DRY-RUN MODE",
                bg="#3B2F13",
                fg=AMBER,
                font=(FONT_FAMILY, 8, "bold"),
                padx=8,
                pady=3,
            )
            badge.pack(side="right")

        reason_lbl = tk.Label(
            wrap,
            text=self.reason,
            bg=BG_APP,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9),
            wraplength=430,
            justify="left",
        )
        reason_lbl.pack(fill="x", pady=(8, 12))

        timer_card = tk.Frame(
            wrap,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            padx=16,
            pady=14,
        )
        timer_card.pack(fill="x", pady=(0, 14))

        self.countdown_label = tk.Label(
            timer_card,
            text=f"{self.remaining}",
            bg=BG_CARD,
            fg=AMBER,
            font=(FONT_FAMILY, 34, "bold"),
        )
        self.countdown_label.pack()

        tk.Label(
            timer_card,
            text="seconds remaining",
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9),
        ).pack(pady=(0, 10))

        self.progress = ttk.Progressbar(
            timer_card,
            orient="horizontal",
            mode="determinate",
            maximum=self.total_seconds,
            value=self.remaining,
            style="Warning.Horizontal.TProgressbar",
        )
        self.progress.pack(fill="x")

        btn_row = tk.Frame(wrap, bg=BG_APP)
        btn_row.pack(fill="x")

        cancel_btn = tk.Button(
            btn_row,
            text="Cancel",
            command=self._handle_cancel,
            bg=BG_SUBTLE,
            fg=TEXT_PRIMARY,
            activebackground="#30363D",
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            padx=16,
            pady=9,
            font=(FONT_FAMILY, 10, "bold"),
            cursor="hand2",
        )
        cancel_btn.pack(side="left", expand=True, fill="x", padx=(0, 6))

        snooze_btn = tk.Button(
            btn_row,
            text="+15 Minutes",
            command=self._handle_snooze,
            bg="#1F3A52",
            fg=CYAN,
            activebackground="#274B6B",
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            padx=16,
            pady=9,
            font=(FONT_FAMILY, 10, "bold"),
            cursor="hand2",
        )
        snooze_btn.pack(side="left", expand=True, fill="x", padx=6)

        exec_btn = tk.Button(
            btn_row,
            text="Execute Now",
            command=self._handle_execute,
            bg=DANGER,
            fg="#FFFFFF",
            activebackground=DANGER_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=14,
            pady=9,
            font=(FONT_FAMILY, 10, "bold"),
            cursor="hand2",
        )
        exec_btn.pack(side="left", expand=True, fill="x", padx=(6, 0))

    def _center_on_screen(self) -> None:
        self.update_idletasks()
        w = max(470, self.winfo_reqwidth())
        h = max(270, self.winfo_reqheight())
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _tick(self) -> None:
        if self._closed:
            return
        self.countdown_label.configure(text=str(self.remaining))
        self.progress.configure(value=self.remaining)
        if self.remaining <= 0:
            self._handle_execute()
            return
        self.remaining -= 1
        self._after_id = self.after(1000, self._tick)

    def _cleanup(self) -> None:
        self._closed = True
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self.winfo_exists():
            self.destroy()

    def _handle_cancel(self) -> None:
        self._cleanup()
        self.on_cancel()

    def _handle_snooze(self) -> None:
        self._cleanup()
        self.on_snooze()

    def _handle_execute(self) -> None:
        self._cleanup()
        self.on_execute()


class SleepGuardApp:
    """Main SleepGuard application window."""

    def __init__(
        self,
        root: tk.Tk,
        dry_run: bool = False,
        monitor: SystemMonitor | None = None,
        executor: ActionExecutor | None = None,
    ) -> None:
        self.root = root
        self.monitor = monitor or SystemMonitor()
        self.executor = executor or ActionExecutor(dry_run=dry_run)

        self.active_mode = "download"
        self.is_monitoring = False
        self.active_trigger = None
        self.warning_dialog: WarningDialog | None = None
        self._tick_after_id: str | None = None
        self._last_tick_time = time.monotonic()
        self._all_processes: list[str] = []

        # UI state variables
        self.dry_run_var = tk.BooleanVar(value=bool(dry_run))
        self.action_var = tk.StringVar(value=PowerAction.SHUTDOWN.label)
        self.warning_sec_var = tk.StringVar(value="60 sec")

        # Tab 1: Download
        self.net_threshold_var = tk.StringVar(value="500")
        self.net_hold_min_var = tk.StringVar(value="2")
        self.net_wait_activity_var = tk.BooleanVar(value=False)

        # Tab 2: App / CPU
        self.proc_submode_var = tk.StringVar(value="process")
        self.proc_search_var = tk.StringVar(value="")
        self.proc_selected_var = tk.StringVar(value="")
        self.proc_grace_sec_var = tk.StringVar(value="20")
        self.cpu_threshold_var = tk.StringVar(value="10")
        self.cpu_hold_min_var = tk.StringVar(value="3")

        # Tab 3: Timer / Clock
        self.timer_submode_var = tk.StringVar(value="countdown")
        self.timer_hours_var = tk.StringVar(value="0")
        self.timer_minutes_var = tk.StringVar(value="30")
        self.clock_hour_var = tk.StringVar(value="02")
        self.clock_min_var = tk.StringVar(value="00")

        # Tab 4: Idle
        self.idle_minutes_var = tk.StringVar(value="30")

        self._configure_window()
        self._configure_styles()
        self._build_layout()
        self._refresh_processes()
        self._switch_mode("download")
        self._schedule_tick()

    def _configure_window(self) -> None:
        self.root.title(f"{APP_NAME} — Smart PC Auto-Shutdown")
        self.root.geometry("800x710")
        self.root.minsize(740, 640)
        self.root.configure(bg=BG_APP)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        apply_window_icon(self.root)
        apply_windows_dark_titlebar(self.root)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure(
            "Emerald.Horizontal.TProgressbar",
            troughcolor=BG_SUBTLE,
            background=ACCENT,
            bordercolor=BORDER,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=8,
        )
        style.configure(
            "Warning.Horizontal.TProgressbar",
            troughcolor=BG_SUBTLE,
            background=AMBER,
            bordercolor=BORDER,
            lightcolor=AMBER,
            darkcolor=AMBER,
            thickness=8,
        )

    def _build_layout(self) -> None:
        container = tk.Frame(self.root, bg=BG_APP, padx=18, pady=14)
        container.pack(fill="both", expand=True)

        # Header
        header = tk.Frame(container, bg=BG_APP)
        header.pack(fill="x", pady=(0, 12))

        brand_row = tk.Frame(header, bg=BG_APP)
        brand_row.pack(side="left")

        self._header_logo_img = self._load_header_logo(38)
        if self._header_logo_img is not None:
            tk.Label(
                brand_row,
                image=self._header_logo_img,
                bg=BG_APP,
                bd=0,
            ).pack(side="left", padx=(0, 12))

        title_box = tk.Frame(brand_row, bg=BG_APP)
        title_box.pack(side="left")

        tk.Label(
            title_box,
            text=f"{APP_NAME} v{APP_VERSION}",
            bg=BG_APP,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 16, "bold"),
        ).pack(anchor="w")

        tk.Label(
            title_box,
            text="Smart PC shutdown by download completion, running app, CPU load, timer, or idle time",
            bg=BG_APP,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w")

        self.status_pill = tk.Label(
            header,
            text="Idle",
            bg=BG_SUBTLE,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9, "bold"),
            padx=12,
            pady=5,
        )
        self.status_pill.pack(side="right", anchor="center")

        # Segmented mode tabs
        tab_bar = tk.Frame(
            container,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            padx=4,
            pady=4,
        )
        tab_bar.pack(fill="x", pady=(0, 12))

        self.tab_buttons: dict[str, tk.Button] = {}
        tabs = [
            ("download", "🌐 Download (Network)"),
            ("process", "⚙ App / CPU"),
            ("timer", "⏱ Timer / Clock"),
            ("idle", "🖱 Idle"),
        ]
        for key, label in tabs:
            btn = tk.Button(
                tab_bar,
                text=label,
                command=lambda k=key: self._switch_mode(k),
                bg=BG_CARD,
                fg=TEXT_SECONDARY,
                activebackground=BG_SUBTLE,
                activeforeground=TEXT_PRIMARY,
                relief="flat",
                bd=0,
                padx=10,
                pady=8,
                font=(FONT_FAMILY, 9, "bold"),
                cursor="hand2",
            )
            btn.pack(side="left", expand=True, fill="x", padx=2)
            self.tab_buttons[key] = btn

        # Active mode container
        self.mode_container = tk.Frame(
            container,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            padx=16,
            pady=14,
        )
        self.mode_container.pack(fill="both", expand=True, pady=(0, 12))

        self.mode_frames: dict[str, tk.Frame] = {
            "download": self._build_download_tab(self.mode_container),
            "process": self._build_process_tab(self.mode_container),
            "timer": self._build_timer_tab(self.mode_container),
            "idle": self._build_idle_tab(self.mode_container),
        }

        self._build_bottom_panel(container)

    @staticmethod
    def _load_header_logo(size: int) -> tk.PhotoImage | None:
        png_path = get_asset_path("sleepguard.png")
        if not png_path.is_file():
            return None
        try:
            from PIL import Image, ImageTk

            img = Image.open(png_path).convert("RGBA").resize(
                (size, size), Image.Resampling.LANCZOS
            )
            return ImageTk.PhotoImage(img)
        except Exception:
            try:
                raw = tk.PhotoImage(file=str(png_path))
                factor = max(1, raw.width() // size)
                return raw.subsample(factor, factor)
            except Exception:
                return None

    def _make_preset_button(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=BG_SUBTLE,
            fg=TEXT_PRIMARY,
            activebackground="#30363D",
            activeforeground=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_FAMILY, 8, "bold"),
            cursor="hand2",
        )

    def _make_entry(self, parent: tk.Widget, textvariable: tk.StringVar, width: int = 8) -> tk.Entry:
        return tk.Entry(
            parent,
            textvariable=textvariable,
            width=width,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=(FONT_FAMILY, 10),
        )

    def _build_download_tab(self, parent: tk.Frame) -> tk.Frame:
        frame = tk.Frame(parent, bg=BG_CARD)

        tk.Label(
            frame,
            text="Trigger when download speed drops below threshold",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 11, "bold"),
        ).pack(anchor="w")

        tk.Label(
            frame,
            text="Great for Steam, Epic Games, browsers, and torrents — your PC stays on while downloading.",
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w", pady=(2, 12))

        row1 = tk.Frame(frame, bg=BG_CARD)
        row1.pack(fill="x", pady=(0, 8))

        tk.Label(
            row1,
            text="Speed threshold (KB/s):",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
            width=22,
            anchor="w",
        ).pack(side="left")

        self._make_entry(row1, self.net_threshold_var, width=8).pack(side="left", padx=(0, 8))
        for label, val in (("200 KB/s", "200"), ("500 KB/s", "500"), ("1 MB/s", "1024"), ("2 MB/s", "2048")):
            self._make_preset_button(
                row1, label, lambda v=val: self._set_net_threshold(v)
            ).pack(side="left", padx=3)

        row2 = tk.Frame(frame, bg=BG_CARD)
        row2.pack(fill="x", pady=(0, 8))

        tk.Label(
            row2,
            text="Hold below threshold (min):",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
            width=22,
            anchor="w",
        ).pack(side="left")

        self._make_entry(row2, self.net_hold_min_var, width=8).pack(side="left", padx=(0, 8))
        for label, val in (("1 min", "1"), ("2 min", "2"), ("3 min", "3"), ("5 min", "5")):
            self._make_preset_button(
                row2, label, lambda v=val: self.net_hold_min_var.set(v)
            ).pack(side="left", padx=3)

        chk = tk.Checkbutton(
            frame,
            text="Wait for active download above threshold first (prevents premature trigger)",
            variable=self.net_wait_activity_var,
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            selectcolor=BG_SUBTLE,
            activebackground=BG_CARD,
            activeforeground=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9),
            bd=0,
            highlightthickness=0,
        )
        chk.pack(anchor="w", pady=(2, 10))

        self.net_chart = LiveChart(
            frame,
            accent_color=CYAN,
            fill_color="#132F3F",
            threshold_color=AMBER,
            unit_formatter=format_speed,
            min_ceil=1024.0,
            height=140,
        )
        self.net_chart.set_threshold(500.0)
        self.net_chart.pack(fill="both", expand=True)
        self.net_threshold_var.trace_add("write", lambda *_: self._sync_net_chart_threshold())

        return frame

    def _set_net_threshold(self, value: str) -> None:
        self.net_threshold_var.set(value)
        self._sync_net_chart_threshold()

    def _sync_net_chart_threshold(self) -> None:
        try:
            val = max(0.0, float(self.net_threshold_var.get().replace(",", ".")))
            self.net_chart.set_threshold(val)
        except Exception:
            pass

    def _build_process_tab(self, parent: tk.Frame) -> tk.Frame:
        frame = tk.Frame(parent, bg=BG_CARD)

        mode_row = tk.Frame(frame, bg=BG_CARD)
        mode_row.pack(fill="x", pady=(0, 10))

        for val, text in (
            ("process", "When an app (process) closes"),
            ("cpu", "When CPU load drops"),
        ):
            rb = tk.Radiobutton(
                mode_row,
                text=text,
                variable=self.proc_submode_var,
                value=val,
                command=self._toggle_proc_submode,
                bg=BG_CARD,
                fg=TEXT_PRIMARY,
                selectcolor=BG_SUBTLE,
                activebackground=BG_CARD,
                activeforeground=TEXT_PRIMARY,
                font=(FONT_FAMILY, 10, "bold"),
                bd=0,
                highlightthickness=0,
            )
            rb.pack(side="left", padx=(0, 18))

        # Sub-panel 1: Process
        self.proc_panel = tk.Frame(frame, bg=BG_CARD)
        self.proc_panel.pack(fill="both", expand=True)

        search_row = tk.Frame(self.proc_panel, bg=BG_CARD)
        search_row.pack(fill="x", pady=(0, 8))

        tk.Label(
            search_row,
            text="Filter processes:",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(0, 8))

        search_entry = self._make_entry(search_row, self.proc_search_var, width=26)
        search_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.proc_search_var.trace_add("write", lambda *_: self._filter_processes())

        self._make_preset_button(search_row, "↻ Refresh", self._refresh_processes).pack(
            side="right"
        )

        list_wrap = tk.Frame(self.proc_panel, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER)
        list_wrap.pack(fill="both", expand=True, pady=(0, 8))

        self.proc_listbox = tk.Listbox(
            list_wrap,
            height=6,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            selectbackground=ACCENT,
            selectforeground="#FFFFFF",
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=(FONT_FAMILY, 9),
        )
        sb = ttk.Scrollbar(list_wrap, orient="vertical", command=self.proc_listbox.yview)
        self.proc_listbox.configure(yscrollcommand=sb.set)
        self.proc_listbox.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        sb.pack(side="right", fill="y")
        self.proc_listbox.bind("<<ListboxSelect>>", self._on_process_select)

        grace_row = tk.Frame(self.proc_panel, bg=BG_CARD)
        grace_row.pack(fill="x")

        tk.Label(
            grace_row,
            text="Selected:",
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9),
        ).pack(side="left")

        self.proc_chosen_label = tk.Label(
            grace_row,
            text="none",
            bg=BG_CARD,
            fg=CYAN,
            font=(FONT_FAMILY, 9, "bold"),
        )
        self.proc_chosen_label.pack(side="left", padx=(6, 16))

        tk.Label(
            grace_row,
            text="Grace period after exit (sec):",
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9),
        ).pack(side="left")

        self._make_entry(grace_row, self.proc_grace_sec_var, width=5).pack(side="left", padx=6)

        # Sub-panel 2: CPU
        self.cpu_panel = tk.Frame(frame, bg=BG_CARD)

        cpu_r1 = tk.Frame(self.cpu_panel, bg=BG_CARD)
        cpu_r1.pack(fill="x", pady=(0, 8))
        tk.Label(
            cpu_r1,
            text="CPU usage threshold (%):",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
            width=24,
            anchor="w",
        ).pack(side="left")
        self._make_entry(cpu_r1, self.cpu_threshold_var, width=6).pack(side="left", padx=(0, 8))
        for label, val in (("5%", "5"), ("10%", "10"), ("15%", "15"), ("20%", "20")):
            self._make_preset_button(
                cpu_r1, label, lambda v=val: self._set_cpu_threshold(v)
            ).pack(side="left", padx=3)

        cpu_r2 = tk.Frame(self.cpu_panel, bg=BG_CARD)
        cpu_r2.pack(fill="x", pady=(0, 10))
        tk.Label(
            cpu_r2,
            text="Hold below threshold (min):",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
            width=24,
            anchor="w",
        ).pack(side="left")
        self._make_entry(cpu_r2, self.cpu_hold_min_var, width=6).pack(side="left", padx=(0, 8))
        for label, val in (("1 min", "1"), ("3 min", "3"), ("5 min", "5")):
            self._make_preset_button(
                cpu_r2, label, lambda v=val: self.cpu_hold_min_var.set(v)
            ).pack(side="left", padx=3)

        self.cpu_chart = LiveChart(
            self.cpu_panel,
            accent_color=ACCENT,
            fill_color="#12382D",
            threshold_color=AMBER,
            unit_formatter=lambda v: f"{v:.0f}%",
            min_ceil=100.0,
            height=140,
        )
        self.cpu_chart.set_threshold(10.0)
        self.cpu_chart.pack(fill="both", expand=True)
        self.cpu_threshold_var.trace_add("write", lambda *_: self._sync_cpu_chart_threshold())

        return frame

    def _set_cpu_threshold(self, value: str) -> None:
        self.cpu_threshold_var.set(value)
        self._sync_cpu_chart_threshold()

    def _sync_cpu_chart_threshold(self) -> None:
        try:
            val = max(0.0, min(100.0, float(self.cpu_threshold_var.get().replace(",", "."))))
            self.cpu_chart.set_threshold(val)
        except Exception:
            pass

    def _toggle_proc_submode(self) -> None:
        if self.proc_submode_var.get() == "process":
            self.cpu_panel.pack_forget()
            self.proc_panel.pack(fill="both", expand=True)
        else:
            self.proc_panel.pack_forget()
            self.cpu_panel.pack(fill="both", expand=True)

    def _refresh_processes(self) -> None:
        self._all_processes = self.monitor.list_user_processes()
        self._filter_processes()

    def _filter_processes(self) -> None:
        query = self.proc_search_var.get().strip().lower()
        self.proc_listbox.delete(0, tk.END)
        for name in self._all_processes:
            if not query or query in name.lower():
                self.proc_listbox.insert(tk.END, name)

    def _on_process_select(self, _event: tk.Event) -> None:
        sel = self.proc_listbox.curselection()
        if not sel:
            return
        name = self.proc_listbox.get(sel[0])
        self.proc_selected_var.set(name)
        self.proc_chosen_label.configure(text=name)

    def _build_timer_tab(self, parent: tk.Frame) -> tk.Frame:
        frame = tk.Frame(parent, bg=BG_CARD)

        mode_row = tk.Frame(frame, bg=BG_CARD)
        mode_row.pack(fill="x", pady=(0, 12))

        for val, text in (
            ("countdown", "Countdown timer (after N minutes)"),
            ("clock", "At a specific time of day"),
        ):
            tk.Radiobutton(
                mode_row,
                text=text,
                variable=self.timer_submode_var,
                value=val,
                command=self._toggle_timer_submode,
                bg=BG_CARD,
                fg=TEXT_PRIMARY,
                selectcolor=BG_SUBTLE,
                activebackground=BG_CARD,
                activeforeground=TEXT_PRIMARY,
                font=(FONT_FAMILY, 10, "bold"),
                bd=0,
                highlightthickness=0,
            ).pack(side="left", padx=(0, 18))

        self.countdown_panel = tk.Frame(frame, bg=BG_CARD)
        self.countdown_panel.pack(fill="x")

        preset_row = tk.Frame(self.countdown_panel, bg=BG_CARD)
        preset_row.pack(fill="x", pady=(0, 12))
        tk.Label(
            preset_row,
            text="Quick presets:",
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9),
        ).pack(side="left", padx=(0, 8))
        for label, h, m in (
            ("15 min", "0", "15"),
            ("30 min", "0", "30"),
            ("45 min", "0", "45"),
            ("1 hr", "1", "0"),
            ("2 hr", "2", "0"),
        ):
            self._make_preset_button(
                preset_row,
                label,
                lambda hh=h, mm=m: (self.timer_hours_var.set(hh), self.timer_minutes_var.set(mm)),
            ).pack(side="left", padx=3)

        custom_row = tk.Frame(self.countdown_panel, bg=BG_CARD)
        custom_row.pack(fill="x")
        tk.Label(
            custom_row,
            text="Custom duration:",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(0, 8))
        self._make_entry(custom_row, self.timer_hours_var, width=5).pack(side="left")
        tk.Label(custom_row, text="hr", bg=BG_CARD, fg=TEXT_SECONDARY, font=(FONT_FAMILY, 9)).pack(
            side="left", padx=(4, 12)
        )
        self._make_entry(custom_row, self.timer_minutes_var, width=5).pack(side="left")
        tk.Label(custom_row, text="min", bg=BG_CARD, fg=TEXT_SECONDARY, font=(FONT_FAMILY, 9)).pack(
            side="left", padx=(4, 0)
        )

        self.clock_panel = tk.Frame(frame, bg=BG_CARD)
        clock_row = tk.Frame(self.clock_panel, bg=BG_CARD)
        clock_row.pack(fill="x", pady=(0, 8))

        tk.Label(
            clock_row,
            text="Run action at (24h):",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(0, 10))
        self._make_entry(clock_row, self.clock_hour_var, width=4).pack(side="left")
        tk.Label(clock_row, text=":", bg=BG_CARD, fg=TEXT_PRIMARY, font=(FONT_FAMILY, 11, "bold")).pack(
            side="left", padx=4
        )
        self._make_entry(clock_row, self.clock_min_var, width=4).pack(side="left")

        tk.Label(
            self.clock_panel,
            text="If that time has already passed today, it will trigger tomorrow at that time.",
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w")

        return frame

    def _toggle_timer_submode(self) -> None:
        if self.timer_submode_var.get() == "countdown":
            self.clock_panel.pack_forget()
            self.countdown_panel.pack(fill="x")
        else:
            self.countdown_panel.pack_forget()
            self.clock_panel.pack(fill="x")

    def _build_idle_tab(self, parent: tk.Frame) -> tk.Frame:
        frame = tk.Frame(parent, bg=BG_CARD)

        tk.Label(
            frame,
            text="Trigger when mouse and keyboard are idle",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 11, "bold"),
        ).pack(anchor="w")

        tk.Label(
            frame,
            text="Handy if you step away from your desk or fall asleep.",
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            font=(FONT_FAMILY, 9),
        ).pack(anchor="w", pady=(2, 14))

        row = tk.Frame(frame, bg=BG_CARD)
        row.pack(fill="x", pady=(0, 14))

        tk.Label(
            row,
            text="Idle threshold (min):",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(0, 8))
        self._make_entry(row, self.idle_minutes_var, width=6).pack(side="left", padx=(0, 8))
        for label, val in (("15 min", "15"), ("30 min", "30"), ("45 min", "45"), ("1 hr", "60")):
            self._make_preset_button(
                row, label, lambda v=val: self.idle_minutes_var.set(v)
            ).pack(side="left", padx=3)

        self.idle_live_label = tk.Label(
            frame,
            text="Current idle time: 00:00",
            bg=BG_SUBTLE,
            fg=CYAN,
            font=(FONT_FAMILY, 10, "bold"),
            padx=12,
            pady=10,
        )
        self.idle_live_label.pack(anchor="w")

        return frame

    def _build_bottom_panel(self, parent: tk.Frame) -> None:
        card = tk.Frame(
            parent,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            padx=16,
            pady=12,
        )
        card.pack(fill="x")

        settings_row = tk.Frame(card, bg=BG_CARD)
        settings_row.pack(fill="x", pady=(0, 10))

        tk.Label(
            settings_row,
            text="Action:",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(0, 6))

        action_menu = ttk.Combobox(
            settings_row,
            textvariable=self.action_var,
            values=[a.label for a in PowerAction],
            state="readonly",
            width=16,
        )
        action_menu.pack(side="left", padx=(0, 14))

        tk.Label(
            settings_row,
            text="Warning:",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left", padx=(0, 6))

        warn_menu = ttk.Combobox(
            settings_row,
            textvariable=self.warning_sec_var,
            values=["30 sec", "60 sec", "120 sec"],
            state="readonly",
            width=9,
        )
        warn_menu.pack(side="left", padx=(0, 14))

        self.dry_run_chk = tk.Checkbutton(
            settings_row,
            text="🧪 Dry-Run Mode (no real shutdown)",
            variable=self.dry_run_var,
            command=self._on_dry_run_toggle,
            bg=BG_CARD,
            fg=AMBER,
            selectcolor=BG_SUBTLE,
            activebackground=BG_CARD,
            activeforeground=AMBER,
            font=(FONT_FAMILY, 9, "bold"),
            bd=0,
            highlightthickness=0,
        )
        self.dry_run_chk.pack(side="right")

        action_row = tk.Frame(card, bg=BG_CARD)
        action_row.pack(fill="x", pady=(0, 8))

        self.start_btn = tk.Button(
            action_row,
            text="▶ Start Monitoring",
            command=self._toggle_monitoring,
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground=ACCENT_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=18,
            pady=10,
            font=(FONT_FAMILY, 10, "bold"),
            cursor="hand2",
        )
        self.start_btn.pack(side="left", padx=(0, 14))

        status_col = tk.Frame(action_row, bg=BG_CARD)
        status_col.pack(side="left", fill="x", expand=True)

        self.live_status_label = tk.Label(
            status_col,
            text="Ready. Pick a mode above and click Start Monitoring.",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=(FONT_FAMILY, 9),
            anchor="w",
        )
        self.live_status_label.pack(fill="x", pady=(0, 5))

        self.progress_bar = ttk.Progressbar(
            status_col,
            orient="horizontal",
            mode="determinate",
            maximum=100,
            value=0,
            style="Emerald.Horizontal.TProgressbar",
        )
        self.progress_bar.pack(fill="x")

        self.log_text = tk.Text(
            card,
            height=3,
            bg=BG_INPUT,
            fg=TEXT_SECONDARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            font=(FONT_FAMILY, 8),
            state="disabled",
            wrap="word",
        )
        self.log_text.pack(fill="x", pady=(4, 0))
        self._append_log("SleepGuard started. Enable Dry-Run Mode to test safely.")

    def _switch_mode(self, mode_key: str) -> None:
        if self.is_monitoring:
            self._stop_monitoring("Switched mode — monitoring stopped.")
        self.active_mode = mode_key
        for key, btn in self.tab_buttons.items():
            if key == mode_key:
                btn.configure(bg=ACCENT, fg="#FFFFFF", activebackground=ACCENT_HOVER)
            else:
                btn.configure(bg=BG_CARD, fg=TEXT_SECONDARY, activebackground=BG_SUBTLE)

        for key, frm in self.mode_frames.items():
            if key == mode_key:
                frm.pack(fill="both", expand=True)
            else:
                frm.pack_forget()

    def _on_dry_run_toggle(self) -> None:
        self.executor.dry_run = bool(self.dry_run_var.get())
        state = "enabled (PC will not shut down)" if self.executor.dry_run else "disabled (live power action)"
        self._append_log(f"Dry-Run Mode {state}.")
        self._update_status_pill()

    def _update_status_pill(self) -> None:
        if self.is_monitoring:
            prefix = "🧪 Dry Run · " if self.executor.dry_run else ""
            self.status_pill.configure(
                text=f"{prefix}Monitoring",
                bg="#12382D",
                fg=ACCENT,
            )
        elif self.executor.dry_run:
            self.status_pill.configure(
                text="🧪 Dry-Run Mode",
                bg="#3B2F13",
                fg=AMBER,
            )
        else:
            self.status_pill.configure(
                text="Idle",
                bg=BG_SUBTLE,
                fg=TEXT_SECONDARY,
            )

    def _selected_action(self) -> PowerAction:
        label = self.action_var.get()
        for act in PowerAction:
            if act.label == label:
                return act
        return PowerAction.SHUTDOWN

    def _selected_warning_seconds(self) -> int:
        raw = self.warning_sec_var.get().split()[0]
        try:
            return max(5, int(raw))
        except Exception:
            return 60

    def _build_trigger(self):
        if self.active_mode == "download":
            threshold = float(self.net_threshold_var.get().replace(",", "."))
            hold_min = float(self.net_hold_min_var.get().replace(",", "."))
            return DownloadTrigger(
                threshold_kbps=threshold,
                hold_seconds=hold_min * 60.0,
                wait_for_activity=bool(self.net_wait_activity_var.get()),
            )

        if self.active_mode == "process":
            if self.proc_submode_var.get() == "process":
                proc_name = self.proc_selected_var.get().strip()
                if not proc_name:
                    raise ValueError("Please select a process from the list first.")
                grace_sec = float(self.proc_grace_sec_var.get().replace(",", "."))
                return ProcessTrigger(process_name=proc_name, grace_seconds=grace_sec)
            threshold = float(self.cpu_threshold_var.get().replace(",", "."))
            hold_min = float(self.cpu_hold_min_var.get().replace(",", "."))
            return CpuTrigger(threshold_percent=threshold, hold_seconds=hold_min * 60.0)

        if self.active_mode == "timer":
            if self.timer_submode_var.get() == "countdown":
                hours = int(self.timer_hours_var.get())
                mins = int(self.timer_minutes_var.get())
                total_sec = hours * 3600 + mins * 60
                if total_sec <= 0:
                    raise ValueError("Timer duration must be greater than 0 minutes.")
                return TimerTrigger.from_duration(total_sec)
            hour = int(self.clock_hour_var.get())
            minute = int(self.clock_min_var.get())
            return TimerTrigger.from_clock_time(hour, minute)

        if self.active_mode == "idle":
            idle_min = float(self.idle_minutes_var.get().replace(",", "."))
            if idle_min <= 0:
                raise ValueError("Idle threshold must be greater than 0 minutes.")
            return IdleTrigger(idle_threshold_seconds=idle_min * 60.0)

        raise ValueError("Unknown mode")

    def _toggle_monitoring(self) -> None:
        if self.is_monitoring:
            self._stop_monitoring("Monitoring stopped by user.")
            return

        try:
            trigger = self._build_trigger()
        except ValueError as exc:
            messagebox.showerror(APP_NAME, f"Please check your settings:\n{exc}", parent=self.root)
            return

        self.executor.dry_run = bool(self.dry_run_var.get())
        self.active_trigger = trigger
        self.is_monitoring = True
        self._last_tick_time = time.monotonic()
        self.start_btn.configure(
            text="⏹ Stop",
            bg=DANGER,
            activebackground=DANGER_HOVER,
        )
        self.progress_bar.configure(value=0)
        self._update_status_pill()
        self._append_log(
            f"Started '{self.active_mode}' mode -> {self._selected_action().label}"
            + (" [DRY RUN]" if self.executor.dry_run else "")
        )

    def _stop_monitoring(self, log_msg: str | None = None) -> None:
        self.is_monitoring = False
        self.active_trigger = None
        self.start_btn.configure(
            text="▶ Start Monitoring",
            bg=ACCENT,
            activebackground=ACCENT_HOVER,
        )
        self.progress_bar.configure(value=0)
        self.root.title(f"{APP_NAME} — Smart PC Auto-Shutdown")
        self._update_status_pill()
        if log_msg:
            self.live_status_label.configure(text=log_msg)
            self._append_log(log_msg)

    def _schedule_tick(self) -> None:
        self._tick_after_id = self.root.after(1000, self._on_tick)

    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = max(0.0, now - self._last_tick_time)
        self._last_tick_time = now

        kbps = self.monitor.get_download_kbps()
        cpu = self.monitor.get_cpu_percent()
        idle = self.monitor.get_idle_seconds()

        if kbps is not None:
            self.net_chart.push(kbps)
        self.cpu_chart.push(cpu)
        self.idle_live_label.configure(text=f"Current idle time: {format_duration(idle)}")

        if self.is_monitoring and self.active_trigger is not None and self.warning_dialog is None:
            running_procs: set[str] = set()
            if isinstance(self.active_trigger, ProcessTrigger):
                running_procs = self.monitor.get_running_process_names()

            snap = SystemSnapshot(
                download_kbps=kbps,
                cpu_percent=cpu,
                running_processes=running_procs,
                idle_seconds=idle,
            )
            status = self.active_trigger.update(snap, dt)
            self.live_status_label.configure(text=status.status_text)
            self.progress_bar.configure(value=int(round(status.progress_ratio * 100)))

            if kbps is not None and self.active_mode == "download":
                self.root.title(f"[↓ {format_speed(kbps)}] {APP_NAME}")
            elif status.remaining_seconds is not None:
                self.root.title(f"[{format_duration(status.remaining_seconds)}] {APP_NAME}")

            if status.triggered:
                self._open_warning_dialog(status.reason)

        self._schedule_tick()

    def _open_warning_dialog(self, reason: str) -> None:
        action = self._selected_action()
        warn_sec = self._selected_warning_seconds()
        self._append_log(f"Trigger fired: {reason}")
        self.warning_dialog = WarningDialog(
            parent=self.root,
            reason=reason,
            action=action,
            countdown_seconds=warn_sec,
            dry_run=self.executor.dry_run,
            on_cancel=self._on_warning_cancel,
            on_snooze=self._on_warning_snooze,
            on_execute=lambda: self._on_warning_execute(action),
        )

    def _on_warning_cancel(self) -> None:
        self.warning_dialog = None
        self._stop_monitoring("Action cancelled by user.")

    def _on_warning_snooze(self) -> None:
        self.warning_dialog = None
        self.active_mode = "timer"
        self._switch_mode("timer")
        self.active_trigger = TimerTrigger.from_duration(15 * 60)
        self.is_monitoring = True
        self._last_tick_time = time.monotonic()
        self.start_btn.configure(
            text="⏹ Stop",
            bg=DANGER,
            activebackground=DANGER_HOVER,
        )
        self._update_status_pill()
        msg = "Snoozed for 15 minutes. Countdown started."
        self.live_status_label.configure(text=msg)
        self._append_log(msg)

    def _on_warning_execute(self, action: PowerAction) -> None:
        self.warning_dialog = None
        self.executor.dry_run = bool(self.dry_run_var.get())
        result = self.executor.execute(action)
        self._stop_monitoring(result)

    def _append_log(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        line = f"[{stamp}] {message}\n"
        self.log_text.configure(state="normal")
        self.log_text.insert(tk.END, line)
        self.log_text.see(tk.END)
        self.log_text.configure(state="disabled")

    def on_close(self) -> None:
        if self._tick_after_id is not None:
            try:
                self.root.after_cancel(self._tick_after_id)
            except Exception:
                pass
            self._tick_after_id = None
        if self.warning_dialog is not None and self.warning_dialog.winfo_exists():
            try:
                self.warning_dialog._cleanup()
            except Exception:
                pass
        self.root.destroy()
