import os
from pathlib import Path
import shutil
import subprocess
import sys

work = Path(os.environ.get("VPN3_BUILD_WORKSPACE", Path(__file__).resolve().parent)).resolve()
tools = Path(os.environ.get("VPN3_BUILD_TOOLCHAIN", work)).resolve()
source = tools / "ps2recomp-upstream"
build = tools / "ps2recomp-vpn3-build"
compiler = shutil.which("cl.exe") if os.environ.get("VSCMD_ARG_TGT_ARCH") == "x64" else None
msvc = (Path(compiler).parents[3] if compiler else
        Path(r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC\14.44.35207"))
sdk = Path(r"C:\Program Files (x86)\Windows Kits\10")
sdk_version = "10.0.26100.0"
windows = os.name == "nt"
exe = ".exe" if windows else ""
recompiler = build / "ps2xRecomp" / f"ps2_recomp{exe}"
flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if windows else 0
env = os.environ.copy()

def set_paths(key, paths):
    env[key] = os.pathsep.join(map(str, paths))

if windows and not compiler and not os.environ.get("VPN3_PORTABLE_BUILD"):
    set_paths("PATH", [msvc / "bin/Hostx64/x64", sdk / "bin" / sdk_version / "x64", env["PATH"]])
    set_paths("INCLUDE", [msvc / "include", *(sdk / "Include" / sdk_version / name
                                             for name in ("ucrt", "shared", "um", "winrt", "cppwinrt"))])
    set_paths("LIB", [msvc / "lib/x64", sdk / "Lib" / sdk_version / "ucrt/x64",
                      sdk / "Lib" / sdk_version / "um/x64"])
env.update(CMAKE_BUILD_PARALLEL_LEVEL="1", GIT_CONFIG_COUNT="1",
           GIT_CONFIG_KEY_0="core.longpaths", GIT_CONFIG_VALUE_0="true")

def run(command, log):
    print(subprocess.list2cmdline(command), file=log, flush=True)
    subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT,
                   creationflags=flags, check=True)

if __name__ == "__main__":
    targets = sys.argv[1:] or ["ps2_analyzer", "ps2_recomp"]
    with (work / ("build-" + targets[0] + ".log")).open("w", encoding="utf-8") as log:
        dependency = work / "deps" / "toml11"
        dependency.parent.mkdir(exist_ok=True)
        if not (dependency / "CMakeLists.txt").is_file():
            run(["git", "clone", "--depth", "1", "--branch", "v4.4.0",
                 "https://github.com/ToruNiina/toml11.git", str(dependency)], log)
        run(["cmake", "-S", str(source), "-B", str(build), "-G", "Ninja",
             "-DCMAKE_BUILD_TYPE=Release", "-DPS2X_BUILD_RUNTIME=ON",
             "-DPS2X_ENABLE_DEBUG_UI=OFF", "-DPS2X_ENABLE_FFMPEG=OFF",
             "-DPS2X_ENABLE_AGRESSIVE_LOGS=OFF", "-DPS2X_BUILD_TEST=OFF",
             "-DPS2X_BUILD_STUDIO=OFF", "-DBUILD_TESTING=OFF",
             f"-DFETCHCONTENT_BASE_DIR={work / 'deps'}",
             f"-DFETCHCONTENT_SOURCE_DIR_TOML11={dependency}"], log)
        run(["cmake", "--build", str(build), "--parallel", "1", "--target", *targets], log)
