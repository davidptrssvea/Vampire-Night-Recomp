"""First-run Windows launcher for a local arcade dump."""

import argparse
from contextlib import contextmanager
import ctypes
import json
import msvcrt
import os
from pathlib import Path
import queue
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import NamedTuple

APP = Path(__file__).resolve().parent
TOOLS = APP / "tools"
sys.path.insert(0, str(APP / "outputs/vpn3-prototype"))
from discover_dump import find_dump

PYTHON = Path(sys.executable).with_name("python.exe")
PYTHONW = Path(sys.executable).with_name("pythonw.exe")
LAUNCHER = APP / "outputs/Starta-Vampire-Night-snabbare.pyw"
IMPORTER = APP / "work/build_vpn3_portable_guest.py"
FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
GAME_EXECUTABLE = "Vampire Night Recomp.exe"
DIRECT_EXECUTABLE = "Vampire Night Recomp - Direct Play.exe"
LEGACY_EXECUTABLE = "Vampire Night Export.exe"
INSTALL_DATA = ".vpn3"
INSTALL_MARKER = "vampire-night-installation"
LOCATION_FILE = "installation.json"
LAUNCHER_FILES = (
    Path("outputs/castle.png"),
    Path("tools/vpn3-host.exe"),
    Path("outputs/vpn3-prototype/vampire_night_sound_test.py"),
    Path("outputs/vpn3-prototype/d3d11-shader-cache.zip"),
    Path("setup.pyw"),
    LAUNCHER.relative_to(APP),
)


class DumpFile(NamedTuple):
    key: str
    title: str
    filter: tuple[str, str]
    description: str
    example: str


FILES = (
    DumpFile("dongle", "Arcade dongle", ("Dongle images and archives", "*.ps2 *.bin *.zip"),
             "VPN3 Ver.B (.ps2, .bin or vnight.zip). Select VPN2 Ver.B manually for experimental support.",
             "NM00003 VPN3, Ver.B.ps2 or vnight.zip"),
    DumpFile("disc", "Arcade disc", ("CHD disc images", "*.chd"),
             "Vampire Night NM00003 arcade CD-ROM in CHD v5 format (.chd). The disc name may include VPN1.",
             "NM00003 VPN1 CD0 (CD-ROM).chd"),
    DumpFile("bios", "System 246 BIOS", ("System 246 images", "*.8g *.7d *.bin *.rom"),
             "System 246 BIOS ROM (.8g, .7d, .bin or .rom). If it is in a ZIP, extract the ROM first.",
             "r27v1602f.8g or r27v1602f.7d"),
)


class BuildProgress:
    phases = (
        ("import", "Importing arcade files", 20),
        ("translate", "Translating the game", 28),
        ("prepare", "Preparing compiler batches", 21),
        ("compile", "Compiling the game", 0),
        ("finish", "Linking and saving the game", 5),
    )
    index = {name: position for position, (name, _, _) in enumerate(phases)}
    prefix = "VPN3 PROGRESS "

    def __init__(self):
        self.started = self.phase_started = time.monotonic()
        self.phase = 0
        self.durations = [duration for _, _, duration in self.phases]
        self.percent = 0
        self.batches = 0
        self.done = 0
        self.fraction = 0.0
        self.observed_seconds = 0.0
        self.compile_workers = 0
        self.durations[self.index["compile"]] = 280

    def receive(self, message):
        if not message.startswith(self.prefix):
            return
        event = json.loads(message[len(self.prefix):])
        phase = self.index.get(event.get("phase"))
        if phase is None or phase < self.phase:
            return
        now = time.monotonic()
        if phase != self.phase:
            self.phase = phase
            self.phase_started = now
        if workers := event.get("workers"):
            self.compile_workers = workers
            # A starting estimate in worker-seconds, refined as actual batches finish.
            self.durations[self.index["compile"]] = 550 / workers + 2 * workers
        if event["phase"] == "compile":
            self.batches = event["batches"]
            self.done = event["done"]
            self.fraction = event["weight"] / event["total_weight"]
            self.observed_seconds = now - self.phase_started

    def snapshot(self):
        now = time.monotonic()
        elapsed = now - self.phase_started
        key, title, _ = self.phases[self.phase]
        duration = self.durations[self.phase]
        fraction = min(0.9, elapsed / duration)
        detail = ""
        if key == "compile":
            fraction = self.fraction
            detail = f"{self.done} of {self.batches} batches"
            if self.done >= 4 and fraction > 0 and self.observed_seconds >= 6:
                # Blend in the observed rate, using a larger share as work completes.
                observed = self.observed_seconds / fraction
                blend = min(1.0, fraction * 3)
                duration += (observed - duration) * blend
        before = sum(self.durations[:self.phase])
        self.percent = max(self.percent, min(99, int(
            100 * (before + self.durations[self.phase] * fraction) / sum(self.durations))))
        remaining = max(0.0, duration - elapsed) + sum(self.durations[self.phase + 1:])
        if key == "finish" and remaining <= 5:
            estimate = "Finishing up…"
        elif not self.compile_workers or elapsed > duration + 12:
            estimate = "Updating time estimate…"
        else:
            estimate = f"About {format_duration(round(remaining / 5) * 5 or 5)} remaining"
        return (f"Step {self.phase + 1} of {len(self.phases)} · {title}", detail, self.percent,
                f"{estimate} · {format_duration(int(now - self.started))} elapsed")


