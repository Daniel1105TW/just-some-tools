import concurrent.futures
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

# 設定外觀主題
ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")

CONFIG_FILE = Path(__file__).parent / "apps.json"
USER_AGENT = "WingetMultiInstaller/1.4"
ALL_SOURCES_LABEL = "全部平台"
MAX_INTRO_CHARS = 12000
MAX_TRANSLATE_CHARS = 6000


def sanitize_folder_name(name: str) -> str:
    """移除 Windows 資料夾名稱不允許的字元。"""
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", name).strip(" .")
    return cleaned or "App"


def clean_readme_text(text: str) -> str:
    """移除常見 HTML 註解、徽章圖片語法，讓 README 在文字框內更好閱讀。"""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", "", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"<img\b[^>]*>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(
        r"</?(?:div|p|span|center|picture|source|a)\b[^>]*>",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_text_chunks(text: str, max_len: int = 1200) -> list:
    """依換行切成適當長度，保留段落排版並避免單次請求過長。"""
    chunks = []
    current = []
    current_len = 0
    for line in text.splitlines(keepends=True):
        if len(line) > max_len:
            if current:
                chunks.append("".join(current))
                current = []
                current_len = 0
            for i in range(0, len(line), max_len):
                chunks.append(line[i : i + max_len])
        elif current_len + len(line) > max_len and current:
            chunks.append("".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += len(line)
    if current:
        chunks.append("".join(current))
    return chunks


def translate_to_zh_tw(text: str) -> str:
    """使用 Google 公開翻譯端點將文字翻成繁體中文（無須額外套件）。"""
    truncated = False
    target_text = text
    if len(target_text) > MAX_TRANSLATE_CHARS:
        target_text = target_text[:MAX_TRANSLATE_CHARS]
        truncated = True

    chunks = split_text_chunks(target_text, max_len=1200)
    translated_parts = []
    endpoint = (
        "https://translate.googleapis.com/translate_a/single"
        "?client=gtx&sl=auto&tl=zh-TW&dt=t"
    )

    for chunk in chunks:
        if not chunk.strip():
            translated_parts.append(chunk)
            continue

        leading = chunk[: len(chunk) - len(chunk.lstrip("\n"))]
        trailing = chunk[len(chunk.rstrip("\n")) :]
        core = chunk.strip("\n")

        payload = urllib.parse.urlencode({"q": core}).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        segment_text = "".join(
            seg[0] for seg in (data[0] or []) if seg and seg[0]
        )
        translated_parts.append(leading + segment_text + trailing)

    result = "".join(translated_parts)
    if truncated:
        result += (
            f"\n\n---（內容較長，以上僅翻譯前 {MAX_TRANSLATE_CHARS:,} 字元；"
            "完整內容可切換回「顯示原文」或點擊「打開網頁」）---"
        )
    return result


class IntroDialog(ctk.CTkToplevel):
    """在 App 內顯示軟體介紹，並支援切換繁體中文翻譯與開啟網頁。"""

    def __init__(self, master, app_info: dict, cache_key: str):
        super().__init__(master)
        self.app_ref = master
        self.app_info = app_info
        self.cache_key = cache_key

        self.name = app_info.get("name", app_info.get("id", "軟體"))
        self.pkg_id = app_info.get("id", "")
        self.src_type = app_info.get("type", "winget").lower()

        self.page_url = self._initial_url()
        self.original_text = ""
        self.translated_text = ""
        self.showing_translated = False
        self.is_translating = False

        self.title(f"{self.name} - 軟體介紹")
        self.geometry("700x560")
        self.minsize(520, 380)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        self._build_ui()
        self.after(60, self._bring_to_front)
        self._load_content()

    def _initial_url(self) -> str:
        url = (self.app_info.get("homepage") or self.app_info.get("url") or "").strip()
        if url.startswith(("http://", "https://")):
            return url
        if self.src_type == "github" and self.pkg_id:
            repo = WingetInstallerApp._parse_github_repo(self.pkg_id)
            if repo:
                return f"https://github.com/{repo}"
        if self.src_type == "choco" and self.pkg_id:
            return f"https://community.chocolatey.org/packages/{urllib.parse.quote(self.pkg_id)}"
        return ""

    def _bring_to_front(self):
        if self.winfo_exists():
            self.lift()
            self.focus()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(self, corner_radius=8)
        top.grid(row=0, column=0, padx=12, pady=(12, 6), sticky="ew")
        top.grid_columnconfigure(0, weight=1)

        title_box = ctk.CTkFrame(top, fg_color="transparent")
        title_box.grid(row=0, column=0, padx=12, pady=10, sticky="w")

        ctk.CTkLabel(
            title_box,
            text=f"[{self.src_type}] {self.name}",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_box,
            text=self.pkg_id,
            text_color="gray",
            font=ctk.CTkFont(size=11),
        ).pack(anchor="w")

        btn_box = ctk.CTkFrame(top, fg_color="transparent")
        btn_box.grid(row=0, column=1, padx=12, pady=10, sticky="e")

        self.btn_translate = ctk.CTkButton(
            btn_box,
            text="翻譯成繁體中文",
            width=128,
            state="disabled",
            command=self._toggle_translate,
        )
        self.btn_translate.pack(side="left", padx=(0, 8))

        self.btn_web = ctk.CTkButton(
            btn_box,
            text="打開網頁",
            width=90,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            state="normal" if self.page_url else "disabled",
            command=self._open_web,
        )
        self.btn_web.pack(side="left")

        self.status_lbl = ctk.CTkLabel(
            self,
            text="正在載入軟體介紹...",
            text_color="gray",
            anchor="w",
            font=ctk.CTkFont(size=12),
        )
        self.status_lbl.grid(row=1, column=0, padx=16, pady=(0, 4), sticky="ew")

        self.textbox = ctk.CTkTextbox(
            self,
            font=ctk.CTkFont(size=13),
            wrap="word",
        )
        self.textbox.grid(row=2, column=0, padx=12, pady=(0, 12), sticky="nsew")
        self.textbox.configure(state="disabled")

    def _set_text(self, content: str):
        if not self.winfo_exists():
            return
        self.textbox.configure(state="normal")
        self.textbox.delete("1.0", "end")
        self.textbox.insert("1.0", content)
        self.textbox.configure(state="disabled")

    def _load_content(self):
        cached = self.app_ref.intro_cache.get(self.cache_key)
        if cached:
            self.original_text = cached.get("text", "")
            self.translated_text = cached.get("translated", "")
            if cached.get("url"):
                self.page_url = cached["url"]
                self.btn_web.configure(state="normal")
            self._apply_loaded_state(cached.get("source_label", "快取"))
            return

        threading.Thread(target=self._fetch_worker, daemon=True).start()

    def _fetch_worker(self):
        details = self.app_ref._fetch_app_details(self.app_info)
        text = details.get("text", "").strip()
        url = details.get("url", "").strip()
        source_label = details.get("source_label", self.src_type)

        if not text:
            fallback = (self.app_info.get("desc") or "").strip()
            if fallback:
                text = fallback
                source_label = "本地簡述"

        self.app_ref.intro_cache[self.cache_key] = {
            "text": text,
            "url": url or self.page_url,
            "source_label": source_label,
            "translated": "",
        }

        def update_ui():
            if not self.winfo_exists():
                return
            self.original_text = text
            if url:
                self.page_url = url
                self.btn_web.configure(state="normal")
            elif self.page_url:
                self.btn_web.configure(state="normal")
            self._apply_loaded_state(source_label)

        self.after(0, update_ui)

    def _apply_loaded_state(self, source_label: str):
        if self.original_text:
            self._set_text(self.original_text)
            self.btn_translate.configure(state="normal", text="翻譯成繁體中文")
            self.status_lbl.configure(
                text=f"已載入介紹（來源：{source_label}）",
                text_color="#2ECC71",
            )
        else:
            self._set_text(
                "此項目目前沒有提供詳細介紹文字。\n"
                + ("你可以點擊上方「打開網頁」前往官方頁面查看。" if self.page_url else "")
            )
            self.btn_translate.configure(state="disabled", text="翻譯成繁體中文")
            self.status_lbl.configure(text="找不到詳細介紹", text_color="orange")

    def _open_web(self):
        if self.page_url and self.page_url.startswith(("http://", "https://")):
            webbrowser.open(self.page_url)

    def _toggle_translate(self):
        if self.is_translating or not self.original_text.strip():
            return

        if self.showing_translated:
            self.showing_translated = False
            self._set_text(self.original_text)
            self.btn_translate.configure(text="翻譯成繁體中文")
            self.status_lbl.configure(text="已切換回原文", text_color="gray")
            return

        if self.translated_text:
            self.showing_translated = True
            self._set_text(self.translated_text)
            self.btn_translate.configure(text="顯示原文")
            self.status_lbl.configure(text="已翻譯為繁體中文", text_color="#2ECC71")
            return

        self.is_translating = True
        self.btn_translate.configure(state="disabled", text="翻譯中...")
        self.status_lbl.configure(text="正在翻譯成繁體中文，請稍候...", text_color="#3498DB")

        threading.Thread(target=self._translate_worker, daemon=True).start()

    def _translate_worker(self):
        try:
            translated = translate_to_zh_tw(self.original_text)
            if self.cache_key in self.app_ref.intro_cache:
                self.app_ref.intro_cache[self.cache_key]["translated"] = translated

            def on_ok():
                if not self.winfo_exists():
                    return
                self.is_translating = False
                self.translated_text = translated
                self.showing_translated = True
                self._set_text(translated)
                self.btn_translate.configure(state="normal", text="顯示原文")
                self.status_lbl.configure(text="已翻譯為繁體中文", text_color="#2ECC71")

            self.after(0, on_ok)
        except Exception as e:
            err_msg = str(e)

            def on_err():
                if not self.winfo_exists():
                    return
                self.is_translating = False
                self.btn_translate.configure(state="normal", text="翻譯成繁體中文")
                self.status_lbl.configure(
                    text=f"翻譯失敗：{err_msg}", text_color="#E74C3C"
                )

            self.after(0, on_err)


class WingetInstallerApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("多來源應用程式批次安裝器 (Winget / GitHub / Scoop / Choco)")
        self.geometry("1080x780")
        self.minsize(920, 620)

        self.apps_data = self.load_apps_config()
        self.checkboxes = {}  # key -> (var, cb, app_info)
        self.search_checkboxes = {}  # key -> (var, cb, app_info)
        self.installed_ids = set()
        self.intro_cache = {}  # key -> {"text", "url", "source_label", "translated"}

        self.log_queue = queue.Queue()
        self.is_installing = False
        self.is_searching = False
        self.cancel_requested = False
        self.current_process = None
        self.gh_assets_map = {}  # display_label -> asset_dict

        # 安裝目錄設定狀態
        self.use_custom_dir_var = ctk.BooleanVar(value=False)
        self.install_dir_var = ctk.StringVar(value="")
        self.ask_dir_on_download_var = ctk.BooleanVar(value=False)
        self.use_subfolder_var = ctk.BooleanVar(value=True)

        self._build_ui()
        self._poll_log_queue()

        threading.Thread(target=self._init_check, daemon=True).start()

    def load_apps_config(self):
        if not CONFIG_FILE.exists():
            messagebox.showerror("錯誤", f"找不到設定檔：{CONFIG_FILE}")
            return {}
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            messagebox.showerror("錯誤", f"讀取 apps.json 失敗：\n{e}")
            return {}

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(1, weight=1)

        # 頂部工具列 (row 0)
        header = ctk.CTkFrame(self, corner_radius=8)
        header.grid(row=0, column=0, columnspan=2, padx=12, pady=(12, 6), sticky="ew")

        ctk.CTkLabel(
            header,
            text="多來源批次安裝器",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(side="left", padx=14, pady=10)

        self.status_lbl = ctk.CTkLabel(
            header,
            text="狀態：正在檢查環境...",
            text_color="gray",
        )
        self.status_lbl.pack(side="left", padx=10)

        self.btn_refresh = ctk.CTkButton(
            header, text="重新整理狀態", width=110, command=self._start_refresh
        )
        self.btn_refresh.pack(side="right", padx=8, pady=8)

        self.btn_deselect = ctk.CTkButton(
            header,
            text="取消全選",
            width=90,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            command=self._deselect_all,
        )
        self.btn_deselect.pack(side="right", padx=4, pady=8)

        self.btn_select_all = ctk.CTkButton(
            header,
            text="全選",
            width=70,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            command=self._select_all,
        )
        self.btn_select_all.pack(side="right", padx=4, pady=8)

        # 左側：三分頁 (row 1, col 0)
        self.tabview = ctk.CTkTabview(self)
        self.tabview.grid(row=1, column=0, padx=(12, 6), pady=6, sticky="nsew")
        self.tab_local = self.tabview.add("常用清單")
        self.tab_search = self.tabview.add("多來源搜尋")
        self.tab_custom = self.tabview.add("GitHub / 網址")

        self.tab_local.grid_rowconfigure(0, weight=1)
        self.tab_local.grid_columnconfigure(0, weight=1)
        self.list_frame = ctk.CTkScrollableFrame(
            self.tab_local, label_text="選擇要安裝的軟體"
        )
        self.list_frame.grid(row=0, column=0, padx=4, pady=4, sticky="nsew")
        self._populate_app_list()

        self._build_search_tab()
        self._build_custom_tab()

        # 右側：即時安裝日誌 (row 1, col 1)
        log_container = ctk.CTkFrame(self)
        log_container.grid(row=1, column=1, padx=(6, 12), pady=6, sticky="nsew")
        log_container.grid_rowconfigure(1, weight=1)
        log_container.grid_columnconfigure(0, weight=1)

        log_header = ctk.CTkFrame(log_container, fg_color="transparent")
        log_header.grid(row=0, column=0, padx=8, pady=(8, 4), sticky="ew")
        ctk.CTkLabel(
            log_header,
            text="即時安裝日誌",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(side="left")

        ctk.CTkButton(
            log_header,
            text="清除日誌",
            width=70,
            height=24,
            command=self._clear_log,
        ).pack(side="right")

        self.log_box = ctk.CTkTextbox(
            log_container,
            font=ctk.CTkFont(family="Consolas", size=12),
            wrap="word",
        )
        self.log_box.grid(row=1, column=0, padx=8, pady=(0, 8), sticky="nsew")
        self.log_box.configure(state="disabled")

        # 安裝目錄設定列 (row 2)
        dir_bar = ctk.CTkFrame(self, corner_radius=8)
        dir_bar.grid(row=2, column=0, columnspan=2, padx=12, pady=(2, 4), sticky="ew")
        dir_bar.grid_columnconfigure(1, weight=1)

        ctk.CTkCheckBox(
            dir_bar,
            text="自訂安裝目錄",
            variable=self.use_custom_dir_var,
            command=self._on_toggle_custom_dir,
            font=ctk.CTkFont(size=12),
        ).grid(row=0, column=0, padx=(12, 8), pady=8)

        self.install_dir_entry = ctk.CTkEntry(
            dir_bar,
            textvariable=self.install_dir_var,
            placeholder_text="預設（由各安裝程式或套件管理員決定）",
            state="disabled",
        )
        self.install_dir_entry.grid(row=0, column=1, padx=(0, 6), pady=8, sticky="ew")

        ctk.CTkButton(
            dir_bar,
            text="瀏覽...",
            width=70,
            command=self._browse_install_dir,
        ).grid(row=0, column=2, padx=(0, 6), pady=8)

        ctk.CTkButton(
            dir_bar,
            text="預設",
            width=52,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            command=self._reset_install_dir,
        ).grid(row=0, column=3, padx=(0, 12), pady=8)

        ctk.CTkCheckBox(
            dir_bar,
            text="下載前詢問",
            variable=self.ask_dir_on_download_var,
            font=ctk.CTkFont(size=12),
        ).grid(row=0, column=4, padx=(0, 10), pady=8)

        ctk.CTkCheckBox(
            dir_bar,
            text="自動建立子資料夾",
            variable=self.use_subfolder_var,
            font=ctk.CTkFont(size=12),
        ).grid(row=0, column=5, padx=(0, 12), pady=8)

        # 底部：進度條與操作按鈕 (row 3)
        footer = ctk.CTkFrame(self, corner_radius=8)
        footer.grid(row=3, column=0, columnspan=2, padx=12, pady=(4, 12), sticky="ew")
        footer.grid_columnconfigure(0, weight=1)

        self.progress_bar = ctk.CTkProgressBar(footer)
        self.progress_bar.grid(row=0, column=0, padx=14, pady=14, sticky="ew")
        self.progress_bar.set(0)

        self.btn_cancel = ctk.CTkButton(
            footer,
            text="中止",
            width=90,
            fg_color="#C0392B",
            hover_color="#A93226",
            state="disabled",
            command=self._request_cancel,
        )
        self.btn_cancel.grid(row=0, column=1, padx=(0, 8), pady=10)

        self.btn_install = ctk.CTkButton(
            footer,
            text="開始安裝所選項目",
            width=160,
            command=self._start_install,
        )
        self.btn_install.grid(row=0, column=2, padx=(0, 14), pady=10)

    # ---------- 安裝目錄設定 ----------
    def _on_toggle_custom_dir(self):
        state = "normal" if self.use_custom_dir_var.get() else "disabled"
        self.install_dir_entry.configure(state=state)

    def _browse_install_dir(self):
        initial = self.install_dir_var.get().strip()
        if not initial or not Path(initial).exists():
            initial = str(Path.home())
        chosen = filedialog.askdirectory(title="選擇安裝目錄", initialdir=initial)
        if chosen:
            norm_path = str(Path(chosen))
            self.install_dir_var.set(norm_path)
            self.use_custom_dir_var.set(True)
            self._on_toggle_custom_dir()
            self._log(f"[目錄] 已設定安裝目錄：{norm_path}")

    def _reset_install_dir(self):
        self.use_custom_dir_var.set(False)
        self.install_dir_var.set("")
        self._on_toggle_custom_dir()
        self._log("[目錄] 已重設為各安裝方式預設目錄。")

    def _resolve_base_install_dir(self):
        """在主執行緒決定本次安裝根目錄，回傳 (是否繼續, Path | None)。"""
        if self.ask_dir_on_download_var.get():
            initial = self.install_dir_var.get().strip()
            if not initial or not Path(initial).exists():
                initial = str(Path.home())
            chosen = filedialog.askdirectory(
                title="選擇本次下載 / 安裝的目標目錄", initialdir=initial
            )
            if not chosen:
                self._log("[取消] 未選擇安裝目錄，已中止本次下載安裝。")
                return False, None
            base_dir = Path(chosen)
            self.install_dir_var.set(str(base_dir))
            self.use_custom_dir_var.set(True)
            self._on_toggle_custom_dir()
            self._log(f"[目錄] 本次安裝目標目錄：{base_dir}")
            return True, base_dir

        if self.use_custom_dir_var.get():
            raw = self.install_dir_var.get().strip()
            if not raw:
                messagebox.showwarning(
                    "提示",
                    "已勾選「自訂安裝目錄」，請先點擊「瀏覽...」或輸入有效的資料夾路徑。",
                )
                return False, None
            return True, Path(raw)

        return True, None

    @staticmethod
    def _compute_target_dir(base_dir, app_name: str, use_subfolder: bool):
        if base_dir is None:
            return None
        if use_subfolder:
            return base_dir / sanitize_folder_name(app_name)
        return base_dir

    # ---------- 分頁建構 ----------
    def _build_search_tab(self):
        self.tab_search.grid_rowconfigure(1, weight=1)
        self.tab_search.grid_columnconfigure(0, weight=1)

        search_bar = ctk.CTkFrame(self.tab_search, fg_color="transparent")
        search_bar.grid(row=0, column=0, padx=6, pady=(6, 4), sticky="ew")
        search_bar.grid_columnconfigure(1, weight=1)

        self.search_source_var = ctk.StringVar(value=ALL_SOURCES_LABEL)
        self.search_source_menu = ctk.CTkOptionMenu(
            search_bar,
            variable=self.search_source_var,
            values=[ALL_SOURCES_LABEL, "winget", "github", "scoop", "choco"],
            width=115,
        )
        self.search_source_menu.grid(row=0, column=0, padx=(0, 8), pady=4)

        self.search_entry = ctk.CTkEntry(
            search_bar,
            placeholder_text="輸入軟體名稱或關鍵字（例如：localsend、obsidian、ffmpeg）",
        )
        self.search_entry.grid(row=0, column=1, padx=(0, 8), pady=4, sticky="ew")
        self.search_entry.bind("<Return>", lambda _event: self._start_search())

        self.btn_search = ctk.CTkButton(
            search_bar,
            text="搜尋",
            width=80,
            command=self._start_search,
        )
        self.btn_search.grid(row=0, column=2, pady=4)

        self.search_results_frame = ctk.CTkScrollableFrame(
            self.tab_search,
            label_text="搜尋結果（勾選後按下方「開始安裝所選項目」）",
        )
        self.search_results_frame.grid(row=1, column=0, padx=4, pady=4, sticky="nsew")

        ctk.CTkLabel(
            self.search_results_frame,
            text="預設為「全部平台」，會同時搜尋 GitHub 與本機已安裝的套件管理員。",
            text_color="gray",
        ).pack(pady=24)

    def _build_custom_tab(self):
        scroll = ctk.CTkScrollableFrame(
            self.tab_custom, label_text="指定版本或直連網址安裝"
        )
        scroll.pack(fill="both", expand=True, padx=4, pady=4)

        # --- 區塊 1：GitHub Releases ---
        gh_card = ctk.CTkFrame(scroll, corner_radius=8)
        gh_card.pack(fill="x", padx=6, pady=6)

        ctk.CTkLabel(
            gh_card,
            text="1. GitHub Releases 直接安裝（可選安裝檔）",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=12, pady=(10, 2))
        ctk.CTkLabel(
            gh_card,
            text="輸入 owner/repo 或 GitHub 網址查詢最新版的 Windows 安裝檔",
            text_color="gray",
            font=ctk.CTkFont(size=11),
        ).pack(anchor="w", padx=12, pady=(0, 6))

        gh_row = ctk.CTkFrame(gh_card, fg_color="transparent")
        gh_row.pack(fill="x", padx=12, pady=4)
        gh_row.grid_columnconfigure(0, weight=1)

        self.gh_entry = ctk.CTkEntry(
            gh_row,
            placeholder_text="例如：localsend/localsend 或 https://github.com/...",
        )
        self.gh_entry.grid(row=0, column=0, padx=(0, 6), sticky="ew")
        self.gh_entry.bind("<Return>", lambda _e: self._fetch_github_release())

        self.btn_gh_fetch = ctk.CTkButton(
            gh_row,
            text="查詢版本",
            width=82,
            command=self._fetch_github_release,
        )
        self.btn_gh_fetch.grid(row=0, column=1, padx=(0, 4))

        ctk.CTkButton(
            gh_row,
            text="介紹",
            width=52,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            command=self._open_github_entry_intro,
        ).grid(row=0, column=2, padx=(0, 4))

        ctk.CTkButton(
            gh_row,
            text="網頁",
            width=52,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            command=self._open_github_entry_web,
        ).grid(row=0, column=3)

        self.gh_asset_var = ctk.StringVar(value="（尚未查詢）")
        self.gh_asset_menu = ctk.CTkOptionMenu(
            gh_card,
            variable=self.gh_asset_var,
            values=["（尚未查詢）"],
        )
        self.gh_asset_menu.pack(fill="x", padx=12, pady=6)

        gh_action_row = ctk.CTkFrame(gh_card, fg_color="transparent")
        gh_action_row.pack(fill="x", padx=12, pady=(0, 12))

        self.gh_silent_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            gh_action_row,
            text="嘗試靜默安裝（.msi 自動靜默；.exe 建議不勾以避開視窗卡住）",
            variable=self.gh_silent_var,
            font=ctk.CTkFont(size=11),
        ).pack(side="left")

        self.btn_gh_install = ctk.CTkButton(
            gh_action_row,
            text="下載並安裝",
            width=110,
            state="disabled",
            command=self._install_selected_github_asset,
        )
        self.btn_gh_install.pack(side="right")

        # --- 區塊 2：Direct URL ---
        url_card = ctk.CTkFrame(scroll, corner_radius=8)
        url_card.pack(fill="x", padx=6, pady=6)

        ctk.CTkLabel(
            url_card,
            text="2. 直接網址下載安裝 (.exe / .msi / .zip)",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=12, pady=(10, 4))

        url_row = ctk.CTkFrame(url_card, fg_color="transparent")
        url_row.pack(fill="x", padx=12, pady=(0, 12))
        url_row.grid_columnconfigure(0, weight=1)

        self.url_entry = ctk.CTkEntry(
            url_row,
            placeholder_text="貼上直接下載網址（https://.../setup.exe 或 .msi / .zip）",
        )
        self.url_entry.grid(row=0, column=0, padx=(0, 8), sticky="ew")

        self.btn_url_install = ctk.CTkButton(
            url_row,
            text="下載並安裝",
            width=110,
            command=self._install_from_direct_url,
        )
        self.btn_url_install.grid(row=0, column=1)

        # --- 區塊 3：Scoop / Chocolatey ---
        pm_card = ctk.CTkFrame(scroll, corner_radius=8)
        pm_card.pack(fill="x", padx=6, pady=6)

        ctk.CTkLabel(
            pm_card,
            text="3. 指定套件名稱安裝 (Scoop / Chocolatey)",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=12, pady=(10, 4))

        pm_row = ctk.CTkFrame(pm_card, fg_color="transparent")
        pm_row.pack(fill="x", padx=12, pady=(0, 12))
        pm_row.grid_columnconfigure(1, weight=1)

        self.pm_type_var = ctk.StringVar(value="scoop")
        ctk.CTkOptionMenu(
            pm_row,
            variable=self.pm_type_var,
            values=["scoop", "choco"],
            width=100,
        ).grid(row=0, column=0, padx=(0, 8))

        self.pm_entry = ctk.CTkEntry(
            pm_row,
            placeholder_text="輸入套件名稱（例如：jq、ffmpeg、git）",
        )
        self.pm_entry.grid(row=0, column=1, padx=(0, 8), sticky="ew")

        ctk.CTkButton(
            pm_row,
            text="執行安裝",
            width=100,
            command=self._install_via_alt_pm,
        ).grid(row=0, column=2)

    @staticmethod
    def _has_intro_support(app: dict) -> bool:
        src_type = app.get("type", "winget").lower()
        if src_type in ("winget", "github", "scoop", "choco"):
            return True
        return bool((app.get("desc") or "").strip())

    @staticmethod
    def _has_webpage_support(app: dict) -> bool:
        src_type = app.get("type", "winget").lower()
        if src_type in ("winget", "github", "scoop", "choco"):
            return True
        url = (app.get("homepage") or app.get("url") or app.get("id") or "").strip()
        return url.startswith(("http://", "https://"))

    def _populate_app_list(self):
        for category, apps in self.apps_data.items():
            ctk.CTkLabel(
                self.list_frame,
                text=f"▎ {category}",
                font=ctk.CTkFont(size=14, weight="bold"),
                anchor="w",
            ).pack(fill="x", padx=8, pady=(12, 4))

            for app in apps:
                pkg_id = app["id"]
                src_type = app.get("type", "winget").lower()
                name = app["name"]
                desc = app.get("desc", "")

                row = ctk.CTkFrame(self.list_frame, fg_color="transparent")
                row.pack(fill="x", padx=10, pady=4)

                top_line = ctk.CTkFrame(row, fg_color="transparent")
                top_line.pack(fill="x")

                var = ctk.BooleanVar(value=False)
                cb = ctk.CTkCheckBox(
                    top_line,
                    text=f"{name}",
                    variable=var,
                    font=ctk.CTkFont(size=13),
                )
                cb.pack(side="left")

                if self._has_webpage_support(app):
                    ctk.CTkButton(
                        top_line,
                        text="網頁",
                        width=50,
                        height=22,
                        font=ctk.CTkFont(size=11),
                        fg_color="transparent",
                        border_width=1,
                        text_color=("gray10", "gray90"),
                        command=lambda a=app: self._open_app_webpage(a),
                    ).pack(side="right", padx=(4, 0))

                if self._has_intro_support(app):
                    ctk.CTkButton(
                        top_line,
                        text="介紹",
                        width=50,
                        height=22,
                        font=ctk.CTkFont(size=11),
                        fg_color="transparent",
                        border_width=1,
                        text_color=("gray10", "gray90"),
                        command=lambda a=app: self._open_app_intro(a),
                    ).pack(side="right", padx=(4, 0))

                tag = f"[{src_type}] " if src_type != "winget" else ""
                meta_text = f"{tag}{pkg_id}" + (f"  -  {desc}" if desc else "")
                ctk.CTkLabel(
                    row,
                    text=meta_text,
                    text_color="gray",
                    font=ctk.CTkFont(size=11),
                ).pack(anchor="w", padx=28)

                self.checkboxes[f"{src_type}:{pkg_id}"] = (var, cb, app)

    # ---------- 打開介紹與網頁 ----------
    def _open_app_intro(self, app: dict):
        src_type = app.get("type", "winget").lower()
        pkg_id = app.get("id", "")
        cache_key = f"{src_type}:{pkg_id}"
        IntroDialog(self, app, cache_key)

    def _open_app_webpage(self, app: dict):
        src_type = app.get("type", "winget").lower()
        pkg_id = app.get("id", "")
        name = app.get("name", pkg_id)
        cache_key = f"{src_type}:{pkg_id}"

        direct_url = (app.get("homepage") or app.get("url") or "").strip()
        if direct_url.startswith(("http://", "https://")):
            webbrowser.open(direct_url)
            self._log(f"[網頁] 已開啟：{direct_url}")
            return

        if src_type == "url" and str(pkg_id).startswith(("http://", "https://")):
            webbrowser.open(pkg_id)
            self._log(f"[網頁] 已開啟：{pkg_id}")
            return

        if src_type == "github":
            repo = self._parse_github_repo(pkg_id)
            if repo:
                url = f"https://github.com/{repo}"
                webbrowser.open(url)
                self._log(f"[網頁] 已開啟：{url}")
                return

        cached = self.intro_cache.get(cache_key)
        if cached and cached.get("url", "").startswith(("http://", "https://")):
            webbrowser.open(cached["url"])
            self._log(f"[網頁] 已開啟：{cached['url']}")
            return

        self._log(f"[網頁] 正在查詢 {name} ({src_type}) 的官方網頁...")
        self.status_lbl.configure(
            text=f"狀態：正在查詢 {name} 的網頁...", text_color="#3498DB"
        )

        def worker():
            details = self._fetch_app_details(app)
            url = details.get("url", "").strip()
            if cache_key not in self.intro_cache:
                self.intro_cache[cache_key] = {
                    "text": details.get("text", ""),
                    "url": url,
                    "source_label": details.get("source_label", src_type),
                    "translated": "",
                }
            elif url and not self.intro_cache[cache_key].get("url"):
                self.intro_cache[cache_key]["url"] = url

            if url.startswith(("http://", "https://")):
                webbrowser.open(url)
                self._log(f"[網頁] 已開啟：{url}")
                self.after(
                    0,
                    lambda n=name: self.status_lbl.configure(
                        text=f"狀態：已開啟 {n} 網頁", text_color="#2ECC71"
                    ),
                )
            else:
                self._log(f"[提示] 找不到 {name} 的網頁連結。")
                self.after(
                    0,
                    lambda: self.status_lbl.configure(
                        text="狀態：找不到網頁連結", text_color="orange"
                    ),
                )
                self.after(
                    0,
                    lambda n=name: messagebox.showinfo(
                        "提示", f"找不到 {n} 的網頁網址。"
                    ),
                )

        threading.Thread(target=worker, daemon=True).start()

    def _open_github_entry_intro(self):
        repo = self._parse_github_repo(self.gh_entry.get())
        if not repo:
            messagebox.showinfo(
                "提示", "請先輸入正確的 GitHub 專案（例如：localsend/localsend）。"
            )
            return
        self._open_app_intro({"name": repo.split("/")[-1], "id": repo, "type": "github"})

    def _open_github_entry_web(self):
        repo = self._parse_github_repo(self.gh_entry.get())
        if not repo:
            messagebox.showinfo(
                "提示", "請先輸入正確的 GitHub 專案（例如：localsend/localsend）。"
            )
            return
        url = f"https://github.com/{repo}"
        webbrowser.open(url)
        self._log(f"[網頁] 已開啟：{url}")

    def _fetch_app_details(self, app: dict) -> dict:
        src_type = app.get("type", "winget").lower()
        pkg_id = app.get("id", "")

        try:
            if src_type == "github":
                return self._fetch_github_details(pkg_id)
            if src_type == "winget":
                return self._fetch_winget_details(pkg_id)
            if src_type == "scoop":
                return self._fetch_scoop_details(pkg_id)
            if src_type == "choco":
                return self._fetch_choco_details(pkg_id)
            return {
                "text": (app.get("desc") or "").strip(),
                "url": (app.get("homepage") or app.get("url") or "").strip(),
                "source_label": "本地資料",
            }
        except Exception as e:
            self._log(f"[警告] 讀取 {pkg_id} ({src_type}) 介紹失敗：{e}")
            return {
                "text": (app.get("desc") or "").strip(),
                "url": (app.get("homepage") or app.get("url") or "").strip(),
                "source_label": f"{src_type} (讀取失敗)",
            }

    def _fetch_github_details(self, repo_input: str) -> dict:
        repo = self._parse_github_repo(repo_input)
        if not repo:
            return {"text": "", "url": "", "source_label": "github"}

        repo_url = f"https://github.com/{repo}"
        header_lines = []
        repo_desc = ""
        homepage = ""

        try:
            req = urllib.request.Request(
                f"https://api.github.com/repos/{repo}",
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/vnd.github+json",
                },
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                info = json.loads(resp.read().decode("utf-8"))
            repo_url = info.get("html_url") or repo_url
            repo_desc = (info.get("description") or "").strip()
            homepage = (info.get("homepage") or "").strip()
            stars = info.get("stargazers_count", 0)
            lang = info.get("language") or ""
            lic = (info.get("license") or {}).get("spdx_id") or ""

            meta_bits = [f"Stars: {stars:,}"]
            if lang:
                meta_bits.append(f"Language: {lang}")
            if lic and lic != "NOASSERTION":
                meta_bits.append(f"License: {lic}")

            header_lines.append(" | ".join(meta_bits))
            if homepage:
                header_lines.append(f"Homepage: {homepage}")
            if repo_desc:
                header_lines.append(f"\n{repo_desc}")
        except Exception as e:
            self._log(f"[提示] GitHub 專案資訊讀取失敗：{e}")

        readme_text = ""
        try:
            req = urllib.request.Request(
                f"https://api.github.com/repos/{repo}/readme",
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/vnd.github.raw+json",
                },
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            readme_text = clean_readme_text(raw)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                self._log(f"[提示] GitHub README 讀取失敗：HTTP {e.code}")
        except Exception as e:
            self._log(f"[提示] GitHub README 讀取失敗：{e}")

        parts = []
        if header_lines:
            parts.append("\n".join(header_lines))
        if readme_text:
            parts.append("==================== README ====================\n\n" + readme_text)

        full_text = "\n\n".join(parts).strip()
        if len(full_text) > MAX_INTRO_CHARS:
            full_text = (
                full_text[:MAX_INTRO_CHARS]
                + "\n\n---（內容過長，請點擊上方「打開網頁」檢視完整 README）---"
            )

        return {
            "text": full_text,
            "url": repo_url,
            "source_label": "GitHub README" if readme_text else "GitHub 專案資訊",
        }

    def _fetch_winget_details(self, pkg_id: str) -> dict:
        winget_exe = shutil.which("winget")
        if not winget_exe:
            return {"text": "", "url": "", "source_label": "winget"}

        proc = subprocess.run(
            [winget_exe, "show", "--id", pkg_id, "-e", "--accept-source-agreements"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            startupinfo=self._get_hidden_startupinfo(),
            timeout=30,
        )
        cleaned_lines = [
            line.rstrip()
            for line in proc.stdout.splitlines()
            if line.strip() and not all(c in r"-\|/█▒░ " for c in line.strip())
        ]
        url = self._extract_best_url(
            cleaned_lines,
            priority_keys=(
                "首頁",
                "homepage",
                "套件 url",
                "package url",
                "發行者 url",
                "publisher url",
                "版本資訊 url",
                "release notes url",
                "授權 url",
                "license url",
                "支援 url",
                "publisher support url",
            ),
        )
        text = "\n".join(cleaned_lines).strip()
        return {"text": text, "url": url, "source_label": "winget show"}

    def _fetch_scoop_details(self, pkg_id: str) -> dict:
        scoop_exe = shutil.which("scoop")
        if not scoop_exe:
            return {"text": "", "url": "", "source_label": "scoop"}

        proc = subprocess.run(
            [scoop_exe, "info", pkg_id],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            startupinfo=self._get_hidden_startupinfo(),
            timeout=30,
        )
        cleaned_lines = [line.rstrip() for line in proc.stdout.splitlines() if line.strip()]
        url = self._extract_best_url(
            cleaned_lines, priority_keys=("website", "homepage", "source")
        )
        text = "\n".join(cleaned_lines).strip()
        return {"text": text, "url": url, "source_label": "scoop info"}

    def _fetch_choco_details(self, pkg_id: str) -> dict:
        fallback_url = f"https://community.chocolatey.org/packages/{urllib.parse.quote(pkg_id)}"
        choco_exe = shutil.which("choco")
        if not choco_exe:
            return {"text": "", "url": fallback_url, "source_label": "chocolatey"}

        proc = subprocess.run(
            [choco_exe, "info", pkg_id],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            startupinfo=self._get_hidden_startupinfo(),
            timeout=30,
        )
        cleaned_lines = [line.rstrip() for line in proc.stdout.splitlines() if line.strip()]
        url = self._extract_best_url(
            cleaned_lines,
            priority_keys=("software site", "project site", "homepage", "documentation"),
        )
        text = "\n".join(cleaned_lines).strip()
        return {
            "text": text,
            "url": url or fallback_url,
            "source_label": "choco info",
        }

    @staticmethod
    def _extract_best_url(lines: list, priority_keys: tuple) -> str:
        url_pattern = re.compile(r"https?://[^\s<>\"')]+")
        for key in priority_keys:
            for line in lines:
                low = line.lower()
                if key in low:
                    match = url_pattern.search(line)
                    if match:
                        return match.group(0).rstrip(".,;:")
        for line in lines:
            match = url_pattern.search(line)
            if match:
                return match.group(0).rstrip(".,;:")
        return ""

    # ---------- 日誌工具 ----------
    def _log(self, msg: str):
        self.log_queue.put(msg)

    def _poll_log_queue(self):
        while not self.log_queue.empty():
            msg = self.log_queue.get_nowait()
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.after(100, self._poll_log_queue)

    def _clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    # ---------- 選擇操作 ----------
    def _select_all(self):
        target = (
            self.checkboxes
            if self.tabview.get() == "常用清單"
            else self.search_checkboxes
        )
        for _, (var, _, app) in target.items():
            if app["id"] not in self.installed_ids:
                var.set(True)

    def _deselect_all(self):
        for var, _, _ in self.checkboxes.values():
            var.set(False)
        for var, _, _ in self.search_checkboxes.values():
            var.set(False)

    # ---------- 統一多來源搜尋 ----------
    def _start_search(self):
        if self.is_searching:
            return
        query = self.search_entry.get().strip()
        selected_source = self.search_source_var.get()

        if not query:
            messagebox.showinfo("提示", "請先輸入要搜尋的軟體名稱或關鍵字。")
            return

        if selected_source != ALL_SOURCES_LABEL:
            source = selected_source.lower()
            if source in ("winget", "scoop", "choco") and not shutil.which(source):
                messagebox.showerror(
                    "錯誤",
                    f"本機尚未偵測到 {source}！\n請切換到「{ALL_SOURCES_LABEL}」或 github，或先安裝 {source}。",
                )
                return

        self.is_searching = True
        self.btn_search.configure(state="disabled", text="搜尋中...")
        self.status_lbl.configure(
            text=f"狀態：正在透過 {selected_source} 搜尋「{query}」...",
            text_color="#3498DB",
        )
        self._log(f"\n[搜尋] 來源={selected_source}，關鍵字：{query}")

        for widget in self.search_results_frame.winfo_children():
            widget.destroy()
        self.search_checkboxes.clear()
        ctk.CTkLabel(
            self.search_results_frame,
            text=f"正在透過 {selected_source} 搜尋「{query}」，請稍候...",
            text_color="gray",
        ).pack(pady=24)

        threading.Thread(
            target=self._run_search, args=(selected_source, query), daemon=True
        ).start()

    def _run_search(self, selected_source: str, query: str):
        results = []
        search_fns = {
            "winget": self._search_winget,
            "github": self._search_github,
            "scoop": self._search_scoop,
            "choco": self._search_choco,
        }

        if selected_source == ALL_SOURCES_LABEL:
            active_sources = ["github"]
            for pm in ("winget", "scoop", "choco"):
                if shutil.which(pm):
                    active_sources.insert(0 if pm == "winget" else len(active_sources), pm)

            self._log(f"[搜尋] 將平行查詢：{', '.join(active_sources)}")
            grouped = {}
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=len(active_sources)
            ) as executor:
                future_map = {
                    executor.submit(search_fns[src], query): src
                    for src in active_sources
                }
                for future in concurrent.futures.as_completed(future_map):
                    src = future_map[future]
                    try:
                        items = future.result()
                        grouped[src] = items[:15]
                        self._log(
                            f"[搜尋] ({src}) 找到 {len(items)} 筆（顯示前 {len(grouped[src])} 筆）。"
                        )
                    except subprocess.TimeoutExpired:
                        self._log(f"[警告] ({src}) 搜尋逾時，已略過。")
                    except Exception as e:
                        self._log(f"[警告] ({src}) 搜尋失敗：{e}")

            for src in active_sources:
                results.extend(grouped.get(src, []))
        else:
            src = selected_source.lower()
            try:
                results = search_fns[src](query)
                self._log(f"[搜尋] ({src}) 找到 {len(results)} 筆結果。")
            except subprocess.TimeoutExpired:
                self._log(f"[警告] ({src}) 搜尋逾時，請稍後再試。")
            except Exception as e:
                self._log(f"[錯誤] ({src}) 搜尋失敗：{e}")

        self.after(0, lambda: self._render_search_results(selected_source, query, results))

    def _search_winget(self, query: str):
        exe = shutil.which("winget") or "winget"
        proc = subprocess.run(
            [exe, "search", query, "--accept-source-agreements"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            startupinfo=self._get_hidden_startupinfo(),
            timeout=45,
        )
        return self._parse_winget_search_output(proc.stdout)

    def _search_github(self, query: str):
        encoded = urllib.parse.quote(query)
        url = f"https://api.github.com/search/repositories?q={encoded}&sort=stars&order=desc&per_page=15"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        items = []
        for repo in data.get("items", []):
            full_name = repo.get("full_name", "")
            desc = (repo.get("description") or "").strip()
            stars = repo.get("stargazers_count", 0)
            lang = repo.get("language") or ""
            meta = f"★ {stars:,}"
            if lang:
                meta += f"  |  {lang}"
            if desc:
                meta += f"  |  {desc[:60]}"
            items.append(
                {
                    "name": repo.get("name", full_name),
                    "id": full_name,
                    "type": "github",
                    "version": "",
                    "source": meta,
                    "desc": desc,
                    "url": repo.get("html_url", f"https://github.com/{full_name}"),
                }
            )
        return items

    def _search_scoop(self, query: str):
        exe = shutil.which("scoop") or "scoop"
        proc = subprocess.run(
            [exe, "search", query],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            startupinfo=self._get_hidden_startupinfo(),
            timeout=45,
        )
        items = []
        current_bucket = ""
        for raw in proc.stdout.splitlines():
            line = raw.strip()
            if not line or line.startswith("Results from"):
                continue
            bucket_match = re.match(r"^'(.+)' bucket:?$", line)
            if bucket_match:
                current_bucket = bucket_match.group(1)
                continue
            pkg_match = re.match(r"^([a-zA-Z0-9._-]+)\s+\(([^)]+)\)", line)
            if pkg_match:
                pkg_name = pkg_match.group(1)
                version = pkg_match.group(2)
                items.append(
                    {
                        "name": pkg_name,
                        "id": pkg_name,
                        "type": "scoop",
                        "version": version,
                        "source": current_bucket or "scoop",
                    }
                )
        return items[:50]

    def _search_choco(self, query: str):
        exe = shutil.which("choco") or "choco"
        proc = subprocess.run(
            [exe, "search", query, "--limit-output"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            startupinfo=self._get_hidden_startupinfo(),
            timeout=45,
        )
        items = []
        for raw in proc.stdout.splitlines():
            line = raw.strip()
            if "|" not in line:
                continue
            pkg_id, version = line.split("|", 1)
            pkg_id = pkg_id.strip()
            version = version.strip()
            if not pkg_id:
                continue
            items.append(
                {
                    "name": pkg_id,
                    "id": pkg_id,
                    "type": "choco",
                    "version": version,
                    "source": "chocolatey",
                    "url": f"https://community.chocolatey.org/packages/{urllib.parse.quote(pkg_id)}",
                }
            )
        return items[:50]

    @staticmethod
    def _parse_winget_search_output(output: str):
        lines = output.splitlines()
        sep_idx = -1
        for i, line in enumerate(lines):
            stripped = line.strip()
            if len(stripped) >= 10 and set(stripped) == {"-"}:
                sep_idx = i
                break

        if sep_idx == -1:
            return []

        items = []
        for raw in lines[sep_idx + 1 :]:
            line = raw.strip()
            if not line:
                continue
            parts = re.split(r"\s{2,}", line)
            if len(parts) < 2:
                continue
            name = parts[0].strip()
            pkg_id = parts[1].strip()
            version = parts[2].strip() if len(parts) >= 3 else ""
            source = parts[-1].strip() if len(parts) >= 4 else ""
            if not pkg_id or " " in pkg_id:
                continue
            items.append(
                {
                    "name": name,
                    "id": pkg_id,
                    "type": "winget",
                    "version": version,
                    "source": source,
                }
            )
        return items[:50]

    def _render_search_results(self, selected_source: str, query: str, results: list):
        for widget in self.search_results_frame.winfo_children():
            widget.destroy()
        self.search_checkboxes.clear()

        if not results:
            ctk.CTkLabel(
                self.search_results_frame,
                text=f"在 {selected_source} 中找不到與「{query}」相符的結果，請試著換個關鍵字。",
                text_color="gray",
            ).pack(pady=24)
        else:
            for item in results:
                pkg_id = item["id"]
                src_type = item.get("type", selected_source)
                name = item["name"]
                version = item.get("version", "")
                meta_source = item.get("source", "")
                is_installed = (
                    src_type == "winget"
                    and pkg_id.lower() in {i.lower() for i in self.installed_ids}
                )

                row = ctk.CTkFrame(self.search_results_frame, fg_color="transparent")
                row.pack(fill="x", padx=8, pady=5)

                top_line = ctk.CTkFrame(row, fg_color="transparent")
                top_line.pack(fill="x")

                var = ctk.BooleanVar(value=False)
                display_name = f"[{src_type}] {name}" + (" [已安裝]" if is_installed else "")
                cb = ctk.CTkCheckBox(
                    top_line,
                    text=display_name,
                    variable=var,
                    font=ctk.CTkFont(size=13),
                    text_color="#2ECC71" if is_installed else ("gray10", "gray90"),
                )
                cb.pack(side="left")

                ctk.CTkButton(
                    top_line,
                    text="網頁",
                    width=48,
                    height=22,
                    font=ctk.CTkFont(size=11),
                    fg_color="transparent",
                    border_width=1,
                    text_color=("gray10", "gray90"),
                    command=lambda a=item: self._open_app_webpage(a),
                ).pack(side="right", padx=(4, 0))

                ctk.CTkButton(
                    top_line,
                    text="介紹",
                    width=48,
                    height=22,
                    font=ctk.CTkFont(size=11),
                    fg_color="transparent",
                    border_width=1,
                    text_color=("gray10", "gray90"),
                    command=lambda a=item: self._open_app_intro(a),
                ).pack(side="right", padx=(4, 0))

                if src_type == "github":
                    ctk.CTkButton(
                        top_line,
                        text="選安裝檔",
                        width=66,
                        height=22,
                        font=ctk.CTkFont(size=11),
                        command=lambda r=pkg_id: self._jump_to_github_asset_picker(r),
                    ).pack(side="right", padx=(4, 0))

                meta_parts = [pkg_id]
                if version:
                    meta_parts.append(f"版本: {version}")
                if meta_source:
                    meta_parts.append(meta_source)

                ctk.CTkLabel(
                    row,
                    text="  |  ".join(meta_parts),
                    text_color="gray",
                    font=ctk.CTkFont(size=11),
                ).pack(anchor="w", padx=28)

                self.search_checkboxes[f"{src_type}:{pkg_id}"] = (var, cb, item)

        self.is_searching = False
        self.btn_search.configure(state="normal", text="搜尋")
        self.status_lbl.configure(
            text=f"狀態：{selected_source} 搜尋完成（{len(results)} 筆）",
            text_color="#2ECC71" if results else "orange",
        )

    def _jump_to_github_asset_picker(self, repo: str):
        self.tabview.set("GitHub / 網址")
        self.gh_entry.delete(0, "end")
        self.gh_entry.insert(0, repo)
        self._fetch_github_release()

    # ---------- GitHub Releases / Direct URL / Scoop / Choco ----------
    @staticmethod
    def _parse_github_repo(raw_input: str):
        text = raw_input.strip().rstrip("/")
        match = re.search(r"github\.com/([^/\s]+)/([^/\s#?]+)", text, re.IGNORECASE)
        if match:
            repo = match.group(2).removesuffix(".git")
            return f"{match.group(1)}/{repo}"
        if re.fullmatch(r"[^/\s]+/[^/\s]+", text):
            return text
        return None

    def _fetch_github_release(self):
        repo = self._parse_github_repo(self.gh_entry.get())
        if not repo:
            messagebox.showinfo(
                "提示",
                "請輸入正確的格式，例如：localsend/localsend 或完整的 github.com 網址。",
            )
            return

        self.btn_gh_fetch.configure(state="disabled", text="查詢中...")
        self.btn_gh_install.configure(state="disabled")
        self._log(f"\n[GitHub] 正在查詢最新版本：{repo}")

        threading.Thread(
            target=self._run_fetch_github, args=(repo,), daemon=True
        ).start()

    def _run_fetch_github(self, repo: str):
        api_url = f"https://api.github.com/repos/{repo}/releases/latest"
        try:
            req = urllib.request.Request(
                api_url,
                headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            tag = data.get("tag_name", "latest")
            assets = data.get("assets", [])
            win_exts = (".exe", ".msi", ".msix", ".zip")
            candidates = [
                a for a in assets if a.get("name", "").lower().endswith(win_exts)
            ]

            def score_asset(a):
                n = a.get("name", "").lower()
                s = 0
                if "win" in n or "windows" in n:
                    s += 4
                if "x64" in n or "amd64" in n or "64" in n:
                    s += 3
                if n.endswith(".exe") or n.endswith(".msi"):
                    s += 2
                if "arm" in n or "linux" in n or "mac" in n or "darwin" in n:
                    s -= 5
                return s

            candidates.sort(key=score_asset, reverse=True)
            self._log(f"[GitHub] 找到版本 {tag}，共 {len(candidates)} 個可下載安裝檔。")

            def update_ui():
                self.gh_assets_map.clear()
                if not candidates:
                    self.gh_asset_menu.configure(values=["（找不到 Windows 安裝檔）"])
                    self.gh_asset_var.set("（找不到 Windows 安裝檔）")
                    self.btn_gh_install.configure(state="disabled")
                else:
                    labels = []
                    for a in candidates:
                        size_mb = a.get("size", 0) / (1024 * 1024)
                        lbl = f"{a['name']}  ({size_mb:.1f} MB)"
                        self.gh_assets_map[lbl] = a
                        labels.append(lbl)
                    self.gh_asset_menu.configure(values=labels)
                    self.gh_asset_var.set(labels[0])
                    self.btn_gh_install.configure(state="normal")
                self.btn_gh_fetch.configure(state="normal", text="查詢版本")

            self.after(0, update_ui)
        except Exception as e:
            self._log(f"[錯誤] 查詢 GitHub 失敗：{e}")
            self.after(
                0,
                lambda: self.btn_gh_fetch.configure(state="normal", text="查詢版本"),
            )

    def _install_selected_github_asset(self):
        label = self.gh_asset_var.get()
        asset = self.gh_assets_map.get(label)
        if not asset:
            return

        proceed, base_dir = self._resolve_base_install_dir()
        if not proceed:
            return

        filename = asset["name"]
        target_dir = self._compute_target_dir(
            base_dir, Path(filename).stem, self.use_subfolder_var.get()
        )
        url = asset["browser_download_url"]
        silent = self.gh_silent_var.get()
        threading.Thread(
            target=self._download_and_install,
            args=(url, filename, silent, target_dir),
            daemon=True,
        ).start()

    def _install_from_direct_url(self):
        url = self.url_entry.get().strip()
        if not url.startswith(("http://", "https://")):
            messagebox.showinfo("提示", "請輸入有效的 http:// 或 https:// 下載網址。")
            return

        proceed, base_dir = self._resolve_base_install_dir()
        if not proceed:
            return

        filename = url.split("?")[0].rstrip("/").split("/")[-1] or "installer.exe"
        target_dir = self._compute_target_dir(
            base_dir, Path(filename).stem, self.use_subfolder_var.get()
        )
        threading.Thread(
            target=self._download_and_install,
            args=(url, filename, False, target_dir),
            daemon=True,
        ).start()

    def _download_and_install(
        self, url: str, filename: str, silent: bool = False, target_dir=None
    ):
        self.after(0, lambda: self.progress_bar.set(0))
        self.after(
            0,
            lambda: self.status_lbl.configure(
                text=f"狀態：正在下載 {filename}...", text_color="#3498DB"
            ),
        )
        self._log(f"\n[下載] 開始下載：{filename}\n  來源：{url}")

        dest_dir = Path(tempfile.gettempdir()) / "MultiAppInstaller"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / filename

        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                total_size = int(resp.headers.get("Content-Length", 0))
                downloaded = 0
                with open(dest_path, "wb") as f:
                    while True:
                        chunk = resp.read(1024 * 64)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total_size > 0:
                            progress = min(downloaded / total_size, 1.0)
                            self.after(0, lambda v=progress: self.progress_bar.set(v))

            self._log(f"[下載完成] 暫存安裝檔：{dest_path}")
            self._run_downloaded_file(dest_path, silent=silent, target_dir=target_dir)
            self.after(
                0,
                lambda: self.status_lbl.configure(
                    text=f"狀態：{filename} 處理完成", text_color="#2ECC71"
                ),
            )
            return True
        except Exception as e:
            self._log(f"[錯誤] 下載或安裝失敗：{e}")
            self.after(
                0,
                lambda: self.status_lbl.configure(
                    text=f"狀態：{filename} 安裝失敗", text_color="#E74C3C"
                ),
            )
            return False

    def _run_downloaded_file(self, file_path: Path, silent: bool = False, target_dir=None):
        ext = file_path.suffix.lower()
        resolved_dir = None
        if target_dir is not None:
            try:
                resolved_dir = Path(target_dir)
                resolved_dir.mkdir(parents=True, exist_ok=True)
            except Exception as e:
                self._log(f"[警告] 無法建立目標目錄 {target_dir}：{e}，改用預設位置。")
                resolved_dir = None

        if ext == ".zip":
            if resolved_dir is not None:
                extract_dir = resolved_dir
            else:
                extract_dir = (
                    Path(os.environ.get("LOCALAPPDATA", Path.home()))
                    / "Programs"
                    / file_path.stem
                )
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(file_path, "r") as zf:
                zf.extractall(extract_dir)
            self._log(f"[解壓完成] 可攜式檔案已解壓至：{extract_dir}")
            if os.name == "nt":
                os.startfile(str(extract_dir))
        elif ext == ".msi":
            parts = ["msiexec", "/i", f'"{file_path}"']
            if resolved_dir is not None:
                parts.append(f'INSTALLDIR="{resolved_dir}"')
                self._log(
                    f'[目錄] 已附加 MSI 參數 INSTALLDIR="{resolved_dir}"（實際是否支援依該安裝檔而定）'
                )
            if silent:
                parts.extend(["/qn", "/norestart"])
            cmd_str = " ".join(parts)
            self._log(f"[執行] {cmd_str}")
            subprocess.Popen(cmd_str)
        elif ext == ".msix":
            if resolved_dir is not None:
                self._log("[提示] MSIX 套件安裝位置由 Windows 管理，忽略自訂目錄設定。")
            cmd = [
                "powershell",
                "-NoProfile",
                "-Command",
                f'Add-AppxPackage -Path "{file_path}"',
            ]
            self._log(f"[執行] 安裝 MSIX 套件：{file_path.name}")
            subprocess.run(cmd, check=True)
        else:
            if silent and resolved_dir is not None:
                cmd_str = f'"{file_path}" /S /D={resolved_dir}'
                self._log(
                    f"[目錄] 靜默安裝已附加 NSIS 參數 /D={resolved_dir}（若非 NSIS 打包可能會忽略）"
                )
                self._log(f"[執行] {cmd_str}")
                subprocess.Popen(cmd_str)
            else:
                if resolved_dir is not None:
                    self._log(
                        f"[提示] .exe 互動安裝視窗已啟動；請於安裝精靈中確認目標目錄：{resolved_dir}"
                    )
                cmd = [str(file_path)]
                if silent:
                    cmd.append("/S")
                self._log(f"[執行] 已啟動安裝程式：{file_path.name}")
                subprocess.Popen(cmd)

    def _install_via_alt_pm(self):
        pm = self.pm_type_var.get()
        pkg = self.pm_entry.get().strip()
        if not pkg:
            messagebox.showinfo("提示", "請輸入要安裝的套件名稱。")
            return
        if not shutil.which(pm):
            messagebox.showerror(
                "錯誤",
                f"本機尚未安裝 {pm}！請先安裝 {pm} 後再使用此功能。",
            )
            return

        proceed, base_dir = self._resolve_base_install_dir()
        if not proceed:
            return

        use_subfolder = self.use_subfolder_var.get()
        app = {"name": pkg, "id": pkg, "type": pm}
        threading.Thread(
            target=self._run_install_queue,
            args=([app], base_dir, use_subfolder),
            daemon=True,
        ).start()

    # ---------- 環境與狀態檢查 ----------
    def _start_refresh(self):
        if self.is_installing:
            return
        self.btn_refresh.configure(state="disabled")
        self.status_lbl.configure(text="狀態：正在更新環境狀態...")
        threading.Thread(target=self._init_check, daemon=True).start()

    def _init_check(self):
        available = [pm for pm in ("winget", "scoop", "choco") if shutil.which(pm)]
        if available:
            self._log(f"[系統] 已偵測到套件管理員：{', '.join(available)}")
        else:
            self._log("[提示] 未偵測到 winget，仍可使用 GitHub 搜尋與網址直接安裝。")

        if "winget" not in available:
            self.after(
                0,
                lambda: self.status_lbl.configure(
                    text="狀態：無 winget（可用 GitHub / 網址）", text_color="orange"
                ),
            )
            self.after(0, lambda: self.btn_refresh.configure(state="normal"))
            return

        self._log("[系統] 正在查詢 winget 已安裝套件...")
        try:
            exe = shutil.which("winget") or "winget"
            proc = subprocess.run(
                [exe, "list", "--accept-source-agreements"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                startupinfo=self._get_hidden_startupinfo(),
                timeout=60,
            )
            output = proc.stdout.lower()
            found = set()
            for _, (_, _, app) in list(self.checkboxes.items()) + list(
                self.search_checkboxes.items()
            ):
                if app.get("type", "winget") == "winget" and app["id"].lower() in output:
                    found.add(app["id"])

            self.installed_ids = found
            self._log(f"[系統] 檢查完成，清單中已有 {len(found)} 項軟體安裝於本機。")
            self.after(0, self._update_installed_badges)
            self.after(
                0,
                lambda: self.status_lbl.configure(
                    text=f"狀態：就緒（{', '.join(available)}）", text_color="#2ECC71"
                ),
            )
        except Exception as e:
            self._log(f"[警告] 查詢已安裝清單失敗：{e}")
            self.after(
                0,
                lambda: self.status_lbl.configure(
                    text="狀態：就緒（無法偵測舊狀態）", text_color="orange"
                ),
            )
        finally:
            self.after(0, lambda: self.btn_refresh.configure(state="normal"))

    def _update_installed_badges(self):
        for _, (var, cb, app) in self.checkboxes.items():
            base_name = app["name"]
            if app.get("type", "winget") == "winget" and app["id"] in self.installed_ids:
                cb.configure(text=f"{base_name} [已安裝]", text_color="#2ECC71")
                var.set(False)
            else:
                cb.configure(text=base_name, text_color=("gray10", "gray90"))

        for _, (var, cb, app) in self.search_checkboxes.items():
            src_type = app.get("type", "winget")
            base_name = f"[{src_type}] {app['name']}"
            if src_type == "winget" and app["id"] in self.installed_ids:
                cb.configure(text=f"{base_name} [已安裝]", text_color="#2ECC71")
                var.set(False)
            else:
                cb.configure(text=base_name, text_color=("gray10", "gray90"))

    @staticmethod
    def _get_hidden_startupinfo():
        if os.name == "nt":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            return si
        return None

    # ---------- 批次安裝 ----------
    def _start_install(self):
        selected_map = {}
        for key, (var, _, app) in self.checkboxes.items():
            if var.get():
                selected_map[key] = app
        for key, (var, _, app) in self.search_checkboxes.items():
            if var.get():
                selected_map[key] = app

        selected = list(selected_map.values())
        if not selected:
            messagebox.showinfo("提示", "請至少勾選一項要安裝的軟體。")
            return

        proceed, base_dir = self._resolve_base_install_dir()
        if not proceed:
            return

        use_subfolder = self.use_subfolder_var.get()

        self.is_installing = True
        self.cancel_requested = False
        self.btn_install.configure(state="disabled")
        self.btn_refresh.configure(state="disabled")
        self.btn_cancel.configure(state="normal")
        self.progress_bar.set(0)

        threading.Thread(
            target=self._run_install_queue,
            args=(selected, base_dir, use_subfolder),
            daemon=True,
        ).start()

    def _request_cancel(self):
        self.cancel_requested = True
        self._log("[警告] 收到中止要求，正在終止目前安裝程序...")
        if self.current_process and self.current_process.poll() is None:
            try:
                self.current_process.terminate()
            except Exception as e:
                self._log(f"[錯誤] 終止失敗：{e}")

    def _run_install_queue(self, apps, base_install_dir=None, use_subfolder: bool = True):
        total = len(apps)
        success_list, fail_list = [], []

        self._log(f"========== 開始批次安裝（共 {total} 項） ==========")
        if base_install_dir is not None:
            self._log(
                f"[目錄] 自訂安裝根目錄：{base_install_dir}"
                + ("（自動建立子資料夾）" if use_subfolder else "")
            )

        for idx, app in enumerate(apps, start=1):
            if self.cancel_requested:
                self._log("[系統] 已中止後續安裝項目。")
                break

            pkg_id = app["id"]
            name = app["name"]
            src_type = app.get("type", "winget").lower()
            target_dir = self._compute_target_dir(base_install_dir, name, use_subfolder)

            self.after(
                0,
                lambda n=name, i=idx, t=src_type: self.status_lbl.configure(
                    text=f"狀態：正在安裝 ({i}/{total}) {n} [{t}]", text_color="#3498DB"
                ),
            )
            self._log(
                f"\n>>> [{idx}/{total}] 正在安裝：{name} ({pkg_id}) [來源: {src_type}]"
            )

            if src_type == "github":
                ok = self._install_github_repo_auto(pkg_id, target_dir=target_dir)
                if ok:
                    success_list.append(name)
                else:
                    fail_list.append(name)
                self.after(0, lambda v=idx / total: self.progress_bar.set(v))
                continue

            if src_type == "url":
                url = app.get("url", pkg_id)
                filename = url.split("?")[0].rstrip("/").split("/")[-1] or f"{name}.exe"
                ok = self._download_and_install(
                    url, filename, silent=False, target_dir=target_dir
                )
                if ok:
                    success_list.append(name)
                else:
                    fail_list.append(name)
                self.after(0, lambda v=idx / total: self.progress_bar.set(v))
                continue

            if src_type == "scoop":
                if target_dir is not None:
                    self._log(
                        "[提示] Scoop 使用自身的安裝根目錄，不支援單一套件指定路徑，將沿用預設目錄。"
                    )
                cmd = [shutil.which("scoop") or "scoop", "install", pkg_id]
            elif src_type == "choco":
                if target_dir is not None:
                    self._log(
                        "[提示] Chocolatey 無統一的自訂安裝目錄參數，將沿用套件預設安裝位置。"
                    )
                cmd = [shutil.which("choco") or "choco", "install", pkg_id, "-y"]
            else:
                cmd = [
                    shutil.which("winget") or "winget",
                    "install",
                    "--id",
                    pkg_id,
                    "-e",
                    "--silent",
                    "--accept-package-agreements",
                    "--accept-source-agreements",
                ]
                if target_dir is not None:
                    try:
                        target_dir.mkdir(parents=True, exist_ok=True)
                        cmd.extend(["--location", str(target_dir)])
                        self._log(f"[目錄] 套用 winget 安裝目錄：{target_dir}")
                    except Exception as e:
                        self._log(
                            f"[警告] 無法建立目標目錄 {target_dir}：{e}，改用預設位置。"
                        )

            try:
                self.current_process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    startupinfo=self._get_hidden_startupinfo(),
                )

                for raw_line in self.current_process.stdout:
                    line = raw_line.strip()
                    if line and not all(c in r"-\|/█▒░ " for c in line):
                        self._log(f"  {line}")

                return_code = self.current_process.wait()
                if return_code == 0:
                    self._log(f"[成功] {name} 安裝完成！")
                    success_list.append(name)
                    if src_type == "winget":
                        self.installed_ids.add(pkg_id)
                else:
                    self._log(f"[失敗] {name} 回傳錯誤碼：{return_code}")
                    fail_list.append(f"{name} (code {return_code})")
            except Exception as e:
                self._log(f"[例外錯誤] 安裝 {name} 時發生錯誤：{e}")
                fail_list.append(f"{name} ({e})")
            finally:
                self.current_process = None
                self.after(0, lambda v=idx / total: self.progress_bar.set(v))

        self._log("\n========== 安裝作業結束 ==========")
        self._log(f"成功：{len(success_list)} 項 | 失敗：{len(fail_list)} 項")
        if fail_list:
            self._log("失敗清單：" + ", ".join(fail_list))

        self.is_installing = False
        self.after(0, self._update_installed_badges)
        self.after(0, lambda: self.btn_install.configure(state="normal"))
        self.after(0, lambda: self.btn_refresh.configure(state="normal"))
        self.after(0, lambda: self.btn_cancel.configure(state="disabled"))
        self.after(
            0,
            lambda: self.status_lbl.configure(
                text=f"狀態：完成（成功 {len(success_list)} / 失敗 {len(fail_list)}）",
                text_color="#2ECC71" if not fail_list else "orange",
            ),
        )

    def _install_github_repo_auto(self, repo_input: str, target_dir=None) -> bool:
        repo = self._parse_github_repo(repo_input)
        if not repo:
            self._log(f"[錯誤] 無效的 GitHub 專案格式：{repo_input}")
            return False
        try:
            req = urllib.request.Request(
                f"https://api.github.com/repos/{repo}/releases/latest",
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/vnd.github+json",
                },
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            assets = [
                a
                for a in data.get("assets", [])
                if a.get("name", "").lower().endswith((".exe", ".msi", ".msix", ".zip"))
            ]
            if not assets:
                self._log(f"[錯誤] {repo} 最新版本中找不到 Windows 安裝檔。")
                return False
            assets.sort(
                key=lambda a: (
                    ("win" in a["name"].lower() or "windows" in a["name"].lower()) * 4
                    + ("64" in a["name"].lower() or "amd64" in a["name"].lower()) * 3
                    + (a["name"].lower().endswith((".exe", ".msi"))) * 2
                ),
                reverse=True,
            )
            chosen = assets[0]
            return self._download_and_install(
                chosen["browser_download_url"],
                chosen["name"],
                silent=False,
                target_dir=target_dir,
            )
        except Exception as e:
            self._log(f"[錯誤] 自動安裝 GitHub 專案失敗：{e}")
            return False


if __name__ == "__main__":
    app = WingetInstallerApp()
    app.mainloop()