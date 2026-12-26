"""Assemble the project source. Generated game code and imported data stay local."""

import csv
import difflib
import io
from pathlib import Path
import subprocess
import tarfile
from zipfile import ZIP_DEFLATED, ZipFile

from build_vpn3_boss_practice import campaign_trace

WORK = Path(__file__).resolve().parent
ROOT = WORK.parent
OUTPUTS = ROOT / "outputs"
PCSX2 = WORK / "deps/pcsx2-646df006a4"
KILLZONE = WORK / "deps/killzone-recomp-ref"
UPSTREAM = WORK / "ps2recomp-upstream"

PROTOTYPE_FILES = (
    "CMakeLists.txt", "aim.h", "aim_probe.cpp", "boot_probe.cpp", "prepare_vpn3.py", "map_vpn3.py",
    "stage_vpn3_cd.py", "stage_vpn3_iop.py", "run_vpn3_probe.py", "vampire_night_sound_test.py", "windows_cpu_sets.py",
    "discover_dump.py", "vampire-night-icon.ico", "vampire-night-icon.png", "d3d11-shader-cache.zip",
)
BUILD_FILES = (
    "build_vpn3_windows_release.py", "build_vpn3_tools.py", "relink_vpn3_probe.py", "run_vpn3_timing_probe.py",
    "build_vpn3_optimized_guest.py", "build_vpn3_vu_revision.py", "build_vpn3_optimized_overlay.py",
    "build_vpn3_boss_overlays.py", "build_vpn3_boss_practice.py", "build_vpn3_vector_entries.py",
    "build_vpn3_portable_host.py", "build_vpn3_portable_guest.py", "package_vpn3_portable.py",
    "package_vpn3_windows_release.py",
    "vpn3-expanded-entries.txt", "vpn3_exception_trace.cpp",
)


def git_patch(repo, prefix):
    def git(*args, **kwargs):
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, **kwargs)

    paths = (prefix, ":(exclude)ps2xRuntime/src/lib/vpn3_boss_practice.h")
    patch = git("diff", "--no-ext-diff", "HEAD", "--", *paths, check=True).stdout
    untracked = git("ls-files", "--others", "--exclude-standard", "-z", "--", *paths, check=True).stdout
    for path in untracked.decode("utf-8").split("\0"):
        if not path:
            continue
        if Path(path).suffix not in (".h", ".cpp"):
            raise ValueError(f"Unexpected untracked source: {path}")
        diff = git("diff", "--no-ext-diff", "--no-index", "--", "/dev/null", path)
        if diff.returncode != 1 or not diff.stdout.startswith(b"diff --git "):
            raise RuntimeError(f"Could not include {path} in runtime patch")
        patch += diff.stdout
    return patch


def pcsx2_patch():
    paths = (
        "pcsx2/GS/Renderers/Common/GSRenderer.cpp", "pcsx2/GS/Renderers/DX11/GSDevice11.cpp",
        "pcsx2/GS/Renderers/DX11/GSDevice11.h", "bin/resources/shaders/dx11/arcade-crt.fx",
    )
    with tarfile.open(WORK / "deps/pcsx2-646df006a4.tar.gz") as original:
        members = {member.name.split("/", 1)[1]: member for member in original.getmembers() if member.isfile()}
        changes = []
        for path in paths:
            before = original.extractfile(members[path]).read() if path in members else b""
            after = (PCSX2 / path).read_bytes().replace(b"\r\n", b"\n")
            changes.append(f"diff --git a/{path} b/{path}\n")
            if not before:
                changes.append("new file mode 100644\n")
            changes.extend(difflib.unified_diff(before.decode("utf-8").splitlines(keepends=True),
                                               after.decode("utf-8").splitlines(keepends=True),
                                               f"a/{path}" if before else "/dev/null", f"b/{path}"))
    return "".join(changes)


