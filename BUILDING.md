# Building Vampire Night Recomp for Windows

See [README.md](README.md) for the ready-to-run Windows installer. This page documents the developer build from source. It reads your own Vampire Night Export VPN3 Ver.B arcade files and creates the translated game and its data locally.

## What you need

- An x64 Windows PC with AVX2 and a Direct3D 11 graphics device.
- Visual Studio 2022 Build Tools with **Desktop development with C++**, the Windows SDK, CMake, Ninja, Git and Python 3 with Tcl/Tk.
- Your original **VPN3 Ver.B dongle image**, the arcade disc **CHD** and the matching System 246 boot hardware image **r27v1602f.8g**. An Export SRAM image is optional.

## Build and play

1. Extract the package to a writable folder with a short path, such as `C:\Games\VPN3`.
2. Open **x64 Native Tools Command Prompt for VS 2022** and change to the extracted folder.
3. Use the paths to your own files in this command. The first run downloads and builds the pinned open-source toolchain, processes your arcade files, and links the local executable.

```bat
python -B work\build_vpn3_windows_release.py --dongle "D:\Arcade\VPN3.ps2" --disc "D:\Arcade\Vampire Night.chd" --bios "D:\Arcade\r27v1602f.8g"
```

Add `--sram "D:\Arcade\sram-export.bin"` to seed arcade settings and rankings from your own SRAM. Build logs are written to `work\setup-logs` and to individual dependency build folders. Allow several gigabytes for dependencies, extracted media and intermediate files.

The setup verifies the SHA-256 of the downloaded [PCSX2 Windows dependencies](https://github.com/PCSX2/pcsx2-windows-dependencies/releases/tag/latest-windows-dependencies). If you already have the matching archive extracted, use `--graphics-deps "C:\Tools\pcsx2-dependencies\deps"` and select the folder containing `bin`, `include` and `lib`. The verified archive has SHA-256 `03be6f4cfa0bb4f235b5d1fbb3dbcc7b0f405873dcef6ca0f60cba783a45d546`.

Open **Start-Vampire-Night.cmd** after the build completes. The launcher includes **Sound Test**, **Ranking** and **Chapter Practice**. By default, **5** inserts a coin, **Enter** starts, **left click** shoots, **right click** reloads and **Esc** opens the pause menu. The launcher stores settings and scores under `outputs`.

## SSE4.1 compatibility test

For the portable test installer, prepare a separate toolchain workspace using the Windows build command above with `--portable-toolchain sse41`. Then run `python -B work\build_vpn3_portable_host.py --cpu-target sse41` followed by `python -B work\package_vpn3_portable.py --cpu-target sse41`. This selects the SSE4 renderer and builds the runtime and CPU tools without the AVX2 target. The test installer compiles the arcade game with SSE4.1.

## Components and source

The patches directory accompanies the pinned versions of [PS2Recomp](https://github.com/ran-j/PS2Recomp/tree/ccc1655f4fe015b1615eb1a5d63e15acf6d69561), [KillzoneRecomp](https://github.com/drakolordx7/KillzoneRecomp/tree/23bcab5777f8192a96552f5013057a2730b80c27) and [PCSX2](https://github.com/PCSX2/pcsx2/tree/646df006a4688063e56c0826e7ea4b8bb0c112c4). The disc importer uses [libchdr](https://github.com/rtissera/libchdr/tree/72db197125ab29f1ef3bec4066884ec0e10851c8). See `licenses` for their license texts.

This is an unofficial fan project. The playable build is generated locally from the required arcade files. Native Linux graphics and the Linux desktop launcher are still experimental.
