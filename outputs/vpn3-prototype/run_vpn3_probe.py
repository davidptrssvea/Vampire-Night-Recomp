"""Build the VPN3 prototype and run a hidden test or an interactive session."""

import argparse
from collections import deque
import csv
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from windows_cpu_sets import select_performance_cores


ENTRY_POINTS = (
    0x140008, 0x1A34B0, 0x1A0D90, 0x1A0E10, 0x1A1170, 0x1793E0,
    0x171140, 0x152120, 0x1692E0, 0x15DD80, 0x16B718, 0x151DB0, 0x1908D0,
    0x151368, 0x151D70, 0x1FA080, 0x1FAEA0, 0x1FAEB0, 0x1FAEF0,
)
BOOT_FUNCTIONS = {0x199DB0, 0x1A0D90, 0x1A11D0, 0x1793E0, 0x171140}
DIRECT_CALL = re.compile(r"\b\w+_0x([0-9a-f]+)\(rdram, ctx, runtime\);")
GUEST_BRANCH = re.compile(r"dispatchGuestBranch\(rdram, ctx, 0x([0-9a-f]+)u,", re.I)
REGISTRATION = re.compile(r"^\s*g_ps2RecompiledFunctionTable\[\d+\] = (\w+);")
OVERLAY_ENTRY = re.compile(r"^\s*g_ps2RecompiledFunctionTable\[\d+\] = (\w+); // 0x([0-9a-f]+)$", re.M)


def function_pointers(elf, compiled_addresses):
    data = elf.read_bytes()
    offset = struct.unpack_from("<I", data, 32)[0]
    stride, count = struct.unpack_from("<HH", data, 46)
    sections = [struct.unpack_from("<10I", data, offset + index * stride) for index in range(count)]
    for _, kind, _, _, rel_offset, rel_size, _, target, _, _ in sections:
        if kind != 9 or not 0 < target < count:  # SHT_REL
            continue
        _, _, _, base, file_offset, size, *_ = sections[target]
        relocations = data[rel_offset:rel_offset + rel_size]
        for address, info in struct.iter_unpack("<II", relocations):
            if (info & 0xFF) == 2 and base <= address <= base + size - 4:  # R_MIPS_32
                pointer = struct.unpack_from("<I", data, file_offset + address - base)[0]
                if pointer in compiled_addresses:
                    yield pointer


def select_functions(generated, elf, entry_points):
    paths = {int(p.stem.rsplit("_0x", 1)[1], 16): p for p in generated.glob("*_0x*.cpp")}
    if not paths:
        raise ValueError(f"No per-function generated C++ in {generated}")
    selected = {}
    # CRI and Naomi libraries used by the game's boot sequence.
    libraries = sorted(address for address in paths if 0x15DD80 <= address < 0x190070)
    symbol_map = elf.parent / "vpn3-functions.csv"
    known_main_functions = set()
    if symbol_map.is_file():
        with symbol_map.open(encoding="utf-8", newline="") as entries:
            known_main_functions = {int(entry["start"], 16) for entry in csv.DictReader(entries)}
        # Some dynamically selected library routines have no sized symbol but
        # were recovered by PS2Recomp before VPNGAME's __data_start symbol.
        known_main_functions.update(address for address in paths if 0x140008 <= address < 0x1BA080)
    callbacks = sorted(set(function_pointers(elf, paths)))
    pending = deque((address, 0) for address in (*entry_points, *libraries, *callbacks, *sorted(known_main_functions)))
    depths = {}
    while pending:
        address, depth = pending.popleft()
        if address not in paths or depths.get(address, 4) <= depth:
            continue
        path = paths[address]
        code = path.read_text(encoding="utf-8")
        if len(code) > 160_000 and address not in known_main_functions:
            continue
        selected[address] = path
        depths[address] = depth
        for value in DIRECT_CALL.findall(code):
            target = int(value, 16)
            if target != address:
                pending.appendleft((target, 0))
        branches = GUEST_BRANCH.findall(code)
        if address in BOOT_FUNCTIONS:
            pending.extend((int(target, 16), 0) for target in branches)
        elif depth < 3:
            limit = (len(branches), 6, 3)[depth]
            pending.extend((int(target, 16), depth + 1) for target in branches[:limit])
    return list(selected.values())


