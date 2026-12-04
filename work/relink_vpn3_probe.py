import argparse
from pathlib import Path
import re
import sys
import subprocess

from build_vpn3_tools import build, env, flags, msvc, source, tools, work

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'outputs/vpn3-prototype'))
from windows_cpu_sets import select_performance_cores

parser = argparse.ArgumentParser()
parser.add_argument("name")
parser.add_argument("--seconds", type=int, default=38)
parser.add_argument("--reuse", action="store_true")
parser.add_argument("--build-only", action="store_true")
parser.add_argument("--generate-extra", action="store_true", help="Write the supplemental source without compiling")
parser.add_argument("--extra-entry", type=lambda address: int(address, 16), action="append", default=[])
parser.add_argument("--overlay-revision", action="store_true")
parser.add_argument("--diagnose-exception", action="store_true")
parser.add_argument("--vu-revision", action="store_true")
parser.add_argument("--vu-game-revision", action="store_true")
parser.add_argument("--vblank-wait", action="store_true")
parser.add_argument("--idle-timer", action="store_true")
parser.add_argument("--empty-queue-vblank", action="store_true")
parser.add_argument("--poll-interval", type=int, default=0)
parser.add_argument("--reuse-extra")
parser.add_argument("--optimized-ee", action="store_true")
parser.add_argument("--optimized-overlay", action="store_true")
parser.add_argument("--ltcg-overlay", action="store_true")
parser.add_argument("--fast-cores", action="store_true")
parser.add_argument("--late-extra", action="store_true")
parser.add_argument("--rebuild-entry", type=lambda address: int(address, 16), action="append", default=[])
parser.add_argument("--kzvu", action="store_true")
parser.add_argument("--kzgs", action="store_true")
parser.add_argument("--boss-overlays", action="store_true")
args = parser.parse_args()


