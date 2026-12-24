#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Grapnel Shot Next's window for Windows: from the player's own copy of the game to the title on their PS5, in four steps.

    GrapnelNext.exe   (window/launcher.c: it starts python\\pythonw.exe -I on this file)

  1 Your game           the .nup and a folder to build in, both checked as they are chosen (next_build.py --check)
  2 Build               the title, then its shaders (next_build.py, a process of its own in a job: Stop ends all of it, and the next
                        build goes on where it stopped)
  3 Send to your PS5    over FTP (send_next.py: its own folders on the console and nothing else; the saves are copied to this PC first)
  4 Play                what to do on the console, and the console's logs brought back for a report

The builder's part is next_build.py's and the sender's send_next.py's: here are only the pages. Nothing is downloaded, and nothing is sent
anywhere but to the PS5 whose address the player types.
"""
import json
import os
import platform
import queue
import re
import subprocess
import sys
import threading
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import next_build  # noqa: E402
import send_next  # noqa: E402
import tkinter as tk  # noqa: E402
from tkinter import filedialog, messagebox, ttk  # noqa: E402

WINDOWS = os.name == "nt"
NAME = "Grapnel Shot Next"
STEPS = ("Your game", "Build", "Send to your PS5", "Play")
DARK, VIOLET, PALE, GREEN, RED, AMBER, GREY = "#1d1533", "#6b46c1", "#cfc3ee", "#1a7f37", "#b42318", "#8a5a00", "#5c5c66"
PAPER = "#ffffff"
LOG_LINES = 4000


def settings_path():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "GrapnelNext", "window.json")


def default_out():
    """A short folder on the PC's own disk when it has the room, else on the fixed disk that has the most"""
    system = (os.environ.get("SYSTEMDRIVE") or "C:") + "\\"
    if not WINDOWS:
        return os.path.expanduser("~/grapnel-next")
    import ctypes
    best, most = system, next_build.free_gb(system) or 0
    if most < next_build.NEED_GB + 15:
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            d = letter + ":\\"
            if ctypes.windll.kernel32.GetDriveTypeW(d) == 3 and (next_build.free_gb(d) or 0) > most:
                best, most = d, next_build.free_gb(d)
    return best + "GrapnelNext-Build"


def keep_awake(on):
    if WINDOWS:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (1 if on else 0))


def in_minutes(seconds):
    if seconds < 45:
        return "less than a minute"
    if seconds < 90:
        return "about a minute"
    if seconds < 5400:
        return "about %d minutes" % round(seconds / 60)
    return "about %.1f hours" % (seconds / 3600)


class Job:
    """The build's process and all it starts, in a Windows job object: ended together by Stop, or by the window's own end
    (as Grapnel Shot's builder does it, scripts/grapnel-builder/grapnel_gui.py on main)"""

    def __init__(self, cmd):
        self.handle = None
        flags = {"creationflags": 0x08000000 | 0x00004000} if WINDOWS else {"start_new_session": True}   # (no console; below normal priority)
        if WINDOWS:
            import ctypes
            from ctypes import wintypes

            class Basic(ctypes.Structure):
                _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", wintypes.DWORD), ("c", ctypes.c_size_t),
                            ("d", ctypes.c_size_t), ("e", wintypes.DWORD), ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

            class Extended(ctypes.Structure):
                _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("rest", ctypes.c_size_t * 4)]
            self.k = k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateJobObjectW.restype = wintypes.HANDLE
            k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
            k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            self.handle = k.CreateJobObjectW(None, None)
            info = Extended()
            info.basic.flags = 0x2000   # (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
            k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info))
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **flags)
        if self.handle:
            self.k.AssignProcessToJobObject(self.handle, int(self.proc._handle))

    def stop(self):
        if self.proc.poll() is None:
            if self.handle:
                self.k.TerminateJobObject(self.handle, 1)
            else:
                import signal
                os.killpg(self.proc.pid, signal.SIGTERM)


