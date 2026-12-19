"""Export verified VPN3 symbol ranges and inventory the matching card overlays."""

import argparse
import csv
import hashlib
import json
import struct
from pathlib import Path

from prepare_vpn3 import EXPORT_ELF_SHA256, VPN2_ELF_SHA256, read_dongle


def describe(elf, card_files, work_dir):
    if hashlib.sha256(elf).hexdigest() not in (EXPORT_ELF_SHA256, VPN2_ELF_SHA256):
        raise ValueError("Unexpected Ver.B executable")
    (section_offset,) = struct.unpack_from("<I", elf, 0x20)
    entry_size, section_count, names_index = struct.unpack_from("<HHH", elf, 0x2e)
    sections = [struct.unpack_from("<10I", elf, section_offset + i * entry_size)
                for i in range(section_count)]

    def contents(section):
        offset, length = section[4:6]
        return elf[offset:offset + length]

    def string(table, offset):
        return table[offset:table.index(0, offset)].decode("ascii", "replace")

    section_strings = contents(sections[names_index])
    section_names = [string(section_strings, section[0]) for section in sections]
    main_index = section_names.index("main")
    symtab = sections[section_names.index(".symtab")]
    symbol_strings = contents(sections[symtab[6]])
    ordered = {}
    for offset in range(0, symtab[5], symtab[9]):
        name, start, size, info, _, index = struct.unpack_from("<IIIBBH", elf, symtab[4] + offset)
        if (info & 15) != 2 or not (0 < index < len(sections)) or not name:
            continue
        ordered.setdefault(index, []).append((start, size, string(symbol_strings, name)))

    def function_ranges(index, limit):
        base = sections[index][3]
        result = {}
        for start, size, name in sorted(ordered[index]):
            if not (size > 0 and base <= start < start + size <= limit):
                continue
            # A plain CSV column is the format accepted by the upstream loader.
            if any(c in name for c in ",\r\n"):
                continue
            if start not in result or start + size > result[start][0]:
                result[start] = (start + size, name)
        return result

    main = sections[main_index]
    ranges = function_ranges(main_index, main[3] + main[5])
    ranges[0x140008] = (0x1400b8, "vpn3_guest_start")
    overlays = []
    for filename, image in sorted(card_files.items()):
        if not image.startswith(b"MWo3"):
            continue
        module_id, address, text_size, data_size, bss_size = struct.unpack_from("<5I", image, 4)
        section_index = section_names.index(filename.lower())
        if address != sections[section_index][3] or sections[section_index][5] != 0:
            raise ValueError(f"{filename} does not match the ELF overlay slot")
        if text_size + data_size > len(image):
            raise ValueError(f"{filename} is truncated")
        overlays.append({
            "file": filename,
            "id": module_id,
            "load_address": f"0x{address:08x}",
            "text_bytes_including_header": text_size,
            "data_bytes": data_size,
            "bss_bytes": bss_size,
            "function_symbols": len(ordered[section_index]),
        })
        if filename in ("GAMEMOD", "OPTMOD"):
            overlay_ranges = function_ranges(section_index, address + text_size)
            entry = next(start for start, _, name in ordered[section_index] if name == "Title_Init__Fv") \
                if filename == "GAMEMOD" else min(overlay_ranges)
            if entry not in overlay_ranges:
                raise ValueError(f"{filename} entry is outside the module's executable bytes")
            write_map(work_dir / f"vpn3-{filename.lower()}-functions.csv", overlay_ranges)
            make_overlay_elf(work_dir / f"VPN3-{filename}-analysis.elf", elf, image, address,
                             text_size, data_size, bss_size, entry,
                             section_offset, entry_size, section_count, section_index, symtab)
            if filename == "GAMEMOD":
                # The linker placed static initializers and two destructor thunks in
                # initialized data. Analyze them separately so the original text
                # retains its jump-table ranges and resumable addresses.
                full_end = address + text_size + data_size
                write_map(work_dir / "vpn3-gamemod-complete-functions.csv", function_ranges(section_index, full_end))
                make_overlay_elf(work_dir / "VPN3-GAMEMOD-complete-analysis.elf", elf, image, address,
                                 text_size, data_size, bss_size, entry,
                                 section_offset, entry_size, section_count, section_index, symtab,
                                 include_data_code=True)
    return ranges, overlays