def write_guest_translation_units(functions, scratch):
    groups = [[]]
    group_size = 0
    for path in functions:
        length = path.stat().st_size
        if groups[-1] and group_size + length > 2_000_000:
            groups.append([])
            group_size = 0
        groups[-1].append(path)
        group_size += length

    units = []
    for index, group in enumerate(groups):
        unit = scratch / f"guest-ee-{index:02}.cpp"
        unit.write_text("".join(f'#include "{path.as_posix()}"\n' for path in group), encoding="utf-8")
        units.append(unit)
    return units


def use_render_queue_wait(functions, scratch):
    synch = next((path for path in functions if path.stem == "Synch__Fv_0x1a3840"), None)
    if synch is None:
        raise ValueError("No generated render-queue synchronization routine")
    source = synch.read_text(encoding="utf-8")
    for pc, extra in (
        ("1A38A4", """            const uint32_t previous = READ16(ADD32(GPR_U32(ctx, 28), 0xFFFF8D08u));
            const uint32_t elapsed = (GPR_U32(ctx, 3) - previous) & 0xFFFFu;
            const bool queueEmpty = READ16(0x441780u) == READ16(0x441782u);
            const uint32_t remaining = elapsed < 9088u ? 9088u - elapsed : 0u;
            const uint32_t ticks = queueEmpty ? remaining : std::min(16u, remaining);
            if (ticks != 0u ? runtime->eeScheduler().checkpointIdleTimer(1u, ticks) :
                              runtime->eeCheckpointDue())
                return;
"""),
        ("1A38DC", """            runtime->eeWaitVSyncTicks(1u, ctx->pc);
"""),
    ):
        split = f"            ctx->pc = 0x{pc}u;\n            if (runtime->eeCheckpointDue()) {{\n                return;\n            }}\n            goto label_{pc.lower()};"
        if source.count(split) != 1:
            raise ValueError(f"Expected a single polling back edge at 0x{pc}")
        source = source.replace(split, f"            ctx->pc = 0x{pc}u;\n{extra}            goto label_{pc.lower()};")
    patched = scratch / "render-queue-wait" / synch.name
    patched.parent.mkdir(exist_ok=True)
    patched.write_text('#include "runtime/ee_scheduler.h"\n' + source, encoding="utf-8")
    return [patched if path == synch else path for path in functions]


def split_game_overlay(source, scratch):
    preamble, *functions = re.split(r"(?=^// Function: )", source.read_text(encoding="utf-8"), flags=re.M)
    if not functions:
        raise ValueError(f"No function boundaries in {source}")
    units = []
    group = []
    size = 0
    for function in functions:
        if group and size + len(function) > 2_000_000:
            unit = scratch / f"game-optimized-{len(units):02}.cpp"
            unit.write_text(preamble + "".join(group), encoding="utf-8")
            units.append(unit)
            group, size = [], 0
        group.append(function)
        size += len(function)
    unit = scratch / f"game-optimized-{len(units):02}.cpp"
    unit.write_text(preamble + "".join(group), encoding="utf-8")
    units.append(unit)
    return units


