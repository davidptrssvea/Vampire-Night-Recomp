"""Recompile three zero-sized assembly exports used by VPN3 boss code."""

import argparse
from pathlib import Path
import re
import struct
import subprocess
import sys

from build_vpn3_tools import build, env, flags, msvc, source, work

parser = argparse.ArgumentParser()
parser.add_argument("--source-only", action="store_true")
args = parser.parse_args()

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'outputs/vpn3-prototype'))
from map_vpn3 import make_overlay_elf, write_map, write_recomp_config
from run_vpn3_probe import OVERLAY_ENTRY


job = work / 'vpn3-prototype-run'
scratch = job / 'hidden-upstream-smoke'
folder = scratch / 'boss-overlays'
original = (job / 'VPNGAME-VPN3.elf').read_bytes()
section_offset, = struct.unpack_from('<I', original, 0x20)
entry_size, count, names_index = struct.unpack_from('<HHH', original, 0x2e)
sections = [struct.unpack_from('<10I', original, section_offset + i * entry_size) for i in range(count)]


def contents(section):
    offset, size = section[4:6]
    return original[offset:offset + size]


def name_at(strings, start):
    return strings[start:strings.index(0, start)].decode('ascii', 'replace')


strings = contents(sections[names_index])
names = [name_at(strings, section[0]) for section in sections]
main_index = names.index('main')
main = sections[main_index]
symtab = sections[names.index('.symtab')]
symbols = contents(sections[symtab[6]])
ranges = {0x17a270: (0x17a2a4, 'nlAddVector'), 0x17a2a4: (0x17a2d8, 'nlAddVector3op'),
          0x17a2d8: (0x17a30c, 'nlSubVector')}
exports = {}
for offset in range(0, symtab[5], symtab[9]):
    name, address, _, _, _, owner = struct.unpack_from('<IIIBBH', original, symtab[4] + offset)
    if owner == main_index and address in ranges and name:
        candidate = name_at(symbols, name)
        if candidate == ranges[address][1]:
            exports[address] = candidate
if exports.keys() != ranges.keys():
    raise ValueError('The declared vector exports do not match the Export ELF')
start = min(ranges)
end = max(limit for limit, _ in ranges.values())
mini = folder / 'vector-entries.elf'
offset = main[4] + start - main[3]
make_overlay_elf(mini, original, original[offset:offset + end - start], start, end - start, 0, 0,
                 start, section_offset, entry_size, count, main_index, symtab)
image = bytearray(mini.read_bytes())
struct.pack_into('<I', image, section_offset + entry_size * main_index + 12, start)
mini.write_bytes(image)
write_map(folder / 'vector-entries.csv', ranges)
write_recomp_config(folder, 'vector-entries.toml', mini.name, 'vector-entries.csv', 'vector-entries')
with (folder / 'vector-entries.log').open('wb') as log:
    subprocess.run([str(build / 'ps2xRecomp/ps2_recomp.exe'), str(folder / 'vector-entries.toml')], cwd=folder,
                   env=env, creationflags=flags, stdin=subprocess.DEVNULL, stdout=log,
                   stderr=subprocess.STDOUT, check=True, timeout=90)

generated = folder / 'vector-entries'
code = (generated / 'ps2_recompiled_functions.cpp').read_text(encoding='utf-8')
for header in ('ps2_recompiled_functions.h', 'ps2_recompiled_stubs.h'):
    code = code.replace(f'<{header}>', f'"{(generated / header).as_posix()}"')
registration = (generated / 'register_functions.cpp').read_text(encoding='utf-8')
entries = {int(address, 16): name for name, address in OVERLAY_ENTRY.findall(registration)}
if not ranges.keys() <= entries.keys() or not all(start <= address < end for address in entries):
    raise ValueError('Unexpected vector function addresses')
table = (scratch / 'vu-fixed-table.cpp').read_text(encoding='utf-8')
base = int(re.search(r'g_ps2RecompiledFunctionTableBase = (0x[0-9a-f]+)u;', table)[1], 16)
code += '\nextern PS2Runtime::RecompiledFunction g_ps2RecompiledFunctionTable[];\n'
code += 'namespace { struct RegisterVectorEntries { RegisterVectorEntries() {\n'
code += ''.join(f'    g_ps2RecompiledFunctionTable[{(address - base) // 4}] = {name};\n'
                for address, name in sorted(entries.items()))
code += '} } registerVectorEntries; }\n'
path = folder / 'vector-entries.cpp'
path.write_text(code, encoding='utf-8')
if args.source_only:
    raise SystemExit(0)
includes = (source / 'ps2xRuntime/include', source / 'ps2xRuntime/src/lib/Kernel', source / 'ps2xIOP/include')
with path.with_suffix('.cl.log').open('wb') as log:
    subprocess.run([str(msvc / 'bin/Hostx64/x64/cl.exe'), '/nologo', '/std:c++20', '/utf-8', '/EHsc',
                    '/O1', '/MD', '/arch:AVX2', *(f'/I{path}' for path in includes), '/c', path.name],
                   cwd=folder, env=env, creationflags=flags, stdin=subprocess.DEVNULL, stdout=log,
                   stderr=subprocess.STDOUT, check=True, timeout=90)
print(f'Registered {len(entries)} entries for {", ".join(exports.values())}.')
