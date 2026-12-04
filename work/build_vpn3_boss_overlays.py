"""Compile the arcade boss overlays in the second shared VPN3 RAM slot."""

import argparse
from pathlib import Path
import re
import struct
import subprocess
import sys

from build_vpn3_tools import build, env, flags, msvc, source, work

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'outputs/vpn3-prototype'))
from map_vpn3 import make_overlay_elf, write_map, write_recomp_config
from run_vpn3_probe import OVERLAY_ENTRY

parser = argparse.ArgumentParser()
parser.add_argument("--source-only", action="store_true")
args = parser.parse_args()


job = work / 'vpn3-prototype-run'
scratch = job / 'hidden-upstream-smoke'
boss = scratch / 'boss-overlays'
boss.mkdir(exist_ok=True)
elf = (job / 'VPNGAME-VPN3.elf').read_bytes()
section_offset, = struct.unpack_from('<I', elf, 0x20)
entry_size, section_count, names_index = struct.unpack_from('<HHH', elf, 0x2e)
sections = [struct.unpack_from('<10I', elf, section_offset + i * entry_size)
            for i in range(section_count)]


def contents(section):
    offset, length = section[4:6]
    return elf[offset:offset + length]


def string(table, offset):
    return table[offset:table.index(0, offset)].decode('ascii', 'replace')


def write_source(path, text):
    if not path.is_file() or path.read_text(encoding='utf-8') != text:
        path.write_text(text, encoding='utf-8')


section_strings = contents(sections[names_index])
section_names = [string(section_strings, section[0]) for section in sections]
symtab = sections[section_names.index('.symtab')]
symbol_strings = contents(sections[symtab[6]])
symbols = [struct.unpack_from('<IIIBBH', elf, symtab[4] + offset)
           for offset in range(0, symtab[5], symtab[9])]


def module_ranges(owner, start, end):
    ranges = {}
    for name, address, size, info, _, index in symbols:
        if index != owner or info & 15 != 2 or not (size and start <= address < address + size <= end):
            continue
        label = string(symbol_strings, name)
        if any(c in label for c in ',\r\n'):
            continue
        if address not in ranges or address + size > ranges[address][0]:
            ranges[address] = (address + size, label)
    return ranges


def generate(label, image, base, text_size, data_size, bss_size, owner, ranges, include_data):
    image_path = boss / f'{label}.elf'
    map_path = boss / f'{label}.csv'
    write_map(map_path, ranges)
    make_overlay_elf(image_path, elf, image, base, text_size, data_size, bss_size, min(ranges),
                     section_offset, entry_size, section_count, owner, symtab,
                     include_data_code=include_data)
    config = boss / f'{label}.toml'
    write_recomp_config(boss, config.name, image_path.name, map_path.name, label)
    with config.with_suffix('.log').open('wb') as log:
        subprocess.run([str(build / 'ps2xRecomp/ps2_recomp.exe'), str(config)], cwd=boss, env=env,
                       creationflags=flags, stdin=subprocess.DEVNULL, stdout=log,
                       stderr=subprocess.STDOUT, check=True, timeout=180)
    generated = boss / label
    code = (generated / 'ps2_recompiled_functions.cpp').read_text(encoding='utf-8')
    for filename in ('ps2_recompiled_functions.h', 'ps2_recompiled_stubs.h'):
        code = code.replace(f'<{filename}>', f'"{(generated / filename).as_posix()}"')
    registration = (generated / 'register_functions.cpp').read_text(encoding='utf-8')
    return code, {int(address, 16): name for name, address in OVERLAY_ENTRY.findall(registration)}


def compile_module(chapter):
    label = f'BS{chapter}MOD'
    image = (job / 'mc0' / label).read_bytes()
    if image[:4] != b'MWo3':
        raise ValueError(f'Unexpected header in {label}')
    module, base, text_size, data_size, bss_size = struct.unpack_from('<5I', image, 4)
    if module != chapter + 1 or base != 0x814800:
        raise ValueError(f'Unexpected module ID or RAM slot in {label}')
    owner = section_names.index(label.lower())
    text = module_ranges(owner, base, base + text_size)
    full = module_ranges(owner, base, base + text_size + data_size)
    code, entries = generate(label, image, base, text_size, data_size, bss_size, owner, text, False)
    if full != text:
        full_code, full_entries = generate(label + '-full', image, base, text_size, data_size,
                                           bss_size, owner, full, True)
        extra_entries = {address: name for address, name in full_entries.items()
                         if address >= base + text_size}
        parts = re.split(r'(?=^// Function: )', full_code, flags=re.M)[1:]
        needed = set(extra_entries.values())
        functions = {match[1]: part for part in parts
                     if (match := re.search(r'^void (\w+)\(', part, re.M)) and match[1] in needed}
        if functions.keys() != needed or not set(full).difference(text) <= extra_entries.keys():
            raise ValueError(f'Missing initialized-data functions in {label}')
        # Both units share the same per-overlay symbols. Use the complete header for declarations.
        for filename in ('ps2_recompiled_functions.h', 'ps2_recompiled_stubs.h'):
            code = code.replace(f'/{label}/{filename}', f'/{label}-full/{filename}')
        code += '\n' + '\n'.join(functions.values())
        entries.update(extra_entries)
    if not entries:
        raise ValueError(f'No registered entries for {label}')
    if chapter == 5:
        # These adjustor thunks tail-jump from the boss overlay into GAMEMOD.
        # Resolve the original EE address through the active overlay table.
        jumps = (('putEntry__18CDistBallParticlesFv', 0x7BFE20, 0x81E458),
                 ('put__18CDistBallParticlesFv', 0x7BFE00, 0x81E468))
        for name, target, caller in jumps:
            old = f'{name}(rdram, ctx, runtime); return;'
            new = (f'runtime->dispatchGuestBranch(rdram, ctx, {target:#x}u, {caller:#x}u, {caller + 8:#x}u, '
                   'PS2Runtime::GuestBranchKind::DirectJump, "J");\n    return;')
            if code.count(old) != 1:
                raise ValueError(f'Missing expected cross-overlay tail jump for {name}')
            code = code.replace(old, new)
    prefix = f'vpn3Boss{chapter}_'
    definitions = re.findall(r'^void (\w+)\([^\n]*\)\s*\{', code, re.M)
    if not set(entries.values()) <= set(definitions):
        raise ValueError(f'Missing registered native functions for {label}')
    aliases = ''.join(f'#define {name} {prefix}{name}\n' for name in sorted(set(definitions)))
    path = boss / f'{label}.cpp'
    write_source(path, aliases + code)
    print(f'{label}: {len(entries)} entries including resumable addresses', flush=True)
    return module, path, {address: prefix + name for address, name in entries.items()}


