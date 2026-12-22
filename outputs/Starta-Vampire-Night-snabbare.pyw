"""Start the locally built Direct3D 11 version of Vampire Night Export."""

import argparse
import ctypes
import json
import msvcrt
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import webbrowser
from zipfile import BadZipFile, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent / "vpn3-prototype"))
from windows_cpu_sets import select_performance_cores
from vampire_night_sound_test import sound_test_card

BRAND_ICON = Path(__file__).resolve().parent / "vpn3-prototype/vampire-night-icon"

RESOLUTIONS = (
    ("original", "Original"),
    ("720p", "720p"),
    ("1080p", "1080p"),
    ("4k", "4K"), ("uw1080", "2560 x 1080"), ("uw1440", "3440 x 1440"),
)
ASPECT_RATIOS = (("4:3", "4:3 (Original)"), ("16:9", "16:9 (Preview)"), ("21:9", "21:9 (Preview)"))
# Health adjustments from the arcade gameplay overlay's difficulty table.
DIFFICULTY_PRESETS = (
    ("A", "A · Easy / Easy (−100 HP)"),
    ("B", "B · Easy / Normal (−70 HP)"),
    ("C", "C · Easy / Hard (−40 HP)"),
    ("D", "D · Normal / Easy (−20 HP)"),
    ("E", "E · Normal / Normal (Default)"),
    ("F", "F · Normal / Hard (+15 HP)"),
    ("G", "G · Difficult / Easy (+30 HP)"),
    ("H", "H · Difficult / Normal (+45 HP)"),
    ("I", "I · Difficult / Hard (+60 HP)"),
)
AA_MODES = (("off", "Off"), ("fxaa", "FXAA"))
AF_LEVELS = (0, 2, 4, 8, 16)
SIGHTS = (("standard", "Standard"), ("blue-circle", "Blue Circle"), ("red-square", "Red Square"),
          ("high-contrast", "High Contrast"), ("custom", "Custom PNG"))
SIGHT_LIMITS = {"sight_size": 250, "p2_sight_size": 250,
                "sight_thickness": 300, "p2_sight_thickness": 300}
MOUSE_OFFSETS = (("mouse_aim_offset_x", "Horizontal offset"), ("mouse_aim_offset_y", "Vertical offset"))
MOUSE_OFFSET_LIMIT = 64
CUSTOM_SIGHTS = ("custom_crosshair", "p2_custom_crosshair")
BORDERS = ((0, "Off"), (100, "Normal"), (150, "Thick"))
CRT_MODES = (("off", "Off"), ("arcade", "Arcade CRT"), ("soft", "Soft CRT"), ("sharp", "Sharp CRT"))
PRACTICE_CHAPTERS = tuple((chapter, f"Chapter {chapter}") for chapter in range(1, 7))
PRACTICE_BEGINNING = (("start", "Chapter start"),)
PRACTICE_BOSS = (("boss", "Boss fight"),)
PRACTICE_ROUTES = (("route-a", "Route A"), ("route-b", "Route B"))
PRACTICE_RETRY_STATUS = 42
ARCADE_SRAM_SIZE = 0x8000
ARCADE_BANK_SIZE = 0x1C0
ARCADE_RANKING_OFFSET = 0x12C
ARCADE_RANKING_ENTRY = struct.Struct("<4s4xI")
ARCADE_RANKING_COUNT = 10
PLAYER_MODES = ("Automatic", "Mouse + Controller", "Two Light Guns (Raw Input)", "Single Player (Player 2 Off)")
PAD_BUTTONS = ("Default", "D-pad Up", "D-pad Right", "D-pad Down", "D-pad Left", "Y / Triangle",
               "B / Circle", "A / Cross", "X / Square", "LB / L1", "LT / L2", "RB / R1", "RT / R2",
               "View / Select", "Guide", "Start / Options", "L3", "R3")
P2_BINDINGS = (
    ("p2_shoot", "Shoot", "RT / A"),
    ("p2_reload", "Reload", "LT / B"),
    ("p2_coin", "Insert coin", "View"),
    ("p2_start", "Start", "Start"),
    ("p2_pause", "Pause", "Y"),
)
BINDINGS = (
    ("shoot", "Shoot", -1),
    ("reload", "Reload", -2),
    ("coin", "Insert coin", 53),
    ("start", "Start", 257),
    ("fullscreen", "Fullscreen", 300),
    ("screenshot", "Screenshot", 301),
)
VOLUMES = (
    ("master", "Master volume", 250, 400),
    ("music", "Music", 100, 100),
    ("voice", "Voices", 100, 100),
    ("effects", "Sound effects", 100, 100),
)
NAMED_KEYS = {
    "space": (32, "Space"), "Return": (257, "Enter"), "Tab": (258, "Tab"),
    "BackSpace": (259, "Backspace"), "Insert": (260, "Insert"), "Delete": (261, "Delete"),
    "Right": (262, "→"), "Left": (263, "←"), "Down": (264, "↓"), "Up": (265, "↑"),
    "Prior": (266, "Page Up"), "Next": (267, "Page Down"), "Home": (268, "Home"),
    "End": (269, "End"), "Shift_L": (340, "Left Shift"), "Shift_R": (344, "Right Shift"),
    "Control_L": (341, "Left Ctrl"), "Control_R": (345, "Right Ctrl"),
    "Alt_L": (342, "Left Alt"), "Alt_R": (346, "Right Alt"),
}
KEY_NAMES = {code: label for code, label in NAMED_KEYS.values()}
KEY_NAMES.update({-1: "Left mouse button", -2: "Right mouse button", -3: "Middle mouse button"})
KEY_NAMES.update({code: chr(code) for code in (*range(48, 58), *range(65, 91))})
KEY_NAMES.update({289 + number: f"F{number}" for number in range(1, 13)})
GAME_SOURCES = (
    ("Namco arcade product page", "https://bandainamco-am.co.jp/am/english/aa/vampirenight/"),
    ("Operator manual", "https://www.arcade-museum.com/manuals-videogames/V/Vampire-Night-Standard.pdf#page=31"),
    ("Japanese arcade flyer", "https://flyers.arcade-museum.com/videogames/show/5249"),
    ("Wikipedia", "https://en.wikipedia.org/wiki/Vampire_Night"),
)


def practice_entries(chapter):
    return PRACTICE_BEGINNING + (PRACTICE_ROUTES if chapter == 3 else ()) + PRACTICE_BOSS


def arcade_backup_checksum(header):
    # The game's getcrc routine shifts each byte in at the low end and
    # advances one final byte before keeping the upper 16 bits.
    checksum = 0xDEBDEB00
    for byte in (*header, 0):
        checksum = (checksum & 0xFFFFFF00) | byte
        for _ in range(8):
            polynomial = 0x10210000 if checksum & 0x80000000 else 0
            checksum = ((checksum << 1) + polynomial) & 0xFFFFFFFF
    return checksum >> 16


def read_arcade_ranking(path):
    with path.open("rb") as source:
        data = source.read(ARCADE_SRAM_SIZE + 1)
    if len(data) != ARCADE_SRAM_SIZE:
        raise ValueError("Invalid arcade SRAM size")

    # The cabinet prefers the first valid bank and falls back to its mirror.
    checksum_offset = 0x80
    for start in (0, ARCADE_BANK_SIZE):
        checksum = struct.unpack_from("<H", data, start + checksum_offset)[0]
        if checksum != arcade_backup_checksum(data[start:start + checksum_offset]):
            continue
        first_record = start + ARCADE_RANKING_OFFSET
        last_record = first_record + ARCADE_RANKING_ENTRY.size * ARCADE_RANKING_COUNT
        return [(name.split(b"\0", 1)[0].decode("ascii", errors="replace").strip(), score)
                for name, score in ARCADE_RANKING_ENTRY.iter_unpack(data[first_record:last_record])]
    raise ValueError("Invalid arcade SRAM backup banks")


def read_practice_records(path):
    best = {"chapter": {}, "boss": {}}
    if path is None:
        return best
    try:
        with path.open(encoding="ascii", errors="replace") as records:
            for line in records:
                fields = line.rstrip("\r\n").split("\t")
                if len(fields) != 5:
                    continue
                kind, raw_chapter, raw_value, difficulty, players = fields
                if kind not in best or len(difficulty) != 1 or difficulty not in "ABCDEFGHI" or players not in ("1", "2"):
                    continue
                try:
                    chapter, value = int(raw_chapter), int(raw_value)
                except ValueError:
                    continue
                if chapter not in range(1, len(PRACTICE_CHAPTERS) + 1) or value < 0 or (kind == "boss" and value == 0):
                    continue
                previous = best[kind].get(chapter)
                if previous is None or (value < previous[0] if kind == "boss" else value > previous[0]):
                    best[kind][chapter] = (value, difficulty, players)
    except OSError:
        pass
    return best


