"""Build the native Linux engine from the pinned upstream archives."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

from build_vpn3_portable_host import write_guest_headers


ROOT = Path(__file__).resolve().parents[1]
ENGINE_TOOLCHAIN = "linux-native-engine-v5"
ENGINE_STAMP = "linux-native-engine-v7"
DEPS = {
    "raylib": "RAYLIB",
    "libdwarf": "LIBDWARF",
    "ELFIO": "ELFIO",
    "fmt": "FMT",
    "toml11": "TOML11",
    "rabbitizer": "RABBITIZER",
    "nlohmann-json": "NLOHMANN_JSON",
}


def apply_source_patch(source, patch):
    marker = source / f".vpn3-{patch.stem}"
    if marker.is_file():
        return
    patch_data = patch.read_bytes().replace(b"\r\n", b"\n")
    changes = subprocess.check_output(["git", "apply", "--numstat", "-z", "-"],
                                      cwd=source, input=patch_data)
    for entry in changes.rstrip(b"\0").split(b"\0"):
        name = entry.split(b"\t", 2)[2].decode()
        path = source / name
        if path.is_file():
            content = path.read_bytes()
            if b"\r\n" in content:
                path.write_bytes(content.replace(b"\r\n", b"\n"))
    subprocess.run(["git", "apply", "-"], cwd=source, input=patch_data, check=True)
    marker.touch()


def extract(archives, name, destination, patches=()):
    if destination.is_dir():
        return
    matches = list(archives.glob(f"{name}-*.tar.gz"))
    if len(matches) != 1:
        raise ValueError(f"Expected one pinned {name} archive in {archives}")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        with tarfile.open(matches[0]) as archive:
            archive.extractall(temp, filter="data")
        entries = list(Path(temp).iterdir())
        source = entries[0] if len(entries) == 1 and entries[0].is_dir() else Path(temp)
        for patch in patches:
            apply_source_patch(source, patch)
        if source == Path(temp):
            shutil.copytree(source, destination)
        else:
            source.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, default=ROOT / "upstream")
    parser.add_argument("--toolchain", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--opengl", action="store_true", help="Build the optional OpenGL GS renderer")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    toolchain = args.toolchain.resolve()
    toolchain.mkdir(parents=True, exist_ok=True)
    ps2recomp = toolchain / "ps2recomp-upstream"
    pcsx2 = toolchain / "pcsx2"
    killzone = toolchain / "killzone-recomp"
    patches = ROOT / "patches"
    extract(args.archives, "PS2Recomp", ps2recomp, (patches / "ps2recomp.patch",))
    extract(args.archives, "PCSX2", pcsx2)
    apply_source_patch(pcsx2, patches / "pcsx2-linux-vu-jump-cache.patch")
    extract(args.archives, "KillzoneRecomp", killzone, (patches / "kzvu-linux.patch",))
    apply_source_patch(killzone, patches / "kzvu-linux-gif.patch")
    apply_source_patch(killzone, patches / "kzvu-abort.patch")
    if args.opengl:
        apply_source_patch(killzone, patches / "kzgs.patch")
        apply_source_patch(killzone, patches / "kzgs-linux.patch")
        apply_source_patch(killzone, patches / "kzgs-linux-display.patch")
        apply_source_patch(killzone, patches / "kzgs-linux-input.patch")
        apply_source_patch(ps2recomp, patches / "ps2recomp-linux-gs.patch")
        apply_source_patch(ps2recomp, patches / "ps2recomp-linux-perf.patch")
        apply_source_patch(ps2recomp, patches / "ps2recomp-linux-gif.patch")
        apply_source_patch(ps2recomp, patches / "ps2recomp-linux-display.patch")
        apply_source_patch(ps2recomp, patches / "ps2recomp-linux-input.patch")
        apply_source_patch(ps2recomp, patches / "ps2recomp-linux-ranking-probe.patch")
        apply_source_patch(pcsx2, patches / "pcsx2-linux-gl.patch")
        apply_source_patch(pcsx2, patches / "pcsx2-linux-egl-visual.patch")
        apply_source_patch(pcsx2, patches / "pcsx2-linux-perf.patch")
        apply_source_patch(pcsx2, patches / "pcsx2-linux-display.patch")
        apply_source_patch(pcsx2, patches / "pcsx2-linux-pipeline-lifetime.patch")
    apply_source_patch(ps2recomp, patches / "ps2recomp-vpn3-graphics.patch")
    for name in (*DEPS, "libchdr"):
        extract(args.archives, name, toolchain / name)
    engine = toolchain / "ps2recomp-vpn3-build"
    write_guest_headers(engine / "guest-include", runtime=ps2recomp / "ps2xRuntime/include")
    host_headers = engine / "host-include"
    host_headers.mkdir(exist_ok=True)
    shutil.copyfile(engine / "guest-include/guest_call_list.h", host_headers / "guest_call_list.h")
    options = [
        f"-DFETCHCONTENT_SOURCE_DIR_{key}={toolchain / name}"
        for name, key in DEPS.items()
    ]
    options.extend((
        f"-DVPN3_NATIVE_PCSX2_SOURCE={pcsx2}",
        f"-DVPN3_NATIVE_KZVU_SOURCE={killzone / 'ext/kzvu'}",
        f"-DVPN3_NATIVE_KZGS_SOURCE={killzone / 'ext/kzgs' if args.opengl else ''}",
    ))
    host = ROOT / "outputs/vpn3-prototype/portable/linux/NativeHost.cmake"
    for source, build, targets, extra in (
        (toolchain / "libchdr", toolchain / "libchdr-ref-build", ("chdr",),
         ["-DBUILD_SHARED_LIBS=ON", "-DCHDR_WANT_TESTS=OFF"]),
        (ps2recomp, engine, ("ps2_analyzer", "ps2_recomp", "vpn3-host"),
         [f"-DCMAKE_PROJECT_PS2RetroX_INCLUDE={host}", *options]),
    ):
        subprocess.run(["cmake", "-S", source, "-B", build, "-G", "Ninja",
                        "-DCMAKE_BUILD_TYPE=Release", *extra], check=True)
        subprocess.run(["cmake", "--build", build, "--parallel", str(args.jobs), "--target",
                        *targets], check=True)
    (toolchain / ENGINE_STAMP).write_text("opengl\n" if args.opengl else "software\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
