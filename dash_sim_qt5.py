#!/usr/bin/env python3
"""
IC7 Dash Simulator
==================

A cross-platform (macOS / Windows / Linux) real-time simulator for GARW IC7
instrument-cluster QML designs.

This is the **Qt 5 build** (PyQt5 / Qt 5.15). It matches the car's Qt 5.12 more
closely than the PySide6 (Qt 6) build and -- crucially -- renders Qt 5-style
inline-GLSL ShaderEffects and native QtGraphicalEffects, so shader-based dashes
preview correctly here. Use this build for shader work; the PySide6 build
(dash_sim.py) is otherwise equivalent.

It renders a dash QML exactly the way the car does -- by exposing a global
"rpmtest" context property carrying the same fields the IC7 firmware provides
(rpmdata, speeddata, geardata, watertempdata, fueldata, batteryvoltagedata,
inputsdata bit flags, ...).  A live control panel drives those fields so you can
see the dash react in real time, and a demo loop can play a full driving cycle.

Run:  python dash_sim_qt5.py
Deps: PyQt5   (macOS Apple Silicon: `brew install pyqt@5`, or `pip install PyQt5`)
"""

import re
import os
import sys
import json
import glob

# Allow dashes to read local files via XMLHttpRequest (some shader/data-driven
# screens do this). Qt disables local-file XHR unless QML_XHR_ALLOW_FILE_READ is
# set BEFORE the QML engine is created. Setting it at import time -- before Qt is
# imported and before any entry point -- guarantees it always takes effect.
os.environ.setdefault("QML_XHR_ALLOW_FILE_READ", "1")

# --- Qt binding shim ---------------------------------------------------------
# This is the Qt 5 build. It prefers PyQt5 (Qt 5.15), which -- unlike the Qt 6
# PySide6 build -- renders Qt 5-style inline-GLSL ShaderEffects and has a native
# QtGraphicalEffects module. It falls back to PySide6 so the file still runs if
# PyQt5 isn't installed. PyQt5 names a few things differently (pyqtSignal/
# pyqtSlot/pyqtProperty), so we alias them to the PySide6 spellings the rest of
# the code uses.
try:
    from PyQt5.QtCore import (Qt, QObject, QUrl, QTimer, QEvent,
                              qInstallMessageHandler, QtMsgType,
                              pyqtSignal as Signal, pyqtSlot as Slot,
                              pyqtProperty as Property)
    from PyQt5.QtGui import QFont, QKeyEvent, QDesktopServices
    from PyQt5.QtQml import qmlRegisterType, QQmlComponent
    from PyQt5.QtWidgets import (
        QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QGridLayout,
        QLabel, QSlider, QCheckBox, QComboBox, QPushButton, QGroupBox, QScrollArea,
        QSizePolicy, QFrame, QLineEdit, QMessageBox, QStyleFactory,
    )
    from PyQt5.QtQuickWidgets import QQuickWidget
    _BINDING = "PyQt5"
except ImportError:
    from PySide6.QtCore import (Qt, QObject, Property, Signal, Slot, QUrl, QTimer,
                                QEvent, qInstallMessageHandler, QtMsgType)
    from PySide6.QtGui import QFont, QKeyEvent, QDesktopServices
    from PySide6.QtQml import qmlRegisterType, QQmlComponent
    from PySide6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QGridLayout,
        QLabel, QSlider, QCheckBox, QComboBox, QPushButton, QGroupBox, QScrollArea,
        QSizePolicy, QFrame, QLineEdit, QMessageBox, QStyleFactory,
    )
    from PySide6.QtQuickWidgets import QQuickWidget
    _BINDING = "PySide6"

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import hot_reload    # noqa: E402  (needs the Qt binding imported above)
import hw_sim        # noqa: E402  simulated GPS (RaceBox) + TPMS hardware
import wheel_slip    # noqa: E402  wheelspin / lock-up buttons (GPS panel)
import app_paths     # noqa: E402
import service_sim   # noqa: E402  GARW Genie's service list (/opt/IC7/service.txt)
# Folder layout: next to this script when run from source; for packaged apps
# an editable dashes/ beside the app, else Documents/GARW Dash Simulator/.
PATHS = app_paths.resolve(HERE)
app_paths.install_log(PATHS)


def _find_dir(name):
    """Return <HERE>/<name> if it exists, else <HERE> if it directly contains
    the expected pieces (flat layout), else <HERE>/<name> anyway."""
    nested = os.path.join(HERE, name)
    if os.path.isdir(nested):
        return nested
    return nested


def _find_stage():
    """Stage.qml normally lives in qmlcompat/, but tolerate a flat layout
    where it sits next to dash_sim.py."""
    for cand in (os.path.join(QMLCOMPAT, "Stage.qml"),
                 os.path.join(HERE, "Stage.qml")):
        if os.path.isfile(cand):
            return cand
    return os.path.join(QMLCOMPAT, "Stage.qml")   # report the expected path


QMLCOMPAT = PATHS.qmlcompat if PATHS.mode != "source" else _find_dir("qmlcompat")
DASHES_DIR = PATHS.dashes if PATHS.mode != "source" else _find_dir("dashes")
STAGE_QML = None   # resolved at window build time (after QMLCOMPAT is set)


def _pyside_qml_dir():
    """Path to the QML modules bundled inside the installed PySide6."""
    try:
        import PySide6
        base = os.path.dirname(PySide6.__file__)
        for sub in ("Qt/qml", "qml"):
            cand = os.path.join(base, sub)
            if os.path.isdir(cand):
                return cand
    except Exception:
        pass
    return None


def _has_qt5compat_effects():
    """True if Qt5Compat.GraphicalEffects (the real effects module that the
    forwarding shim depends on) is present in this PySide6 install."""
    qml = _pyside_qml_dir()
    if not qml:
        return False
    return os.path.isfile(
        os.path.join(qml, "Qt5Compat", "GraphicalEffects", "qmldir"))


# ---------------------------------------------------------------------------
#  Data model -- mirrors the IC7 firmware's "rpmtest" context object.
#  Every property the bundled dashes read is present here.
#
#  Each field has its OWN change signal. This matters: on the real car the
#  firmware updates each field independently, so a binding like
#  `udp_message: rpmtest.udp_packetdata` only re-evaluates when udp_packetdata
#  actually changes. If every field shared one signal, writing an unrelated
#  field (e.g. the screen writing settings_on_offdata when its menu opens)
#  would re-fire the udp_message binding too -- and that cross-coupling can trip
#  Qt's binding-loop detector, which then freezes the binding so the joystick
#  input is never seen again. Per-field signals avoid that entirely.
# ---------------------------------------------------------------------------
class DashData(QObject):
    rpmdataChanged             = Signal()
    speeddataChanged           = Signal()
    geardataChanged            = Signal()
    watertempdataChanged       = Signal()
    fueldataChanged            = Signal()
    oiltempdataChanged         = Signal()
    oilpressuredataChanged     = Signal()
    batteryvoltagedataChanged  = Signal()
    inputsdataChanged          = Signal()
    odometer0dataChanged       = Signal()
    tripmileage0dataChanged    = Signal()
    udp_packetdataChanged      = Signal()
    mafdataChanged             = Signal()
    mapdataChanged             = Signal()
    o2dataChanged              = Signal()
    settings_on_offdataChanged = Signal()
    symbolsdataChanged         = Signal()
    symbols2dataChanged        = Signal()
    can203dataChanged          = Signal()
    canasciidataChanged        = Signal()
    screensdataChanged         = Signal()
    simLibraryUrlChanged       = Signal()

    def __init__(self):
        super().__init__()
        self._v = {
            "rpmdata": 0.0,
            "speeddata": 0.0,
            "geardata": 0,
            "watertempdata": 80.0,
            "fueldata": 60.0,
            "oiltempdata": 90.0,
            "oilpressuredata": 4.0,
            "batteryvoltagedata": 13.8,
            "inputsdata": 0,
            "odometer0data": 42000,
            "tripmileage0data": 1234,     # tenths of a unit (dash /10)
            "udp_packetdata": 0,
            "mafdata": 8.0,
            "mapdata": 100.0,
            "o2data": 1.0,
            "settings_on_offdata": 0,
            "symbolsdata": 0,
            "symbols2data": 0,
            "can203data": [0] * 16,
            "canasciidata": "",
            "screensdata": [],            # library dash names (see MainWindow)
            "simLibraryUrl": "",          # simulator only: dashes/ as a URL
        }

    def _notify(self, key):
        sig = getattr(self, key + "Changed", None)
        if sig is not None:
            sig.emit()

    slip = None                            # wheel_slip.WheelSlip, set by the window

    def set(self, key, value):
        if key == "speeddata" and self.slip is not None:
            value = self.slip.wheel_speed(value)
        if self._v.get(key) != value:
            self._v[key] = value
            self._notify(key)

    def set_bit(self, mask, on):
        cur = self._v["inputsdata"]
        new = (cur | mask) if on else (cur & ~mask)
        if new != cur:
            self._v["inputsdata"] = new
            self.inputsdataChanged.emit()

    def set_udp_bit(self, mask, on):
        cur = self._v["udp_packetdata"]
        new = (cur | mask) if on else (cur & ~mask)
        if new != cur:
            self._v["udp_packetdata"] = new
            self.udp_packetdataChanged.emit()

    # --- Qt properties read by QML (rpmtest.<name>) ------------------------
    def _g(k):
        return lambda self: self._v[k]

    def _set_settings(self, v):              # settings screens write this back
        if self._v["settings_on_offdata"] != v:
            self._v["settings_on_offdata"] = v
            self.settings_on_offdataChanged.emit()

    rpmdata            = Property(float, _g("rpmdata"),            notify=rpmdataChanged)
    speeddata          = Property(float, _g("speeddata"),          notify=speeddataChanged)
    geardata           = Property(int,   _g("geardata"),           notify=geardataChanged)
    watertempdata      = Property(float, _g("watertempdata"),      notify=watertempdataChanged)
    fueldata           = Property(float, _g("fueldata"),           notify=fueldataChanged)
    oiltempdata        = Property(float, _g("oiltempdata"),        notify=oiltempdataChanged)
    oilpressuredata    = Property(float, _g("oilpressuredata"),    notify=oilpressuredataChanged)
    batteryvoltagedata = Property(float, _g("batteryvoltagedata"), notify=batteryvoltagedataChanged)
    inputsdata         = Property(int,   _g("inputsdata"),         notify=inputsdataChanged)
    odometer0data      = Property(int,   _g("odometer0data"),      notify=odometer0dataChanged)
    tripmileage0data   = Property(int,   _g("tripmileage0data"),   notify=tripmileage0dataChanged)
    udp_packetdata     = Property(int,   _g("udp_packetdata"),     notify=udp_packetdataChanged)
    mafdata            = Property(float, _g("mafdata"),            notify=mafdataChanged)
    mapdata            = Property(float, _g("mapdata"),            notify=mapdataChanged)
    o2data             = Property(float, _g("o2data"),             notify=o2dataChanged)
    settings_on_offdata= Property(int,   _g("settings_on_offdata"), _set_settings,
                                  notify=settings_on_offdataChanged)
    symbolsdata        = Property(int,   _g("symbolsdata"),        notify=symbolsdataChanged)
    symbols2data       = Property(int,   _g("symbols2data"),       notify=symbols2dataChanged)
    can203data         = Property(list,  _g("can203data"),         notify=can203dataChanged)
    canasciidata       = Property(str,   _g("canasciidata"),       notify=canasciidataChanged)
    # the library dashes (folder names), as the car lists /opt/IC7/library
    screensdata        = Property(list,  _g("screensdata"),        notify=screensdataChanged)
    # Simulator only (the firmware has no such field): where the library dashes
    # are, as a folder URL ending in "/". A dash that loads another library dash
    # can use it in place of "file:/opt/IC7/library/" when it is set.
    simLibraryUrl      = Property(str,   _g("simLibraryUrl"),      notify=simLibraryUrlChanged)


