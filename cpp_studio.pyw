#!/usr/bin/env python3
"""
C++ Studio - a lightweight C++ IDE with a Visual Studio look & feel.

Features
  * Visual Studio style dark / light themes, syntax colouring, line numbers,
    current-line + bracket highlighting, auto-indent, auto-close brackets
  * Tabbed editor, Find / Replace (regex), Go to line, comment toggle, zoom
  * g++ build (Debug / Release), clickable error & warning list
  * Run with an interactive console (stdin / stdout / stderr)
  * File input / output: stdin from file / Input tab / console,
    stdout to console / file / both
  * Format Document (clang-format "Microsoft" style if installed, otherwise a
    built-in re-indenter)

Requirements: Python 3.8+ with tkinter, and g++ on PATH (or set in Tools > Options).
Run:          python cpp_studio.py [file.cpp ...]
"""
import bisect
import codecs
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import traceback

try:
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import filedialog, messagebox, simpledialog, ttk
except ImportError:  # pragma: no cover
    print("tkinter is missing. On Debian/Ubuntu: sudo apt install python3-tk")
    sys.exit(1)

APP = "C++ Studio"
IS_WIN = os.name == "nt"
APP_ID = "CppStudio.IDE.1"   # Windows taskbar identity (lets you pin it as its own app)


def resource_path(name):
    """Find a bundled file both when run as a script and when frozen by PyInstaller."""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


def set_app_identity():
    """Must run before the first window is created."""
    if not IS_WIN:
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