job = work / "vpn3-prototype-run"
scratch = job / "hidden-upstream-smoke"
with (scratch / f"{args.name}-build.log").open("wb") as log:
    if not args.reuse:
        if not args.generate_extra:
            subprocess.run(["cmake", "--build", str(build), "--parallel", "1", "--target", "ps2_runtime"],
                           env=env, creationflags=flags, stdin=subprocess.DEVNULL,
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=480)
        libs = (build / "ps2xRuntime/ps2_runtime.lib", build / "ps2xIOP/ps2_iop.lib",
                tools / "deps/raylib-build/raylib/raylib.lib")
        if args.kzvu:
            libs += (tools / "deps/kzvu-vpn3-build/kzvu.lib", "pathcch.lib")
        if args.kzgs:
            deps = tools / "deps/kzgs-deps/deps/lib"
            libs += (tools / "deps/kzgs-vpn3-build/kzgs.lib",
                     *(deps / f"{name}.lib" for name in
                       ("zstd", "libpng16", "libwebp", "jpeg", "dxcompiler", "DirectX-Guids")),
                     "d3d11.lib", "d3d12.lib", "dxgi.lib", "d3dcompiler.lib", "dxguid.lib", "pathcch.lib",
                     "shlwapi.lib", "dwmapi.lib", "PowrProf.lib", "OneCore.lib", "comsuppw.lib", "delayimp.lib")
        objects = ["guest.obj", "table.obj", "options.obj", "main.obj"]
        if args.optimized_ee and not args.generate_extra:
            optimized = (scratch / 'optimized-ee/objects.txt').read_text(encoding='utf-8').splitlines()
            if not optimized or any(not (scratch / item).is_file() for item in optimized):
                raise ValueError('The optimized EE object set is incomplete')
            objects = [*optimized, *objects[1:]]
        if args.vu_game_revision or ((scratch / "game.obj").is_file() and (scratch / "game-active").is_file()):
            objects.append("game.obj")
        if args.extra_entry or args.rebuild_entry or args.vblank_wait:
            generated = scratch / 'vu-recompiled/main' if args.vu_revision else job / 'output'
            registered = (generated / 'register_functions.cpp').read_text(encoding='utf-8')
            names = []
            patched_sources = []
            entries = list(dict.fromkeys([*args.extra_entry, *args.rebuild_entry,
                                          *([0x1A3840] if args.vblank_wait else [])]))
            built_names = set()
            if args.optimized_ee:
                # Newer translations may already include some of the supplemental entries.
                base_guest = (scratch / "guest.cpp").read_text(encoding="utf-8")
                built_names = set(re.findall(r'^#include "[^"]*/([^"/]+)\.cpp"$', base_guest, re.M))
            for entry in entries:
                function = next(generated.glob(f'*_0x{entry:x}.cpp'))
                if (function.stem in built_names and entry not in args.rebuild_entry
                        and not (args.vblank_wait and entry == 0x1A3840)):
                    continue
                names.append(function.stem)
                if args.vblank_wait and entry == 0x1A3840:
                    code = function.read_text(encoding='utf-8')
                    original = '''            ctx->pc = 0x1A38DCu;
            if (runtime->eeCheckpointDue()) {
                return;
            }
            goto label_1a38dc;'''
                    if code.count(original) != 1:
                        raise ValueError('The VBlank polling back edge was not found')
                    replacement = '''            ctx->pc = 0x1A38DCu;
            static const bool parkUntilVBlank = std::getenv("VPN3_IDLE_VBLANK") != nullptr;
            if (parkUntilVBlank)
                runtime->eeWaitVSyncTicks(1u, ctx->pc);
            if (runtime->eeCheckpointDue())
                return;
            goto label_1a38dc;'''
                    code = code.replace(original, replacement)
                    if args.empty_queue_vblank:
                        marker = "label_1a38a4:\n"
                        if code.count(marker) != 1:
                            raise ValueError("The render-queue polling loop was not found")
                        code = code.replace(marker, marker + '''    static const bool parkEmptyQueue = std::getenv("VPN3_PARK_EMPTY_QUEUE") != nullptr;
    if (parkEmptyQueue && READ16(0x441780u) == READ16(0x441782u))
        goto label_1a38d4;
''')
                        snapshot = "    // 0x1a38d4:"
                        if code.count(snapshot) != 1:
                            raise ValueError("The VBlank counter snapshot was not found")
                        code = code.replace(snapshot, "label_1a38d4:\n" + snapshot)
                    if args.idle_timer:
                        poll = """            ctx->pc = 0x1A38A4u;
            if (runtime->eeCheckpointDue()) {
                return;
            }
            goto label_1a38a4;"""
                        idle_poll = """            ctx->pc = 0x1A38A4u;
            const uint32_t previous = READ16(ADD32(GPR_U32(ctx, 28), 0xFFFF8D08u));
            const uint32_t elapsed = (GPR_U32(ctx, 3) - previous) & 0xFFFFu;
            const bool queueEmpty = READ16(0x441780u) == READ16(0x441782u);
            constexpr uint32_t pendingInterval = VPN3_PENDING_INTERVAL;
            const uint32_t remaining = elapsed < 9088u ? 9088u - elapsed : 0u;
            const uint32_t waitTicks = queueEmpty ? remaining : std::min(pendingInterval, remaining);
            if (waitTicks != 0u ?
                runtime->eeScheduler().checkpointIdleTimer(1u, waitTicks) :
                runtime->eeCheckpointDue()) {
                return;
            }
            goto label_1a38a4;"""
                        if code.count(poll) != 1:
                            raise ValueError("The timer polling loop was not found")
                        idle_poll = idle_poll.replace("VPN3_PENDING_INTERVAL", str(args.poll_interval))
                        code = '#include "runtime/ee_scheduler.h"\n' + code.replace(poll, idle_poll)
                    revised = function.stem + '_vblankWait'
                    patched_sources.append((function.stem, revised,
                        '#include <cstdlib>\n' + code.replace(function.stem, revised)))
                elif entry in args.rebuild_entry:
                    revised = function.stem + '_updated'
                    code = function.read_text(encoding="utf-8")
                    if entry == 0x194920:
                        original = '''    ctx->pc = 0x194df4u;
    ctx->fcr31 = (FPU_C_OLE_S(ctx->f[1], ctx->f[0])) ? (ctx->fcr31 | 0x800000) : (ctx->fcr31 & ~0x800000);'''
                        # The final look direction can settle a few float steps below the cut's
                        # threshold. Allow up to 64 float steps only once the path is done
                        # and the stage script has requested the camera to complete the cut.
                        replacement = '''    ctx->pc = 0x194df4u;
    {
        const uint32_t camera = GPR_U32(ctx, 18);
        bool stillTurning = FPU_C_OLE_S(ctx->f[1], ctx->f[0]);
        if (stillTurning && READ8(ADD32(camera, 0xC3u)) == 1u && READ8(ADD32(camera, 0xC6u)) != 0u &&
            !FPU_C_OLE_S(ctx->f[1], std::bit_cast<float>(0x3F7FFF18u))) {
            stillTurning = false;
            std::fprintf(stderr, "[VPN3 CAMERA] final heading within tolerance (%.9f)\\n", ctx->f[1]);
        }
        ctx->fcr31 = stillTurning ? (ctx->fcr31 | 0x800000) : (ctx->fcr31 & ~0x800000);
    }'''
                        if code.count(original) != 1:
                            raise ValueError('The VPN3 camera completion comparison was not found')
                        code = '#include <bit>\n#include <cstdio>\n' + code.replace(original, replacement)
                    if entry == 0x1B53B0:
                        original = '''    ctx->pc = 0x1b5444u;
    ctx->fcr31 = (FPU_C_OLE_S(ctx->f[0], ctx->f[1])) ? (ctx->fcr31 | 0x800000) : (ctx->fcr31 & ~0x800000);'''
                        replacement = '''    ctx->pc = 0x1b5444u;
    {
        // Broaden the horizontal background extent to match nlPerspective. The
        // following vertical check still uses the original extent in $f1.
        static const float widthScale = vpn3::selectedAspect() / vpn3::arcadeAspect;
        const float horizontalLimit = FPU_MUL_S(ctx->f[1], widthScale);
        ctx->fcr31 = (FPU_C_OLE_S(ctx->f[0], horizontalLimit)) ? (ctx->fcr31 | 0x800000) : (ctx->fcr31 & ~0x800000);
    }'''
                        if code.count(original) != 1:
                            raise ValueError('The VPN3 horizontal background culling comparison was not found')
                        code = '#include "runtime/vpn3_aspect.h"\n' + code.replace(original, replacement)
                    patched_sources.append((function.stem, revised, code.replace(function.stem, revised)))
            groups = {name: re.findall(rf'^\s*(g_ps2RecompiledFunctionTable\[\d+\] = {name};)', registered, re.M)
                      for name in names}
            for name, revised, _ in patched_sources:
                groups[name] = [line.replace(name, revised) for line in groups[name]]
            extra = scratch / f'{args.name}-extra.cpp'
            patched_names = {name for name, _, _ in patched_sources}
            extra.write_text(''.join(f'#include "{(generated / (name + ".cpp")).as_posix()}"\n'
                                     for name in names if name not in patched_names)
                             + '\n'.join(code for _, _, code in patched_sources)
                             + 'extern PS2Runtime::RecompiledFunction g_ps2RecompiledFunctionTable[];\n'
                             + 'namespace { struct RegisterExtra { RegisterExtra() {\n'
                             + '\n'.join(line for lines in groups.values() for line in lines)
                             + '\n} } registerExtra; }\n', encoding='utf-8')
            if args.generate_extra:
                raise SystemExit(0)
            includes = (generated, source / 'ps2xRuntime/include', source / 'ps2xRuntime/src/lib/Kernel',
                        source / 'ps2xIOP/include')
            if args.reuse_extra:
                previous = scratch / f'{args.reuse_extra}-extra.cpp'
                if (previous.read_text(encoding='utf-8') != extra.read_text(encoding='utf-8') or
                        not previous.with_suffix('.obj').is_file()):
                    raise ValueError(f'The cached extra object for {args.reuse_extra} has different source')
                objects.append(previous.with_suffix('.obj').name)
            else:
                optimization = '/O1' if args.vblank_wait else '/Od'
                subprocess.run([str(msvc / 'bin/Hostx64/x64/cl.exe'), '/nologo', '/std:c++20', '/utf-8', '/EHsc',
                                optimization, '/MD', '/arch:AVX2', *(f'/I{path}' for path in includes), '/c', extra.name],
                               cwd=scratch, env=env, creationflags=flags, stdin=subprocess.DEVNULL,
                               stdout=log, stderr=subprocess.STDOUT, check=True, timeout=240)
                objects.append(extra.with_suffix('.obj').name)
            if args.late_extra:
                extra_object = objects.pop()
        if args.overlay_revision:
            objects.remove('table.obj')
            objects.extend(['revised-table.obj', 'overlay-extra.obj'])
        if args.vu_revision:
            objects.remove('revised-table.obj')
            objects.extend(['vu-fixed-table.obj', 'vu-fixed-main.obj'])
        if args.vu_game_revision:
            objects.remove('game.obj')
            objects.append('vu-fixed-game.obj')
        if args.optimized_overlay or args.ltcg_overlay:
            directory = 'optimized-overlay-ltcg' if args.ltcg_overlay else 'optimized-overlay'
            for component in ('main', 'game'):
                optimized = (scratch / directory / f'{component}.txt').read_text(encoding='utf-8').splitlines()
                if not optimized or any(not (scratch / item).is_file() for item in optimized):
                    raise ValueError(f'The optimized {component} object set is incomplete')
                objects.remove(f'vu-fixed-{component}.obj')
                objects.extend(optimized)
        if args.late_extra:
            objects.append(extra_object)
        if args.boss_overlays:
            # Keep the base table before the late overrides, including the timer-polling routine.
            table_index = objects.index('vu-fixed-table.obj')
            objects[table_index] = 'boss-overlays/boss-table.obj'
            objects.extend(['boss-overlays/vector-entries.obj',
                            *(f'boss-overlays/BS{chapter}MOD.obj' for chapter in range(2, 7))])
        map_flags = []
        if args.kzgs:
            map_flags.extend(f"/DELAYLOAD:{dll}.dll" for dll in
                             ("zstd", "libpng16", "libwebp", "jpeg62", "dxcompiler"))
        if args.diagnose_exception:
            subprocess.run([str(msvc / 'bin/Hostx64/x64/cl.exe'), '/nologo', '/std:c++20', '/EHsc', '/MD',
                            '/c', str(work / 'vpn3_exception_trace.cpp')],
                           cwd=scratch, env=env, creationflags=flags, stdin=subprocess.DEVNULL,
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=30)
            objects.append('vpn3_exception_trace.obj')
            map_flags.append(f'/MAP:{args.name}.map')
        subprocess.run([str(msvc / "bin/Hostx64/x64/link.exe"), "/NOLOGO", "/LTCG",
                        f"/OUT:{args.name}.exe", *map_flags, *objects, *map(str, libs), "opengl32.lib", "glu32.lib",
                        "winmm.lib", "user32.lib", "gdi32.lib", "shell32.lib", "ole32.lib",
                        "oleaut32.lib", "advapi32.lib"], cwd=scratch, env=env, creationflags=flags,
                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                       check=True, timeout=330)
if args.build_only:
    raise SystemExit(0)
settings = env | {"VPN3_IOPRP_PROBE": "1", "VPN3_HIDDEN_PROBE": "1",
                  "VPN3_DAEMON_IRX": str(job / "arcade-boot/DAEMON.IRX")}
settings.setdefault("PS2X_GS_ASYNC", "0")
with (scratch / f"{args.name}.log").open("wb") as log:
    with subprocess.Popen([str(scratch / f"{args.name}.exe"), str(job / "VPNGAME-VPN3.elf")],
                          cwd=scratch, env=settings, creationflags=flags, stdin=subprocess.DEVNULL,
                          stdout=log, stderr=subprocess.STDOUT) as child:
        if args.fast_cores:
            try:
                print(f"Selected {select_performance_cores(child.pid)} performance CPU sets", flush=True)
            except (AttributeError, OSError, ValueError) as error:
                print(f"Using Windows CPU placement: {error}", flush=True)
        try:
            print(f"Exited with {child.wait(timeout=args.seconds)}")
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            print(f"Stopped after {args.seconds} seconds")