# ---------------------------------------------------------------------------
#  The car's dash library (/opt/IC7/library) on this computer
# ---------------------------------------------------------------------------
LIBRARY_DIR = "/opt/IC7/library"
_library_hint_cb = None          # set by MainWindow: shows the hint in the status bar
_library_hinted = False


def library_link_command():
    """The one-time command that makes /opt/IC7/library this computer's dashes/
    folder, so a dash that loads another library dash the way the car does
    (e.g. the LapTimer's Down-arrow companion) finds it."""
    if sys.platform.startswith("win"):
        return 'mkdir C:\\opt\\IC7 & mklink /J C:\\opt\\IC7\\library "%s"' % DASHES_DIR
    return 'sudo mkdir -p /opt/IC7 && sudo ln -s "%s" /opt/IC7/library' % DASHES_DIR


def _note_library_miss(msg):
    global _library_hinted
    if _library_hinted or "/opt/IC7/library/" not in msg or os.path.isdir(LIBRARY_DIR):
        return
    _library_hinted = True
    sys.stderr.write(
        "\n[dash_sim] A dash tried to load another library dash from %s (the unit's\n"
        "  library folder), which doesn't exist on this computer. To test that here,\n"
        "  link it to your dashes folder once, then reload:\n\n      %s\n\n"
        % (LIBRARY_DIR, library_link_command()))
    if _library_hint_cb:
        _library_hint_cb()


# ---------------------------------------------------------------------------
#  FileIO  --  QML type matching the car's custom "FileIO 1.0" plugin, so dash
#  screens that read/write a config file work in the simulator.
#
#  Two APIs are supported, matching the car's plugin:
#
#  1) Simple:   cfg.write(text) -> bool ,  cfg.read() -> string
#
#  2) Line-based (used by the *_main.qml settings screens):
#         // write:
#         cfg.open()                       // open/truncate for writing
#         cfg.writetoopenfile("value")     // append text
#         cfg.writetoopenfile("\n")
#         cfg.close()                      // flush to disk
#         // read:
#         cfg.openforreading()             // load the file
#         var line = cfg.readopenfile(n)   // n-th line (0-based), "" if absent
#         cfg.close()
#
#  Where files go: all reads/writes land in a single top-level
#  <DashSimulator>/screen_configs/ directory (mirroring the car's
#  /opt/Garw_IC7/screen_configs/). A car-style absolute `source` is mapped there
#  by the part of its path after the "screen_configs" segment (else its
#  basename), so "/opt/Garw_IC7/screen_configs/lfa_config.txt" becomes
#  screen_configs/lfa_config.txt. On first read, if no file exists there yet, a
#  default shipped next to the dash with the same name is used (seed).
# ---------------------------------------------------------------------------
IC7_FOLDER = "IC7"   # the unit's /opt/IC7/ (files directly in it, e.g. service.txt)


class FileIO(QObject):
    error = Signal(str, arguments=["msg"])
    sourceChanged = Signal(str, arguments=["source"])

    # Set by MainWindow. config_dir is the shared screen_configs directory;
    # dash_dir is the selected dash's folder (used to seed defaults).
    dash_dir = os.getcwd()
    config_dir = os.getcwd()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = ""
        self._mode = None        # "r" or "w" while a line-based file is open
        self._fh = None          # the file open for writing (written through, like the car)
        self._rlines = []        # loaded lines for readopenfile()

    def _get_source(self):
        return self._source

    def _set_source(self, s):
        if s != self._source:
            self._source = s
            self.sourceChanged.emit(s)

    source = Property(str, _get_source, _set_source, notify=sourceChanged)

    # -- path mapping ----------------------------------------------------
    @staticmethod
    def _rel(source):
        """Map a QML `source` to a safe relative name under screen_configs:
        the path tail after a 'screen_configs' segment, else the basename."""
        s = source
        if s.startswith("file://"):
            s = QUrl(s).toLocalFile()
        elif s.startswith("qrc:/"):
            s = s[5:]
        elif s.startswith("qrc:"):
            s = s[4:]
        s = s.replace("\\", "/")
        parts = [p for p in s.split("/") if p and p not in (".", "..")]
        if not parts:
            return "config.dat"
        if "screen_configs" in parts:
            tail = parts[parts.index("screen_configs") + 1:]
            if tail:
                return os.path.join(*tail)
        return parts[-1]                      # basename

    def _src_parts(self):
        s = self._source
        if s.startswith("file://"):
            s = QUrl(s).toLocalFile()
        return [p for p in s.replace("\\", "/").split("/") if p and p not in (".", "..")]

    def _ic7_file(self):
        # a file directly in the unit's /opt/IC7/ (GARW Genie's service.txt) ->
        # IC7/<name> beside screen_configs/; else None
        parts = self._src_parts()
        if len(parts) == 3 and parts[0] == "opt" and parts[1] == "IC7":
            root = os.path.dirname(os.path.normpath(FileIO.config_dir or "."))
            return os.path.join(root, IC7_FOLDER, parts[2])
        return None

    def _sandbox_path(self):
        # /opt/IC7/<data folder>/... (e.g. laptimerdata) -> a folder of the same
        # name beside screen_configs/, keeping sub-folders; /opt/IC7/<file> ->
        # IC7/<file>; everything else -> screen_configs/
        ic7 = self._ic7_file()
        if ic7:
            return ic7
        parts = self._src_parts()
        for d in app_paths.DATA_DIRS:
            if d in parts[:-1]:
                root = os.path.dirname(os.path.normpath(FileIO.config_dir or "."))
                return os.path.join(root, d, *parts[parts.index(d) + 1:])
        return os.path.join(FileIO.config_dir, self._rel(self._source))

    def _seed_path(self):
        if self._ic7_file():
            return None                       # the unit's own files: no default from the dash
        # a file in dashes/ by its real path (a dash using simLibraryUrl), read-only
        p = self._source[7:] if self._source.startswith("file://") else self._source
        if re.match(r"^/[A-Za-z]:[/\\]", p):            # /C:/... -> C:/... (Windows)
            p = p[1:]
        if os.path.isabs(p):
            ap, root = os.path.normcase(os.path.abspath(p)), os.path.normcase(os.path.abspath(DASHES_DIR))
            if ap.startswith(root + os.sep) and os.path.isfile(p):
                return p
        # another library dash's file, addressed the way the car does
        # (/opt/IC7/library/<Name>/...): the matching folder in dashes/
        lp = self._src_parts()
        if "library" in lp[:-2]:
            k = len(lp) - 1 - lp[::-1].index("library")
            cand = os.path.join(DASHES_DIR, *lp[k + 1:])
            if os.path.isfile(cand):
                return cand
        # A file inside the dash's own folder, addressed the way the car does
        # (/opt/IC7/library/<Dash>/trackdb/tracks.txt): keep the part after the
        # dash's folder name, so files in sub-folders are found too.
        parts = self._src_parts()
        name = os.path.basename(os.path.normpath(FileIO.dash_dir or ""))
        if name and name in parts[:-1]:
            tail = parts[len(parts) - 1 - parts[::-1].index(name) + 1:]
            cand = os.path.join(FileIO.dash_dir, *tail)
            if os.path.isfile(cand):
                return cand
        return os.path.join(FileIO.dash_dir, os.path.basename(self._rel(self._source)))

    def _load_text(self):
        for path in (self._sandbox_path(), self._seed_path()):
            try:
                if path and os.path.isfile(path):
                    with open(path, "r", encoding="utf-8", errors="replace") as f:
                        return f.read()
            except Exception as e:
                self.error.emit("FileIO read error: %s" % e)
                return None
        return None                            # no file (yet): the unit can't open it

    # -- simple API ------------------------------------------------------
    @Slot(result=str)
    def read(self):
        if not self._source:
            self.error.emit("FileIO.read(): no source set")
            return ""
        return self._load_text() or ""

    @Slot(str, result=bool)
    def write(self, data):
        if not self._source:
            self.error.emit("FileIO.write(): no source set")
            return False
        path = self._sandbox_path()
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(data if isinstance(data, str) else str(data))
            return True
        except Exception as e:
            self.error.emit("FileIO.write(): %s" % e)
            return False

    @Slot(result=bool)
    def exists(self):
        seed = self._seed_path()
        return os.path.isfile(self._sandbox_path()) or bool(seed and os.path.isfile(seed))

    @Slot(result=str)
    def readAll(self):                                   # common alias
        return self.read()

    # -- line-based API (matches the car's *_main.qml usage) -------------
    @Slot()
    def open(self):
        """Open/truncate for writing. Like the car, every writetoopenfile() goes
        straight to the file: a log kept open for a whole session (the LapTimer's)
        is on disk as it grows, and nothing is lost if the dash is reloaded."""
        self._close_fh()
        self._mode = "w"
        path = self._sandbox_path()
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            self._fh = open(path, "w", encoding="utf-8", newline="")
        except Exception as e:
            self._fh = None
            self.error.emit("FileIO.open(): %s" % e)

    @Slot(str)
    @Slot(float)
    @Slot(int)
    def writetoopenfile(self, text):
        if self._mode != "w" or self._fh is None:
            self.open()
        if self._fh is not None:
            try:
                self._fh.write(text if isinstance(text, str) else str(text))
                self._fh.flush()
            except Exception as e:
                self.error.emit("FileIO.writetoopenfile(): %s" % e)

    def _close_fh(self):
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None

    @Slot()
    def openforreading(self):
        """Load the file so readopenfile(n) can return line n -- once (see below).
        A missing file fires error("can't open ..."), as on the unit."""
        self._close_fh()
        self._mode = "r"
        self._used = False
        text = self._load_text()
        self._rlines = None if text is None else text.split("\n")
        if text is None:
            self.error.emit("can't open " + self._source)

    @Slot(int, result=str)
    @Slot(result=str)
    def readopenfile(self, index=0):
        """Like the unit: ONE line per open. openforreading(); readopenfile(i) gives
        line i; another readopenfile() before opening again gives "" (so does a
        read without openforreading(), past the end, or of a file that can't open).
        A dash that reads several lines from one open shows a note once."""
        if self._mode != "r":
            self._hint("readopenfile() without openforreading() returns \"\" on the IC7")
            return ""
        if getattr(self, "_used", False):
            self._hint("only the first readopenfile() after openforreading() works on the IC7; "
                       "open again before each line")
            return ""
        self._used = True
        if self._rlines is None:
            return ""
        try:
            return self._rlines[int(index)]
        except (IndexError, ValueError):
            return ""

    _hinted = set()

    def _hint(self, what):
        key = (self._source, what)
        if key not in FileIO._hinted:
            FileIO._hinted.add(key)
            sys.stderr.write("FileIO (%s): %s\n" % (self._source or "no source", what))
            sys.stderr.flush()

    @Slot()
    def close(self):
        self._close_fh()
        self._mode = None
        self._rlines = []
        self._used = False