def add_overlays(registration, job, scratch):
    module_data = []
    extra_sources = []
    for module_id, label, directory in ((1, "GAMEMOD", "title-generated"), (2, "OPTMOD", "options-generated")):
        module = job / directory
        source_path = module / "ps2_recompiled_functions.cpp"
        if not source_path.is_file():
            continue
        code = source_path.read_text(encoding="utf-8")
        for header in ("ps2_recompiled_functions.h", "ps2_recompiled_stubs.h"):
            code = code.replace(f"<{header}>", f'"{(module / header).as_posix()}"')
        if module_id == 1:
            title = r"(void Title_Init__Fv_0x7ce580\([^\n]+\{\n)"
            code, count = re.subn(title, r'\1    std::fprintf(stderr, "[VPN3] native Title_Init entered\\n");\n', code)
            if count != 1:
                raise ValueError("Missing owning function for Title_Init")
            code = "#include <cstdio>\n" + code
        compiled = scratch / ("game.cpp" if module_id == 1 else "options.cpp")
        compiled.write_text(code, encoding="utf-8")
        module_registration = (module / "register_functions.cpp").read_text(encoding="utf-8")
        entries = {int(address, 16): name for name, address in OVERLAY_ENTRY.findall(module_registration)}
        if not entries:
            raise ValueError(f"No native {label} overlay entries in {module}")
        complete = job / "title-complete-generated"
        if module_id == 1 and (complete / source_path.name).is_file():
            complete_map = (complete / "register_functions.cpp").read_text(encoding="utf-8")
            original_names = set(entries.values())
            extra_entries = {int(address, 16): name for name, address in OVERLAY_ENTRY.findall(complete_map)
                             if name not in original_names}
            extra_names = set(extra_entries.values())
            if not extra_names or entries.keys() & extra_entries.keys():
                raise ValueError("Invalid GAMEMOD initialized-data function addresses")
            complete_code = (complete / source_path.name).read_text(encoding="utf-8")
            for header in ("ps2_recompiled_functions.h", "ps2_recompiled_stubs.h"):
                complete_code = complete_code.replace(f"<{header}>", f'"{(complete / header).as_posix()}"')
            preamble, *parts = re.split(r"(?=^// Function: )", complete_code, flags=re.M)
            extra_parts = {match[1]: part for part in parts
                           if (match := re.search(r"^void (\w+)\(", part, re.M)) and match[1] in extra_names}
            if extra_parts.keys() != extra_names:
                raise ValueError("Missing GAMEMOD initialized-data function bodies")
            extra_source = scratch / "game-initializers.cpp"
            extra_source.write_text(preamble + "".join(extra_parts.values()), encoding="utf-8")
            extra_sources.append(str(extra_source))
            entries.update(extra_entries)
        module_data.append((module_id, label, compiled, entries))
        print(f"Registering {len(entries)} {label} entry points for module ID {module_id}.", flush=True)
    if not module_data:
        return registration, []

    base = int(re.search(r"g_ps2RecompiledFunctionTableBase = (0x[0-9a-f]+)u;", registration).group(1), 16)
    addresses = sorted({address for _, _, _, entries in module_data for address in entries})
    overlay_base, last_address = addresses[0], addresses[-1]
    slots = (last_address - base) // 4 + 1
    registration = re.sub(r"(g_ps2RecompiledFunctionTableEnd = )0x[0-9a-f]+u",
                          rf"\g<1>{last_address + 4:#x}u", registration)
    registration = re.sub(r"(g_ps2RecompiledFunctionTableSlotCount = )\d+u",
                          rf"\g<1>{slots}u", registration)
    registration = re.sub(r"(g_ps2RecompiledFunctionTable\[)\d+u\]", rf"\g<1>{slots}u]", registration)
    tables = "".join(f"PS2Runtime::RecompiledFunction overlay{module_id}[{(last_address - overlay_base) // 4 + 1}] = {{}};\n"
                     for module_id, _, _, _ in module_data)
    cases = "".join(f"    case {module_id}: function = overlay{module_id}[slot]; label = \"{label}\"; break;\n"
                    for module_id, label, _, _ in module_data)
    calls = "".join(f"        g_ps2RecompiledFunctionTable[{(address - base) // 4}] = vpn3OverlayDispatch;\n"
                    for address in addresses)
    calls += "".join(f"        overlay{module_id}[{(address - overlay_base) // 4}] = {name};\n"
                     for module_id, _, _, entries in module_data for address, name in entries.items())
    declarations = "".join(f"void {name}(uint8_t *, R5900Context *, PS2Runtime *);\n"
                           for name in sorted({name for _, _, _, entries in module_data for name in entries.values()}))
    registration += f'''
#include <cstdio>
#include <cstring>

{declarations}
namespace {{
{tables}
void vpn3OverlayDispatch(uint8_t *rdram, R5900Context *ctx, PS2Runtime *runtime)
{{
    uint32_t header[2];
    std::memcpy(header, rdram + 0x746800u, sizeof(header));
    const uint32_t slot = (ctx->pc - {overlay_base:#x}u) / 4u;
    PS2Runtime::RecompiledFunction function = nullptr;
    const char *label = "";
    if (header[0] == 0x336f574du && slot < {(last_address - overlay_base) // 4 + 1}u)
    {{
        switch (header[1])
        {{
{cases}        }}
    }}
    if (function == nullptr)
    {{
        std::fprintf(stderr, "[VPN3] native overlay unavailable: id=%u pc=0x%08x\\n", header[1], ctx->pc);
        ctx->pc = 0u;
        return;
    }}
    static uint32_t lastModule = 0;
    if (header[1] != lastModule)
    {{
        std::fprintf(stderr, "[VPN3] native %s entered at 0x%08x\\n", label, ctx->pc);
        lastModule = header[1];
    }}
    function(rdram, ctx, runtime);
}}

struct RegisterVpn3Overlays {{
    RegisterVpn3Overlays() {{
{calls}    }}
}} registerVpn3Overlays;
}}
'''
    return registration, [str(compiled) for _, _, compiled, _ in module_data] + extra_sources


