"""Extract the locally owned VPN3 executable and generate a bounded native boot probe."""

import argparse
import hashlib
import struct
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as ZlibError


VPN2_ELF_SHA256 = "1eb5a15261a11c0cde7e64f06f7f1b1854b652035cc0e408165260d331d068ce"
EXPORT_ELF_SHA256 = "7d900d8f9d32038d4104f8318feac47391e3f83656a6a58dcbedeeaeb7218a73"
PAGE_DATA_SIZE = 512
PAGE_SPARE_SIZE = 16
PAGE_COUNT = 16_384
PAGE_STRIDE = PAGE_DATA_SIZE + PAGE_SPARE_SIZE
CARD_IMAGE_SIZE = PAGE_COUNT * PAGE_STRIDE
ZIP_MAGIC = b"PK\x03\x04"


def read_split_card(stream):
    with ZipFile(stream) as archive:
        parts = []
        for name, page_bytes in (("vpn3verb.ic002", PAGE_DATA_SIZE), ("vpn3verb_spr.ic002", PAGE_SPARE_SIZE)):
            entries = [entry for entry in archive.infolist()
                       if not entry.is_dir() and entry.filename.rsplit("/", 1)[-1].casefold() == name]
            if len(entries) != 1:
                raise ValueError(f"The VPN3 ZIP needs exactly one {name} file.")
            entry = entries[0]
            if entry.file_size != PAGE_COUNT * page_bytes:
                raise ValueError(f"Unexpected size for {name} in the VPN3 ZIP.")
            if entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                raise ValueError(f"Use standard ZIP compression for {name}.")
            parts.append(archive.read(entry))

    data, spare = parts
    card = bytearray(CARD_IMAGE_SIZE)
    for page in range(PAGE_COUNT):
        start = page * PAGE_STRIDE
        data_start = page * PAGE_DATA_SIZE
        spare_start = page * PAGE_SPARE_SIZE
        card[start:start + PAGE_DATA_SIZE] = data[data_start:data_start + PAGE_DATA_SIZE]
        card[start + PAGE_DATA_SIZE:start + PAGE_STRIDE] = spare[spare_start:spare_start + PAGE_SPARE_SIZE]
    return card


