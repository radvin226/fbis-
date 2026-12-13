from __future__ import annotations

import os
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path

import requests
from PIL import Image, ImageTk

SERVER = "https://enthusiastic-bravery-production.up.railway.app"
APP_NAME = "FBI CONTROL"
BG = "#080B14"
PANEL = "#111827"
PANEL_2 = "#182235"
PURPLE = "#8B5CF6"
TEXT = "#F4F4F5"
MUTED = "#9CA3AF"
RED = "#F87171"
GREEN = "#34D399"

LOCKS = [
    ("لینک", "link"), ("فوروارد", "forward"), ("نام کاربری", "username"),
    ("هایپرلینک", "hyperlink"), ("کلمات نامناسب", "badword"), ("عکس", "photo"),
    ("ویدئو", "video"), ("ویس", "voice"), ("فایل", "file"), ("استیکر", "sticker"),
    ("انگلیسی", "english"), ("شماره تلفن", "phone"), ("تگ", "tag"),
    ("ورود اعضا", "join"), ("خروج اعضا", "leave"), ("بازی", "game"), ("موزیک", "music"),
]


def resource_path(relative: str) -> str:
    base = getattr(sys, "_MEIPASS", str(Path(__file__).resolve().parent))
    return str(Path(base) / relative)


class ApiError(Exception):
    pass


class MobileApi:
    def __init__(self):
        self.session = requests.Session()
        self.token: str | None = None

    def request(self, method: str, path: str, payload=None):
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            response = self.session.request(
                method, SERVER.rstrip("/") + path, json=payload,
                headers=headers, timeout=(12, 25)
            )
        except requests.RequestException as exc:
            raise ApiError(f"اتصال به سرور برقرار نشد: {exc}") from exc
        try:
            data = response.json()
        except ValueError:
            data = {}
        if not response.ok:
            raise ApiError(data.get("error") or f"خطای سرور: HTTP {response.status_code}")
        return data

    def login(self, code: str):
        result = self.request("POST", "/api/mobile/auth/verify", {"code": code})
        self.token = result["token"]
        return result

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, payload=None):
        return self.request("POST", path, payload or {})

    def logout(self):
        try:
            self.post("/api/mobile/auth/logout", {})
        finally:
            self.token = None