def optional_renderer_libraries(build):
    cache = dict(line.split("=", 1) for line in (build / "CMakeCache.txt").read_text(encoding="utf-8").splitlines()
                 if line.startswith(("PS2X_KZVU_", "PS2X_KZGS_")) and "=" in line)
    libraries = []
    delayed = []
    microvu = cache.get("PS2X_KZVU_LIBRARY:FILEPATH")
    if microvu:
        libraries.extend((microvu, "pathcch.lib"))
    direct3d = cache.get("PS2X_KZGS_LIBRARY:FILEPATH")
    if direct3d:
        dependencies = Path(cache["PS2X_KZGS_DEPS:PATH"]) / "lib"
        libraries.append(direct3d)
        libraries.extend(str(dependencies / (name + ".lib")) for name in
                         ("zstd", "libpng16", "libwebp", "jpeg", "dxcompiler", "DirectX-Guids"))
        libraries.extend(("d3d11.lib", "d3d12.lib", "dxgi.lib", "d3dcompiler.lib", "dxguid.lib", "pathcch.lib",
                          "shlwapi.lib", "dwmapi.lib", "PowrProf.lib", "OneCore.lib", "comsuppw.lib", "delayimp.lib"))
        delayed.extend(f"/DELAYLOAD:{name}.dll" for name in ("zstd", "libpng16", "libwebp", "jpeg62", "dxcompiler"))
    return libraries, delayed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", type=Path, required=True, help="Directory holding the staged dump")
    parser.add_argument("--source", type=Path, required=True, help="Patched PS2Recomp source")
    parser.add_argument("--build", type=Path, required=True, help="Windows Release build of PS2Recomp")
    parser.add_argument("--raylib-include", type=Path, required=True, help="Directory holding raylib.h")
    parser.add_argument("--raylib-lib", type=Path, required=True, help="Path to the Release raylib.lib")
    parser.add_argument("--seconds", type=int, default=660)
    parser.add_argument("--entry", type=lambda value: int(value, 16), action="append", default=[])
    parser.add_argument("--skip-build", action="store_true", help="Run the already linked executable")
    parser.add_argument("--microvu", action="store_true", help="Enable the optional compiled VU1 backend")
    parser.add_argument("--d3d11-resources", type=Path, help="Enable hardware GS using the PCSX2 shader directory")
    parser.add_argument("--measure", action="store_true", help="Log native swaps and GPU frames every five seconds")
    parser.add_argument("--no-capture", action="store_true", help="Skip image capture for a hidden timing test")
    parser.add_argument("--render-queue-wait", action="store_true", help="Use the VPN3 timer and VBlank wait")
    parser.add_argument("--optimize-overlay", action="store_true", help="Optimize the native game overlay in batches")
    parser.add_argument("--parallel-iop", action="store_true", help="Run I/O processor work in a separate thread")
    parser.add_argument("--parallel-vif1", action="store_true", help="Run VIF1, VU1 and GIF work in a separate thread")
    parser.add_argument("--performance-cores", action="store_true", help="Use performance cores on hybrid Windows CPUs")
    parser.add_argument("--share-vu-memory", action="store_true", help="Share VU1 data memory with the compiled backend")
    parser.add_argument("--stop-at-tick", type=int, help="Exit a hidden test at this guest VBlank tick")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--play", action="store_true", help="Open the game with mouse and keyboard controls")
    mode.add_argument("--smoke-play", action="store_true", help="Test coin, Start, and shots in a hidden window")
    args = parser.parse_args()
    if args.parallel_vif1 and not (args.microvu and args.d3d11_resources):
        parser.error("The VIF1 worker requires both microVU and Direct3D 11")
    if args.share_vu_memory and not args.parallel_vif1:
        parser.error("Shared VU1 memory requires the VIF1 worker")
    job = args.job.resolve()
    source = args.source.resolve()
    build = args.build.resolve()
    generated = job / "output"
    scratch = job / "hidden-upstream-smoke"
    scratch.mkdir(exist_ok=True)
    binary = scratch / "vpn3-hidden-smoke.exe"
    flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    if not args.skip_build:
        functions = select_functions(generated, job / "VPNGAME-VPN3.elf", (*ENTRY_POINTS, *args.entry))
        if args.render_queue_wait:
            functions = use_render_queue_wait(functions, scratch)
        guest_units = write_guest_translation_units(functions, scratch)
        names = {path.stem for path in functions}
        registration = (generated / "register_functions.cpp").read_text(encoding="utf-8")
        registered_lines = []
        for line in registration.splitlines():
            match = REGISTRATION.match(line)
            if not match or match[1] in names:
                registered_lines.append(line)
        table = scratch / "table.cpp"
        registration, overlay_sources = add_overlays("\n".join(registered_lines) + "\n", job, scratch)
        table.write_text(registration, encoding="utf-8")
        print(f"Compiling {len(functions)} native guest functions in {len(guest_units)} batches.", flush=True)

        includes = (generated, source / "ps2xRuntime/include", source / "ps2xRuntime/src/lib/Kernel",
                    source / "ps2xIOP/include", args.raylib_include.resolve())
        libraries = (build / "ps2xRuntime/ps2_runtime.lib", build / "ps2xIOP/ps2_iop.lib",
                     args.raylib_lib.resolve())
        hardware_libraries, delayed_libraries = optional_renderer_libraries(build)
        compiler = ["cl.exe", "/nologo", "/std:c++20", "/utf-8", "/EHsc", "/MD", "/bigobj",
                    "/arch:AVX2", *(f"/I{path}" for path in includes)]
        with (scratch / "compile.log").open("wb") as log:
            guest_objects = []
            optimized_units = list(guest_units)
            if args.optimize_overlay:
                game = scratch / "game.cpp"
                if str(game) not in overlay_sources:
                    parser.error("Generate the game overlay before optimizing it")
                overlay_sources.remove(str(game))
                optimized_units.extend(split_game_overlay(game, scratch))
            for unit in optimized_units:
                obj = unit.with_suffix(".obj")
                subprocess.run([*compiler, "/O1", "/Ob2", "/c", unit.name, f"/Fo{obj.name}"],
                               cwd=scratch, creationflags=flags, stdout=log, stderr=subprocess.STDOUT,
                               check=True, timeout=300)
                guest_objects.append(obj.name)
            subprocess.run([*compiler, "/Od", *guest_objects, str(table),
                            *overlay_sources, str(source / "ps2xRuntime/src/main.cpp"), f"/Fe:{binary.name}",
                            "/link", "/LTCG", *delayed_libraries, *map(str, libraries), *hardware_libraries,
                            "opengl32.lib", "glu32.lib", "winmm.lib",
                            "user32.lib", "gdi32.lib", "shell32.lib", "ole32.lib", "oleaut32.lib", "advapi32.lib"],
                           cwd=scratch, creationflags=flags, stdout=log, stderr=subprocess.STDOUT,
                           check=True, timeout=900)
    if not binary.is_file():
        parser.error(f"No executable at {binary}. Run the build first.")

    run_env = os.environ | {"VPN3_IOPRP_PROBE": "1", "VPN3_DAEMON_IRX": str(job / "arcade-boot/DAEMON.IRX")}
    run_env.setdefault("PS2X_GS_ASYNC", "1")
    run_env.setdefault("PS2X_GS_THREADS", "2" if args.play else "1")
    if args.microvu:
        run_env.update(PS2X_VU1_KZVU="1", PS2X_VU1_XGKICK_TIMING="1")
    if args.parallel_iop:
        run_env["PS2X_IOP_THREAD"] = "1"
    if args.parallel_vif1:
        run_env["PS2X_VIF1_THREAD"] = "1"
    if args.share_vu_memory:
        run_env["PS2X_VIF1_SHARE_VU_RAM"] = "1"
    if args.d3d11_resources:
        resources = args.d3d11_resources.resolve()
        if not (resources / "shaders").is_dir():
            parser.error(f"No PS2 shaders in {resources}")
        build_cache = (build / "CMakeCache.txt").read_text(encoding="utf-8")
        dependencies = re.search(r"^PS2X_KZGS_DEPS:PATH=(.+)$", build_cache, re.M)
        if not dependencies:
            parser.error("The runtime needs to be configured with PS2X_KZGS_DEPS before enabling Direct3D 11")
        dependency_bin = Path(dependencies[1]) / "bin"
        run_env["PATH"] = str(dependency_bin) + os.pathsep + run_env.get("PATH", "")
        run_env.update(PS2X_KZGS="1", PS2X_KZGS_RESOURCES=str(resources))
    if args.measure:
        run_env["PS2X_PERF_LOG"] = "1"
    if args.no_capture:
        run_env["VPN3_NO_CAPTURE"] = "1"
    for key in ("VPN3_PLAY", "VPN3_HIDDEN_PROBE", "VPN3_CAPTURE_DIR", "VPN3_SMOKE_PLAY"):
        run_env.pop(key, None)
    captures = None
    log_path = scratch / ("play.log" if args.play else "boot-probe.log")
    if args.play:
        run_env["VPN3_PLAY"] = "1"
    else:
        run_env["VPN3_HIDDEN_PROBE"] = "1"
        if args.stop_at_tick:
            run_env["VPN3_STOP_TICK"] = str(args.stop_at_tick)
        if not args.no_capture:
            captures = tempfile.mkdtemp(prefix="frames-", dir=scratch)
            run_env["VPN3_CAPTURE_DIR"] = captures
        if args.smoke_play:
            run_env["VPN3_SMOKE_PLAY"] = "1"
            run_env["VPN3_TRACE_STAGE"] = "1"
            run_env["VPN3_SMOKE_SKIP_INTRO"] = "1"
            run_env["VPN3_SMOKE_COMBAT"] = "1"
            run_env["VPN3_SMOKE_START_DELAY"] = "100"
            run_env["VPN3_SMOKE_SHOT_INTERVAL"] = "16"
            run_env["VPN3_CAPTURE_INTERVAL"] = "120"
    with log_path.open("wb") as log:
        with subprocess.Popen([str(binary), str(job / "VPNGAME-VPN3.elf")], cwd=scratch,
                              env=run_env, creationflags=subprocess.CREATE_NO_WINDOW if args.play else flags,
                              stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT) as child:
            if args.performance_cores:
                try:
                    print(f"Selected {select_performance_cores(child.pid)} performance CPU sets.")
                except (AttributeError, OSError, ValueError) as error:
                    print(f"Using Windows CPU placement. {error}")
            try:
                code = child.wait(timeout=None if args.play else args.seconds)
                print(f"Runtime exited with code {code}.")
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                print(f"Startup probe stopped after {args.seconds} seconds.")
    print(log_path)
    if captures is not None:
        print(captures)


if __name__ == "__main__":
    main()
