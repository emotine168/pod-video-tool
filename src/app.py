"""POD Video Tool: giao dien lam video quang cao san pham hang loat.

Chay: python app.py   (hoac PODVideoTool.exe sau khi dong goi)
"""
import filecmp, json, os, queue, re, shutil, subprocess, sys, tempfile, threading, time, traceback
from collections import Counter
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
APP_NAME = "POD Video Tool"
SETTINGS = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "PODVideoTool", "settings.json")
VN = {  # ten hieu ung hien trong danh sach
    "dissolve_soft": "hoà tan", "glitch": "nhiễu", "flash": "loé sáng", "fade_black": "mờ đen",
    "zoom_in": "phóng to", "circle_open": "mở tròn", "radial": "quét tròn", "slide_up": "trượt lên",
    "slide_left": "trượt trái", "blur": "nhoè", "wind": "gió", "distance": "biến ảnh",
    "fade_grays": "mờ xám", "wipe_soft": "quét mềm",
    "whip_left": "lia trái", "whip_right": "lia phải", "whip_up": "lia lên", "whip_down": "lia xuống",
    "zoom_through": "zoom xuyên", "zoom_pull": "zoom lùi", "spin_zoom": "xoay tít", "shake_cut": "rung lắc",
    "flash_zoom": "chớp sáng", "light_leak": "nắng loá", "light_sweep": "vệt sáng", "glitch_blocks": "nhiễu khối",
    "page_turn": "lật trang", "paper_tear": "xé giấy", "burn_edge": "cháy giấy", "ink_bleed": "loang mực",
    "glass_shatter": "kính vỡ", "cube": "xoay khối", "doorway": "mở cửa", "slices": "cắt lát",
    "slash": "chém chéo", "water_ripple": "gợn nước", "defocus": "mất nét", "push_layer": "đẩy lớp",
    "iris_glow": "vòng sáng", "cross_warp": "uốn cong",
}
VN_FX = {"none": "", "glow": "toả sáng", "grain": "hạt phim", "sweep": "vệt sáng lướt", "sparkle": "hạt sáng",
         "corner_light": "nắng góc", "frame": "viền trắng", "card": "khung ảnh"}
VN_MOVE = {"settle": "lùi nhẹ", "push_in": "tiến gần", "pull_out": "lùi xa", "handheld": "cầm tay",
           "drift": "trôi ngang", "sway": "đung đưa", "pulse": "nhịp đập", "static": "đứng yên"}


def mmss(t):
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def read_time(s):
    """'75', '75,5' hoac '1:15' -> giay; khong hop le -> None."""
    m = re.fullmatch(r"(?:(\d{1,3}):)?(\d{1,4}(?:[.,]\d+)?)", s.strip())
    return int(m[1] or 0) * 60 + float(m[2].replace(",", ".")) if m else None


FOLDERS = ("1_intro", "2_san_pham", "3_nhac", "4_video_xuat")

# ---------- moi truong: ffmpeg di kem, khong bat cua so den khi goi ffmpeg ----------
_ff = os.path.join(HERE, "ffmpeg")
if os.path.isdir(_ff):
    os.environ["PATH"] = _ff + os.pathsep + os.environ.get("PATH", "")
if os.name == "nt":
    _Popen = subprocess.Popen

    class _QuietPopen(_Popen):
        def __init__(self, *a, **kw):
            kw.setdefault("creationflags", 0x08000000)  # CREATE_NO_WINDOW
            if kw.get("stdin") is None:
                kw["stdin"] = subprocess.DEVNULL
            super().__init__(*a, **kw)
    subprocess.Popen = _QuietPopen

import batch_videos  # noqa: E402  (sau khi da chinh PATH/Popen)
import build_video   # noqa: E402
import music_pick    # noqa: E402


class LogStream:
    """Chuyen print() / tien do cua Whisper vao o nhat ky cua giao dien."""
    def __init__(self, q):
        self.q = q

    def write(self, s):
        if s:
            self.q.put(("log", s))
        return len(s or "")

    def flush(self):
        pass

    def isatty(self):
        return False


def load_settings():
    try:
        return json.load(open(SETTINGS, encoding="utf-8"))
    except Exception:
        return {}