class FBIControl(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("1280x840")
        self.minsize(1020, 700)
        self.configure(bg=BG)
        self.api = MobileApi()
        self.groups = []
        self.selected_group = None
        self.logo_image = None
        self._setup_style()
        self._show_login()

    def _setup_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Treeview", background="#111A2B", foreground=TEXT,
                        fieldbackground="#111A2B", rowheight=44, borderwidth=0,
                        font=("Segoe UI", 10))
        style.configure("Treeview.Heading", background="#202B42", foreground="#C9C2FF",
                        font=("Segoe UI", 10, "bold"), relief="flat")
        style.map("Treeview", background=[("selected", "#4C1D95")],
                  foreground=[("selected", "white")])
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=PANEL_2, foreground=TEXT,
                        padding=(20, 12), font=("Segoe UI", 10, "bold"))
        style.map("TNotebook.Tab", background=[("selected", PURPLE)])

    def _button(self, parent, text, command, color=PURPLE, width=None):
        return tk.Button(parent, text=text, command=command, bg=color, fg="white",
                         activebackground="#6D28D9", activeforeground="white",
                         relief="flat", bd=0, padx=14, pady=9,
                         font=("Segoe UI", 10, "bold"), cursor="hand2", width=width)

    def _label(self, parent, text, size=10, color=TEXT, bold=False, **kwargs):
        return tk.Label(parent, text=text, bg=kwargs.pop("bg", parent.cget("bg")),
                        fg=color, font=("Segoe UI", size, "bold" if bold else "normal"),
                        **kwargs)

    def _clear(self):
        for child in self.winfo_children():
            child.destroy()

    def _run(self, work, success, failure=None):
        def task():
            try:
                result = work()
            except Exception as exc:
                self.after(0, lambda e=exc: (failure or self._show_error)(str(e)))
            else:
                self.after(0, lambda r=result: success(r))
        threading.Thread(target=task, daemon=True).start()

    def _show_error(self, message):
        messagebox.showerror("FBI CONTROL", message, parent=self)

    def _show_login(self):
        self._clear()
        wrap = tk.Frame(self, bg=BG)
        wrap.pack(expand=True)
        try:
            image = Image.open(resource_path("assets/fbi_logo.jpg"))
            image.thumbnail((150, 150))
            self.logo_image = ImageTk.PhotoImage(image)
            tk.Label(wrap, image=self.logo_image, bg=BG).pack(pady=(0, 10))
        except Exception:
            self._label(wrap, "FBI", 42, PURPLE, True).pack()
        self._label(wrap, "FBI CONTROL", 28, PURPLE, True).pack()
        self._label(wrap, "پنل مدیریت امن بات", 12, MUTED).pack(pady=(2, 22))
        card = tk.Frame(wrap, bg=PANEL, padx=28, pady=25,
                        highlightthickness=1, highlightbackground="#263247")
        card.pack()
        self._label(card, "ورود مالک", 17, TEXT, True, bg=PANEL).pack(anchor="e", pady=(0, 14))
        self.code_entry = tk.Entry(card, justify="center", width=28, bg="#0B1220",
                                   fg=TEXT, insertbackground=TEXT, relief="flat",
                                   font=("Segoe UI", 16), bd=0)
        self.code_entry.pack(ipady=10, pady=(0, 12))
        self.code_entry.focus_set()
        self._button(card, "ورود به پنل", self._login, width=26).pack(fill="x")
        self._label(card, "ابتدا در پیوی بات دستور «کد اپ» را بفرست.", 9,
                    MUTED, bg=PANEL).pack(pady=(14, 0))
        self.code_entry.bind("<Return>", lambda _e: self._login())
        self.status = self._label(wrap, "", 9, RED)
        self.status.pack(pady=12)

    def _login(self):
        code = self.code_entry.get().strip()
        if len(code) != 6 or not code.isdigit():
            self.status.config(text="کد باید دقیقاً ۶ رقم باشد.")
            return
        self.status.config(text="در حال ورود...", fg=MUTED)
        def done(_):
            self.status.config(text="")
            self._show_dashboard()
            self._refresh_dashboard()
        self._run(lambda: self.api.login(code), done,
                  lambda e: self.status.config(text=e, fg=RED))

    def _show_dashboard(self):
        self._clear()
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=24, pady=18)
        try:
            image = Image.open(resource_path("assets/fbi_logo.jpg"))
            image.thumbnail((54, 54))
            self.logo_image = ImageTk.PhotoImage(image)
            tk.Label(header, image=self.logo_image, bg=BG).pack(side="left")
        except Exception:
            pass
        title_box = tk.Frame(header, bg=BG)
        title_box.pack(side="left", padx=12)
        self._label(title_box, "FBI CONTROL", 23, TEXT, True, bg=BG).pack(anchor="w")
        self._label(title_box, "COMMAND CENTER  •  مدیریت هوشمند گروه‌ها", 9, "#B7A8FF", True, bg=BG).pack(anchor="w")
        self._button(header, "خروج", self._logout, color="#7F1D1D").pack(side="right", padx=4)
        self._button(header, "به‌روزرسانی", self._refresh_dashboard, color=PANEL_2).pack(side="right", padx=4)

        hero = tk.Frame(self, bg="#1A2140", highlightthickness=1, highlightbackground="#39345F")
        hero.pack(fill="x", padx=26, pady=(0, 14))
        hero_inner = tk.Frame(hero, bg="#1A2140")
        hero_inner.pack(fill="x", padx=22, pady=17)
        self._label(hero_inner, "FBI SPLUS  /  LIVE CONTROL", 9, "#B7A8FF", True, bg="#1A2140").pack(anchor="e")
        self._label(hero_inner, "مرکز فرماندهی گروه‌ها", 21, TEXT, True, bg="#1A2140").pack(anchor="e", pady=(4, 2))
        self._label(hero_inner, "مدیریت گروه‌ها، امنیت، اعضا و رتبه‌بندی در یک محیط یکپارچه", 9, MUTED, bg="#1A2140").pack(anchor="e")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=22, pady=(0, 20))
        self.groups_tab = tk.Frame(self.notebook, bg=BG)
        self.points_tab = tk.Frame(self.notebook, bg=BG)
        self.chatters_tab = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(self.groups_tab, text="گروه‌های من")
        self.notebook.add(self.points_tab, text="رتبه‌بندی امتیاز")
        self.notebook.add(self.chatters_tab, text="فعال‌ترین کاربران")
        self._build_groups_tab()
        self._build_rank_tab(self.points_tab, "leaderboard")
        self._build_rank_tab(self.chatters_tab, "top_chatters")

    def _build_groups_tab(self):
        top = tk.Frame(self.groups_tab, bg=BG)
        top.pack(fill="x", padx=16, pady=14)
        title_box = tk.Frame(top, bg=BG)
        title_box.pack(side="right")
        self._label(title_box, "گروه‌های قابل مدیریت", 18, TEXT, True, bg=BG).pack(anchor="e")
        self._label(title_box, "نام واقعی گروه‌ها و آمار هر گروه", 9, MUTED, bg=BG).pack(anchor="e", pady=(3, 0))
        self._button(top, "افزودن شناسه گروه", self._add_group, color=PURPLE).pack(side="left")
        columns = ("name", "id", "members", "messages")
        self.group_tree = ttk.Treeview(self.groups_tab, columns=columns, show="headings", height=13)
        for key, title, width in [
            ("name", "نام گروه", 390), ("id", "شناسه گروه", 230),
            ("members", "تعداد اعضا", 130), ("messages", "تعداد پیام‌ها", 150)
        ]:
            self.group_tree.heading(key, text=title)
            self.group_tree.column(key, width=width, anchor="center")
        self.group_tree.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        self.group_tree.bind("<Double-1>", lambda _e: self._open_selected_group())
        self._button(self.groups_tab, "باز کردن پنل مدیریت گروه انتخاب‌شده  →",
                     self._open_selected_group).pack(pady=(4, 14))

    def _build_rank_tab(self, parent, key):
        frame = tk.Frame(parent, bg=BG)
        frame.pack(fill="both", expand=True, padx=16, pady=16)
        cols = ("rank", "name", "id", "score")
        tree = ttk.Treeview(frame, columns=cols, show="headings", height=18)
        for c, title, width in [
            ("rank", "رتبه", 80), ("name", "نام کاربر", 280),
            ("id", "شناسه", 240), ("score", "امتیاز / پیام", 180)
        ]:
            tree.heading(c, text=title)
            tree.column(c, width=width, anchor="center")
        tree.pack(fill="both", expand=True)
        setattr(self, f"{key}_tree", tree)

    def _refresh_dashboard(self):
        if not self.api.token:
            return
        self._run(lambda: self.api.get("/api/mobile/dashboard"),
                  self._populate_dashboard)

    def _populate_dashboard(self, data):
        self.groups = data.get("groups", [])
        for item in self.group_tree.get_children():
            self.group_tree.delete(item)
        for group in self.groups:
            self.group_tree.insert("", "end", iid=group["id"], values=(
                group.get("name", ""), group.get("id", ""),
                group.get("members", 0), group.get("messages", 0)))
        self._populate_ranks(getattr(self, "leaderboard_tree", None), data.get("leaderboard", []))
        self._populate_ranks(getattr(self, "top_chatters_tree", None), data.get("top_chatters", []))

    def _populate_ranks(self, tree, rows):
        if tree is None:
            return
        for item in tree.get_children():
            tree.delete(item)
        for index, row in enumerate(rows, 1):
            tree.insert("", "end", values=(index, row.get("name", ""),
                                           row.get("id", ""), row.get("score", 0)))

    def _add_group(self):
        value = simpledialog.askstring("افزودن گروه", "شناسه گروه ثبت‌شده را وارد کن:", parent=self)
        if not value:
            return
        self._run(lambda: self.api.post("/api/mobile/groups", {"group_id": value.strip()}),
                  lambda _r: self._refresh_dashboard())

    def _open_selected_group(self):
        selection = self.group_tree.selection()
        if not selection:
            messagebox.showinfo(APP_NAME, "ابتدا یک گروه را انتخاب کن.", parent=self)
            return
        guid = selection[0]
        self._run(lambda: self.api.get(f"/api/mobile/groups/{guid}"),
                  lambda data: GroupWindow(self, self.api, guid, data, self._refresh_dashboard))

    def _logout(self):
        self._run(self.api.logout, lambda _r: self._show_login(),
                  lambda _e: self._show_login())


