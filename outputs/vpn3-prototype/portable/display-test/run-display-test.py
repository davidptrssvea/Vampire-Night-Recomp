"""Run the Windows display test against a user's installed game and separate save data."""

import argparse
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installation", type=Path)
    parser.add_argument("mode", choices=("isolated", "original"))
    parser.add_argument("report", type=Path)
    parser.add_argument("--hidden-test-frames", type=int, default=0, help=argparse.SUPPRESS)
    parser.add_argument("--hidden-test-resize", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--resolution", choices=("original", "720p", "1080p", "4k"), default="original")
    args = parser.parse_args()
    args.report.mkdir(parents=True, exist_ok=True)

    data = args.installation.resolve() / ".vpn3"
    name = json.loads((data / "game.json").read_text(encoding="utf-8"))["directory"]
    if not re.fullmatch(r"game-[A-Za-z0-9_-]+", name):
        raise ValueError("The selected installation has an invalid game folder entry.")
    game = data / name / "work/vpn3-prototype-run"
    run_directory = game / "hidden-upstream-smoke"
    guest = game / "VPNGAME-VPN3.elf"
    daemon = game / "arcade-boot/DAEMON.IRX"
    installed = data / "launcher"
    resources = installed / "tools/deps/pcsx2-646df006a4/bin/resources"
    dlls = installed / "tools/deps/kzgs-deps/deps/bin"
    engine = Path(__file__).with_name("vpn3-display-test-host.exe")
    launcher = installed / "outputs/Starta-Vampire-Night-snabbare.pyw"
    for path in (engine, launcher, guest, daemon, run_directory / "vpn3-guest.dll", resources / "shaders/dx11/tfx.fx"):
        if not path.is_file():
            raise FileNotFoundError(f"Missing {path.name}. Select a working Windows Recomp installation.")

    helpers = runpy.run_path(str(launcher))
    settings = helpers["load_settings"](args.report / "settings.json", args.report / "pause.ini")
    settings.update(resolution=args.resolution, free_play=True, player_mode=3)
    cache = args.report / "shader-cache"
    cache.mkdir(exist_ok=True)
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("VPN3_", "PS2X_", "KZGS_"))}
    environment.update(helpers["game_settings_environment"](settings, False))
    environment.update(
        VPN3_PLAY="1", VPN3_IOPRP_PROBE="1", VPN3_DAEMON_IRX=str(daemon), VPN3_IDLE_VBLANK="1",
        VPN3_SCREENSHOT_DIR=str(args.report / "Screenshots"), VPN3_ARCADE_SRAM=str(args.report / "arcade-sram.bin"),
        PS2X_GS_ASYNC="1", PS2X_GS_THREADS="2", PS2X_VU1_KZVU="1", PS2X_VU1_XGKICK_TIMING="1",
        PS2X_KZGS="1", PS2X_KZGS_RESOURCES=str(resources), PS2X_KZGS_CACHE=str(cache),
        PS2X_IOP_THREAD="1", PS2X_VIF1_THREAD="1", PS2X_VIF1_SHARE_VU_RAM="1",
        KZGS_WINDOWS_PRESENT_TARGET=args.mode, PATH=str(dlls) + os.pathsep + environment.get("PATH", ""),
    )
    if args.hidden_test_frames > 0:
        environment.update(
            VPN3_HIDDEN_PROBE="1", VPN3_TEST_PRESENT_SIZE="1", VPN3_NO_CAPTURE="1",
            VPN3_TEST_HOST_AUDIO="1", VPN3_STOP_TICK=str(args.hidden_test_frames),
            VPN3_RESOLUTION_CAPTURE_TICK=str(args.hidden_test_frames - 120), VPN3_CAPTURE_DIR=str(args.report),
            PS2X_PERF_LOG="1",
        )
        if args.hidden_test_resize:
            environment.update(VPN3_TEST_PAUSE_TICK="920", VPN3_TEST_PAUSE_RESOLUTION="3")
        if args.resolution == "4k":
            environment.update(VPN3_SMOKE_PLAY="1", VPN3_SMOKE_START_DELAY="100", VPN3_SMOKE_SKIP_INTRO="1",
                               VPN3_SMOKE_SHOT_INTERVAL="16", VPN3_TRACE_STAGE="1")

    private_paths = (args.installation.resolve(), args.report.resolve(), Path.home())
    redactions = re.compile("|".join(re.escape(str(path)) for path in private_paths), re.IGNORECASE)
    with (args.report / "display-test.log").open("w", encoding="utf-8", buffering=1) as log:
        print(f"Vampire Night Recomp Windows Display Test R1 | {args.mode} | {args.resolution}", file=log)
        with subprocess.Popen(
            [engine, guest], cwd=run_directory, env=environment,
            creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        ) as child:
            for line in child.stdout:
                if "SYSTEM: Working Directory:" not in line:
                    log.write(redactions.sub("<local path>", line))
            status = child.wait()
        print(f"Game exit status: {status}", file=log)
    return status


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as error:
        # pythonw has no console. The launcher shows this file on a startup failure.
        if len(sys.argv) > 3:
            (Path(sys.argv[3]) / "display-test.log").write_text(f"Display test could not start. {error}\n", encoding="utf-8")
        sys.exit(1)
