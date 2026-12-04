import argparse
import re
import subprocess

from build_vpn3_tools import env, flags, msvc, source, work


parser = argparse.ArgumentParser()
parser.add_argument("--ltcg", action="store_true", help="Optimize the sampled hot functions across link units")
args = parser.parse_args()
probe = work / "vpn3-prototype-run/hidden-upstream-smoke"
standard = probe / "optimized-overlay"
output = probe / ("optimized-overlay-ltcg" if args.ltcg else standard.name)
output.mkdir(exist_ok=True)
include_dirs = (probe / "vu-recompiled/main", source / "ps2xRuntime/include",
                source / "ps2xRuntime/src/lib/Kernel", source / "ps2xIOP/include")
objects = {}
for component in ("main", "game"):
    original = probe / f"vu-fixed-{component}.cpp"
    code = original.read_text(encoding="utf-8")
    units = re.split(r"(?=^// Function: )", code, flags=re.M)
    if len(units) < 2:
        raise ValueError(f"Generated source {original.name} has no function boundaries")
    preamble, *functions = units
    batches = [[]]
    size = 0
    for function in functions:
        if batches[-1] and size + len(function) > 2_000_000:
            batches.append([])
            size = 0
        batches[-1].append(function)
        size += len(function)
    objects[component] = []
    for index, batch in enumerate(batches):
        unit = output / f"{component}-{index:02}.cpp"
        compiled = unit.with_suffix(".obj")
        if args.ltcg and component == "game" and index not in (2, 13):
            reference = standard / compiled.name
            if not reference.is_file():
                raise ValueError(f"Missing existing optimized object {reference.name}")
            objects[component].append(str(reference.relative_to(probe)))
            continue
        body = preamble + "".join(batch)
        if not (unit.is_file() and compiled.is_file() and unit.read_text(encoding="utf-8") == body
                and compiled.stat().st_mtime >= unit.stat().st_mtime):
            unit.write_text(body, encoding="utf-8")
            with unit.with_suffix(".log").open("wb") as log:
                optimization = ["/O2", "/GL", "/Oi"] if args.ltcg else ["/O1"]
                subprocess.run([str(msvc / "bin/Hostx64/x64/cl.exe"), "/nologo", "/std:c++20", "/utf-8",
                                "/EHsc", *optimization, "/Ob2", "/MD", "/bigobj", "/arch:AVX2",
                                *(f"/I{directory}" for directory in include_dirs), "/c", unit.name,
                                f"/Fo{compiled.name}"], cwd=output, env=env, creationflags=flags,
                               stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                               check=True, timeout=300)
        objects[component].append(str(compiled.relative_to(probe)))
        print(f"Compiled {component} {index + 1}/{len(batches)}", flush=True)
    (output / f"{component}.txt").write_text("\n".join(objects[component]) + "\n", encoding="utf-8")
