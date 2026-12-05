# Vampire Night Recomp on Linux

This is the native x86-64 Linux preview for Vampire Night Export. It uses hardware-accelerated OpenGL and the native microVU recompiler for VU1 by default. The settings launcher and pause menu share their controls and settings with the Windows build.

The engine matches the EGL configuration to the X11 window's visual and records both visual IDs in `game.log` to help diagnose startup problems on NVIDIA. This update also includes the Chapter 2 fix for scene corruption and stalls that could occur in the forest and during the boss fight. Use your existing profile with the new launcher. The first launch rebuilds the native engine from source.

## Requirements

- An x86-64 Linux PC with AVX2 and an X11 or XWayland desktop. WSL2 with WSLg can also provide the display.
- Python 3.12 or newer, GCC 13 or newer, CMake, Ninja, Git and the desktop development libraries below. The graphical launcher uses Python Tk. Sound Test uses PulseAudio, PipeWire with `pipewire-pulse`, or ALSA through `aplay`.
- Your own **VPN3 Export Ver.B dongle**, the **NM00003 arcade CD-ROM as a CHD v5**, and the matching **System 246 BIOS ROM**. The dongle can be `vnight.zip` containing `vpn3verb.ic002` and `vpn3verb_spr.ic002`, or a raw image such as `NM00003 VPN3, Ver.B.ps2`. Typical disc and BIOS filenames are `NM00003 VPN1 CD0 (CD-ROM).chd` and `r27v1602f.8g` or `r27v1602f.7d`. Extract the BIOS ROM first if it is in a ZIP.

On Ubuntu 24.04, install the build dependencies once.

```sh
sudo apt install build-essential cmake ninja-build git python3 python3-tk zlib1g-dev libgl-dev \
  libx11-dev libxrandr-dev libxinerama-dev libxcursor-dev libxi-dev libasound2-dev \
  pkg-config libegl1 libdbus-1-dev libpng-dev libjpeg-dev libwebp-dev libzstd-dev libpulse0
```

## First run

Extract the Linux source package so that the included `upstream/` folder is beside the launcher. Run this from the extracted folder.

```sh
./start-vampire-night-linux --settings
```

Select your arcade dump folder. Setup finds `vnight.zip` automatically and combines the two VPN3 parts during import. Expand **Show manual file selection** to browse for the ZIP or dongle image, disc and BIOS individually. The setup window tracks progress, shows the destination folder and opens Settings when setup completes.

You can also import from the command line.

```sh
./start-vampire-night-linux --dump-folder "/path/to/your/arcade-dump" --setup-only

./start-vampire-night-linux --setup-only \
  --dongle "/path/to/vnight.zip" \
  --disc "/path/to/Vampire Night.chd" \
  --bios "/path/to/r27v1602f.8g"
```

The first run builds the native tools, imports your dump, and compiles the game locally. Once the system packages are installed, those steps run offline. Use `--setup-only` to do them without opening the game.

## Play again

Run `./start-vampire-night-linux --settings` to open the launcher. **5** inserts a coin, **Enter** starts, **left click** shoots and **right click** reloads. **Esc** opens the pause menu. **F11** toggles fullscreen and **F12** saves a screenshot. Enable **Free Play** in Gameplay to start without credits.

- **Display** offers internal rendering presets for Original, 720p, 1080p and 4K, 4:3 and 16:9 presentation, FXAA, anisotropic filtering, CRT presets, VSync and the light-gun border.
- **Controls** offers remapping, adjustable crosshairs, custom PNGs and separate Player 2 settings. Select **Single Player (Player 2 Off)** for one player, or **Mouse + Controller** for a mouse on Player 1 and a controller on Player 2.
- **Two Light Guns (Raw Input)** uses separate absolute-position pointer devices reported by XInput2. Pull each trigger when the game prompts you. Dual-device availability depends on the light-gun driver and the X11 or XWayland session.
- **Practice** starts a chapter, route or boss. **Ranking** shows the arcade records and separate practice records. **Sound Test** plays music, voices and effects from the imported dump.
- The **Audio** mixer provides master, music, voice and effects controls. The pause menu lets you adjust the mixer and display options during play.

For a cabinet, enable **Start Direct Play in fullscreen** in Display and use `./start-vampire-night-linux --direct-play` as the launch command. Direct Play uses the profile's saved settings. To start a particular practice fight from the command line, use `./start-vampire-night-linux --chapter 2 --practice-entry boss`.

The default profile is `${XDG_DATA_HOME:-$HOME/.local/share}/vampire-night-recomp`. Use `--profile "/path/to/profile"` to choose another folder. The graphical setup writes `setup.log`. Import details are saved to `setup-logs/`. The launcher omits the working directory and masks local account names and paths in `game.log`. Keep your local profile private because it contains files derived from your dump.

## Renderers and upgrades

When using Mesa with GPU acceleration in WSL2, add `GALLIUM_DRIVER=d3d12` before the command to select the WSL GPU driver. Use `--renderer software` for original-resolution software rendering, or `--vu1 interpreter` to select the VU1 interpreter for comparison.

On the WSL2 D3D12 driver, OpenGL uses separate shader warm-up lists for Original and higher resolutions and releases inactive shader programs as scenes change. The native VU1 recompiler uses a smaller cache for indirect jumps. The engine also includes fixes for the texture-cache slowdown in Chapter 2 and the stalled VU1 transfer in Chapter 5. The first launch after this update builds the current native engine in your existing profile and reuses the imported game files.
