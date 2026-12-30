"""GARW Genie's service list (/opt/IC7/service.txt) in the simulator.

GARW Genie saves the car's service list to the unit as /opt/IC7/service.txt. A dash (ServiceReminder.qml) reads it
with FileIO once the odometer is known after the dash loads, and shows the items due by distance. The simulator
keeps the unit's /opt/IC7/ files in an IC7/ folder beside screen_configs/ (FileIO maps the paths), and this panel:

  * shows which service.txt is on the "unit" and what is due at the current odometer (the same rules as
    ServiceReminder.qml, so you can check the banner against it);
  * sets the odometer exactly, in mi or km;
  * copies GARW Genie's own copy (~/.garw_genie/service.txt) or any test file onto the unit, or removes it
    (the unit has no service list yet);
  * runs an ignition cycle: the dash loads again and, as on the unit, the odometer reads 0 at first and arrives
    about 1.5 s later. The banner checks once per load, so after moving the odometer run one to see the new result.

Works with PySide6 (Qt 6) and PyQt5 (Qt 5): it uses whichever binding the simulator imported.
"""
import os
import shutil
import sys
import time

if "PySide6.QtCore" in sys.modules:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import (QGroupBox, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
                                   QDoubleSpinBox, QFileDialog)
else:
    from PyQt5.QtCore import QTimer
    from PyQt5.QtWidgets import (QGroupBox, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
                                 QDoubleSpinBox, QFileDialog)

KM_PER_MI = 1.609344
NAME = "service.txt"
GENIE_COPY = os.path.join(os.path.expanduser("~"), ".garw_genie", NAME)
RED, AMBER = "#ff4d4d", "#ffb020"


def _num(s):
    t = str(s if s is not None else "").replace(",", "").strip()
    if not t:
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v == v and abs(v) != float("inf") else None


def _fmt(n):
    return "{:,}".format(int(round(abs(n))))      # JS Math.round on the positive value


def parse(text):
    """(units, items) from a service.txt; items are the split lines (comments and settings left out).
    Like the banner, reading stops at the first empty line (the unit's FileIO gives "" there)."""
    units, items = "mi", []
    for line in text.replace("\r", "").split("\n")[:200]:
        if line == "":
            break
        line = line.replace("\x1e", "").strip()
        if line.startswith("#"):
            continue
        if "|" not in line:
            kv = line.split("=")
            if len(kv) == 2 and kv[0].strip().lower() == "units":
                units = "km" if kv[1].strip().lower() == "km" else "mi"
            continue
        items.append(line.split("|"))
    return units, items


def due(text, odo_km):
    """The items due by distance at odo_km, most urgent first, as ServiceReminder.qml finds them:
    [(text, overdue, left)]."""
    units, items = parse(text)
    odo = odo_km if units == "km" else odo_km / KM_PER_MI
    out = []
    for f in items:
        name = (f[0] if f else "").strip()
        done, every = _num(f[1] if len(f) > 1 else ""), _num(f[3] if len(f) > 3 else "")
        warn = _num(f[5] if len(f) > 5 else "")
        if not name or done is None or every is None or every <= 0:
            continue                                     # no distance rule (date-only, or name only)
        left = done + every - odo
        if left <= 0:
            out.append((name + " \u2014 overdue by " + _fmt(-left) + " " + units, True, left))
        elif left <= (warn or 0):
            out.append((name + " \u2014 due in " + _fmt(left) + " " + units, False, left))
    out.sort(key=lambda d: d[2])
    return out


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _when(path):
    try:
        return time.strftime("%d %b %H:%M", time.localtime(os.path.getmtime(path)))
    except OSError:
        return ""


