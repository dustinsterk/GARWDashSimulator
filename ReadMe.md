
<img width="1312" height="1104" alt="GARWSimulator" src="https://github.com/user-attachments/assets/3a0173d4-1513-4560-883d-7c69ce989f43" />

## Download (no Python needed)

Ready-to-run apps for **macOS (Apple Silicon)** and **Windows** are on the
[Releases page](https://github.com/dustinsterk/GARWDashSimulator/releases).
Unzip, keep the app and its `dashes/` folder together, and read
`README-FIRST.txt` (first-launch steps for macOS Gatekeeper / Windows SmartScreen).

* **GARW Dash Simulator** -- Qt 6, use this normally.
* **GARW Dash Simulator Qt5** -- only for dashes using Qt 5-style inline shaders.

## Run from source

**You need the following package installed:**
* PySide6
* PyQt5 (for the QT5 version if using inline shaders in your design)
  
**OSX environments:**
* python3 -m pip install PySide6
* brew install pyside (possibly not needed)
* brew install qt5compat (possibly not needed)
  
**Windows environments:**
* python -m pip install PySide6

**If using the QT5 simulator file (if you want to render shaders inline)**
**OSX environments:**
* brew install pyqt@5

**Windows environments:**
* python -m pip install PyQt5

**Run the simulator via terminal with these commands (so you can see errors in the output too):**
* python3 dash_sim.py **OR** python3 dash_sim_qt5.py (OSX)
* python dash_sim.py **OR** python dash_sim_qt5.py (Windows)

* * Add new dashed by adding the files into the 'dashes' folder (you may need to restart the sim to see them).
* * All settings are saved to the local "screen_configs" folder even when there is a hardcoded path when on device for easy use/testing.


## Hot reload (build dashes live)

Pick a dash and click **⟳ Hot reload**. Every time you save a `.qml`, `.js` or
`qmldir` file in that dash's folder (including child components it imports), the
dash reloads within about half a second. Simulated RPM/speed/inputs carry over;
only the dash's own QML state (an open menu, a running animation) restarts.

* **F5** reloads once at any time. `--hot` on the command line starts with it on.
* A broken save shows the error (file, line, message) in the status bar -- fix it,
  save again, no restart needed. `let`/`const` (unsupported on the IC7) is flagged too.
* Works with any editor, including ones that save via temp-file-and-rename
  (VS Code, vim, Qt Creator).
* Images aren't watched (Qt caches them); restart to see a changed PNG.
* **Open dashes folder** (bottom-right) opens the folder in use.

**IC7 front.** The dash is shown inside the IC7's own front, which hides the
outer 6 to 7 pixels as the window in the body does. Untick **Show IC7 front**
(bottom right) for the whole 800 x 480 picture.

**Demo modes.** Untick **Modes** beside the Demo speed and the Demo leaves Sport
and Race mode as ticked in the Inputs panel, so one mode can be watched for a
whole run.

**Wheelspin and lock-up.** Shift + double-click the "Dash:" label for the GPS
panel, then hold **Wheelspin** or **Lock-up**: the wheel speed (`speeddata`) moves
away from the GPS speed until you let go. Works with the Speed slider, the Demo
and a lap driver. With the slider and the Demo the GPS speed arrives 0.2 s late
(`GPS_LATE_S` in `wheel_slip.py`; 0 turns it off).

**Console output in the packaged apps:** on Windows run *GARW Dash Simulator Console.exe*; on macOS double-click *Run with Terminal.command* (both ship in the release zip). Output is also written to `simulator_log.txt` beside `dashes/`.

**Data folders.** Files a dash keeps in `/opt/IC7/laptimerdata/` on the unit
(the GPS MAC file, user tracks, session logs and summaries) go to a
`laptimerdata/` folder beside `screen_configs/`, not into the settings folder.
LapTimer files an older simulator put in `screen_configs/` are moved there once,
on start-up.

**Files in `/opt/IC7/` itself.** A file directly in the unit's `/opt/IC7/`
(GARW Genie's service list, `/opt/IC7/service.txt`) goes to an `IC7/` folder
beside `screen_configs/`.

**FileIO reads like the unit.** `openforreading()` then `readopenfile(i)` gives
line `i` once: a second `readopenfile()` before opening again gives `""`, as on
the IC7, so re-open before each line. A dash that reads several lines from one
open gets a `FileIO (...)` note on the console. A missing file fires
`error("can't open ...")`.

**Service reminder.** The *Service reminder* group (under *Odometer / trip*)
shows the `service.txt` on the "unit" and what is due at the current odometer,
by the same rules as GARW Genie's `ServiceReminder.qml` banner. You can:

* set the odometer exactly in mi or km;
* copy GARW Genie's own copy (`~/.garw_genie/service.txt`) or any test file to the unit, or remove it;
* run an *Ignition cycle*.

As on the unit, a dash loads with `rpmtest.odometer0data` at 0, and the real
odometer (tenths of a km) arrives about 1.5 s later. The banner checks once per
load, so run an *Ignition cycle* after moving the odometer.

**Dashes that load other dashes.** A dash can load another library dash, as
the unit does from `/opt/IC7/library/<Name>/` (for example, a "second page"
dash shown on the Down arrow). The simulator lists your `dashes/` folders as
`realtimedata.screensdata`, and sets `realtimedata.simLibraryUrl` (simulator
only; the firmware has no such field) to your `dashes/` folder as a URL ending
in `/`. Use it in place of the device path when it is set:

```qml
readonly property string libraryRoot: (rt && rt.simLibraryUrl) ? "" + rt.simLibraryUrl
                                                               : "file:/opt/IC7/library/"
```

A dash that always uses `/opt/IC7/library` can still be tested by linking that
path to your `dashes/` folder once (the simulator prints the exact command if a
dash tries it without the link):

* macOS / Linux: `sudo mkdir -p /opt/IC7 && sudo ln -s "/path/to/dashes" /opt/IC7/library`
* Windows (Command Prompt): `mkdir C:\opt\IC7 & mklink /J C:\opt\IC7\library "C:\path\to\dashes"`

## Building the apps

`.github/workflows/build.yml` builds both versions for macOS and Windows with
PyInstaller, launches each built app with `--smoke-test` to make sure it can
load dashes, and zips it with an editable `dashes/` folder.

* **Actions → Build simulator apps → Run workflow** builds them (download from the run's *Artifacts*).
* Pushing a version tag also publishes a Release:
  `git tag v1.0.0 && git push origin v1.0.0`

Build locally: `pip install pyinstaller PySide6` then
`pyinstaller --noconfirm packaging/GARWDashSimulator.spec`
(for the Qt 5 version: `pip install pyinstaller PyQt5`, and set `GARW_VARIANT=qt5`).
On macOS this also puts `Run with Terminal.command` (Qt5: `Run Qt5 with Terminal.command`) next to the `.app` in `dist/`.