def read_dongle(path, include_sidecars=False):
    with path.open("rb") as stream:
        magic = stream.read(len(ZIP_MAGIC))
        stream.seek(0)
        if magic == ZIP_MAGIC or path.suffix.casefold() == ".zip":
            try:
                card = read_split_card(stream)
            except (BadZipFile, RuntimeError, NotImplementedError, EOFError, ZlibError) as error:
                raise ValueError(f"Could not read the VPN3 ZIP. {error}") from error
        else:
            card = stream.read(CARD_IMAGE_SIZE + 1)
    return read_card(card, include_sidecars)


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def read_card(card, include_sidecars=False):
    if not card.startswith(b"Sony PS2 Memory Card Format ") or len(card) != CARD_IMAGE_SIZE:
        raise ValueError("Expected an 8 MB PS2 card image with ECC bytes")
    page_size, pages_per_cluster = struct.unpack_from("<HH", card, 0x28)
    if (page_size, pages_per_cluster, u32(card, 0x30)) != (PAGE_DATA_SIZE, 2, PAGE_COUNT // 2):
        raise ValueError("Unexpected card geometry")
    stride = PAGE_STRIDE
    cluster_size = page_size * pages_per_cluster
    slots = cluster_size // 4
    allocation, allocation_end, root = struct.unpack_from("<III", card, 0x34)

    def cluster(index):
        if not 0 <= index < 8192:
            raise ValueError("Invalid card cluster")
        start = index * pages_per_cluster * stride
        return card[start:start + page_size] + card[start + stride:start + stride + page_size]

    def read_chain(index, length):
        output = bytearray()
        visited = set()
        while len(output) < length:
            if not 0 <= index < allocation_end or index in visited:
                raise ValueError("Invalid or truncated card chain")
            visited.add(index)
            output += cluster(allocation + index)
            table, entry = divmod(index, slots)
            indirect, fat_slot = divmod(table, slots)
            fat = u32(cluster(u32(card, 0x50 + 4 * indirect)), 4 * fat_slot)
            following = u32(cluster(fat), 4 * entry)
            if following == 0xffffffff or not following & 0x80000000:
                break
            index = following & 0x7fffffff
        if len(output) < length:
            raise ValueError("Truncated card file")
        return bytes(output[:length])

    entries = read_chain(root, u32(cluster(allocation + root), 4) * page_size)
    files = {}
    for offset in range(0, len(entries), page_size):
        flags = struct.unpack_from("<H", entries, offset)[0]
        name = entries[offset + 64:offset + 96].split(b"\0", 1)[0]
        if (flags & 0x8010) != 0x8010 or (name != b"VPNGAME" and not include_sidecars):
            continue
        if not name or not all(c in b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-" for c in name):
            raise ValueError("Unexpected card filename")
        if name in (b".", b".."):
            continue
        files[name.decode("ascii")] = read_chain(u32(entries, offset + 0x10), u32(entries, offset + 4))
    if "VPNGAME" not in files:
        raise ValueError("VPNGAME was not found on the card")
    return files


def translate_boot_entry(elf):
    """Translate the startup block through its first handoff to the guest kernel."""
    entry, program_table = struct.unpack_from("<II", elf, 0x18)
    kind, file_offset, address, _, file_size, *_ = struct.unpack_from("<8I", elf, program_table)
    if kind != 1 or not address <= entry < address + file_size:
        raise ValueError("The boot entry is not in the first loadable segment")

    def instruction_at(pc):
        if not address <= pc < address + file_size - 3:
            raise ValueError("PC outside the boot segment")
        return u32(elf, file_offset + pc - address)

    def translate_instruction(pc, word):
        opcode, rs, rt, rd = word >> 26, word >> 21 & 31, word >> 16 & 31, word >> 11 & 31
        immediate = word & 0xffff
        signed = immediate if immediate < 0x8000 else immediate - 0x10000
        if word == 0:
            return "(void)0;"
        if opcode == 0x0f and rs == 0 and rt != 0:
            return f"r[{rt}] = 0x{immediate << 16:08x}u;"
        if opcode == 0x09 and rt != 0:
            return f"r[{rt}] = r[{rs}] + std::uint32_t({signed});"
        if opcode == 0x1f and word & 63 == 0 and rt == 0:
            return f"store_zero_quadword(r[{rs}] + std::uint32_t({signed}));"
        if opcode == 0 and word & 63 in (0x25, 0x2b) and rd != 0:
            operator = "|" if word & 63 == 0x25 else "<"
            return f"r[{rd}] = r[{rs}] {operator} r[{rt}];"
        raise ValueError(f"Unsupported startup instruction {word:08x} at {pc:08x}")

    translated = {}
    targets = set()
    pc = entry
    while pc - entry < 256:
        word = instruction_at(pc)
        if word == 0x0c:
            translated[pc] = f"return KernelCall{{0x{pc:08x}u, r[3], r[4], r[5], r[6], r[7], r[8]}};"
            break
        if word >> 26 == 5:
            rs, rt = word >> 21 & 31, word >> 16 & 31
            displacement = struct.unpack("<h", struct.pack("<H", word & 0xffff))[0]
            target = pc + 4 + displacement * 4
            if target not in translated:
                raise ValueError(f"Unsupported branch target {target:08x}")
            targets.add(target)
            delay_slot = translate_instruction(pc + 4, instruction_at(pc + 4))
            translated[pc] = (f"{{ const bool taken = r[{rs}] != r[{rt}]; "
                              f"{delay_slot} if (taken) goto pc_{target:08x}; }}")
            pc += 8
        else:
            translated[pc] = translate_instruction(pc, word)
            pc += 4
    else:
        raise ValueError("The boot block did not reach a kernel call")
    lines = []
    for pc, statement in translated.items():
        if pc in targets:
            lines.append(f"pc_{pc:08x}:")
        lines.append(f"    {statement}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--dongle", type=Path)
    source.add_argument("--elf", type=Path)
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--stage-card", action="store_true", help="Extract card files to work-dir/mc0")
    args = parser.parse_args()
    if args.stage_card and not args.dongle:
        parser.error("--stage-card requires --dongle")
    files = read_dongle(args.dongle, args.stage_card) if args.dongle else {}
    elf = files["VPNGAME"] if args.dongle else args.elf.read_bytes()
    digest = hashlib.sha256(elf).hexdigest()
    if digest not in (EXPORT_ELF_SHA256, VPN2_ELF_SHA256):
        raise ValueError("Select a supported VPN3 or VPN2 Ver.B dongle.")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    elf_out = args.work_dir / "VPNGAME-VPN3.elf"
    if not elf_out.exists():
        elf_out.write_bytes(elf)
    elif elf_out.read_bytes() != elf:
        raise ValueError("Existing workspace ELF differs from this dump")
    (args.work_dir / "boot_entry.inc").write_text(translate_boot_entry(elf), encoding="utf-8")
    if args.stage_card:
        mc = args.work_dir / "mc0"
        mc.mkdir(exist_ok=True)
        for name, contents in files.items():
            path = mc / name
            if not path.exists():
                path.write_bytes(contents)
            elif path.read_bytes() != contents:
                raise ValueError(f"Existing staged card file differs: {name}")
        (mc / ".ps2x-mounted").write_text(digest + "\n", encoding="ascii")
    print(f"Verified Ver.B ELF ({len(elf):,} bytes). Generated the startup block to its first kernel call.")


if __name__ == "__main__":
    main()