def service_group(ic7_dir, get_odo, set_odo, ignition):
    """The panel. ic7_dir: the folder that stands for the unit's /opt/IC7/. get_odo() / set_odo(tenths): the
    odometer as rpmtest.odometer0data (tenths of a km). ignition(why): reload the dash (an ignition cycle).
    Returns the group box; call box.refresh() when the odometer changes."""
    target = os.path.join(ic7_dir, NAME)
    box = QGroupBox("Service reminder  (/opt/IC7/service.txt)")
    v = QVBoxLayout(box)
    v.setContentsMargins(8, 4, 8, 4)
    v.setSpacing(3)

    def row(*ws):
        h = QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        for w in ws:
            if isinstance(w, int):
                h.addStretch(w)
            else:
                h.addWidget(w)
        v.addLayout(h)

    status = QLabel()
    status.setWordWrap(True)
    status.setStyleSheet("color: #9aa3b2;")
    due_lbl = QLabel()
    due_lbl.setWordWrap(True)
    due_lbl.setToolTip("What the dash's service banner should show at this odometer\n"
                       "(it checks once each time the dash loads: run an ignition cycle).")
    v.addWidget(status)
    v.addWidget(due_lbl)

    odo = QDoubleSpinBox()
    odo.setDecimals(0)
    odo.setRange(0, 999999)
    odo.setSingleStep(100)
    odo.setGroupSeparatorShown(True)
    odo.setKeyboardTracking(False)
    odo.setToolTip("The odometer. Arrows: \u00b1100; Page Up/Down: \u00b11,000.")
    unit = QComboBox()
    unit.addItems(["mi", "km"])
    ign = QPushButton("Ignition cycle")
    ign.setToolTip("Reload the dash the way the unit starts it: the odometer reads 0,\n"
                   "then arrives 1.5 s later. The banner checks once per load.")
    row(QLabel("Odometer"), odo, unit, 1, ign)

    genie = QPushButton("GARW Genie's copy")
    load = QPushButton("Load file\u2026")
    remove = QPushButton("Remove")
    remove.setToolTip("No service list on the unit (as before GARW Genie saves one)")
    row(genie, load, remove, 1)

    st = {"busy": False, "mtime": None, "units_from_file": None}

    def text_on_unit():
        try:
            with open(target, encoding="utf-8", errors="replace") as fh:
                return fh.read()
        except OSError:
            return None

    def show_odo():
        km = get_odo() / 10.0
        st["busy"] = True
        odo.setValue(round(km if unit.currentText() == "km" else km / KM_PER_MI))
        st["busy"] = False

    def refresh():
        text = text_on_unit()
        st["mtime"] = os.path.getmtime(target) if text is not None else None
        if text is None:
            status.setText("No service.txt on the unit (IC7/ folder): the banner reads nothing "
                           "and FileIO reports \u201ccan't open\u201d.")
            due_lbl.setText("")
        else:
            units, items = parse(text)
            if st["units_from_file"] != units:          # show the odometer in the file's units
                st["units_from_file"] = units
                unit.setCurrentText(units)
            status.setText("IC7/service.txt \u2014 %d item%s, in %s \u00b7 saved %s"
                           % (len(items), "" if len(items) == 1 else "s", units, _when(target)))
            km = get_odo() / 10.0
            d = due(text, km)
            if d:
                due_lbl.setText("<br>".join('<span style="color:%s">\u25a0</span> %s' % (RED if o else AMBER, _esc(t))
                                            for t, o, _ in d))
            else:
                due_lbl.setText("Nothing due at %s %s" % (_fmt(km if units == "km" else km / KM_PER_MI), units))
        genie.setEnabled(os.path.isfile(GENIE_COPY))
        genie.setToolTip(("Copy %s to the unit (%s)" % (GENIE_COPY, _when(GENIE_COPY)))
                         if os.path.isfile(GENIE_COPY) else
                         "GARW Genie hasn't saved a service list on this computer yet (%s)" % GENIE_COPY)
        show_odo()

    def odo_edited(val):
        if st["busy"]:
            return
        km = val if unit.currentText() == "km" else val * KM_PER_MI
        set_odo(int(round(km * 10)))
        refresh()

    def put(src, why):
        try:
            os.makedirs(ic7_dir, exist_ok=True)
            if src is None:
                if os.path.exists(target):
                    os.remove(target)
            else:
                shutil.copyfile(src, target)
        except OSError as e:
            status.setText("Couldn't update IC7/service.txt: %s" % e)
            return
        st["units_from_file"] = None
        refresh()
        ignition(why)

    def pick():
        start = os.path.dirname(GENIE_COPY) if os.path.isdir(os.path.dirname(GENIE_COPY)) else os.path.expanduser("~")
        path = QFileDialog.getOpenFileName(box, "Service list for the unit", start, "Text files (*.txt);;All files (*)")
        path = path[0] if isinstance(path, tuple) else path
        if path:
            put(path, "service list " + os.path.basename(path))

    def poll():                                          # GARW Genie or an editor changed the file
        m = os.path.getmtime(target) if os.path.isfile(target) else None
        if m != st["mtime"]:
            refresh()
        elif text_on_unit() is not None and not odo.hasFocus():
            refresh()                                    # the odometer moves in Demo

    odo.valueChanged.connect(odo_edited)
    unit.currentTextChanged.connect(lambda _u: show_odo())
    ign.clicked.connect(lambda: ignition("ignition cycle"))
    genie.clicked.connect(lambda: put(GENIE_COPY, "GARW Genie's service list"))
    load.clicked.connect(pick)
    remove.clicked.connect(lambda: put(None, "no service list"))
    timer = QTimer(box)
    timer.setInterval(2000)
    timer.timeout.connect(poll)
    timer.start()

    box.refresh = refresh
    box.odo, box.unit, box.due_lbl, box.status = odo, unit, due_lbl, status     # (tests)
    box.put = put
    refresh()
    return box
