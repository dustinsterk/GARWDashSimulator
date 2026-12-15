GARW Dash Simulator
===================

Preview and build QML dashes for the GARW IC7 instrument cluster -- no Python
install needed.

WHAT'S IN THIS FOLDER
  GARW Dash Simulator(.app / .exe)  the simulator
  dashes/                           your dashes, one folder each -- edit freely
  screen_configs/                   settings the dashes save (like the car's
                                    /opt/.../screen_configs)
  laptimerdata/                     LapTimer data: GPS MAC file, tracks you
                                    add, session logs (created when used)

Keep these together. If the app can't find a writable dashes/ folder next to
it, it uses  Documents/GARW Dash Simulator/  instead (filled with the sample
dashes on first run). The "Open dashes folder" button (bottom-right) always
shows you which folder is in use.

FIRST LAUNCH
  macOS:   the app isn't signed by Apple. Before the first launch, clear the
           download "quarantine" flag from the WHOLE folder: open Terminal,
           type   xattr -dr com.apple.quarantine   (with a space at the end),
           drag this folder (the one holding the app AND dashes/) onto the
           Terminal window, press Return. Then double-click the app.
           Why: while the flag is set, macOS runs a hidden temporary copy of
           the app, which can't see the dashes/ folder beside it. ("Open
           Anyway" in System Settings lets it launch but doesn't clear this.)
           If the folder is in Downloads or Desktop, macOS may also ask to let
           the app access that folder -- click Allow.
           The macOS build is for Apple Silicon (M1 and later).
  Windows: SmartScreen may say "Windows protected your PC" -- click
           "More info" > "Run anyway".

BUILDING A DASH WITH HOT RELOAD
  1. Put your dash in dashes/<YourDash>/ (restart the simulator to see a new
     folder in the Dash list).
  2. Pick it, click "Hot reload".
  3. Edit and save any .qml / .js file in that folder -- the dash reloads in
     about half a second, keeping the simulated RPM/speed/inputs.
  F5 reloads once at any time. If a save has a QML error, the status bar shows
  the file, line and message; fix it and save again.

ERRORS / LOGS -- seeing the console output
  Windows: double-click "GARW Dash Simulator Console.exe" instead of the normal
           exe -- same app, plus a console window showing live output (QML
           errors, hot-reload messages). Closing that window quits the app.
  macOS:   double-click "Run with Terminal.command" -- runs the app with its
           output in a Terminal window.
  Either way, everything is also written to simulator_log.txt next to dashes/
  (fresh each launch).

TWO VERSIONS
  "GARW Dash Simulator"      Qt 6 -- use this normally.
  "GARW Dash Simulator Qt5"  Qt 5 -- only needed for dashes that use Qt 5-style
                             inline GLSL ShaderEffects (closest to the IC7's
                             Qt 5.12).
