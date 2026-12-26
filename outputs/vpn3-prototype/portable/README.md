# Vampire Night Recomp

An unofficial Windows recompilation of the Namco System 246 arcade version of **Vampire Night**, using the **VPN3 Ver.B Export** build.

[Windows downloads](https://github.com/davidptrssvea/Vampire-Night-Recomp/releases) · [Building from source](BUILDING.md)

## What you need

Windows 10 or 11 x64, an AVX2-capable CPU, a Direct3D 11 graphics device, and a few gigabytes of free space. Supply these three files from your own arcade dump.

| Setup field | Required file | Example |
| --- | --- | --- |
| **VPN3 dongle** | Vampire Night **VPN3 Ver.B Export** dongle image (`.ps2` or `.bin`), or the split dongle in `vnight.zip` | `NM00003 VPN3, Ver.B.ps2` or `vnight.zip` |
| **Arcade disc** | Vampire Night **NM00003 arcade CD-ROM** in CHD v5 format (`.chd`) | `NM00003 VPN1 CD0 (CD-ROM).chd` |
| **System 246 BIOS** | An unpacked System 246 BIOS ROM (`.7d`, `.8g`, `.bin` or `.rom`) | `r27v1602f.7d` or `r27v1602f.8g` |

File names can vary. The **VPN1** label on the arcade disc is expected with the **VPN3** dongle. If the BIOS comes in a ZIP, extract the ROM first. The installer contains the toolchain. You supply the dongle, disc and BIOS.

The installer reads `vnight.zip` directly and combines `vpn3verb.ic002` with `vpn3verb_spr.ic002` during import.

## Install and play

1. Download and run **Vampire-Night-Recomp-Windows.exe**.
2. Select **Choose Dump Folder**. Setup searches subfolders too. Expand **Manual file selection** to inspect or choose any file individually.
3. Choose an **Install location** and click **Set Up Game**. This first offline build takes a few minutes. The progress bar shows the current step and an estimated time remaining.
4. Open **Vampire Night Recomp.exe** for settings or **Vampire Night Recomp - Direct Play.exe** to go straight to the title screen with your saved settings.

Keep the `.vpn3` folder next to the executables. It contains the local game and profile.

The Windows installer includes a precompiled Direct3D 11 shader cache. The launcher loads it into an empty cache on game startup. The renderer compiles any additional shaders as they are needed.

Default mouse and keyboard controls are **left click** to shoot, **right click** or an off-screen shot to reload, **5** for coins, **Enter** to join, **Esc** for the pause menu, **F11** for fullscreen and **F12** for screenshots.

To update an existing installation, select its folder under **Install location** and click **Set Up Game**, or use **Update Launchers** on the installer completion screen. This reuses the locally built game and its profile.

Windows v0.1.4 gives Direct3D 11 a dedicated presentation surface. It includes the isolated-window fix verified on the RTX 5080 that showed a black window with working audio.

## Why use the recomp?

Setup translates the arcade game's CPU code to native x64 code once and builds the game locally. The dedicated Windows launcher uses a Direct3D 11 renderer and compatible System 246 services. You get a single-game setup, built-in arcade controls and a cabinet launch path without configuring a general-purpose emulator or installing build tools.

## Features

- **Video and CRT.** Original, 720p, 1080p and 4K output presets with higher internal rendering scales. Original 4:3 and preview 16:9, FXAA, up to 16× anisotropic filtering, and Arcade, Soft and Sharp CRT shader presets.
- **Controls.** Mouse and keyboard, controllers, local two-player co-op, Raw Input and rebindable controls. Each player can select **Crosshair → Off** or choose crosshair size, thickness, a high-contrast style or a custom PNG.
- **Arcade play.** Free Play, nine difficulty presets, persistent arcade rankings and a Ranking screen in the launcher.
- **Practice.** Chapter and boss starts, quick retries, best chapter scores and boss clear times.
- **Audio and information.** Separate master, music, voice and effects levels. Game Info covers controls and scoring. Sound Test plays original music, dialogue and named sound effects from your dump through Windows audio.
- **In-game settings.** The pause menu provides live controls, display and sound settings, plus **Quit Game**.

## Cabinet setup

1. Set your preferences in **Vampire Night Recomp.exe**. Enable **Display → Start Direct Play in fullscreen** for borderless fullscreen. Enable **Gameplay → Free Play** if you prefer to play without credits.
2. Point your frontend at **Vampire Night Recomp - Direct Play.exe** in the game folder. It uses the same profile and stays running until the game exits.
3. For two light guns, use **Controls → Player input → Two Light Guns (Raw Input)**. Each gun must send absolute mouse coordinates as a separate Windows Raw Input device. Aim at the game image and pull each trigger when prompted. **Enter** joins Player 1. **2** or the second gun's middle mouse button joins Player 2. Use **Display → Sinden border** for the white tracking border.

For mouse and controller co-op, select **Mouse + Controller**. For two controllers, use **Automatic**. Open **Controls → Player 2** for the second player's bindings. Dual-gun routing has been tested with simulated devices. Feedback from physical two-gun setups is welcome.

For normal arcade play as Player 2, select **Controls → Player input → Solo P2 (Mouse + Keyboard)** before joining. Use your usual coin, Start, shoot and reload bindings. The mouse keeps the Player 1 sight and offsets. Practice and Test Menu use Player 1.

Enable **Gameplay → Rapid Fire** to repeat shots while holding the mouse or keyboard Shoot binding on screen. Reload normally. This assist disables arcade and practice record saving, including Direct Play. Dual light guns and gamepads retain manual fire.

For solo play with other devices plugged in, choose **Controls → Player input → Single Player (Player 2 Off)**. To reduce screen tearing, turn on **VSync** under **Display**. Both settings are also available in the pause menu and apply to Direct Play once saved.

Use **Choose PNG…** under either player's controls to import a transparent crosshair up to 512 × 512 pixels. The center of the image is the aiming point. The size setting applies to every style. Thickness applies to the built-in sights.

## Source and credits

See [BUILDING.md](BUILDING.md), [LICENSE](LICENSE) and the bundled component notices for source and licensing details.

Vampire Night Recomp builds on [PS2Recomp](https://github.com/ran-j/PS2Recomp), [KillzoneRecomp](https://github.com/drakolordx7/KillzoneRecomp), [PCSX2](https://github.com/PCSX2/pcsx2), [raylib](https://github.com/raysan5/raylib) and [libchdr](https://github.com/rtissera/libchdr).
