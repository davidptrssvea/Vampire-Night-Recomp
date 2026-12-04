"""Browse and preview the original sounds in a local Vampire Night Export dump."""

from dataclasses import dataclass
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


DIRECT_TRACKS = (
    ("ADV_SHRT", "Attract theme"),
    ("ST1_EN", "Chapter 1 ending"),
    ("GMOVER2", "Game over 2"),
    ("GMOVER3", "Game over 3"),
    ("NAME", "Name entry"),
    ("RESULT", "Results"),
    ("ENDING", "Ending"),
    ("ENDING2", "Ending 2"),
    ("SONG03", "Song 03"),
    ("SONG12", "Song 12"),
)
EFFECT_BANKS = (
    ("Cabinet & common", (0, 1)), ("Tutorial", (2,)), ("Chapter 1", (3, 4)),
    ("Chapter 2", (5, 6, 7, 8)), ("Chapter 3", (9, 10, 11)), ("Chapter 4", (12, 13, 14)),
    ("Chapter 5", (15, 16, 17)), ("Chapter 6", (18, 19, 20)),
)
# One-based bank and sample positions verified against the Export game's
# native sound requests and the samples actually keyed on by the SPU2.
EFFECT_GROUPS = {
    "Arcade": {
        "Insert Coin": ((1, 2),),
        "Start Game": ((1, 3),),
    },
    "Weapons": {
        "Gunshot": ((2, 1), (3, 6)),
        "Gunshot (Player 2)": ((2, 2), (3, 7)),
        "Reload": ((2, 28),),
    },
    "Player Damage": {
        "Player Hit": ((2, 18),),
        "Player Hit (Alternate)": ((2, 19),),
    },
    "Villagers": {
        "Villager Rescued": ((2, 34),),
        "Villager Footsteps": ((4, 27),),
    },
    "Enemies": {
        "Zombie Attack": ((4, 25),),
        "Zombie Defeat": ((2, 3),),
    },
    "Boss Attacks": {
        "Chapter 2 Boss Attack": ((7, 23),),
        "Chapter 2 Boss Teleport": ((6, 16),),
        "Chapter 2 Boss Afterimage": ((7, 15),),
    },
}
NAMED_EFFECTS = {name: addresses for group in EFFECT_GROUPS.values() for name, addresses in group.items()}
EFFECT_NAMES = {address: name for name, addresses in NAMED_EFFECTS.items() for address in addresses}
VOICE_BASE = 553


@dataclass(frozen=True)
class Sound:
    label: str
    path: Path
    offset: int
    length: int
    seconds: float
    sample_rate: int = 0

    @property
    def format(self):
        return "vag" if self.sample_rate else "adx"

    def read_clip(self):
        with self.path.open("rb") as source:
            source.seek(self.offset)
            payload = source.read(self.length)
        if len(payload) != self.length:
            raise ValueError("The source audio is incomplete.")
        if self.sample_rate:
            # The bank stores bare SPU ADPCM frames. Supply a VAG header for the player.
            header = struct.pack(">4s4I", b"VAGp", 0x20, 0, self.length, self.sample_rate)
            return header.ljust(48, b"\0") + payload
        return payload


def adx_duration(source, offset, length):
    if length < 24:
        return None
    source.seek(offset)
    header = source.read(20)
    if len(header) != 20 or header[:2] != b"\x80\0" or header[4:7] != b"\x03\x12\x04":
        return None
    rate, samples = struct.unpack_from(">II", header, 8)
    data_start = int.from_bytes(header[2:4], "big") + 4
    if not (header[7] in (1, 2) and 8000 <= rate <= 96000 and samples > 0 and 24 <= data_start <= length):
        return None
    source.seek(offset + data_start - 6)
    if source.read(6) == b"(c)CRI":
        return samples / rate
    return None


def direct_adx(path, label):
    try:
        with path.open("rb") as source:
            length = source.seek(0, 2)
            duration = adx_duration(source, 0, length)
        if duration is not None:
            return Sound(label, path, 0, length, duration)
    except OSError:
        pass
    return None


def archived_adx(path, indexes):
    try:
        with path.open("rb") as source:
            total = source.seek(0, 2)
            source.seek(0)
            header = source.read(8)
            if len(header) != 8 or header[:4] != b"AFS\0":
                return
            count, = struct.unpack_from("<I", header, 4)
            if count > (total - 8) // 8:
                return
            for index in indexes:
                if index >= count:
                    break
                source.seek(8 + 8 * index)
                offset, length = struct.unpack("<II", source.read(8))
                if offset < 8 + 8 * count or offset + length > total:
                    continue
                duration = adx_duration(source, offset, length)
                if duration is not None:
                    yield index, offset, length, duration
    except (OSError, struct.error):
        return


