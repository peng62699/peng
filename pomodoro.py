# -*- coding: utf-8 -*-
"""
番茄钟 (Pomodoro Timer)
纯 Python + tkinter 标准库实现，零额外依赖。

功能:
  - 核心计时: 工作/短休/长休 三种模式，开始/暂停/重置/跳过，自动循环，每 N 轮长休息
  - 提醒与声音: 阶段切换时窗口置顶弹窗 + winsound 提示音
  - 任务清单: 添加/勾选完成/删除任务，为任务累计番茄数
  - 统计与记录: 记录每日完成番茄数与专注分钟数，本地 JSON 持久化
  - 设置: 工作/短休/长休时长、长休间隔、声音开关、自动开始下一阶段 均可自定义

数据保存在: ~/.pomodoro/data.json

运行: python pomodoro.py
"""
import os
import json
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import date, datetime

# winsound 仅 Windows 可用；其它平台优雅降级
try:
    import winsound
    HAS_SOUND = True
except ImportError:
    HAS_SOUND = False


# ---------------------------------------------------------------------------
# 数据层: 配置 + 任务 + 统计，统一存一个 JSON
# ---------------------------------------------------------------------------
DATA_DIR = os.path.join(os.path.expanduser("~"), ".pomodoro")
DATA_FILE = os.path.join(DATA_DIR, "data.json")

DEFAULT_CONFIG = {
    "work_min": 25,
    "short_break_min": 5,
    "long_break_min": 15,
    "long_break_every": 4,   # 每完成 N 个工作番茄进入一次长休息
    "sound_on": True,
    "auto_start_next": True,  # 阶段结束后自动开始下一阶段
}


def load_data():
    """读取持久化数据，缺字段时用默认值补全。"""
    data = {"config": dict(DEFAULT_CONFIG), "tasks": [], "stats": {}}
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            cfg = dict(DEFAULT_CONFIG)
            cfg.update(saved.get("config", {}))
            data["config"] = cfg
            data["tasks"] = saved.get("tasks", [])
            data["stats"] = saved.get("stats", {})
        except (json.JSONDecodeError, OSError):
            # 文件损坏时不崩溃，回退到默认值
            pass
    return data


def save_data(data):
    """原子化写入，避免中途崩溃损坏文件。"""
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA_FILE)


# ---------------------------------------------------------------------------
# 主应用
# ---------------------------------------------------------------------------
# 阶段常量
WORK = "work"
SHORT = "short"
LONG = "long"

PHASE_LABEL = {WORK: "专注工作", SHORT: "短休息", LONG: "长休息"}
PHASE_COLOR = {WORK: "#d9534f", SHORT: "#5cb85c", LONG: "#428bca"}


