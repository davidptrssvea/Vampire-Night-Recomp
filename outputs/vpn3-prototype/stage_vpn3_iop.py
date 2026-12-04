import argparse
from pathlib import Path
import struct


def rom_entries(image, directory):
    offset = 0
    files = {}
    for entry in range(directory, len(image) - 15, 16):
        name, _, size = struct.unpack_from("<10sHI", image, entry)
        name = name.split(b"\0", 1)[0].decode("ascii")
        if not name:
            return files
        if offset + size > len(image):
            raise ValueError(f"{name} exceeds image size")
        files[name] = image[offset:offset + size]
        offset = (offset + size + 15) & ~15
    raise ValueError("Unterminated ROMDIR")


def bios_modules(bios):
    romdir = bios.index(b"ROMDIR\0\0\0\0") - 16
    if romdir < 0 or bios[romdir:romdir + 10] != b"RESET\0\0\0\0\0":
        raise ValueError("Invalid BIOS ROMDIR")
    files = rom_entries(bios, romdir)
    modules = {name: files.get(name, b"") for name in ("ACDEV", "DAEMON")}
    if not all(data.startswith(b"\x7fELF") for data in modules.values()):
        raise ValueError("The BIOS does not contain the arcade ACDEV and DAEMON modules")
    return modules


def main():
    parser = argparse.ArgumentParser(description="Stage VPN3 boot-probe modules from local BIOS and card files.")
    parser.add_argument("bios", type=Path)
    parser.add_argument("job", type=Path)
    parser.add_argument("--sram", type=Path)
    args = parser.parse_args()
    modules = bios_modules(args.bios.read_bytes())
    card_files = rom_entries((args.job / "mc0/IOPRP").read_bytes(), 0)
    for name in "ACLOCORE ACINTR ACDMA ACTIMER ACJV ACJVE ACRAM ACIOPME".split():
        modules[name] = card_files[name]
    destination = args.job / "arcade-boot"
    destination.mkdir(exist_ok=True)
    for name, data in modules.items():
        if not data.startswith(b"\x7fELF"):
            raise ValueError(f"{name} is not an ELF module")
        (destination / f"{name}.IRX").write_bytes(data)
        print(name, len(data))
    if args.sram:
        sram = args.sram.read_bytes()
        if len(sram) != 0x8000:
            raise ValueError("An arcade SRAM image must contain 32768 bytes")
        (destination / "SRAM.bin").write_bytes(sram)


if __name__ == "__main__":
    main()
