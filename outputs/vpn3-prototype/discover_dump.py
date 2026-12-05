"""Find locally supplied Vampire Night Export media without importing it."""

import hashlib
import os
from pathlib import Path
import stat
import struct

from prepare_vpn3 import CARD_IMAGE_SIZE, EXPORT_ELF_SHA256, ZIP_MAGIC, read_dongle
from stage_vpn3_cd import CHD_MAGIC, REQUIRED_GAME_FILES, ChdTrack, Iso9660
from stage_vpn3_iop import bios_modules


def identify(path, chd_dll, found):
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        return None
    with path.open("rb") as stream:
        magic = stream.read(8)
    if magic == CHD_MAGIC:
        if "disc" not in found:
            with ChdTrack(path, chd_dll) as track:
                iso = Iso9660(track)
                files = {path.as_posix().upper() for path, _, size, directory in iso.entries(recursive=True)
                         if not directory and size > 0}
                if files.issuperset(REQUIRED_GAME_FILES):
                    return "disc"
    elif magic.startswith(ZIP_MAGIC) or (magic == b"Sony PS2" and info.st_size == CARD_IMAGE_SIZE):
        if "dongle" not in found:
            files = read_dongle(path, include_sidecars=True)
            if hashlib.sha256(files["VPNGAME"]).hexdigest() == EXPORT_ELF_SHA256 and {"IOPRP", "EVTBL"} <= files.keys():
                return "dongle"
    elif "bios" not in found and info.st_size in (2 * 1024**2, 4 * 1024**2):
        bios_modules(path.read_bytes())
        return "bios"
    return None


def find_dump(folder: Path, chd_dll: Path) -> dict[str, Path]:
    folder = folder.resolve(strict=True)
    found = {}

    def check_root(error):
        if error.filename == str(folder):
            raise error

    def directory_priority(name):
        lower = name.casefold()
        return lower not in {"rom", "roms", "bios"}, lower.startswith("."), lower

    for location, directories, names in os.walk(folder, onerror=check_root):
        location = Path(location)
        # Windows junctions can lead back to a visited folder or out of the selected tree.
        directories[:] = sorted((name for name in directories if not (location / name).is_junction()),
                                key=directory_priority)
        for name in sorted(names, key=lambda value: (value.casefold() != "r27v1602f.8g", value.casefold())):
            path = location / name
            try:
                kind = identify(path, chd_dll, found)
            except (OSError, ValueError, struct.error, RecursionError):
                continue
            if kind:
                found[kind] = path
                if len(found) == 3:
                    return found
    return found