modules = [compile_module(chapter) for chapter in range(2, 7)]
table = (scratch / 'vu-fixed-table.cpp').read_text(encoding='utf-8')
base = int(re.search(r'g_ps2RecompiledFunctionTableBase = (0x[0-9a-f]+)u;', table)[1], 16)
first = min(address for _, _, entries in modules for address in entries)
last = max(address for _, _, entries in modules for address in entries)
slots = (last - base) // 4 + 1
module_slots = (last - first) // 4 + 1
table = re.sub(r'(g_ps2RecompiledFunctionTableEnd = )0x[0-9a-f]+u', rf'\g<1>{last + 4:#x}u', table)
table = re.sub(r'(g_ps2RecompiledFunctionTableSlotCount = )\d+u', rf'\g<1>{slots}u', table)
table = re.sub(r'(g_ps2RecompiledFunctionTable\[)\d+u\]', rf'\g<1>{slots}u]', table)
table += ''.join(f'void {name}(uint8_t *, R5900Context *, PS2Runtime *);\n'
                 for name in sorted({name for _, _, entries in modules for name in entries.values()}))

table += f'''
namespace {{
constexpr uint32_t firstBossEntry = {first:#x}u;
constexpr uint32_t bossSlotCount = {module_slots}u;
PS2Runtime::RecompiledFunction bossFunctions[5][bossSlotCount] = {{}};

void dispatchVpn3Boss(uint8_t *rdram, R5900Context *ctx, PS2Runtime *runtime)
{{
    uint32_t header[2];
    std::memcpy(header, rdram + 0x814800u, sizeof(header));
    const uint32_t module = header[1];
    const uint32_t slot = (ctx->pc - firstBossEntry) / 4u;
    PS2Runtime::RecompiledFunction function = nullptr;
    if (header[0] == 0x336f574du && module >= 3u && module <= 7u && slot < bossSlotCount)
        function = bossFunctions[module - 3u][slot];
    if (!function)
    {{
        std::fprintf(stderr, "[VPN3] native boss overlay unavailable: id=%u pc=0x%08x\\n", module, ctx->pc);
        ctx->pc = 0;
        return;
    }}
    static uint32_t lastModule = 0;
    if (module != lastModule)
    {{
        std::fprintf(stderr, "[VPN3] native BS%uMOD entered at 0x%08x\\n", module - 1u, ctx->pc);
        lastModule = module;
    }}
    function(rdram, ctx, runtime);
}}

struct RegisterVpn3Bosses {{
    RegisterVpn3Bosses() {{
'''
all_entries = sorted({address for _, _, entries in modules for address in entries})
table += ''.join(f'        g_ps2RecompiledFunctionTable[{(address - base) // 4}] = dispatchVpn3Boss;\n'
                 for address in all_entries)
table += ''.join(f'        bossFunctions[{module - 3}][{(address - first) // 4}] = {name};\n'
                 for module, _, entries in modules for address, name in sorted(entries.items()))
table += '    }\n} registerVpn3Bosses;\n}\n'
table_path = boss / 'boss-table.cpp'
write_source(table_path, table)
if args.source_only:
    raise SystemExit(0)

include_paths = (scratch / 'vu-recompiled/main', source / 'ps2xRuntime/include',
                 source / 'ps2xRuntime/src/lib/Kernel', source / 'ps2xIOP/include')
for path, optimization in [(path, '/O1') for _, path, _ in modules] + [(table_path, '/Od')]:
    obj = path.with_suffix('.obj')
    if obj.is_file() and obj.stat().st_size and obj.stat().st_mtime_ns >= path.stat().st_mtime_ns:
        continue
    with path.with_suffix('.cl.log').open('wb') as log:
        subprocess.run([str(msvc / 'bin/Hostx64/x64/cl.exe'), '/nologo', '/std:c++20', '/utf-8', '/EHsc',
                        optimization, '/MD', '/arch:AVX2', '/bigobj', *(f'/I{path}' for path in include_paths),
                        '/c', path.name], cwd=boss, env=env, creationflags=flags, stdin=subprocess.DEVNULL,
                       stdout=log, stderr=subprocess.STDOUT, check=True, timeout=300)
    print(f'Compiled {path.stem}', flush=True)
