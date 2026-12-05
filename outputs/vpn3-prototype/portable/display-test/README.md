# Vampire Night Recomp Windows Display Test R1

This test is for a black game window with working audio or a visible cursor. It uses your existing Windows installation and creates a separate test log and arcade save.

1. Extract the entire ZIP into a writable folder and run **Vampire Night Display Test.exe**.
2. Select the folder that contains **Vampire Night Recomp.exe** and choose **Isolated Window**.
3. Give it about 35 seconds. If the screen is black, press **F12** once to try saving a frame. Close the game and open the test log folder when prompted.
4. Run the test again with **Original Window** if you can. Share `display-test.log` from each run and mention which mode showed a picture. The F12 capture, when available, is in the `Screenshots` subfolder.

Both modes start in a window at Original resolution. Press **Enter** to start a game and **F11** to toggle borderless fullscreen. The test log is also available under `Test Logs` alongside the launcher.

## Source

The `Source` folder contains the launcher source, the two engine patches and the license. The pinned upstream snapshots and base engine source are in the [Windows v0.1.3 source archive](https://github.com/davidptrssvea/Vampire-Night-Recomp/releases/tag/v0.1.3).

For a developer rebuild, follow the base archive's `BUILDING.md` to configure the Windows toolchain. Apply `kzgs-win-present-test.patch` in `work/deps/killzone-recomp-ref` and `pcsx2-win-present-test.patch` in `work/deps/pcsx2-646df006a4`, after the base patches. Rebuild the `kzgs` target in `work/deps/kzgs-vpn3-build` and run `python -B work/build_vpn3_portable_host.py`. Copy `work/vpn3-portable/host/vpn3-host.exe` to this test folder as `vpn3-display-test-host.exe`. Compile `Source/DisplayTest.cs` as an x64 Windows Forms executable with references to `System.Windows.Forms.dll` and `System.Drawing.dll`.