def make_overlay_elf(path, original, image, base, text_size, data_size, bss_size,
                     entry, section_offset, section_entry_size, section_count, module_index, symtab,
                     include_data_code=False):
    """Make an analysis ELF that places the card payload in the empty overlay slot."""
    data = bytearray(original)
    page_size = 4096
    data.extend(bytes(-len(data) % page_size))
    payload_offset = len(data) + base % page_size
    data.extend(bytes(base % page_size))
    file_size = text_size + data_size
    code_size = file_size if include_data_code else text_size
    data.extend(image[:file_size])
    (program_offset,) = struct.unpack_from("<I", data, 0x1c)
    struct.pack_into("<I", data, 0x18, entry)
    struct.pack_into("<H", data, 0x2c, 1)
    struct.pack_into("<8I", data, program_offset, 1, payload_offset, base, base,
                     file_size, file_size + bss_size, 7, page_size)
    for i in range(section_count):
        position = section_offset + i * section_entry_size
        (flags,) = struct.unpack_from("<I", data, position + 8)
        if i != module_index:
            struct.pack_into("<I", data, position + 8, flags & ~4)
        else:
            struct.pack_into("<II", data, position + 16, payload_offset, code_size)
    # OPTMOD and GAMEMOD resolve different symbols at the same guest addresses.
    for symbol in range(symtab[4], symtab[4] + symtab[5], symtab[9]):
        _, address, _, info, _, owner = struct.unpack_from("<IIIBBH", data, symbol)
        if info & 15 == 2 and owner != module_index and base <= address < base + code_size:
            struct.pack_into("<IIIBBH", data, symbol, 0, 0, 0, 0, 0, 0)
    path.write_bytes(data)


def write_map(path, ranges):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["name", "start", "end", "size"])
        for start, (end, name) in sorted(ranges.items()):
            writer.writerow([name, hex(start), hex(end), end - start])


def write_recomp_config(directory, filename, elf, symbols, output):
    def path(name):
        return json.dumps((directory / name).resolve().as_posix(), ensure_ascii=False)

    (directory / filename).write_text(
        "[general]\n"
        f"input = {path(elf)}\n"
        f"ghidra_output = {path(symbols)}\n"
        f"output = {path(output)}\n"
        "single_file_output = true\n"
        "output_worker_threads = 1\n"
        "patch_syscalls = false\n",
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dongle", required=True, type=Path)
    parser.add_argument("--work-dir", required=True, type=Path)
    args = parser.parse_args()
    files = read_dongle(args.dongle, include_sidecars=True)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    ranges, overlays = describe(files["VPNGAME"], files, args.work_dir)
    write_map(args.work_dir / "vpn3-functions.csv", ranges)
    (args.work_dir / "vpn3-overlays.json").write_text(json.dumps(overlays, indent=2) + "\n", encoding="utf-8")
    write_recomp_config(args.work_dir, "vpn3-title.toml", "VPN3-GAMEMOD-analysis.elf",
                        "vpn3-gamemod-functions.csv", "title-generated")
    write_recomp_config(args.work_dir, "vpn3-title-complete.toml", "VPN3-GAMEMOD-complete-analysis.elf",
                        "vpn3-gamemod-complete-functions.csv", "title-complete-generated")
    write_recomp_config(args.work_dir, "vpn3-options.toml", "VPN3-OPTMOD-analysis.elf",
                        "vpn3-optmod-functions.csv", "options-generated")
    print(f"Mapped {len(ranges)} main executable ranges and {len(overlays)} overlays.")


if __name__ == "__main__":
    main()