def effects_by_bank(path):
    try:
        with path.open("rb") as source:
            total = source.seek(0, 2)
            source.seek(0)
            offsets = [entry[0] for entry in struct.iter_unpack("<I", source.read(0x800))]
            boundaries = offsets[:offsets.index(0xFFFFFFFF)]
            if (len(boundaries) < 2 or boundaries[0] < 0x800 or boundaries[-1] > total or
                    sorted(set(boundaries)) != boundaries):
                return {}
            result = {}
            for bank, (start, end) in enumerate(zip(boundaries, boundaries[1:])):
                source.seek(start)
                base = source.read(28)
                if len(base) != 28:
                    continue
                header_offset, body_offset = struct.unpack_from("<2I", base, 4)
                body_size, = struct.unpack_from("<I", base, 24)
                if not 28 <= header_offset < body_offset or start + body_offset + body_size > end:
                    continue
                source.seek(start + header_offset)
                header = source.read(body_offset - header_offset)
                result[bank] = bank_samples(path, bank, start + body_offset, body_size, header)
            return result
    except (OSError, ValueError, struct.error):
        return {}


def bank_samples(path, bank, body, body_size, header):
    if len(header) < 0x34 or header[0x10:0x18] != b"IECSdaeH":
        return []
    table, = struct.unpack_from("<I", header, 0x30)
    if table + 16 > len(header) or header[table:table + 8] != b"IECSigaV":
        return []
    table_size, last_index = struct.unpack_from("<2I", header, table + 8)
    table_end = table + table_size
    if not 16 + 4 * (last_index + 1) <= table_size or table_end > len(header):
        return []
    descriptors = []
    for index in range(last_index + 1):
        address = table + struct.unpack_from("<I", header, table + 16 + 4 * index)[0]
        if address < table + 16 + 4 * (last_index + 1) or address + 8 > table_end:
            return []
        offset, rate = struct.unpack_from("<IH", header, address)
        if offset % 16 or offset >= body_size or not 8000 <= rate <= 48000:
            return []
        descriptors.append((offset, rate))
    boundaries = sorted({offset for offset, _ in descriptors} | {body_size})
    ends = dict(zip(boundaries, boundaries[1:]))
    sounds = []
    for index, (offset, rate) in enumerate(descriptors):
        size = ends[offset] - offset
        if size >= 16 and size % 16 == 0:
            address = (bank + 1, index + 1)
            label = EFFECT_NAMES.get(address, f"Bank {address[0]:02d} · Sample {address[1]:02d}")
            sounds.append(Sound(label, path, body + offset, size, size // 16 * 28 / rate, rate))
    return sounds


def sound_catalog(root):
    music, voices, effects = {}, {}, {}
    catalog = {"Music": music, "Voices": voices, "Sound Effects": effects}
    if root is None:
        return catalog
    music["Arcade screens"] = [sound for name, title in DIRECT_TRACKS
                               if (sound := direct_adx(root / "ADX" / f"{name}.ADX", title))]
    voices_seen = set()
    for name, archive in (("Tutorial", "TUT.AFS"),
                          *((f"Chapter {chapter}", f"ST{chapter}.AFS") for chapter in range(1, 7)),
                          ("Other voices", "OPTION.AFS")):
        path = root / archive
        tracks = archived_adx(path, range(406, 430)) if name.startswith("Chapter") else ()
        songs = [Sound(f"Track {number:02d}", path, offset, size, duration)
                 for number, (_, offset, size, duration) in enumerate(tracks, 1)]
        if songs:
            music[name] = songs
        clips = []
        for index, offset, size, duration in archived_adx(path, range(555, 753)):
            if archive != "OPTION.AFS" or index not in voices_seen:
                clips.append(Sound(f"Voice {index - VOICE_BASE:03d}", path, offset, size, duration))
                voices_seen.add(index)
        if clips:
            voices[name] = clips

    banks = effects_by_bank(root / "SND_SE.BIN")
    named = {}
    for samples in banks.values():
        for sound in samples:
            if sound.label in NAMED_EFFECTS:
                named.setdefault(sound.label, sound)
    if named:
        effects["Named effects"] = [named[name] for name in NAMED_EFFECTS if name in named]
        for group, labels in EFFECT_GROUPS.items():
            samples = [named[name] for name in labels if name in named]
            if samples:
                effects[group] = samples
    for name, bank_ids in EFFECT_BANKS:
        samples = [sound for bank in bank_ids for sound in banks.get(bank, ())]
        if name == "Cabinet & common":
            check = direct_adx(root / "ADX" / "CHKSND.ADX", "Cabinet sound check")
            if check:
                samples.insert(0, check)
        if samples:
            effects[name] = samples
    return catalog


class SoundPreview:
    def __init__(self):
        self.process = None
        self.temporary = None

    def play(self, sound):
        self.stop()
        player = shutil.which("ffplay")
        if player is None:
            raise OSError("FFplay is required to preview sounds.")
        try:
            self.temporary = tempfile.TemporaryDirectory(prefix="vampire-night-sound-")
            path = Path(self.temporary.name) / f"preview.{sound.format}"
            path.write_bytes(sound.read_clip())
            command = [player, "-hide_banner", "-loglevel", "error", "-nodisp", "-autoexit", "-volume", "65"]
            if sound.format == "vag":
                # Large decoded VAG frames can stall FFplay. Split them without padding the last frame.
                command.extend(["-af", "asetnsamples=n=1024:p=0"])
            command.extend(["-f", sound.format, "-i", str(path)])
            self.process = subprocess.Popen(
                command,
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except (OSError, ValueError):
            self.stop()
            raise

    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
            self.process.wait()
            self.process = None
        if self.temporary is not None:
            self.temporary.cleanup()
            self.temporary = None


def sound_test_card(parent, root, close):
    import tkinter as tk
    from tkinter import ttk

    catalog = sound_catalog(root)
    preview = SoundPreview()
    body = ttk.Frame(parent, style="Card.TFrame", padding=(20, 17))
    body.columnconfigure(0, weight=1)
    ttk.Label(body, text="Sound Test", style="Title.TLabel").grid(sticky="w")
    tabs = ttk.Notebook(body)
    tabs.grid(sticky="ew", pady=(10, 0))
    views = {}
    status = tk.StringVar(master=body)
    monitor = None

    def selected_sound():
        tree, samples = views[tabs.select()]
        selection = tree.selection()
        return samples[int(selection[0])] if selection else None

    def selection_changed(_event=None):
        play_button.state(["!disabled"] if selected_sound() else ["disabled"])

    def stop():
        nonlocal monitor
        if monitor is not None:
            body.after_cancel(monitor)
            monitor = None
        preview.stop()
        stop_button.state(["disabled"])
        status.set("")

    def dispose(event):
        if event.widget is body:
            if monitor is not None:
                body.after_cancel(monitor)
            preview.stop()

    def check_playback():
        nonlocal monitor
        monitor = None
        code = preview.process.poll()
        if code is None:
            monitor = body.after(100, check_playback)
        else:
            stop()
            if code:
                status.set("This sound could not be played.")

    def play(_event=None):
        nonlocal monitor
        sound = selected_sound()
        if sound is None:
            return
        stop()
        try:
            preview.play(sound)
        except (OSError, ValueError) as error:
            status.set(str(error))
            return
        status.set(f"Playing {sound.label}")
        stop_button.state(["!disabled"])
        monitor = body.after(100, check_playback)

    def add_tab(category, collections):
        page = ttk.Frame(tabs, padding=10)
        page.columnconfigure(0, weight=1)
        tabs.add(page, text=category)
        collections = {name: sounds for name, sounds in collections.items() if sounds}
        source = ttk.Combobox(page, values=list(collections), state="readonly", width=24)
        source.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        tree = ttk.Treeview(page, columns=("sound", "duration"), show="headings", selectmode="browse",
                            height=10, style="SoundTest.Treeview")
        tree.heading("sound", text="Sound")
        tree.heading("duration", text="Length", anchor="e")
        tree.column("sound", width=int(body.winfo_fpixels("180p")), stretch=True)
        tree.column("duration", width=int(body.winfo_fpixels("52p")), anchor="e", stretch=False)
        tree.grid(row=1, column=0, sticky="ew")
        scrollbar = ttk.Scrollbar(page, orient="vertical", command=tree.yview, style="SoundTest.Vertical.TScrollbar")
        scrollbar.grid(row=1, column=1, sticky="ns")
        tree.configure(yscrollcommand=scrollbar.set)
        samples = []
        views[str(page)] = (tree, samples)

        def change_collection(_event=None):
            tree.delete(*tree.get_children())
            samples[:] = collections.get(source.get(), ())
            for index, sound in enumerate(samples):
                minutes, seconds = divmod(round(sound.seconds * 10), 600)
                tree.insert("", "end", iid=str(index), values=(sound.label, f"{minutes}:{seconds / 10:04.1f}"))
            if samples:
                tree.selection_set("0")
                tree.focus("0")

        if collections:
            source.current(0)
            change_collection()
        else:
            source.set("No sounds available")
            source.state(["disabled"])
        source.bind("<<ComboboxSelected>>", change_collection)
        tree.bind("<<TreeviewSelect>>", selection_changed)
        tree.bind("<Double-1>", lambda event: play() if tree.identify_row(event.y) else None)
        tree.bind("<Return>", play)

    for category, collections in catalog.items():
        add_tab(category, collections)

    ttk.Label(body, textvariable=status, style="Muted.TLabel", wraplength="255p").grid(sticky="w", pady=(8, 0))
    actions = ttk.Frame(body)
    actions.grid(sticky="ew", pady=(8, 0))
    actions.columnconfigure(2, weight=1)
    play_button = ttk.Button(actions, text="Play", style="Play.TButton", command=play)
    play_button.grid(row=0, column=0, padx=(0, 8))
    stop_button = ttk.Button(actions, text="Stop", command=stop, state="disabled")
    stop_button.grid(row=0, column=1)
    ttk.Button(actions, text="Close", command=close).grid(row=0, column=2, sticky="e")
    tabs.bind("<<NotebookTabChanged>>", selection_changed)
    body.bind("<Destroy>", dispose)
    selection_changed()
    return body
