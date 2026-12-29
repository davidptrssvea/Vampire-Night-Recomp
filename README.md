# Vampire Night Recomp

An unofficial Windows recompilation of the Namco System 246 arcade version of **Vampire Night**, using the **VPN3 Ver.B Export** build.

[Windows downloads](https://github.com/davidptrssvea/Vampire-Night-Recomp/releases) · [Building from source](BUILDING.md)

## Verifying Windows downloads

Microsoft Defender SmartScreen may warn about a new or unsigned build. Download from [this project's Releases](https://github.com/davidptrssvea/Vampire-Night-Recomp/releases). In PowerShell, run `Get-FileHash .\YOUR-FILE -Algorithm SHA256` with the actual filename and compare it with the matching SHA-256 entry. If it differs, do not run the file.

For files with a GitHub build attestation, use `gh attestation verify .\YOUR-FILE -R davidptrssvea/Vampire-Night-Recomp` and check the reported workflow and revision. Older releases may have checksums only. Neither check is a Windows publisher signature or a guarantee of safety.

## v0.1.15 · Rapid Fire, Solo P2 and optional crosshairs

- **Gameplay → Rapid Fire (mouse / keyboard)** is off by default. Hold Shoot while aiming on screen to fire repeatedly. Reload takes priority. Enabling Rapid Fire disables arcade and practice record saving, including Direct Play. Gamepads and dual light guns keep manual fire.
- **Controls → Player input → Solo P2 (Mouse + Keyboard)** lets one player start and continue on the Player 2 side with the usual bindings. Your mouse keeps the Player 1 sight and calibration. Practice and Test Menu use Player 1.
- Choose **Crosshair → Off** for either player in settings or the pause menu. This hides the sight while keeping aim active.

To update, close the game and run the [Windows installer](https://github.com/davidptrssvea/Vampire-Night-Recomp/releases/tag/v0.1.15) in your existing installation folder. Choose **Update Launchers** if the game is already set up. The No-Artwork installer offers the same controls.

## v0.1.14 · Windowed launcher and settings artwork

The launcher and settings now share a centered, regular window. You can bring other apps in front of it. Your in-game display mode stays independent.

Use **Artwork** on the home screen to change the launcher background. You can also choose and reset a separate settings image. Restoring the default artwork keeps your gameplay settings.

The 21:9 preview still supports 2560×1080 and 3440×1440.

Run **Vampire-Night-Recomp-Windows.exe** to update your installation.

Game files are not included.

## v0.1.13 · Launcher artwork and ultrawide gameplay

Choose **Artwork** on the launcher home screen to use your own background. You can restore the built-in image without changing your game settings.

### 21:9 ultrawide preview

Select **21:9 (Preview)** and **2560×1080** or **3440×1440** in the launcher before starting. The camera shows more of the scene on both sides. HUD placement and aiming follow the wider view. Also adjusts the sky in the opening snowfield. Tested in gameplay with simulated input at both sizes. Other stages and physical light guns still need testing.

Run **Vampire-Night-Recomp-Windows.exe** and update your existing installation.

Game files are not included.

## Support the project

Enjoying Vampire Night? If you'd like to help me keep testing light guns and tracking down display issues, you can [buy me a coffee on Ko-fi](https://ko-fi.com/sveakungen). Contributions are optional. Thanks for playing and sharing your feedback!

## What you need

Windows 10 or 11 x64, an AVX2-capable CPU, a Direct3D 11 graphics device, and a few gigabytes of free space. Supply these three files from your own arcade dump.

| Setup field | Required file | Example |
| --- | --- | --- |
| **Arcade dongle** | Vampire Night **VPN3 Ver.B Export** dongle image (`.ps2` or `.bin`), or the split dongle in `vnight.zip` | `NM00003 VPN3, Ver.B.ps2` or `vnight.zip` |
| **Arcade disc** | Vampire Night **NM00003 arcade CD-ROM** in CHD v5 format (`.chd`) | `NM00003 VPN1 CD0 (CD-ROM).chd` |
| **System 246 BIOS** | An unpacked System 246 BIOS ROM (`.7d`, `.8g`, `.bin` or `.rom`) | `r27v1602f.7d` or `r27v1602f.8g` |

File names can vary. The **VPN1** label on the arcade disc is expected with the **VPN3** dongle. If the BIOS comes in a ZIP, extract the ROM first. The installer contains the toolchain. You supply the dongle, disc and BIOS.

The installer reads `vnight.zip` directly and combines `vpn3verb.ic002` with `vpn3verb_spr.ic002` during import.

**Experimental VPN2 Ver.B import (Windows v0.1.9).** Open **Manual file selection**, choose your VPN2 card image and install to a new folder. Folder discovery and `vnight.zip` still use VPN3. Updating launchers keeps the original game revision. Both revisions use the same arcade disc. No Spanish language selector was found in the tested VPN2 Game Options or Others screens.

The [separate SSE4.1 test installer](https://github.com/davidptrssvea/Vampire-Night-Recomp/releases/tag/windows-sse41-test-r1) is available for some older CPUs without AVX2. It predates the latest stable features.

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

Windows v0.1.5 corrects the position of shot flashes and tracers in 16:9. Use **Controls → Mouse Calibration** in the launcher or pause menu to adjust where Player 1's mouse shots land. Positive offsets move shots right or down. **Reset calibration** restores the default aim.

## Why use the recomp?

On first setup, the recompiler translates the arcade game's MIPS CPU code into C++ and compiles it locally into a native x86-64 game module. A native C++ runtime loads the module and provides the System 246 services the game expects. The Windows build renders through Direct3D 11. You get a single-game setup, built-in arcade controls and a cabinet launch path without configuring a general-purpose emulator or installing build tools.

**Why GitHub shows mostly Python.** Python handles the installer, settings launcher, and build automation. GitHub's language bar counts source file bytes in the default branch. The game code is generated locally from your dump, and the repository stores changes to the upstream C++ components as patches.

## Features

- **Video and CRT.** Original, 720p, 1080p and 4K output presets with higher internal rendering scales. Original 4:3 and preview 16:9, FXAA, up to 16× anisotropic filtering, and Arcade, Soft and Sharp CRT shader presets.
- **Controls.** Mouse and keyboard, controllers, local two-player co-op, Raw Input and rebindable controls. Each player can select **Crosshair → Off** or choose crosshair size, thickness, a high-contrast style or a custom PNG.
- **Arcade play.** Free Play, nine difficulty presets, persistent arcade rankings and a Ranking screen in the launcher.
- **Practice.** Chapter and boss starts, quick retries, best chapter scores and boss clear times.
- **Audio and information.** Separate master, music, voice and effects levels. Game Info covers controls and scoring. Sound Test plays original music, dialogue and named sound effects from your dump through Windows audio.
- **In-game settings.** The pause menu provides live controls, display and sound settings, plus **Quit Game**.

## Additional launcher settings

- **Display → Bicubic smoothing** applies a cubic B-spline filter to the final game picture, including text and sprites. It can soften the entire scene. The launcher and pause menu are unaffected.
- **Windows v0.1.11** automatically corrects half-height fields during the Namco logo and opening/title sequence. Leave **Single-field display** and **Title stabilization** off for the first test. If you enabled either for an earlier version, updating keeps that choice.
- **Title stabilization** optionally blends adjacent frames during the logo and opening/title sequence. It can soften motion and is off by default. Gameplay keeps its usual display settings.
- **Display → Single-field display** uses bob deinterlacing. It can reduce vertical detail during gameplay.
- **Display → Low Latency Mode** samples aim and trigger closer to shot processing for both players. The measured two-tick reduction is internal to the game. Device and screen latency still apply.
- **Gameplay → Infinite Ammo / Infinite Lives** replenishes both players during play. Either option disables saving arcade and practice records for that session, including Direct Play. Turn all assists off for ranked play.
- **Gameplay → Arcade Test Menu** starts the original menu in a temporary session. Use Up, Down, Enter and F2 (Service). Quit the game to leave the test session. Operator changes are discarded and the session has no access to the saved rankings.

## Cabinet setup

1. Set your preferences in **Vampire Night Recomp.exe**. Enable **Display → Start Direct Play in fullscreen** for borderless fullscreen. Enable **Gameplay → Free Play** if you prefer to play without credits.
2. Point your frontend at **Vampire Night Recomp - Direct Play.exe** in the game folder. It uses the same profile and stays running until the game exits.
3. For two light guns, use **Controls → Player input → Two Light Guns (Raw Input)**. Each gun must send absolute mouse coordinates as a separate Windows Raw Input device. Aim at the game image and pull each trigger when prompted. **Enter** joins Player 1. **2** or the second gun's middle mouse button joins Player 2. Use **Display → Sinden border** for the white tracking border.

For recoil and start button lamps on Windows, enable **Gameplay → MAME network outputs (TCP 8000)**. Network clients connect to `127.0.0.1:8000`. Classic MAMEHooker detects the game through Windows messages. Both use the game name `vnight`. In your `vnight.ini` profile, map `P1_GunRecoil` and `P2_GunRecoil` to the guns, and `P1_LmpStart` and `P2_LmpStart` to the lamps. Direct Play uses the same setting.

For mouse and controller co-op, select **Mouse + Controller**. For two controllers, use **Automatic**. Open **Controls → Player 2** for the second player's bindings. Dual-gun routing has been tested with simulated devices. Feedback from physical two-gun setups is welcome.

For normal arcade play as Player 2, select **Controls → Player input → Solo P2 (Mouse + Keyboard)** before joining. Use your usual coin, Start, shoot and reload bindings. The mouse keeps the Player 1 sight and offsets. Practice and Test Menu use Player 1.

Enable **Gameplay → Rapid Fire** to repeat shots while holding the mouse or keyboard Shoot binding on screen. Reload normally. This assist disables arcade and practice record saving, including Direct Play. Dual light guns and gamepads retain manual fire.

For solo play with other devices plugged in, choose **Controls → Player input → Single Player (Player 2 Off)**. Turn on **VSync** under **Display** to reduce tearing. Use **Choose PNG…** under either player's controls to import a transparent crosshair up to 512 × 512 pixels. The center of the image is the aiming point. The size setting applies to every style. Thickness applies to the built-in sights.

When a TCP client connects it receives `mame_start = vnight` and the current output values. For each of `P1_` and `P2_`, **Ammo** and **Life** are counts. **Damaged**, **Reload** and **Death** are 100 ms pulses. For example, listen for `P1_Ammo` and `P2_Reload`. Recoil and start lamp names are unchanged.

## Source and credits

See [BUILDING.md](BUILDING.md), [LICENSE](LICENSE) and the bundled component notices for source and licensing details.

Vampire Night Recomp builds on [PS2Recomp](https://github.com/ran-j/PS2Recomp), [KillzoneRecomp](https://github.com/drakolordx7/KillzoneRecomp), [PCSX2](https://github.com/PCSX2/pcsx2), [raylib](https://github.com/raysan5/raylib) and [libchdr](https://github.com/rtissera/libchdr).

## Portable installation in v0.1.12

Select **Portable installation** when choosing the destination, or **New portable installation** on the completion screen. For automated import, include --portable and --install-dir with your normal import arguments. Setup will skip storing the destination in your Windows profile. Move the entire installation folder, including .vpn3, and open the installed launcher. Setup can still cache its tools on the computer.

The launcher opens on Play Arcade. Choose Settings to edit the display, controls and audio, or Practice to pick a chapter. Esc returns to the home screen.
