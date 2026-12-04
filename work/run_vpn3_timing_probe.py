import argparse
import os
import subprocess
import sys

from build_vpn3_tools import flags, work


parser = argparse.ArgumentParser()
parser.add_argument("name")
parser.add_argument("--seconds", type=int, default=360)
parser.add_argument("--reuse", action="store_true")
parser.add_argument("--build-only", action="store_true")
parser.add_argument("--gpu", action="store_true")
parser.add_argument("--microvu", action="store_true")
parser.add_argument("--no-xgkick-timing", action="store_true")
parser.add_argument("--capture", type=int)
parser.add_argument("--no-capture", action="store_true")
parser.add_argument("--stop-at-tick", type=int)
parser.add_argument("--wait", action="store_true")
parser.add_argument("--idle-timer", action="store_true")
parser.add_argument("--empty-queue-vblank", action="store_true")
parser.add_argument("--skip-empty-queue-timer", action="store_true")
parser.add_argument("--poll-interval", type=int, default=0)
parser.add_argument("--gs-threads", type=int, default=2)
parser.add_argument("--ee-estimate-scale", type=int)
parser.add_argument("--ee-wall-clock", action="store_true")
parser.add_argument("--combat-wall-clock", action="store_true")
parser.add_argument("--optimized-overlay", action="store_true")
parser.add_argument("--ltcg-overlay", action="store_true")
parser.add_argument("--fast-cores", action="store_true")
parser.add_argument("--extra-cache")
parser.add_argument("--boss-overlays", action="store_true")
parser.add_argument("--watch-intro", action="store_true")
parser.add_argument("--rebuild-entry", action="append", default=[])
args = parser.parse_args()

settings = dict(os.environ)
settings.update(
    PS2X_PERF_LOG="1", PS2X_GS_THREADS=str(args.gs_threads), PS2X_GS_ASYNC="1",
    VPN3_SMOKE_PLAY="1", VPN3_SMOKE_START_DELAY="100", VPN3_TRACE_STAGE="1",
    VPN3_TRACE_EXCEPTION="1", VPN3_SMOKE_SHOT_INTERVAL="16",
    VPN3_SMOKE_COMBAT="1", VPN3_IDLE_VBLANK="1",
)
if not args.watch_intro:
    settings["VPN3_SMOKE_SKIP_INTRO"] = "1"
if args.microvu:
    settings["PS2X_VU1_KZVU"] = "1"
    if not args.no_xgkick_timing:
        settings["PS2X_VU1_XGKICK_TIMING"] = "1"
if args.gpu:
    settings["PS2X_KZGS"] = "1"
    settings["PS2X_KZGS_RESOURCES"] = str(work / "deps/pcsx2-646df006a4/bin/resources")
if args.capture:
    capture = work / "vpn3-prototype-run/hidden-upstream-smoke" / f"{args.name}-frames"
    capture.mkdir(exist_ok=True)
    settings.update(VPN3_CAPTURE_DIR=str(capture), VPN3_CAPTURE_INTERVAL=str(args.capture))
if args.no_capture:
    settings["VPN3_NO_CAPTURE"] = "1"
if args.stop_at_tick:
    settings["VPN3_STOP_TICK"] = str(args.stop_at_tick)
if args.ee_estimate_scale:
    settings["PS2X_EE_ESTIMATE_SCALE"] = str(args.ee_estimate_scale)
if args.ee_wall_clock:
    settings["PS2X_EE_WALL_CLOCK"] = "1"
if args.combat_wall_clock:
    settings["VPN3_WALL_CLOCK_IN_COMBAT"] = "1"
if args.skip_empty_queue_timer:
    settings["VPN3_PARK_EMPTY_QUEUE"] = "1"

options = []
if args.reuse:
    options.append("--reuse")
if args.build_only:
    options.append("--build-only")
if args.optimized_overlay:
    options.append("--optimized-overlay")
if args.ltcg_overlay:
    options.append("--ltcg-overlay")
if args.fast_cores:
    options.append("--fast-cores")
if args.boss_overlays:
    options.append("--boss-overlays")
if args.gpu:
    options.extend(("--kzgs", "--kzvu"))
elif args.microvu:
    options.append("--kzvu")
if args.wait or args.idle_timer or args.empty_queue_vblank:
    options.append("--vblank-wait")
    if args.empty_queue_vblank:
        options.append("--empty-queue-vblank")
    if args.idle_timer:
        options.extend(("--idle-timer", "--poll-interval", str(args.poll_interval)))
else:
    options.extend(("--reuse-extra", "motion-fixed"))
if args.extra_cache:
    options.extend(("--reuse-extra", args.extra_cache))
for entry in (work / "vpn3-expanded-entries.txt").read_text().splitlines():
    options.extend(("--extra-entry", entry))
for entry in args.rebuild_entry:
    options.extend(("--rebuild-entry", entry))
command = [sys.executable, "-B", str(work / "relink_vpn3_probe.py"), args.name, *options,
           "--vu-revision", "--vu-game-revision", "--overlay-revision", "--diagnose-exception",
           "--optimized-ee", "--late-extra", "--rebuild-entry", "1a7000", "--seconds", str(args.seconds)]
subprocess.run(command, env=settings, creationflags=flags, stdin=subprocess.DEVNULL, check=True)
