from pathlib import Path
import re
import subprocess

from build_vpn3_tools import env, flags, msvc, source, work


job = work / "vpn3-prototype-run"
probe = job / "hidden-upstream-smoke"
output = probe / "optimized-ee"
output.mkdir(exist_ok=True)
paths = [Path(name) for name in re.findall(r'^#include "([^"]+)"$',
         (probe / "guest.cpp").read_text(encoding="utf-8"), re.M)]
if not paths or any(not path.is_file() for path in paths):
    raise RuntimeError("The cached guest source list is incomplete")

groups = [[]]
size = 0
for path in paths:
    length = path.stat().st_size
    if groups[-1] and size + length > 2_000_000:
        groups.append([])
        size = 0
    groups[-1].append(path)
    size += length

print(f"Optimizing {len(paths)} EE functions in {len(groups)} compiler batches", flush=True)
include_dirs = (job / "output", source / "ps2xRuntime/include", source / "ps2xRuntime/src/lib/Kernel",
                source / "ps2xIOP/include")
newest_header = max(
    header.stat().st_mtime
    for directory in include_dirs
    for header in directory.rglob("*.h")
)
objects = []
for index, group in enumerate(groups):
    unit = output / f"ee-{index:02}.cpp"
    compiled = unit.with_suffix(".obj")
    body = "".join(f'#include "{path.as_posix()}"\n' for path in group)
    if unit.is_file() and compiled.is_file() and unit.read_text(encoding="utf-8") == body:
        newest_source = max(newest_header, unit.stat().st_mtime, *(path.stat().st_mtime for path in group))
        if compiled.stat().st_mtime >= newest_source:
            objects.append(str(compiled.relative_to(probe)))
            continue
    unit.write_text(body, encoding="utf-8")
    with unit.with_suffix(".log").open("wb") as log:
        subprocess.run([str(msvc / "bin/Hostx64/x64/cl.exe"), "/nologo", "/std:c++20", "/utf-8",
                        "/EHsc", "/O1", "/Ob2", "/MD", "/bigobj", "/arch:AVX2",
                        *(f"/I{directory}" for directory in include_dirs), "/c", unit.name, f"/Fo{compiled.name}"],
                       cwd=output, env=env, creationflags=flags, stdin=subprocess.DEVNULL,
                       stdout=log, stderr=subprocess.STDOUT, check=True, timeout=300)
    objects.append(str(compiled.relative_to(probe)))
    print(f"Compiled optimized EE batch {index + 1}/{len(groups)}", flush=True)

(output / "objects.txt").write_text("\n".join(objects) + "\n", encoding="utf-8")