def format_duration(seconds):
    minutes, seconds = divmod(seconds, 60)
    if not minutes:
        return f"{seconds} sec"
    return f"{minutes} min {seconds} sec" if seconds else f"{minutes} min"


def home_path():
    return Path(os.environ.get("VPN3_PORTABLE_HOME", Path(os.environ["LOCALAPPDATA"]) / "Vampire Night Export"))


def initial_install_folder(home):
    default_home = (Path(os.environ["LOCALAPPDATA"]) / "Vampire Night Export").resolve()
    return Path.home() / "Games" / "Vampire Night Recomp" if home == default_home else home / "Installed Game"


@contextmanager
def importing(home, name="setup.lock"):
    with (home / name).open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise RuntimeError("Another Vampire Night setup is already running.") from error
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def active_game(home):
    receipt = home / "game.json"
    try:
        state = json.loads(receipt.read_text(encoding="utf-8"))
        name = state["directory"]
        if state["format"] != 1 or not name.startswith("game-") or Path(name).name != name:
            return None
        work = home / name / "work"
        run = work / "vpn3-prototype-run/hidden-upstream-smoke"
        if (run / "v6-practice-records.exe").is_file() and (run / "vpn3-guest.dll").is_file():
            return work
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return None


def installed_executable(folder):
    data = folder / INSTALL_DATA
    if ((data / INSTALL_MARKER).is_file() and (data / "launcher/setup.pyw").is_file() and active_game(data)):
        for name in (GAME_EXECUTABLE, LEGACY_EXECUTABLE):
            executable = folder / name
            if executable.is_file():
                return executable
    return None


def registered_executable(home):
    try:
        folder = Path(json.loads((home / LOCATION_FILE).read_text(encoding="utf-8"))["folder"])
        if folder.is_absolute():
            return installed_executable(folder)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def remember_installation(home, folder):
    with tempfile.NamedTemporaryFile(mode="w", prefix=".installation-", dir=home,
                                     encoding="utf-8", delete=False) as pending:
        json.dump({"folder": str(folder)}, pending)
    temporary = Path(pending.name)
    try:
        temporary.replace(home / LOCATION_FILE)
    finally:
        temporary.unlink(missing_ok=True)


def environment(home, work):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("VPN3_", "PYTHON"))}
    return env | {"VPN3_BUILD_WORKSPACE": str(work), "VPN3_GAME_WORKSPACE": str(work),
                  "VPN3_BUILD_TOOLCHAIN": str(TOOLS), "VPN3_PROFILE_DIR": str(home / "profile"),
                  "VPN3_PORTABLE_BUILD": "1", "PYTHONUTF8": "1",
                  "PATH": str(TOOLS / "deps/kzgs-deps/deps/bin") + os.pathsep + env.get("PATH", "")}