# ---------------------------------------------------------------------------
#  inputsdata bit map (superset across the bundled dashes).
# ---------------------------------------------------------------------------
INPUT_BITS = [
    ("Ignition",          0x01),
    ("Battery warn",      0x02),
    ("Lap marker",        0x04),
    ("Rear fog",          0x08),
    ("Main beam",         0x10),
    ("Left indicator",    0x40),
    ("Right indicator",   0x80),
    ("Brake warning",     0x100),     # the red BRK lamp (with the handbrake), not the pedal
    ("Oil warn",          0x200),
    ("Seatbelt",          0x400),
    ("Side lights",       0x800),
    ("Trip reset",        0x1000),
    ("Door open",         0x4000),
    ("Airbag",            0x8000),
    ("Traction ctrl",     0x10000),
    ("ABS",               0x20000),
    ("MIL (check engine)",0x40000),
    ("Shift light 1",     0x80000),
    ("Shift light 2",     0x100000),
    ("Shift light 3",     0x200000),
    ("Service",           0x400000),
    ("Race mode",         0x800000),
    ("Sport mode",        0x1000000),
    ("Cruise",            0x2000000),
    ("Reverse",           0x4000000),
    ("Handbrake",         0x8000000),
    ("TC off",            0x10000000),
]
# Note: the four joystick bits (up 0x20, down 0x2000, left 0x20000000,
# right 0x40000000) are intentionally not checkboxes -- they're driven by the
# Remote (D-pad) control instead.

GEARS = [("N", 0), ("1", 1), ("2", 2), ("3", 3), ("4", 4),
         ("5", 5), ("6", 6), ("7", 7), ("8", 8), ("P", 9), ("R", 10)]


_FLAT_SLIDER_STYLE = None


def _flat_slider_style():
    """Fusion style for the signal sliders on macOS. The native macOS slider
    animates its knob to each new value; when the Demo updates it ~30x/sec
    that leaves a trailing "ghost" knob. Fusion draws it in place instantly."""
    global _FLAT_SLIDER_STYLE
    if _FLAT_SLIDER_STYLE is None:
        _FLAT_SLIDER_STYLE = QStyleFactory.create("Fusion")
    return _FLAT_SLIDER_STYLE


# ---------------------------------------------------------------------------
#  A labeled slider row that reports float values (with optional scaling).
# ---------------------------------------------------------------------------
class SliderRow(QWidget):
    def __init__(self, label, lo, hi, init, scale=1.0, unit="", fmt="{:.0f}",
                 on_change=None, text=None):
        super().__init__()
        self.text = text                 # optional: value -> the shown text
        self.scale = scale
        self.fmt = fmt
        self.unit = unit
        self.on_change = on_change
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.name = QLabel(label)
        self.name.setMinimumWidth(120)
        self.slider = QSlider(Qt.Horizontal)
        if sys.platform == "darwin":
            self.slider.setStyle(_flat_slider_style())   # no ghost knob (see above)
        self.slider.setMinimum(int(lo / scale))
        self.slider.setMaximum(int(hi / scale))
        self.slider.setValue(int(init / scale))
        self.value = QLabel()
        self.value.setMinimumWidth(74)
        self.value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.slider.valueChanged.connect(self._changed)
        lay.addWidget(self.name)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.value)
        self._refresh()

    def _changed(self, _):
        self._refresh()
        if self.on_change:
            self.on_change(self.real_value())

    def real_value(self):
        return self.slider.value() * self.scale

    def set_real(self, v):
        self.slider.blockSignals(True)
        self.slider.setValue(int(round(v / self.scale)))
        self.slider.blockSignals(False)
        self._refresh()

    def set_real_max(self, real_max):
        """Set the slider's maximum in real (unscaled) units."""
        self.slider.setMaximum(int(round(real_max / self.scale)))

    def _refresh(self):
        if self.text:
            self.value.setText(self.text(self.real_value()))
            return
        txt = self.fmt.format(self.real_value())
        if self.unit:
            txt += " " + self.unit
        self.value.setText(txt)

    def setEnabled(self, on):
        self.slider.setEnabled(on)


