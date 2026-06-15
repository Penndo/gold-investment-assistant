"""Native desktop client (tkinter) for AI investment advice."""

from __future__ import annotations

import re
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any

SRC_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SRC_DIR.parent
sys.path.insert(0, str(SRC_DIR))

from ai_decision_engine import ai_advice_for_item  # noqa: E402
from config_store import load_config, save_config  # noqa: E402
from history_store import paginate_history, save_history_entry  # noqa: E402
from main import ReminderDaemon, setup_logging  # noqa: E402
from market_data import fetch_item_context  # noqa: E402
from market_registry import MARKET_PRESETS, PRESET_BY_ID  # noqa: E402
from reference_scope import (  # noqa: E402
    AVAILABLE_INDICATORS,
    default_reference_scope,
    get_item_reference_scope,
    normalize_reference_scope,
)
from investment_horizon import (  # noqa: E402
    DEFAULT_HORIZONS,
    HORIZON_LABELS,
    VALID_HORIZONS,
    format_horizons_short,
    get_item_horizons,
    normalize_horizons,
)
from schedule_config import SESSION_LABELS, VALID_SESSIONS, normalize_schedule  # noqa: E402
from watchlist import add_item, delete_item, load_watchlist, update_item  # noqa: E402


class InvestmentDesktopApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("投资 AI 助手")
        self.root.geometry("1200x720")
        self.root.minsize(1000, 600)
        self.config = load_config()
        self._service_stop = threading.Event()
        self._service_thread: threading.Thread | None = None
        self._selected_item_id: str | None = None
        self._paned: ttk.PanedWindow | None = None
        self._progress_max = 1
        self._add_dialog: tk.Toplevel | None = None
        self._build_ui()
        self._reload_watchlist()
        self._update_service_buttons(running=False)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")

        toolbar = ttk.Frame(self.root, padding=(10, 8, 10, 0))
        toolbar.pack(fill=tk.X)

        self.service_status_var = tk.StringVar(value="提醒服务：已停止")
        ttk.Label(toolbar, textvariable=self.service_status_var, font=("Microsoft YaHei UI", 9)).pack(
            side=tk.LEFT
        )

        self.start_btn = ttk.Button(toolbar, text="启动提醒", command=self._on_start_service, width=10)
        self.start_btn.pack(side=tk.LEFT, padx=(12, 0))
        self.stop_btn = ttk.Button(toolbar, text="停止提醒", command=self._on_stop_service, width=10)
        self.stop_btn.pack(side=tk.LEFT, padx=(6, 0))

        ttk.Button(toolbar, text="设置", command=self._open_settings, width=10).pack(side=tk.RIGHT)

        self._paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        self._paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=(4, 10))

        left = ttk.Frame(self._paned, padding=8)
        right = ttk.Frame(self._paned, padding=8)
        self._paned.add(left, weight=1)
        self._paned.add(right, weight=1)
        self.root.after(100, self._apply_paned_ratio)

        self._build_left_panel(left)
        self._build_right_panel(right)

        self.status_var = tk.StringVar(value="就绪")
        status = ttk.Label(self.root, textvariable=self.status_var, padding=(12, 6))
        status.pack(fill=tk.X)

    def _apply_paned_ratio(self) -> None:
        if self._paned is None:
            return
        self.root.update_idletasks()
        total = self._paned.winfo_width()
        if total > 120:
            self._paned.sashpos(0, int(total / 2))

    def _center_toplevel(self, dialog: tk.Toplevel, width: int, height: int) -> None:
        self.root.update_idletasks()
        dialog.update_idletasks()
        parent_x = self.root.winfo_rootx()
        parent_y = self.root.winfo_rooty()
        parent_w = self.root.winfo_width()
        parent_h = self.root.winfo_height()
        x = parent_x + max((parent_w - width) // 2, 0)
        y = parent_y + max((parent_h - height) // 2, 0)
        dialog.geometry(f"{width}x{height}+{x}+{y}")

    def _build_left_panel(self, parent: ttk.Frame) -> None:
        self._build_reference_column(parent)
        self._build_action_section(parent)

    def _open_add_item_dialog(self) -> None:
        if self._add_dialog is not None and self._add_dialog.winfo_exists():
            self._add_dialog.lift()
            self._add_dialog.focus_force()
            return

        dialog = tk.Toplevel(self.root)
        dialog.title("添加标的")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()
        self._add_dialog = dialog
        dialog.withdraw()

        body = ttk.Frame(dialog, padding=16)
        body.pack(fill=tk.BOTH, expand=True)

        form = ttk.Frame(body)
        form.pack(fill=tk.X)

        self.kind_var = tk.StringVar(value="stock")
        ttk.Label(form, text="类型").grid(row=0, column=0, sticky=tk.W, pady=4)
        kind_box = ttk.Combobox(
            form, textvariable=self.kind_var, values=["stock", "index"], state="readonly", width=18
        )
        kind_box.grid(row=0, column=1, sticky=tk.EW, pady=4)
        kind_box.bind("<<ComboboxSelected>>", lambda _e: self._refresh_market_options())

        self.market_var = tk.StringVar()
        ttk.Label(form, text="市场").grid(row=1, column=0, sticky=tk.W, pady=4)
        self.market_box = ttk.Combobox(form, textvariable=self.market_var, state="readonly", width=18)
        self.market_box.grid(row=1, column=1, sticky=tk.EW, pady=4)
        self.market_box.bind("<<ComboboxSelected>>", lambda _e: self._update_symbol_hint())

        ttk.Label(form, text="代码").grid(row=2, column=0, sticky=tk.W, pady=4)
        self.symbol_var = tk.StringVar()
        self.symbol_entry = ttk.Entry(form, textvariable=self.symbol_var)
        self.symbol_entry.grid(row=2, column=1, sticky=tk.EW, pady=4)

        ttk.Label(form, text="名称(可选)").grid(row=3, column=0, sticky=tk.W, pady=4)
        self.name_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.name_var).grid(row=3, column=1, sticky=tk.EW, pady=4)

        ttk.Label(
            body,
            text="投资意向、参考范围、成本价/股数/参考大盘取自左侧参考内容配置。",
            font=("Microsoft YaHei UI", 8),
            foreground="#666666",
            wraplength=340,
        ).pack(anchor=tk.W, pady=(12, 0))

        footer = ttk.Frame(dialog, padding=(16, 0, 16, 16))
        footer.pack(fill=tk.X)
        ttk.Button(footer, text="取消", command=dialog.destroy, width=10).pack(side=tk.RIGHT, padx=(8, 0))
        ttk.Button(
            footer,
            text="添加到列表",
            command=lambda: self._on_add(dialog),
            width=12,
        ).pack(side=tk.RIGHT)

        def _on_close() -> None:
            self._add_dialog = None
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", _on_close)

        self._market_id_map = {}
        form.columnconfigure(1, weight=1)
        self._refresh_market_options()
        self._center_toplevel(dialog, 400, 280)
        dialog.deiconify()

    def _build_reference_column(self, parent: ttk.Frame) -> None:
        ref_frame = ttk.Frame(parent)
        ref_frame.pack(fill=tk.BOTH, expand=True)

        self.horizon_settings_frame = ttk.LabelFrame(ref_frame, text="投资意向", padding=8)
        self.horizon_settings_frame.pack(fill=tk.X, pady=(0, 8))

        horizon_inner = ttk.Frame(self.horizon_settings_frame)
        horizon_inner.pack(fill=tk.X)
        self._horizon_vars: dict[str, tk.BooleanVar] = {}
        for key in VALID_HORIZONS:
            var = tk.BooleanVar(value=key in DEFAULT_HORIZONS)
            self._horizon_vars[key] = var
            ttk.Checkbutton(horizon_inner, text=HORIZON_LABELS[key], variable=var).pack(
                side=tk.LEFT, padx=(0, 12)
            )

        self.scope_settings_frame = ttk.LabelFrame(ref_frame, text="参考内容范围", padding=8)
        self.scope_settings_frame.pack(fill=tk.X, pady=(0, 8))

        self._indicator_vars: dict[str, tk.BooleanVar] = {}
        grid = ttk.Frame(self.scope_settings_frame)
        grid.pack(fill=tk.X)
        for idx, (key, label) in enumerate(AVAILABLE_INDICATORS):
            var = tk.BooleanVar(value=True)
            self._indicator_vars[key] = var
            row, col = divmod(idx, 2)
            ttk.Checkbutton(grid, text=label, variable=var).grid(
                row=row, column=col, sticky=tk.W, padx=(0, 12), pady=2
            )

        ttk.Label(
            self.scope_settings_frame,
            text="补充关注点（可选）",
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor=tk.W, pady=(8, 2))
        self.ref_notes = tk.Text(
            self.scope_settings_frame,
            height=3,
            font=("Microsoft YaHei UI", 9),
            wrap=tk.WORD,
        )
        self.ref_notes.pack(fill=tk.X)

        self.stock_settings_frame = ttk.LabelFrame(ref_frame, text="持仓与参考大盘（股票）", padding=8)
        self.stock_settings_frame.pack(fill=tk.X, pady=(0, 8))
        sf = ttk.Frame(self.stock_settings_frame)
        sf.pack(fill=tk.X)
        ttk.Label(sf, text="成本价").grid(row=0, column=0, sticky=tk.W, pady=3)
        self.cost_var = tk.StringVar()
        ttk.Entry(sf, textvariable=self.cost_var, width=10).grid(row=0, column=1, sticky=tk.W, pady=3, padx=(0, 12))
        ttk.Label(sf, text="股数").grid(row=0, column=2, sticky=tk.W, pady=3)
        self.shares_var = tk.StringVar()
        ttk.Entry(sf, textvariable=self.shares_var, width=10).grid(row=0, column=3, sticky=tk.W, pady=3)
        ttk.Label(sf, text="参考大盘").grid(row=1, column=0, sticky=tk.W, pady=3)
        self.ref_market_var = tk.StringVar()
        self.ref_market_box = ttk.Combobox(sf, textvariable=self.ref_market_var, state="readonly", width=14)
        self.ref_market_box.grid(row=1, column=1, columnspan=3, sticky=tk.W, pady=3)
        self._init_ref_market_options()

        self.save_scope_btn = ttk.Button(
            ref_frame,
            text="保存到选中标的",
            command=self._on_save_item_settings,
            state=tk.DISABLED,
        )
        self.save_scope_btn.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(
            ref_frame,
            text="点击右侧「添加」时一并写入新标的；单独选中列表项后可修改并保存。",
            font=("Microsoft YaHei UI", 8),
            foreground="#666666",
        ).pack(anchor=tk.W)

    def _build_action_section(self, parent: ttk.Frame) -> None:
        action = ttk.LabelFrame(parent, text="获取建议（手动触发）", padding=8)
        action.pack(fill=tk.X, side=tk.BOTTOM, pady=(8, 0))

        self.session_var = tk.StringVar(value="current")
        row1 = ttk.Frame(action)
        row1.pack(fill=tk.X)
        ttk.Radiobutton(row1, text="当前时间", variable=self.session_var, value="current").pack(side=tk.LEFT, padx=(0, 12))
        ttk.Radiobutton(row1, text="盘前", variable=self.session_var, value="morning").pack(side=tk.LEFT, padx=(0, 12))
        ttk.Radiobutton(row1, text="收盘", variable=self.session_var, value="close").pack(side=tk.LEFT)

        self.fetch_btn = ttk.Button(
            action,
            text="获取 AI 综合分析",
            command=self._on_fetch_advice,
        )
        self.fetch_btn.pack(fill=tk.X, pady=(8, 0))

        self.progress_frame = ttk.Frame(action)
        self.progress_label_var = tk.StringVar(value="")
        ttk.Label(
            self.progress_frame,
            textvariable=self.progress_label_var,
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor=tk.W)
        self.progress_bar = ttk.Progressbar(self.progress_frame, mode="determinate")
        self.progress_bar.pack(fill=tk.X, pady=(4, 0))

    def _begin_analysis_progress(self, item_count: int) -> None:
        self._progress_max = max(item_count * 2, 1)
        self.progress_bar.configure(maximum=self._progress_max, value=0)
        self.progress_label_var.set("准备开始分析…")
        if not self.progress_frame.winfo_ismapped():
            self.progress_frame.pack(fill=tk.X, pady=(8, 0))

    def _set_analysis_progress(self, step: int, message: str) -> None:
        def _apply() -> None:
            self.progress_bar.configure(value=min(step, self._progress_max))
            self.progress_label_var.set(message)

        self.root.after(0, _apply)

    def _finish_analysis_progress(self, success: bool = True) -> None:
        if success:
            self.progress_bar.configure(value=self._progress_max)
            self.progress_label_var.set("分析完成")
        else:
            self.progress_label_var.set("分析已中断")
        self.root.after(800, self._hide_analysis_progress)

    def _hide_analysis_progress(self) -> None:
        if self.progress_frame.winfo_ismapped():
            self.progress_frame.pack_forget()
        self.progress_bar.configure(value=0)
        self.progress_label_var.set("")

    def _build_right_panel(self, parent: ttk.Frame) -> None:
        watch_header = ttk.Frame(parent)
        watch_header.pack(fill=tk.X)
        ttk.Label(watch_header, text="我的标的", font=("Microsoft YaHei UI", 11, "bold")).pack(side=tk.LEFT)
        ttk.Label(
            watch_header,
            text="（支持多选，手动分析仅针对选中项）",
            font=("Microsoft YaHei UI", 8),
            foreground="#666666",
        ).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(watch_header, text="删除选中", command=self._on_delete, width=10).pack(side=tk.RIGHT)
        ttk.Button(watch_header, text="全选", command=self._on_select_all_items, width=6).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(watch_header, text="添加", command=self._open_add_item_dialog, width=8).pack(
            side=tk.RIGHT, padx=(4, 0)
        )

        tree_wrap = ttk.Frame(parent)
        tree_wrap.pack(fill=tk.X, pady=(6, 8))

        cols = ("seq", "name", "cost", "shares", "horizon", "symbol")
        self.tree = ttk.Treeview(tree_wrap, columns=cols, show="headings", height=5, selectmode="extended")
        self.tree.heading("seq", text="序号")
        self.tree.heading("name", text="名称")
        self.tree.heading("cost", text="成本价")
        self.tree.heading("shares", text="股数")
        self.tree.heading("horizon", text="意向")
        self.tree.heading("symbol", text="代码")
        self.tree.column("seq", width=32, anchor=tk.CENTER, stretch=False)
        self.tree.column("name", width=72)
        self.tree.column("cost", width=56, anchor=tk.E, stretch=False)
        self.tree.column("shares", width=48, anchor=tk.E, stretch=False)
        self.tree.column("horizon", width=52, anchor=tk.CENTER, stretch=False)
        self.tree.column("symbol", width=56)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        tree_scroll = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        result_header = ttk.Frame(parent)
        result_header.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(result_header, text="AI 建议结果", font=("Microsoft YaHei UI", 11, "bold")).pack(side=tk.LEFT)
        ttk.Button(
            result_header,
            text="📋 历史分析记录",
            command=self._open_history_dialog,
        ).pack(side=tk.RIGHT)
        self.result_text = scrolledtext.ScrolledText(
            parent,
            wrap=tk.WORD,
            font=("Microsoft YaHei UI", 10),
            state=tk.DISABLED,
            padx=10,
            pady=10,
        )
        self.result_text.pack(fill=tk.BOTH, expand=True, pady=6)
        self._set_result_text(
            "在左侧添加标的后，在「我的标的」中勾选要分析的项，点击「获取 AI 综合分析」。\n\n"
            "默认全选；定时提醒仍会对全部标的自动分析。"
        )

    def _set_result_text(self, content: str) -> None:
        self.result_text.configure(state=tk.NORMAL)
        self.result_text.delete("1.0", tk.END)
        self.result_text.insert(tk.END, content)
        self.result_text.configure(state=tk.DISABLED)

    def _load_scope_into_form(self, scope: dict[str, Any]) -> None:
        normalized = normalize_reference_scope(scope)
        saved_keys = set(normalized.get("indicators", []))
        for key, var in self._indicator_vars.items():
            var.set(key in saved_keys)
        self.ref_notes.delete("1.0", tk.END)
        notes = normalized.get("custom_notes", "")
        if notes:
            self.ref_notes.insert("1.0", notes)

    def _reset_scope_form_for_new(self) -> None:
        self._load_scope_into_form(default_reference_scope())
        self._load_horizons_into_form(DEFAULT_HORIZONS.copy())
        self._reset_stock_settings_for_new()

    def _init_ref_market_options(self) -> None:
        index_presets = [p for p in MARKET_PRESETS if p.kind == "index"]
        ref_labels = [p.label for p in index_presets]
        self._ref_market_id_map = {p.label: p.id for p in index_presets}
        self.ref_market_box["values"] = ref_labels
        if ref_labels:
            self.ref_market_var.set(ref_labels[0])

    def _format_holdings_display(self, item: dict[str, Any]) -> tuple[str, str]:
        if item.get("kind") != "stock":
            return "-", "-"
        cost = item.get("cost_price")
        shares = item.get("shares")
        cost_text = f"{float(cost):.2f}" if cost is not None else "-"
        shares_text = str(shares) if shares is not None else "-"
        return cost_text, shares_text

    def _update_stock_settings_visibility(self, kind: str) -> None:
        if not hasattr(self, "stock_settings_frame"):
            return
        if kind == "stock":
            if not self.stock_settings_frame.winfo_ismapped():
                self.stock_settings_frame.pack(fill=tk.X, pady=(0, 8), before=self.save_scope_btn)
        else:
            self.stock_settings_frame.pack_forget()

    def _reset_stock_settings_for_new(self) -> None:
        self.cost_var.set("")
        self.shares_var.set("")
        self._init_ref_market_options()
        self._update_stock_settings_visibility("stock")

    def _load_stock_settings_into_form(self, item: dict[str, Any]) -> None:
        kind = item.get("kind", "stock")
        self._update_stock_settings_visibility(kind)
        if kind != "stock":
            return
        cost = item.get("cost_price")
        shares = item.get("shares")
        self.cost_var.set("" if cost is None else str(cost))
        self.shares_var.set("" if shares is None else str(shares))
        ref_label = item.get("ref_market_label") or ""
        if ref_label:
            self.ref_market_var.set(ref_label)
        else:
            self._init_ref_market_options()

    def _collect_holdings_payload(self, kind: str) -> dict[str, Any]:
        if kind != "stock":
            return {
                "cost_price": None,
                "shares": None,
                "ref_market_id": None,
                "ref_market_label": None,
                "ref_symbol": None,
            }
        ref_label = self.ref_market_var.get()
        ref_id = self._ref_market_id_map.get(ref_label or "", None)
        ref_symbol = PRESET_BY_ID[ref_id].symbol_hint if ref_id else None
        return {
            "cost_price": self._parse_optional_float(self.cost_var.get()),
            "shares": self._parse_optional_int(self.shares_var.get()),
            "ref_market_id": ref_id,
            "ref_market_label": ref_label or None,
            "ref_symbol": ref_symbol,
        }

    def _load_horizons_into_form(self, horizons: list[str]) -> None:
        normalized = set(normalize_horizons(horizons))
        for key, var in self._horizon_vars.items():
            var.set(key in normalized)

    def _collect_horizons(self) -> list[str]:
        return [key for key, var in self._horizon_vars.items() if var.get()]

    def _collect_reference_scope(self) -> dict[str, Any]:
        indicators = [key for key, var in self._indicator_vars.items() if var.get()]
        notes = self.ref_notes.get("1.0", tk.END).strip()
        return {"indicators": indicators, "custom_notes": notes}

    def _on_tree_select(self, _event: tk.Event | None = None) -> None:
        selected = self.tree.selection()
        if not selected:
            self._selected_item_id = None
            self.save_scope_btn.state(["disabled"])
            self._reset_scope_form_for_new()
            return

        if len(selected) != 1:
            self._selected_item_id = None
            self.save_scope_btn.state(["disabled"])
            return

        item_id = selected[0]
        self._selected_item_id = item_id
        item = next((row for row in load_watchlist() if row["id"] == item_id), None)
        if item is None:
            return

        self._load_scope_into_form(get_item_reference_scope(item))
        self._load_horizons_into_form(get_item_horizons(item))
        self._load_stock_settings_into_form(item)
        self.save_scope_btn.state(["!disabled"])

    def _get_selected_watchlist_items(self) -> list[dict[str, Any]]:
        selected_ids = set(self.tree.selection())
        if not selected_ids:
            return []
        return [item for item in load_watchlist() if item["id"] in selected_ids]

    def _on_select_all_items(self) -> None:
        children = self.tree.get_children()
        if children:
            self.tree.selection_set(children)
            self._on_tree_select()

    def _on_save_item_settings(self) -> None:
        if not self._selected_item_id:
            messagebox.showinfo("提示", "请先在右侧「我的标的」中单独选中一个标的")
            return
        scope = self._collect_reference_scope()
        if not scope["indicators"]:
            messagebox.showwarning("提示", "请至少选择一个参考指标")
            return
        horizons = self._collect_horizons()
        if not horizons:
            messagebox.showwarning("提示", "请至少选择一个投资意向（短线/中线/长线）")
            return
        item = next((row for row in load_watchlist() if row["id"] == self._selected_item_id), None)
        if item is None:
            messagebox.showerror("错误", "标的不存在，请重新选择")
            return
        updates = {
            "reference_scope": scope,
            "investment_horizons": horizons,
            **self._collect_holdings_payload(item.get("kind", "stock")),
        }
        if update_item(self._selected_item_id, updates):
            self._reload_watchlist()
            self.status_var.set("已保存选中标的的配置")
        else:
            messagebox.showerror("错误", "保存失败，请重新选择标的")

    def _open_settings(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("设置")
        dialog.geometry("520x560")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        llm = self.config.get("llm", {})
        schedule = normalize_schedule(self.config.get("schedule"))

        body = ttk.Frame(dialog, padding=16)
        body.pack(fill=tk.BOTH, expand=True)

        ttk.Label(body, text="DeepSeek API", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor=tk.W)
        api_row = ttk.Frame(body)
        api_row.pack(fill=tk.X, pady=(6, 10))
        ttk.Label(api_row, text="API Key", width=12).pack(side=tk.LEFT)
        api_var = tk.StringVar(value=str(llm.get("api_key", "")))
        ttk.Entry(api_row, textvariable=api_var, show="*").pack(side=tk.LEFT, fill=tk.X, expand=True)

        url_row = ttk.Frame(body)
        url_row.pack(fill=tk.X, pady=4)
        ttk.Label(url_row, text="Base URL", width=12).pack(side=tk.LEFT)
        base_url_var = tk.StringVar(value=str(llm.get("base_url", "https://api.deepseek.com")))
        ttk.Entry(url_row, textvariable=base_url_var).pack(side=tk.LEFT, fill=tk.X, expand=True)

        model_row = ttk.Frame(body)
        model_row.pack(fill=tk.X, pady=4)
        ttk.Label(model_row, text="模型", width=12).pack(side=tk.LEFT)
        model_var = tk.StringVar(value=str(llm.get("model", "deepseek-chat")))
        ttk.Entry(model_row, textvariable=model_var).pack(side=tk.LEFT, fill=tk.X, expand=True)

        temp_row = ttk.Frame(body)
        temp_row.pack(fill=tk.X, pady=4)
        ttk.Label(temp_row, text="Temperature", width=12).pack(side=tk.LEFT)
        temp_var = tk.StringVar(value=str(llm.get("temperature", 0.3)))
        ttk.Entry(temp_row, textvariable=temp_var, width=10).pack(side=tk.LEFT)

        ttk.Separator(body, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=12)
        reminder_header = ttk.Frame(body)
        reminder_header.pack(fill=tk.X)
        ttk.Label(reminder_header, text="定时 AI 提醒（交易日）", font=("Microsoft YaHei UI", 10, "bold")).pack(
            side=tk.LEFT
        )
        ttk.Label(
            reminder_header,
            text="HH:MM",
            font=("Microsoft YaHei UI", 8),
            foreground="#666666",
        ).pack(side=tk.RIGHT)

        reminder_list = ttk.Frame(body)
        reminder_list.pack(fill=tk.BOTH, expand=True, pady=(6, 4))
        reminder_rows: list[dict[str, Any]] = []

        def _remove_reminder_row(row_data: dict[str, Any]) -> None:
            row_data["frame"].destroy()
            if row_data in reminder_rows:
                reminder_rows.remove(row_data)

        session_labels = [SESSION_LABELS[key] for key in VALID_SESSIONS]
        label_to_session = {SESSION_LABELS[key]: key for key in VALID_SESSIONS}

        def _add_reminder_row(time_value: str = "09:25", session_value: str = "morning") -> None:
            row_frame = ttk.Frame(reminder_list)
            row_frame.pack(fill=tk.X, pady=3)

            time_var = tk.StringVar(value=time_value)
            ttk.Entry(row_frame, textvariable=time_var, width=8).pack(side=tk.LEFT)
            session_var = tk.StringVar(value=SESSION_LABELS.get(session_value, SESSION_LABELS["morning"]))
            session_box = ttk.Combobox(
                row_frame,
                textvariable=session_var,
                values=session_labels,
                state="readonly",
                width=10,
            )
            session_box.pack(side=tk.LEFT, padx=(8, 0))
            ttk.Label(
                row_frame,
                text="分析类型",
                font=("Microsoft YaHei UI", 8),
                foreground="#666666",
            ).pack(side=tk.LEFT, padx=(4, 0))

            row_data = {
                "frame": row_frame,
                "time_var": time_var,
                "session_var": session_var,
            }
            ttk.Button(
                row_frame,
                text="删除",
                width=6,
                command=lambda data=row_data: _remove_reminder_row(data),
            ).pack(side=tk.RIGHT)
            reminder_rows.append(row_data)

        for reminder in schedule.get("reminders", []):
            _add_reminder_row(reminder.get("time", "09:25"), reminder.get("session", "morning"))

        ttk.Button(body, text="添加提醒", command=lambda: _add_reminder_row()).pack(anchor=tk.W, pady=(4, 0))

        def _collect_reminders() -> list[dict[str, str]] | None:
            if not reminder_rows:
                messagebox.showwarning("提示", "请至少保留一条定时提醒", parent=dialog)
                return None
            reminders: list[dict[str, str]] = []
            seen: set[str] = set()
            for row in reminder_rows:
                time_value = row["time_var"].get().strip()
                session_label = row["session_var"].get().strip()
                session_value = label_to_session.get(session_label, "")
                if not re.fullmatch(r"\d{2}:\d{2}", time_value):
                    messagebox.showwarning("提示", f"提醒时间格式无效：{time_value}，请使用 HH:MM", parent=dialog)
                    return None
                if session_value not in VALID_SESSIONS:
                    messagebox.showwarning("提示", f"无效的分析类型：{session_label}", parent=dialog)
                    return None
                key = f"{session_value}@{time_value}"
                if key in seen:
                    messagebox.showwarning("提示", f"重复的提醒配置：{time_value} / {session_label}", parent=dialog)
                    return None
                seen.add(key)
                reminders.append({"time": time_value, "session": session_value})
            return reminders

        def _on_save_settings() -> None:
            api_key = api_var.get().strip()
            if not api_key or api_key == "YOUR_API_KEY_HERE":
                messagebox.showwarning("提示", "请填写有效的 API Key", parent=dialog)
                return

            reminders = _collect_reminders()
            if reminders is None:
                return

            try:
                temperature = float(temp_var.get().strip())
            except ValueError:
                messagebox.showwarning("提示", "Temperature 请输入数字", parent=dialog)
                return

            self.config.setdefault("llm", {})
            self.config["llm"].update(
                {
                    "api_key": api_key,
                    "base_url": base_url_var.get().strip() or "https://api.deepseek.com",
                    "model": model_var.get().strip() or "deepseek-chat",
                    "temperature": temperature,
                }
            )
            self.config["schedule"] = {"reminders": reminders}

            try:
                save_config(self.config)
            except OSError as exc:
                messagebox.showerror("错误", f"保存配置失败：{exc}", parent=dialog)
                return

            self.config = load_config()
            self.status_var.set("设置已保存")
            if self._is_service_running():
                self.status_var.set("设置已保存；重启提醒服务后新时间表生效")
            dialog.destroy()

        footer = ttk.Frame(dialog, padding=(16, 0, 16, 16))
        footer.pack(fill=tk.X)
        ttk.Button(footer, text="取消", command=dialog.destroy, width=10).pack(side=tk.RIGHT, padx=(8, 0))
        ttk.Button(footer, text="保存", command=_on_save_settings, width=10).pack(side=tk.RIGHT)

    def _refresh_market_options(self) -> None:
        if not hasattr(self, "market_box"):
            return
        try:
            if not self.market_box.winfo_exists():
                return
        except tk.TclError:
            return

        kind = self.kind_var.get()
        presets = [p for p in MARKET_PRESETS if p.kind == kind]
        labels = [p.label for p in presets]
        self._market_id_map = {p.label: p.id for p in presets}
        self.market_box["values"] = labels
        if labels:
            self.market_var.set(labels[0])
            self._update_symbol_hint()

        if self._selected_item_id is None:
            self._update_stock_settings_visibility(kind)

    def _update_symbol_hint(self) -> None:
        if not hasattr(self, "symbol_entry"):
            return
        try:
            if not self.symbol_entry.winfo_exists():
                return
        except tk.TclError:
            return
        market_id = self._market_id_map.get(self.market_var.get())
        if market_id and market_id in PRESET_BY_ID:
            hint = PRESET_BY_ID[market_id].symbol_hint
            self.symbol_entry.delete(0, tk.END)
            self.symbol_entry.insert(0, hint)

    def _reload_watchlist(self) -> None:
        prev_selected = set(self.tree.selection()) if hasattr(self, "tree") else set()
        for item in self.tree.get_children():
            self.tree.delete(item)
        items = load_watchlist()
        for index, item in enumerate(items, start=1):
            cost_text, shares_text = self._format_holdings_display(item)
            self.tree.insert(
                "",
                tk.END,
                iid=item["id"],
                values=(
                    str(index),
                    item.get("display_name", item["symbol"]),
                    cost_text,
                    shares_text,
                    format_horizons_short(get_item_horizons(item)),
                    item["symbol"],
                ),
            )
        children = self.tree.get_children()
        if children:
            if prev_selected and all(self.tree.exists(item_id) for item_id in prev_selected):
                self.tree.selection_set(list(prev_selected))
            else:
                self.tree.selection_set(children)
            self._on_tree_select()
        else:
            self._selected_item_id = None
            self.save_scope_btn.state(["disabled"])
            self._reset_scope_form_for_new()

    def _parse_optional_float(self, value: str) -> float | None:
        value = value.strip()
        return float(value) if value else None

    def _parse_optional_int(self, value: str) -> int | None:
        value = value.strip()
        return int(value) if value else None

    def _on_add(self, dialog: tk.Toplevel | None = None) -> None:
        market_label = self.market_var.get()
        market_id = self._market_id_map.get(market_label)
        symbol = self.symbol_var.get().strip()
        if not market_id or not symbol:
            messagebox.showwarning("提示", "请选择市场并填写代码", parent=dialog or self.root)
            return

        kind = self.kind_var.get()

        scope = self._collect_reference_scope()
        if not scope["indicators"]:
            messagebox.showwarning("提示", "请至少选择一个参考内容指标", parent=dialog or self.root)
            return
        horizons = self._collect_horizons()
        if not horizons:
            messagebox.showwarning("提示", "请至少选择一个投资意向（短线/中线/长线）", parent=dialog or self.root)
            return

        payload = {
            "kind": kind,
            "market_id": market_id,
            "market_label": market_label,
            "symbol": symbol,
            "display_name": self.name_var.get().strip() or symbol,
            "reference_scope": scope,
            **self._collect_holdings_payload(kind),
            "investment_horizons": horizons,
        }
        add_item(payload)
        self._reload_watchlist()
        self.status_var.set(f"已添加：{payload['display_name']}")
        if dialog is not None:
            self._add_dialog = None
            dialog.destroy()

    def _on_delete(self) -> None:
        selected = self.tree.selection()
        if not selected:
            messagebox.showinfo("提示", "请先选中一个标的")
            return
        for item_id in selected:
            delete_item(item_id)
        self._selected_item_id = None
        self._reload_watchlist()
        self.status_var.set("已删除选中标的")

    def _persist_selected_scope_if_any(self) -> None:
        if not self._selected_item_id:
            return
        scope = self._collect_reference_scope()
        if scope["indicators"]:
            horizons = self._collect_horizons()
            item = next((row for row in load_watchlist() if row["id"] == self._selected_item_id), None)
            if horizons and item is not None:
                update_item(
                    self._selected_item_id,
                    {
                        "reference_scope": scope,
                        "investment_horizons": horizons,
                        **self._collect_holdings_payload(item.get("kind", "stock")),
                    },
                )

    def _on_fetch_advice(self) -> None:
        self._persist_selected_scope_if_any()
        items = self._get_selected_watchlist_items()
        if not items:
            messagebox.showwarning("提示", "请先在「我的标的」中选中至少一个标的")
            return

        for item in items:
            scope = get_item_reference_scope(item)
            if not scope["indicators"]:
                name = item.get("display_name", item["symbol"])
                messagebox.showwarning("提示", f"「{name}」未配置参考指标，请单独选中后保存参考范围")
                return

        session = self.session_var.get()
        session_names = {"current": "当前时间", "morning": "盘前", "close": "收盘"}
        names = "、".join(item.get("display_name", item["symbol"]) for item in items)
        self.status_var.set(
            f"正在为 {len(items)} 个标的生成【{session_names.get(session, session)}】建议…"
        )
        self._set_result_text(
            f"分析进行中：{names}\n（正在拉取行业、财务、热点新闻，并按各标的参考范围分析）"
        )
        self.fetch_btn.state(["disabled"])
        self.root.after(0, lambda: self._begin_analysis_progress(len(items)))
        threading.Thread(
            target=self._fetch_worker,
            args=(items, session),
            daemon=True,
        ).start()

    def _fetch_worker(self, items: list[dict[str, Any]], session: str) -> None:
        try:
            blocks, results = self._build_advice_blocks(items, session)
            # 将结构化结果保存到历史记录
            save_history_entry(results, session)
            self.root.after(0, lambda: self._on_fetch_done("\n".join(blocks), success=True))
        except Exception as exc:  # noqa: BLE001
            self.root.after(
                0,
                lambda: self._on_fetch_done(f"分析失败：{exc}", success=False),
            )

    def _build_advice_blocks(
        self, items: list[dict[str, Any]], session: str
    ) -> tuple[list[str], list[dict[str, Any]]]:
        """构建分析结果文本块和结构化结果列表。

        Args:
            items: 待分析的标的列表。
            session: 建议类型。

        Returns:
            (文本块列表, 结构化结果列表) 的元组。
        """
        retry = self.config.get("retry", {"max_attempts": 3, "delay_sec": 2})
        blocks: list[str] = []
        results: list[dict[str, Any]] = []
        total = len(items)
        for index, item in enumerate(items, start=1):
            name = item.get("display_name", item["symbol"])
            reference_scope = get_item_reference_scope(item)
            base_step = (index - 1) * 2
            self._set_analysis_progress(
                base_step,
                f"[{index}/{total}] 拉取行情与数据：{name}",
            )
            try:
                ctx = fetch_item_context(
                    item,
                    max_attempts=int(retry.get("max_attempts", 3)),
                    delay_sec=float(retry.get("delay_sec", 2)),
                )
                self._set_analysis_progress(
                    base_step + 1,
                    f"[{index}/{total}] AI 综合分析：{name}",
                )
                decision = ai_advice_for_item(
                    ctx, session, self.config, reference_scope=reference_scope
                )
                self._set_analysis_progress(
                    base_step + 2,
                    f"[{index}/{total}] 已完成：{name}",
                )
                quote = ctx["primary"]
                results.append({
                    "item_id": item["id"],
                    "title": decision.title,
                    "action": decision.action,
                    "reasons": decision.reasons,
                    "quote": {
                        "price": quote.price,
                        "change_pct": quote.change_pct,
                        "name": quote.name,
                    },
                    "fetched_at": ctx["fetched_at"],
                    "error": None,
                })
                blocks.append("=" * 52)
                blocks.append(decision.title)
                blocks.append(f"现价：{quote.price:.2f}  涨跌幅：{quote.change_pct:+.2f}%")
                blocks.append(f"\n建议：{decision.action}\n")
                blocks.append("理由：")
                for idx, reason in enumerate(decision.reasons, start=1):
                    blocks.append(f"  {idx}. {reason}")
                blocks.append("")
            except Exception as exc:  # noqa: BLE001
                self._set_analysis_progress(
                    base_step + 2,
                    f"[{index}/{total}] 失败：{name}",
                )
                results.append({
                    "item_id": item["id"],
                    "title": name,
                    "action": "获取失败",
                    "reasons": [str(exc)],
                    "quote": None,
                    "fetched_at": None,
                    "error": str(exc),
                })
                blocks.append("=" * 52)
                blocks.append(f"【失败】{name}")
                blocks.append(str(exc))
                blocks.append("")
        return blocks, results

    def _on_fetch_done(self, result: str, *, success: bool = True) -> None:
        self._set_result_text(result)
        self.fetch_btn.state(["!disabled"])
        self._finish_analysis_progress(success=success)
        self.status_var.set("分析完成" if success else "分析失败")

    # ── 历史分析记录弹窗 ──────────────────────────────────────────

    def _open_history_dialog(self) -> None:
        """打开历史分析记录弹窗，分页展示历史 AI 建议结果。"""
        dialog = tk.Toplevel(self.root)
        dialog.title("📋 历史分析记录")
        dialog.geometry("860x680")
        dialog.minsize(640, 480)
        dialog.transient(self.root)
        dialog.grab_set()
        self._center_toplevel(dialog, 860, 680)

        # 头部
        header = ttk.Frame(dialog, padding=(12, 10, 12, 8))
        header.pack(fill=tk.X)
        ttk.Label(
            header, text="📋 历史分析记录",
            font=("Microsoft YaHei UI", 12, "bold"),
        ).pack(side=tk.LEFT)
        ttk.Button(header, text="关闭", command=dialog.destroy).pack(side=tk.RIGHT)

        ttk.Separator(dialog, orient=tk.HORIZONTAL).pack(fill=tk.X)

        # 内容区域（可滚动的 Text）
        body_frame = ttk.Frame(dialog)
        body_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(8, 4))

        history_text = tk.Text(
            body_frame,
            wrap=tk.WORD,
            font=("Microsoft YaHei UI", 10),
            padx=10,
            pady=10,
            state=tk.DISABLED,
        )
        history_scroll = ttk.Scrollbar(body_frame, orient=tk.VERTICAL, command=history_text.yview)
        history_text.configure(yscrollcommand=history_scroll.set)
        history_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        history_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # 底部：分页控件
        footer = ttk.Frame(dialog, padding=(12, 4, 12, 10))
        footer.pack(fill=tk.X)

        # 将状态和控件挂在 dialog 上
        dialog._history_text = history_text
        dialog._page = 1
        dialog._page_size = 100

        pagination_frame = ttk.Frame(footer)
        pagination_frame.pack(fill=tk.X)

        dialog._page_info_var = tk.StringVar(value="")
        ttk.Label(pagination_frame, textvariable=dialog._page_info_var).pack(side=tk.LEFT)

        btn_frame = ttk.Frame(pagination_frame)
        btn_frame.pack(side=tk.RIGHT)

        ttk.Button(
            btn_frame, text="‹ 上一页", width=10,
            command=lambda: self._load_history_page(dialog, dialog._page - 1),
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(
            btn_frame, text="下一页 ›", width=10,
            command=lambda: self._load_history_page(dialog, dialog._page + 1),
        ).pack(side=tk.LEFT, padx=(0, 4))

        # 回到顶部按钮
        back_top_btn = ttk.Button(
            footer, text="↑ 回到顶部", width=12,
            command=lambda: history_text.see("1.0"),
        )
        back_top_btn.pack(side=tk.RIGHT)

        dialog._back_top_btn = back_top_btn
        dialog._btn_frame = btn_frame

        # 为分页按钮设置禁用态
        dialog._update_pagination_buttons = lambda: self._update_history_pagination(dialog)

        # 加载第一页
        self._load_history_page(dialog, 1)

    def _load_history_page(self, dialog: tk.Toplevel, page: int) -> None:
        """加载指定页码的历史记录到弹窗文本区域。

        Args:
            dialog: 历史记录弹窗。
            page: 要加载的页码（从 1 开始）。
        """
        total_pages = getattr(dialog, "_total_pages", 1)
        if page < 1 or page > total_pages:
            return

        dialog._page = page
        data = paginate_history(page=page, page_size=dialog._page_size)
        dialog._total_pages = data["total_pages"]

        text: tk.Text = dialog._history_text
        text.configure(state=tk.NORMAL)
        text.delete("1.0", tk.END)

        if not data["items"]:
            text.insert(tk.END, "暂无历史分析记录。\n\n在获取 AI 建议后，结果会自动保存到历史记录中。")
        else:
            for entry in data["items"]:
                ts = entry.get("timestamp", "")
                if ts:
                    try:
                        from datetime import datetime as dt
                        parsed = dt.fromisoformat(ts)
                        ts_display = parsed.strftime("%Y-%m-%d %H:%M")
                    except (ValueError, TypeError):
                        ts_display = ts
                else:
                    ts_display = "未知时间"

                session_label = "☀️ 盘前建议" if entry.get("session") == "morning" else "🌙 收盘建议"
                if entry.get("session") == "current":
                    session_label = "📊 当前时间"

                text.insert(tk.END, f"━━━━ {ts_display}  {session_label} ━━━━\n\n")

                for r in entry.get("results", []):
                    title = r.get("title", "未知")
                    action = r.get("action", "")
                    error = r.get("error")

                    if error:
                        # 失败的标的：显示标题和错误信息
                        text.insert(tk.END, f"  ✗ {title}\n")
                        text.insert(tk.END, f"    获取失败：{error}\n\n")
                        continue

                    # 报价信息
                    quote = r.get("quote")
                    if quote and quote.get("name"):
                        price = quote.get("price")
                        pct = quote.get("change_pct") or 0
                        price_str = f"{price:.2f}" if price is not None else "-"
                        sign = "+" if pct >= 0 else ""
                        text.insert(tk.END, f"  {quote['name']} {price_str}（{sign}{pct:.2f}%）\n")

                    # 标的标题和建议
                    text.insert(tk.END, f"  【{title}】\n")
                    text.insert(tk.END, f"  建议：{action}\n")

                    # 理由列表
                    reasons = r.get("reasons", [])
                    if reasons:
                        text.insert(tk.END, "  理由：\n")
                        for idx, reason in enumerate(reasons, start=1):
                            text.insert(tk.END, f"    {idx}. {reason}\n")

                    text.insert(tk.END, "\n")

                text.insert(tk.END, "\n")

        text.configure(state=tk.DISABLED)
        # 滚动到顶部
        text.see("1.0")
        self._update_history_pagination(dialog)

    def _update_history_pagination(self, dialog: tk.Toplevel) -> None:
        """更新弹窗底部分页控件状态。

        Args:
            dialog: 历史记录弹窗。
        """
        page = dialog._page
        total = getattr(dialog, "_total_pages", 1)
        total_items = getattr(dialog, "_total_pages", 1)  # fallback, updated below
        # 重新获取总条数信息
        data = paginate_history(page=1, page_size=1)
        total_items = data["total"]

        dialog._page_info_var.set(
            f"第 {page} / {total} 页（共 {total_items} 条记录）"
        )

        # 更新分页按钮状态
        children = dialog._btn_frame.winfo_children()
        if len(children) >= 2:
            prev_btn = children[0]
            next_btn = children[1]
            prev_btn.state(["!disabled"] if page > 1 else ["disabled"])
            next_btn.state(["!disabled"] if page < total else ["disabled"])

    # ── 历史分析记录弹窗结束 ──────────────────────────────────────

    def _is_service_running(self) -> bool:
        return self._service_thread is not None and self._service_thread.is_alive()

    def _update_service_buttons(self, running: bool) -> None:
        if running:
            self.start_btn.state(["disabled"])
            self.stop_btn.state(["!disabled"])
            self.service_status_var.set("提醒服务：运行中")
        else:
            self.start_btn.state(["!disabled"])
            self.stop_btn.state(["disabled"])
            self.service_status_var.set("提醒服务：已停止")

    def _on_start_service(self) -> None:
        if self._is_service_running():
            return
        if not load_watchlist():
            messagebox.showwarning("提示", "请先添加至少一个标的，再启动定时提醒")
            return
        self._service_stop.clear()
        setup_logging()

        def _worker() -> None:
            daemon = ReminderDaemon(self.config)
            daemon.run_forever(stop_event=self._service_stop)

        self._service_thread = threading.Thread(target=_worker, daemon=True, name="ReminderService")
        self._service_thread.start()
        self._update_service_buttons(running=True)
        self.status_var.set("定时 AI 提醒已启动")

    def _on_stop_service(self) -> None:
        if not self._is_service_running():
            self._update_service_buttons(running=False)
            return
        self._service_stop.set()
        if self._service_thread is not None:
            self._service_thread.join(timeout=3)
        self._service_thread = None
        self._update_service_buttons(running=False)
        self.status_var.set("定时 AI 提醒已停止")

    def _on_close(self) -> None:
        if self._is_service_running():
            self._on_stop_service()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    InvestmentDesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