class Window:
    def __init__(self, root):
        self.root, self.events, self.job, self.busy = root, queue.Queue(), None, None
        self.log_lines, self.rows, self.checked, self.asked_check, self.error = [], [], None, 0, None
        self.stopping = threading.Event()
        self.answer = queue.Queue()
        self.console = None          # (address, what answered: on_console)
        self.done = set()
        self.updating = False   # (the build under way brings one of another version to this one)
        self.page = 0
        self.saved = self.load()
        root.title("%s %s" % (NAME, next_build.version()) if next_build.version() else NAME)
        self.nup = tk.StringVar(value=self.saved.get("nup", ""))
        self.out = tk.StringVar(value=self.saved.get("out") or default_out())
        self.ip = tk.StringVar(value=self.saved.get("ip", ""))
        self.place = tk.StringVar(value=send_next.INTERNAL)
        self.layout()
        for v in (self.nup, self.out):
            v.trace_add("write", lambda *a: self.changed())
        self.show(0)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(80, self.pump)

    # ---- what is remembered ----

    def load(self):
        try:
            with open(settings_path(), encoding="utf-8") as f:
                r = json.load(f)
            return r if isinstance(r, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self):
        self.saved.update(nup=self.nup.get(), out=self.out.get(), ip=self.ip.get())
        try:
            os.makedirs(os.path.dirname(settings_path()), exist_ok=True)
            with open(settings_path(), "w", encoding="utf-8") as f:
                json.dump(self.saved, f, indent=1)
        except OSError:
            pass

    # ---- the frame: the band, the steps, a page, the buttons ----

    def layout(self):
        r = self.root
        ui = "Segoe UI" if WINDOWS else "TkDefaultFont"
        self.f = {"title": (ui, 17, "bold"), "head": (ui, 14, "bold"), "text": (ui, 10), "bold": (ui, 10, "bold"), "small": (ui, 9)}
        self.k = k = r.winfo_fpixels("1i") / 96.0   # (the screen's scale: sizes below are for 96 dots an inch)
        r.configure(bg=PAPER)
        r.minsize(int(760 * k), int(560 * k))
        r.geometry("%dx%d" % (int(860 * k), int(640 * k)))
        style = ttk.Style()
        for s in ("TFrame", "TLabel", "TRadiobutton", "TCheckbutton"):
            style.configure(s, background=PAPER, font=self.f["text"])
        style.configure("TButton", font=self.f["text"], padding=(int(10 * k), int(3 * k)))
        style.configure("Big.Horizontal.TProgressbar", thickness=int(18 * k))
        band = tk.Frame(r, bg=DARK)
        band.pack(fill="x")
        try:
            icon = tk.PhotoImage(file=os.path.join(next_build.ROOT, "assets", "ps5", "grapnel-next", "icon0.png"))
            r.iconphoto(True, icon)
            self.icon = icon.subsample(max(1, round(icon.width() / (56 * k))))
            tk.Label(band, image=self.icon, bg=DARK).pack(side="left", padx=(int(16 * k), int(12 * k)), pady=int(10 * k))
        except tk.TclError:
            pass
        words = tk.Frame(band, bg=DARK)
        words.pack(side="left", pady=int(10 * k))
        tk.Label(words, text=NAME, font=self.f["title"], fg="white", bg=DARK).pack(anchor="w")
        tk.Label(words, text="Makes the PS5 game on this PC, from your own copy", font=self.f["text"], fg=PALE, bg=DARK).pack(anchor="w")
        self.steps = []
        row = tk.Frame(r, bg=PAPER)
        row.pack(fill="x", padx=int(18 * k), pady=(int(10 * k), 0))
        for i, name in enumerate(STEPS):
            if i:
                tk.Label(row, text="  ›  ", font=self.f["text"], fg="#b8b3c6", bg=PAPER).pack(side="left")
            lab = tk.Label(row, font=self.f["text"], bg=PAPER)
            lab.pack(side="left")
            self.steps.append(lab)
        foot = tk.Frame(r, bg="#f4f2f9")
        foot.pack(fill="x", side="bottom")
        inner = tk.Frame(foot, bg="#f4f2f9")
        inner.pack(fill="x", padx=int(16 * k), pady=int(10 * k))
        self.main = tk.Button(inner, font=self.f["bold"], fg="white", bg=VIOLET, activebackground="#553c9a", activeforeground="white",
                              disabledforeground="#e4dff2", relief="flat", bd=0, padx=int(22 * k), pady=int(6 * k), cursor="hand2",
                              command=self.main_pressed)
        self.main.pack(side="right")
        self.back = ttk.Button(inner, text="Back", command=lambda: self.show(self.page - 1))
        self.back.pack(side="right", padx=int(8 * k))
        self.details = ttk.Button(inner, text="Show details", command=self.toggle_log)
        self.details.pack(side="left")
        ttk.Button(inner, text="Copy a report", command=self.copy_report).pack(side="left", padx=int(8 * k))
        self.log_frame = tk.Frame(r, bg=PAPER)
        self.log = tk.Text(self.log_frame, height=11, wrap="none", state="disabled", font=("Consolas" if WINDOWS else "TkFixedFont", 9), relief="solid", bd=1)
        bar = ttk.Scrollbar(self.log_frame, command=self.log.yview)
        self.log.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(r)
        self.body.pack(fill="both", expand=True, padx=int(18 * k), pady=int(12 * k))
        self.width = int(800 * k)
        r.bind("<Configure>", self.resized)

    def resized(self, e):
        if e.widget is self.root and abs(e.width - 40 * self.k - self.width) > 20:
            self.width = int(e.width - 40 * self.k)
            for w in self.wraps():
                w.configure(wraplength=self.width)

    def wraps(self, top=None):
        for w in (top or self.body).winfo_children():
            if getattr(w, "wraps", False):
                yield w
            yield from self.wraps(w)

    def text(self, holder, text="", font="text", fg="#1b1b1f", pady=(0, 0)):
        w = tk.Label(holder, text=text, font=self.f[font], fg=fg, bg=PAPER, justify="left", anchor="w", wraplength=self.width)
        w.wraps = True
        w.pack(anchor="w", fill="x", pady=pady)
        return w

    def field(self, name, var, button, command, hint=""):
        self.text(self.body, name, "bold", pady=(int(10 * self.k), int(2 * self.k)))
        row = ttk.Frame(self.body)
        row.pack(fill="x")
        entry = ttk.Entry(row, textvariable=var, font=self.f["text"])
        entry.pack(side="left", fill="x", expand=True)
        b = ttk.Button(row, text=button, command=command)
        b.pack(side="left", padx=(int(8 * self.k), 0))
        if hint:
            self.text(self.body, hint, "small", GREY, pady=(int(2 * self.k), 0))
        return entry, b

    def progress(self):
        self.work = ttk.Frame(self.body)   # (a row of its own: the send's page shows it only while something is sent)
        self.work.pack(fill="x")
        self.stage = self.text(self.work, "", "bold", pady=(int(14 * self.k), int(4 * self.k)))
        self.bar = ttk.Progressbar(self.work, maximum=1000, style="Big.Horizontal.TProgressbar")
        self.bar.pack(fill="x")
        self.left = self.text(self.work, "", "text", GREY, pady=(int(4 * self.k), 0))

    def toggle_log(self):
        if self.log_frame.winfo_ismapped():
            self.log_frame.pack_forget()
            self.details.config(text="Show details")
        else:
            self.log_frame.pack(fill="both", side="bottom", padx=int(18 * self.k), pady=(0, int(8 * self.k)))
            self.details.config(text="Hide details")
            self.log.see("end")

    def show(self, page):
        self.page = page
        for w in self.body.winfo_children():
            w.destroy()
        for i, lab in enumerate(self.steps):
            now, was = i == page, i in self.done and i != page
            lab.config(text=("✓ " if was else "%d  " % (i + 1)) + STEPS[i], font=self.f["bold" if now else "text"],
                       fg=VIOLET if now else GREEN if was else "#8d8a99")
        (self.page_game, self.page_build, self.page_send, self.page_play)[page]()
        self.buttons()

    def buttons(self):
        """The main button's word and whether it can be pressed; Back"""
        self.back.config(state="normal" if self.page and not self.busy else "disabled")
        built = self.built()
        text, on = {
            0: ("Build" if self.other() is None else "Update", bool(self.checked and self.checked[1] and self.checked[0] == self.inputs()) and not self.busy),
            1: ("Stop" if self.busy == "build" else "Next" if built and not self.error else "Go on", True),
            2: ("Stop" if self.busy == "send" else "Send", self.busy == "send" or bool(built and self.console and self.console[1]) and not self.busy),
            3: ("Close", not self.busy)}[self.page]
        self.main.config(text=text, state="normal" if on else "disabled", bg=VIOLET if on else "#a99fc6")

    def main_pressed(self):
        if self.busy:
            return self.stop()
        if self.page == 0:
            self.done.add(0)
            self.save()
            self.updating = self.other() is not None
            self.show(1)
            self.build()
        elif self.page == 1:
            if self.built() and not self.error:
                self.done.add(1)
                self.show(2)
            else:
                self.build()
        elif self.page == 2:
            self.send()
        else:
            self.close()

    # ---- step 1: the game ----

    def inputs(self):
        return self.nup.get().strip(), os.path.abspath(self.out.get().strip() or ".")

    def built(self):
        """The finished build in the folder, made by this version: a new version's window does not send the build of the one before"""
        return next_build.finished(self.inputs()[1]) if self.other() is None else None

    def other(self):
        """The version that made the build in the folder, when it is not this one"""
        return next_build.made_by_another(self.inputs()[1])

    def page_game(self):
        self.text(self.body, "Which game file is yours?", "head")
        self.text(self.body, "You need your own copy of Zelda: Ocarina of Time, Nintendo Switch 2 Edition, with its update v131072, as one .nup file. "
                  "It stays on this PC and is not changed.", pady=(int(4 * self.k), 0))
        self.field("Your game file (.nup)", self.nup, "Choose…", self.pick_nup)
        self.field("The folder to build in", self.out, "Change…", self.pick_out, "An empty folder with a short name, on a fast disk with about "
                   "%d GB free." % next_build.NEED_GB)
        self.marks = ttk.Frame(self.body)
        self.marks.pack(fill="x", pady=(int(14 * self.k), 0))
        self.paint_rows()
        if self.nup.get().strip() and not (self.checked and self.checked[0] == self.inputs()):
            self.changed()

    def pick_nup(self):
        p = filedialog.askopenfilename(title="Your game file", filetypes=[("Game file", "*.nup"), ("All files", "*.*")])
        if p:
            self.nup.set(os.path.normpath(p))

    def pick_out(self):
        p = filedialog.askdirectory(title="The folder to build in")
        if p:
            self.out.set(os.path.normpath(p))

    def changed(self):
        """A field changed: checked when the typing has stopped for a moment"""
        self.checked, self.rows = None, []
        self.asked_check += 1
        n = self.asked_check
        self.buttons()
        self.root.after(500, lambda: self.check(n))

    def check(self, n):
        if n != self.asked_check or self.busy:
            return
        want = self.inputs()
        if not want[0]:
            self.paint_rows()
            return
        self.paint_rows(waiting=True)

        def work():
            try:
                rows = next_build.checks(next_build.parts(), *want)
            except Exception as e:   # (a check that breaks says so: the page must not wait for ever)
                rows = [("game", False, "The check stopped: %s" % e)]
            self.events.put(("checked", n, want, rows))
        threading.Thread(target=work, daemon=True).start()

    def on_checked(self, n, want, rows):
        for key, ok, text in rows:
            self.add_log("check: %s: %s: %s" % (key, {True: "good", None: "note"}.get(ok, "STOP"), text))
        if n == self.asked_check:
            self.rows, self.checked = rows, (want, all(ok is not False for _, ok, _ in rows))
            if self.page == 0:
                self.paint_rows()
        self.buttons()

    def paint_rows(self, waiting=False):
        for w in self.marks.winfo_children():
            w.destroy()
        if waiting:
            self.text(self.marks, "Checking your game file and this PC…", fg=GREY)
        # (all good: one line; else what needs a look first, the good ones after)
        good = bool(self.rows) and all(ok is not False for _, ok, _ in self.rows)
        for key, ok, text in sorted(self.rows, key=lambda r: {False: 0, None: 1, True: 2}[r[1]]):
            self.text(self.marks, "%s  %s" % ({True: "✓", None: "!"}.get(ok, "✗"), text), "text" if ok is not False else "bold",
                      {True: GREEN, None: AMBER}.get(ok, RED), pady=(0, int(2 * self.k)))
        if good:
            built = self.built()
            if built:
                row = ttk.Frame(self.marks)
                row.pack(anchor="w", pady=(int(10 * self.k), 0))
                tk.Label(row, text="The game is already built in this folder.", font=self.f["bold"], bg=PAPER).pack(side="left")
                ttk.Button(row, text="Send it to your PS5", command=self.skip_to_send).pack(side="left", padx=int(10 * self.k))
            elif self.other() is not None:
                was, now = self.other(), next_build.version()
                self.text(self.marks, "The game in this folder is from %s. Press Update to bring it to %s. Only what is new is built, which usually takes a "
                          "few minutes." % ("version " + was if was else "another version", "version " + now if now else "this one"), "bold",
                          pady=(int(10 * self.k), 0))

    def skip_to_send(self):
        self.save()
        self.done.update((0, 1))
        self.show(2)

    # ---- step 2: the build ----

    def page_build(self):
        self.title = self.text(self.body, "Building your game", "head")
        self.about = self.text(self.body, "", pady=(int(4 * self.k), 0))
        self.progress()
        self.result = self.text(self.body, "", pady=(int(14 * self.k), 0))
        self.paint_build()

    def paint_build(self):
        if self.page != 1:
            return
        built = self.built()
        if self.busy == "build":
            self.title.config(text="Updating your game" if self.updating else "Building your game")
            self.about.config(text=("Only what is new in this version is built, which usually takes a few minutes. " if self.updating else
                                    "This takes about half an hour on a PC with six cores and over an hour on a small one. ") +
                              "You can use the PC meanwhile: only leave this window open. If you stop, it goes on from there next time.")
        elif self.error:
            self.title.config(text="The build stopped")
            self.result.config(text=self.error, fg=RED if self.error != self.STOPPED else GREY, font=self.f["bold"])
            self.left.config(text="")
        elif built:
            self.title.config(text="Your game is built")
            self.about.config(text="Next, it goes to your PS5.")
            self.stage.config(text="")
            self.bar.config(value=1000)
            self.left.config(text="")
            self.result.config(text="✓  Everything is in %s" % self.inputs()[1], fg=GREEN)
        self.buttons()

    STOPPED = "You stopped the build. It goes on from there when you press Go on."

    def build(self):
        nup, out = self.inputs()
        self.error, self.busy = None, "build"
        python = os.path.join(os.path.dirname(sys.executable), "python.exe") if WINDOWS else sys.executable
        cmd = [python, "-I", "-u", os.path.join(HERE, "next_build.py"), "--nup", nup, "--out", out, "--events", "json"]
        self.stopping.clear()
        try:
            self.job = Job(cmd)
        except OSError as e:
            self.busy, self.error = None, "Windows did not start the build (%s). An antivirus may have blocked it: see README.txt." % e
            return self.paint_build()
        keep_awake(True)
        self.result.config(text="")
        self.stage.config(text="Starting…")
        self.bar.config(value=0)
        self.paint_build()

        def read(job):
            for raw in job.proc.stdout:
                try:
                    e = json.loads(raw)
                except ValueError:
                    e = {"type": "log", "text": raw.decode("utf-8", "replace").rstrip()}
                self.events.put(("build", e))
            self.events.put(("built", job.proc.wait()))
        threading.Thread(target=read, args=(self.job,), daemon=True).start()

    def on_build(self, e):
        kind = e.get("type")
        if kind == "progress":
            if self.page == 1:
                self.bar.config(value=int(1000 * e["overall"]))
                self.left.config(text="%d %%%s" % (int(100 * e["overall"]), ", %s left" % in_minutes(e["left"]) if e.get("left") else ""))
            return
        self.add_log("%s: %s" % (kind, e.get("text", "")) if kind != "log" else e.get("text", ""))
        if kind == "stage" and self.page == 1:
            self.stage.config(text=e["text"])
        elif kind == "error":
            self.error = e["text"]

    def on_built(self, code):
        self.busy, self.job = None, None
        keep_awake(False)
        if self.stopping.is_set():
            self.error = self.STOPPED
        elif code and not self.error:
            self.error = "The build ended without saying why (code %s). Press Go on: it goes on where it stopped." % code
        self.add_log("the build ended with %s" % code)
        self.paint_build()
        self.root.bell()

    # ---- step 3: the console ----

    def page_send(self):
        self.text(self.body, "Send it to your PS5", "head")
        self.text(self.body, "Turn the PS5 on, start its jailbreak as you always do, and close the game there if it is running. The PS5 and this PC must be on "
                  "the same network; a cable is much faster than Wi-Fi.", pady=(int(4 * self.k), 0))
        entry, self.connect_button = self.field("Your PS5's address", self.ip, "Connect", self.connect, "On the PS5: Settings, Network, View Connection Status, "
                                                "IPv4 Address. It looks like 192.168.1.20.")
        entry.bind("<Return>", lambda e: self.connect())
        self.said = self.text(self.body, "", pady=(int(10 * self.k), 0))
        self.places = ttk.Frame(self.body)
        self.places.pack(fill="x")
        self.progress()
        self.result = self.text(self.body, "", pady=(int(12 * self.k), 0))
        self.work.pack_forget()
        if self.console:
            self.on_console(*self.console)
        elif self.ip.get().strip() and not self.busy:
            self.connect()

    def connect(self):
        ip = self.ip.get().strip()
        if not ip or self.busy:
            return
        if not re.fullmatch(r"[0-9A-Za-z.:-]+", ip):
            return self.said.config(text="✗  That is not an address: it looks like 192.168.1.20.", fg=RED)
        self.console = None
        self.buttons()
        self.said.config(text="Looking for the PS5…", fg=GREY)
        self.connect_button.config(state="disabled")

        def work():
            said = []
            try:
                send_next.start_ftp(ip, send_next.FTP_PORT, next_build.parts()["kit"], said.append)
                c = send_next.Console(ip, timeout=15.0, root=os.environ.get("GRAPNEL_NEXT_TEST_ROOT", ""))
                try:
                    disks = send_next.volumes(c)
                    found = {"disks": disks, "title": send_next.title_places(c, disks)}
                finally:
                    c.close()
                self.events.put(("console", ip, found, said))
            except (OSError, EOFError, send_next.ftplib.Error, send_next.SendError) as e:
                self.events.put(("console", ip, None, said + [str(e)]))
        threading.Thread(target=work, daemon=True).start()

    def on_console(self, ip, found, said=()):
        for line in said:
            self.add_log(line)
        self.console = (ip, found)
        if self.page != 2:
            return
        self.connect_button.config(state="normal")
        for w in self.places.winfo_children():
            w.destroy()
        if not found:
            self.said.config(text="✗  The PS5 did not answer at %s. Is it on, is the jailbreak started, and is the address right? It needs an FTP server "
                             "(port 2121) or an ELF loader (port 9021), which every jailbreak has." % ip, fg=RED)
            return self.buttons()
        text = "✓  Your PS5 answers."
        if found["title"]:
            self.place.set(found["title"][0])
            text += " The game is on it already%s: this build takes its place, and your saves stay." % (
                "" if found["title"][0] == send_next.INTERNAL else ", on its extension disk")
        else:
            self.place.set(send_next.INTERNAL)
            if found["disks"]:
                self.text(self.places, "Where should the game go? It needs about 36 GB.", "bold", pady=(int(8 * self.k), 0))
                for q in [send_next.INTERNAL] + found["disks"]:
                    ttk.Radiobutton(self.places, variable=self.place, value=q, text="The PS5's own storage" if q == send_next.INTERNAL else
                                    "The extension disk (%s)" % q).pack(anchor="w")
            else:
                text += " It needs about 36 GB free on its storage."
        self.said.config(text=text, fg=GREEN)
        self.buttons()

    def send(self):
        ip, out, place = self.console[0], self.inputs()[1], self.place.get()
        nup = self.built().get("nup") or self.inputs()[0]
        self.save()
        self.stopping.clear()
        self.busy = "send"
        keep_awake(True)
        self.result.config(text="")
        self.bar.config(value=0)
        self.work.pack(fill="x", before=self.result)
        self.stage.config(text="Comparing with what is on the PS5…")
        self.connect_button.config(state="disabled")
        self.buttons()
        put = self.events.put

        def moved(done, total, rate, left, name):
            if self.stopping.is_set():
                raise send_next.SendError("stopped")
            put(("sending", done, total, rate, left, name))

        def work():
            send_next.Progress.hook = moved
            log = lambda line: put(("line", str(line)))  # noqa: E731
            made, state = next_build.made(out), os.path.join(out, "ps5")
            try:
                if not os.path.isfile(nup):
                    raise send_next.SendError("your game file is no longer at %s" % nup)
                c = send_next.Console(ip, root=os.environ.get("GRAPNEL_NEXT_TEST_ROOT", ""))
                try:
                    with open(next_build.SETTINGS, encoding="utf-8") as f:
                        settings = f.read()
                    p = send_next.plan(c, made, place, nup, None, settings=settings, sent=send_next.last_settings(state, ip))
                    if p["title_there"]:
                        put(("ask", "The game is already on your PS5", "Replace it with this build?\n\nYour saves stay on the PS5, and a copy of them is "
                             "kept on this PC first. Close the game on the PS5 before you go on."))
                        if not self.answer.get():
                            raise send_next.SendError("stopped")
                    send_next.backup_saves(c, state, p["saves"], log)
                    sent = send_next.send(c, made, state, ip, p, log)
                    put(("stage", "Checking what arrived…"))
                    bad, _ = send_next.verify(c, made, p, sent)
                    put(("sent", None if not bad else "Some files did not arrive whole:\n" + "\n".join(bad[:6])))
                finally:
                    c.close()
            except (OSError, EOFError, send_next.ftplib.Error, send_next.SendError) as e:
                log("send: %r" % e)
                put(("sent", send_next.in_words(e)))
            finally:
                send_next.Progress.hook = None
        threading.Thread(target=work, daemon=True).start()

    def on_sending(self, done, total, rate, left, name):
        if self.page != 2:
            return
        self.bar.config(value=int(1000 * done / total) if total else 1000)
        what = "your game file" if name.endswith("/game.nup") else "the graphics" if "shader-cache" in name or "hookshot_p" in name else "the game"
        self.stage.config(text="Sending " + what)
        self.left.config(text="%.1f of %.1f GB, %.0f MB a second, %s left" % (done / 1e9, total / 1e9, rate / 1e6, in_minutes(left)))

    def on_sent(self, error):
        self.busy = None
        keep_awake(False)
        self.connect_button.config(state="normal")
        self.work.pack_forget()
        if error:
            stopped = "stopped" in error and self.stopping.is_set() or error == "stopped"
            locked = "eboot.bin" in error or "553" in error or "550" in error
            self.add_log("send: " + error)
            text = "You stopped. Press Send to go on from there." if stopped else "✗  %s\n\n%sPress Send to go on: what arrived is not sent again." % (
                error, "Is the game still open on the PS5? Close it there first. " if locked else "")
            self.result.config(text=text, fg=GREY if stopped else RED)
            self.buttons()
        else:
            self.add_log("send: done, everything arrived whole")
            self.done.update((0, 1, 2))
            self.show(3)
        self.root.bell()

    # ---- step 4: play ----

    def page_play(self):
        self.text(self.body, "It is on your PS5", "head")
        for n, text in enumerate((
                "In about a minute, Grapnel Shot Next appears on the PS5's home screen: ShadowMountPlus adds it. If it does not, start ShadowMountPlus again.",
                "Start it. Its first menu asks who plays and has the settings; then press Play. The first start takes a little longer than the later ones.",
                "Too slow in the towns or in Hyrule Field? In the game: pause, System, Longshot Options, Upscaler: MAKO is the fastest. A render "
                "resolution of 75 % is faster again.")):
            self.text(self.body, "%d.  %s" % (n + 1, text), pady=(int(8 * self.k), 0))
        self.text(self.body, "If something is wrong", "bold", pady=(int(18 * self.k), int(4 * self.k)))
        self.text(self.body, "This fetches the game's logs from the PS5 into one zip file, to attach to a report. No saves and nothing of the game are in it.")
        row = ttk.Frame(self.body)
        row.pack(anchor="w", pady=(int(6 * self.k), 0))
        self.logs_button = ttk.Button(row, text="Get the PS5's logs", command=self.fetch_logs)
        self.logs_button.pack(side="left")
        ttk.Button(row, text="Open the build folder", command=lambda: self.open(self.inputs()[1])).pack(side="left", padx=int(8 * self.k))
        self.result = self.text(self.body, "", pady=(int(10 * self.k), 0))
        self.text(self.body, "Everything this made comes from your own game: do not share it. Once you play, the folder \"work\" in the build folder may be "
                  "deleted to free space; the next build then takes longer.", "small", GREY, pady=(int(18 * self.k), 0))

    def open(self, path):
        if WINDOWS and os.path.isdir(path):
            os.startfile(path)

    def fetch_logs(self):
        ip, state = self.ip.get().strip(), os.path.join(self.inputs()[1], "ps5")
        self.logs_button.config(state="disabled")
        self.result.config(text="Fetching the logs…", fg=GREY)

        def work():
            try:
                said = []
                send_next.start_ftp(ip, send_next.FTP_PORT, next_build.parts()["kit"], said.append)
                c = send_next.Console(ip, root=os.environ.get("GRAPNEL_NEXT_TEST_ROOT", ""))
                try:
                    folder = send_next.fetch_logs(c, state, said.append)
                finally:
                    c.close()
                path = folder + ".zip"
                with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                    for n in sorted(os.listdir(folder)):
                        z.write(os.path.join(folder, n), n)
                self.events.put(("logs", path, None))
            except (OSError, EOFError, send_next.ftplib.Error, send_next.SendError) as e:
                self.events.put(("logs", None, send_next.in_words(e)))
        threading.Thread(target=work, daemon=True).start()

    def on_logs(self, path, error):
        self.add_log("logs: %s" % (path or error))
        if self.page == 3:
            self.logs_button.config(state="normal")
            self.result.config(text="✓  The logs are in %s" % path if path else "✗  %s" % error, fg=GREEN if path else RED)

    # ---- the log and the report ----

    def add_log(self, line):
        line = self.hide_names(time.strftime("%H:%M:%S ") + line)
        self.log_lines.append(line)
        if len(self.log_lines) > LOG_LINES:
            del self.log_lines[:LOG_LINES // 4]
        self.log.config(state="normal")
        self.log.insert("end", line + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > LOG_LINES:
            self.log.delete("1.0", "%d.0" % (LOG_LINES // 4))
        self.log.config(state="disabled")
        self.log.see("end")

    @staticmethod
    def hide_names(text):
        """A line without the player's name: their Windows folder and their account"""
        for name in (os.path.expanduser("~"), os.path.expanduser("~").replace("\\", "/")):
            text = text.replace(name, "<home>")
        user = os.environ.get("USERNAME") or ""
        return re.sub(r"(?i)(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(user), "<name>", text) if len(user) > 2 else text

    def copy_report(self):
        r, gb = next_build.read_record(self.inputs()[1]), next_build.memory_gb()
        head = ["%s %s" % (NAME, next_build.version() or "(a checkout)"), "Windows: %s" % platform.platform(),
                "processors: %s, memory: %s GB" % (os.cpu_count(), round(gb) if gb else "?"), "step: %s%s" % (STEPS[self.page], ", at work" if self.busy else ""),
                "title: %s" % json.dumps(r.get("title")), "shaders: %s" % json.dumps(r.get("shaders")), "error: %s" % (self.error or "none")]
        head += ["%s: %s" % ({True: "good", None: "note"}.get(ok, "STOP"), text) for _, ok, text in self.rows]
        text = self.hide_names("\n".join(head)) + "\n\n" + "\n".join(self.log_lines[-150:])
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        messagebox.showinfo(NAME, "The report is copied. Paste it (Ctrl+V) where you ask for help. Your name and your folders' names are taken out; look it over "
                            "before you send it.")

    # ---- the events, the end ----

    def stop(self):
        if self.busy == "build":
            if messagebox.askyesno(NAME, "Stop the build? What is done is kept: it goes on from there next time.") and self.job:
                self.stopping.set()
                self.job.stop()
        else:
            self.stopping.set()
            self.stage.config(text="Stopping…")

    def pump(self):
        end = time.time() + 0.05
        while time.time() < end:
            try:
                e = self.events.get_nowait()
            except queue.Empty:
                break
            kind, rest = e[0], e[1:]
            if kind == "line":
                self.add_log(*rest)
            elif kind == "stage":
                if self.page == 2:
                    self.stage.config(text=rest[0])
            elif kind == "ask":
                self.answer.put(messagebox.askyesno(*rest))
            else:
                getattr(self, "on_" + kind)(*rest)
        self.root.after(80, self.pump)

    def close(self):
        if self.busy and not messagebox.askyesno(NAME, "Work is still going on. Stop it and close? It goes on from there next time."):
            return
        self.stopping.set()
        if self.job:
            self.job.stop()
        self.save()
        self.root.destroy()


def main():
    if WINDOWS:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GrapnelNext.Builder")
        except (OSError, AttributeError):
            pass
    root = tk.Tk()

    def broken(*what):
        import traceback
        text = "".join(traceback.format_exception(*what))
        try:
            with open(os.path.join(os.path.dirname(settings_path()), "window-error.txt"), "w", encoding="utf-8") as f:
                f.write(text)
        except OSError:
            pass
        messagebox.showerror(NAME, "This window met an error of its own. Please report it:\n\n" + text[-1200:])
    root.report_callback_exception = broken
    window = Window(root)
    return root, window


if __name__ == "__main__":
    main()[0].mainloop()