# ---------------------------------------------------------------------------
#  Main window: QML render stage on the left, live controls on the right.
# ---------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self, data):
        super().__init__()
        self.data = data
        self.setWindowTitle("IC7 Dash Simulator")
        self.resize(1180, 620)

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # --- QML render stage -------------------------------------------
        self.view = QQuickWidget()
        self.view.setResizeMode(QQuickWidget.SizeRootObjectToView)
        eng = self.view.engine()

        # Make sure PySide6's own bundled QML modules are findable (this is
        # where Qt5Compat.GraphicalEffects lives when it is installed).
        #
        # Under PyQt5 (Qt 5) this whole dance is unnecessary: QtGraphicalEffects
        # is a native Qt 5 module and resolves automatically, and the Qt6
        # forwarding shim (which re-exports Qt5Compat) would actually shadow it
        # and fail. So we only wire up the shim on the PySide6 / Qt 6 build.
        if _BINDING == "PySide6":
            pyside_qml = _pyside_qml_dir()
            if pyside_qml:
                eng.addImportPath(pyside_qml)

            # QtGraphicalEffects shim: if the real Qt5Compat.GraphicalEffects
            # module is available, use the forwarding shim (full-fidelity
            # effects). If it is missing (e.g. a PySide6-Essentials install),
            # fall back to a self-contained no-op shim so effect-using dashes
            # (LFA) still load -- they just render without the cosmetic effect.
            stub_dir = os.path.join(QMLCOMPAT, "stub")
            if _has_qt5compat_effects():
                eng.addImportPath(QMLCOMPAT)
            elif os.path.isdir(os.path.join(stub_dir, "QtGraphicalEffects")):
                eng.addImportPath(stub_dir)
                sys.stderr.write(
                    "[dash_sim] Qt5Compat.GraphicalEffects not found -- using the "
                    "no-op effects fallback.\n  Effect-based dashes will load but "
                    "without graphical effects (e.g. the LFA needle shadow).\n  For "
                    "full-fidelity effects, install full PySide6:  pip install "
                    "PySide6\n")
            else:
                eng.addImportPath(QMLCOMPAT)   # last resort: try the forwarding shim

        eng.addImportPath(HERE)
        for d in self._dash_dirs():
            eng.addImportPath(d)
        # Expose the same data object under both names: older firmware/screens
        # bind to `rpmtest`, newer ones to `realtimedata`. Pointing both at the
        # same instance means a dash works with whichever name it references.
        self.view.rootContext().setContextProperty("rpmtest", self.data)
        self.view.rootContext().setContextProperty("realtimedata", self.data)
        # Simulated add-on hardware, published under the firmware's own names:
        # raceboxdata (Bluetooth RaceBox GPS) and tpms (tire pressures). The GPS
        # drives its course at the Speed slider / Demo speed.
        self.gps = hw_sim.RaceBoxSim(
            lambda: self.data.slip.gps_speed(), self)
        self.data.slip = self.gps.slip = wheel_slip.WheelSlip(self.data, self.gps.driving, self)
        self.tpms = hw_sim.TpmsSim(self)
        # a lap driver (GPS panel) drives speed, rpm, gear and the brake light
        self.gps.on_drive = self._on_lap_drive
        self._lap_gear, self._lap_state = 1, None
        # webcontrol: phone sound (say / beep), played here by the computer
        self.webctl = hw_sim.WebControlSim(self)
        self.webctl.listeners.append(self.gps.hear)   # a lap driver takes coaching
        # Hidden (and not published) until revealed: Shift + double-click the
        # "Dash:" label. See _toggle_hw().
        self._hw_shown = False
        self.hw_boxes = []

        stage_qml = _find_stage()
        if not os.path.isfile(stage_qml):
            sys.stderr.write(
                "\n[dash_sim] Cannot find Stage.qml.\n"
                "  Run dash_sim.py from inside the full DashSimulator folder,\n"
                "  which must contain:  qmlcompat/  and  dashes/\n"
                f"  Looked in: {QMLCOMPAT}\n\n")
        self.view.setSource(QUrl.fromLocalFile(stage_qml))
        self.view.setMinimumSize(720, 432)        # 1.5x of 480x288, keeps 5:3
        self.view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.stage = self.view.rootObject()        # may be None if Stage.qml missing
        frame = QFrame()
        frame.setStyleSheet("QFrame{background:#000;border:1px solid #2a2f3a;}")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(1, 1, 1, 1)
        fl.addWidget(self.view)
        root.addWidget(frame, 1)

        # --- Control panel ----------------------------------------------
        root.addWidget(self._build_panel(), 0)

        # --- Demo loop --------------------------------------------------
        self.demo_timer = QTimer(self)
        self.demo_timer.setInterval(33)            # ~30 fps
        self.demo_timer.timeout.connect(self._demo_tick)
        self.demo_phase = 0.0

        self.hot = hot_reload.HotReloader(self, self._on_files_changed)
        self.statusBar().setSizeGripEnabled(False)
        folder_btn = QPushButton("Open dashes folder")
        folder_btn.setFlat(True)
        folder_btn.setToolTip(DASHES_DIR)
        folder_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(DASHES_DIR)))
        front_box = QCheckBox("Show IC7 front")          # see qmlcompat/Stage.qml
        front_box.setToolTip("On: the dash as it looks in the IC7, its edges behind the window.\n"
                             "Off: the whole 800 x 480 picture.")
        front_box.setChecked(True)
        front_box.toggled.connect(
            lambda on: self.stage is not None and self.stage.setProperty("showFront", on))
        self.statusBar().addPermanentWidget(front_box)
        self.statusBar().addPermanentWidget(folder_btn)
        if PATHS.mode != "source":
            if PATHS.mode == "documents" and PATHS.note:
                # explain the fallback until the user does something else
                self.statusBar().showMessage(PATHS.note, 0)
                folder_btn.setToolTip(DASHES_DIR + "\n\n" + PATHS.note)
            else:
                self.statusBar().showMessage("Dashes folder: " + DASHES_DIR, 8000)
        moved = app_paths.move_data_files(PATHS.configs)
        if moved:
            sys.stderr.write("[dash_sim] moved %d LapTimer data file(s) from screen_configs/ "
                             "to laptimerdata/: %s\n" % (len(moved), ", ".join(sorted(moved))))
        global _library_hint_cb
        _library_hint_cb = lambda: self.statusBar().showMessage(
            "A dash tried to load a library dash from /opt/IC7/library. To test that here, "
            "run once in a terminal:  " + library_link_command(), 0)
        self.dashes = self._load_dash_list()
        self.data.set("simLibraryUrl", QUrl.fromLocalFile(DASHES_DIR).toString().rstrip("/") + "/")
        self.data.set("screensdata", sorted({os.path.basename(os.path.normpath(d["dir"]))
                                             for d in self.dashes if d.get("main")}))
        # main entries read "---GTDash---" (and are bold, below) so each
        # dash stands out from the component files listed after it
        self.dash_combo.addItems([("---%s---" % d["name"]) if d.get("main") else d["name"]
                                  for d in self.dashes])
        # Bold each folder's main entry (Foo/Foo.qml) so it stands out from the
        # component files (SettingsMenu, Theme, ...) that live beside it.
        bold = QFont(self.dash_combo.font())
        bold.setBold(True)
        for i, d in enumerate(self.dashes):
            if d.get("main"):
                self.dash_combo.setItemData(i, bold, Qt.FontRole)
        # Start on the first real dash rather than whatever file sorts first.
        default_idx = next((i for i, d in enumerate(self.dashes) if d.get("main")), 0)
        self.dash_combo.setCurrentIndex(default_idx)
        self._select_dash(default_idx)
        self._push_all()

        # Route arrow keys to the D-pad (held = bit stays set, for value ramps).
        self._key_map = {Qt.Key_Up: "up", Qt.Key_Down: "down",
                         Qt.Key_Left: "left", Qt.Key_Right: "right"}
        QApplication.instance().installEventFilter(self)

        self._fit_window()
        if "--hot" in sys.argv:                 # start with hot reload on
            self.hot_btn.setChecked(True)
        if "--smoke-test" in sys.argv:
            QTimer.singleShot(2000, self._smoke_test)

    def _fit_window(self):
        """Open large enough to show the whole control panel without scrolling,
        clamped to the available screen size, and centred."""
        body = getattr(self, "_scroll_body", None)
        # Height the control panel wants with nothing hidden: dropdown + note +
        # all the scrollable controls.
        panel_h = 24
        panel_h += self.dash_combo.sizeHint().height()
        panel_h += self.note.sizeHint().height()
        # Reserve space for the demo-speed row even though it's hidden at launch,
        # so toggling the demo on doesn't push content into a scroll.
        if getattr(self, "demo_speed_row", None) is not None:
            panel_h += self.demo_speed_row.sizeHint().height() + 6
        if body is not None:
            body.ensurePolished()
            panel_h += body.sizeHint().height()
        # The render area has its own minimum; take whichever side is taller.
        content_h = max(self.view.minimumHeight(), panel_h)
        # the dash opens at 1:1 (800 x 480 screen pixels) inside the IC7 front; the panel scrolls
        win_w, win_h = 1551, min(content_h + 56 + self.statusBar().sizeHint().height(), 731)

        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            win_w = min(win_w, avail.width() - 40)
            win_h = min(win_h, avail.height() - 60)
        self.resize(win_w, win_h)
        if screen is not None:
            fg = self.frameGeometry()
            fg.moveCenter(screen.availableGeometry().center())
            self.move(fg.topLeft())

    def eventFilter(self, obj, event):
        et = event.type()
        # Shift + double-click on the "Dash:" label shows / hides the simulated hardware
        if et == QEvent.MouseButtonDblClick and obj is getattr(self, "dash_lbl", None) \
                and event.modifiers() & Qt.ShiftModifier:
            self._toggle_hw()
            return True
        if et in (QEvent.KeyPress, QEvent.KeyRelease) and isinstance(event, QKeyEvent):
            key = event.key()
            if key == Qt.Key_F5:
                if et == QEvent.KeyPress and not event.isAutoRepeat():
                    self._reload_dash("F5")
                return True
            if key in self._key_map:
                name = self._key_map[key]
                if et == QEvent.KeyPress:
                    self._pad_press(name)
                    self.pad_buttons[name].setDown(True)
                elif not event.isAutoRepeat():
                    self._pad_release(name)
                    self.pad_buttons[name].setDown(False)
                return True   # arrow keys belong to the remote, not the sliders
        return super().eventFilter(obj, event)

    # ---- D-pad (remote) -------------------------------------------------
    # A direction's udp bit is set on press and cleared shortly after release.
    # The brief hold guarantees the QML side observes the rising edge even on a
    # very fast click (otherwise press+release can collapse into one binding
    # pass and the screen never sees the direction go high). Holding keeps the
    # bit set the whole time, so values still ramp.
    def _pad_press(self, name):
        t = self._pad_clear.get(name)
        if t is not None:
            t.stop()
        self.data.set_udp_bit(self.UDP[name], True)

    def _pad_release(self, name):
        t = self._pad_clear.get(name)
        if t is None:
            t = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(lambda n=name: self.data.set_udp_bit(self.UDP[n], False))
            self._pad_clear[name] = t
        t.start(70)   # ms; clear shortly after release

    # ---- dash discovery -------------------------------------------------
    def _dash_dirs(self):
        return [p for p in glob.glob(os.path.join(DASHES_DIR, "*")) if os.path.isdir(p)]

    def _load_dash_list(self):
        out = []
        for d in sorted(self._dash_dirs()):
            meta_path = os.path.join(d, "dash.json")
            raw = {}
            if os.path.exists(meta_path):
                with open(meta_path) as f:
                    raw = json.load(f)
            # A folder may define a single dash ("entry") or several screens
            # ("entries": [ {name, entry, ...}, ... ]) sharing the same assets.
            if "entries" in raw:
                entries = raw["entries"]
            elif "entry" in raw:
                entries = [raw]
            else:
                qmls = [os.path.basename(q) for q in sorted(glob.glob(os.path.join(d, "*.qml")))
                        if os.path.basename(q) not in ("main.qml", "capture.qml")]
                if not qmls:
                    continue
                # A "Foo_main.qml" is the full screen (it embeds the bare
                # "Foo.qml" gauge and adds the settings menu). When present,
                # those are the selectable dashes; the embedded gauge files are
                # hidden. Otherwise every .qml is its own dash.
                mains = [q for q in qmls if q.endswith("_main.qml")]
                chosen = mains if mains else qmls
                entries = [{"name": os.path.splitext(q)[0][:-5] if q.endswith("_main.qml")
                            else os.path.splitext(q)[0],
                            "entry": q} for q in chosen]
            folder = os.path.basename(os.path.normpath(d)).lower()
            group = []
            for e in entries:
                meta = dict(e)
                meta["dir"] = d
                # the folder's main entry: Foo/Foo.qml (or Foo/Foo_main.qml)
                stem = os.path.splitext(meta["entry"])[0].lower()
                meta["main"] = stem in (folder, folder + "_main")
                meta["entry_path"] = os.path.join(d, meta["entry"])
                meta.setdefault("name", os.path.splitext(meta["entry"])[0])
                meta.setdefault("rpmmax", raw.get("rpmmax", 10000))
                meta.setdefault("speedmax", raw.get("speedmax", 320))
                group.append(meta)
            # main entry first, then its components alphabetically
            group.sort(key=lambda m: (not m["main"], m["name"].lower()))
            out.extend(group)
        return out

    def _select_dash(self, idx):
        if not (0 <= idx < len(self.dashes)):
            return
        meta = self.dashes[idx]
        # rescale rpm / speed sliders to the dash's range (RPM capped at 10000)
        self.rpm.set_real_max(min(10000, meta["rpmmax"]))
        self.speed.set_real_max(meta["speedmax"])
        # Point FileIO at this dash (must happen before the dash loads, since
        # the dash creates FileIO objects during construction). All screens
        # share one screen_configs dir, mirroring the car.
        FileIO.dash_dir = meta["dir"]
        FileIO.config_dir = PATHS.configs
        url = QUrl.fromLocalFile(meta["entry_path"])
        self.webctl.clear_buttons()       # (the IC7 app clears the LAPTIMER page when the screen changes)
        if self.stage is not None:
            self._odo_late()
            self.stage.setProperty("dashSource", url)
        if getattr(self, "hot", None) is not None:
            self.hot.set_roots([meta["dir"]])   # follow the selected dash
        self.note.setText(meta.get("notes", ""))
        # Warn if the dash's QML uses ES6 'let'/'const' declarations, which the
        # IC7's QML/JS engine (Qt 5.12 QV4) does not support.
        hits = self._scan_for_let(meta["dir"])
        if hits:
            if self.isVisible():
                self._warn_unsupported_js(hits)
            else:
                # Startup: the window isn't shown and the event loop isn't
                # running yet, so a popup created now never appears. Defer it
                # until the loop starts.
                QTimer.singleShot(0, lambda h=hits: self._warn_unsupported_js(h))
        # Warn if the dash uses Qt 5-style inline GLSL shaders. This only matters
        # on the Qt 6 (PySide6) build, which can't render them; on this Qt 5
        # build they render natively, so skip the warning entirely.
        shader_hits = self._scan_for_inline_shaders(meta["dir"]) if _BINDING == "PySide6" else []
        if shader_hits:
            if self.isVisible():
                self._warn_inline_shaders(shader_hits)
            else:
                QTimer.singleShot(0, lambda h=shader_hits: self._warn_inline_shaders(h))

    # ---- packaging self-check (used by the GitHub Actions build) ------------
    def _smoke_test(self):
        """--smoke-test: verify the app can host dashes, then exit 0/1. Catches a
        packaged build that is missing a QML module the dashes rely on."""
        problems = []
        if self.stage is None:
            problems.append("Stage.qml did not load")
        elif self.stage.property("dashFailed"):
            problems.append("default dash failed to load: %s"
                            % (_RECENT_QML_MSGS[-1] if _RECENT_QML_MSGS else "?"))
        comp = QQmlComponent(self.view.engine())
        comp.setData(b"import QtQuick 2.0\nimport QtQuick.Shapes 1.0\n"
                     b"import QtGraphicalEffects 1.0\nimport FileIO 1.0\nItem {}\n",
                     QUrl.fromLocalFile(os.path.join(DASHES_DIR, "_smoke_test.qml")))
        if comp.isError():
            problems += [e.toString() for e in comp.errors()]
        sys.stderr.write("[smoke test] mode=%s dashes=%d -> %s\n" % (
            PATHS.mode, len(self.dashes), "FAIL: " + "; ".join(problems) if problems else "OK"))
        sys.stderr.flush()
        QApplication.exit(1 if problems else 0)

    # ---- hot reload ------------------------------------------------------
    # Saving any .qml/.js in the current dash's folder (while "Hot reload" is
    # on) re-loads the dash from disk. F5 reloads once, any time. The simulated
    # signals (RPM, speed, inputs...) live in the data object, so they carry
    # straight over; only the dash's own QML state (e.g. an open menu) resets.
    def _toggle_hot_reload(self, on):
        self.hot.set_enabled(on)
        idx = self.dash_combo.currentIndex()
        where = os.path.basename(self.dashes[idx]["dir"]) if 0 <= idx < len(self.dashes) else ""
        self.statusBar().showMessage(
            ("Hot reload ON \u2014 watching %s/ (save a .qml/.js to reload, F5 = reload now)" % where)
            if on else "Hot reload off", 4000)

    def _on_files_changed(self, changed):
        idx = self.dash_combo.currentIndex()
        base = self.dashes[idx]["dir"] if 0 <= idx < len(self.dashes) else ""
        names = [os.path.relpath(p, base) if base else os.path.basename(p) for p in changed]
        self._reload_dash(", ".join(names[:3]) + (" +%d" % (len(names) - 3) if len(names) > 3 else ""))

    def _toggle_hw(self):
        """Show / hide the simulated hardware. Hidden, the GPS, TPMS and phone-sound objects are
        not published (a dash sees an IC7 without them); shown, they are. The
        dash reloads so it picks up the change."""
        self._hw_shown = not self._hw_shown
        ctx = self.view.rootContext()
        if self._hw_shown:
            ctx.setContextProperty("raceboxdata", self.gps)
            ctx.setContextProperty("tpms", self.tpms)
            ctx.setContextProperty("webcontrol", self.webctl)
            # Simulate GPS starts on: tick the box quietly and pair here, so the
            # dash reloads once (below) rather than once more for the pairing
            en = self.hw_boxes[0].enable_box
            en.blockSignals(True)
            en.setChecked(True)
            en.blockSignals(False)
            self.gps.set_enabled(True)
            hw_sim.pair_mac_file(PATHS.laptimerdata)
        else:
            # GPS off without telling the dash: it is unloaded just below, and a
            # "link lost" it reacts to would run against it while it is torn down
            self.gps.blockSignals(True)
            self.hw_boxes[0].enable_box.setChecked(False)
            self.gps.blockSignals(False)
            ctx.setContextProperty("raceboxdata", None)
            ctx.setContextProperty("tpms", None)
            ctx.setContextProperty("webcontrol", None)
        for b in self.hw_boxes:
            b.setVisible(self._hw_shown)
        if self._hw_shown:
            QTimer.singleShot(0, lambda: self.hw_boxes[0].parentWidget() and
                              self._scroll_to(self.hw_boxes[0]))
        self.statusBar().showMessage("Simulated hardware %s"
                                     % ("on: GPS streaming, TPMS ready, phone sound on" if self._hw_shown else "off"), 5000)
        self._reload_dash("hardware " + ("on" if self._hw_shown else "off"))

    def _scroll_to(self, w):
        p = w.parentWidget()
        while p is not None and not isinstance(p, QScrollArea):
            p = p.parentWidget()
        if p is not None:
            p.ensureWidgetVisible(w, 0, 40)

    def _pair_gps(self):
        """Turning the GPS on pairs it like the Genie would: if no MAC is set,
        write GPS_MAC_Address.txt (dashes read it on load), then reload."""
        if hw_sim.pair_mac_file(PATHS.laptimerdata):
            self.statusBar().showMessage(
                "GPS paired: wrote laptimerdata/GPS_MAC_Address.txt (%s)" % hw_sim.SIM_MAC, 8000)
            self._reload_dash("GPS paired")

    # ---- odometer as the unit gives it ------------------------------------
    _odo_hold = False
    _odo_gen = 0

    def _odo_value(self):
        """The car's odometer (tenths of a km): the Demo's running total, else the slider."""
        if self.demo_timer.isActive():
            return int(self._demo_odo)
        return int(self.odo.real_value())

    def _odo_late(self):
        """On the unit a dash loads with odometer0data 0; the real value arrives about
        1.5 s later (GARW Genie's ServiceReminder waits for it)."""
        self._odo_gen += 1
        gen = self._odo_gen
        self._odo_hold = True
        self.data.set("odometer0data", 0)

        def arrive():
            if gen == self._odo_gen:
                self._odo_hold = False
                self.data.set("odometer0data", self._odo_value())
        QTimer.singleShot(1500, arrive)

    def _odo_slid(self, x):
        if not self._odo_hold:
            self.data.set("odometer0data", int(x))
        box = getattr(self, "service_box", None)
        if box is not None:
            box.refresh()

    def _set_odo(self, tenths):
        """Set the odometer exactly (the service panel)."""
        tenths = max(0, int(tenths))
        self.odo.set_real(tenths)
        if self.demo_timer.isActive():
            self._demo_odo = float(tenths)
        if not self._odo_hold:
            self.data.set("odometer0data", tenths)

    def _ignition(self, why="ignition cycle"):
        self._reload_dash(why)

    def _reload_dash(self, why=""):
        idx = self.dash_combo.currentIndex()
        if self.stage is None or not (0 <= idx < len(self.dashes)):
            return
        url = QUrl.fromLocalFile(self.dashes[idx]["entry_path"])
        del _RECENT_QML_MSGS[:]          # collect only this reload's errors
        # 1) unload the running dash so nothing references its compiled QML ...
        self.webctl.clear_buttons()
        self.stage.setProperty("dashSource", QUrl())
        # 2) ... let the event loop actually delete it, then drop the stale
        #    compiled types (incl. child components) and load fresh from disk.
        QTimer.singleShot(50, lambda: self._finish_reload(url, why))

    def _finish_reload(self, url, why):
        eng = self.view.engine()
        # make sure the unloaded dash is really gone before trimming the cache
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        eng.collectGarbage()
        eng.trimComponentCache()        # NOT clearComponentCache: that would also
                                        # break Stage.qml's own live bindings
        self._odo_late()
        self.stage.setProperty("dashSource", url)
        failed = bool(self.stage.property("dashFailed"))
        stamp = __import__("time").strftime("%H:%M:%S")
        if failed:
            import re
            located = [m for m in _RECENT_QML_MSGS if re.search(r"\.(qml|js):\d+", m)]
            first = (located or _RECENT_QML_MSGS or ["see the console / log"])[0]
            dash_url = QUrl.fromLocalFile(self.dashes[self.dash_combo.currentIndex()]["dir"]).toString()
            msg = "%s  Reload FAILED (%s): %s" % (stamp, why or "manual",
                                                  first.replace(dash_url + "/", ""))
        else:
            msg = "%s  Reloaded%s" % (stamp, (" \u2014 " + why) if why else "")
            hits = self._scan_for_let(self.dashes[self.dash_combo.currentIndex()]["dir"])
            if hits:
                msg += "   \u26a0 uses let/const (won't run on the IC7)"
        self.statusBar().showMessage(msg, 0 if failed else 6000)
        sys.stderr.write("[hot reload] %s\n" % msg)
        sys.stderr.flush()

    # ---- IC7 compatibility checks --------------------------------------
    def _scan_for_let(self, dash_dir):
        """Find ES6 'let'/'const' declarations in the dash's QML files. Returns a
        list of (relative_path, line_number, keyword, line_text). Skips line
        comments and matches inside string literals to avoid false positives."""
        import re
        pat = re.compile(r"\b(let|const)\s+[A-Za-z_$\[{]")
        hits = []
        for root_, _dirs, files in os.walk(dash_dir):
            for fn in files:
                if not fn.lower().endswith(".qml"):
                    continue
                fp = os.path.join(root_, fn)
                try:
                    with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                        for n, line in enumerate(fh, 1):
                            code = line.split("//", 1)[0]      # drop line comments
                            for m in pat.finditer(code):
                                before = code[:m.start()]
                                # crude: inside a string if an odd number of
                                # unescaped quotes precede the match
                                dq = before.count('"') - before.count('\\"')
                                sq = before.count("'") - before.count("\\'")
                                if dq % 2 == 0 and sq % 2 == 0:
                                    hits.append((os.path.relpath(fp, dash_dir),
                                                 n, m.group(1), line.strip()))
                except OSError:
                    pass
        return hits

    def _warn_unsupported_js(self, hits):
        kinds = sorted({kw for _rel, _ln, kw, _text in hits})
        quoted = " and ".join("'%s'" % k for k in kinds)   # 'const' / 'let' and 'const'
        msg = ("This code is using %s instead of var declarations which is "
               "unsupported on the IC7 hardware. Please update the code to use "
               "'var' declarations." % quoted)
        sys.stderr.write("\n[IC7 compatibility] " + msg + "\n")
        for rel, ln, kw, text in hits:
            sys.stderr.write("    %s:%d   (%s)  %s\n" % (rel, ln, kw, text))
        sys.stderr.flush()
        detail = "\n".join("%s : line %d  (%s)\n    %s" % (rel, ln, kw, text)
                           for rel, ln, kw, text in hits)
        box = getattr(self, "_js_warn_box", None)
        if box is not None:
            box.close()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Unsupported QML/JS on IC7")
        box.setText(msg)
        box.setDetailedText(detail)
        box.setStandardButtons(QMessageBox.Ok)
        box.setModal(False)
        box.show()
        self._js_warn_box = box

    def _scan_for_inline_shaders(self, dash_dir):
        """Detect Qt 5-style inline GLSL ShaderEffects. Qt 6 (this simulator)
        can't render those -- it needs shaders precompiled to .qsb -- while the
        car's Qt 5.12 renders them fine. Returns [(relative_path, line_no)]."""
        hits = []
        for root_, _dirs, files in os.walk(dash_dir):
            for fn in files:
                if not fn.lower().endswith(".qml"):
                    continue
                fp = os.path.join(root_, fn)
                try:
                    with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                        text = fh.read()
                except OSError:
                    continue
                if "ShaderEffect" not in text:
                    continue
                # Qt 6 assigns a .qsb URL to fragmentShader/vertexShader; Qt 5
                # assigns inline GLSL source. Inline GLSL (no .qsb) = unsupported.
                looks_glsl = any(k in text for k in (
                    "gl_FragColor", "qt_TexCoord0", "void main", "varying ",
                    "uniform lowp", "uniform highp", "uniform mediump"))
                if looks_glsl and ".qsb" not in text:
                    ln = 0
                    for n, line in enumerate(text.splitlines(), 1):
                        if "fragmentShader:" in line or "vertexShader:" in line:
                            ln = n
                            break
                    hits.append((os.path.relpath(fp, dash_dir), ln))
        return hits

    def _warn_inline_shaders(self, hits):
        msg = ("This dash uses inline GLSL shaders (Qt 5 style). The IC7 hardware "
               "(Qt 5.12) renders these, but this simulator runs on Qt 6, which "
               "requires shaders precompiled to .qsb -- so the ShaderEffect "
               "elements won't appear here. The rest of the dash still renders "
               "normally; test shader-based screens on the hardware.")
        sys.stderr.write("\n[IC7 compatibility] " + msg + "\n")
        for rel, ln in hits:
            sys.stderr.write("    %s%s\n" % (rel, (":%d" % ln) if ln else ""))
        sys.stderr.flush()
        detail = "\n".join(("%s : line %d" % (rel, ln)) if ln else rel
                           for rel, ln in hits)
        box = getattr(self, "_shader_warn_box", None)
        if box is not None:
            box.close()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Shader not supported in simulator")
        box.setText(msg)
        box.setDetailedText(detail)
        box.setStandardButtons(QMessageBox.Ok)
        box.setModal(False)
        box.show()
        self._shader_warn_box = box

    # ---- control panel widgets -----------------------------------------
    def _build_panel(self):
        PANEL_W = 410
        panel = QWidget()
        panel.setFixedWidth(PANEL_W)          # fixed, not max: nothing renegotiates
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        # dash selector + demo toggle
        top = QHBoxLayout()
        self.dash_lbl = QLabel("Dash:")
        top.addWidget(self.dash_lbl)
        self.dash_combo = QComboBox()
        self.dash_combo.currentIndexChanged.connect(self._on_dash_changed)
        top.addWidget(self.dash_combo, 1)
        self.demo_btn = QPushButton("\u25b6  Demo")
        self.demo_btn.setCheckable(True)
        self.demo_btn.toggled.connect(self._toggle_demo)
        top.addWidget(self.demo_btn)
        self.hot_btn = QPushButton("\u27f3  Hot reload")
        self.hot_btn.setCheckable(True)
        self.hot_btn.setToolTip("Watch this dash's folder: saving a .qml/.js file "
                                "reloads the dash live.\nF5 reloads once at any time.")
        self.hot_btn.toggled.connect(self._toggle_hot_reload)
        top.addWidget(self.hot_btn)
        outer.addLayout(top)

        # demo speed (0 .. 2x) with a perceptual (quadratic) response: the slow
        # end gets most of the slider travel (fine control), so the 0.15x default
        # sits at a natural position rather than jammed against the left. 2x is
        # still reachable at the far right.
        self.DEMO_SPEED_MAX = 2.0
        self.demo_speed = 0.15
        self.demo_speed_row = QWidget()
        sp = QHBoxLayout(self.demo_speed_row)
        sp.setContentsMargins(0, 0, 0, 0)
        sp.addWidget(QLabel("Demo speed"))
        self.demo_speed_slider = QSlider(Qt.Horizontal)
        self.demo_speed_slider.setMinimum(0)
        self.demo_speed_slider.setMaximum(1000)
        self.demo_speed_slider.setSingleStep(5)
        self.demo_speed_slider.setPageStep(25)
        self.demo_speed_slider.setValue(self._demo_speed_to_pos(0.15))
        self.demo_speed_lbl = QLabel("0.15\u00d7")
        self.demo_speed_lbl.setFixedWidth(46)
        self.demo_speed_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def _on_demo_speed(pos):
            self.demo_speed = round(self.DEMO_SPEED_MAX * (pos / 1000.0) ** 2, 3)
            self.demo_speed_lbl.setText(("%g" % self.demo_speed) + "\u00d7")
        self.demo_speed_slider.valueChanged.connect(_on_demo_speed)
        sp.addWidget(self.demo_speed_slider, 1)
        sp.addWidget(self.demo_speed_lbl)
        self.demo_modes = QCheckBox("Modes")
        self.demo_modes.setToolTip("On: the Demo switches Sport and Race mode on and off.\n"
                                   "Off: they stay as ticked in the Inputs panel.")
        self.demo_modes.setChecked(True)
        sp.addWidget(self.demo_modes)
        self.demo_speed_row.setVisible(False)     # only while demo runs
        outer.addWidget(self.demo_speed_row)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setFixedWidth(PANEL_W - 6)  # fixed width -> deterministic wrap height
        self.note.setStyleSheet("color:#8a93a3;font-size:11px;")
        outer.addWidget(self.note)

        # scrollable controls
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        # Always reserve the vertical scrollbar and never show a horizontal one.
        # If the bar could appear/disappear it would change the content width,
        # which (with word-wrapping anywhere) can drive an endless relayout
        # "shake" -- pinning it removes that whole failure mode.
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 4, 0)

        # --- analog group ---
        g_an = QGroupBox("Analog signals")
        gv = QVBoxLayout(g_an)
        gv.setSpacing(2)
        gv.setContentsMargins(8, 4, 8, 4)
        self.rpm   = SliderRow("RPM", 0, 10000, 900, scale=5, unit="rpm",
                               on_change=lambda x: self.data.set("rpmdata", x))
        self.speed = SliderRow("Speed", 0, 320, 0, scale=1, unit="km/h",
                               on_change=lambda x: self.data.set("speeddata", x))
        self.fuel  = SliderRow("Fuel", 0, 100, 60, scale=1, unit="%",
                               on_change=lambda x: self.data.set("fueldata", x))
        self.batt  = SliderRow("Battery", 8.0, 16.0, 13.8, scale=0.1, unit="V",
                               fmt="{:.1f}",
                               on_change=lambda x: self.data.set("batteryvoltagedata", x))
        self.water = SliderRow("Coolant", 0, 140, 80, scale=1, unit="\u00b0C",
                               on_change=lambda x: self.data.set("watertempdata", x))
        self.oilt  = SliderRow("Oil temp", 0, 160, 90, scale=1, unit="\u00b0C",
                               on_change=lambda x: self.data.set("oiltempdata", x))
        self.oilp  = SliderRow("Oil press", 0.0, 10.0, 4.0, scale=0.1, unit="bar",
                               fmt="{:.1f}",
                               on_change=lambda x: self.data.set("oilpressuredata", x))
        self.o2    = SliderRow("O2 sensor", 0.70, 1.30, 1.00, scale=0.01, unit="\u03bb",
                               fmt="{:.2f}",
                               on_change=lambda x: self.data.set("o2data", x))
        for w in (self.rpm, self.speed, self.fuel, self.batt,
                  self.water, self.oilt, self.oilp, self.o2):
            gv.addWidget(w)
        # gear selector
        gr = QHBoxLayout()
        gr.addWidget(QLabel("Gear"))
        self.gear = QComboBox()
        for label, _ in GEARS:
            self.gear.addItem(label)
        self.gear.currentIndexChanged.connect(
            lambda i: self.data.set("geardata", GEARS[i][1]))
        gr.addWidget(self.gear, 1)
        gv.addLayout(gr)
        v.addWidget(g_an)
        self.analog_rows = [self.rpm, self.speed, self.fuel, self.batt,
                            self.water, self.oilt, self.oilp, self.o2]

        # --- inputs group ---
        g_in = QGroupBox("Inputs  (inputsdata bit flags)")
        ig = QGridLayout(g_in)
        ig.setContentsMargins(8, 4, 8, 4)
        ig.setHorizontalSpacing(6)
        ig.setVerticalSpacing(2)
        self.input_boxes = {}
        for n, (label, mask) in enumerate(INPUT_BITS):
            cb = QCheckBox(label)
            cb.toggled.connect(lambda on, m=mask: self._on_input(m, on))
            self.input_boxes[mask] = cb
            ig.addWidget(cb, n // 2, n % 2)
        self.input_boxes[0x01].setChecked(True)   # ignition on by default
        v.addWidget(g_in)

        # --- ECU ASCII text (canasciidata) ---
        # Free-text the ECU pushes to the cluster; screens read it from
        # rpmtest/realtimedata.canasciidata. Type here to drive it live.
        g_txt = QGroupBox("ECU text  (canasciidata)")
        tv = QVBoxLayout(g_txt)
        self.canascii_edit = QLineEdit()
        self.canascii_edit.setPlaceholderText("Type text to display on canasciidata\u2026")
        self.canascii_edit.setMaxLength(64)
        self.canascii_edit.textChanged.connect(
            lambda s: self.data.set("canasciidata", s))
        tv.addWidget(self.canascii_edit)
        v.addWidget(g_txt)

        # --- remote / D-pad ---
        # Settings screens (the *_main.qml) are driven by a remote. The four
        # directions arrive as udp_packetdata bits (up=0x01 down=0x02 left=0x04
        # right=0x08), which the screens read as their joystick inputs. Buttons
        # are momentary: the bit stays set while held, so holding a direction
        # ramps a value just like the real remote. Arrow keys work too.
        g_pad = QGroupBox("Remote (D-pad)")
        pv = QVBoxLayout(g_pad)
        pv.setContentsMargins(6, 2, 6, 4)
        pv.setSpacing(3)
        hint = QLabel("Up opens menu \u00b7 Up/Down change \u00b7 Left/Right move \u00b7 "
                      "hold to ramp (arrow keys too)")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#8a93a3;font-size:10px;")
        pv.addWidget(hint)
        grid = QGridLayout()
        grid.setSpacing(2)
        self.UDP = {"up": 0x01, "down": 0x02, "left": 0x04, "right": 0x08}
        self.pad_buttons = {}
        self._pad_clear = {}        # per-direction "release" timers
        def mkpad(label, key, r, c):
            b = QPushButton(label)
            b.setFixedSize(40, 26)
            b.setAutoRepeat(False)
            b.pressed.connect(lambda k=key: self._pad_press(k))
            b.released.connect(lambda k=key: self._pad_release(k))
            grid.addWidget(b, r, c)
            self.pad_buttons[key] = b
        mkpad("\u25b2", "up", 0, 1)
        mkpad("\u25c0", "left", 1, 0)
        mkpad("\u25b6", "right", 1, 2)
        mkpad("\u25bc", "down", 2, 1)
        wrap = QHBoxLayout(); wrap.addStretch(1); wrap.addLayout(grid); wrap.addStretch(1)
        pv.addLayout(wrap)
        v.addWidget(g_pad)

        # --- odometer / trip ---
        g_od = QGroupBox("Odometer / trip")
        ov = QVBoxLayout(g_od)
        ov.setSpacing(2)
        ov.setContentsMargins(8, 4, 8, 4)
        # odometer0data is tenths of a km (a dash shows odometer0data / 10 km)
        self.odo  = SliderRow("Odometer", 0, 5000000, 42000, scale=1,
                              text=lambda x: "{:,.0f} km".format(x / 10.0),
                              on_change=self._odo_slid)
        self.odo.value.setMinimumWidth(90)
        self.trip = SliderRow("Trip", 0, 9999, 123, scale=1, unit="",
                              on_change=lambda x: self.data.set("tripmileage0data", int(x) * 10))
        ov.addWidget(self.odo)
        ov.addWidget(self.trip)
        v.addWidget(g_od)
        self.analog_rows += [self.odo, self.trip]

        # --- GARW Genie's service list on the unit (/opt/IC7/service.txt) ---
        self.service_box = service_sim.service_group(
            os.path.join(os.path.dirname(os.path.normpath(PATHS.configs)), IC7_FOLDER),
            get_odo=lambda: self.data._v["odometer0data"] if not self._odo_hold else self._odo_value(),
            set_odo=self._set_odo, ignition=self._ignition)
        v.addWidget(self.service_box)

        # --- simulated hardware: GPS (RaceBox), TPMS, phone sound and the LAPTIMER page ---
        self.hw_boxes = [hw_sim.gps_group(self.gps, on_enable=self._pair_gps),
                         hw_sim.tpms_group(self.tpms),
                         hw_sim.sound_group(self.webctl),
                         hw_sim.laptimer_group(self.webctl)]
        for b in self.hw_boxes:
            b.setVisible(False)
            v.addWidget(b)

        # reset
        reset = QPushButton("Reset to idle")
        reset.clicked.connect(self._reset)
        v.addWidget(reset)
        v.addStretch(1)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self._scroll_body = body
        return panel

    # ---- events --------------------------------------------------------
    def _on_dash_changed(self, idx):
        self._select_dash(idx)

    def _on_input(self, mask, on):
        self.data.set_bit(mask, on)
        # "Trip reset" (0x1000): zero the trip meter when the input is asserted,
        # the way the car's firmware would. The simulator owns tripmileage0data
        # (the dash only displays it), so the reset has to happen here.
        if mask == 0x1000 and on:
            self.data.set("tripmileage0data", 0)
            self.trip.set_real(0)
            self._demo_trip = 0.0      # keep a running demo counting up from 0
        # "Ignition" (0x01): turning the key off stops the engine (rpm and oil
        # pressure fall to zero); turning it on starts it at idle. This makes the
        # engine-off state visible even on dashes that don't gate on the bit, and
        # stacks with the shutdown animations on dashes that do.
        elif mask == 0x01:
            if on:
                self.rpm.set_real(900);  self.data.set("rpmdata", 900)
                self.oilp.set_real(4.0); self.data.set("oilpressuredata", 4.0)
            else:
                self.rpm.set_real(0);    self.data.set("rpmdata", 0)
                self.oilp.set_real(0);   self.data.set("oilpressuredata", 0)

    def _reset(self):
        if self.demo_btn.isChecked():
            self.demo_btn.setChecked(False)
        self.rpm.set_real(900)
        self.speed.set_real(0)
        self.fuel.set_real(60)
        self.batt.set_real(13.8)
        self.water.set_real(80)
        self.oilt.set_real(90)
        self.oilp.set_real(4.0)
        self.o2.set_real(1.0)
        self.gear.setCurrentIndex(0)
        for mask, cb in self.input_boxes.items():
            cb.setChecked(mask == 0x01)
        self.canascii_edit.clear()
        self._push_all()

    def _push_all(self):
        self.data.set("rpmdata", self.rpm.real_value())
        self.data.set("speeddata", self.speed.real_value())
        self.data.set("fueldata", self.fuel.real_value())
        self.data.set("batteryvoltagedata", self.batt.real_value())
        self.data.set("watertempdata", self.water.real_value())
        self.data.set("oiltempdata", self.oilt.real_value())
        self.data.set("oilpressuredata", self.oilp.real_value())
        self.data.set("o2data", self.o2.real_value())
        self.data.set("geardata", GEARS[self.gear.currentIndex()][1])
        if not self._odo_hold:
            self.data.set("odometer0data", int(self.odo.real_value()))
        self.data.set("tripmileage0data", int(self.trip.real_value()) * 10)

    # ---- demo loop -----------------------------------------------------
    def _demo_speed_to_pos(self, speed):
        """Slider position (0..1000) for a given speed, inverting the quadratic
        response used by the demo-speed slider."""
        import math
        return int(round(1000 * math.sqrt(max(0.0, speed) / self.DEMO_SPEED_MAX)))

    def _toggle_demo(self, on):
        self.demo_speed_row.setVisible(on)
        for w in self.analog_rows:
            w.setEnabled(not on)
        self.gear.setEnabled(not on)
        self.demo_btn.setText("\u25a0  Stop" if on else "\u25b6  Demo")
        if on:
            # ensure engine is "on" for the show
            self.input_boxes[0x01].setChecked(True)
            # start at the default 0.15x playback speed
            self.demo_speed_slider.setValue(self._demo_speed_to_pos(0.15))
            # start the odometer/trip accumulators from their current values
            self._demo_odo  = float(self.data._v["odometer0data"])
            self._demo_trip = float(self.data._v["tripmileage0data"])
            self.demo_phase = 0.0
            self.demo_timer.start()
        else:
            self.demo_timer.stop()
            # turn every demo-driven input back off (leave ignition on)
            for _label, m in INPUT_BITS:
                if m != 0x01 and (self.demo_modes.isChecked() or m not in (0x800000, 0x1000000)):
                    self._demo_input(m, False)

    def _demo_tick(self):
        import math
        self.demo_phase += 0.012 * self.demo_speed
        t = self.demo_phase % 1.0          # 0..1 over the cycle

        # ---- drive cycle -------------------------------------------------
        # Stopped in N -> launch and upshift at varied, realistic shift points
        # (well below redline) -> cruise in top gear -> brake with rev-matched
        # downshifts -> stop in N. Speed is the "truth" and rpm = speed x the
        # current gear's ratio, so every shift moves rpm by the real ratio step.
        # The demo never selects R.
        redline  = self.rpm.slider.maximum() * self.rpm.scale
        speedmax = self.speed.slider.maximum() * self.speed.scale
        vmax     = speedmax * 0.92
        idle     = 800 if redline >= 4000 else redline * 0.12
        reach    = [0.20, 0.34, 0.50, 0.70, 0.95, 1.30]   # share of vmax each gear hits AT redline
        n_gears  = len(reach)
        upshift  = [0.78, 0.84, 0.72, 0.80, 0.68]         # shift points (x redline), varied
        down_at  = 0.30                                   # downshift below this (x redline)
        v_peak, v_cruise = 0.80, 0.62                     # shares of vmax

        def rpm_in(g, v):
            return redline * v / reach[g - 1]

        T_STOP, T_ACC, T_CRUISE, T_DEC = 0.06, 0.50, 0.72, 0.97
        phase = "stop"
        if t < T_STOP or t >= T_DEC:
            v = 0.0
        elif t < T_ACC:
            u = (t - T_STOP) / (T_ACC - T_STOP)
            v = v_peak * (1.0 - (1.0 - u) ** 1.7)         # strong pull that tapers off
            phase = "accel"
        elif t < T_CRUISE:
            u = (t - T_ACC) / (T_CRUISE - T_ACC)
            e = min(1.0, u * 3.0)
            v = (v_peak + (v_cruise - v_peak) * e * e * (3 - 2 * e)
                 + math.sin(u * math.pi * 4) * 0.008)
            phase = "cruise"
        else:
            u = (t - T_CRUISE) / (T_DEC - T_CRUISE)
            v = v_cruise * (1.0 - u * u * (3 - 2 * u))
            phase = "decel"

        if v <= 0.02:
            gear, rpm = 0, idle                           # N: stopped, clutch in
        elif phase == "accel":
            gear = n_gears
            for g in range(1, n_gears):
                if rpm_in(g, v) < upshift[g - 1] * redline:
                    gear = g
                    break
            rpm = rpm_in(gear, v)
            if gear == 1:                                 # clutch slip off the line
                rpm = max(rpm, idle + (0.32 * redline - idle) * min(1.0, v / 0.05))
        elif phase == "decel":
            gear = 1
            for g in range(n_gears, 0, -1):
                if rpm_in(g, v) >= down_at * redline:
                    gear = g
                    break
            rpm = rpm_in(gear, v)
        else:
            gear = n_gears
            rpm = rpm_in(gear, v) * (1.0 + math.sin(self.demo_phase * 9.0) * 0.015)
        rpm   = max(idle, min(rpm, redline * 0.9))
        speed = v * vmax
        shift_prog = (rpm / (upshift[gear - 1] * redline)
                      if phase == "accel" and 1 <= gear < n_gears else 0.0)
        # A lap driver on the simulated GPS owns speed, rpm, gear and braking
        if self.gps.driving() and self._lap_state:
            speed, rpm, gear, braking, shift_prog = self._lap_state
            phase = "decel" if braking else "accel"

        # Round display values to whole numbers (the dashes show these directly,
        # so raw floats would render as ugly long decimals).
        rpm   = round(rpm)
        speed = round(speed)
        # coolant: warm up, then ride around operating temp with load + a slow
        # oscillation (so it visibly moves up and down rather than pinning).
        warm  = min(1.0, self.demo_phase / 2.5)
        water = round(45 + warm * 40 + math.sin(self.demo_phase * 1.3) * 5 + (rpm / 8000) * 3)
        water = max(40, min(108, water))
        fuel  = round(max(8.0, 60.0 - (self.demo_phase * 3) % 55))
        oilp  = round(1.8 + (rpm / 8000) * 3.2, 1)        # bar: ~1.8 idle .. ~5.0
        oilt  = round(min(110.0, 70 + self.demo_phase * 12))
        # battery: alternator output rises with rpm and oscillates with load.
        batt  = round(13.6 + (rpm / 8000) * 0.7 + math.sin(self.demo_phase * 2.1) * 0.3, 1)
        batt  = max(12.5, min(15.0, batt))
        # odometer / trip: accumulate distance from the current speed.
        self._demo_odo  += speed * 0.05
        self._demo_trip += speed * 0.05
        odo  = int(self._demo_odo)
        trip = int(self._demo_trip)
        # O2 sensor: closed-loop lambda swing rich<->lean around stoich (1.00)
        o2v  = round(max(0.80, min(1.20, 1.0 + math.sin(self.demo_phase * 8.0) * 0.12)), 2)

        self.data.set("rpmdata", rpm)
        self.data.set("speeddata", speed)
        self.data.set("geardata", gear)
        self.data.set("watertempdata", water)
        self.data.set("fueldata", fuel)
        self.data.set("oilpressuredata", oilp)
        self.data.set("oiltempdata", oilt)
        self.data.set("batteryvoltagedata", batt)
        if not self._odo_hold:
            self.data.set("odometer0data", odo)
        self.data.set("tripmileage0data", trip)
        self.data.set("o2data", o2v)

        # ---- inputs: a startup lamp-test flash + contextual toggles ----------
        blink        = int(self.demo_phase * 4) % 2 == 0
        # (a lap driver on the simulated GPS is out on track: no key-on lamp test,
        #  and the parked-car lamps - handbrake, door, seatbelt - stay off)
        driving      = self.gps.driving()
        lamp         = t < 0.10 and not driving       # key-on self-test each cycle
        night        = 0.30 < t < 0.62               # lights-on stretch
        hard_accel   = phase == "accel" and rpm > 0.6 * redline
        near_redline = shift_prog > 0.90             # approaching the shift point

        # indicators / lights
        self._demo_input(0x40,       blink and t < 0.25)            # left indicator
        self._demo_input(0x80,       blink and 0.55 < t < 0.80)     # right indicator
        self._demo_input(0x10,       night)                         # main beam
        self._demo_input(0x800,      night or lamp)                 # side lights
        self._demo_input(0x08,       night)                         # rear fog
        # braking / traction (the brake and ABS inputs are warning lamps: lamp test only)
        self._demo_input(0x100,      lamp)                          # brake warning
        self._demo_input(0x20000,    lamp)                          # ABS warning
        self._demo_input(0x10000,    hard_accel or lamp)            # traction ctrl
        self._demo_input(0x10000000, (0.62 < t < 0.90) or lamp)     # TC off
        # occupant / access (on at key-on, then settle as the car sets off)
        self._demo_input(0x400,      lamp or (t < 0.15 and not driving))   # seatbelt
        self._demo_input(0x4000,     lamp or (t < 0.06 and not driving))   # door open
        self._demo_input(0x8000000,  lamp or (t < 0.06 and not driving))   # handbrake
        self._demo_input(0x4000000,  False)                         # reverse: never in the demo
        # warning lamps -- only during the self-test, so the drive looks healthy
        self._demo_input(0x02,       lamp)                          # battery warn
        self._demo_input(0x200,      lamp)                          # oil warn
        self._demo_input(0x8000,     lamp)                          # airbag
        self._demo_input(0x40000,    lamp)                          # MIL
        self._demo_input(0x04,       lamp)                          # lap marker
        self._demo_input(0x400000,   lamp)                          # service
        self._demo_input(0x1000,     lamp)                          # trip reset
        # drive-mode flags cycle through the run (or stay as ticked in the Inputs panel)
        if self.demo_modes.isChecked():
            self._demo_input(0x1000000,  0.20 < t < 0.45)           # sport mode
            self._demo_input(0x800000,   0.62 < t < 0.90)           # race mode
        self._demo_input(0x2000000,  0.45 < t < 0.62)               # cruise
        # shift lights climb as revs approach redline
        self._demo_input(0x80000,    near_redline)                  # shift 1
        self._demo_input(0x100000,   shift_prog > 0.95)                  # shift 2
        self._demo_input(0x200000,   shift_prog > 0.98)                  # shift 3

        # Mirror the whole control panel so the UI tracks the demo live: every
        # analog slider follows its value, the gear box follows, and the input
        # checkboxes above flip on/off as the demo toggles them.
        self.rpm.set_real(rpm)
        self.speed.set_real(speed)
        self.fuel.set_real(fuel)
        self.batt.set_real(batt)
        self.water.set_real(water)
        self.oilt.set_real(oilt)
        self.oilp.set_real(oilp)
        self.o2.set_real(o2v)
        self.odo.set_real(odo)
        self.trip.set_real(trip / 10.0)        # trip slider value = data / 10
        self.gear.blockSignals(True)
        self.gear.setCurrentIndex(gear if 0 <= gear < self.gear.count() else 0)
        self.gear.blockSignals(False)

    def _on_lap_drive(self, kmh, pedal):
        """The GPS panel's lap driver moved the car: speed, gear (up- and
        downshifts), rpm and shift lights follow it. (Not the brake input:
        on the IC7 that's the brake warning lamp, not the pedal.) While the Demo
        runs, it applies these along with everything else it animates."""
        redline = self.rpm.slider.maximum() * self.rpm.scale
        vmax = self.speed.slider.maximum() * self.speed.scale * 0.92
        idle = 800 if redline >= 4000 else redline * 0.12
        reach = [0.20, 0.34, 0.50, 0.70, 0.95, 1.30]      # as the Demo's gearbox

        def rpm_in(g):
            return redline * (kmh / vmax) / reach[g - 1]
        g = self._lap_gear
        if pedal == "on" and g < len(reach) and rpm_in(g) > 0.86 * redline:
            g += 1
        while g > 1 and rpm_in(g) < 0.45 * redline and rpm_in(g - 1) < 0.85 * redline:
            g -= 1
        self._lap_gear = g
        rpm = max(idle, min(rpm_in(g), 0.95 * redline))
        shift_prog = rpm / (0.86 * redline) if pedal == "on" and g < len(reach) else 0.0
        self._lap_state = (round(kmh), round(rpm), g, pedal == "brake", shift_prog)
        if self.demo_timer.isActive():
            return
        speed, rpm, gear, braking, shift_prog = self._lap_state
        self.data.set("speeddata", speed)
        self.data.set("rpmdata", rpm)
        self.data.set("geardata", gear)
        self._demo_input(0x80000, shift_prog > 0.90)         # shift lights
        self._demo_input(0x100000, shift_prog > 0.95)
        self._demo_input(0x200000, shift_prog > 0.98)
        self.speed.set_real(speed)
        self.rpm.set_real(rpm)
        self.gear.blockSignals(True)
        self.gear.setCurrentIndex(gear if 0 <= gear < self.gear.count() else 0)
        self.gear.blockSignals(False)

    def _demo_input(self, mask, on):
        """Set an inputsdata bit AND reflect it on its checkbox (without
        re-triggering the checkbox's own handler)."""
        on = bool(on)
        cb = self.input_boxes.get(mask)
        if cb is not None and cb.isChecked() != on:
            cb.blockSignals(True)
            cb.setChecked(on)
            cb.blockSignals(False)
        self.data.set_bit(mask, on)


_RECENT_QML_MSGS = []      # last few messages, so a failed hot reload can show them


def _qt_message_filter(mode, ctx, msg):
    # Some dashes read rpmtest.<field> / realtimedata.<field> without a null
    # guard. While a dash is being (re)instantiated by the Loader, those bindings
    # fire once before the context property resolves, emitting a harmless
    # TypeError that immediately re-evaluates correctly. Drop only those
    # transients; pass the rest through so real errors stay visible.
    transient = (
        ("Cannot read property" in msg and ("of null" in msg or "of undefined" in msg))
        or "Unable to assign [undefined]" in msg
    )
    if transient:
        return
    # Qt 6 can't load Qt 5-style inline GLSL ShaderEffects; the dash-selection
    # code shows a single clear popup about this, so drop the raw driver spam.
    shader_noise = (
        "Failed to deserialize QShader" in msg
        or "shader preparation failed" in msg
        or "Failed to find shader" in msg
        or ("ShaderEffect:" in msg and "does not have a matching property" in msg)
    )
    if shader_noise:
        return
    _RECENT_QML_MSGS.append(msg)
    _note_library_miss(msg)
    del _RECENT_QML_MSGS[:-20]
    stream = sys.stderr
    if stream is None:          # windowed build without a log: nowhere to write
        return
    stream.write(msg + "\n")
    stream.flush()


def main():
    qInstallMessageHandler(_qt_message_filter)
    # QML_XHR_ALLOW_FILE_READ is set at import time (top of this file).
    # Qt picks the native scene-graph backend per OS (Metal on macOS, D3D on
    # Windows, OpenGL on Linux). If a machine has flaky GPU drivers, set the
    # env var QT_QUICK_BACKEND=software before launching (see README).
    app = QApplication(sys.argv)
    app.setApplicationName("IC7 Dash Simulator")
    app_paths.macos_no_app_nap()      # macOS: timers keep full speed behind other windows
    app.setFont(QFont(app.font().family(), 10))
    # Register the FileIO type so dash screens can `import FileIO 1.0`.
    qmlRegisterType(FileIO, "FileIO", 1, 0, "FileIO")
    data = DashData()
    win = MainWindow(data)
    win.show()
    _run = getattr(app, "exec", None) or app.exec_   # PyQt5<5.15 uses exec_()
    sys.exit(_run())


if __name__ == "__main__":
    main()