def read_settings_file(path):
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def save_settings_file(path, settings):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as pending:
        json.dump(settings, pending, indent=2)
        pending.write("\n")
    temporary = Path(pending.name)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def load_settings(path, pause_path=None, *, baseline=None):
    settings = {"resolution": "original", "aspect": "4:3", "aa": "off", "af": 0, "sight": "standard", "crt": "off",
                "border": 0, "raw_mouse": False, "free_play": False, "show_fps": False, "low_latency": False, "player_mode": 0,
                "difficulty": "E", "practice_chapter": 1, "practice_entry": "start", "p2_sight": "red-square",
                "direct_fullscreen": False, "vsync": False, "cabinet_outputs": False,
                "bicubic": False, "single_field": False, "title_stable": False, "infinite_lives": False, "infinite_ammo": False}
    settings.update({key: code for key, _, code in BINDINGS})
    settings.update({key: 0 for key, _, _ in P2_BINDINGS})
    settings.update({key: default for key, _, default, _ in VOLUMES})
    settings.update(dict.fromkeys(SIGHT_LIMITS, 100))
    settings.update({key: 0 for key, _ in MOUSE_OFFSETS})
    settings.update(dict.fromkeys(CUSTOM_SIGHTS, ""))
    saved = read_settings_file(path)
    if baseline is not None:
        saved.update(baseline)
    if pause_path is not None:
        binding_keys = {key for key, _, _ in BINDINGS}
        new_bindings = {}
        text_options = {"resolution": dict(RESOLUTIONS), "sight": dict(SIGHTS), "p2_sight": dict(SIGHTS)}
        number_options = {"master", "music", "voice", "effects", "crt", "aa", "af", "border", "show_fps", "vsync",
                          "player_mode", *SIGHT_LIMITS, *(key for key, _ in MOUSE_OFFSETS),
                          *(key for key, _, _ in P2_BINDINGS)}
        try:
            for line in pause_path.read_text(encoding="utf-8").splitlines():
                key, _, raw = line.partition("=")
                if key in text_options:
                    if raw in text_options[key]:
                        saved[key] = raw
                    continue
                if key not in number_options and key not in binding_keys:
                    continue
                try:
                    value = int(raw)
                except ValueError:
                    continue
                if key in binding_keys:
                    if value in KEY_NAMES:
                        new_bindings[key] = value
                    continue
                if key == "crt":
                    if not 0 <= value < len(CRT_MODES):
                        continue
                    value = CRT_MODES[value][0]
                elif key in {"aa", "show_fps", "vsync"}:
                    if value not in (0, 1):
                        continue
                    value = ("off", "fxaa")[value] if key == "aa" else bool(value)
                saved[key] = value
            keys = [new_bindings.get(key, saved.get(key, default)) for key, _, default in BINDINGS]
            if all(type(code) is int and code in KEY_NAMES for code in keys) and len(set(keys)) == len(keys):
                saved.update(new_bindings)
        except (OSError, UnicodeError):
            pass
    choices = {"resolution": dict(RESOLUTIONS), "aspect": dict(ASPECT_RATIOS), "aa": dict(AA_MODES), "af": AF_LEVELS,
               "sight": dict(SIGHTS), "border": dict(BORDERS), "raw_mouse": (False, True),
               "free_play": (False, True), "crt": dict(CRT_MODES), "show_fps": (False, True), "low_latency": (False, True),
               "player_mode": range(len(PLAYER_MODES)), "difficulty": dict(DIFFICULTY_PRESETS),
               "practice_chapter": dict(PRACTICE_CHAPTERS), "p2_sight": dict(SIGHTS),
               "direct_fullscreen": (False, True), "vsync": (False, True),
               "cabinet_outputs": (False, True), "bicubic": (False, True), "single_field": (False, True), "title_stable": (False, True),
               "infinite_lives": (False, True), "infinite_ammo": (False, True)}
    for key, allowed in choices.items():
        value = saved.get(key)
        if type(value) is type(settings[key]) and value in allowed:
            settings[key] = value
    entry = saved.get("practice_entry")
    if isinstance(entry, str) and entry in dict(practice_entries(settings["practice_chapter"])):
        settings["practice_entry"] = entry
    keys = [saved.get(key, code) for key, _, code in BINDINGS]
    if all(type(code) is int and code in KEY_NAMES for code in keys) and len(set(keys)) == len(keys):
        settings.update({key: code for (key, _, _), code in zip(BINDINGS, keys)})
    seen_buttons = set()
    for key, _, _ in P2_BINDINGS:
        value = saved.get(key)
        if type(value) is int and 0 < value < len(PAD_BUTTONS) and value not in seen_buttons:
            settings[key] = value
            seen_buttons.add(value)
    for key, _, _, maximum in VOLUMES:
        value = saved.get(key)
        if type(value) is int and 0 <= value <= maximum:
            settings[key] = value
    for key, maximum in SIGHT_LIMITS.items():
        value = saved.get(key)
        if type(value) is int and 50 <= value <= maximum:
            settings[key] = value
    for key, _ in MOUSE_OFFSETS:
        value = saved.get(key)
        if type(value) is int and -MOUSE_OFFSET_LIMIT <= value <= MOUSE_OFFSET_LIMIT:
            settings[key] = value
    for key in CUSTOM_SIGHTS:
        value = saved.get(key)
        if isinstance(value, str) and "\0" not in value and value.lower().endswith(".png"):
            settings[key] = value
    return settings


def key_code(symbol):
    if symbol in NAMED_KEYS:
        return NAMED_KEYS[symbol][0]
    if len(symbol) == 1 and symbol.isascii() and symbol.isalnum():
        return ord(symbol.upper())
    if symbol.startswith("F") and symbol[1:].isdigit() and 1 <= int(symbol[1:]) <= 12:
        return 289 + int(symbol[1:])
    return None


INK = "#101114"
PANEL = "#1c1924"
FIELD = "#30293d"
BORDER = "#65507e"
TEXT = "#faf7ff"
MUTED = "#c8bfd8"
ACCENT = "#704396"
HOVER = "#8a56b6"


def enable_launcher_dpi():
    if sys.platform != "win32":
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    per_monitor_v2 = ctypes.c_void_p(-4)
    try:
        # Set the context before Tk creates a window or measures its fonts.
        set_process_dpi = user32.SetProcessDpiAwarenessContext
        set_process_dpi.argtypes = (ctypes.c_void_p,)
        set_process_dpi.restype = ctypes.c_int
        if set_process_dpi(per_monitor_v2):
            return
        set_thread_dpi = user32.SetThreadDpiAwarenessContext
        set_thread_dpi.argtypes = (ctypes.c_void_p,)
        set_thread_dpi.restype = ctypes.c_void_p
        if set_thread_dpi(per_monitor_v2):
            return
    except AttributeError:
        pass
    user32.SetProcessDPIAware()


def mixer_fader_style(window, style):
    from tkinter import PhotoImage

    def pixels(points):
        return max(1, round(window.winfo_fpixels(f"{points}p")))

    width, height = pixels(27), pixels(14)
    edge = pixels(1)

    def cap(fill, lit):
        img = PhotoImage(master=window, width=width, height=height)
        img.put("#0e0910", to=(edge, 0, width - edge, height))
        img.put("#0e0910", to=(0, edge, width, height - edge))
        img.put(fill, to=(edge, edge, width - edge, height - edge))
        img.put(lit, to=(edge, edge, width - edge, 2 * edge))
        img.put("#5b2e3e", to=(edge, height - 3 * edge, width - edge, height - edge))
        for offset in (-4, 0, 4):
            x = width // 2 + round(offset * window.winfo_fpixels("1p"))
            img.put("#5e3040", to=(x, 3 * edge, x + edge, height - 4 * edge))
            img.put(lit, to=(x + edge, 3 * edge, x + 2 * edge, height - 4 * edge))
        return img

    normal = cap("#bd7287", "#e7a9b5")
    active = cap("#d48b9d", "#ffd1d8")
    rail = PhotoImage(master=window, width=pixels(10), height=pixels(4))
    rail.put(BORDER, to=(0, 0, rail.width(), rail.height()))
    rail.put(FIELD, to=(edge, edge, rail.width() - edge, rail.height() - edge))
    window._mixer_fader_images = normal, active, rail
    style.element_create("Horizontal.Mixer.slider", "image", normal, ("active", active), ("focus", active))
    style.element_create("Horizontal.Mixer.trough", "image", rail, sticky="ew", border=edge)
    style.layout("Mixer.Horizontal.TScale", [
        ("Horizontal.Scale.focus", {"sticky": "nsew", "children": [
            ("Horizontal.Mixer.trough", {"sticky": "nsew", "children": [
                ("Horizontal.Mixer.slider", {"side": "left", "sticky": ""}),
            ]}),
        ]}),
    ])