class PomodoroApp:
    def __init__(self, root):
        self.root = root
        self.data = load_data()
        self.cfg = self.data["config"]

        # 计时状态
        self.phase = WORK
        self.remaining = self.cfg["work_min"] * 60  # 剩余秒数
        self.running = False
        self.completed_work = 0      # 本次会话已完成的工作番茄数（用于判断长休息）
        self._tick_job = None        # after() 句柄，便于取消

        self._build_window()
        self._build_timer_tab()
        self._build_task_tab()
        self._build_stats_tab()
        self._build_settings_tab()

        self._refresh_timer_display()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ 窗口
    def _build_window(self):
        self.root.title("番茄钟")
        self.root.geometry("420x560")
        self.root.minsize(420, 560)
        try:
            self.root.configure(bg="#f5f5f5")
        except tk.TclError:
            pass

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=8)

        self.tab_timer = ttk.Frame(self.notebook)
        self.tab_task = ttk.Frame(self.notebook)
        self.tab_stats = ttk.Frame(self.notebook)
        self.tab_settings = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_timer, text="计时")
        self.notebook.add(self.tab_task, text="任务")
        self.notebook.add(self.tab_stats, text="统计")
        self.notebook.add(self.tab_settings, text="设置")

    # -------------------------------------------------------------- 计时标签页
    def _build_timer_tab(self):
        f = self.tab_timer

        # 阶段标签
        self.phase_var = tk.StringVar(value=PHASE_LABEL[self.phase])
        self.phase_label = tk.Label(f, textvariable=self.phase_var,
                                    font=("Microsoft YaHei", 18, "bold"),
                                    fg=PHASE_COLOR[self.phase])
        self.phase_label.pack(pady=(28, 8))

        # 大号倒计时
        self.time_var = tk.StringVar(value="25:00")
        self.time_label = tk.Label(f, textvariable=self.time_var,
                                   font=("Consolas", 64, "bold"))
        self.time_label.pack(pady=4)

        # 轮次提示
        self.round_var = tk.StringVar(value="")
        tk.Label(f, textvariable=self.round_var,
                 font=("Microsoft YaHei", 10), fg="#888").pack(pady=(0, 12))

        # 控制按钮
        btns = ttk.Frame(f)
        btns.pack(pady=8)
        self.start_btn = ttk.Button(btns, text="开始", width=8, command=self.toggle)
        self.start_btn.grid(row=0, column=0, padx=4)
        ttk.Button(btns, text="重置", width=8, command=self.reset).grid(row=0, column=1, padx=4)
        ttk.Button(btns, text="跳过", width=8, command=self.skip).grid(row=0, column=2, padx=4)

        # 手动切换阶段
        switch = ttk.Frame(f)
        switch.pack(pady=(18, 4))
        ttk.Button(switch, text="工作", width=8,
                   command=lambda: self.switch_phase(WORK)).grid(row=0, column=0, padx=3)
        ttk.Button(switch, text="短休", width=8,
                   command=lambda: self.switch_phase(SHORT)).grid(row=0, column=1, padx=3)
        ttk.Button(switch, text="长休", width=8,
                   command=lambda: self.switch_phase(LONG)).grid(row=0, column=2, padx=3)

        # 今日小结
        self.today_var = tk.StringVar(value="")
        tk.Label(f, textvariable=self.today_var,
                 font=("Microsoft YaHei", 10), fg="#555").pack(side="bottom", pady=14)
        self._refresh_today_summary()

    # ------------------------------------------------------------- 计时核心逻辑
    def _phase_seconds(self, phase):
        return {
            WORK: self.cfg["work_min"],
            SHORT: self.cfg["short_break_min"],
            LONG: self.cfg["long_break_min"],
        }[phase] * 60

    def toggle(self):
        """开始 / 暂停。"""
        if self.running:
            self.running = False
            self.start_btn.config(text="继续")
            if self._tick_job:
                self.root.after_cancel(self._tick_job)
                self._tick_job = None
        else:
            self.running = True
            self.start_btn.config(text="暂停")
            self._tick()

    def _tick(self):
        if not self.running:
            return
        if self.remaining > 0:
            self.remaining -= 1
            self._refresh_timer_display()
            self._tick_job = self.root.after(1000, self._tick)
        else:
            self._phase_complete()

    def reset(self):
        """重置当前阶段到满时长。"""
        self.running = False
        if self._tick_job:
            self.root.after_cancel(self._tick_job)
            self._tick_job = None
        self.remaining = self._phase_seconds(self.phase)
        self.start_btn.config(text="开始")
        self._refresh_timer_display()

    def skip(self):
        """跳过当前阶段，直接进入下一阶段（不计入统计）。"""
        self._advance_phase(count_completed=False)

    def switch_phase(self, phase):
        """手动切换到指定阶段。"""
        self.running = False
        if self._tick_job:
            self.root.after_cancel(self._tick_job)
            self._tick_job = None
        self.phase = phase
        self.remaining = self._phase_seconds(phase)
        self.start_btn.config(text="开始")
        self._refresh_timer_display()

    def _phase_complete(self):
        """当前阶段自然计时结束。"""
        self.running = False
        if self._tick_job:
            self.root.after_cancel(self._tick_job)
            self._tick_job = None
        # 工作阶段完成才计入统计
        if self.phase == WORK:
            self._record_pomodoro()
        self._play_alert()
        self._notify_phase_end()
        self._advance_phase(count_completed=True)

    def _advance_phase(self, count_completed):
        """决定下一阶段并切换。count_completed=True 表示是自然结束。"""
        if self.phase == WORK:
            if count_completed:
                self.completed_work += 1
            # 每 long_break_every 个工作番茄后进入长休息
            every = max(1, self.cfg["long_break_every"])
            if self.completed_work > 0 and self.completed_work % every == 0:
                next_phase = LONG
            else:
                next_phase = SHORT
        else:
            next_phase = WORK

        self.phase = next_phase
        self.remaining = self._phase_seconds(next_phase)
        self.start_btn.config(text="开始")
        self._refresh_timer_display()
        self._refresh_today_summary()

        # 自动开始下一阶段
        if self.cfg["auto_start_next"]:
            self.toggle()

    # ----------------------------------------------------------- 提醒 & 声音
    def _play_alert(self):
        if not self.cfg["sound_on"]:
            return
        if HAS_SOUND:
            try:
                # 工作结束欢快两声，休息结束一声
                if self.phase == WORK:
                    winsound.Beep(880, 200)
                    winsound.Beep(1175, 350)
                else:
                    winsound.Beep(660, 300)
            except RuntimeError:
                self.root.bell()
        else:
            self.root.bell()

    def _notify_phase_end(self):
        """阶段结束弹窗提醒，窗口置顶 + 闪烁。"""
        done_label = PHASE_LABEL[self.phase]
        # 下一阶段是什么
        if self.phase == WORK:
            every = max(1, self.cfg["long_break_every"])
            nxt = LONG if (self.completed_work + 1) % every == 0 else SHORT
        else:
            nxt = WORK
        msg = f"「{done_label}」结束！\n\n接下来：{PHASE_LABEL[nxt]}"

        # 把主窗口顶到前台
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        try:
            self.root.focus_force()
        except tk.TclError:
            pass
        self.root.after(2500, lambda: self.root.attributes("-topmost", False))
        messagebox.showinfo("番茄钟", msg, parent=self.root)

    # -------------------------------------------------------------- 显示刷新
    def _refresh_timer_display(self):
        m, s = divmod(max(0, self.remaining), 60)
        self.time_var.set(f"{m:02d}:{s:02d}")
        self.phase_var.set(PHASE_LABEL[self.phase])
        self.phase_label.config(fg=PHASE_COLOR[self.phase])
        every = max(1, self.cfg["long_break_every"])
        pos = self.completed_work % every + 1 if self.phase == WORK else self.completed_work % every
        self.round_var.set(f"本轮第 {min(pos, every)}/{every} 个番茄")
        # 标题也显示倒计时，方便最小化时看
        self.root.title(f"{self.time_var.get()} · {PHASE_LABEL[self.phase]} · 番茄钟")

    def _refresh_today_summary(self):
        key = date.today().isoformat()
        rec = self.data["stats"].get(key, {"count": 0, "minutes": 0})
        self.today_var.set(f"今日已完成 {rec['count']} 个番茄 · 专注 {rec['minutes']} 分钟")

    # -------------------------------------------------------------- 统计记录
    def _record_pomodoro(self):
        """记录一个完成的工作番茄到今日统计，并累加到选中任务。"""
        key = date.today().isoformat()
        rec = self.data["stats"].setdefault(key, {"count": 0, "minutes": 0})
        rec["count"] += 1
        rec["minutes"] += self.cfg["work_min"]

        # 累加到当前选中的任务
        sel = self.task_list.curselection() if hasattr(self, "task_list") else ()
        if sel:
            idx = sel[0]
            if 0 <= idx < len(self.data["tasks"]):
                self.data["tasks"][idx]["pomodoros"] += 1
                self._refresh_task_list()

        save_data(self.data)
        self._refresh_today_summary()
        if hasattr(self, "_refresh_stats_view"):
            self._refresh_stats_view()

    # -------------------------------------------------------------- 任务标签页
    def _build_task_tab(self):
        f = self.tab_task
        top = ttk.Frame(f)
        top.pack(fill="x", padx=10, pady=(12, 6))
        self.task_entry = ttk.Entry(top)
        self.task_entry.pack(side="left", fill="x", expand=True)
        self.task_entry.bind("<Return>", lambda e: self.add_task())
        ttk.Button(top, text="添加", width=6, command=self.add_task).pack(side="left", padx=(6, 0))

        self.task_list = tk.Listbox(f, font=("Microsoft YaHei", 11),
                                    activestyle="dotbox", height=12)
        self.task_list.pack(fill="both", expand=True, padx=10, pady=6)

        ops = ttk.Frame(f)
        ops.pack(fill="x", padx=10, pady=(0, 12))
        ttk.Button(ops, text="标记完成/未完成", command=self.toggle_task_done).pack(side="left")
        ttk.Button(ops, text="删除", command=self.delete_task).pack(side="left", padx=6)
        ttk.Button(ops, text="清除已完成", command=self.clear_done_tasks).pack(side="left")

        tk.Label(f, text="提示：选中某个任务后完成的番茄会累计到该任务",
                 font=("Microsoft YaHei", 9), fg="#888").pack(pady=(0, 8))
        self._refresh_task_list()

    def add_task(self):
        text = self.task_entry.get().strip()
        if not text:
            return
        self.data["tasks"].append({"text": text, "done": False, "pomodoros": 0})
        self.task_entry.delete(0, tk.END)
        save_data(self.data)
        self._refresh_task_list()

    def toggle_task_done(self):
        sel = self.task_list.curselection()
        if not sel:
            return
        t = self.data["tasks"][sel[0]]
        t["done"] = not t["done"]
        save_data(self.data)
        self._refresh_task_list()

    def delete_task(self):
        sel = self.task_list.curselection()
        if not sel:
            return
        del self.data["tasks"][sel[0]]
        save_data(self.data)
        self._refresh_task_list()

    def clear_done_tasks(self):
        self.data["tasks"] = [t for t in self.data["tasks"] if not t["done"]]
        save_data(self.data)
        self._refresh_task_list()

    def _refresh_task_list(self):
        sel = self.task_list.curselection()
        self.task_list.delete(0, tk.END)
        for t in self.data["tasks"]:
            mark = "✓" if t["done"] else "○"
            tomato = "🍅" * min(t["pomodoros"], 10)
            extra = f" ({t['pomodoros']})" if t["pomodoros"] > 10 else ""
            self.task_list.insert(tk.END, f"{mark} {t['text']}  {tomato}{extra}")
            if t["done"]:
                self.task_list.itemconfig(tk.END, fg="#aaa")
        if sel and sel[0] < self.task_list.size():
            self.task_list.selection_set(sel[0])

    # -------------------------------------------------------------- 统计标签页
    def _build_stats_tab(self):
        f = self.tab_stats
        tk.Label(f, text="专注统计", font=("Microsoft YaHei", 14, "bold")).pack(pady=(14, 4))

        self.stats_summary = tk.StringVar(value="")
        tk.Label(f, textvariable=self.stats_summary,
                 font=("Microsoft YaHei", 10), fg="#555").pack(pady=4)

        cols = ("date", "count", "minutes")
        self.stats_tree = ttk.Treeview(f, columns=cols, show="headings", height=13)
        self.stats_tree.heading("date", text="日期")
        self.stats_tree.heading("count", text="番茄数")
        self.stats_tree.heading("minutes", text="专注分钟")
        self.stats_tree.column("date", width=140, anchor="center")
        self.stats_tree.column("count", width=90, anchor="center")
        self.stats_tree.column("minutes", width=110, anchor="center")
        self.stats_tree.pack(fill="both", expand=True, padx=10, pady=6)

        ttk.Button(f, text="刷新", command=self._refresh_stats_view).pack(pady=(0, 12))
        self._refresh_stats_view()

    def _refresh_stats_view(self):
        for row in self.stats_tree.get_children():
            self.stats_tree.delete(row)
        stats = self.data["stats"]
        total_count = total_min = 0
        # 日期倒序展示
        for key in sorted(stats.keys(), reverse=True):
            rec = stats[key]
            self.stats_tree.insert("", tk.END,
                                   values=(key, rec["count"], rec["minutes"]))
            total_count += rec["count"]
            total_min += rec["minutes"]
        hours = total_min / 60
        self.stats_summary.set(
            f"累计 {total_count} 个番茄 · {total_min} 分钟（约 {hours:.1f} 小时）· 共 {len(stats)} 天")

    # -------------------------------------------------------------- 设置标签页
    def _build_settings_tab(self):
        f = self.tab_settings
        tk.Label(f, text="设置", font=("Microsoft YaHei", 14, "bold")).pack(pady=(14, 10))

        grid = ttk.Frame(f)
        grid.pack(padx=20, pady=4, fill="x")

        self.var_work = tk.IntVar(value=self.cfg["work_min"])
        self.var_short = tk.IntVar(value=self.cfg["short_break_min"])
        self.var_long = tk.IntVar(value=self.cfg["long_break_min"])
        self.var_every = tk.IntVar(value=self.cfg["long_break_every"])
        self.var_sound = tk.BooleanVar(value=self.cfg["sound_on"])
        self.var_auto = tk.BooleanVar(value=self.cfg["auto_start_next"])

        def spin_row(r, label, var, frm, to):
            tk.Label(grid, text=label, font=("Microsoft YaHei", 11)).grid(
                row=r, column=0, sticky="w", pady=6)
            ttk.Spinbox(grid, from_=frm, to=to, textvariable=var, width=8).grid(
                row=r, column=1, sticky="e", pady=6)

        spin_row(0, "工作时长（分钟）", self.var_work, 1, 180)
        spin_row(1, "短休息（分钟）", self.var_short, 1, 60)
        spin_row(2, "长休息（分钟）", self.var_long, 1, 120)
        spin_row(3, "每几个番茄长休息", self.var_every, 1, 12)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=0)

        ttk.Checkbutton(f, text="阶段结束播放提示音",
                        variable=self.var_sound).pack(anchor="w", padx=22, pady=4)
        ttk.Checkbutton(f, text="自动开始下一阶段",
                        variable=self.var_auto).pack(anchor="w", padx=22, pady=4)

        ttk.Button(f, text="保存设置", command=self.save_settings).pack(pady=16)

        note = "声音不可用（非 Windows 系统）将使用系统提示音" if not HAS_SOUND else \
               "数据保存在 ~/.pomodoro/data.json"
        tk.Label(f, text=note, font=("Microsoft YaHei", 9), fg="#888").pack(side="bottom", pady=10)

    def save_settings(self):
        try:
            self.cfg["work_min"] = max(1, int(self.var_work.get()))
            self.cfg["short_break_min"] = max(1, int(self.var_short.get()))
            self.cfg["long_break_min"] = max(1, int(self.var_long.get()))
            self.cfg["long_break_every"] = max(1, int(self.var_every.get()))
        except (tk.TclError, ValueError):
            messagebox.showerror("番茄钟", "时长必须是数字", parent=self.root)
            return
        self.cfg["sound_on"] = bool(self.var_sound.get())
        self.cfg["auto_start_next"] = bool(self.var_auto.get())
        save_data(self.data)
        # 若当前未在计时，按新时长刷新当前阶段
        if not self.running:
            self.remaining = self._phase_seconds(self.phase)
            self._refresh_timer_display()
        messagebox.showinfo("番茄钟", "设置已保存", parent=self.root)

    # -------------------------------------------------------------- 关闭
    def _on_close(self):
        save_data(self.data)
        if self._tick_job:
            self.root.after_cancel(self._tick_job)
        self.root.destroy()


def main():
    root = tk.Tk()
    # 高 DPI 适配（Windows）
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    PomodoroApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