def import_game(home, paths, progress):
    with importing(home):
        # A concurrent setup may have finished while the file chooser was open.
        if installed := active_game(home):
            return installed
        if not ctypes.windll.kernel32.IsProcessorFeaturePresent(40):
            raise RuntimeError("This release requires an x64 processor with AVX2 support.")
        started = time.monotonic()
        stage = Path(tempfile.mkdtemp(prefix="game-", dir=home))
        work = stage / "work"
        arguments = [argument for item in FILES for argument in (f"--{item.key}", str(paths[item.key]))]
        log_path = home / "setup.log"
        with log_path.open("w", encoding="utf-8") as log:
            with subprocess.Popen([PYTHON, "-B", IMPORTER, *arguments], cwd=APP, env=environment(home, work),
                                  creationflags=FLAGS, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as child:
                for line in child.stdout:
                    log.write(line)
                    log.flush()
                    progress(line.strip())
                if child.wait():
                    raise RuntimeError(f"The game could not be prepared. See {log_path} for details.")
        temporary = home / "game.json.pending"
        temporary.write_text(json.dumps({"format": 1, "directory": stage.name,
                                         "setup_seconds": round(time.monotonic() - started, 1)}) + "\n",
                             encoding="utf-8")
        temporary.replace(home / "game.json")
        return work


def open_game(home, work, *, check=False, direct=False):
    # Keep the application data and saves independent of the extracted tools.
    entry = [PYTHON if check else PYTHONW, "-B", LAUNCHER]
    if check:
        entry.append("--check")
    if direct:
        entry.append("--direct-play")
    if check:
        subprocess.run(entry, cwd=APP, env=environment(home, work), creationflags=FLAGS, check=True)
    elif direct:
        return subprocess.run(entry, cwd=APP, env=environment(home, work),
                              creationflags=subprocess.CREATE_NO_WINDOW).returncode
    else:
        subprocess.Popen(entry, cwd=APP, env=environment(home, work), creationflags=subprocess.CREATE_NO_WINDOW)


def publish_launcher(source, executable, data):
    if executable.is_file() and executable.read_bytes() == source.read_bytes():
        return
    pending = data / (source.name + ".pending")
    try:
        shutil.copyfile(source, pending)
        pending.rename(executable)
    finally:
        pending.unlink(missing_ok=True)


def launcher_needs_update(executable):
    runtime = executable.parent / INSTALL_DATA / "launcher"
    return any(not (runtime / path).is_file() or (runtime / path).read_bytes() != (APP / path).read_bytes()
               for path in LAUNCHER_FILES)


def update_installed_launchers(executable):
    folder = executable.parent
    data = folder / INSTALL_DATA
    direct = folder / DIRECT_EXECUTABLE
    regular = folder / GAME_EXECUTABLE
    with importing(data, "install.lock"):
        runtime = data / "launcher"
        if launcher_needs_update(executable):
            # Update the engine before the settings UI exposes new engine options.
            for path in LAUNCHER_FILES:
                target = runtime / path
                pending = target.with_suffix(".pending")
                try:
                    shutil.copyfile(APP / path, pending)
                    pending.replace(target)
                finally:
                    pending.unlink(missing_ok=True)
        if not direct.is_file():
            publish_launcher(APP / "direct-play.exe", direct, data)
        if executable.name == LEGACY_EXECUTABLE and not regular.is_file():
            publish_launcher(APP / "installed-launcher.exe", regular, data)
    return regular


def install_game(home, destination, paths, progress, *, portable=False):
    if not destination.is_absolute():
        raise ValueError("Choose a full path for the installation folder.")
    destination = destination.resolve()
    if destination.is_relative_to(APP):
        raise ValueError("Choose an installation folder outside the setup cache.")
    destination.mkdir(parents=True, exist_ok=True)
    data = destination / INSTALL_DATA
    executable = destination / GAME_EXECUTABLE
    if existing := installed_executable(destination):
        executable = update_installed_launchers(existing)
        if not portable:
            remember_installation(home, destination)
        return executable
    if executable.exists() or executable.is_symlink():
        raise FileExistsError(f"A file named {GAME_EXECUTABLE} already exists here. Choose another folder.")
    try:
        data.mkdir()
    except FileExistsError:
        if data.is_symlink() or data.is_junction() or not (data / INSTALL_MARKER).is_file():
            raise FileExistsError(f"This folder already contains a different {INSTALL_DATA} folder. Choose another folder.")
    else:
        (data / INSTALL_MARKER).touch()
    with importing(data, "install.lock"):
        if installed_executable(destination) is None:
            import_game(data, paths, progress)
            runtime = data / "launcher"
            for name in ("python", "outputs", "tools/deps"):
                shutil.copytree(APP / name, runtime / name, dirs_exist_ok=True)
            shutil.copyfile(APP / "setup.pyw", runtime / "setup.pyw")
            shutil.copyfile(TOOLS / "vpn3-host.exe", runtime / "tools/vpn3-host.exe")
            publish_launcher(APP / "direct-play.exe", destination / DIRECT_EXECUTABLE, data)
            publish_launcher(APP / "installed-launcher.exe", executable, data)
        if not portable:
            remember_installation(home, destination)
    return executable


def show_completed(root, executable, elapsed=None):
    from tkinter import messagebox, ttk

    for child in root.winfo_children():
        child.destroy()
    outer = ttk.Frame(root, padding="18p", style="Deck.TFrame")
    outer.grid(sticky="ew")
    card = ttk.Frame(outer, padding=("18p", "16p"), style="Card.TFrame")
    card.grid(sticky="ew")
    for column in range(3):
        card.columnconfigure(column, weight=1)
    direct = executable.with_name(DIRECT_EXECUTABLE)
    ttk.Label(card, text="Installation complete", style="Title.TLabel").grid(
        row=0, columnspan=3, sticky="w", pady=(0, "12p"))
    files = f"{executable.name}\n{direct.name}" if direct.is_file() else executable.name
    ttk.Label(card, text=files, style="Heading.TLabel").grid(row=1, columnspan=3, sticky="w")
    ttk.Label(card, text=str(executable.parent), wraplength="360p", justify="left").grid(
        row=2, columnspan=3, sticky="w", pady=("4p", "10p"))
    if elapsed is not None:
        ttk.Label(card, text=f"Ready in {format_duration(elapsed)}", style="Muted.TLabel").grid(
            row=3, columnspan=3, sticky="w", pady=(0, "12p"))

    def open_path(path, close=False):
        try:
            os.startfile(path)
        except OSError as error:
            messagebox.showerror("Vampire Night Recomp", str(error), parent=root)
        else:
            if close:
                root.destroy()

    def update_launchers():
        try:
            updated = update_installed_launchers(executable)
        except (OSError, RuntimeError) as error:
            messagebox.showerror("Vampire Night Recomp", str(error), parent=root)
        else:
            show_completed(root, updated, elapsed)

    ttk.Button(card, text="Open Folder", command=lambda: open_path(executable.parent)).grid(
        row=4, column=0, sticky="ew", padx=(0, "7p"))
    launch = ttk.Button(card, text="Open Settings", style="Play.TButton",
                        command=lambda: open_path(executable, close=True))
    launch.grid(row=4, column=1, sticky="ew", padx=(0, "7p"))
    if executable.name == LEGACY_EXECUTABLE:
        ttk.Button(card, text="Update Launchers", command=update_launchers).grid(row=4, column=2, sticky="ew")
    elif not direct.is_file():
        ttk.Button(card, text="Add Direct Play", command=update_launchers).grid(row=4, column=2, sticky="ew")
    elif launcher_needs_update(executable):
        ttk.Button(card, text="Update Launchers", command=update_launchers).grid(row=4, column=2, sticky="ew")
    else:
        ttk.Button(card, text="Direct Play", command=lambda: open_path(direct, close=True)).grid(
            row=4, column=2, sticky="ew")
    def portable_copy():
        root.destroy()
        setup_window(home_path().resolve(), portable_mode=True)

    ttk.Button(card, text="New portable installation", command=portable_copy).grid(
        row=5, columnspan=3, sticky="ew", pady=(10, 0))
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    launch.focus_set()


def setup_window(home, *, completed=None, legacy_game=None, portable_mode=False):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    ui = runpy.run_path(LAUNCHER)
    ui["enable_launcher_dpi"]()
    root = tk.Tk()
    root.title("Vampire Night Recomp")
    root.resizable(False, False)
    ui["launcher_theme"](root)
    if completed is not None:
        show_completed(root, completed)
        root.eval("tk::PlaceWindow . center")
        root.mainloop()
        return
    style = ttk.Style(root)
    style.configure("Import.TEntry", foreground=ui["TEXT"], fieldbackground=ui["FIELD"], padding="5p")
    style.map("Import.TEntry", fieldbackground=[("readonly", ui["FIELD"])],
              foreground=[("readonly", ui["TEXT"])])
    style.configure("Build.Horizontal.TProgressbar", background=ui["ACCENT"], troughcolor=ui["FIELD"])
    outer = ttk.Frame(root, padding="18p", style="Deck.TFrame")
    outer.grid()
    card = ttk.Frame(outer, padding=("18p", "16p"), style="Card.TFrame")
    card.grid(sticky="ew")
    card.columnconfigure(0, weight=1)
    ui["launcher_heading"](card).grid(row=0, columnspan=2, sticky="w", pady=(0, "4p"))
    ttk.Label(card, text="Setup searches the selected dump folder and its subfolders.",
              style="Muted.TLabel", wraplength="360p", justify="left").grid(
                  row=1, columnspan=2, sticky="w", pady=("2p", "9p"))
    values, entries, browse_buttons = {}, {}, []
    messages = queue.SimpleQueue()
    build = None
    destination = tk.StringVar(root, str(initial_install_folder(home)))

    def set_path(key, path):
        values[key].set(str(path))
        entries[key].xview_moveto(1)

    def browse(item):
        chosen = filedialog.askopenfilename(parent=root, title=f"Select {item.title}",
                                            filetypes=(item.filter, ("All files", "*.*")))
        if chosen:
            set_path(item.key, chosen)

    def set_busy(active):
        state = ["disabled" if active else "!disabled"]
        for control in (folder_button, manual_button, *browse_buttons, destination_field, destination_button, portable_button, start):
            control.state(state)
        if legacy_game is not None:
            play_old.state(state)

    def poll_folder():
        try:
            found = messages.get_nowait()
        except queue.Empty:
            root.after(100, poll_folder)
            return
        set_busy(False)
        if isinstance(found, Exception):
            status.set(f"Could not search this folder. {found}")
            return
        for key, path in found.items():
            set_path(key, path)
        if len(found) == len(FILES):
            status.set("Found all three files. Select Set Up Game to continue.")
        elif found:
            names = ", ".join(item.title for item in FILES if item.key in found)
            missing = ", ".join(item.title for item in FILES if not values[item.key].get())
            hint = f" Use Browse for {missing}." if missing else " Review the files before setup."
            status.set(f"Found {names}.{hint}")
            if missing:
                show_manual(True)
        else:
            status.set("No supported files found here. Try another folder or open Manual file selection.")

    def pick_folder():
        chosen = filedialog.askdirectory(parent=root, title="Choose Dump Folder", mustexist=True)
        if not chosen:
            return
        set_busy(True)
        status.set("Searching this folder and its subfolders…")

        def scan():
            try:
                messages.put(find_dump(Path(chosen), TOOLS / "libchdr-ref-build/chdr.dll"))
            except Exception as error:
                messages.put(error)

        threading.Thread(target=scan, daemon=True).start()
        root.after(100, poll_folder)

    folder_button = ttk.Button(card, text="01    Choose Dump Folder…", command=pick_folder)
    folder_button.grid(row=2, columnspan=2, sticky="ew", pady=(0, "7p"))

    def show_manual(visible):
        if visible:
            manual.grid()
        else:
            manual.grid_remove()
        arrow = "▾" if visible else "▸"
        manual_button.configure(text=f"02    {arrow}  Manual file selection")

    manual_button = ttk.Button(card, command=lambda: show_manual(not manual.grid_info()))
    manual_button.grid(row=3, columnspan=2, sticky="w", pady=(0, "9p"))
    manual = ttk.Frame(card)
    manual.columnconfigure(0, weight=1)
    manual.grid(row=4, columnspan=2, sticky="ew")

    for index, item in enumerate(FILES):
        row = index * 3
        values[item.key] = tk.StringVar(master=root)
        ttk.Label(manual, text=item.title, style="Heading.TLabel").grid(row=row, sticky="w")
        ttk.Label(manual, text=f"{item.description}\nExample · {item.example}", style="Muted.TLabel",
                  wraplength="360p", justify="left").grid(row=row + 1, columnspan=2, sticky="w", pady=("1p", "2p"))
        field = ttk.Entry(manual, textvariable=values[item.key], width=52, state="readonly", style="Import.TEntry")
        field.grid(row=row + 2, column=0, sticky="ew", pady=("3p", "11p"))
        entries[item.key] = field
        button = ttk.Button(manual, text="Browse…", command=lambda item=item: browse(item))
        button.grid(row=row + 2, column=1, padx=("7p", 0), pady=("3p", "11p"), sticky="ew")
        browse_buttons.append(button)

    show_manual(False)
    destination_row = 5

    def pick_destination():
        initial = Path(destination.get()).expanduser()
        if not initial.is_absolute():
            initial = Path.home()
        initial = next((path for path in (initial, *initial.parents) if path.is_dir()), Path.home())
        chosen = filedialog.askdirectory(parent=root, title="Choose Installation Folder",
                                            initialdir=initial, mustexist=True)
        if chosen:
            destination.set(str(Path(chosen)))
            destination_field.xview_moveto(1)

    ttk.Label(card, text="03    Install location", style="Heading.TLabel").grid(
        row=destination_row, columnspan=2, sticky="w", pady=("4p", 0))
    ttk.Label(card, text=f"Setup will create {GAME_EXECUTABLE} here.", style="Muted.TLabel").grid(
        row=destination_row + 1, columnspan=2, sticky="w")
    destination_field = ttk.Entry(card, textvariable=destination, width=52, style="Import.TEntry")
    destination_field.grid(row=destination_row + 2, column=0, sticky="ew", pady=("3p", "11p"))
    destination_field.xview_moveto(1)
    destination_button = ttk.Button(card, text="Browse…", command=pick_destination)
    destination_button.grid(row=destination_row + 2, column=1, sticky="ew", padx=("7p", 0), pady=("3p", "11p"))

    portable = tk.BooleanVar(root, value=portable_mode)
    portable_button = ttk.Checkbutton(card, text="Portable installation  /  Skip Windows profile registration",
                                      variable=portable)
    portable_button.grid(row=destination_row + 3, columnspan=2, sticky="w")
    status_row = destination_row + 4
    status = tk.StringVar(root, "First setup may take several minutes.")
    ttk.Label(card, textvariable=status, wraplength="360p", style="Muted.TLabel").grid(
        row=status_row, columnspan=2, sticky="w", pady=(0, "9p"))
    progress_row = ttk.Frame(card)
    progress_row.grid(row=status_row + 1, columnspan=2, sticky="ew", pady=(0, "9p"))
    progress_row.columnconfigure(0, weight=1)
    percent = tk.StringVar(root, "0%")
    progress = ttk.Progressbar(progress_row, mode="determinate", maximum=100, style="Build.Horizontal.TProgressbar")
    progress.grid(row=0, column=0, sticky="ew")
    ttk.Label(progress_row, textvariable=percent, style="Heading.TLabel", width=5, anchor="e").grid(
        row=0, column=1, padx=("5p", 0))
    timing = tk.StringVar(root)
    ttk.Label(progress_row, textvariable=timing, style="Muted.TLabel").grid(
        row=1, columnspan=2, sticky="w", pady=("5p", 0))
    progress_row.grid_remove()

    def show_progress():
        phase, detail, value, estimate = build.snapshot()
        status.set(f"{phase}\n{detail}" if detail else phase)
        progress["value"] = value
        percent.set(f"{value}%")
        timing.set(estimate)

    def finish(current):
        nonlocal build
        if isinstance(current, Exception):
            build = None
            progress_row.grid_remove()
            status.set(str(current))
            set_busy(False)
        else:
            show_completed(root, current, round(time.monotonic() - build.started))
            build = None

    def poll():
        while not messages.empty():
            event = messages.get()
            if isinstance(event, str):
                build.receive(event)
            else:
                finish(event)
                return
        show_progress()
        root.after(200, poll)

    def on_start():
        nonlocal build
        folder = Path(destination.get().strip()).expanduser()
        if not folder.is_absolute():
            status.set("Choose a full path for the installation folder.")
            return
        unused = next((item.title for item in FILES if not values[item.key].get()), None)
        if unused and installed_executable(folder) is None:
            show_manual(True)
            status.set(f"Select the {unused} file.")
            return
        paths = {key: Path(value.get()) for key, value in values.items()}
        set_busy(True)
        portable_mode = portable.get()
        build = BuildProgress()
        progress_row.grid()
        show_progress()

        def worker():
            try:
                messages.put(install_game(home, folder, paths, messages.put, portable=portable_mode))
            except Exception as error:
                messages.put(error)

        threading.Thread(target=worker, daemon=False).start()
        root.after(100, poll)

    def close():
        if build is not None:
            messagebox.showinfo("Vampire Night Recomp", "Setup is running. The result will appear when it is ready.",
                                parent=root)
        else:
            root.destroy()

    start = ttk.Button(card, text="Set Up Game", style="Play.TButton", command=on_start)
    if legacy_game is None:
        start.grid(row=status_row + 2, columnspan=2, sticky="ew")
    else:
        def launch_existing():
            open_game(home, legacy_game)
            root.destroy()

        play_old = ttk.Button(card, text="Open Existing Game", command=launch_existing)
        play_old.grid(row=status_row + 2, column=0, sticky="ew", padx=(0, "7p"))
        start.grid(row=status_row + 2, column=1, sticky="ew")
    root.protocol("WM_DELETE_WINDOW", close)
    root.eval("tk::PlaceWindow . center")
    root.mainloop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--headless-import", action="store_true")
    parser.add_argument("--check-setup", action="store_true")
    parser.add_argument("--direct-play", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--install-dir", type=Path)
    parser.add_argument("--installed-game", action="store_true", help=argparse.SUPPRESS)
    for item in FILES:
        parser.add_argument(f"--{item.key}", type=Path)
    args = parser.parse_args()
    home = home_path().resolve()
    home.mkdir(parents=True, exist_ok=True)
    if args.installed_game:
        if work := active_game(home):
            return open_game(home, work, check=args.check_setup, direct=args.direct_play)
        else:
            error = "The installed game could not be found in this folder."
            if args.check_setup:
                raise SystemExit(error)
            ctypes.windll.user32.MessageBoxW(None, error, "Vampire Night Recomp", 0x10)
    elif args.portable and not args.headless_import:
        setup_window(home, portable_mode=True)
    elif args.headless_import:
        if args.portable and not args.install_dir:
            parser.error("--portable requires --install-dir for headless import")
        paths = {item.key: getattr(args, item.key) for item in FILES}
        if not all(path and path.is_file() for path in paths.values()):
            parser.error("Provide --dongle, --disc and --bios.")
        progress = lambda event: print(event, flush=True)
        if args.install_dir is None:
            work = import_game(home, paths, progress)
            open_game(home, work, check=True)
        else:
            executable = install_game(home, args.install_dir, paths, progress, portable=args.portable)
            subprocess.run([executable, "--check-setup"], creationflags=FLAGS, check=True)
            print(f"Installed executable {executable}", flush=True)
    elif executable := registered_executable(home):
        if args.check_setup:
            subprocess.run([executable, "--check-setup"], creationflags=FLAGS, check=True)
        else:
            setup_window(home, completed=executable)
    elif args.check_setup:
        if work := active_game(home):
            open_game(home, work, check=True)
        else:
            raise SystemExit("Vampire Night has yet to be set up.")
    else:
        setup_window(home, legacy_game=active_game(home))


if __name__ == "__main__":
    sys.exit(main())