def launcher_theme(window):
    from tkinter import ttk
    from tkinter.font import Font, families

    available = {name.casefold() for name in families(window)}
    body = ("Bahnschrift" if "bahnschrift" in available else "Segoe UI", 11)
    title = ("Georgia" if "georgia" in available else "Segoe UI", 23, "bold")
    style = ttk.Style(window)
    style.theme_use("clam")
    window.configure(background=INK)
    if os.name == "nt" and BRAND_ICON.with_suffix(".ico").is_file():
        window.iconbitmap(default=str(BRAND_ICON.with_suffix(".ico")))
    style.configure(".", background=PANEL, foreground=TEXT, font=body,
                    bordercolor=BORDER, darkcolor=PANEL, lightcolor=PANEL, troughcolor=FIELD,
                    selectbackground=ACCENT, selectforeground=TEXT, focuscolor="#f5a4b0")
    style.configure("Deck.TFrame", background=INK)
    style.configure("Card.TFrame", bordercolor=BORDER, borderwidth=1, relief="solid")
    style.configure("Title.TLabel", foreground="#fff1e9", font=title)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Heading.TLabel", foreground="#f2bbc8", font=(*body, "bold"))
    style.configure("RankingStripe.TLabel", background=FIELD)
    sound_row_height = Font(root=window, font=body).metrics("linespace") + round(window.winfo_fpixels("8p"))
    style.configure("SoundTest.Treeview", background=FIELD, fieldbackground=FIELD, foreground=TEXT,
                    bordercolor=BORDER, rowheight=sound_row_height, font=body)
    style.map("SoundTest.Treeview", background=[("selected", ACCENT)], foreground=[("selected", TEXT)])
    style.configure("SoundTest.Treeview.Heading", background=PANEL, foreground="#f2bbc8",
                    font=(*body, "bold"), padding=("5p", "4p"))
    style.map("SoundTest.Treeview.Heading", background=[("active", FIELD), ("pressed", ACCENT)])
    style.configure("SoundTest.Vertical.TScrollbar", background=ACCENT, troughcolor=PANEL, arrowcolor=TEXT)
    style.map("SoundTest.Vertical.TScrollbar", background=[("pressed", ACCENT), ("active", HOVER)])
    style.configure("TNotebook", background=PANEL, padding=0)
    tab_padding = ("9p", "5p")
    style.configure("TNotebook.Tab", background=FIELD, padding=tab_padding, font=(*body, "bold"),
                    width=10, anchor="center")
    style.layout("TNotebook.Tab", [
        ("Notebook.tab", {"sticky": "nsew", "children": [
            ("Notebook.padding", {"sticky": "nsew", "children": [
                ("Notebook.label", {"sticky": "nsew"}),
            ]}),
        ]}),
    ])
    # Clam supplies its own selected-tab padding and light edge unless both maps are overridden.
    tab_edge = [("selected", "focus", "#e593a5"), ("selected", "#b4657b"), ("active", "#935367"), ("!selected", BORDER)]
    style.map("TNotebook.Tab", padding=[("selected", tab_padding)],
              background=[("selected", ACCENT), ("active", HOVER)],
              bordercolor=tab_edge, lightcolor=tab_edge, darkcolor=tab_edge)
    style.configure("TButton", background=FIELD, padding=(10, 4))
    style.map("TButton", background=[("pressed", ACCENT), ("active", HOVER)])
    style.configure("Play.TButton", background=ACCENT, font=(*body, "bold"), padding=(16, 8))
    style.configure("TCombobox", fieldbackground=FIELD, background=ACCENT,
                    foreground=TEXT, arrowcolor=TEXT, padding=4)
    style.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)])
    style.map("TCheckbutton", background=[("active", FIELD)], indicatorcolor=[("selected", ACCENT)])
    window.option_add("*TCombobox*Listbox.background", FIELD)
    window.option_add("*TCombobox*Listbox.foreground", TEXT)
    window.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    window.option_add("*TCombobox*Listbox.font", body)
    mixer_fader_style(window, style)
    return body


def _art_file():
    from pathlib import Path
    base = os.environ.get("SVEA_ARTWORK") or Path(os.environ["LOCALAPPDATA"]) / "Sveakungen Arcade" / "Artwork" / "vn"
    return Path(base) / "launcher.png"


