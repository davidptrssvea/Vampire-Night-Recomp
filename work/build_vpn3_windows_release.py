"""Build the Windows preview locally from an original Export arcade dump."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.request import urlretrieve

from build_vpn3_tools import build, env, flags, msvc, source, tools, work

PACKAGE = Path(__file__).resolve().parents[1]
SCRIPTS = PACKAGE / "outputs/vpn3-prototype"
sys.path.insert(0, str(SCRIPTS))
from run_vpn3_probe import ENTRY_POINTS, REGISTRATION, add_overlays, select_functions
from stage_vpn3_cd import REQUIRED_GAME_FILES

PS2RECOMP = "ccc1655f4fe015b1615eb1a5d63e15acf6d69561"
KILLZONE = "23bcab5777f8192a96552f5013057a2730b80c27"
PCSX2 = "646df006a4688063e56c0826e7ea4b8bb0c112c4"
PCSX2_DIR = "pcsx2-646df006a4"
LIBCHDR = "72db197125ab29f1ef3bec4066884ec0e10851c8"
GRAPHICS_ARCHIVE = "pcsx2-windows-dependencies.7z"
GRAPHICS_URL = ("https://github.com/PCSX2/pcsx2-windows-dependencies/releases/download/"
                f"latest-windows-dependencies/{GRAPHICS_ARCHIVE}")
GRAPHICS_SHA256 = "03be6f4cfa0bb4f235b5d1fbb3dbcc7b0f405873dcef6ca0f60cba783a45d546"


def run(command, log, *, cwd=None):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("wb") as stream:
        try:
            subprocess.run(command, cwd=cwd, env=env, creationflags=flags, stdin=subprocess.DEVNULL,
                           stdout=stream, stderr=subprocess.STDOUT, check=True)
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f"{Path(command[0]).name} failed. See {log}") from error


def configure(source_dir, build_dir, target, *options):
    run(["cmake", "-S", source_dir, "-B", build_dir, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
         *options], build_dir / "configure.log")
    run(["cmake", "--build", build_dir, "--parallel", "1", "--target", *target], build_dir / "build.log")


def checkout(path, repo, commit, *patches):
    def git(*args):
        return subprocess.run(["git", "-c", "core.longpaths=true", "-C", path, *args], env=env,
                              creationflags=flags, stdin=subprocess.DEVNULL, capture_output=True, text=True)

    if not (path / ".git").is_dir():
        path.mkdir(parents=True, exist_ok=True)
        run(["git", "init", path], path.parent / f"{path.name}-init.log")
    current = git("rev-parse", "HEAD")
    if current.returncode != 0:
        run(["git", "-c", "core.longpaths=true", "fetch", "--depth", "1", repo, commit],
            path.parent / f"{path.name}-fetch.log", cwd=path)
        run(["git", "-c", "core.longpaths=true", "checkout", "--detach", "FETCH_HEAD"],
            path.parent / f"{path.name}-checkout.log", cwd=path)
        current = git("rev-parse", "HEAD")
    if not current.stdout.strip().startswith(commit):
        raise ValueError(f"{path} must be checked out at {commit}")
    for patch in patches:
        if git("apply", "--reverse", "--check", patch).returncode:
            run(["git", "apply", patch], path.parent / f"{path.name}-{patch.stem}.log", cwd=path)


def graphics_dependencies(graphics_deps, destination):
    if graphics_deps:
        if not all((graphics_deps / name).is_dir() for name in ("bin", "include", "lib")):
            raise ValueError("Select the extracted PCSX2 dependencies folder containing bin, include and lib.")
        if graphics_deps != destination:
            shutil.copytree(graphics_deps, destination, dirs_exist_ok=True)
        return
    ready = destination.parent / ".archive-sha256"
    if ready.is_file() and ready.read_text(encoding="ascii").strip() == GRAPHICS_SHA256:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    archive = destination.parent / GRAPHICS_ARCHIVE
    pending = archive.with_suffix(".partial")
    if not archive.is_file():
        print("Downloading PCSX2 graphics dependencies", flush=True)
        urlretrieve(GRAPHICS_URL, pending)
        with pending.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != GRAPHICS_SHA256:
            pending.unlink(missing_ok=True)
            raise ValueError("The PCSX2 dependencies archive has changed. Use --graphics-deps with the matching files.")
        pending.replace(archive)
    else:
        with archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != GRAPHICS_SHA256:
                raise ValueError(f"Unexpected checksum for {archive}. Use --graphics-deps with the matching files.")
    run(["tar", "-xf", archive, "-C", destination.parent], destination.parent / "extract.log")
    ready.write_text(GRAPHICS_SHA256 + "\n", encoding="ascii")


def prepare_tools(graphics_deps, job, logs, *, cpu_target="avx2"):
    gs_isa = "SSE4" if cpu_target == "sse41" else "AVX2"
    deps = tools / "deps"
    destination = deps / "kzgs-deps/deps"
    graphics_dependencies(graphics_deps, destination)
    patch_dir = PACKAGE / "patches"
    for path, repo, commit, *patches in (
        (source, "ran-j/PS2Recomp", PS2RECOMP, "ps2recomp.patch", "ps2recomp-vpn3-graphics.patch"),
        (deps / "killzone-recomp-ref", "drakolordx7/KillzoneRecomp", KILLZONE,
         "kzgs.patch", "kzvu-gif.patch", "kzgs-windows-presentation.patch"),
        (deps / PCSX2_DIR, "PCSX2/pcsx2", PCSX2, "pcsx2.patch", "pcsx2-windows-presentation.patch"),
        (tools / "libchdr-ref", "rtissera/libchdr", LIBCHDR),
    ):
        checkout(path, f"https://github.com/{repo}.git", commit, *(patch_dir / patch for patch in patches))
    scripts = Path(__file__).resolve().parent
    run([sys.executable, "-B", scripts / "build_vpn3_boss_practice.py", "--events", job / "mc0/EVTBL",
         "--trace", scripts / "vpn3-boss-event-index.csv", "--out",
         source / "ps2xRuntime/src/lib/vpn3_boss_practice.h"], logs / "build_vpn3_boss_practice.log")
    pcsx2 = deps / PCSX2_DIR
    killzone = deps / "killzone-recomp-ref/ext"
    kzgs, kzvu = deps / "kzgs-vpn3-build", deps / "kzvu-vpn3-build"
    configure(killzone / "kzgs", kzgs, ("kzgs",), f"-DKZGS_PCSX2_DIR={pcsx2}",
              f"-DKZGS_DEPS_DIR={destination}", f"-DKZGS_ISA={gs_isa}", "-DKZGS_BUILD_TEST=OFF", "-DKZGS_BUILD_TOOLS=OFF")
    configure(killzone / "kzvu", kzvu, ("kzvu",), f"-DKZVU_PCSX2_DIR={pcsx2}", "-DKZVU_BUILD_TEST=OFF", "-DKZ_ARCH_FLAG=")
    configure(tools / "libchdr-ref", tools / "libchdr-ref-build", ("chdr",),
              "-DBUILD_SHARED_LIBS=ON", "-DCHDR_WANT_TESTS=OFF")
    configure(source, build, ("ps2_analyzer", "ps2_recomp", "ps2_runtime"),
              "-DPS2X_BUILD_RUNTIME=ON", "-DPS2X_BUILD_STUDIO=OFF", "-DPS2X_BUILD_TEST=OFF",
              "-DPS2X_IOP_BUILD_TESTS=OFF", "-DPS2X_ENABLE_DEBUG_UI=OFF", "-DPS2X_ENABLE_FFMPEG=OFF",
              "-DPS2X_WINDOWS_AVX2=" + ("ON" if cpu_target == "avx2" else "OFF"),
              f"-DFETCHCONTENT_BASE_DIR={deps}", f"-DPS2X_KZGS_INCLUDE={killzone / 'kzgs/include'}",
              f"-DPS2X_KZGS_LIBRARY={kzgs / 'kzgs.lib'}", f"-DPS2X_KZGS_DEPS={destination}",
              f"-DPS2X_KZVU_INCLUDE={killzone / 'kzvu/include'}", f"-DPS2X_KZVU_LIBRARY={kzvu / 'kzvu.lib'}")


def stage(args, job, logs):
    for script, params in (
        ("stage_vpn3_iop.py", (args.bios, job, *(("--sram", args.sram) if args.sram else ()))),
        ("stage_vpn3_cd.py", (args.disc, tools / "libchdr-ref-build/chdr.dll", job, "--extract-all")),
        ("map_vpn3.py", ("--dongle", args.dongle, "--work-dir", job)),
    ):
        run([sys.executable, "-B", SCRIPTS / script, *params], logs / f"{Path(script).stem}.log")
    for path in REQUIRED_GAME_FILES:
        if not (job / path).is_file():
            raise ValueError(f"The arcade disc does not contain {path}. Select the Vampire Night disc CHD.")


def translate(job, scratch, logs, *, copy_corrected=True):
    analyzer = build / "ps2xAnalyzer/ps2_analyzer.exe"
    compiler = build / "ps2xRecomp/ps2_recomp.exe"
    config = job / "vpn3.toml"
    run([analyzer, job / "VPNGAME-VPN3.elf", config], logs / "analyzer.log", cwd=job)
    settings = config.read_text(encoding="utf-8").replace(
        "single_file_output = false",
        "single_file_output = false\nlow_memory_mode = true\noutput_worker_threads = 1", 1)
    config.write_text(settings, encoding="utf-8")
    for config in ("vpn3", "vpn3-options", "vpn3-title", "vpn3-title-complete"):
        run([compiler, job / f"{config}.toml"], logs / f"{config}-translate.log", cwd=job)
    generated = job / "output"
    if copy_corrected:
        corrected = scratch / "vu-recompiled/main"
        shutil.copytree(generated, corrected, dirs_exist_ok=True)
    functions = select_functions(generated, job / "VPNGAME-VPN3.elf", ENTRY_POINTS)
    names = {path.stem for path in functions}
    (scratch / "guest.cpp").write_text("".join(f'#include "{path.as_posix()}"\n' for path in functions),
                                       encoding="utf-8")
    registration = (generated / "register_functions.cpp").read_text(encoding="utf-8")
    lines = [line for line in registration.splitlines()
             if not (match := REGISTRATION.match(line)) or match[1] in names]
    registration, _ = add_overlays("\n".join(lines) + "\n", job, scratch)
    (scratch / "revised-table.cpp").write_text(registration, encoding="utf-8")
    shutil.copyfile(scratch / "game-initializers.cpp", scratch / "overlay-extra.cpp")


def build_game(job, scratch, logs):
    includes = (job / "output", source / "ps2xRuntime/include", source / "ps2xRuntime/src/lib/Kernel",
                source / "ps2xIOP/include")
    compiler = [msvc / "bin/Hostx64/x64/cl.exe", "/nologo", "/std:c++20", "/utf-8", "/EHsc", "/MD",
                "/bigobj", "/arch:AVX2", *(f"/I{path}" for path in includes)]
    for name in ("options", "overlay-extra", "main"):
        translation_unit = source / "ps2xRuntime/src/main.cpp" if name == "main" else scratch / f"{name}.cpp"
        run([*compiler, "/Od", "/c", translation_unit, f"/Fo{name}.obj"], logs / f"{name}.log", cwd=scratch)
    scripts = Path(__file__).resolve().parent
    for script, options in (
        ("build_vpn3_optimized_guest", ()),
        ("build_vpn3_vu_revision", ("--title-dir", job / "title-generated", "--source-only")),
        ("build_vpn3_optimized_overlay", ()),
        ("build_vpn3_boss_overlays", ()),
        ("build_vpn3_vector_entries", ()),
        ("run_vpn3_timing_probe", ("v6-practice-records", "--gpu", "--microvu", "--optimized-overlay",
                                  "--idle-timer", "--poll-interval", "16", "--boss-overlays",
                                  "--rebuild-entry", "161e48", "--rebuild-entry", "161fb8",
                                  "--rebuild-entry", "194920", "--rebuild-entry", "1b53b0", "--build-only")),
    ):
        print(f"Running {script}", flush=True)
        run([sys.executable, "-B", scripts / f"{script}.py", *options], logs / f"{script}.log")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("dongle", "disc", "bios"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    parser.add_argument("--sram", type=Path)
    parser.add_argument("--graphics-deps", type=Path, help="Use already extracted PCSX2 Windows dependencies")
    parser.add_argument("--reuse-toolchain", action="store_true", help="Use a toolchain already built for this release")
    parser.add_argument("--portable-toolchain", choices=("avx2", "sse41"),
                        help="Build only the tools and libraries for the given portable CPU target")
    parser.add_argument("--reuse-game-data", action="store_true", help="Reuse a previously staged and translated build")
    args = parser.parse_args()
    if not args.reuse_toolchain:
        if os.environ.get("VSCMD_ARG_TGT_ARCH") != "x64":
            parser.error("Open an x64 Native Tools Command Prompt for Visual Studio first.")
    for name in ("dongle", "disc", "bios", "sram"):
        if path := getattr(args, name):
            if not path.is_file():
                parser.error(f"{name}: file not found: {path}")
            setattr(args, name, path.resolve())
    job = work / "vpn3-prototype-run"
    scratch = job / "hidden-upstream-smoke"
    scratch.mkdir(parents=True, exist_ok=True)
    logs = work / "setup-logs"
    if not args.reuse_game_data:
        run([sys.executable, "-B", SCRIPTS / "prepare_vpn3.py", "--dongle", args.dongle,
             "--work-dir", job, "--stage-card"], logs / "prepare_vpn3.log")
    if not args.reuse_toolchain:
        print("Building the Windows toolchain", flush=True)
        prepare_tools(args.graphics_deps.resolve() if args.graphics_deps else None, job, logs,
                      cpu_target=args.portable_toolchain or "avx2")
    if args.portable_toolchain:
        return
    if not args.reuse_game_data:
        print("Importing and translating your arcade dump", flush=True)
        stage(args, job, logs)
        translate(job, scratch, logs)
    build_game(job, scratch, logs)
    print(f"Build complete. Run {PACKAGE / 'Start-Vampire-Night.cmd'}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(str(error))