SETTINGS_PATH = os.path.join(os.path.expanduser("~"), ".cpp_studio.json")
INDENT = "    "
CPP_EXT = {".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".hh", ".hxx", ".ipp", ".inl"}
SRC_EXT = {".cpp", ".cc", ".cxx", ".c"}

TEMPLATE = """#include <iostream>

int main() {
    std::cout << "Hello, World!\\n";
    return 0;
}
"""

DEFAULTS = {
    "gpp": "g++",
    "std": "c++17",
    "config": "Debug",
    "wall": True,
    "static": False,
    "extra": "",
    "theme": "dark",
    "font_size": 12,
    "wrap": False,
    "stdin_mode": "console",      # console | tab | file
    "stdin_file": "input.txt",
    "stdout_mode": "console",     # console | file | both
    "stdout_file": "output.txt",
    "recent": [],
    "geometry": "1280x800",
}

# --------------------------------------------------------------------------- #
# Themes (colours follow Visual Studio's Dark+ / Light+ palettes)
# --------------------------------------------------------------------------- #
THEMES = {
    "dark": dict(
        bg="#1e1e1e", fg="#d4d4d4", sel="#264f78", sel_inactive="#3a3d41",
        curline="#2a2d2e", bracket="#3b4a3b", gutter_fg="#858585",
        gutter_cur="#c6c6c6", comment="#6a9955", string="#ce9178",
        keyword="#569cd6", type="#4ec9b0", function="#dcdcaa",
        number="#b5cea8", preproc="#c586c0", macro="#bd63c5",
        err_bg="#5a1d1d", warn_bg="#4d4119", chrome="#2d2d30",
        panel_bg="#1e1e1e", ui_fg="#cccccc", border="#3f3f46",
        tab_bg="#2d2d30", tab_sel_fg="#ffffff", btn="#3c3c3c",
        btn_hover="#505050", scroll="#424242", scroll_hover="#686868",
        status_bg="#007acc", status_run="#ca5100", status_fg="#ffffff",
        err_fg="#f48771", warn_fg="#cca700", ok_fg="#89d185",
        note_fg="#75beff", inp_fg="#9cdcfe", run_btn="#0e7a0d",
    ),
    "light": dict(
        bg="#ffffff", fg="#000000", sel="#add6ff", sel_inactive="#e5ebf1",
        curline="#f3f3f3", bracket="#c8e0f4", gutter_fg="#237893",
        gutter_cur="#0b216f", comment="#008000", string="#a31515",
        keyword="#0000ff", type="#267f99", function="#795e26",
        number="#098658", preproc="#af00db", macro="#af00db",
        err_bg="#ffd6d6", warn_bg="#fff2b3", chrome="#eeeef2",
        panel_bg="#ffffff", ui_fg="#1e1e1e", border="#cccedb",
        tab_bg="#dddddd", tab_sel_fg="#000000", btn="#e1e1e6",
        btn_hover="#d0d0d8", scroll="#c2c3c9", scroll_hover="#9d9da1",
        status_bg="#007acc", status_run="#ca5100", status_fg="#ffffff",
        err_fg="#c72e0f", warn_fg="#795e00", ok_fg="#107c10",
        note_fg="#0451a5", inp_fg="#0451a5", run_btn="#107c10",
    ),
}

SYNTAX_TAGS = ("comment", "string", "keyword", "type", "function", "number",
               "preproc", "macro")

KEYWORDS = set("""alignas alignof asm auto break case catch class concept const
consteval constexpr constinit const_cast continue co_await co_return co_yield
decltype default delete do dynamic_cast else enum explicit export extern final
for friend goto if inline mutable namespace new noexcept operator override
private protected public register reinterpret_cast requires return sizeof
static static_assert static_cast struct switch template this thread_local throw
try typedef typeid typename union using virtual volatile while and or not xor
true false nullptr NULL""".split())
TYPES = set("""bool char char8_t char16_t char32_t double float int long short
signed unsigned void wchar_t size_t ssize_t ptrdiff_t int8_t int16_t int32_t
int64_t uint8_t uint16_t uint32_t uint64_t string string_view vector map set
unordered_map unordered_set multimap multiset pair array deque list stack queue
priority_queue bitset optional variant tuple shared_ptr unique_ptr weak_ptr
istream ostream iostream ifstream ofstream fstream stringstream istringstream
ostringstream FILE""".split())

TOKEN_RE = re.compile(r'''
 (?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))
|(?P<rawstr>R"(?P<delim>[^()\s\\]{0,16})\(.*?\)(?P=delim)")
|(?P<string>(?:u8|u|U|L)?"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)
|(?P<include>^[ \t]*\#[ \t]*include[ \t]*(?:<[^>\n]*>|"[^"\n]*"))
|(?P<preproc>^[ \t]*\#[ \t]*\w*)
|(?P<number>\b(?:0[xX][0-9a-fA-F']+|0[bB][01']+|\d[\d']*(?:\.\d*)?(?:[eE][+-]?\d+)?)[uUlLfFzZ]*\b|\.\d+(?:[eE][+-]?\d+)?[fF]?)
|(?P<word>[A-Za-z_]\w*)
''', re.X | re.S | re.M)

DIAG_RE = re.compile(
    r'^(?P<file>.+?):(?P<line>\d+):(?:(?P<col>\d+):)?\s*'
    r'(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.*)$')
LINK_RE = re.compile(r'(undefined reference to .*|multiple definition of .*|'
                     r'cannot find -l.*)$')


# --------------------------------------------------------------------------- #
# Helpers (pure functions - easy to test)
# --------------------------------------------------------------------------- #
def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            s.update(json.load(f))
    except (OSError, ValueError):
        pass
    return s


def save_settings(s):
    try:
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
    except OSError:
        pass


def read_text_file(path):
    with open(path, "rb") as f:
        data = f.read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            txt = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    crlf = b"\r\n" in data
    return txt.replace("\r\n", "\n").replace("\r", "\n"), crlf


def tokenize(src):
    """Yield (tag, start, end) for every coloured token in src."""
    prev_word = ""
    for m in TOKEN_RE.finditer(src):
        kind = m.lastgroup
        s, e = m.start(), m.end()
        if kind == "comment":
            yield "comment", s, e
        elif kind in ("string", "rawstr"):
            yield "string", s, e
        elif kind == "include":
            p = re.search(r'[<"]', m.group()).start()
            yield "preproc", s, s + p
            yield "string", s + p, e
        elif kind == "preproc":
            yield "preproc", s, e
        elif kind == "number":
            yield "number", s, e
        elif kind == "word":
            w = m.group()
            tag = None
            if w in KEYWORDS:
                tag = "keyword"
            elif w in TYPES or prev_word in ("class", "struct", "enum", "union",
                                              "namespace", "typename"):
                tag = "type"
            else:
                nxt = src[e:e + 80].lstrip(" \t")
                if nxt.startswith("::"):
                    tag = "type"
                elif nxt.startswith("("):
                    tag = "function"
                elif len(w) > 1 and w.isupper():
                    tag = "macro"
            prev_word = w
            if tag:
                yield tag, s, e


def _strip_code(line):
    line = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
    line = re.sub(r"'(?:\\.|[^'\\])*'", "''", line)
    line = re.sub(r'/\*.*?\*/', '', line)
    return re.sub(r'//.*', '', line)


def reindent(src, unit=INDENT):
    """Small brace/paren based re-indenter used when clang-format is absent."""
    out, depth, paren, in_block, pending = [], 0, 0, False, False
    for raw in src.split("\n"):
        line = raw.strip()
        if in_block:
            out.append(unit * depth + (" " + line if line.startswith("*") else raw.rstrip()))
            if "*/" in line:
                in_block = False
            continue
        if not line:
            out.append("")
            continue
        if line.startswith("#"):
            out.append(line)
            continue
        code = _strip_code(line).strip()
        if "/*" in code:
            code = code[:code.index("/*")].strip()
            in_block = True
        n = 0
        while n < len(code) and code[n] in "})]":
            n += 1
        lead = code[:n]
        ind = max(0, depth - lead.count("}")) + max(0, paren - lead.count(")") - lead.count("]"))
        if re.match(r"(public|private|protected)\s*:(?!:)", code):
            ind = max(0, ind - 1)
        if pending and not code.startswith("{"):
            ind += 1
        out.append(unit * ind + line)
        depth = max(0, depth + code.count("{") - code.count("}"))
        paren = max(0, paren + code.count("(") + code.count("[") - code.count(")") - code.count("]"))
        pending = bool(re.match(
            r'(?:\}\s*)?(?:else\s+if|if|for|while)\b.*\)\s*$|(?:\}\s*)?else\s*$', code))
    return "\n".join(out)


_CLANG_EXE = []


def clang_format(src):
    if not _CLANG_EXE:
        _CLANG_EXE.append(shutil.which("clang-format"))
    exe = _CLANG_EXE[0]
    if not exe:
        return None
    try:
        p = subprocess.run(
            [exe, "--style={BasedOnStyle: Microsoft, IndentWidth: 4, ColumnLimit: 0}"],
            input=src, capture_output=True, text=True, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
        return p.stdout if p.returncode == 0 and p.stdout else None
    except (OSError, subprocess.SubprocessError):
        return None


def find_gpp(configured):
    if configured and configured != "g++" and os.path.isfile(configured):
        return configured
    found = shutil.which(configured or "g++") or shutil.which("g++")
    if found:
        return found
    if IS_WIN:
        for p in (r"C:\msys64\ucrt64\bin\g++.exe", r"C:\msys64\mingw64\bin\g++.exe",
                  r"C:\mingw64\bin\g++.exe", r"C:\MinGW\bin\g++.exe",
                  r"C:\Program Files\mingw-w64\mingw64\bin\g++.exe"):
            if os.path.isfile(p):
                return p
    return None


def pick_font(root):
    avail = set(tkfont.families(root))
    for f in ("Cascadia Mono", "Cascadia Code", "Consolas", "JetBrains Mono",
              "DejaVu Sans Mono", "Menlo", "Liberation Mono", "Courier New"):
        if f in avail:
            return f
    return "TkFixedFont"


# --------------------------------------------------------------------------- #
# Editor widget
# --------------------------------------------------------------------------- #
class Editor(ttk.Frame):
    def __init__(self, app, path=None, text="", crlf=None):
        super().__init__(app.editor_nb)
        self.app = app
        self.path = path
        self.crlf = IS_WIN if crlf is None else crlf
        self.title_name = None
        self._after = None
        self._gpend = False
        ext = os.path.splitext(path)[1].lower() if path else ".cpp"
        self.is_cpp = ext in CPP_EXT or path is None

        f = app.font
        self.text = tk.Text(self, wrap="word" if app.s["wrap"] else "none", undo=True,
                            maxundo=-1, autoseparators=True, borderwidth=0,
                            highlightthickness=0, padx=6, pady=2, insertwidth=2,
                            font=f, tabs=(f.measure(INDENT),), spacing1=1, spacing3=1)
        self.gutter = tk.Canvas(self, width=52, highlightthickness=0, borderwidth=0)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=self._yscroll, xscrollcommand=self.hbar.set)
        self.gutter.grid(row=0, column=0, sticky="ns")
        self.text.grid(row=0, column=1, sticky="nsew")
        self.vbar.grid(row=0, column=2, sticky="ns")
        self.hbar.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        for tag in ("curline", "errline", "warnline", "bracket") + SYNTAX_TAGS:
            self.text.tag_configure(tag)

        self.text.insert("1.0", text)
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.text.mark_set("insert", "1.0")

        t = self.text
        t.bind("<KeyPress>", self._on_keypress, add="+")
        t.bind("<KeyRelease>", self._on_move)
        t.bind("<ButtonRelease-1>", self._on_move)
        t.bind("<Return>", self._on_return)
        t.bind("<KP_Enter>", self._on_return)
        t.bind("<Tab>", self._on_tab)
        t.bind("<Shift-Tab>", self._on_shift_tab)
        try:
            t.bind("<ISO_Left_Tab>", self._on_shift_tab)
        except tk.TclError:
            pass
        t.bind("<<Modified>>", self._on_modified)
        for ev in ("<<Paste>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            t.bind(ev, lambda e: self.schedule(), add="+")
        t.bind("<Configure>", lambda e: self.request_gutter())
        t.bind("<Control-MouseWheel>", self._wheel_zoom)
        t.bind("<Control-Button-4>", lambda e: (app.zoom(1), "break")[1])
        t.bind("<Control-Button-5>", lambda e: (app.zoom(-1), "break")[1])
        for seq, fn in app.shortcuts().items():
            t.bind(seq, lambda e, fn=fn: (fn(), "break")[1])

        self.apply_theme(app.theme)
        self.highlight()

    # ---- theme -------------------------------------------------------- #
    def apply_theme(self, th):
        t = self.text
        t.configure(background=th["bg"], foreground=th["fg"], insertbackground=th["fg"],
                    selectbackground=th["sel"], selectforeground=th["fg"],
                    inactiveselectbackground=th["sel_inactive"])
        for tag in SYNTAX_TAGS:
            t.tag_configure(tag, foreground=th[tag])
        t.tag_configure("curline", background=th["curline"])
        t.tag_configure("errline", background=th["err_bg"])
        t.tag_configure("warnline", background=th["warn_bg"])
        t.tag_configure("bracket", background=th["bracket"])
        t.tag_raise("sel")
        self.gutter.configure(background=th["bg"])
        self.redraw_gutter()

    def update_tabs(self):
        self.text.configure(tabs=(self.app.font.measure(INDENT),))

    # ---- content ------------------------------------------------------ #
    def get_text(self):
        return self.text.get("1.0", "end-1c")

    def set_text(self, s):
        pos = self.text.index("insert")
        self.text.edit_separator()
        self.text.delete("1.0", "end-1c")
        self.text.insert("1.0", s)
        self.text.edit_separator()
        try:
            self.text.mark_set("insert", pos)
        except tk.TclError:
            self.text.mark_set("insert", "1.0")
        self.schedule(10)

    @property
    def display_name(self):
        return os.path.basename(self.path) if self.path else self.title_name

    # ---- highlighting ------------------------------------------------- #
    def schedule(self, delay=120):
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(delay, self._do_update)

    def _do_update(self):
        self._after = None
        self.highlight()
        self.update_cursor()

    def highlight(self):
        t = self.text
        for tag in SYNTAX_TAGS:
            t.tag_remove(tag, "1.0", "end")
        if not self.is_cpp:
            return
        src = self.get_text()
        starts = [0] + [m.end() for m in re.finditer("\n", src)]

        def idx(off):
            ln = bisect.bisect_right(starts, off) - 1
            return "%d.%d" % (ln + 1, off - starts[ln])

        ranges = {k: [] for k in SYNTAX_TAGS}
        for tag, s, e in tokenize(src):
            ranges[tag].extend((idx(s), idx(e)))
        for tag, r in ranges.items():
            for i in range(0, len(r), 2000):
                t.tag_add(tag, *r[i:i + 2000])

    def clear_markers(self):
        self.text.tag_remove("errline", "1.0", "end")
        self.text.tag_remove("warnline", "1.0", "end")

    # ---- cursor / brackets / gutter ----------------------------------- #
    def _on_move(self, e=None):
        self.update_cursor()
        self.schedule()

    def update_cursor(self):
        t = self.text
        t.tag_remove("curline", "1.0", "end")
        t.tag_add("curline", "insert linestart", "insert lineend+1c")
        self.match_bracket()
        self.request_gutter()
        self.app.on_cursor(self)

    def match_bracket(self):
        t = self.text
        t.tag_remove("bracket", "1.0", "end")
        opens, closes = "([{", ")]}"
        c1 = t.get("insert", "insert+1c")
        c0 = t.get("insert-1c", "insert")
        if c1 and c1 in opens:
            pos, ch, fwd = "insert", c1, True
        elif c0 and c0 in closes:
            pos, ch, fwd = "insert-1c", c0, False
        elif c0 and c0 in opens:
            pos, ch, fwd = "insert-1c", c0, True
        elif c1 and c1 in closes:
            pos, ch, fwd = "insert", c1, False
        else:
            return
        pos = t.index(pos)
        other = closes[opens.index(ch)] if fwd else opens[closes.index(ch)]
        depth = 0
        if fwd:
            chunk = t.get(pos, "%s+20000c" % pos)
            for i, c in enumerate(chunk):
                if c == ch:
                    depth += 1
                elif c == other:
                    depth -= 1
                    if depth == 0:
                        t.tag_add("bracket", pos, "%s+1c" % pos)
                        t.tag_add("bracket", "%s+%dc" % (pos, i), "%s+%dc" % (pos, i + 1))
                        return
        else:
            chunk = t.get("%s-20000c" % pos, "%s+1c" % pos)
            n = len(chunk)
            for i in range(n - 1, -1, -1):
                c = chunk[i]
                if c == ch:
                    depth += 1
                elif c == other:
                    depth -= 1
                    if depth == 0:
                        back = n - 1 - i
                        t.tag_add("bracket", pos, "%s+1c" % pos)
                        t.tag_add("bracket", "%s-%dc" % (pos, back), "%s-%dc+1c" % (pos, back))
                        return

    def _yscroll(self, a, b):
        self.vbar.set(a, b)
        self.request_gutter()

    def request_gutter(self):
        if not self._gpend:
            self._gpend = True
            self.after_idle(self.redraw_gutter)

    def redraw_gutter(self):
        self._gpend = False
        g, t, th = self.gutter, self.text, self.app.theme
        g.delete("all")
        last = int(t.index("end-1c").split(".")[0])
        w = self.app.font.measure("0") * max(3, len(str(last))) + 24
        if int(float(g.cget("width"))) != w:
            g.configure(width=w)
        cur = int(t.index("insert").split(".")[0])
        i = t.index("@0,0")
        for _ in range(600):
            d = t.dlineinfo(i)
            if d is None:
                break
            ln = int(i.split(".")[0])
            g.create_text(w - 12, d[1], anchor="ne", text=str(ln), font=self.app.font,
                          fill=th["gutter_cur"] if ln == cur else th["gutter_fg"])
            nxt = t.index("%s+1line" % i)
            if int(nxt.split(".")[0]) <= ln:
                break
            i = nxt

    def _wheel_zoom(self, e):
        self.app.zoom(1 if e.delta > 0 else -1)
        return "break"

    def _on_modified(self, e=None):
        self.app.update_tab_title(self)

    # ---- typing helpers ------------------------------------------------ #
    def _on_keypress(self, e):
        ch = e.char
        if not ch or not ch.isprintable() or not self.is_cpp:
            return None
        t = self.text
        pairs = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
        nxt = t.get("insert", "insert+1c")
        if ch in ")]}\"'" and nxt == ch and not t.tag_ranges("sel"):
            t.mark_set("insert", "insert+1c")
            return "break"
        if ch == "}":
            before = t.get("insert linestart", "insert")
            if before and not before.strip() and before.endswith(INDENT):
                t.delete("insert-%dc" % len(INDENT), "insert")
            return None
        if ch in pairs:
            if t.tag_ranges("sel"):
                a, b = t.index("sel.first"), t.index("sel.last")
                t.insert(b, pairs[ch])
                t.insert(a, ch)
                return "break"
            prev = t.get("insert-1c", "insert")
            if ch in "\"'" and (prev.isalnum() or prev == "\\"):
                return None
            if nxt and nxt not in " \t\n)]};,":
                return None
            t.insert("insert", ch + pairs[ch])
            t.mark_set("insert", "insert-1c")
            return "break"
        return None

    def _on_return(self, e):
        t = self.text
        if t.tag_ranges("sel"):
            t.delete("sel.first", "sel.last")
        line = t.get("insert linestart", "insert")
        indent = re.match(r"[ \t]*", line).group()
        before = line.rstrip()
        after = t.get("insert", "insert lineend")
        extra = ""
        if self.is_cpp and (before.endswith("{") or (
                before.endswith(":") and re.match(r"\s*(case\b|default\b|public|private|protected)", before))):
            extra = INDENT
        elif self.is_cpp and re.match(r"\s*(?:\}\s*)?(?:else\s+if|if|for|while)\b.*\)$|\s*else$", before):
            extra = INDENT
        if before.endswith("{") and after.lstrip().startswith("}"):
            t.insert("insert", "\n" + indent + extra + "\n" + indent)
            t.mark_set("insert", "insert-1l lineend")
        else:
            t.insert("insert", "\n" + indent + extra)
        t.see("insert")
        self.schedule(30)
        self.update_cursor()
        return "break"

    def _line_range(self):
        t = self.text
        if t.tag_ranges("sel"):
            a = int(t.index("sel.first").split(".")[0])
            bidx = t.index("sel.last")
            b = int(bidx.split(".")[0])
            if bidx.endswith(".0") and b > a:
                b -= 1
        else:
            a = b = int(t.index("insert").split(".")[0])
        return a, b

    def _on_tab(self, e):
        t = self.text
        if t.tag_ranges("sel"):
            a, b = self._line_range()
            for ln in range(a, b + 1):
                t.insert("%d.0" % ln, INDENT)
        else:
            col = int(t.index("insert").split(".")[1])
            t.insert("insert", " " * (len(INDENT) - col % len(INDENT)))
        self.schedule(30)
        return "break"

    def _on_shift_tab(self, e):
        t = self.text
        a, b = self._line_range()
        for ln in range(a, b + 1):
            head = t.get("%d.0" % ln, "%d.0+%dc" % (ln, len(INDENT)))
            n = len(head) - len(head.lstrip(" "))
            if n == 0 and head.startswith("\t"):
                n = 1
            if n:
                t.delete("%d.0" % ln, "%d.0+%dc" % (ln, n))
        self.schedule(30)
        return "break"

    def toggle_comment(self):
        t = self.text
        a, b = self._line_range()
        lines = [t.get("%d.0" % ln, "%d.0 lineend" % ln) for ln in range(a, b + 1)]
        nonempty = [l for l in lines if l.strip()]
        if not nonempty:
            return
        if all(l.lstrip().startswith("//") for l in nonempty):
            for ln, l in zip(range(a, b + 1), lines):
                if l.strip():
                    p = l.index("//")
                    n = 3 if l[p:p + 3] == "// " else 2
                    t.delete("%d.%d" % (ln, p), "%d.%d" % (ln, p + n))
        else:
            col = min(len(l) - len(l.lstrip()) for l in nonempty)
            for ln, l in zip(range(a, b + 1), lines):
                if l.strip():
                    t.insert("%d.%d" % (ln, col), "// ")
        self.schedule(30)

    def duplicate_line(self):
        t = self.text
        a, b = self._line_range()
        block = t.get("%d.0" % a, "%d.0 lineend" % b)
        t.insert("%d.0 lineend" % b, "\n" + block)
        self.schedule(30)


# --------------------------------------------------------------------------- #
# Find / Replace dialog
# --------------------------------------------------------------------------- #
class FindDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Find and Replace")
        self.resizable(False, False)
        self.transient(app)
        self.find_var = tk.StringVar()
        self.repl_var = tk.StringVar()
        self.case_var = tk.BooleanVar(value=False)
        self.regex_var = tk.BooleanVar(value=False)
        self.msg = tk.StringVar()
        f = ttk.Frame(self, padding=10)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Find:").grid(row=0, column=0, sticky="w", pady=3)
        self.e_find = ttk.Entry(f, textvariable=self.find_var, width=38)
        self.e_find.grid(row=0, column=1, columnspan=3, sticky="ew", padx=6)
        ttk.Label(f, text="Replace:").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(f, textvariable=self.repl_var, width=38).grid(row=1, column=1, columnspan=3, sticky="ew", padx=6)
        ttk.Checkbutton(f, text="Match case", variable=self.case_var).grid(row=2, column=1, sticky="w")
        ttk.Checkbutton(f, text="Regular expression", variable=self.regex_var).grid(row=2, column=2, columnspan=2, sticky="w")
        b = ttk.Frame(f)
        b.grid(row=3, column=0, columnspan=4, pady=(8, 0), sticky="e")
        ttk.Button(b, text="Previous", command=lambda: self.find(True)).pack(side="left", padx=2)
        ttk.Button(b, text="Next", command=self.find).pack(side="left", padx=2)
        ttk.Button(b, text="Replace", command=self.replace).pack(side="left", padx=2)
        ttk.Button(b, text="Replace All", command=self.replace_all).pack(side="left", padx=2)
        ttk.Label(f, textvariable=self.msg).grid(row=4, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.e_find.bind("<Return>", lambda e: self.find())
        self.bind("<Escape>", lambda e: self.withdraw())
        self.protocol("WM_DELETE_WINDOW", self.withdraw)

    def show(self):
        ed = self.app.current()
        if ed and ed.text.tag_ranges("sel"):
            sel = ed.text.get("sel.first", "sel.last")
            if "\n" not in sel:
                self.find_var.set(sel)
        self.deiconify()
        self.lift()
        self.e_find.focus_set()
        self.e_find.select_range(0, "end")

    def _flags(self):
        return 0 if self.case_var.get() else re.IGNORECASE

    def find(self, backwards=False):
        ed = self.app.current()
        pat = self.find_var.get()
        if not ed or not pat:
            return False
        t = ed.text
        if t.tag_ranges("sel"):
            start = t.index("sel.first") if backwards else t.index("sel.last")
        else:
            start = t.index("insert")
        cnt = tk.IntVar()
        try:
            pos = t.search(pat, start, backwards=backwards, nocase=not self.case_var.get(),
                           regexp=self.regex_var.get(), count=cnt)
        except tk.TclError as ex:
            self.msg.set("Invalid pattern: %s" % ex)
            return False
        if not pos:
            self.msg.set("No matches found")
            return False
        end = "%s+%dc" % (pos, max(cnt.get(), 0))
        t.tag_remove("sel", "1.0", "end")
        t.tag_add("sel", pos, end)
        t.mark_set("insert", pos if backwards else end)
        t.see(pos)
        self.msg.set("")
        ed.update_cursor()
        return True

    def replace(self):
        ed = self.app.current()
        if not ed:
            return
        t = ed.text
        pat, rep = self.find_var.get(), self.repl_var.get()
        if t.tag_ranges("sel") and pat:
            sel = t.get("sel.first", "sel.last")
            try:
                if self.regex_var.get():
                    ok = re.fullmatch(pat, sel, self._flags() | re.S) is not None
                    new = re.sub(pat, rep, sel, count=1, flags=self._flags() | re.S) if ok else None
                else:
                    ok = sel == pat if self.case_var.get() else sel.lower() == pat.lower()
                    new = rep if ok else None
            except re.error as ex:
                self.msg.set("Invalid pattern: %s" % ex)
                return
            if new is not None:
                a = t.index("sel.first")
                t.delete("sel.first", "sel.last")
                t.insert(a, new)
                t.mark_set("insert", "%s+%dc" % (a, len(new)))
        self.find()

    def replace_all(self):
        ed = self.app.current()
        pat, rep = self.find_var.get(), self.repl_var.get()
        if not ed or not pat:
            return
        src = ed.get_text()
        try:
            if self.regex_var.get():
                new, n = re.subn(pat, rep, src, flags=self._flags() | re.M)
            else:
                new, n = re.subn(re.escape(pat), lambda m: rep, src, flags=self._flags())
        except re.error as ex:
            self.msg.set("Invalid pattern: %s" % ex)
            return
        if n:
            ed.set_text(new)
        self.msg.set("%d replacement(s)" % n)


# --------------------------------------------------------------------------- #
# Main application
# --------------------------------------------------------------------------- #
class App(tk.Tk):
    def _maximize_window(self):
        """Maximize the main IDE window reliably across Tk platforms."""
        try:
            self.state("zoomed")
            return
        except tk.TclError:
            pass
        try:
            self.attributes("-zoomed", True)
            return
        except tk.TclError:
            pass
        # Fallback for window managers that do not expose a maximize state.
        try:
            self.update_idletasks()
            width, height = self.winfo_screenwidth(), self.winfo_screenheight()
            self.geometry("%dx%d+0+0" % (width, height))
        except tk.TclError:
            pass

    def _apply_icon(self):
        """Window / taskbar icon for the main window and every dialog."""
        try:
            if IS_WIN:
                ico = resource_path("icon.ico")
                if os.path.exists(ico):
                    self.iconbitmap(default=ico)  # default= also covers Find, Options, ...
            else:
                png = resource_path("icon.png")   # Linux / macOS: plain Tk, no Pillow needed
                if os.path.exists(png):
                    self._icon_img = tk.PhotoImage(file=png)
                    self.iconphoto(True, self._icon_img)
        except Exception:
            pass

    def __init__(self, files=()):
        set_app_identity()
        # className sets WM_CLASS on Linux so the taskbar can match the .desktop launcher
        super().__init__(**({} if IS_WIN else {"className": "CppStudio"}))
        self._apply_icon()
        if IS_WIN:
            try:
                import ctypes
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                pass
        self.title(APP)
        self.minsize(900, 600)
        self.s = load_settings()
        self.geometry(self.s.get("geometry") or "1280x800")
        # Start maximized on every platform; apply after Tk has created the window.
        self.after_idle(self._maximize_window)
        self.theme = THEMES.get(self.s["theme"], THEMES["dark"])
        self.ui_q = queue.Queue()
        self.con_buf = []
        self.proc = None
        self.untitled = 0
        self.editors = []
        self.last_cwd = os.getcwd()
        self.find_dlg = None
        self.gpp_version = "g++ not found"

        fam = pick_font(self)
        self.font = tkfont.Font(family=fam, size=self.s["font_size"])
        self.small_font = tkfont.Font(family=fam, size=10)
        self.style = ttk.Style(self)
        self.style.theme_use("clam")

        self.v_theme = tk.StringVar(value=self.s["theme"])
        self.v_wrap = tk.BooleanVar(value=self.s["wrap"])
        self.v_stdin = tk.StringVar(value=self.s["stdin_mode"])
        self.v_stdout = tk.StringVar(value=self.s["stdout_mode"])
        self.v_config = tk.StringVar(value=self.s["config"])
        self.v_in = tk.StringVar()

        self.build_menu()
        self.build_toolbar()
        self.build_body()
        self.build_status()
        self.apply_theme()

        for p in files:
            self.open_path(os.path.abspath(p))
        if not self.editors:
            self.new_file()

        for seq, fn in self.shortcuts(global_only=True).items():
            self.bind_all(seq, lambda e, fn=fn: (fn(), "break")[1])
        self.protocol("WM_DELETE_WINDOW", self.on_exit)
        self.after(30, self.pump)
        threading.Thread(target=self._detect_gpp, daemon=True).start()

    # ------------------------------------------------------------------ #
    # Shortcuts
    # ------------------------------------------------------------------ #
    def shortcuts(self, global_only=False):
        g = {
            "<Control-n>": self.new_file, "<Control-o>": self.open_file,
            "<Control-s>": self.save, "<Control-S>": self.save_as,
            "<Control-w>": self.close_current, "<Control-g>": self.goto_line,
            "<F5>": self.build_run, "<Control-F5>": self.run_only,
            "<Shift-F5>": self.stop, "<F7>": self.build,
            "<Control-equal>": lambda: self.zoom(1), "<Control-plus>": lambda: self.zoom(1),
            "<Control-minus>": lambda: self.zoom(-1), "<Control-0>": lambda: self.zoom(0),
        }
        if global_only:
            return g
        e = dict(g)
        e.update({
            "<Control-f>": self.show_find, "<Control-h>": self.show_find,
            "<Control-slash>": self.toggle_comment, "<Control-d>": self.duplicate_line,
            "<Control-a>": self.select_all, "<Control-y>": self.redo,
            "<Alt-Shift-F>": self.format_document,
        })
        return e

    # ------------------------------------------------------------------ #
    # UI construction
    # ------------------------------------------------------------------ #
    def build_menu(self):
        mb = tk.Menu(self, tearoff=0)
        self.menus = [mb]

        def menu(label, items):
            m = tk.Menu(mb, tearoff=0)
            self.menus.append(m)
            for it in items:
                if it is None:
                    m.add_separator()
                else:
                    m.add_command(label=it[0], accelerator=it[2] if len(it) > 2 else "",
                                  command=it[1])
            mb.add_cascade(label=label, menu=m)
            return m

        file_menu = menu("File", [
            ("New", self.new_file, "Ctrl+N"), ("Open...", self.open_file, "Ctrl+O"), None,
            ("Save", self.save, "Ctrl+S"), ("Save As...", self.save_as, "Ctrl+Shift+S"),
            ("Save All", self.save_all), None,
            ("Close Tab", self.close_current, "Ctrl+W"), ("Exit", self.on_exit, "Alt+F4")])
        self.recent_menu = tk.Menu(file_menu, tearoff=0)
        self.menus.append(self.recent_menu)
        file_menu.insert_cascade(2, label="Recent Files", menu=self.recent_menu)
        self.refresh_recent()

        menu("Edit", [
            ("Undo", self.undo, "Ctrl+Z"), ("Redo", self.redo, "Ctrl+Y"), None,
            ("Cut", lambda: self.ev("<<Cut>>"), "Ctrl+X"),
            ("Copy", lambda: self.ev("<<Copy>>"), "Ctrl+C"),
            ("Paste", lambda: self.ev("<<Paste>>"), "Ctrl+V"),
            ("Select All", self.select_all, "Ctrl+A"), None,
            ("Find and Replace...", self.show_find, "Ctrl+F"),
            ("Go To Line...", self.goto_line, "Ctrl+G"), None,
            ("Toggle Line Comment", self.toggle_comment, "Ctrl+/"),
            ("Duplicate Line", self.duplicate_line, "Ctrl+D"),
            ("Format Document", self.format_document, "Shift+Alt+F")])

        menu("Build", [
            ("Build", self.build, "F7"), ("Build and Run", self.build_run, "F5"),
            ("Run Without Building", self.run_only, "Ctrl+F5"),
            ("Stop", self.stop, "Shift+F5"), None, ("Clean", self.clean)])

        io = tk.Menu(mb, tearoff=0)
        self.menus.append(io)
        sub_in = tk.Menu(io, tearoff=0)
        self.menus.append(sub_in)
        for label, val in (("Interactive console", "console"),
                           ("Input tab (bottom panel)", "tab"), ("From file", "file")):
            sub_in.add_radiobutton(label=label, value=val, variable=self.v_stdin,
                                   command=self.io_changed)
        sub_out = tk.Menu(io, tearoff=0)
        self.menus.append(sub_out)
        for label, val in (("Console only", "console"), ("File only", "file"),
                           ("Console and file", "both")):
            sub_out.add_radiobutton(label=label, value=val, variable=self.v_stdout,
                                    command=self.io_changed)
        io.add_cascade(label="Standard input (stdin)", menu=sub_in)
        io.add_cascade(label="Standard output (stdout)", menu=sub_out)
        io.add_separator()
        io.add_command(label="Choose input file...", command=self.choose_in)
        io.add_command(label="Choose output file...", command=self.choose_out)
        io.add_separator()
        io.add_command(label="Open input file in editor", command=lambda: self.open_io("stdin_file"))
        io.add_command(label="Open output file in editor", command=lambda: self.open_io("stdout_file"))
        io.add_command(label="Load input file into Input tab", command=self.load_input_tab)
        io.add_command(label="Save Input tab to input file", command=self.save_input_tab)
        mb.add_cascade(label="File I/O", menu=io)

        view = tk.Menu(mb, tearoff=0)
        self.menus.append(view)
        view.add_radiobutton(label="Dark theme", value="dark", variable=self.v_theme, command=self.theme_changed)
        view.add_radiobutton(label="Light theme", value="light", variable=self.v_theme, command=self.theme_changed)
        view.add_separator()
        view.add_checkbutton(label="Word wrap", variable=self.v_wrap, command=self.wrap_changed)
        view.add_separator()
        view.add_command(label="Zoom In", accelerator="Ctrl++", command=lambda: self.zoom(1))
        view.add_command(label="Zoom Out", accelerator="Ctrl+-", command=lambda: self.zoom(-1))
        view.add_command(label="Reset Zoom", accelerator="Ctrl+0", command=lambda: self.zoom(0))
        mb.add_cascade(label="View", menu=view)

        menu("Tools", [("Options...", self.show_options)])
        menu("Help", [("Keyboard Shortcuts", self.show_help), ("About", self.show_about)])
        self.config(menu=mb)

    def build_toolbar(self):
        self.toolbar = ttk.Frame(self, padding=(6, 4))
        self.toolbar.pack(fill="x")
        B = ttk.Button
        B(self.toolbar, text="New", command=self.new_file).pack(side="left", padx=2)
        B(self.toolbar, text="Open", command=self.open_file).pack(side="left", padx=2)
        B(self.toolbar, text="Save", command=self.save).pack(side="left", padx=2)
        B(self.toolbar, text="Save All", command=self.save_all).pack(side="left", padx=2)
        ttk.Separator(self.toolbar, orient="vertical").pack(side="left", fill="y", padx=8)
        cb = ttk.Combobox(self.toolbar, textvariable=self.v_config, values=("Debug", "Release"),
                          width=8, state="readonly")
        cb.pack(side="left", padx=2)
        cb.bind("<<ComboboxSelected>>", lambda e: self.config_changed())
        self.v_std = tk.StringVar(value=self.s["std"])
        sc = ttk.Combobox(self.toolbar, textvariable=self.v_std, width=7, state="readonly",
                          values=("c++11", "c++14", "c++17", "c++20", "c++23", "gnu++17", "gnu++20"))
        sc.pack(side="left", padx=2)
        sc.bind("<<ComboboxSelected>>", lambda e: self.config_changed())
        ttk.Separator(self.toolbar, orient="vertical").pack(side="left", fill="y", padx=8)
        B(self.toolbar, text="\u25b6  Build & Run (F5)", style="Run.TButton",
          command=self.build_run).pack(side="left", padx=2)
        B(self.toolbar, text="Build (F7)", command=self.build).pack(side="left", padx=2)
        B(self.toolbar, text="\u25a0  Stop", command=self.stop).pack(side="left", padx=2)
        ttk.Separator(self.toolbar, orient="vertical").pack(side="left", fill="y", padx=8)
        B(self.toolbar, text="Format", command=self.format_document).pack(side="left", padx=2)
        B(self.toolbar, text="Find", command=self.show_find).pack(side="left", padx=2)

    def build_body(self):
        self.paned = ttk.PanedWindow(self, orient="vertical")
        self.paned.pack(fill="both", expand=True)
        self.editor_nb = ttk.Notebook(self.paned)
        self.editor_nb.bind("<<NotebookTabChanged>>", self.on_tab_changed)
        self.editor_nb.bind("<Button-2>", self.on_tab_middle)
        # drag a tab left/right to reorder
        self._drag_tab = None
        self._drag = None
        self.editor_nb.bind("<ButtonPress-1>", self.on_tab_press, add="+")
        self.editor_nb.bind("<B1-Motion>", self.on_tab_drag, add="+")
        self.editor_nb.bind("<ButtonRelease-1>", self.on_tab_release, add="+")
        self.paned.add(self.editor_nb, weight=4)

        self.bottom = ttk.Notebook(self.paned)
        self.paned.add(self.bottom, weight=1)

        # Console tab
        cf = ttk.Frame(self.bottom)
        self.console = self._make_text(cf, state="disabled", wrap="word")
        bar = ttk.Frame(cf, padding=(6, 3))
        bar.pack(side="bottom", fill="x")
        ttk.Label(bar, text="stdin \u25b8").pack(side="left")
        self.in_entry = ttk.Entry(bar, textvariable=self.v_in)
        self.in_entry.pack(side="left", fill="x", expand=True, padx=6)
        self.in_entry.bind("<Return>", self.send_input)
        self.in_entry.bind("<Control-d>", lambda e: (self.send_eof(), "break")[1])
        ttk.Button(bar, text="Send", command=self.send_input).pack(side="left", padx=2)
        ttk.Button(bar, text="Send EOF", command=self.send_eof).pack(side="left", padx=2)
        ttk.Button(bar, text="Clear", command=self.con_clear).pack(side="left", padx=2)
        self._pack_text(self.console, cf)
        self.bottom.add(cf, text="Console")

        # Input tab
        inf = ttk.Frame(self.bottom)
        self.input_text = self._make_text(inf, wrap="none", undo=True)
        self._pack_text(self.input_text, inf)
        self.bottom.add(inf, text="Input")

        # Build output
        bf = ttk.Frame(self.bottom)
        self.build_text = self._make_text(bf, state="disabled", wrap="none")
        self._pack_text(self.build_text, bf)
        self.bottom.add(bf, text="Build Output")

        # Problems
        self.prob_frame = ttk.Frame(self.bottom)
        cols = ("sev", "line", "col", "msg", "file")
        self.tree = ttk.Treeview(self.prob_frame, columns=cols, show="headings", selectmode="browse")
        for c, w, txt in (("sev", 80, "Severity"), ("line", 60, "Line"), ("col", 50, "Col"),
                          ("msg", 700, "Description"), ("file", 220, "File")):
            self.tree.heading(c, text=txt)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "msg"))
        vs = ttk.Scrollbar(self.prob_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.on_problem_open)
        self.tree.bind("<Return>", self.on_problem_open)
        self.bottom.add(self.prob_frame, text="Problems")

    def _make_text(self, parent, **kw):
        t = tk.Text(parent, borderwidth=0, highlightthickness=0, padx=8, pady=4,
                    font=self.small_font, **kw)
        return t

    def _pack_text(self, t, parent):
        sb = ttk.Scrollbar(parent, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)

    def build_status(self):
        self.status = tk.Frame(self, height=24)
        self.status.pack(fill="x", side="bottom")
        self.st_msg = tk.Label(self.status, text="Ready", anchor="w", padx=10)
        self.st_msg.pack(side="left")
        self.st_right = tk.Label(self.status, text="", anchor="e", padx=10)
        self.st_right.pack(side="right")
        self.st_pos = tk.Label(self.status, text="Ln 1, Col 1", padx=10)
        self.st_pos.pack(side="right")
        self.update_status_right()

    def update_status_right(self):
        self.st_right.configure(
            text="Spaces: 4   UTF-8   C++   %s   %s   %s" % (
                self.s["std"], self.s["config"], self.gpp_version))

    def set_status(self, msg):
        self.st_msg.configure(text=msg)

    def set_busy(self, busy):
        th = self.theme
        bg = th["status_run"] if busy else th["status_bg"]
        self.status.configure(bg=bg)
        for w in (self.st_msg, self.st_right, self.st_pos):
            w.configure(bg=bg, fg=th["status_fg"])

    # ------------------------------------------------------------------ #
    # Theme
    # ------------------------------------------------------------------ #
    def apply_theme(self):
        th, st = self.theme, self.style
        st.theme_use("clam")
        st.configure(".", background=th["chrome"], foreground=th["ui_fg"],
                     fieldbackground=th["panel_bg"], bordercolor=th["border"],
                     lightcolor=th["chrome"], darkcolor=th["chrome"],
                     troughcolor=th["bg"], focuscolor=th["chrome"],
                     selectbackground=th["sel"], selectforeground=th["ui_fg"])
        st.configure("TNotebook", background=th["chrome"], borderwidth=0, tabmargins=(2, 4, 2, 0))
        st.configure("TNotebook.Tab", background=th["tab_bg"], foreground=th["ui_fg"],
                     padding=(14, 5), borderwidth=0)
        st.map("TNotebook.Tab", background=[("selected", th["bg"])],
               foreground=[("selected", th["tab_sel_fg"])])
        st.configure("Treeview", background=th["panel_bg"], fieldbackground=th["panel_bg"],
                     foreground=th["ui_fg"], borderwidth=0, rowheight=22)
        st.map("Treeview", background=[("selected", th["sel"])],
               foreground=[("selected", th["ui_fg"])])
        st.configure("Treeview.Heading", background=th["chrome"], foreground=th["ui_fg"], relief="flat")
        st.configure("TButton", background=th["btn"], foreground=th["ui_fg"],
                     padding=(10, 4), borderwidth=0, relief="flat")
        st.map("TButton", background=[("active", th["btn_hover"])])
        st.configure("Run.TButton", background=th["run_btn"], foreground="#ffffff")
        st.map("Run.TButton", background=[("active", th["run_btn"])])
        st.configure("TScrollbar", background=th["scroll"], troughcolor=th["bg"],
                     borderwidth=0, arrowsize=12)
        st.map("TScrollbar", background=[("active", th["scroll_hover"])])
        st.configure("TEntry", fieldbackground=th["panel_bg"], foreground=th["ui_fg"],
                     insertcolor=th["ui_fg"])
        st.configure("TCombobox", fieldbackground=th["panel_bg"], background=th["btn"],
                     foreground=th["ui_fg"], arrowcolor=th["ui_fg"])
        st.map("TCombobox", fieldbackground=[("readonly", th["btn"])],
               foreground=[("readonly", th["ui_fg"])])
        self.option_add("*TCombobox*Listbox.background", th["panel_bg"])
        self.option_add("*TCombobox*Listbox.foreground", th["ui_fg"])
        self.configure(background=th["chrome"])
        for m in self.menus:
            try:
                m.configure(background=th["chrome"], foreground=th["ui_fg"],
                            activebackground=th["sel"], activeforeground=th["ui_fg"],
                            selectcolor=th["ui_fg"])
            except tk.TclError:
                pass
        for t in (self.console, self.input_text, self.build_text):
            t.configure(background=th["panel_bg"], foreground=th["fg"],
                        insertbackground=th["fg"], selectbackground=th["sel"],
                        selectforeground=th["fg"])
        for tag, key in (("out", "fg"), ("err", "err_fg"), ("inp", "inp_fg"),
                         ("sys", "gutter_fg"), ("ok", "ok_fg"), ("error", "err_fg"),
                         ("warning", "warn_fg"), ("note", "note_fg"), ("file", "string")):
            for t in (self.console, self.build_text):
                t.tag_configure(tag, foreground=th[key])
        self.tree.tag_configure("error", foreground=th["err_fg"])
        self.tree.tag_configure("warning", foreground=th["warn_fg"])
        self.tree.tag_configure("note", foreground=th["note_fg"])
        for ed in self.editors:
            ed.apply_theme(th)
        self.set_busy(self.proc is not None)

    def theme_changed(self):
        self.s["theme"] = self.v_theme.get()
        self.theme = THEMES[self.s["theme"]]
        self.apply_theme()

    def wrap_changed(self):
        self.s["wrap"] = self.v_wrap.get()
        for ed in self.editors:
            ed.text.configure(wrap="word" if self.s["wrap"] else "none")

    def zoom(self, d):
        size = 12 if d == 0 else max(6, min(40, int(self.font.cget("size")) + d))
        self.font.configure(size=size)
        self.s["font_size"] = size
        for ed in self.editors:
            ed.update_tabs()
            ed.redraw_gutter()

    # ------------------------------------------------------------------ #
    # UI queue / threads
    # ------------------------------------------------------------------ #
    def call_ui(self, fn, *args):
        self.ui_q.put((fn, args))

    def pump(self):
        try:
            while True:
                fn, args = self.ui_q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass
        if self.con_buf:
            items = self.con_buf[:]
            del self.con_buf[:len(items)]
            merged = []
            for tag, txt in items:
                if merged and merged[-1][0] == tag:
                    merged[-1][1] += txt
                else:
                    merged.append([tag, txt])
            for tag, txt in merged:
                self.con_write(txt, tag)
        self.after(30, self.pump)

    def _detect_gpp(self):
        gpp = find_gpp(self.s["gpp"])
        ver = "g++ not found"
        if gpp:
            try:
                p = subprocess.run([gpp, "--version"], capture_output=True, text=True, timeout=10,
                                   creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
                first = (p.stdout or "").splitlines()[0] if p.stdout else "g++"
                m = re.search(r"(\d+\.\d+\.\d+)", first)
                ver = "g++ " + (m.group(1) if m else "")
            except (OSError, subprocess.SubprocessError):
                ver = "g++ error"
        self.gpp_version = ver
        self.call_ui(self.update_status_right)

    # ------------------------------------------------------------------ #
    # Tabs / files
    # ------------------------------------------------------------------ #
    # ---- drag & drop reordering of editor tabs ------------------------- #
    # ttk.Notebook cannot report tab rectangles, so we hit-test the tab strip once
    # when a drag starts. While dragging, a "ghost" copy of the tab follows the
    # pointer smoothly and a blue bar shows where the tab will land; the tab is
    # moved once, on release (no flicker, works with tabs of different widths).
    def _tab_at(self, x, y):
        try:
            i = self.editor_nb.index("@%d,%d" % (x, y))
            return i if i >= 0 else None
        except (tk.TclError, ValueError):
            return None

    def _tab_geometry(self):
        """Return (top, bottom, [(left, right) per tab]) of the tab strip, or None."""
        nb = self.editor_nb
        n = len(nb.tabs())
        ys = [y for y in range(0, 90) if self._tab_at(15, y) is not None]
        if not ys or n == 0:
            return None
        top, bottom = min(ys), max(ys)
        ymid = (top + bottom) // 2
        edges = {}
        for x in range(nb.winfo_width()):
            i = self._tab_at(x, ymid)
            if i is None:
                if len(edges) == n:
                    break          # past the last tab
                continue
            lo, hi = edges.get(i, (x, x))
            edges[i] = (min(lo, x), max(hi, x))
        if len(edges) != n:
            return None
        return top, bottom, [edges[i] for i in range(n)]

    @staticmethod
    def _drop_slot(boxes, x):
        """Insertion slot 0..n: number of tabs whose centre is left of x."""
        return sum(1 for lo, hi in boxes if (lo + hi) / 2.0 < x)

    def on_tab_press(self, e):
        self._drag_tab = self._tab_at(e.x, e.y)
        self._drag = None
        self._drag_x0 = e.x

    def on_tab_drag(self, e):
        if self._drag_tab is None:
            return
        nb = self.editor_nb
        d = self._drag
        if d is None:
            # ignore tiny movements so a normal click only selects the tab
            if abs(e.x - self._drag_x0) < 6 or len(nb.tabs()) < 2:
                return
            geo = self._tab_geometry()
            if geo is None or self._drag_tab >= len(geo[2]):
                self._drag_tab = None
                return
            top, bottom, boxes = geo
            lo, hi = boxes[self._drag_tab]
            th = self.theme
            ghost = tk.Label(nb, text=nb.tab(self._drag_tab, "text"), bg=th["bg"],
                             fg=th["tab_sel_fg"], bd=1, relief="solid",
                             highlightthickness=0, anchor="center")
            mark = tk.Frame(nb, bg=th["status_bg"], width=3, height=bottom - top + 1)
            d = self._drag = dict(top=top, bottom=bottom, boxes=boxes, ghost=ghost,
                                  mark=mark, off=self._drag_x0 - lo, w=hi - lo + 1,
                                  target=self._drag_tab)
            ghost.place(x=lo, y=top, width=d["w"], height=bottom - top + 1)
            ghost.lift()
            nb.configure(cursor="hand2")
        boxes = d["boxes"]
        # ghost follows the pointer, kept inside the window
        gx = max(0, min(e.x - d["off"], max(0, nb.winfo_width() - d["w"])))
        d["ghost"].place_configure(x=gx)
        # where would it land?
        inside = -30 <= e.y <= d["bottom"] + 60
        slot = self._drop_slot(boxes, e.x)
        target = slot - 1 if slot > self._drag_tab else slot
        if not inside:                      # released outside the strip = cancel
            d["target"] = None
            d["mark"].place_forget()
            return
        d["target"] = target
        if target == self._drag_tab:        # would land where it already is
            d["mark"].place_forget()
            return
        if slot == 0:
            mx = boxes[0][0]
        elif slot >= len(boxes):
            mx = boxes[-1][1] + 1
        else:
            mx = boxes[slot][0]
        d["mark"].place(x=max(0, mx - 1), y=d["top"])
        d["mark"].lift()

    def on_tab_release(self, e):
        d, drag = self._drag, self._drag_tab
        self._drag = None
        self._drag_tab = None
        if d is None:
            return
        try:
            d["ghost"].destroy()
            d["mark"].destroy()
            self.editor_nb.configure(cursor="")
            tabs = self.editor_nb.tabs()
            tgt = d["target"]
            if tgt is not None and drag is not None and tgt != drag and 0 <= drag < len(tabs):
                w = tabs[drag]
                self.editor_nb.insert(min(tgt, len(tabs) - 1), w)
                self.editor_nb.select(w)
            # keep self.editors in exactly the same order as the visible tabs
            order = [self.nametowidget(t) for t in self.editor_nb.tabs()]
            self.editors[:] = [w for w in order if w in self.editors]
        except (tk.TclError, KeyError):
            pass

    def current(self):
        try:
            sel = self.editor_nb.select()
            return self.nametowidget(sel) if sel else None
        except (tk.TclError, KeyError):
            return None

    def add_editor(self, ed):
        self.editors.append(ed)
        self.editor_nb.add(ed, text=ed.display_name)
        self.editor_nb.select(ed)
        self.update_tab_title(ed)
        ed.text.focus_set()

    def new_file(self):
        self.untitled += 1
        ed = Editor(self, None, TEMPLATE)
        ed.title_name = "Untitled%d.cpp" % self.untitled
        self.add_editor(ed)

    def open_file(self):
        paths = filedialog.askopenfilenames(
            title="Open", filetypes=[("C/C++ and text files", "*.cpp *.cc *.cxx *.c *.h *.hpp *.hh *.txt *.in *.out"),
                                     ("All files", "*.*")])
        for p in paths:
            self.open_path(p)

    def open_path(self, path):
        path = os.path.abspath(path)
        for ed in self.editors:
            if ed.path and os.path.normcase(ed.path) == os.path.normcase(path):
                self.editor_nb.select(ed)
                return ed
        try:
            txt, crlf = read_text_file(path)
        except OSError as ex:
            messagebox.showerror(APP, "Cannot open file:\n%s" % ex)
            return None
        ed = Editor(self, path, txt, crlf)
        self.add_editor(ed)
        self.add_recent(path)
        return ed

    def update_tab_title(self, ed):
        try:
            mod = ed.text.edit_modified()
            self.editor_nb.tab(ed, text=ed.display_name + ("  \u25cf" if mod else ""))
        except tk.TclError:
            return
        if ed is self.current():
            self.update_window_title()

    def update_window_title(self):
        ed = self.current()
        if ed:
            self.title("%s%s - %s" % (ed.display_name, "*" if ed.text.edit_modified() else "", APP))
        else:
            self.title(APP)

    def on_tab_changed(self, e=None):
        ed = self.current()
        self.update_window_title()
        if ed:
            ed.text.focus_set()
            ed.update_cursor()

    def on_tab_middle(self, e):
        try:
            i = self.editor_nb.index("@%d,%d" % (e.x, e.y))
            self.close_editor(self.nametowidget(self.editor_nb.tabs()[i]))
        except (tk.TclError, KeyError, IndexError):
            pass

    def on_cursor(self, ed):
        if ed is self.current():
            ln, col = ed.text.index("insert").split(".")
            self.st_pos.configure(text="Ln %s, Col %d" % (ln, int(col) + 1))

    def save(self):
        ed = self.current()
        return self.save_editor(ed) if ed else False

    def save_as(self):
        ed = self.current()
        return self.save_editor(ed, force_dialog=True) if ed else False

    def save_all(self):
        for ed in list(self.editors):
            if ed.text.edit_modified() or not ed.path:
                if not self.save_editor(ed):
                    return

    def save_editor(self, ed, force_dialog=False):
        path = ed.path
        if force_dialog or not path:
            init = ed.display_name
            path = filedialog.asksaveasfilename(
                title="Save As", initialfile=init, defaultextension=".cpp",
                initialdir=os.path.dirname(ed.path) if ed.path else (self.last_cwd or None),
                filetypes=[("C++ source", "*.cpp"), ("Header", "*.h *.hpp"), ("Text", "*.txt"),
                           ("All files", "*.*")])
            if not path:
                return False
        try:
            txt = ed.get_text()
            if ed.crlf:
                txt = txt.replace("\n", "\r\n")
            with open(path, "wb") as f:
                f.write(txt.encode("utf-8"))
        except OSError as ex:
            messagebox.showerror(APP, "Cannot save file:\n%s" % ex)
            return False
        ed.path = os.path.abspath(path)
        ed.is_cpp = os.path.splitext(path)[1].lower() in CPP_EXT
        ed.text.edit_modified(False)
        ed.highlight()
        self.update_tab_title(ed)
        self.add_recent(ed.path)
        self.set_status("Saved %s" % ed.path)
        return True

    def close_current(self):
        ed = self.current()
        if ed:
            self.close_editor(ed)

    def close_editor(self, ed):
        if ed.text.edit_modified():
            self.editor_nb.select(ed)
            ans = messagebox.askyesnocancel(APP, "Save changes to %s?" % ed.display_name)
            if ans is None:
                return False
            if ans and not self.save_editor(ed):
                return False
        self.editor_nb.forget(ed)
        self.editors.remove(ed)
        ed.destroy()
        self.update_window_title()
        return True

    def on_exit(self):
        for ed in list(self.editors):
            if not self.close_editor(ed):
                return
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.kill()
            except OSError:
                pass
        self.s["geometry"] = self.geometry().split("+")[0]
        self.s["std"] = self.v_std.get()
        save_settings(self.s)
        self.destroy()

    def add_recent(self, path):
        r = [p for p in self.s["recent"] if p != path]
        r.insert(0, path)
        self.s["recent"] = r[:10]
        self.refresh_recent()

    def refresh_recent(self):
        self.recent_menu.delete(0, "end")
        for p in self.s["recent"]:
            self.recent_menu.add_command(label=p, command=lambda p=p: self.open_path(p))
        if not self.s["recent"]:
            self.recent_menu.add_command(label="(none)", state="disabled")

    # ------------------------------------------------------------------ #
    # Edit actions
    # ------------------------------------------------------------------ #
    def ev(self, name):
        ed = self.current()
        if ed:
            ed.text.event_generate(name)

    def undo(self):
        ed = self.current()
        if ed:
            try:
                ed.text.edit_undo()
            except tk.TclError:
                pass
            ed.schedule()

    def redo(self):
        ed = self.current()
        if ed:
            try:
                ed.text.edit_redo()
            except tk.TclError:
                pass
            ed.schedule()

    def select_all(self):
        ed = self.current()
        if ed:
            ed.text.tag_add("sel", "1.0", "end-1c")
            ed.text.mark_set("insert", "end-1c")

    def toggle_comment(self):
        ed = self.current()
        if ed:
            ed.toggle_comment()

    def duplicate_line(self):
        ed = self.current()
        if ed:
            ed.duplicate_line()

    def show_find(self):
        if not self.find_dlg or not self.find_dlg.winfo_exists():
            self.find_dlg = FindDialog(self)
        self.find_dlg.show()

    def goto_line(self):
        ed = self.current()
        if not ed:
            return
        total = int(ed.text.index("end-1c").split(".")[0])
        n = simpledialog.askinteger("Go To Line", "Line number (1 - %d):" % total,
                                    minvalue=1, maxvalue=total, parent=self)
        if n:
            self.goto_in(ed, n, 1)

    def goto_in(self, ed, line, col):
        self.editor_nb.select(ed)
        ed.text.mark_set("insert", "%d.%d" % (line, max(col - 1, 0)))
        ed.text.see("insert")
        ed.text.focus_set()
        ed.update_cursor()

    def format_document(self):
        ed = self.current()
        if not ed or not ed.is_cpp:
            return
        if getattr(self, "_formatting", False):
            return
        self._formatting = True
        src = ed.get_text()
        self.set_status("Formatting...")

        def work():
            try:
                out = clang_format(src)
                how = "clang-format (Microsoft style)"
                if out is None:
                    out = reindent(src)
                    how = "built-in re-indenter (install clang-format for full formatting)"
            except Exception as ex:  # never leave the flag stuck
                out, how = None, "error: %s" % ex
            self.call_ui(self._format_done, ed, src, out, how)

        threading.Thread(target=work, daemon=True).start()

    def _format_done(self, ed, src, out, how):
        self._formatting = False
        try:
            if out is None:
                self.set_status("Format failed (%s)" % how)
                return
            if ed.get_text() != src:
                self.set_status("Format skipped: the file changed while formatting")
                return
            if out != src:
                line = ed.text.index("insert").split(".")[0]
                top = ed.text.yview()[0]
                ed.set_text(out)
                ed.text.mark_set("insert", "%s.0" % line)
                ed.text.yview_moveto(top)
                ed.text.see("insert")
            self.set_status("Formatted with " + how)
        except tk.TclError:
            pass  # tab was closed meanwhile

    # ------------------------------------------------------------------ #
    # Build
    # ------------------------------------------------------------------ #
    def config_changed(self):
        self.s["config"] = self.v_config.get()
        self.s["std"] = self.v_std.get()
        self.update_status_right()

    def exe_path(self, src):
        return os.path.splitext(src)[0] + (".exe" if IS_WIN else ".out")

    def ensure_ready(self):
        ed = self.current()
        if not ed:
            return None
        if os.path.splitext(ed.display_name)[1].lower() not in SRC_EXT and not (
                ed.path is None):
            messagebox.showinfo(APP, "Only .cpp / .cc / .cxx / .c files can be built.")
            return None
        if ed.path is None or ed.text.edit_modified():
            if not self.save_editor(ed):
                return None
        if os.path.splitext(ed.path)[1].lower() not in SRC_EXT:
            messagebox.showinfo(APP, "Only .cpp / .cc / .cxx / .c files can be built.")
            return None
        return ed

    def build(self, then_run=False):
        if self.proc and self.proc.poll() is None:
            messagebox.showinfo(APP, "A program is still running. Stop it first (Shift+F5).")
            return
        ed = self.ensure_ready()
        if not ed:
            return
        gpp = find_gpp(self.s["gpp"])
        if not gpp:
            messagebox.showerror(
                APP, "g++ was not found.\n\nInstall it (Linux: build-essential, macOS: Xcode CLT, "
                     "Windows: MSYS2 / MinGW-w64) or set its path in Tools > Options.")
            return
        self.s["std"] = self.v_std.get()
        self.s["config"] = self.v_config.get()
        s = self.s
        src, exe = ed.path, self.exe_path(ed.path)
        cmd = [gpp, "-std=" + s["std"]]
        cmd += ["-O0", "-g"] if s["config"] == "Debug" else ["-O2", "-DNDEBUG"]
        if s["wall"]:
            cmd += ["-Wall", "-Wextra"]
        if s["static"]:
            cmd.append("-static")
        try:
            cmd += shlex.split(s["extra"], posix=not IS_WIN)
        except ValueError:
            pass
        cmd += ["-fdiagnostics-color=never", src, "-o", exe]
        cwd = os.path.dirname(src)
        self.last_cwd = cwd
        for e2 in self.editors:
            e2.clear_markers()
        self.clear_build()
        self.bll("> " + " ".join(shlex.quote(c) if not IS_WIN else c for c in cmd) + "\n", "sys")
        self.bottom.select(self.build_text.master)
        self.set_busy(True)
        self.set_status("Building %s ..." % os.path.basename(src))
        threading.Thread(target=self._compile_worker,
                         args=(cmd, cwd, exe, gpp, then_run), daemon=True).start()

    def _compile_worker(self, cmd, cwd, exe, gpp, then_run):
        t0 = time.time()
        env = os.environ.copy()
        env["LC_ALL"] = "C"
        env["PATH"] = os.path.dirname(gpp) + os.pathsep + env.get("PATH", "")
        try:
            try:
                os.remove(exe)
            except OSError:
                pass
            p = subprocess.run(cmd, cwd=cwd, capture_output=True, env=env,
                               creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
            out = (p.stdout + p.stderr).decode("utf-8", "replace")
            self.call_ui(self._compile_done, p.returncode, out, exe, cwd, then_run, time.time() - t0)
        except OSError as ex:
            self.call_ui(self._compile_done, -1, "Failed to start g++: %s\n" % ex, exe, cwd, False, 0)

    def _compile_done(self, rc, out, exe, cwd, then_run, dt):
        self.set_busy(False)
        problems = []
        for line in out.splitlines():
            m = DIAG_RE.match(line)
            sev = None
            if m:
                sev = "error" if "error" in m.group("sev") else m.group("sev")
                problems.append((sev, m.group("line"), m.group("col") or "", m.group("msg"),
                                 m.group("file")))
            else:
                lm = LINK_RE.search(line)
                if lm:
                    problems.append(("error", "", "", lm.group(1), ""))
            tag = {"error": "error", "warning": "warning", "note": "note"}.get(sev)
            if not tag:
                low = line.lower()
                if "error:" in low or "undefined reference" in low or "ld returned" in low:
                    tag = "error"
                elif "warning:" in low:
                    tag = "warning"
            self.bll(line + "\n", tag or "out")
        errs = sum(1 for p in problems if p[0] == "error")
        warns = sum(1 for p in problems if p[0] == "warning")
        self.fill_problems(problems, cwd)
        if rc == 0:
            self.bll("\nBuild succeeded: %d warning(s), %.2fs\n" % (warns, dt), "ok")
            self.set_status("Build succeeded (%d warnings)" % warns)
            if then_run:
                self.start_run(exe, cwd)
        else:
            self.bll("\nBuild FAILED: %d error(s), %d warning(s)\n" % (errs, warns), "error")
            self.set_status("Build failed: %d error(s)" % errs)
            if problems:
                self.bottom.select(self.prob_frame)

    def fill_problems(self, problems, cwd):
        self.tree.delete(*self.tree.get_children())
        for sev, line, col, msg, file in problems:
            self.tree.insert("", "end", values=(sev, line, col, msg, file), tags=(sev,))
            if line and sev in ("error", "warning"):
                full = file if os.path.isabs(file) else os.path.join(cwd, file)
                for ed in self.editors:
                    if ed.path and os.path.normcase(os.path.abspath(ed.path)) == os.path.normcase(os.path.abspath(full)):
                        ed.text.tag_add("errline" if sev == "error" else "warnline",
                                        "%s.0" % line, "%s.0+1l" % line)
        n = len(problems)
        self.bottom.tab(self.prob_frame, text="Problems (%d)" % n if n else "Problems")

    def on_problem_open(self, e=None):
        sel = self.tree.selection()
        if not sel:
            return
        sev, line, col, msg, file = self.tree.item(sel[0], "values")
        if not line or not file:
            return
        full = file if os.path.isabs(file) else os.path.join(self.last_cwd, file)
        ed = self.open_path(full)
        if ed:
            self.goto_in(ed, int(line), int(col) if col else 1)

    def clean(self):
        ed = self.current()
        if ed and ed.path:
            exe = self.exe_path(ed.path)
            try:
                os.remove(exe)
                self.set_status("Removed " + exe)
            except OSError:
                self.set_status("Nothing to clean")

    def clear_build(self):
        self.build_text.configure(state="normal")
        self.build_text.delete("1.0", "end")
        self.build_text.configure(state="disabled")

    def bll(self, txt, tag="out"):
        t = self.build_text
        t.configure(state="normal")
        t.insert("end", txt, tag)
        t.see("end")
        t.configure(state="disabled")

    # ------------------------------------------------------------------ #
    # Run
    # ------------------------------------------------------------------ #
    def build_run(self):
        self.build(then_run=True)

    def run_only(self):
        ed = self.ensure_ready()
        if not ed:
            return
        exe = self.exe_path(ed.path)
        if not os.path.isfile(exe) or os.path.getmtime(exe) < os.path.getmtime(ed.path):
            self.build(then_run=True)
        else:
            self.start_run(exe, os.path.dirname(ed.path))

    def abs_io(self, name, cwd):
        return name if os.path.isabs(name) else os.path.join(cwd, name)

    def start_run(self, exe, cwd):
        if self.proc and self.proc.poll() is None:
            return
        s = self.s
        fin = fout = None
        feed = None
        popen_in = subprocess.PIPE
        in_desc = "console"
        if s["stdin_mode"] == "file":
            p = self.abs_io(s["stdin_file"], cwd)
            try:
                fin = open(p, "rb")
            except OSError as ex:
                messagebox.showerror(APP, "Cannot open input file:\n%s" % ex)
                return
            popen_in = fin
            in_desc = "file " + p
        elif s["stdin_mode"] == "tab":
            data = self.input_text.get("1.0", "end-1c")
            if data and not data.endswith("\n"):
                data += "\n"
            feed = data.encode("utf-8")
            in_desc = "Input tab"
        out_path = None
        if s["stdout_mode"] in ("file", "both"):
            out_path = self.abs_io(s["stdout_file"], cwd)
            try:
                fout = open(out_path, "wb")
            except OSError as ex:
                messagebox.showerror(APP, "Cannot open output file:\n%s" % ex)
                if fin:
                    fin.close()
                return
        cmd = [exe]
        if not IS_WIN and shutil.which("stdbuf"):
            cmd = ["stdbuf", "-o0", "-e0", exe]
        env = os.environ.copy()
        gpp = find_gpp(s["gpp"])
        if gpp:
            env["PATH"] = os.path.dirname(gpp) + os.pathsep + env.get("PATH", "")
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, stdin=popen_in, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, env=env,
                                    creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
        except OSError as ex:
            messagebox.showerror(APP, "Cannot start program:\n%s" % ex)
            for h in (fin, fout):
                if h:
                    h.close()
            return
        self.proc = proc
        self.con_clear()
        self.con_write("\u25b6 %s\n" % exe, "sys")
        self.con_write("   stdin: %s   stdout: %s\n\n" % (
            in_desc, s["stdout_mode"] + (" -> " + out_path if out_path else "")), "sys")
        self.bottom.select(self.console.master)
        self.in_entry.configure(state="normal" if popen_in is subprocess.PIPE and feed is None else "disabled")
        if popen_in is subprocess.PIPE and feed is None:
            self.in_entry.focus_set()
        self.set_busy(True)
        self.set_status("Running %s" % os.path.basename(exe))
        show_out = s["stdout_mode"] != "file"
        t0 = time.time()
        threads = [
            threading.Thread(target=self._reader, args=(proc.stdout, "out", fout, show_out), daemon=True),
            threading.Thread(target=self._reader, args=(proc.stderr, "err", None, True), daemon=True),
        ]
        if feed is not None:
            threads.append(threading.Thread(target=self._feeder, args=(proc, feed), daemon=True))
        for t in threads:
            t.start()
        threading.Thread(target=self._waiter, args=(proc, threads, t0, fin, fout, out_path),
                         daemon=True).start()

    def _reader(self, stream, tag, fout, show):
        dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            while True:
                chunk = stream.read1(4096)
                if not chunk:
                    break
                if fout is not None:
                    fout.write(chunk)
                    fout.flush()
                if show:
                    self.con_buf.append((tag, dec.decode(chunk)))
        except (OSError, ValueError):
            pass

    def _feeder(self, proc, data):
        try:
            proc.stdin.write(data)
            proc.stdin.flush()
        except (OSError, ValueError):
            pass
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass

    def _waiter(self, proc, threads, t0, fin, fout, out_path):
        rc = proc.wait()
        for t in threads:
            t.join(timeout=2)
        for h in (fin, fout):
            if h:
                try:
                    h.close()
                except OSError:
                    pass
        self.call_ui(self._run_done, rc, time.time() - t0, out_path)

    def refresh_open_files(self):
        """Reload clean editor tabs when a program changed their files on disk."""
        refreshed = []
        for ed in self.editors:
            if not ed.path or ed.text.edit_modified():
                continue
            try:
                disk_text, crlf = read_text_file(ed.path)
            except OSError:
                continue
            if disk_text != ed.get_text():
                ed.set_text(disk_text)
                ed.crlf = crlf
                ed.text.edit_modified(False)
                self.update_tab_title(ed)
                refreshed.append(ed.display_name)
        if refreshed:
            self.con_write("[Refreshed from disk: %s]\\n" % ", ".join(refreshed), "sys")

    def _run_done(self, rc, dt, out_path):
        self.proc = None
        # Reload files changed by C++ ifstream/ofstream, without overwriting
        # unsaved edits currently present in editor tabs.
        self.refresh_open_files()
        # make sure buffered output is flushed before the exit banner
        while self.con_buf:
            tag, txt = self.con_buf.pop(0)
            self.con_write(txt, tag)
        code = "%d" % rc if 0 <= rc < 256 else "%d (0x%X)" % (rc, rc & 0xFFFFFFFF)
        self.con_write("\n[Process exited with code %s in %.3fs]\n" % (code, dt), "sys")
        if out_path and os.path.isfile(out_path):
            size = os.path.getsize(out_path)
            self.con_write("[stdout saved to %s (%d bytes)]\n" % (out_path, size), "file")
            if self.s["stdout_mode"] == "file":
                try:
                    with open(out_path, "rb") as f:
                        prev = f.read(4000).decode("utf-8", "replace")
                    self.con_write("---- preview ----\n" + prev + ("\n..." if size > 4000 else "") + "\n", "out")
                except OSError:
                    pass
        self.set_busy(False)
        self.set_status("Program exited with code %s" % code)
        self.in_entry.configure(state="normal")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.kill()
            except OSError:
                pass
            self.con_write("\n[Stopped by user]\n", "sys")

    def send_input(self, e=None):
        line = self.v_in.get()
        self.v_in.set("")
        if not self.proc or self.proc.poll() is not None or not self.proc.stdin:
            self.bell()
            return
        try:
            self.proc.stdin.write((line + "\n").encode("utf-8"))
            self.proc.stdin.flush()
            self.con_write(line + "\n", "inp")
        except (OSError, ValueError):
            self.bell()

    def send_eof(self):
        if self.proc and self.proc.stdin:
            try:
                self.proc.stdin.close()
                self.con_write("[EOF sent]\n", "sys")
            except (OSError, ValueError):
                pass

    def con_write(self, txt, tag="out"):
        c = self.console
        c.configure(state="normal")
        c.insert("end", txt, tag)
        if int(c.index("end-1c").split(".")[0]) > 60000:
            c.delete("1.0", "20000.0")
        c.see("end")
        c.configure(state="disabled")

    def con_clear(self):
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")

    # ------------------------------------------------------------------ #
    # File I/O menu
    # ------------------------------------------------------------------ #
    def io_changed(self):
        self.s["stdin_mode"] = self.v_stdin.get()
        self.s["stdout_mode"] = self.v_stdout.get()
        self.set_status("stdin: %s | stdout: %s" % (self.s["stdin_mode"], self.s["stdout_mode"]))

    def _io_dir(self):
        ed = self.current()
        return os.path.dirname(ed.path) if ed and ed.path else self.last_cwd

    def choose_in(self):
        p = filedialog.askopenfilename(title="Choose stdin file", initialdir=self._io_dir())
        if p:
            self.s["stdin_file"] = p
            self.v_stdin.set("file")
            self.io_changed()
            self.set_status("stdin file: " + p)

    def choose_out(self):
        p = filedialog.asksaveasfilename(title="Choose stdout file", initialdir=self._io_dir(),
                                         initialfile=os.path.basename(self.s["stdout_file"]),
                                         defaultextension=".txt")
        if p:
            self.s["stdout_file"] = p
            if self.v_stdout.get() == "console":
                self.v_stdout.set("both")
            self.io_changed()
            self.set_status("stdout file: " + p)

    def open_io(self, key):
        p = self.abs_io(self.s[key], self._io_dir())
        if os.path.isfile(p):
            self.open_path(p)
        else:
            messagebox.showinfo(APP, "File does not exist yet:\n%s" % p)

    def load_input_tab(self):
        p = self.abs_io(self.s["stdin_file"], self._io_dir())
        try:
            txt, _ = read_text_file(p)
        except OSError as ex:
            messagebox.showerror(APP, str(ex))
            return
        self.input_text.delete("1.0", "end")
        self.input_text.insert("1.0", txt)
        self.bottom.select(self.input_text.master)

    def save_input_tab(self):
        p = self.abs_io(self.s["stdin_file"], self._io_dir())
        try:
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(self.input_text.get("1.0", "end-1c"))
            self.set_status("Saved " + p)
        except OSError as ex:
            messagebox.showerror(APP, str(ex))

    # ------------------------------------------------------------------ #
    # Dialogs
    # ------------------------------------------------------------------ #
    def show_options(self):
        d = tk.Toplevel(self)
        d.title("Options")
        d.transient(self)
        d.resizable(False, False)
        d.configure(background=self.theme["chrome"])
        f = ttk.Frame(d, padding=12)
        f.pack(fill="both", expand=True)
        v_gpp = tk.StringVar(value=self.s["gpp"])
        v_extra = tk.StringVar(value=self.s["extra"])
        v_wall = tk.BooleanVar(value=self.s["wall"])
        v_static = tk.BooleanVar(value=self.s["static"])
        v_font = tk.IntVar(value=self.s["font_size"])
        v_in = tk.StringVar(value=self.s["stdin_file"])
        v_out = tk.StringVar(value=self.s["stdout_file"])
        ttk.Label(f, text="g++ path:").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=v_gpp, width=44).grid(row=0, column=1, padx=6)
        ttk.Button(f, text="Browse...", command=lambda: v_gpp.set(
            filedialog.askopenfilename(title="g++ executable") or v_gpp.get())).grid(row=0, column=2)
        ttk.Label(f, text="Extra flags:").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=v_extra, width=44).grid(row=1, column=1, padx=6)
        ttk.Label(f, text="(e.g. -lm -pthread other.cpp)").grid(row=1, column=2, sticky="w")
        ttk.Checkbutton(f, text="Enable warnings (-Wall -Wextra)", variable=v_wall).grid(
            row=2, column=1, sticky="w", pady=2)
        ttk.Checkbutton(f, text="Link statically (-static)", variable=v_static).grid(
            row=3, column=1, sticky="w", pady=2)
        ttk.Label(f, text="stdin file:").grid(row=4, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=v_in, width=44).grid(row=4, column=1, padx=6)
        ttk.Label(f, text="stdout file:").grid(row=5, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=v_out, width=44).grid(row=5, column=1, padx=6)
        ttk.Label(f, text="Font size:").grid(row=6, column=0, sticky="w", pady=4)
        ttk.Spinbox(f, from_=6, to=40, textvariable=v_font, width=5).grid(row=6, column=1, sticky="w", padx=6)
        info = tk.StringVar()
        ttk.Label(f, textvariable=info).grid(row=7, column=0, columnspan=3, sticky="w", pady=(8, 0))

        def test():
            g = find_gpp(v_gpp.get())
            info.set("Found: " + g if g else "g++ not found")

        def ok():
            self.s.update(gpp=v_gpp.get().strip() or "g++", extra=v_extra.get(),
                          wall=v_wall.get(), static=v_static.get(),
                          stdin_file=v_in.get().strip() or "input.txt",
                          stdout_file=v_out.get().strip() or "output.txt")
            try:
                self.s["font_size"] = max(6, min(40, int(v_font.get())))
            except (tk.TclError, ValueError):
                pass
            self.font.configure(size=self.s["font_size"])
            for ed in self.editors:
                ed.update_tabs()
                ed.redraw_gutter()
            save_settings(self.s)
            threading.Thread(target=self._detect_gpp, daemon=True).start()
            d.destroy()

        b = ttk.Frame(f)
        b.grid(row=8, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(b, text="Test g++", command=test).pack(side="left", padx=3)
        ttk.Button(b, text="OK", command=ok).pack(side="left", padx=3)
        ttk.Button(b, text="Cancel", command=d.destroy).pack(side="left", padx=3)
        d.bind("<Escape>", lambda e: d.destroy())
        d.grab_set()

    def show_help(self):
        messagebox.showinfo(APP + " - Shortcuts", (
            "F5            Build and run\n"
            "Ctrl+F5       Run without building\n"
            "F7            Build\n"
            "Shift+F5      Stop program\n"
            "Ctrl+N/O/S    New / Open / Save\n"
            "Ctrl+Shift+S  Save As\n"
            "Ctrl+W        Close tab (middle-click also works)\n"
            "Ctrl+F / H    Find and replace\n"
            "Ctrl+G        Go to line\n"
            "Ctrl+/        Toggle line comment\n"
            "Ctrl+D        Duplicate line\n"
            "Tab / Shift+Tab  Indent / unindent selection\n"
            "Shift+Alt+F   Format document\n"
            "Ctrl + wheel  Zoom   (Ctrl +/-/0 also)\n\n"
            "File I/O menu: choose where stdin comes from (console, Input tab\n"
            "or a file) and where stdout goes (console, file or both).\n"
            "Relative file names are resolved next to the source file, so\n"
            "freopen(\"input.txt\", \"r\", stdin) and ifstream work as expected."))

    def show_about(self):
        messagebox.showinfo(APP, "%s\nA lightweight C++ IDE built on Python/Tkinter and g++.\n\n"
                                 "Compiler: %s" % (APP, self.gpp_version))


def main():
    app = App(sys.argv[1:])
    app.mainloop()


if __name__ == "__main__":
    main()