def _art_photo(master, width, height, choose=False):
    """Use Windows' image decoder so portable Python needs no Pillow dependency."""
    import subprocess
    import tempfile
    import tkinter as tk
    from tkinter import filedialog, messagebox
    target = _art_file()
    if choose:
        source = filedialog.askopenfilename(parent=master, title="Choose launcher artwork",
                                            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp")])
        if not source:
            return None
    elif target.is_file():
        source = str(target)
    else:
        return None
    script = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$src=[Drawing.Image]::FromFile($env:SVEA_SOURCE)
try {
    if($env:SVEA_COPY){$src.Save($env:SVEA_COPY,[Drawing.Imaging.ImageFormat]::Png)}
    $w=[int]$env:SVEA_W
    $h=[int]$env:SVEA_H
    $out=[Drawing.Bitmap]::new($w,$h)
    $g=[Drawing.Graphics]::FromImage($out)
    $factor=[Math]::Max($w/$src.Width,$h/$src.Height)
    $a=[int]($src.Width*$factor)
    $b=[int]($src.Height*$factor)
    $g.InterpolationMode='HighQualityBicubic'
    $g.DrawImage($src,[int](($w-$a)/2),[int](($h-$b)/2),$a,$b)
    $fade=[Drawing.Drawing2D.LinearGradientBrush]::new([Drawing.Point]::new(0,0),[Drawing.Point]::new([int]($w*.58),0),[Drawing.Color]::FromArgb(245,10,14,24),[Drawing.Color]::Transparent)
    $g.FillRectangle($fade,0,0,[int]($w*.58),$h)
    $g.Dispose()
    $out.Save($env:SVEA_OUT,[Drawing.Imaging.ImageFormat]::Png)
}finally{$src.Dispose()}
"""
    try:
        if choose:
            target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent if choose else None) as temp:
            rendered = os.path.join(temp, "render.png")
            copy = os.path.join(temp, "source.png") if choose else ""
            env = dict(os.environ, SVEA_SOURCE=source, SVEA_COPY=copy, SVEA_W=str(width),
                       SVEA_H=str(height), SVEA_OUT=rendered)
            shell = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
            subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", script], env=env,
                           creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=20)
            photo = tk.PhotoImage(master=master, file=rendered)
            if choose:
                os.replace(copy, target)
            return photo
    except (OSError, tk.TclError, subprocess.SubprocessError):
        if choose:
            messagebox.showerror("Artwork", "Could not import that image.", parent=master)
        return None


def launcher_heading(parent):
    from tkinter import PhotoImage, ttk

    heading = ttk.Frame(parent)
    artwork = BRAND_ICON.with_suffix(".png")
    if artwork.is_file():
        source = PhotoImage(master=heading, file=str(artwork))
        target = heading.winfo_fpixels("32p")
        divisor = min((2, 3, 4, 6), key=lambda factor: abs(source.width() / factor - target))
        image = source.subsample(divisor)
        emblem = ttk.Label(heading, image=image)
        emblem.image = image
        emblem.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, "9p"))
    ttk.Label(heading, text="Vampire Night", style="Title.TLabel").grid(row=0, column=1, sticky="sw")
    ttk.Label(heading, text="Export", style="Muted.TLabel").grid(row=1, column=1, sticky="nw")
    return heading


def game_info_card(parent, binding_text, close):
    from tkinter import ttk

    body = ttk.Frame(parent, style="Card.TFrame", padding=(20, 17))
    ttk.Label(body, text="Game Info", style="Title.TLabel").grid(sticky="w")
    ttk.Label(body, text="March 2001 · Namco System 246", style="Muted.TLabel").grid(sticky="w", pady=(2, 15))

    tabs = ttk.Notebook(body)
    tabs.grid(sticky="ew")
    overview = ttk.Frame(tabs, padding=12)
    score = ttk.Frame(tabs, padding=12)
    controls = ttk.Frame(tabs, padding=12)
    sources = ttk.Frame(tabs, padding=12)
    tabs.add(overview, text="Overview")
    tabs.add(score, text="Scoring")
    tabs.add(controls, text="Controls")
    tabs.add(sources, text="Sources")

    def paragraph(page, title, copy):
        ttk.Label(page, text=title, style="Heading.TLabel").grid(sticky="w")
        ttk.Label(page, text=copy, wraplength="270p", justify="left").grid(sticky="w", pady=(3, 12))

    paragraph(overview, "The arcade game",
              "WOW Entertainment developed this gothic light-gun game for Namco. Six stages take you "
              "from a snowy town to a moonlit finale.")
    paragraph(overview, "What to shoot",
              "Aim for marked weak points and shoot down incoming projectiles. To rescue an infected villager, "
              "aim at the parasite on them. Hitting the villager can turn them into an attacker.")
    paragraph(score, "Bonus items",
              "Shoot hidden pickups such as garlic, holy water and silver coins. A life pickup adds "
              "one life, or awards 1,000 points if you are already at the life limit.")
    paragraph(score, "Accuracy bonus",
              "The arcade build awards up to 8,000 points for accuracy. Take clear shots and watch for "
              "targets that move behind villagers.")
    paragraph(score, "Arcade rankings",
              "Finish the game with a top-ten score to qualify for name entry.")
    for row, (key, label, _) in enumerate(BINDINGS):
        ttk.Label(controls, text=label).grid(row=row, column=0, sticky="w", padx=(0, 18), pady=2)
        ttk.Label(controls, textvariable=binding_text[key]).grid(row=row, column=1, sticky="w", pady=2)
    ttk.Label(controls, text="Pause or resume the game with Esc. Eight rounds per load. "
                            "You can also reload by shooting outside the game image. "
                            "On a controller, use the left stick to aim, RT to shoot, LT to reload, "
                            "Start to join, Back for coins, and Y to pause. "
                            "Choose Mouse + Controller to put the controller in Player 2. "
                            "Two Light Guns assigns one Raw Input device to each player.",
              wraplength="270p", justify="left").grid(row=len(BINDINGS), columnspan=2, sticky="w", pady=(10, 0))
    for title, url in GAME_SOURCES:
        ttk.Button(sources, text=title, command=lambda url=url: webbrowser.open_new_tab(url)).grid(
            sticky="w", pady=("3p", "5p"))

    ttk.Button(body, text="Close", command=close).grid(sticky="e", pady=(13, 0))
    return body


def ranking_table(parent, headings, rows, anchors):
    from tkinter import ttk

    table = ttk.Frame(parent)
    table.grid(sticky="ew", pady=(7, 0))
    table.columnconfigure(0, weight=1)
    for column, heading in enumerate(headings):
        ttk.Label(table, text=heading, style="Heading.TLabel", anchor=anchors[column],
                  padding=(8, 4)).grid(row=0, column=column, sticky="ew")
    for rank, row in enumerate(rows, 1):
        style = "RankingStripe.TLabel" if rank % 2 else "TLabel"
        for column, value in enumerate(row):
            ttk.Label(table, text=value, style=style, anchor=anchors[column],
                      padding=(8, 4)).grid(row=rank, column=column, sticky="ew")


def practice_time(frames):
    hundredths = (frames * 100 + 30) // 60
    minutes, remainder = divmod(hundredths, 6000)
    seconds, fraction = divmod(remainder, 100)
    return f"{minutes}:{seconds:02d}.{fraction:02d}"


def ranking_card(parent, save_path, seed_path, practice_path, close):
    from tkinter import ttk

    scores = []
    notice = ""
    if save_path is not None:
        try:
            scores = read_arcade_ranking(save_path)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            notice = "Saved ranking unavailable."
    if not scores and seed_path is not None:
        try:
            scores = read_arcade_ranking(seed_path)
            notice = f"{notice} Arcade starting scores.".strip()
        except (OSError, ValueError):
            pass
    if not scores and not notice:
        notice = "No ranking data available."

    body = ttk.Frame(parent, style="Card.TFrame", padding=(20, 17))
    ttk.Label(body, text="Ranking", style="Title.TLabel").grid(sticky="w")
    tabs = ttk.Notebook(body)
    tabs.grid(sticky="ew", pady=(10, 0))
    arcade = ttk.Frame(tabs, padding=10)
    chapters = ttk.Frame(tabs, padding=10)
    bosses = ttk.Frame(tabs, padding=10)
    tabs.add(arcade, text="Arcade")
    tabs.add(chapters, text="Chapters")
    tabs.add(bosses, text="Bosses")
    if notice:
        ttk.Label(arcade, text=notice, style="Muted.TLabel", wraplength="230p").grid(sticky="w", pady=(3, 10))
    if scores:
        rows = [(str(rank), name or "—", f"{score:,}") for rank, (name, score) in enumerate(scores, 1)]
        ranking_table(arcade, ("Rank", "Initials", "Score"), rows, ("w", "w", "e"))

    records = read_practice_records(practice_path)
    for kind, tab, heading, hint in (
            ("chapter", chapters, "Best score", "Clear a chapter from its start to set a score."),
            ("boss", bosses, "Best time", "Time counts while the gun is enabled in Boss fight.")):
        ttk.Label(tab, text=hint, style="Muted.TLabel", wraplength="250p").grid(sticky="w")
        rows = []
        for chapter, name in PRACTICE_CHAPTERS:
            result = records[kind].get(chapter)
            if result is None:
                rows.append((name, "—", "—", "—"))
            else:
                value, difficulty, players = result
                formatted = practice_time(value) if kind == "boss" else f"{value:,}"
                rows.append((name, formatted, difficulty, players))
        ranking_table(tab, ("Chapter", heading, "Difficulty", "Players"), rows, ("w", "e", "center", "center"))
    ttk.Button(body, text="Close", command=close).grid(sticky="e", pady=(13, 0))
    return body


def choose_settings(settings, *, window=None, arcade_sram_path=None, arcade_sram_seed_path=None,
                    practice_records_path=None, sound_data_path=None, settings_path=None):
    import tkinter as tk
    from tkinter import messagebox, ttk

    owns_window = window is None
    if owns_window:
        enable_launcher_dpi()
        window = tk.Tk()
    window.title("Vampire Night Recomp")
    window.resizable(False, False)
    body_font = launcher_theme(window)
    raw_mouse = tk.BooleanVar(value=settings["raw_mouse"])
    free_play = tk.BooleanVar(value=settings["free_play"])
    low_latency = tk.BooleanVar(value=settings["low_latency"])
    show_fps = tk.BooleanVar(value=settings["show_fps"])
    vsync = tk.BooleanVar(value=settings["vsync"])
    direct_fullscreen = tk.BooleanVar(value=settings["direct_fullscreen"])
    options = {key: tk.BooleanVar(value=settings[key]) for key in
               ("infinite_lives", "infinite_ammo", "bicubic", "single_field", "title_stable")}
    cabinet_outputs = tk.BooleanVar(value=settings["cabinet_outputs"])
    bindings = {key: settings[key] for key, _, _ in BINDINGS}
    binding_text = {key: tk.StringVar(value=KEY_NAMES[code]) for key, code in bindings.items()}
    levels = {key: tk.IntVar(value=settings[key]) for key, _, _, _ in VOLUMES}
    sight_sizes = {key: tk.StringVar(value=str(settings[key])) for key in SIGHT_LIMITS}
    mouse_offsets = {key: tk.StringVar(value=str(settings[key])) for key, _ in MOUSE_OFFSETS}
    custom_sights = {key: tk.StringVar(value=settings[key]) for key in CUSTOM_SIGHTS}
    choice = None

    def save_startup_option(key, variable):
        if settings_path is None:
            return
        saved = read_settings_file(settings_path)
        saved[key] = variable.get()
        try:
            save_settings_file(settings_path, saved)
        except OSError as error:
            variable.set(not variable.get())
            messagebox.showerror("Vampire Night Export", str(error), parent=window)

    def play(*, service=False):
        nonlocal choice
        chapter = PRACTICE_CHAPTERS[practice_chapter.current()][0]
        choice = dict(resolution=RESOLUTIONS[resolution.current()][0], aspect=ASPECT_RATIOS[aspect.current()][0],
                      aa=AA_MODES[aa.current()][0], af=AF_LEVELS[af.current()],
                      sight=SIGHTS[sight.current()][0], border=BORDERS[border.current()][0],
                      p2_sight=SIGHTS[p2_sight.current()][0],
                      crt=CRT_MODES[crt.current()][0],
                      difficulty=DIFFICULTY_PRESETS[difficulty.current()][0],
                      raw_mouse=raw_mouse.get(), free_play=free_play.get(), show_fps=show_fps.get(), low_latency=low_latency.get(), vsync=vsync.get(),
                      direct_fullscreen=direct_fullscreen.get(), cabinet_outputs=cabinet_outputs.get(),
                      player_mode=player_mode.current(), practice_chapter=chapter,
                      practice_entry=practice_entries(chapter)[practice_entry.current()][0],
                      launch_practice=tabs.select() == str(practice), arcade_test=service, **bindings)
        choice.update({key: variable.get() for key, variable in options.items()})
        choice.update({key: level.get() for key, level in levels.items()})
        choice.update({key: picker.current() for key, picker in p2_pickers.items()})
        for key, variable in sight_sizes.items():
            raw = variable.get()
            choice[key] = min(SIGHT_LIMITS[key], max(50, int(raw))) if raw.isdecimal() and len(raw) <= 4 else settings[key]
        for key, variable in mouse_offsets.items():
            try:
                value = int(variable.get())
            except ValueError:
                value = settings[key]
            choice[key] = min(MOUSE_OFFSET_LIMIT, max(-MOUSE_OFFSET_LIMIT, value))
        choice.update({key: value.get() for key, value in custom_sights.items()})
        window.destroy()

    def bind_action(key, label):
        dialog = tk.Toplevel(window)
        dialog.title(label)
        dialog.transient(window)
        dialog.resizable(False, False)
        dialog.configure(background=PANEL)
        status = tk.StringVar(value="Press a key or mouse button. Esc cancels.")
        ttk.Label(dialog, textvariable=status, padding=18).grid()

        def assign(code):
            if code is None:
                status.set("Choose a letter, number, function key, arrow key or mouse button.")
            elif any(code == used for action, used in bindings.items() if action != key):
                status.set(f"{KEY_NAMES[code]} is already assigned. Choose another button.")
            else:
                bindings[key] = code
                binding_text[key].set(KEY_NAMES[code])
                dialog.destroy()
            return "break"

        def press(event):
            if event.keysym == "Escape":
                dialog.destroy()
                return "break"
            return assign(key_code(event.keysym))

        dialog.bind("<KeyPress>", press)
        dialog.bind("<ButtonPress-1>", lambda event: assign(-1))
        dialog.bind("<ButtonPress-2>", lambda event: assign(-3))
        dialog.bind("<ButtonPress-3>", lambda event: assign(-2))
        dialog.update_idletasks()
        x = window.winfo_rootx() + (window.winfo_width() - dialog.winfo_reqwidth()) // 2
        y = window.winfo_rooty() + (window.winfo_height() - dialog.winfo_reqheight()) // 2
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
        dialog.grab_set()
        dialog.focus_set()

    def reset_bindings():
        for key, _, code in BINDINGS:
            bindings[key] = code
            binding_text[key].set(KEY_NAMES[code])

    deck = ttk.Frame(window, padding=12, style="Deck.TFrame")
    deck.grid()
    panel = ttk.Frame(deck, padding=(20, 17), style="Card.TFrame", name="settings")
    panel.grid(row=0, column=1, sticky="n")
    heading = launcher_heading(panel)
    heading.grid(sticky="ew", pady=(0, "10p"))
    heading.columnconfigure(2, weight=1)
    def open_coffee():
        try:
            os.startfile("https://ko-fi.com/sveakungen")
        except OSError:
            from tkinter import messagebox
            messagebox.showerror("Ko-fi", "Could not open Ko-fi in your browser.", parent=heading)

    coffee = tk.Button(heading, text="\u2615  Buy me a coffee", command=open_coffee,
                       font=("Segoe UI", 9), relief="flat", bd=0, cursor="hand2",
                       fg="#f4ddb5", bg="#34242c", activebackground="#664052",
                       activeforeground="white", padx=10, pady=4, highlightthickness=0)
    coffee.bind("<Return>", lambda event: coffee.invoke())
    coffee.grid(row=0, column=2, rowspan=2, sticky="e", padx=(12, 0))
    tabs = ttk.Notebook(panel)
    tabs.grid(sticky="ew")
    graphics = ttk.Frame(tabs, padding=12)
    gameplay = ttk.Frame(tabs, padding=12)
    practice = ttk.Frame(tabs, padding=12)
    controls = ttk.Frame(tabs, padding=("14p", "10p"))
    audio = ttk.Frame(tabs, padding=12)
    tabs.add(graphics, text="Display")
    tabs.add(gameplay, text="Gameplay")
    tabs.add(practice, text="Practice")
    tabs.add(controls, text="Controls")
    tabs.add(audio, text="Audio")
    graphics.columnconfigure(1, weight=1)
    gameplay.columnconfigure(1, weight=1)
    practice.columnconfigure(1, weight=1)

    def select_option(parent, row, key, label, options, *, width=17):
        values, labels = zip(*options)
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, "10p"), pady="4p")
        option = ttk.Combobox(parent, state="readonly", values=labels, font=body_font, width=width)
        option.current(values.index(settings[key]))
        option.grid(row=row, column=1, sticky="ew", pady="4p")
        return option

    resolution = select_option(graphics, 0, "resolution", "Resolution", RESOLUTIONS)
    aspect = select_option(graphics, 1, "aspect", "Aspect ratio", ASPECT_RATIOS)
    aa = select_option(graphics, 2, "aa", "Anti-aliasing", AA_MODES)
    af = select_option(graphics, 3, "af", "Anisotropic filtering",
                       tuple((level, f"{level}×" if level else "Off") for level in AF_LEVELS))
    crt = select_option(graphics, 4, "crt", "CRT preset", CRT_MODES)
    border = select_option(graphics, 5, "border", "Sinden border", BORDERS)
    ttk.Checkbutton(graphics, text="Show FPS", variable=show_fps).grid(
        row=6, column=0, sticky="w", pady=("5p", 0))
    ttk.Checkbutton(graphics, text="VSync", variable=vsync).grid(
        row=6, column=1, sticky="w", pady=("5p", 0))
    ttk.Checkbutton(graphics, text="Start Direct Play in fullscreen", variable=direct_fullscreen,
                    command=lambda: save_startup_option("direct_fullscreen", direct_fullscreen)).grid(row=7, column=0, columnspan=2, sticky="w", pady=("5p", 0))
    ttk.Checkbutton(graphics, text="Low Latency Mode", variable=low_latency).grid(row=8, column=0, sticky="w", pady=("5p", 0))
    ttk.Checkbutton(graphics, text="Bicubic smoothing", variable=options["bicubic"]).grid(
        row=8, column=1, sticky="w", pady=("5p", 0))
    ttk.Checkbutton(graphics, text="Single-field display",
                    variable=options["single_field"]).grid(row=9, column=0, sticky="w", pady=("5p", 0))
    ttk.Checkbutton(graphics, text="Title stabilization",
                    variable=options["title_stable"]).grid(row=9, column=1, sticky="w", pady=("5p", 0))
    difficulty = select_option(gameplay, 0, "difficulty", "Difficulty", DIFFICULTY_PRESETS, width=32)
    ttk.Label(gameplay,
              text="HP changes apply to the starting health of zombies, vampires, and villagers. "
                   "Values are relative to the default preset (E).",
              style="Muted.TLabel", wraplength="260p", justify="left").grid(
                  row=1, column=0, columnspan=2, sticky="w", pady=("3p", "9p"))
    ttk.Checkbutton(gameplay, text="Free Play (no credits required)", variable=free_play).grid(
        row=2, column=0, columnspan=2, sticky="w", pady=("5p", 0))
    ttk.Checkbutton(gameplay, text="MAME network outputs (TCP 8000)", variable=cabinet_outputs,
                    command=lambda: save_startup_option("cabinet_outputs", cabinet_outputs)).grid(
        row=3, column=0, columnspan=2, sticky="w", pady=("5p", 0))
    ttk.Checkbutton(gameplay, text="Infinite Ammo", variable=options["infinite_ammo"]).grid(
        row=4, column=0, sticky="w", pady=("10p", 0))
    ttk.Checkbutton(gameplay, text="Infinite Lives", variable=options["infinite_lives"]).grid(
        row=4, column=1, sticky="w", pady=("10p", 0))
    ttk.Label(gameplay, text="With either assist enabled, arcade and practice records are not saved.",
              style="Muted.TLabel", wraplength="260p").grid(row=5, column=0, columnspan=2, sticky="w", pady=("4p", 0))
    ttk.Button(gameplay, text="Arcade Test Menu", command=lambda: play(service=True)).grid(
        row=6, column=0, columnspan=2, sticky="w", pady=("10p", 0))
    ttk.Label(gameplay, text="Up / Down to select, Enter to confirm, F2 for Service. "
              "Test changes are temporary. Quit to return to normal play.",
              style="Muted.TLabel", wraplength="260p").grid(row=7, column=0, columnspan=2, sticky="w", pady=("4p", 0))
    practice_chapter = select_option(practice, 0, "practice_chapter", "Chapter", PRACTICE_CHAPTERS)
    practice_entry = select_option(practice, 1, "practice_entry", "Start at", practice_entries(settings["practice_chapter"]))

    def update_practice_entries(_event):
        chapter = PRACTICE_CHAPTERS[practice_chapter.current()][0]
        previous = practice_entry.get()
        labels = [label for _, label in practice_entries(chapter)]
        practice_entry.configure(values=labels, state="readonly" if len(labels) > 1 else "disabled")
        practice_entry.current(labels.index(previous) if previous in labels else 0)

    practice_chapter.bind("<<ComboboxSelected>>", update_practice_entries)
    update_practice_entries(None)
    ttk.Label(practice, text="Use Retry in the pause menu to restart the selected encounter.",
              style="Muted.TLabel", wraplength="260p", justify="left").grid(
                  row=2, column=0, columnspan=2, sticky="w", pady=("5p", 0))
    controls.columnconfigure(1, weight=1)
    ttk.Label(controls, text="Player input").grid(row=0, column=0, padx=(0, "14p"), pady=(0, "9p"), sticky="w")
    player_mode = ttk.Combobox(controls, state="readonly", values=PLAYER_MODES, font=body_font)
    player_mode.current(settings["player_mode"])
    player_mode.grid(row=0, column=1, pady=(0, "9p"), sticky="ew")
    players = ttk.Notebook(controls)
    players.grid(row=1, column=0, columnspan=2, sticky="ew")
    player_one = ttk.Frame(players, padding=("10p", "8p"))
    player_two = ttk.Frame(players, padding=("10p", "8p"))
    mouse_calibration = ttk.Frame(players, padding=("10p", "8p"))
    players.add(player_one, text="Player 1")
    players.add(player_two, text="Player 2")
    players.add(mouse_calibration, text="Mouse Calibration")
    player_one.columnconfigure(1, weight=1)
    player_two.columnconfigure(1, weight=1)
    control_label_gap = (0, "14p")
    crosshair_gap = (0, "8p")

    ttk.Label(mouse_calibration,
              text="Adjust where Player 1’s mouse shots land relative to the crosshair. "
                   "Positive values move shots right or down. Offsets scale with the game image.",
              style="Muted.TLabel", wraplength="270p", justify="left").grid(
                  row=0, columnspan=2, sticky="w", pady=(0, "12p"))
    for row, (key, label) in enumerate(MOUSE_OFFSETS, start=1):
        ttk.Label(mouse_calibration, text=f"{label} (px)").grid(
            row=row, column=0, sticky="w", padx=control_label_gap, pady=(0, "8p"))
        ttk.Spinbox(mouse_calibration, from_=-MOUSE_OFFSET_LIMIT, to=MOUSE_OFFSET_LIMIT, increment=1,
                    textvariable=mouse_offsets[key], width=6, font=body_font).grid(
                        row=row, column=1, sticky="w", pady=(0, "8p"))

    def reset_mouse_calibration():
        for value in mouse_offsets.values():
            value.set("0")

    ttk.Button(mouse_calibration, text="Reset calibration", command=reset_mouse_calibration).grid(
        row=len(MOUSE_OFFSETS) + 1, columnspan=2, sticky="w", pady=("5p", 0))

    def crosshair_controls(parent, prefix):
        from tkinter import filedialog

        path_setting = custom_sights[prefix + "custom_crosshair"]
        variants = SIGHTS if path_setting.get() else SIGHTS[:-1]
        ttk.Label(parent, text="Crosshair").grid(row=0, column=0, sticky="w", padx=control_label_gap, pady=crosshair_gap)
        picker = ttk.Combobox(parent, state="readonly", values=[label for _, label in variants], font=body_font, width=19)
        styles = [value for value, _ in variants]
        selected = settings[prefix + "sight"]
        picker.current(styles.index(selected) if selected in styles else 0)
        picker.grid(row=0, column=1, sticky="ew", pady=crosshair_gap)
        sizing = ttk.Frame(parent)
        sizing.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, "8p"))
        for index, (suffix, label) in enumerate((("sight_size", "Size (%)"), ("sight_thickness", "Thickness (%)"))):
            key = prefix + suffix
            ttk.Label(sizing, text=label).grid(row=0, column=2 * index, padx=(0, "6p"))
            ttk.Spinbox(sizing, from_=50, to=SIGHT_LIMITS[key], increment=10,
                        textvariable=sight_sizes[key], width=5, font=body_font).grid(
                            row=0, column=2 * index + 1, padx=(0, "14p"))
        description = tk.StringVar(value=Path(path_setting.get()).name or "PNG center is the aim point")

        def choose_png():
            chosen = filedialog.askopenfilename(parent=window, filetypes=[("PNG images", "*.png")])
            if not chosen:
                return
            path = Path(chosen)
            try:
                with path.open("rb") as source:
                    header = source.read(24)
                if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
                    raise ValueError("Select a valid PNG image.")
                if any(size < 1 or size > 512 for size in struct.unpack_from(">II", header, 16)):
                    raise ValueError("Use a PNG up to 512 × 512 pixels.")
                tk.PhotoImage(master=parent, file=str(path))
            except (OSError, ValueError, tk.TclError) as error:
                messagebox.showerror("Custom Crosshair", str(error), parent=window)
                return
            path_setting.set(str(path.resolve()))
            description.set(path.name)
            picker.configure(values=[label for _, label in SIGHTS])
            picker.current(len(SIGHTS) - 1)

        ttk.Button(parent, text="Choose PNG…", command=choose_png).grid(row=2, column=0, sticky="w", padx=control_label_gap)
        ttk.Label(parent, textvariable=description, style="Muted.TLabel", wraplength="175p").grid(
            row=2, column=1, sticky="w", pady=(0, "8p"))
        return picker

    sight = crosshair_controls(player_one, "")
    p2_sight = crosshair_controls(player_two, "p2_")
    for row, (key, label, _) in enumerate(BINDINGS, start=3):
        ttk.Label(player_one, text=label).grid(row=row, column=0, sticky="w", padx=control_label_gap)
        ttk.Button(player_one, textvariable=binding_text[key],
                   command=lambda key=key, label=label: bind_action(key, label)).grid(
                       row=row, column=1, sticky="ew", pady="3p")
    ttk.Button(player_one, text="Reset bindings", command=reset_bindings).grid(
        row=len(BINDINGS) + 3, column=1, sticky="ew", pady=("5p", "8p"))
    ttk.Checkbutton(player_one, text="Raw mouse input", variable=raw_mouse).grid(
        row=len(BINDINGS) + 4, columnspan=2, sticky="w", pady="2p")
    ttk.Label(player_two, text="Controller buttons", style="Heading.TLabel").grid(
        row=3, columnspan=2, sticky="w", pady=("5p", "4p"))
    p2_pickers = {}

    def select_p2_button(chosen):
        code = p2_pickers[chosen].current()
        if code:
            for key, picker in p2_pickers.items():
                if key != chosen and picker.current() == code:
                    picker.current(0)

    for row, (key, label, default) in enumerate(P2_BINDINGS, start=4):
        ttk.Label(player_two, text=label).grid(row=row, column=0, sticky="w", padx=control_label_gap)
        picker = ttk.Combobox(player_two, state="readonly", values=(f"Default ({default})", *PAD_BUTTONS[1:]),
                              font=body_font, width=19)
        picker.current(settings[key])
        picker.grid(row=row, column=1, sticky="ew", pady="3p")
        picker.bind("<<ComboboxSelected>>", lambda event, key=key: select_p2_button(key))
        p2_pickers[key] = picker
    ttk.Label(player_two, text="For two light guns, select Two Light Guns above and pull each trigger when prompted.",
              style="Muted.TLabel", wraplength="270p", justify="left").grid(
                  row=len(P2_BINDINGS) + 4, columnspan=2, sticky="w", pady=("9p", 0))
    audio.columnconfigure(0, weight=1)
    for row, (key, label, _, maximum) in enumerate(VOLUMES):
        level = levels[key]
        ttk.Label(audio, text=f"{label} (%)").grid(row=2 * row, column=0, sticky="w")
        ttk.Label(audio, textvariable=level, style="Heading.TLabel").grid(row=2 * row, column=1, sticky="e")
        ttk.Scale(audio, from_=0, to=maximum, orient="horizontal", length="170p", variable=level,
                  style="Mixer.Horizontal.TScale", takefocus=True,
                  command=lambda value, level=level: level.set(round(float(value)))).grid(
                      row=2 * row + 1, column=0, columnspan=2, sticky="ew", pady=("2p", "10p"))
    side_card = None
    open_panel = None

    def toggle_side_panel(panel_name):
        nonlocal side_card, open_panel
        settings_x = panel.winfo_rootx()
        y = window.winfo_y()
        if side_card is not None:
            side_card.destroy()
            side_card = None
            side_buttons[open_panel].configure(text=open_panel)
        open_panel = None if open_panel == panel_name else panel_name
        if open_panel is not None:
            close = lambda: toggle_side_panel(panel_name)
            if open_panel == "Ranking":
                side_card = ranking_card(deck, arcade_sram_path, arcade_sram_seed_path, practice_records_path, close)
            elif open_panel == "Sound Test":
                side_card = sound_test_card(deck, sound_data_path, close)
            else:
                side_card = game_info_card(deck, binding_text, close)
            side_card.grid(row=0, column=0, sticky="n", padx=(0, 10))
            side_buttons[open_panel].configure(text=f"Hide {open_panel}")
        window.update_idletasks()
        width = window.winfo_reqwidth()
        x = settings_x - panel.winfo_x() - deck.winfo_x()
        x = min(max(x, 12), max(12, window.winfo_screenwidth() - width - 12))
        window.geometry(f"+{x}+{max(y, 12)}")

    actions = ttk.Frame(panel)
    actions.grid(sticky="ew", pady=(10, 0))
    actions.columnconfigure(3, weight=1)
    side_buttons = {}
    for column, title in enumerate(("Game Info", "Ranking", "Sound Test")):
        side_button = ttk.Button(actions, text=title, command=lambda title=title: toggle_side_panel(title))
        side_button.grid(row=0, column=column, padx=(0, 8))
        side_buttons[title] = side_button
    button = ttk.Button(actions, text="Start Game", style="Play.TButton", command=play)
    button.grid(row=0, column=3, sticky="ew")
    button.bind("<Return>", lambda event: play())
    tabs.bind("<<NotebookTabChanged>>", lambda event: button.configure(
        text="Start Practice" if tabs.select() == str(practice) else "Start Game"))
    if not owns_window:
        window.bind("<Escape>", lambda event: toggle_side_panel(open_panel) if open_panel else window.destroy())
        return choice

    # Keep the settings editor and the direct-play path independent of the home view.
    compact = window.winfo_screenheight() < 790 or window.winfo_screenwidth() < 1120
    scale = 2 / 3 if compact else 1
    def px(value):
        return round(value * scale)

    home = tk.Canvas(window, width=px(1080), height=px(694), bg=INK, highlightthickness=0)
    violet = "#cf9aff"

    def label(x, y, text, size, color=TEXT, family="Segoe UI"):
        home.create_text(px(x), px(y), text=text, anchor="nw", fill=color, font=(family, -px(size)))

    def action(x, y, width, height, title, command, *, primary=False, nav=False):
        bg = violet if primary else "#15161b" if nav else "#2b2935"
        control = tk.Button(home, text=title, command=command, background=bg,
                            foreground=INK if primary else TEXT, relief="flat", borderwidth=0,
                            activebackground=HOVER, activeforeground=TEXT, cursor="hand2",
                            font=("Segoe UI Semibold", -px(18 if primary else 16)))
        control.bind("<Return>", lambda event: control.invoke())
        control.bind("<Enter>", lambda event: control.configure(background="#e5c4ff" if primary else HOVER))
        control.bind("<Leave>", lambda event: control.configure(background=bg))
        home.create_window(px(x), px(y), anchor="nw", width=px(width), height=px(height), window=control)
        return control

    def show_home():
        if open_panel:
            toggle_side_panel(open_panel)
        deck.grid_remove()
        home.grid(row=0, column=0)
        window.eval("tk::PlaceWindow . center")
        start.focus_set()

    def edit(tab=graphics, side=None):
        home.grid_remove()
        deck.grid()
        tabs.select(tab)
        window.eval("tk::PlaceWindow . center")
        if side:
            toggle_side_panel(side)
        tabs.focus_set()

    def arcade():
        tabs.select(gameplay)
        play()

    def back(event=None):
        if open_panel:
            toggle_side_panel(open_panel)
        elif deck.winfo_ismapped():
            show_home()
        else:
            window.destroy()

    home.create_rectangle(0, 0, px(1080), px(73), fill="#15161b", outline="")
    for x, color in zip((32, 46, 60), (ACCENT, violet, "#ffda99")):
        home.create_polygon(*(px(i) for i in (x,22,x+10,22,x+21,37,x+10,52,x,52,x+11,37)),
                            fill=color)
    label(92, 12, "VN", 21, family="Segoe UI Black")
    label(92, 40, "A R C A D E", 11, violet)
    label(232, 24, "▷   Play", 16, violet)
    home.create_rectangle(px(216), px(70), px(300), px(73), fill=violet, outline="")
    action(310, 12, 132, 47, "Settings", edit, nav=True)
    action(443, 12, 132, 47, "Game Info", lambda: edit(controls, "Game Info"), nav=True)
    action(951, 12, 96, 47, "Quit   ×", window.destroy, nav=True)
    home.create_rectangle(px(32), px(95), px(1048), px(485), fill=PANEL, outline=BORDER)
    home.art = None
    art = Path(__file__).with_name("castle.png")
    if art.is_file():
        source = tk.PhotoImage(master=window, file=str(art))
        home.art = source.subsample(3 if compact else 2)
    if os.environ.get("SVEA_HIDE_DEFAULTS") == "1":
        home.art = None
    default_art = home.art
    home.art = _art_photo(window, px(1016), px(390)) or default_art
    artwork_id = home.create_image(px(540), px(290), image=home.art or "")
    def change_art(reset=False):
        if reset:
            _art_file().unlink(missing_ok=True)
            home.art = default_art
        else:
            home.art = _art_photo(window, px(1016), px(390), True) or home.art
        home.itemconfigure(artwork_id, image=home.art or "")
    action(580, 12, 130, 47, "Artwork", change_art, nav=True)
    action(718, 12, 135, 47, "Reset art", lambda: change_art(True), nav=True)
    label(62, 125, "ARCADE  /  LOCAL PLAY", 13, violet, "Segoe UI Semibold")
    label(60, 157, "Vampire Night", 34, family="Segoe UI Black")
    start = action(62, 254, 306, 62, "Play Arcade", arcade, primary=True)
    action(62, 328, 306, 62, "Practice", lambda: edit(practice))
    label(34, 508, "ARCADE TOOLS", 13, violet, "Segoe UI Semibold")
    action(32, 541, 152, 54, "Ranking", lambda: edit(gameplay, "Ranking"))
    action(195, 541, 152, 54, "Sound Test", lambda: edit(audio, "Sound Test"))
    action(358, 541, 176, 54, "Arcade Test Menu", lambda: play(service=True))
    home.create_line(px(32), px(619), px(1048), px(619), fill=BORDER)
    label(34, 644, "Tab    Navigate         Enter    Select         Esc    Back", 15, MUTED)
    action(880, 636, 168, 40, "Buy me a coffee", open_coffee)
    ttk.Button(heading, text="‹  Home", command=show_home).grid(row=0, column=3, rowspan=2, padx=(8, 0))
    window.bind("<Escape>", back)
    show_home()
    window.mainloop()
    return choice


def game_settings_environment(settings, launch_practice):
    env = dict(VPN3_RESOLUTION=settings["resolution"], VPN3_ASPECT_RATIO=settings["aspect"],
               VPN3_DIFFICULTY=settings["difficulty"], VPN3_AA=settings["aa"],
               VPN3_AF=str(settings["af"]), VPN3_SIGHT=settings["sight"], VPN3_P2_SIGHT=settings["p2_sight"],
               VPN3_CRT=settings["crt"], VPN3_LATENCY=str(int(settings["low_latency"])), VPN3_SHOW_FPS=str(int(settings["show_fps"])),
               VPN3_PLAYER_MODE=str(settings["player_mode"]), VPN3_SINDEN_BORDER=str(settings["border"]),
               VPN3_VSYNC=str(int(settings["vsync"])))
    env.update({f"VPN3_BIND_{key.upper()}": str(settings[key]) for key, _, _ in BINDINGS})
    env.update({f"VPN3_{key.upper()}": str(settings[key]) for key, _, _ in P2_BINDINGS})
    env.update({f"VPN3_VOLUME_{key.upper()}": str(settings[key]) for key, _, _, _ in VOLUMES})
    env.update({f"VPN3_{key.upper()}": str(settings[key]) for key in SIGHT_LIMITS})
    env.update({f"VPN3_{key.upper()}": str(settings[key]) for key, _ in MOUSE_OFFSETS})
    env.update({f"VPN3_{key.upper()}": settings[key] for key in CUSTOM_SIGHTS})
    if settings["raw_mouse"]:
        env["VPN3_RAW_MOUSE"] = "1"
    for key, variable in (("bicubic", "VPN3_BICUBIC"), ("single_field", "VPN3_FIELD"),
                          ("title_stable", "VPN3_TITLE_STABLE"),
                          ("infinite_lives", "VPN3_INFINITE_LIVES"), ("infinite_ammo", "VPN3_INFINITE_AMMO")):
        if settings.get(key):
            env[variable] = "1"
    if settings["cabinet_outputs"]:
        env["VPN3_CABINET_OUTPUTS"] = "1"
    if settings["free_play"] or launch_practice:
        env["VPN3_FREE_PLAY"] = "1"
    if launch_practice:
        env["VPN3_PRACTICE_CHAPTER"] = str(settings["practice_chapter"])
        env["VPN3_PRACTICE_ENTRY"] = settings["practice_entry"]
    return env


def seed_shader_cache(cache, archive):
    if not archive.is_file():
        return
    empty_sizes = {"d3d_shaders_sm50.idx": 4, "d3d_shaders_sm50.bin": 0}
    try:
        # Publish the index and bytecode together before another launcher starts the game.
        with cache.with_suffix(".lock").open("a+b") as lock:
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            if cache.is_symlink() or cache.is_junction():
                return
            entries = tuple(cache.iterdir()) if cache.exists() else ()
            if any(path.name not in empty_sizes or path.is_symlink() or not path.is_file()
                   or path.stat().st_size > empty_sizes[path.name] for path in entries):
                return

            with tempfile.TemporaryDirectory(prefix=".shader-cache-", dir=cache.parent) as temporary:
                staged = Path(temporary)
                with ZipFile(archive) as source:
                    for name in empty_sizes:
                        with source.open(name) as packed, (staged / name).open("wb") as unpacked:
                            shutil.copyfileobj(packed, unpacked)
                for path in entries:
                    path.unlink()
                if cache.exists():
                    cache.rmdir()
                staged.rename(cache)
    except (OSError, BadZipFile, KeyError):
        # The renderer can compile shaders normally if the bundled cache is unavailable.
        pass


def run_game(command, directory, env, settings, launch_practice, settings_path, pause_path, *, wait_for_exit=False):
    with (directory / "play-d3d11.log").open("wb") as log:
        while True:
            child = subprocess.Popen(command, cwd=directory,
                                     env=env | game_settings_environment(settings, launch_practice),
                                     creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT)
            try:
                message = f"Performance CPU sets selected for the game. {select_performance_cores(child.pid)}\n"
            except (AttributeError, OSError, ValueError) as error:
                message = f"Windows will select CPU cores for the game. {error}\n"
            log.write(message.encode("utf-8"))
            log.flush()
            if not launch_practice:
                return child.wait() if wait_for_exit else None
            result = child.wait()
            if result != PRACTICE_RETRY_STATUS:
                return result if wait_for_exit else None
            settings = load_settings(settings_path, pause_path, baseline=settings)


def main():
    parser = argparse.ArgumentParser(description="Start Vampire Night Recomp")
    parser.add_argument("--resolution", choices=[value for value, _ in RESOLUTIONS])
    parser.add_argument("--aspect", choices=[value for value, _ in ASPECT_RATIOS])
    parser.add_argument("--difficulty", choices=[value for value, _ in DIFFICULTY_PRESETS])
    parser.add_argument("--aa", choices=[value for value, _ in AA_MODES])
    parser.add_argument("--af", type=int, choices=AF_LEVELS)
    parser.add_argument("--crt", choices=[value for value, _ in CRT_MODES])
    parser.add_argument("--chapter", type=int, choices=dict(PRACTICE_CHAPTERS))
    parser.add_argument("--practice-entry", choices=sorted({entry for chapter, _ in PRACTICE_CHAPTERS
                                                            for entry, _ in practice_entries(chapter)}))
    parser.add_argument("--direct-play", action="store_true", help="Start a regular game with the saved settings.")
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    output = Path(__file__).resolve().parent
    work = Path(os.environ.get("VPN3_GAME_WORKSPACE", output.parent / "work"))
    output = Path(os.environ.get("VPN3_PROFILE_DIR", output))
    output.mkdir(parents=True, exist_ok=True)
    settings_path = output / "Vampire-Night-installningar.json"
    pause_path = output / "Vampire-Night-pause-settings.ini"
    arcade_sram_path = output / "Vampire-Night-arcade-sram.bin"
    practice_records_path = output / "Vampire-Night-practice-records.tsv"
    settings = load_settings(settings_path, pause_path)
    setting_overrides = ("resolution", "aspect", "aa", "af", "crt", "difficulty")
    for key in setting_overrides:
        value = getattr(options, key)
        if value is not None:
            settings[key] = value
    game = work / "vpn3-prototype-run"
    tools = Path(os.environ.get("VPN3_BUILD_TOOLCHAIN", work))
    run_directory = game / "hidden-upstream-smoke"
    guest = game / "VPNGAME-VPN3.elf"
    daemon = game / "arcade-boot/DAEMON.IRX"
    resources = tools / "deps/pcsx2-646df006a4/bin/resources"
    dependency_bin = tools / "deps/kzgs-deps/deps/bin"
    for path in (guest, daemon, resources / "shaders/dx11/arcade-crt.fx"):
        if not path.is_file():
            raise FileNotFoundError(f"A local game file is missing. {path}")
    for path in (game / "FS", game / "mc0", game / "TBL", resources / "shaders", dependency_bin):
        if not path.is_dir():
            raise FileNotFoundError(f"A game or graphics folder is missing. {path}")

    launch_practice = options.chapter is not None
    if options.practice_entry and not launch_practice:
        parser.error("--practice-entry requires --chapter")
    if launch_practice:
        settings["practice_chapter"] = options.chapter
        settings["practice_entry"] = options.practice_entry or "start"
        if settings["practice_entry"] not in dict(practice_entries(options.chapter)):
            parser.error("This practice entry is unavailable for the selected chapter")
    interactive = not (options.check or options.direct_play or options.resolution or launch_practice)
    service = False
    if interactive:
        settings = choose_settings(settings, arcade_sram_path=arcade_sram_path,
                                   arcade_sram_seed_path=game / "arcade-boot/SRAM.bin",
                                   practice_records_path=practice_records_path,
                                   sound_data_path=game / "FS", settings_path=settings_path)
        if settings is None:
            return
        launch_practice = settings.pop("launch_practice")
        service = settings.pop("arcade_test")

    executable = tools / "vpn3-host.exe" if os.environ.get("VPN3_PORTABLE_BUILD") else run_directory / "v6-practice-records.exe"
    if not executable.is_file():
        raise FileNotFoundError(f"A local game file is missing. {executable}")
    if options.check:
        print(f"Launcher found {executable}. "
              f"Resolution {settings['resolution']}, aspect ratio {settings['aspect']}, "
              f"AA {settings['aa']}, AF {settings['af']}, CRT {settings['crt']}. "
              f"Difficulty {dict(DIFFICULTY_PRESETS)[settings['difficulty']]}. "
              f"Crosshair {dict(SIGHTS)[settings['sight']]}. Master volume {settings['master']}%. "
              f"Player input {PLAYER_MODES[settings['player_mode']]}.")
        if launch_practice:
            chapter = settings["practice_chapter"]
            print(f"Chapter Practice. Chapter {chapter}, {dict(practice_entries(chapter))[settings['practice_entry']]}.")
        return

    if interactive:
        save_settings_file(settings_path, settings)
        pause_path.unlink(missing_ok=True)

    env = {key: value for key, value in os.environ.items() if not key.startswith("VPN3_")}
    env.update(VPN3_PLAY="1", VPN3_IOPRP_PROBE="1", VPN3_DAEMON_IRX=str(daemon), VPN3_IDLE_VBLANK="1",
               PS2X_GS_ASYNC="1", PS2X_GS_THREADS="2", PS2X_VU1_KZVU="1", PS2X_VU1_XGKICK_TIMING="1",
               PS2X_KZGS="1", PS2X_KZGS_RESOURCES=str(resources), PS2X_IOP_THREAD="1", PS2X_VIF1_THREAD="1",
               PS2X_VIF1_SHARE_VU_RAM="1",
               VPN3_SCREENSHOT_DIR=str(output / "Vampire-Night-skarmbilder"))
    if options.direct_play and settings["direct_fullscreen"]:
        env["VPN3_START_FULLSCREEN"] = "1"
    if service:
        env["VPN3_ARCADE_TEST"] = "1"
    elif not (settings["infinite_ammo"] or settings["infinite_lives"]):
        if launch_practice:
            env["VPN3_PRACTICE_RECORDS"] = str(practice_records_path)
        else:
            env["VPN3_ARCADE_SRAM"] = str(arcade_sram_path)
    if launch_practice or all(getattr(options, key) is None for key in setting_overrides):
        env["VPN3_PAUSE_SETTINGS"] = str(pause_path)
    shader_cache = work / "vpn3-d3d11-shader-cache"
    seed_shader_cache(shader_cache, Path(__file__).resolve().parent / "vpn3-prototype/d3d11-shader-cache.zip")
    shader_cache.mkdir(exist_ok=True)
    env["PS2X_KZGS_CACHE"] = str(shader_cache)
    env["PATH"] = str(dependency_bin) + os.pathsep + env.get("PATH", "")
    return run_game([str(executable), str(guest)], run_directory, env, settings, launch_practice,
                    settings_path, pause_path, wait_for_exit=options.direct_play)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError as error:
        if "--check" in sys.argv:
            raise
        ctypes.windll.user32.MessageBoxW(None, str(error), "Vampire Night Recomp", 0x10)