def save_settings(d):
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    json.dump(d, open(SETTINGS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def open_path(p):
    if os.path.exists(p):
        os.startfile(p)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("1280x800")
        self.minsize(1080, 680)
        self.q = queue.Queue()
        self.jobs = []
        self.worker = None
        self.need_refresh = False
        self.bad = set()
        self.keep = None        # dong dang chon, chon lai sau khi phan tich xong
        self.sample = None      # doan nhac dang nghe thu
        self.stop_flag = threading.Event()
        self.settings = load_settings()
        sys.stdout = sys.stderr = LogStream(self.q)

        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Big.TButton", font=("Segoe UI", 10, "bold"), padding=6)

        # ----- thu muc du an -----
        top = ttk.Frame(self, padding=(10, 10, 10, 4))
        top.pack(fill="x")
        ttk.Label(top, text="Thư mục dự án:").pack(side="left")
        self.proj = tk.StringVar(value=self.settings.get("project", ""))
        ttk.Entry(top, textvariable=self.proj).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(top, text="Chọn…", command=self.pick_project).pack(side="left")
        ttk.Button(top, text="Tạo các thư mục con", command=self.make_folders).pack(side="left", padx=4)
        ttk.Button(top, text="Mở thư mục", command=lambda: open_path(self.proj.get())).pack(side="left")

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=4)

        # ----- caption -----
        self.body = body
        self.left = left = ttk.Labelframe(body, text="Caption (mỗi dòng 1 caption, xuống dòng gõ \\n)", padding=6)
        self.cap = tk.Text(left, width=42, wrap="none", font=("Segoe UI", 10), undo=True)
        self.cap.pack(fill="both", expand=True)
        cb = ttk.Frame(left)
        cb.pack(fill="x", pady=(6, 0))
        ttk.Button(cb, text="Lưu caption", command=self.save_captions).pack(side="left")
        ttk.Label(cb, text="Ví dụ: Don't let my Mom\\nsee this 😍", foreground="#666").pack(side="left", padx=8)

        # ----- danh sach video -----
        right = ttk.Frame(body)
        body.add(right, weight=3)
        cols = ("n", "intro", "flip", "music", "said", "caption", "fx", "status")
        self.tree = ttk.Treeview(right, columns=cols, show="headings", selectmode="extended")
        for c, t, w in zip(cols, ("#", "Intro", "Sản phẩm", "Nhạc", "Lời thoại", "Caption", "Hiệu ứng", "Trạng thái"),
                           (36, 170, 90, 150, 160, 150, 180, 88)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="center" if c in ("n", "status") else "w")
        det = ttk.Frame(right)
        det.pack(side="bottom", fill="x", pady=(6, 0))
        self.said = tk.Text(det, height=4, wrap="word", font=("Segoe UI", 10), state="disabled", bg="#f4f4f4",
                            relief="flat", padx=6, pady=4)
        self.said.tag_configure("warn", foreground="#b26a00", font=("Segoe UI", 10, "bold"))
        self.said.pack(fill="x")
        self.own_row = own = ttk.Frame(det)
        ttk.Label(own, text="Caption riêng cho intro đang chọn:").pack(side="left")
        self.own = tk.StringVar()
        ttk.Entry(own, textvariable=self.own).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(own, text="Đặt", width=6, command=lambda: self.set_own(True)).pack(side="left")
        ttk.Button(own, text="Dùng lại caption chung", command=lambda: self.set_own(False)).pack(side="left", padx=(4, 0))
        self.at_row = at = ttk.Frame(det)
        at.pack(fill="x", pady=(4, 0))
        ttk.Label(at, text="Nhạc bắt đầu từ giây:").pack(side="left")
        self.at = tk.StringVar()
        e = ttk.Entry(at, textvariable=self.at, width=9)
        e.pack(side="left", padx=6)
        e.bind("<Return>", lambda _: self.set_at(True))
        ttk.Button(at, text="Đặt", width=6, command=lambda: self.set_at(True)).pack(side="left")
        ttk.Button(at, text="Để tool tự chọn", command=lambda: self.set_at(False)).pack(side="left", padx=4)
        self.b_play = ttk.Button(at, text="▶ Nghe đoạn này", command=self.play_sample)
        self.b_play.pack(side="left")
        self.talk = ttk.Combobox(at, width=19, state="readonly", values=self.TALK)
        self.talk.pack(side="right")
        self.talk.bind("<<ComboboxSelected>>", self.set_talk)
        ttk.Label(at, text="Tiếng intro:").pack(side="right", padx=(8, 4))
        ttk.Button(at, text="▶ Mở clip gốc", command=self.open_intro).pack(side="right")
        self.at_note = ttk.Label(at, foreground="#666")
        self.at_note.pack(side="left", padx=8)
        ysb = ttk.Scrollbar(right, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        ysb.pack(side="left", fill="y")
        self.tree.tag_configure("done", foreground="#1a7f37")
        self.tree.tag_configure("err", foreground="#c62828")
        self.tree.tag_configure("run", foreground="#1565c0")
        self.tree.tag_configure("warn", foreground="#b26a00")
        self.tree.tag_configure("stale", foreground="#8e24aa")
        self.tree.bind("<Button-1>", self.click_music)
        self.tree.bind("<Double-1>", self.open_selected)
        self.tree.bind("<<TreeviewSelect>>", self.show_selected)

        # ----- cach ghep -----
        mix = ttk.Frame(self, padding=(10, 2))
        mix.pack(fill="x")
        ttk.Label(mix, text="Cách ghép:").pack(side="left")
        self.mode = tk.StringVar(value=self.settings.get("mode", "cross"))
        for t, v in (("Mỗi clip sản phẩm với tất cả intro", "cross"), ("Theo cặp (mỗi đoạn intro 1 video)", "pair")):
            ttk.Radiobutton(mix, text=t, value=v, variable=self.mode, command=self.refresh).pack(side="left", padx=(0, 8))
        self.plain = tk.BooleanVar(value=self.settings.get("plain_flip", False))
        ttk.Checkbutton(mix, text="Tắt hiệu ứng phần sản phẩm", variable=self.plain,
                        command=self.refresh).pack(side="left", padx=10)

        ttk.Label(mix, text="Cắt tối đa").pack(side="left", padx=(10, 0))
        self.segs = tk.IntVar(value=self.settings.get("max_segs", 10))
        ttk.Spinbox(mix, from_=1, to=50, width=4, textvariable=self.segs, state="readonly",
                    command=self.refresh).pack(side="left", padx=4)
        ttk.Label(mix, text="đoạn intro từ mỗi clip dài").pack(side="left")

        # ----- tuy chon + nut -----
        opt = ttk.Frame(self, padding=(10, 2))
        opt.pack(fill="x")
        ttk.Label(opt, text="Khung intro:").pack(side="left")
        # "frame" thay cho "fit" cu: ai dang de mac dinh cu ("full") thi chuyen sang tu dong
        self.fit = tk.StringVar(value=self.settings.get("frame") or
                                ("crop" if self.settings.get("fit") == "crop" else "auto"))
        ttk.Radiobutton(opt, text="Tự động", value="auto", variable=self.fit).pack(side="left")
        ttk.Radiobutton(opt, text="Giữ nguyên khung", value="full", variable=self.fit).pack(side="left")
        ttk.Radiobutton(opt, text="Cắt theo nhân vật", value="crop", variable=self.fit).pack(side="left", padx=(0, 14))
        ttk.Label(opt, text="Âm lượng nhạc:").pack(side="left")
        self.vol = tk.DoubleVar(value=self.settings.get("volume", 1.0))
        ttk.Scale(opt, from_=0.2, to=1.5, variable=self.vol, length=120).pack(side="left")
        self.vol_lbl = ttk.Label(opt, width=5)
        self.vol_lbl.pack(side="left", padx=(2, 14))
        self.vol.trace_add("write", lambda *_: self.vol_lbl.config(text=f"{self.vol.get():.1f}x"))
        self.vol_lbl.config(text=f"{self.vol.get():.1f}x")
        self.force = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt, text="Làm lại video đã có", variable=self.force).pack(side="left")
        self.keep_logo = tk.BooleanVar(value=self.settings.get("keep_logo", False))
        ttk.Checkbutton(opt, text="Không xoá logo", variable=self.keep_logo).pack(side="left", padx=10)
        self.hook = tk.BooleanVar(value=self.settings.get("hook", False))
        ttk.Checkbutton(opt, text="Gắn hook vào video", variable=self.hook,
                        command=self.toggle_hook).pack(side="left")
        self.show_hook()

        btn = ttk.Frame(self, padding=(10, 4))
        btn.pack(fill="x")
        ttk.Button(btn, text="↻ Làm mới danh sách", command=self.refresh).pack(side="left")
        self.b_all = ttk.Button(btn, text="▶ Làm tất cả", style="Big.TButton", command=lambda: self.start(False))
        self.b_all.pack(side="left", padx=6)
        self.b_sel = ttk.Button(btn, text="▶ Làm video đã chọn", command=lambda: self.start(True))
        self.b_sel.pack(side="left")
        self.b_stop = ttk.Button(btn, text="■ Dừng sau video này", command=self.stop, state="disabled")
        self.b_stop.pack(side="left", padx=6)
        ttk.Button(btn, text="Mở thư mục video xuất",
                   command=lambda: open_path(os.path.join(self.proj.get(), "4_video_xuat"))).pack(side="right")
        ttk.Button(btn, text="Xem vùng an toàn", command=self.show_zones).pack(side="right", padx=6)

        self.prog = ttk.Progressbar(self, mode="determinate")
        self.prog.pack(fill="x", padx=10)
        self.status = ttk.Label(self, text="", padding=(10, 2))
        self.status.pack(fill="x")
        lf = ttk.Labelframe(self, text="Nhật ký", padding=4)
        lf.pack(fill="both", padx=10, pady=(0, 10))
        self.log = tk.Text(lf, height=9, font=("Consolas", 9), state="disabled", bg="#fafafa")
        self.log.pack(fill="both", expand=True)

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self.poll)
        if self.proj.get():
            self.load_project()
        self.check_tools()

    # ---------- hook ----------
    def show_hook(self):
        """An/hien cac o caption theo lua chon 'Gan hook vao video'."""
        on = self.hook.get()
        cols = self.tree["columns"]
        self.tree.config(displaycolumns=cols if on else [c for c in cols if c != "caption"])
        shown = str(self.left) in self.body.panes()
        if on and not shown:
            self.body.insert(0, self.left, weight=1)
        elif not on and shown:
            self.body.forget(self.left)
        if on:
            self.own_row.pack(fill="x", pady=(4, 0))
        else:
            self.own_row.pack_forget()

    def toggle_hook(self):
        self.show_hook()
        self.refresh()

    # ---------- du an ----------
    def check_tools(self):
        from shutil import which
        if not which("ffmpeg") or not which("ffprobe"):
            messagebox.showerror(APP_NAME, "Không tìm thấy ffmpeg/ffprobe.\n"
                                 "Hãy đặt thư mục 'ffmpeg' (chứa ffmpeg.exe, ffprobe.exe) cạnh ứng dụng.")

    def busy(self):
        return bool(self.worker and self.worker.is_alive())

    def pick_project(self):
        if self.busy():
            return messagebox.showinfo(APP_NAME, "Tool đang chạy. Chờ xong rồi đổi thư mục.")
        d = filedialog.askdirectory(initialdir=self.proj.get() or os.path.expanduser("~"))
        if d:
            self.proj.set(os.path.normpath(d))
            self.load_project()

    def make_folders(self):
        if self.busy():
            return
        d = self.proj.get()
        if not d:
            return self.pick_project()
        # du an cu da co 2_lat_lich thi dung tiep thu muc do
        names = ["2_lat_lich" if f == "2_san_pham" and os.path.isdir(os.path.join(d, "2_lat_lich"))
                 and not os.path.isdir(os.path.join(d, f)) else f for f in FOLDERS]
        for f in names:
            os.makedirs(os.path.join(d, f), exist_ok=True)
        cf = os.path.join(d, "captions.txt")
        if self.hook.get() and not os.path.exists(cf):
            open(cf, "w", encoding="utf-8").write("Don't let my Mom\\nsee this 😍\n")
        self.load_project()
        self.say("Đã tạo: " + ", ".join(names) + (", captions.txt" if self.hook.get() else ""))

    def load_project(self):
        d = self.proj.get()
        self.cap.delete("1.0", "end")
        cf = os.path.join(d, "captions.txt")
        if os.path.exists(cf):
            self.cap.insert("1.0", open(cf, encoding="utf-8-sig").read())
        self.cap.edit_modified(False)
        self.refresh()

    def save_captions(self):
        d = self.proj.get()
        if not os.path.isdir(d):
            return messagebox.showwarning(APP_NAME, "Chọn thư mục dự án trước.")
        txt = self.cap.get("1.0", "end").rstrip("\n") + "\n"
        open(os.path.join(d, "captions.txt"), "w", encoding="utf-8", newline="\n").write(txt)
        self.cap.edit_modified(False)
        self.refresh()
        self.say("Đã lưu caption." + (" Áp dụng từ lượt làm sau." if self.busy() else ""))

    def refresh(self):
        if self.busy():      # dang lam: giu nguyen danh sach, cap nhat khi xong
            self.need_refresh = True
            return
        self.need_refresh = False
        self.tree.delete(*self.tree.get_children())
        d = self.proj.get()
        if not os.path.isdir(d):
            self.jobs = []
            return
        todo = [p for p in batch_videos.intro_clips(d) if p not in self.bad and not build_video.analyzed(p)]
        songs = [p for p in batch_videos.music_files(d) if not music_pick.analyzed(p)]
        if todo or songs:    # clip moi: nghe + tim doan hay o luong rieng, xong se tu hien danh sach
            self.jobs = []
            self.set_running(True, analyzing=True)
            self.worker = threading.Thread(target=self.analyze, args=(d, todo, songs), daemon=True)
            self.worker.start()
            return
        self.jobs, missing, warn = batch_videos.plan(d, self.mode.get(), self.segs.get(), self.bad, self.hook.get())
        if self.bad:
            warn.append(f"Bỏ qua {len(self.bad)} clip intro không đọc được (xem nhật ký).")
        if missing:
            self.say("Thiếu: " + ", ".join(missing) + "  (bấm 'Tạo các thư mục con' rồi bỏ file vào)")
        else:
            left = sum(not j["done"] or j["stale"] for j in self.jobs)
            unsure = len({j["seg"]["id"] for j in self.jobs if j["seg"]["doubt"]})
            if unsure:
                warn.insert(0, f"🎧 {unsure} đoạn intro nên nghe lại.")
            cuts = len({j["seg"]["id"] for j in self.jobs})
            self.say(f"{cuts} đoạn intro → {len(self.jobs)} video, còn {left} video chưa làm. " + " ".join(warn))
        for j in self.jobs:
            done = j["done"]
            l = j["look"]
            fx = [VN.get(l["transition"], "")] + (["sản phẩm không hiệu ứng"] if self.plain.get() else
                                                  [VN_FX[l["product_overlay"]], VN_MOVE[l["product_motion"]]])
            g = j["seg"]
            where = "" if g["whole"] and not g["start"] else f" · {mmss(g['start'])}–{mmss(g['end'])}"
            tags = ("stale",) if j["stale"] else ("done",) if done else ("warn",) if g["warn"] else ()
            self.tree.insert("", "end", iid=str(j["n"]), tags=tags, values=(
                j["n"], os.path.splitext(os.path.basename(j["intro"]))[0][-22:] + where, os.path.basename(j["product"]),
                self.music_label(j), ("🎧 Nên nghe lại · " if g["doubt"] else "") + ("⚠ " if g["warn"] else "") + (g["text"] if g["voice"] else "(không có giọng nói)"),
                ("💡 " if j["tips"] else "") + ("★ " if j["own"] else "") + j["caption"].replace("\\n", " / "),
                " · ".join(x for x in fx if x) if j["known"] else "(bản cũ)",
                "Cần làm lại" if j["stale"] else "Đã có" if done else "Chưa làm"))

        self.show_selected()

    def analyze(self, project, todo, songs=()):
        bad = set()
        for k, p in enumerate(songs):
            self.q.put(("status", f"Đang tìm đoạn nhạc nổi bật {k + 1}/{len(songs)}: {os.path.basename(p)}"))
            try:
                ok = music_pick.analyze(p)["ok"]
                self.q.put(("log", f"{'Đã nghe' if ok else 'KHÔNG NGHE ĐƯỢC'} nhạc {os.path.basename(p)}\n"))
            except Exception:   # noqa: BLE001
                self.q.put(("log", traceback.format_exc()))
        for k, p in enumerate(todo):
            self.q.put(("status", f"Đang nghe và tìm đoạn hay {k + 1}/{len(todo)}: {os.path.basename(p)}"
                                  "  (clip dài có thể mất vài phút)"))
            try:
                build_video.analyze(p)
                self.q.put(("log", f"Đã phân tích {os.path.basename(p)}\n"))
            except Exception:   # noqa: BLE001
                bad.add(p)
                self.q.put(("bad", p))
                self.q.put(("log", f"KHÔNG ĐỌC ĐƯỢC {os.path.basename(p)}\n{traceback.format_exc()}"))
        self.q.put(("status", "Đang chọn đoạn intro…"))
        try:    # cat doan o luong nay (co luu lai) de giao dien khong bi dung
            jobs = batch_videos.plan(project, "pair", 999, self.bad | bad)[0]
            for k, n in Counter(os.path.basename(j["intro"]) for j in jobs).items():
                self.q.put(("log", f"{k}: {n} đoạn intro\n"))
        except Exception:   # noqa: BLE001
            self.q.put(("log", traceback.format_exc()))
        self.q.put(("analyzed",))

    def show_selected(self, _e=None):
        ids = self.tree.selection()
        self.said.config(state="normal")
        self.said.delete("1.0", "end")
        if ids and int(ids[0]) <= len(self.jobs):
            j = self.jobs[int(ids[0]) - 1]
            g = j["seg"]
            if g["warn"]:
                self.said.insert("end", "⚠ Nên xem lại trước khi đăng: " + "; ".join(g["warn"]) + "\n", "warn")
            if g["doubt"]:
                self.said.insert("end", "🎧 Nên nghe lại: " + g["doubt"] + ". Bấm “Mở clip gốc”, rồi chọn ở ô Tiếng intro.\n", "warn")
            if j["tips"]:
                self.said.insert("end", "💡 Hook có thể yếu: " + "; ".join(j["tips"]) + ".\n", "warn")
            self.said.insert("end", g["text"] if g["voice"] else "Không có giọng nói: tool sẽ tắt tiếng intro và phát nhạc.")
            self.own.set(j["caption"] if j["own"] else "")
            self.talk.current((1 if g["voice"] else 2) if j["own_voice"] else 0)
            self.show_at(j)
        else:
            self.said.insert("end", "Chọn một dòng để xem lời thoại của đoạn intro đó.")
            self.own.set("")
            self.talk.set("")
            self.show_at(None)
        self.said.config(state="disabled")

    def set_own(self, on):
        ids = self.tree.selection()
        cap = self.own.get().strip()
        if not ids or (on and not cap):
            return messagebox.showinfo(APP_NAME, "Chọn một dòng trong danh sách" + (" và gõ caption trước." if on else " trước."))
        if self.busy():
            return messagebox.showinfo(APP_NAME, "Tool đang chạy. Chờ xong rồi đổi caption.")
        batch_videos.set_own_caption(self.proj.get(), {self.jobs[int(i) - 1]["seg"]["id"] for i in ids}, cap if on else "")
        self.refresh_keep(ids)
        self.say("Đã đặt caption riêng (★). Video đã làm cần chọn lại và bấm 'Làm video đã chọn'." if on
                 else "Đã dùng lại caption chung.")

    TALK = ("Tool tự nghe", "Giữ giọng nhân vật", "Tắt tiếng intro")

    def set_talk(self, _e=None):
        """Tool nghe nham (loi bai hat thanh loi noi, hoac nguoc lai) -> nguoi dung dat lai."""
        ids, pick = self.tree.selection(), self.talk.current()
        self.talk.selection_clear()
        if not ids or self.busy():
            self.show_selected()
            return messagebox.showinfo(APP_NAME, "Tool đang chạy. Chờ xong rồi đổi tiếng intro." if ids
                                       else "Chọn một dòng trong danh sách trước.")
        batch_videos.set_own_voice(self.proj.get(), {self.jobs[int(i) - 1]["seg"]["id"] for i in ids},
                                   (None, True, False)[pick])
        self.refresh_keep(ids)
        self.say("Đã đổi tiếng intro cho mọi video dùng đoạn này. Video đã làm sẽ hiện 'Cần làm lại' nếu khác trước.")

    def open_intro(self):
        """Mo clip intro goc de nghe (video da lam co the da tat tieng)."""
        ids = self.tree.selection()
        if not ids:
            return messagebox.showinfo(APP_NAME, "Chọn một dòng trong danh sách trước.")
        open_path(self.jobs[int(ids[0]) - 1]["intro"])

    def refresh_keep(self, ids):
        """Lam moi danh sach nhung giu dong dang chon va vi tri cuon."""
        top = self.tree.yview()[0]
        self.refresh()
        if self.busy():     # dang nghe bai nhac moi, xong se chon lai
            self.keep = ids, top
            return
        self.tree.selection_set(*[i for i in ids if self.tree.exists(i)])
        self.tree.yview_moveto(top)

    # ---------- nhac tung video ----------
    def music_label(self, j):
        name = os.path.splitext(os.path.basename(j["music"]))[0]
        if not name:
            name = "Không dùng nhạc" if j["own_music"] else "(tiếng gốc)"
        at = f"{mmss(j['shown_at'])} · " if j["music"] and (j["shown_at"] or -1) >= 0 else ""
        return ("★ " if j["own_music"] else "") + at + name + "  ▾"

    def show_at(self, j):
        """O 'Nhac bat dau tu giay' cua dong dang chon."""
        if not j or not j["music"]:
            self.at.set("")
            self.at_note.config(text="Video này không dùng nhạc." if j else "")
            return
        t = j["at"] if j["own_at"] else j["shown_at"]
        self.at.set("" if t is None or t < 0 else f"{t:.1f}".replace(".", ","))
        self.at_note.config(text="Bạn tự đặt" if j["own_at"] else "Video làm bằng bản cũ: nhạc từ đầu bài"
                            if t is None else "Tool tự chọn đoạn nổi bật")

    def picked_jobs(self):
        """Cac dong dang chon co cung bai nhac voi dong dau tien."""
        js = [self.jobs[int(i) - 1] for i in self.tree.selection() if int(i) <= len(self.jobs)]
        return [j for j in js if j["music"] and j["music"] == js[0]["music"]]

    def ask_time(self, j):
        t, n = read_time(self.at.get()), music_pick.analyze(j["music"])["dur"]
        if t is None or t > n - 1:
            messagebox.showinfo(APP_NAME, f"Gõ số giây, ví dụ 45 hoặc 1:05. Bài này dài {mmss(n)}.")
            return None
        return t

    def set_at(self, on):
        if self.busy():
            return messagebox.showinfo(APP_NAME, "Tool đang chạy. Chờ xong rồi đổi đoạn nhạc.")
        ids, js = self.tree.selection(), self.picked_jobs()
        if not js:
            return messagebox.showinfo(APP_NAME, "Chọn một dòng có dùng nhạc trước.")
        t = self.ask_time(js[0]) if on else None
        if on and t is None:
            return None
        batch_videos.set_own_start(self.proj.get(), js, t)
        self.refresh_keep(ids)
        redo = sum(self.jobs[j["n"] - 1]["stale"] for j in js if j["n"] <= len(self.jobs))
        self.say((f"Nhạc bắt đầu từ {mmss(t)} cho {len(js)} video." if on else f"Tool tự chọn đoạn nhạc cho {len(js)} video.")
                 + (f" {len(ids) - len(js)} dòng dùng bài khác nên không đổi." if len(ids) > len(js) else "")
                 + (f" {redo} video đã làm cần làm lại." if redo else ""))

    def play_sample(self):
        """Nghe thu 15 giay nhac tu giay dang ghi trong o; bam lan nua de dung."""
        import winsound
        if self.sample:
            return self.stop_sample()
        js = self.picked_jobs()
        if not js:
            return messagebox.showinfo(APP_NAME, "Chọn một dòng có dùng nhạc trước.")
        t = self.ask_time(js[0])
        if t is None:
            return None
        f = os.path.join(tempfile.gettempdir(), f"pod_nghe_thu_{os.getpid()}.wav")
        try:
            music_pick.write_clip(js[0]["music"], t, 15, f)
            winsound.PlaySound(f, winsound.SND_FILENAME | winsound.SND_ASYNC)
        except (OSError, RuntimeError) as e:
            return messagebox.showwarning(APP_NAME, f"Không phát được nhạc: {e}")
        self.b_play.config(text="■ Dừng nghe")
        self.sample = f, self.after(15200, self.stop_sample)
        return None

    def stop_sample(self):
        import winsound
        f, timer = self.sample
        self.sample = None
        self.after_cancel(timer)
        winsound.PlaySound(None, 0)
        self.b_play.config(text="▶ Nghe đoạn này")
        try:
            os.remove(f)
        except OSError:
            pass

    def on_music(self, e):
        return (self.tree.identify_region(e.x, e.y) == "cell"
                and self.tree.column(self.tree.identify_column(e.x), "id") == "music")

    def click_music(self, e):
        """Bam vao o nhac -> xo danh sach bai; ap dung cho moi dong dang chon."""
        if e.state & 0x5 or not self.on_music(e):     # giu Shift/Ctrl: chon dong nhu thuong
            return None
        row = self.tree.identify_row(e.y)
        if not row:
            return None
        self.tree.focus_set()
        if row not in self.tree.selection():
            self.tree.selection_set(row)
            self.tree.focus(row)
        if self.busy():
            messagebox.showinfo(APP_NAME, "Tool đang chạy. Chờ xong rồi đổi nhạc.")
            return "break"
        m = self.music_menu(row)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()
        return "break"

    def music_menu(self, row):
        j, ids = self.jobs[int(row) - 1], self.tree.selection()
        songs = batch_videos.music_files(self.proj.get())
        now = tk.StringVar(value=("=" + os.path.basename(j["music"])) if j["own_music"] else "auto")
        m = tk.Menu(self, tearoff=0)
        m.now = now      # giu bien song cung menu
        if len(ids) > 1:
            m.add_command(label=f"Áp dụng cho {len(ids)} video đang chọn", state="disabled")
            m.add_separator()
        m.add_radiobutton(label="Tự động (xoay vòng)", variable=now, value="auto", command=lambda: self.set_music(None))
        m.add_radiobutton(label="Không dùng nhạc", variable=now, value="=", command=lambda: self.set_music(""))
        m.add_separator()
        for p in songs:
            n = os.path.basename(p)
            m.add_radiobutton(label=os.path.splitext(n)[0], variable=now, value="=" + n,
                              command=lambda n=n: self.set_music(n))
        if songs:
            m.add_separator()
            play = tk.Menu(m, tearoff=0)
            for p in songs:
                play.add_command(label=os.path.splitext(os.path.basename(p))[0], command=lambda p=p: open_path(p))
            m.add_cascade(label="Nghe thử", menu=play)
        m.add_command(label="Thêm nhạc từ máy…", command=self.add_music)
        return m

    def set_music(self, name):
        ids = self.tree.selection()
        batch_videos.set_own_music(self.proj.get(), {self.jobs[int(i) - 1]["key"] for i in ids}, name)
        self.refresh_keep(ids)
        redo = sum(self.jobs[int(i) - 1]["stale"] for i in ids if int(i) <= len(self.jobs))
        self.say(f"Đã đổi nhạc cho {len(ids)} video." +
                 (f" {redo} video đã làm trước đó cần làm lại để có nhạc mới." if redo else ""))

    def add_music(self):
        ext = " ".join("*" + x for x in batch_videos.AUDIO_EXT + batch_videos.VIDEO_EXT)
        got = filedialog.askopenfilenames(title="Chọn nhạc", filetypes=[("Nhạc", ext)])
        if not got:
            return
        d = os.path.join(self.proj.get(), "3_nhac")
        os.makedirs(d, exist_ok=True)
        names = []
        for p in got:
            stem, x = os.path.splitext(os.path.basename(p))
            to, k = os.path.join(d, stem + x), 2
            while os.path.exists(to) and not filecmp.cmp(p, to, shallow=False):
                to, k = os.path.join(d, f"{stem} ({k}){x}"), k + 1
            if not os.path.exists(to):
                shutil.copy2(p, to)
            names.append(os.path.basename(to))
        if len(names) == 1:     # them 1 bai: dung luon cho dong dang chon
            return self.set_music(names[0])
        self.refresh_keep(self.tree.selection())
        self.say(f"Đã thêm {len(names)} bài vào 3_nhac. Bấm vào ô nhạc để chọn.")

    def open_selected(self, e=None):
        if e is not None and self.on_music(e):
            return
        for iid in self.tree.selection():
            j = self.jobs[int(iid) - 1]
            open_path(j["out"] if os.path.exists(j["out"]) else j["intro"])

    def show_zones(self):
        """Ve 5 vung an toan len video da lam xong (dong dang chon) va mo anh ra xem."""
        done = [self.jobs[int(i) - 1]["out"] for i in self.tree.selection()
                if os.path.exists(self.jobs[int(i) - 1]["out"])]
        if not done:
            messagebox.showinfo(APP_NAME, "Chọn một video đã làm xong (chữ xanh) trong danh sách, rồi bấm lại.")
            return
        png = os.path.join(tempfile.gettempdir(), "PODVideoTool_vung_an_toan.png")
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            build_video.zone_preview(done[0], png)
            open_path(png)
            self.say("Đỏ = bị giao diện app che. Viền xanh dương = phần còn thấy trên bảng tin (4:5).")
        except Exception as e:     # noqa: BLE001
            messagebox.showerror(APP_NAME, f"Không vẽ được vùng an toàn:\n{e}")
        finally:
            self.config(cursor="")

    # ---------- render ----------
    def start(self, selected_only):
        if self.worker and self.worker.is_alive():
            return
        if not self.jobs and not os.path.isdir(self.proj.get()):
            return messagebox.showinfo(APP_NAME, "Chưa có video nào để làm. Kiểm tra thư mục dự án.")
        pick = set(self.tree.selection()) if selected_only else None
        if self.hook.get() and self.cap.edit_modified():
            self.save_captions()
        else:
            self.refresh()
        if self.busy():     # vua phat hien clip intro moi, dang phan tich
            return messagebox.showinfo(APP_NAME, "Có clip hoặc nhạc mới, tool đang tìm đoạn hay. Xong hãy bấm lại.")
        if not self.jobs:
            return messagebox.showinfo(APP_NAME, "Chưa có video nào để làm. Kiểm tra thư mục dự án.")
        if pick:
            pick = {i for i in pick if self.tree.exists(i)}
            self.tree.selection_set(*pick)
        if selected_only and not pick:
            return messagebox.showinfo(APP_NAME, "Chọn (bôi đen) video trong danh sách trước.")
        todo = [j for j in self.jobs if (pick is None or str(j["n"]) in pick)
                and (self.force.get() or selected_only or not j["done"] or j["stale"])]
        if not todo:
            return messagebox.showinfo(APP_NAME, "Tất cả video đã có. Tích 'Làm lại video đã có' nếu muốn làm lại.")
        extra = ["--intro-fit", self.fit.get()] + (["--keep-logo"] if self.keep_logo.get() else [])
        self.persist()
        self.stop_flag.clear()
        self.set_running(True)
        self.prog.config(maximum=len(todo), value=0)
        self.worker = threading.Thread(target=self.run_jobs, args=(self.proj.get(), todo, self.vol.get(), extra,
                                                                  self.plain.get()), daemon=True)
        self.worker.start()

    def run_jobs(self, project, todo, vol, extra, plain):
        batch_videos.clean_partial(project)
        ok = err = 0
        for k, j in enumerate(todo):
            if self.stop_flag.is_set():
                break
            self.q.put(("row", j["n"], "Đang làm…", "run"))
            self.q.put(("status", f"Video {k + 1}/{len(todo)}: {j['seg']['id']}"))
            self.q.put(("log", f"\n===== [{j['n']:02d}] {j['seg']['id']} + {os.path.basename(j['product'])} =====\n"))
            t0 = time.time()
            try:
                batch_videos.render(project, j, vol, extra, plain)
                ok += 1
                self.q.put(("row", j["n"], f"Xong ({time.time() - t0:.0f}s)", "done"))
            except BaseException as e:  # noqa: BLE001  (SystemExit tu argparse cung bat)
                err += 1
                self.q.put(("log", traceback.format_exc() if not isinstance(e, SystemExit) else str(e)))
                self.q.put(("row", j["n"], "Lỗi", "err"))
            self.q.put(("prog", k + 1))
        self.q.put(("done", ok, err))

    def stop(self):
        self.stop_flag.set()
        self.b_stop.config(state="disabled")
        self.say("Sẽ dừng sau khi xong video đang làm…")

    def set_running(self, on, analyzing=False):
        for b in (self.b_all, self.b_sel):
            b.config(state="disabled" if on else "normal")
        self.b_stop.config(state="normal" if on and not analyzing else "disabled")

    def poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "log":
                    self.append_log(m[1])
                elif m[0] == "row":
                    if self.tree.exists(str(m[1])):
                        self.tree.set(str(m[1]), "status", m[2])
                        self.tree.item(str(m[1]), tags=(m[3],))
                elif m[0] == "status":
                    self.say(m[1])
                elif m[0] == "prog":
                    self.prog.config(value=m[1])
                elif m[0] == "bad":
                    self.bad.add(m[1])
                elif m[0] == "analyzed":
                    self.worker.join(2)
                    self.set_running(False)
                    if self.keep:
                        ids, top = self.keep
                        self.keep = None
                        self.refresh()
                        self.tree.selection_set(*[i for i in ids if self.tree.exists(i)])
                        self.tree.yview_moveto(top)
                    else:
                        self.refresh()
                elif m[0] == "done":
                    self.set_running(False)
                    self.worker.join(2)
                    if self.need_refresh:
                        self.refresh()
                    self.say(f"Hoàn tất: {m[1]} video xong, {m[2]} lỗi.")
                    if m[2]:
                        messagebox.showwarning(APP_NAME, f"{m[2]} video bị lỗi. Xem nhật ký bên dưới.")
        except queue.Empty:
            pass
        self.after(150, self.poll)

    def append_log(self, s):
        s = s.replace("\r", "\n")
        self.log.config(state="normal")
        self.log.insert("end", s)
        if int(self.log.index("end-1c").split(".")[0]) > 3000:
            self.log.delete("1.0", "1000.0")
        self.log.see("end")
        self.log.config(state="disabled")

    def say(self, s):
        self.status.config(text=s)

    def persist(self):
        self.settings.update(project=self.proj.get(), frame=self.fit.get(),
                             volume=round(self.vol.get(), 2), keep_logo=self.keep_logo.get(),
                             mode=self.mode.get(), max_segs=self.segs.get(), plain_flip=self.plain.get(), hook=self.hook.get())
        save_settings(self.settings)

    def on_close(self):
        if self.worker and self.worker.is_alive() and not messagebox.askyesno(
                APP_NAME, "Tool đang chạy. Thoát sẽ huỷ việc đang làm dở. Vẫn thoát?"):
            return
        if self.sample:
            self.stop_sample()
        self.persist()
        self.destroy()
        os._exit(0)


def cli(argv):
    """PODVideoTool.exe --build <tham so build_video> [--log file]: chay khong giao dien."""
    log = "PODVideoTool_log.txt"
    if "--log" in argv:
        i = argv.index("--log")
        log = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    with open(log, "w", encoding="utf-8") as f:
        sys.stdout = sys.stderr = f
        try:
            build_video.main(argv)
            print("OK")
        except BaseException:
            traceback.print_exc()
            return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--build":
        sys.exit(cli(sys.argv[2:]))
    App().mainloop()
