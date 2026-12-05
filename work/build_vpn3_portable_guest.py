"""Import an arcade dump and compile its code for the portable host."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from build_vpn3_tools import build, env, flags, tools, windows, work
from build_vpn3_windows_release import SCRIPTS, run, stage, translate

SCRIPTS_DIR = Path(__file__).resolve().parent
LLVM = tools / "llvm-mingw/bin/x86_64-w64-mingw32-clang++.exe"
INCLUDES = (tools if windows else build) / "guest-include"
HOST = (tools / "vpn3-host.exe") if windows else (build / "vpn3-host")
MODULE = "vpn3-guest.dll" if windows else "vpn3-guest.so"
GIB = 1024 ** 3


def build_workers():
    # Clang processes run at below-normal priority and leave capacity for other apps.
    cpu_budget = max(1, (os.cpu_count() or 2) // 2)
    if not windows:
        return min(3, cpu_budget)

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                    ("physical", ctypes.c_uint64), ("available", ctypes.c_uint64),
                    ("page_file", ctypes.c_uint64), ("available_page_file", ctypes.c_uint64),
                    ("virtual", ctypes.c_uint64), ("available_virtual", ctypes.c_uint64),
                    ("extended_virtual", ctypes.c_uint64)]

    memory = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
        memory_budget = max(1, (memory.available - GIB * 3 // 2) // (GIB // 2))
    else:
        memory_budget = 2
    return min(6, cpu_budget, memory_budget)


def report(phase, **detail):
    print("VPN3 PROGRESS " + json.dumps({"phase": phase, **detail}), flush=True)


def write_source(path, content):
    if not path.is_file() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")


def sanitize(content):
    return content.replace("throw std::runtime_error(", "portableGuestError(")


def split_text(source, target, prefix):
    header, *functions = re.split(r"(?=^// Function: )", source.read_text(encoding="utf-8"), flags=re.M)
    if not functions:
        raise ValueError(f"No native functions found in {source.name}")
    parts = []
    current = []
    length = 0
    for function in functions:
        if current and length + len(function) > 2_000_000:
            parts.append(current)
            current, length = [], 0
        current.append(function)
        length += len(function)
    parts.append(current)
    units = []
    for index, chunk in enumerate(parts):
        path = target / f"{prefix}-{index:02}.cpp"
        write_source(path, sanitize(header + "".join(chunk)))
        units.append(path)
    return units


def split_includes(sources, target, prefix, weights):
    sanitized = target / "functions"
    sanitized.mkdir(exist_ok=True)
    units, current, length = [], [], 0
    for source in sources:
        size = source.stat().st_size
        if current and length + size > 1_500_000:
            units.append((current, length))
            current, length = [], 0
        content = source.read_text(encoding="utf-8")
        if "throw std::runtime_error(" in content:
            replacement = sanitized / source.name
            write_source(replacement, sanitize(content))
            source = replacement
        current.append(source)
        length += size
    if current:
        units.append((current, length))
    result = []
    for index, (group, length) in enumerate(units):
        path = target / f"{prefix}-{index:02}.cpp"
        write_source(path, "".join(f'#include "{source.as_posix()}"\n' for source in group))
        weights[path] = length
        result.append(path)
    return result


def generate_overrides(job, scratch, logs):
    entries = (SCRIPTS_DIR / "vpn3-expanded-entries.txt").read_text(encoding="utf-8").splitlines()
    extra = [argument for entry in entries for argument in ("--extra-entry", entry)]
    index = SCRIPTS_DIR / "vpn3-boss-event-index.csv"
    trace = ("--trace", index) if index.is_file() else ()
    for name, options in (
        ("build_vpn3_vu_revision", ("--title-dir", job / "title-generated",
                                   "--generated-dir", job / "output", "--source-only")),
        ("build_vpn3_boss_overlays", ("--source-only",)),
        ("build_vpn3_vector_entries", ("--source-only",)),
        ("relink_vpn3_probe", ("portable", "--generate-extra", "--optimized-ee",
                             "--vblank-wait", "--idle-timer", "--poll-interval", "16", *extra,
                             "--rebuild-entry", "1a7000", "--rebuild-entry", "161e48",
                             "--rebuild-entry", "161fb8", "--rebuild-entry", "194920", "--rebuild-entry", "1b53b0")),
        ("build_vpn3_boss_practice", ("--events", job / "mc0/EVTBL", *trace, "--binary",
                                    "--out", scratch / "vpn3-boss-setup.bin")),
    ):
        run([sys.executable, "-B", SCRIPTS_DIR / f"{name}.py", *options], logs / f"{name}.log")


def prepare_units(job, scratch, target, weights):
    bosses = scratch / "boss-overlays"
    inputs = [Path(path) for path in re.findall(r'^#include "([^"]+)"$',
                                               (scratch / "guest.cpp").read_text(encoding="utf-8"), re.M)]
    # Keep the base registration before late replacements. The guest module's
    # initialization runs the registration objects in this link order.
    units = [bosses / "boss-table.cpp"]
    units += split_includes(inputs, target, "ee", weights)
    units += [scratch / "options.cpp", scratch / "overlay-extra.cpp"]
    units += split_text(scratch / "vu-fixed-main.cpp", target, "vu")
    units += split_text(scratch / "vu-fixed-game.cpp", target, "game")
    extra = (scratch / "portable-extra.cpp").read_text(encoding="utf-8")
    for path in re.findall(r'^#include "([^"]+\.cpp)"$', extra, re.M):
        original = Path(path)
        content = original.read_text(encoding="utf-8")
        if "throw std::runtime_error(" in content:
            replacement = target / "functions" / original.name
            write_source(replacement, sanitize(content))
            extra = extra.replace(f'"{path}"', f'"{replacement.as_posix()}"')
    overrides = target / "overrides.cpp"
    write_source(overrides, sanitize(extra))
    units.extend((overrides, bosses / "vector-entries.cpp"))
    for chapter in range(2, 7):
        units += split_text(bosses / f"BS{chapter}MOD.cpp", target, f"boss{chapter}")
    return units


def compile_guest(job, scratch, compiler, headers, jobs, optimization):
    target = scratch / "portable-compile"
    target.mkdir(exist_ok=True)
    weights = {}
    inputs = prepare_units(job, scratch, target, weights)
    sources = []
    for path in (*inputs, headers / "guest_entry.cpp"):
        if path.parent != target:
            wrapped = target / path.name
            write_source(wrapped, sanitize(path.read_text(encoding="utf-8")))
            path = wrapped
        sources.append(path)
    build_options = ("-std=gnu++20", "-mavx2", optimization, "-fno-exceptions", "-funwind-tables",
                     "-I", headers, "-I", job / "output")
    for path in sources:
        if path not in weights:
            weights[path] = path.stat().st_size
    shared = target / "guest-prefix.h"
    prefix = '#include <stdexcept>\n#include "ps2_runtime_macros.h"\n'
    if not windows:
        prefix += 'using std::isnan;\n'
    write_source(shared, prefix + '#include "ps2_syscalls.h"\n#include "ps2_stubs.h"\n')
    if not windows:
        build_options += ("-fPIC", "-fvisibility=hidden")
    clang = windows or "clang" in compiler.name
    pch = shared.with_suffix(".pch") if clang else shared.with_suffix(".h.gch")
    try:
        run([compiler, *build_options, "-x", "c++-header", shared, "-o", pch], target / "pch.log", cwd=target)
        build_options += ("-include-pch", pch) if clang else ("-include", shared)
    except RuntimeError as error:
        print(f"Compiling without the shared header cache. {error}", flush=True)

    def compile_source(unit):
        obj = unit.with_suffix(".obj")
        run([compiler, *build_options, "-c", unit, "-o", obj], unit.with_suffix(".log"), cwd=target)
        return obj

    total_weight = sum(weights.values())
    completed_weight = 0
    report("compile", batches=len(sources), workers=jobs, done=0, weight=0, total_weight=total_weight)
    # Schedule larger batches first while keeping the original registration order for linking.
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        pending = {source: pool.submit(compile_source, source)
                   for source in sorted(sources, key=weights.__getitem__, reverse=True)}
        future_weights = {future: weights[source] for source, future in pending.items()}
        try:
            for index, result in enumerate(as_completed(future_weights), 1):
                result.result()
                completed_weight += future_weights[result]
                report("compile", batches=len(sources), workers=jobs, done=index,
                       weight=completed_weight, total_weight=total_weight)
        except BaseException:
            for result in pending.values():
                result.cancel()
            raise
    objects = [pending[source].result() for source in sources]
    response = target / "link.rsp"
    response.write_text("\n".join(f'"{obj.name}"' for obj in objects) + "\n", encoding="utf-8")
    pending = scratch / f".pending-{MODULE}"
    report("finish")
    link_options = ("-static",) if windows else ("-Wl,-z,defs",)
    run([compiler, "-shared", *link_options, "-o", pending, "@link.rsp"], target / "link.log", cwd=target)
    pending.replace(scratch / MODULE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("dongle", "disc", "bios"):
        parser.add_argument(f"--{option}", type=Path)
    parser.add_argument("--compiler", type=Path, default=LLVM if windows else shutil.which("g++"))
    parser.add_argument("--headers", type=Path, default=INCLUDES)
    parser.add_argument("--host", type=Path, default=HOST)
    parser.add_argument("--reuse-game-data", action="store_true")
    parser.add_argument("--reuse-sources", action="store_true")
    parser.add_argument("--jobs", type=int, choices=range(1, 7), default=None)
    parser.add_argument("--unoptimized", action="store_true")
    args = parser.parse_args()
    if not args.compiler:
        parser.error("No C++ compiler found. Install g++ or specify --compiler.")
    if not windows:
        if not os.environ.get("VPN3_BUILD_WORKSPACE") or not os.environ.get("VPN3_BUILD_TOOLCHAIN"):
            parser.error("Set VPN3_BUILD_WORKSPACE and VPN3_BUILD_TOOLCHAIN to dedicated Linux directories.")
        if not (args.headers / "guest_call_list.h").is_file():
            parser.error(f"Build the native Linux engine first. Missing headers in {args.headers}")
    jobs = args.jobs or build_workers()
    args.sram = None
    if not args.reuse_game_data and not args.reuse_sources:
        for name in ("dongle", "disc", "bios"):
            path = getattr(args, name)
            if not path or not path.is_file():
                parser.error(f"Select a valid {name} file.")
            setattr(args, name, path.resolve())
    job = work / "vpn3-prototype-run"
    scratch = job / "hidden-upstream-smoke"
    scratch.mkdir(parents=True, exist_ok=True)
    logs = work / "setup-logs"
    if not args.reuse_game_data and not args.reuse_sources:
        report("import", workers=jobs)
        run([sys.executable, "-B", SCRIPTS / "prepare_vpn3.py", "--dongle", args.dongle,
             "--work-dir", job, "--stage-card"], logs / "prepare_vpn3.log")
        stage(args, job, logs)
        report("translate")
        translate(job, scratch, logs, copy_corrected=False)
    report("prepare", workers=jobs)
    if not args.reuse_sources:
        generate_overrides(job, scratch, logs)
    compile_guest(job, scratch, args.compiler.resolve(), args.headers.resolve(), jobs,
                  "-O0" if args.unoptimized else "-O1")
    if windows:
        shutil.copyfile(args.host, scratch / "v6-practice-records.exe")
    report("ready")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(str(error))