def main():
    archive_path = OUTPUTS / "Vampire-Night-Recomp-Source.zip"
    stored_index = WORK / "vpn3-boss-event-index.csv"
    if stored_index.is_file():
        event_index = stored_index.read_bytes()
    else:
        game = WORK / "vpn3-prototype-run"
        trace = campaign_trace((game / "vpn3-gamemod-functions.csv").read_text(encoding="utf-8"),
                               game / "hidden-upstream-smoke/v6-wide-performance/campaign-16x9-4k/run.log")
        output = io.StringIO(newline="")
        csv.writer(output, lineterminator="\n").writerows((name, f"{address:x}") for name, address in trace)
        event_index = output.getvalue().encode("utf-8")
    portable = OUTPUTS / "vpn3-prototype/portable"
    with ZipFile(archive_path, "w", compression=ZIP_DEFLATED, compresslevel=8) as archive:
        archive.write(portable / "README.md", "README.md")
        archive.write(ROOT / "BUILDING.md", "BUILDING.md")
        archive.write(OUTPUTS / "Starta-Vampire-Night-snabbare.pyw", "outputs/Starta-Vampire-Night-snabbare.pyw")
        archive.writestr("Start-Vampire-Night.cmd",
                         '@echo off\r\nstart "" pythonw.exe "%~dp0outputs\\Starta-Vampire-Night-snabbare.pyw"\r\n')
        archive.write(OUTPUTS / "castle.png", "outputs/castle.png")
        for name in PROTOTYPE_FILES:
            archive.write(OUTPUTS / "vpn3-prototype" / name, f"outputs/vpn3-prototype/{name}")
        for path in sorted(portable.iterdir()):
            if path.is_file():
                archive.write(path, path.relative_to(ROOT).as_posix())
        for name in BUILD_FILES:
            archive.write(WORK / name, f"work/{name}")
        archive.writestr("work/vpn3-boss-event-index.csv", event_index)
        for name in ("ps2recomp-vpn3-graphics.patch", "vpn3-controls.patch", "kzgs-windows-presentation.patch", "vpn3-fields.patch",
                     "pcsx2-windows-presentation.patch", "vpn3-bicubic.patch"):
            path = f"patches/{name}"
            # Windows checkouts can convert patch context to CRLF, breaking git apply.
            archive.writestr(path, (ROOT / path).read_bytes().replace(b"\r\n", b"\n"))
        for name, make_patch in (
            ("ps2recomp.patch", lambda: git_patch(UPSTREAM, ".")),
            ("kzgs.patch", lambda: git_patch(KILLZONE, "ext/kzgs")),
            ("kzvu-gif.patch", lambda: git_patch(KILLZONE, "ext/kzvu")),
            ("pcsx2.patch", pcsx2_patch),
        ):
            saved_patch = ROOT / "patches" / name
            data = saved_patch.read_bytes() if saved_patch.is_file() else make_patch()
            archive.writestr(f"patches/{name}", data.replace(b"\r\n", b"\n"))
        primary_licenses = (
            (UPSTREAM / "LICENSE", "PS2Recomp"), (KILLZONE / "LICENSE", "KillzoneRecomp"),
            (PCSX2 / "COPYING.GPLv3", "PCSX2"), (WORK / "libchdr-ref/LICENSE.txt", "libchdr"),
            (WORK / "deps/raylib-src/LICENSE", "raylib"),
            (WORK / "deps/raylib-src/src/external/glfw/LICENSE.md", "GLFW"),
        )
        for license_path, name in primary_licenses:
            saved_license = ROOT / "licenses" / f"{name}.txt"
            archive.write(saved_license if saved_license.is_file() else license_path, f"licenses/{name}.txt")
        extra_notices = {path.name: path for path in (portable / "notices").glob("*.txt")}
        extra_notices.update({path.name: path for path in (ROOT / "licenses").glob("*.txt")
                              if path.stem not in {name for _, name in primary_licenses}})
        for name, path in sorted(extra_notices.items()):
            archive.write(path, f"licenses/{name}")
        license_file = ROOT / "LICENSE"
        archive.write(license_file if license_file.is_file() else PCSX2 / "COPYING.GPLv3", "LICENSE")
    with ZipFile(archive_path) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("The generated ZIP is corrupt")
        print(f"Verified {len(archive.namelist())} source and documentation files in {archive_path}")


if __name__ == "__main__":
    main()