class GroupWindow(tk.Toplevel):
    def __init__(self, master, api, guid, data, refresh):
        super().__init__(master)
        self.master_app, self.api, self.guid, self.refresh = master, api, guid, refresh
        self.title(f"مدیریت گروه {data.get('name', guid)}")
        self.geometry("900x700")
        self.configure(bg=BG)
        self.transient(master)
        self._build(data)

    def _btn(self, parent, title, action, color=PURPLE):
        return tk.Button(parent, text=title, command=action, bg=color, fg="white",
                         activebackground="#6D28D9", relief="flat", bd=0,
                         padx=12, pady=8, font=("Segoe UI", 9, "bold"), cursor="hand2")

    def _build(self, data):
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=20, pady=16)
        tk.Label(head, text=data.get("name", self.guid), bg=BG, fg=TEXT,
                 font=("Segoe UI", 17, "bold")).pack(anchor="e")
        tk.Label(head, text=f"شناسه: {self.guid}     اعضا: {data.get('members', 0)}     پیام‌ها: {data.get('member_messages', 0)}",
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="e")
        book = ttk.Notebook(self)
        book.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        locks_tab = tk.Frame(book, bg=BG)
        manage_tab = tk.Frame(book, bg=BG)
        lists_tab = tk.Frame(book, bg=BG)
        book.add(locks_tab, text="قفل‌ها")
        book.add(manage_tab, text="مدیریت اعضا")
        book.add(lists_tab, text="فهرست‌ها")
        self._build_locks(locks_tab, data.get("locks", {}))
        self._build_manage(manage_tab)
        self._build_lists(lists_tab, data)

    def _post(self, path, payload, after=None):
        def success(_):
            if after:
                after()
            else:
                messagebox.showinfo(APP_NAME, "عملیات انجام شد.", parent=self)
        self.master_app._run(lambda: self.api.post(path, payload), success)

    def _build_locks(self, parent, current):
        tk.Label(parent, text="فعال یا غیرفعال کردن محدودیت‌های گروه",
                 bg=BG, fg=MUTED, font=("Segoe UI", 10)).pack(anchor="e", padx=20, pady=12)
        grid = tk.Frame(parent, bg=BG)
        grid.pack(fill="both", expand=True, padx=20, pady=10)
        self.lock_vars = {}
        for index, (label, key) in enumerate(LOCKS):
            var = tk.BooleanVar(value=bool(current.get(key, False)))
            self.lock_vars[key] = var
            cb = tk.Checkbutton(grid, text=label, variable=var,
                                command=lambda k=key, v=var: self._post(
                                    f"/api/mobile/groups/{self.guid}/locks",
                                    {"lock": k, "enabled": v.get()},
                                    lambda: None),
                                bg=BG, fg=TEXT, selectcolor=PANEL,
                                activebackground=BG, activeforeground=TEXT,
                                font=("Segoe UI", 10), anchor="e")
            cb.grid(row=index // 3, column=2 - index % 3, sticky="ew", padx=12, pady=9)
        for col in range(3):
            grid.grid_columnconfigure(col, weight=1)

    def _build_manage(self, parent):
        frame = tk.Frame(parent, bg=BG, padx=22, pady=20)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text="شناسه عددی کاربر", bg=BG, fg=TEXT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="e")
        self.user_id = tk.Entry(frame, bg=PANEL, fg=TEXT, insertbackground=TEXT,
                                relief="flat", justify="center", font=("Segoe UI", 12))
        self.user_id.pack(fill="x", pady=(6, 15), ipady=8)
        row = tk.Frame(frame, bg=BG)
        row.pack(fill="x", pady=6)
        for title, action, color in [
            ("مسدود کردن", "ban", "#991B1B"), ("رفع مسدودی", "unban", "#166534"),
            ("اخطار", "warn", "#92400E"), ("افزودن ادمین", "add_admin", PURPLE),
            ("حذف ادمین", "remove_admin", PANEL_2)
        ]:
            self._btn(row, title, lambda a=action: self._member_action(a), color).pack(side="right", padx=4)
        tk.Label(frame, text="کلمه ممنوعه", bg=BG, fg=TEXT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="e", pady=(22, 4))
        self.bad_word = tk.Entry(frame, bg=PANEL, fg=TEXT, insertbackground=TEXT,
                                 relief="flat", justify="right")
        self.bad_word.pack(fill="x", ipady=7)
        row2 = tk.Frame(frame, bg=BG)
        row2.pack(fill="x", pady=8)
        self._btn(row2, "افزودن کلمه", lambda: self._text_action("add_badword", self.bad_word.get())).pack(side="right", padx=4)
        self._btn(row2, "حذف کلمه", lambda: self._text_action("remove_badword", self.bad_word.get()), PANEL_2).pack(side="right", padx=4)
        tk.Label(frame, text="سخنگوی گروه (کلمه | پاسخ)", bg=BG, fg=TEXT,
                 font=("Segoe UI", 10, "bold")).pack(anchor="e", pady=(18, 4))
        self.speaker = tk.Entry(frame, bg=PANEL, fg=TEXT, insertbackground=TEXT,
                                relief="flat", justify="right")
        self.speaker.pack(fill="x", ipady=7)
        row3 = tk.Frame(frame, bg=BG)
        row3.pack(fill="x", pady=8)
        self._btn(row3, "ثبت پاسخ", lambda: self._text_action("speaker_add", self.speaker.get())).pack(side="right", padx=4)
        self._btn(row3, "حذف کلمه سخنگو", lambda: self._text_action("speaker_remove", self.speaker.get().split("|")[0]), PANEL_2).pack(side="right", padx=4)

    def _member_action(self, action):
        value = self.user_id.get().strip()
        if not value:
            messagebox.showwarning(APP_NAME, "شناسه کاربر را وارد کن.", parent=self)
            return
        if action in {"ban", "warn"} and not messagebox.askyesno(APP_NAME, "این عملیات روی عضو انتخاب‌شده اعمال شود؟", parent=self):
            return
        self._post(f"/api/mobile/groups/{self.guid}/manage", {"action": action, "value": value})

    def _text_action(self, action, value):
        value = value.strip()
        if not value:
            messagebox.showwarning(APP_NAME, "مقدار را وارد کن.", parent=self)
            return
        self._post(f"/api/mobile/groups/{self.guid}/manage", {"action": action, "value": value})

    def _build_lists(self, parent, data):
        frame = tk.Frame(parent, bg=BG)
        frame.pack(fill="both", expand=True, padx=18, pady=16)
        for title, key in [
            ("ادمین‌ها", "admins"), ("مسدودشده‌ها", "banned"),
            ("بی‌صداشده‌ها", "muted"), ("اخطارگرفته‌ها", "warned"),
            ("کلمات ممنوعه", "bad_words")
        ]:
            section = tk.Frame(frame, bg=PANEL, padx=12, pady=9)
            section.pack(fill="x", pady=5)
            tk.Label(section, text=title, bg=PANEL, fg=PURPLE,
                     font=("Segoe UI", 10, "bold")).pack(anchor="e")
            values = data.get(key, [])
            tk.Label(section, text="، ".join(map(str, values[:18])) if values else "موردی ثبت نشده",
                     bg=PANEL, fg=TEXT, wraplength=800, justify="right",
                     font=("Segoe UI", 9)).pack(anchor="e", pady=(5, 0))


if __name__ == "__main__":
    app = FBIControl()
    app.mainloop()
