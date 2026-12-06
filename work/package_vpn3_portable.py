"""Package the Windows launcher and the game-independent portable toolchain."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile

from build_vpn3_tools import build, env, flags, msvc, tools, work

ROOT = work.parent
PROTOTYPE = ROOT / "outputs/vpn3-prototype"
PORTABLE = PROTOTYPE / "portable"
BUILD = work / "vpn3-portable"
EXE = ROOT / "outputs/Vampire-Night-Recomp-Windows.exe"
SOURCES = ROOT / "outputs/Vampire-Night-Recomp-Source.zip"

SCRIPTS = (
    "build_vpn3_portable_guest.py", "build_vpn3_windows_release.py", "build_vpn3_tools.py",
    "relink_vpn3_probe.py", "build_vpn3_vu_revision.py", "build_vpn3_boss_overlays.py",
    "build_vpn3_boss_practice.py", "build_vpn3_vector_entries.py", "vpn3-expanded-entries.txt",
)
GRAPHICS = ("zstd.dll", "z.dll", "libpng16.dll", "libwebp.dll", "libsharpyuv.dll",
            "jpeg62.dll", "dxcompiler.dll", "shaderc_shared.dll")
REDIST = ("msvcp140.dll", "msvcp140_atomic_wait.dll", "vcruntime140.dll", "vcruntime140_1.dll")
LLVM_BIN = ("clang.exe", "clang-23.exe", "ld.lld.exe", "x86_64-w64-mingw32-clang++.exe",
            "mingw32-common.cfg", "x86_64-pc-windows-gnu.cfg", "x86_64-w64-windows-gnu.cfg",
            "libLLVM-23.dll", "libclang-cpp.dll", "libc++.dll", "libunwind.dll", "libwinpthread-1.dll")


def directory(archive, source, target, exclude=()):
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if path.is_file() and not set(relative.parts).intersection(exclude):
            archive.write(path, f"{target}/{relative.as_posix()}")


def add_python(archive, python):
    for name in ("python.exe", "pythonw.exe", "python3.dll", "python314.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        archive.write(python / name, f"python/{name}")
    directory(archive, python / "Lib", "python/Lib",
              ("__pycache__", "turtledemo", "idlelib", "ensurepip", "test", "tests", "site-packages"))
    directory(archive, python / "DLLs", "python/DLLs", ("__pycache__",))
    for name in ("tcl8.6", "tk8.6"):
        directory(archive, python / "tcl" / name, f"python/tcl/{name}", ("demos", "msgs-unused"))


def add_tools(archive, llvm, redist):
    archive.write(BUILD / "host/vpn3-host.exe", "tools/vpn3-host.exe")
    directory(archive, BUILD / "host/guest-include", "tools/guest-include")
    for name, path in (
        ("ps2recomp-vpn3-build/ps2xAnalyzer/ps2_analyzer.exe", build / "ps2xAnalyzer/ps2_analyzer.exe"),
        ("ps2recomp-vpn3-build/ps2xRecomp/ps2_recomp.exe", build / "ps2xRecomp/ps2_recomp.exe"),
        ("libchdr-ref-build/chdr.dll", tools / "libchdr-ref-build/chdr.dll"),
    ):
        archive.write(path, f"tools/{name}")
    for name in GRAPHICS:
        archive.write(tools / "deps/kzgs-deps/deps/bin" / name, f"tools/deps/kzgs-deps/deps/bin/{name}")
    for name in REDIST:
        archive.write(redist / name, f"tools/deps/kzgs-deps/deps/bin/{name}")
    base = "deps/pcsx2-646df006a4/bin/resources/shaders"
    directory(archive, tools / base, f"tools/{base}")
    for name in LLVM_BIN:
        archive.write(llvm / "bin" / name, f"tools/llvm-mingw/bin/{name}")
    for name in ("include", "lib/clang", "x86_64-w64-mingw32/lib"):
        directory(archive, llvm / name, f"tools/llvm-mingw/{name}")
    archive.write(llvm / "LICENSE.TXT", "tools/llvm-mingw/LICENSE.TXT")


def make_exe(stub, payload, output):
    with payload.open("rb") as file:
        package_id = hashlib.file_digest(file, "sha256").hexdigest()[:16].encode("ascii")
    pending = output.with_suffix(".pending")
    with pending.open("wb") as file:
        with stub.open("rb") as program:
            shutil.copyfileobj(program, file)
        offset = file.tell()
        with payload.open("rb") as data:
            shutil.copyfileobj(data, file)
        file.write(struct.pack("<8sQ16s", b"VPN3ZIP1", offset, package_id))
    pending.replace(output)


def main():
    candidate = sorted((msvc.parents[2] / "Redist/MSVC").glob("*/x64/Microsoft.VC143.CRT"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llvm", type=Path, default=BUILD / "llvm-mingw-20261202-ucrt-x86_64")
    parser.add_argument("--redist", type=Path, default=candidate[-1] if candidate else None)
    parser.add_argument("--python", type=Path, default=Path(sys.base_prefix))
    parser.add_argument("--cpu-target", choices=("avx2", "sse41"), default="avx2",
                        help="CPU target of the prebuilt Windows toolchain and host")
    args = parser.parse_args()
    if not args.redist:
        parser.error("Provide the application-local MSVC redistributable folder.")
    BUILD.mkdir(exist_ok=True)
    subprocess.run([sys.executable, "-B", work / "package_vpn3_windows_release.py"], check=True)
    framework = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"
    compiler = [framework / "csc.exe", "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                f"/reference:{framework / 'System.IO.Compression.dll'}",
                "/reference:System.Windows.Forms.dll", f"/win32icon:{PROTOTYPE / 'vampire-night-icon.ico'}"]
    source = PORTABLE / "bootstrap.cs"
    stub = BUILD / "bootstrap.exe"
    installed = BUILD / "installed-launcher.exe"
    direct = BUILD / "direct-play.exe"
    subprocess.run([*compiler, f"/out:{stub}", source], check=True, env=env, creationflags=flags)
    subprocess.run([*compiler, "/define:INSTALLED_GAME", f"/out:{installed}", source], check=True,
                   env=env, creationflags=flags)
    subprocess.run([*compiler, "/define:INSTALLED_GAME;DIRECT_PLAY", f"/out:{direct}", source], check=True,
                   env=env, creationflags=flags)
    archive_path = BUILD / "payload.zip"
    with ZipFile(archive_path, "w", compression=ZIP_DEFLATED, compresslevel=5) as archive:
        archive.write(PORTABLE / "setup.pyw", "setup.pyw")
        archive.writestr("cpu-target.txt", args.cpu_target + "\n")
        archive.write(installed, "installed-launcher.exe")
        archive.write(direct, "direct-play.exe")
        archive.write(PORTABLE / "README.md", "README.md")
        archive.write(PROTOTYPE / "WINDOWS-PREVIEW.md", "BUILDING.md")
        archive.write(SOURCES, "Source.zip")
        archive.write(ROOT / "outputs/Starta-Vampire-Night-snabbare.pyw", "outputs/Starta-Vampire-Night-snabbare.pyw")
        for name in ("windows_cpu_sets.py", "vampire_night_sound_test.py", "prepare_vpn3.py", "stage_vpn3_cd.py",
                     "stage_vpn3_iop.py", "map_vpn3.py", "run_vpn3_probe.py", "discover_dump.py",
                     "vampire-night-icon.ico", "vampire-night-icon.png", "d3d11-shader-cache.zip"):
            archive.write(PROTOTYPE / name, f"outputs/vpn3-prototype/{name}")
        for name in SCRIPTS:
            archive.write(work / name, f"work/{name}")
        with ZipFile(SOURCES) as sources:
            entry = "work/vpn3-boss-event-index.csv"
            archive.writestr(entry, sources.read(entry))
            archive.writestr("LICENSE", sources.read("LICENSE"))
        add_python(archive, args.python)
        add_tools(archive, args.llvm, args.redist)
    make_exe(stub, archive_path, EXE)
    print(f"Built {EXE} ({EXE.stat().st_size:,} bytes).")


if __name__ == "__main__":
    main()
