"""Build the reusable Windows engine. This build takes no game files."""

import argparse
from pathlib import Path
import re
import shutil
import subprocess

from build_vpn3_tools import build, env, flags, msvc, sdk, sdk_version, source, tools, work

PORTABLE = work.parent / "outputs/vpn3-prototype/portable"
OUTPUT = work / "vpn3-portable" / "host"


def build_host(cpu_target):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    deps = tools / "deps"
    runtime = source / "ps2xRuntime"
    includes = (PORTABLE, runtime / "include", runtime / "src/lib/Kernel", source / "ps2xIOP/include",
                OUTPUT / "guest-include",
                deps / "raylib-src/src", deps / "raylib-src/src/external/glfw/include",
                deps / "killzone-recomp-ref/ext/kzgs/include", deps / "killzone-recomp-ref/ext/kzvu/include")
    compiler = msvc / "bin/Hostx64/x64/cl.exe"
    linker = compiler.with_name("link.exe")
    resource_compiler = sdk / "bin" / sdk_version / "x64/rc.exe"
    arch_flags = ("/arch:AVX2",) if cpu_target == "avx2" else ()
    base = [compiler, "/nologo", "/std:c++20", "/utf-8", "/EHsc", "/MD", *arch_flags,
            "/O2", "/Ob2", "/Oi", "/GL", "/Gy", "/Gw", "/DNDEBUG", *(f"/I{path}" for path in includes)]
    runtime_flags = ("/DGRAPHICS_API_OPENGL_33", "/DPLATFORM_DESKTOP", "/DPS2X_ENABLE_IOP_RPC_TRACE=1",
                     "/DPS2X_HAS_FFMPEG=0", "/DPS2_RUNTIME_LOGS=1", "/DPS2X_HAVE_KZGS=1",
                     "/DPS2X_HAVE_KZVU=1", "/DVPN3_LOCAL_BOSS_RECIPES", "/fp:fast", "/GS-")
    with (OUTPUT / "build.log").open("wb") as stream:
        def run(args):
            subprocess.run(args, cwd=OUTPUT, env=env, creationflags=flags, stdout=stream, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, check=True)
        run([resource_compiler, "/nologo", f"/i{PORTABLE.parent}", "/fohost-icon.res", PORTABLE / "host_icon.rc"])
        run([*base, *runtime_flags, "/c", runtime / "src/lib/ps2_runtime.cpp", "/Foportable-runtime.obj"])
        run([*base, "/c", runtime / "src/lib/vpn3_raw_mouse.cpp", "/Foportable-raw-mouse.obj"])
        run([*base, "/Dmain=vpn3RuntimeMain", "/c", runtime / "src/main.cpp", "/Foportable-main.obj"])
        run([*base, "/c", PORTABLE / "host_main.cpp", "/Fohost-main.obj"])
        graphics = deps / "kzgs-deps/deps/lib"
        libraries = (build / "ps2xRuntime/ps2_runtime.lib", build / "ps2xIOP/ps2_iop.lib",
                     deps / "raylib-build/raylib/raylib.lib", deps / "kzvu-vpn3-build/kzvu.lib",
                     deps / "kzgs-vpn3-build/kzgs.lib",
                     *(graphics / f"{name}.lib" for name in
                       ("zstd", "libpng16", "libwebp", "jpeg", "dxcompiler", "DirectX-Guids")),
                     "d3d11.lib", "d3d12.lib", "dxgi.lib", "d3dcompiler.lib", "dxguid.lib", "pathcch.lib",
                     "shlwapi.lib", "dwmapi.lib", "PowrProf.lib", "OneCore.lib", "comsuppw.lib", "delayimp.lib",
                     "opengl32.lib", "glu32.lib", "winmm.lib", "user32.lib", "gdi32.lib", "shell32.lib",
                     "ole32.lib", "oleaut32.lib", "advapi32.lib", "ws2_32.lib", "comctl32.lib")
        delay = [f"/DELAYLOAD:{dll}.dll" for dll in ("zstd", "libpng16", "libwebp", "jpeg62", "dxcompiler")]
        run([linker, "/NOLOGO", "/LTCG", "/OUT:vpn3-host.exe", *delay,
             "host-main.obj", "portable-main.obj", "portable-runtime.obj", "portable-raw-mouse.obj", "host-icon.res",
             *libraries])
    return OUTPUT / "vpn3-host.exe"


def write_guest_headers(destination):
    runtime = source / "ps2xRuntime/include"
    destination.mkdir(parents=True, exist_ok=True)
    nested = destination / "runtime"
    nested.mkdir(exist_ok=True)
    original = (runtime / "ps2_runtime.h").read_text(encoding="utf-8")
    context = original[original.index("enum PS2Exception"):original.index("class PS2Runtime\n")]
    (destination / "guest_context.h").write_text(
        '#pragma once\n#include <cstring>\n#include <iomanip>\n#include <iostream>\n'
        '#include <immintrin.h>\n#include "runtime/ps2_memory.h"\n' + context, encoding="utf-8")
    memory = (runtime / "runtime/ps2_memory.h").read_text(encoding="utf-8")
    constants = memory[memory.index("constexpr uint32_t PS2_RAM_SIZE"):memory.index("inline std::atomic")]
    (nested / "ps2_memory.h").write_text("#pragma once\n#include <cstddef>\n#include <cstdint>\n" + constants,
                                        encoding="utf-8")
    for name in ("ps2_address.h", "vpn3_aspect.h"):
        shutil.copyfile(runtime / "runtime" / name, nested / name)
    for name in ("ps2_call_list.h", "ps2_runtime_macros.h"):
        shutil.copyfile(runtime / name, destination / name)
    call_source = (runtime / "ps2_call_list.h").read_text(encoding="utf-8")
    call_macros = []
    for kind in ("STUB", "SYSCALL"):
        block = call_source.split(f"#define PS2_{kind}_LIST(X)", 1)[1].split("#define", 1)[0]
        names = list(dict.fromkeys(re.findall(r"^\s*X\((\w+)\)", block, re.M)))
        call_macros.append(f"#define VPN3_GUEST_{kind}_LIST(X) " + " \\\n".join(f"X({name})" for name in names))
    (destination / "guest_call_list.h").write_text("#pragma once\n" + "\n".join(call_macros) + "\n",
                                                  encoding="utf-8")
    for name in ("guest_api.h", "guest_entry.cpp"):
        shutil.copyfile(PORTABLE / name, destination / name)
    shutil.copyfile(PORTABLE / "guest_runtime.h", destination / "ps2_runtime.h")
    (nested / "ee_scheduler.h").write_text('#pragma once\n#include "ps2_runtime.h"\n', encoding="utf-8")
    for file, macro, member in (("ps2_stubs", "VPN3_GUEST_STUB_LIST", "stub"),
                                ("ps2_syscalls", "VPN3_GUEST_SYSCALL_LIST", "call")):
        (destination / f"{file}.h").write_text(
            '#pragma once\n#include "ps2_runtime.h"\n'
            f'namespace {file} {{\n'
            '#define VPN3_FORWARD(name) inline void name(uint8_t *ram, R5900Context *ctx, PS2Runtime *runtime) '
            f'{{ vpn3GuestApi->{member}_##name(ram, ctx, runtime); }}\n'
            f'{macro}(VPN3_FORWARD)\n#undef VPN3_FORWARD\n}}\n', encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu-target", choices=("avx2", "sse41"), default="avx2")
    args = parser.parse_args()
    write_guest_headers(OUTPUT / "guest-include")
    print(build_host(args.cpu_target))
