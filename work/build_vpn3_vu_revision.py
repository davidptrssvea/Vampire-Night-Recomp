import argparse
from pathlib import Path
import re
import subprocess

from build_vpn3_tools import env, flags, msvc, source, work

parser = argparse.ArgumentParser()
parser.add_argument("--title-dir", type=Path)
parser.add_argument("--generated-dir", type=Path)
parser.add_argument("--source-only", action="store_true")
args = parser.parse_args()

job = work / "vpn3-prototype-run"
scratch = job / "hidden-upstream-smoke"
revision = scratch / "vu-recompiled"
generated = args.generated_dir or revision / "main"
table = (scratch / "revised-table.cpp").read_text(encoding="utf-8")
functions = set(re.findall(r"g_ps2RecompiledFunctionTable\[\d+\] = (\w+); //", table))
sources = []
renamed = {}
for name in sorted(functions):
    corrected = generated / f"{name}.cpp"
    if not corrected.is_file():
        continue
    code = corrected.read_text(encoding="utf-8")
    if "PS2_VU0_DATA_BASE" not in code:
        continue
    replacement = f"{name}_vuFixed"
    renamed[name] = replacement
    sources.append(re.sub(rf"\b{name}\b", replacement, code))
if not renamed:
    raise RuntimeError("The recompiled functions contain no local VU0 transfers")
declarations = "".join(f"void {name}(uint8_t *, R5900Context *, PS2Runtime *);\n" for name in renamed.values())
table = re.sub(r"( = )(\w+)(; //)", lambda match: match[1] + renamed.get(match[2], match[2]) + match[3], table)
table = table.replace("namespace {\nstruct GeneratedFunctionTableInitializer", declarations +
                      "\nnamespace {\nstruct GeneratedFunctionTableInitializer", 1)
(scratch / "vu-fixed-table.cpp").write_text(table, encoding="utf-8")
(scratch / "vu-fixed-main.cpp").write_text("".join(sources), encoding="utf-8")

title = args.title_dir or work / "vpn3-repro-verified/title-generated"
game = (title / "ps2_recompiled_functions.cpp").read_text(encoding="utf-8")
for header in ("ps2_recompiled_functions.h", "ps2_recompiled_stubs.h"):
    game = game.replace(f"<{header}>", f'"{(title / header).as_posix()}"')
game, marked = re.subn(r"(void Title_Init__Fv_0x7ce580\([^\n]+\{\n)",
                      r'\1    std::fprintf(stderr, "[VPN3] native Title_Init entered\\n");\n', game)
if marked != 1:
    raise RuntimeError("Title function entry was not found")
(scratch / "vu-fixed-game.cpp").write_text("#include <cstdio>\n" + game, encoding="utf-8")
print(f"Updating {len(renamed)} native functions and GAMEMOD", flush=True)
if args.source_only:
    raise SystemExit(0)

includes = (generated, source / 'ps2xRuntime/include', source / 'ps2xRuntime/src/lib/Kernel',
            source / 'ps2xIOP/include')
with (scratch / "vu-fixed-build.log").open("wb") as log:
    subprocess.run([str(msvc / 'bin/Hostx64/x64/cl.exe'), '/nologo', '/std:c++20', '/utf-8', '/EHsc',
                    '/Od', '/MD', '/arch:AVX2', '/bigobj', *(f'/I{path}' for path in includes),
                    '/c', 'vu-fixed-table.cpp', 'vu-fixed-main.cpp', 'vu-fixed-game.cpp'],
                   cwd=scratch, env=env, creationflags=flags, stdin=subprocess.DEVNULL,
                   stdout=log, stderr=subprocess.STDOUT, check=True, timeout=360)
