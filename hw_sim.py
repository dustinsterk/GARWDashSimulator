"""Simulated add-on hardware for the IC7 dash simulator: GPS (RaceBox) and TPMS.

Exposes the same QML objects the IC7 firmware does, so a dash that uses them
(e.g. the LapTimer) can be built and tested here exactly as it runs on the car.

  raceboxdata  the Bluetooth RaceBox GPS
      connectToDevice(mac) / disconnectFromDevice()
      latestData   replaced on every packet; {} before the first one:
                   latitude, longitude, speedKph, heading, gForceX/Y/Z,
                   rRateX/Y/Z, numSVs, batteryStatus, isCharging, timeStr,
                   iTOW, fixStatus, horizontalAccuracy, latLongFlags
      signals      connectedChanged(bool), statusUpdated(str)
      Like the firmware, it only streams after the dash calls connectToDevice().
      The simulated car drives a built-in course (through the start/finish line
      and every split point, in order) at the Speed slider / Demo speed - or,
      with a lap driver (Driver: clean / mixed / messy), like a person on a
      track day: consistent, with habits in some corners that last a few laps,
      and it takes coaching - a tip the dash says on the phone (webcontrol.say,
      "Turn 3, brake later") is applied to the corner ahead (see lap_driver.py).
      The lap driver also drives the dash's speed, rpm and gear.

  tpms         tire pressures (IC7 app 6.03+), tires 0 FL, 1 FR, 2 RL, 3 RR
      source "off" | "usb" | "can", units, receiverConnected, warning, canStatus
      pressures[i]    kPa gauge, -1 = none
      temperatures[i] degC
      statuses[i]     0 none / 1 last known / 2 live / 3 not heard (1 and 3 keep
                      the last reading, frozen: no new data reaches the dash)
      alarms[i]       0 ok / 1 low / 2 dropping
      lowBatteries[i] (CAN sensors only)
      lowFront / lowRear  low-pressure alarm thresholds, kPa (0 = off)
      pairingTyre     tire being paired (-1 = none), pairingMessage
      pressureText(i) e.g. "32.0 psi";  thresholdText(kPa) e.g. "25.0 psi" / "off"

  webcontrol   phone sound (IC7 test builds after 6.15): the IC7 has no speaker,
      so a phone on its Wi-Fi with the web page open makes the sound
      say(text)                  speak up to 200 letters; true if a phone listens
      beep(pitch Hz, ms, times)  true if a phone listens
      soundPhones                phones listening now
      soundBusy                  true until the last say() / beep() has played
      soundFinished(reported)    once, after the last one (reported = false if
                                 the phone didn't answer: ~3 s late)
      Here the computer speaks (its own OS voice) and beeps instead. Sentences
      play in order, each after the one before; beeps play at once.
      setLaptimerButtons(json[, root])  the LAPTIMER page on the phone (6.15 beta 5):
                                 {open, buttons: [{id, label, value, confirm}]} or a
                                 plain list; "" = no page; returns false (and keeps
                                 the old list) for a wrong one; with root, the
                                 buttons go when that object goes
      laptimerButton(buttonId)   signal: a button on that page was tapped
      The "Phone LAPTIMER page" panel draws it: LAPTIMER opens it (open: true opens
      it by itself when the buttons appear), CLOSE closes it; a tap sends
      laptimerButton(buttonId) (confirm buttons need a second tap within 3 s).

The panel builders gps_group() / tpms_group() / sound_group() return ready-made QGroupBoxes
for the simulator's control panel. They start hidden, with the objects not
published to QML: Shift + double-click the "Dash:" label to show them (with
Simulate GPS switched on and paired); the same again hides them. Works with PySide6 (Qt 6) and PyQt5 (Qt 5):
it uses whichever binding the host simulator already imported.
"""
import bisect
import json
import math
import os
import re
import sys
import time

import os_sound
import lap_driver

if "PySide6.QtCore" in sys.modules:
    from PySide6.QtCore import Qt, QObject, QTimer, Signal, Slot, Property
    from PySide6.QtWidgets import (QGroupBox, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy,
                                   QCheckBox, QComboBox, QSpinBox, QDoubleSpinBox,
                                   QSlider, QWidget, QStyleFactory, QPushButton, QGridLayout)
else:
    from PyQt5.QtCore import (Qt, QObject, QTimer, pyqtSignal as Signal,
                              pyqtSlot as Slot, pyqtProperty as Property)
    from PyQt5.QtWidgets import (QGroupBox, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy,
                                 QCheckBox, QComboBox, QSpinBox, QDoubleSpinBox,
                                 QSlider, QWidget, QStyleFactory, QPushButton, QGridLayout)

import wheel_slip    # needs the Qt binding imported above

G = 9.80665
KPA_PER_PSI = 6.894757
SIM_MAC = "D0:0D:5E:00:00:01"          # the simulated RaceBox's Bluetooth address
TIRES = ["FL", "FR", "RL", "RR"]

# Built-in courses: start/finish point and split points, in driving order (from
# the LapTimer track library). Laguna Seca and Lime Rock are the only layout at
# their venue, so a lap-timer dash picks them automatically; Brands Hatch has
# two layouts, so it asks which one you're driving.
COURSES = [
    ("Laguna Seca (US)", (36.586460, -121.756647),
     [(36.584145, -121.757123), (36.582181, -121.753779), (36.583331, -121.749196),
      (36.585853, -121.749606), (36.587105, -121.753415)]),
    ("Lime Rock (US)", (41.928611, -73.381011),
     [(41.926791, -73.378074), (41.926943, -73.381146), (41.925769, -73.381556),
      (41.925128, -73.383581), (41.925160, -73.386606), (41.926539, -73.387826),
      (41.930058, -73.385845)]),
    ("Brands Hatch Indy (UK, 2 layouts)", (51.360338, 0.260381),
     [(51.359752, 0.264617), (51.359902, 0.261850), (51.358388, 0.256540)]),
]


# ---------------------------------------------------------------------------
#  Course geometry: a smooth closed loop through start/finish + splits
# ---------------------------------------------------------------------------
class Course(object):
    STEPS = 60                          # samples per control-point segment

    def __init__(self, name, sf, splits):
        self.name = name
        self.lat0, self.lon0 = sf
        self.kx = 111320.0 * math.cos(math.radians(self.lat0))   # m per deg lon
        self.ky = 110540.0                                        # m per deg lat
        pts = _round_hairpins([(0.0, 0.0)] + [self._xy(p) for p in splits])
        # Closed centripetal Catmull-Rom: passes exactly through every point
        # (so every gate fires) with no overshoot loops between uneven ones.
        n = len(pts)
        xs, ys = [], []
        for i in range(n):
            p0, p1, p2, p3 = pts[(i - 1) % n], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
            for k in range(self.STEPS):
                x, y = _catmull(p0, p1, p2, p3, k / float(self.STEPS))
                xs.append(x); ys.append(y)
        xs.append(xs[0]); ys.append(ys[0])
        cum = [0.0]
        for i in range(1, len(xs)):
            cum.append(cum[-1] + math.hypot(xs[i] - xs[i - 1], ys[i] - ys[i - 1]))
        self.xs, self.ys, self.cum = xs, ys, cum
        self.length = cum[-1]

    def _xy(self, p):
        return ((p[1] - self.lon0) * self.kx, (p[0] - self.lat0) * self.ky)

    def latlon(self, x, y):
        return self.lat0 + y / self.ky, self.lon0 + x / self.kx

    def point(self, s):
        """(x, y) in metres east/north of start/finish, at distance s along the lap."""
        s %= self.length
        i = max(1, bisect.bisect_right(self.cum, s))
        seg = self.cum[i] - self.cum[i - 1]
        f = (s - self.cum[i - 1]) / seg if seg > 0 else 0.0
        return (self.xs[i - 1] + f * (self.xs[i] - self.xs[i - 1]),
                self.ys[i - 1] + f * (self.ys[i] - self.ys[i - 1]))

    def heading(self, s):
        """Direction of travel at s, degrees clockwise from north."""
        x0, y0 = self.point(s - 2.0)
        x1, y1 = self.point(s + 2.0)
        return (math.degrees(math.atan2(x1 - x0, y1 - y0)) + 360.0) % 360.0


def _round_hairpins(pts, radius=25.0):
    """Where the course turns sharper than 100 degrees at a point (a hairpin),
    add a shape point either side of it, so the path goes round a hairpin of
    about `radius` m - still exactly through the point - instead of a cusp
    (which made impossible heading changes and g-forces)."""
    out, n = [], len(pts)
    for i in range(n):
        (x0, y0), (x1, y1), (x2, y2) = pts[i - 1], pts[i], pts[(i + 1) % n]
        la, lb = math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x1, y2 - y1)
        if la < 1e-6 or lb < 1e-6:
            out.append(pts[i])
            continue
        a = ((x1 - x0) / la, (y1 - y0) / la)          # direction in (east, north)
        b = ((x2 - x1) / lb, (y2 - y1) / lb)
        turn = math.degrees(math.atan2(b[0], b[1]) - math.atan2(a[0], a[1]))
        turn = (turn + 540.0) % 360.0 - 180.0         # + = right
        r = min(radius, la / 3.0, lb / 3.0)
        if abs(turn) <= 100 or r < 3:
            out.append(pts[i])
            continue
        cx, cy = x1 - a[0] * r, y1 - a[1] * r          # centre: behind the apex point
        if turn > 0:                                   # right: round the centre clockwise
            e, x = (-a[1], a[0]), (-b[1], b[0])        # left normals
        else:
            e, x = (a[1], -a[0]), (b[1], -b[0])        # right normals
        out += [(cx + e[0] * r, cy + e[1] * r), pts[i], (cx + x[0] * r, cy + x[1] * r)]
    return out


def _catmull(p0, p1, p2, p3, t, alpha=0.5):
    def tj(ti, a, b):
        return ti + max(math.hypot(b[0] - a[0], b[1] - a[1]), 1e-6) ** alpha
    t0 = 0.0
    t1 = tj(t0, p0, p1)
    t2 = tj(t1, p1, p2)
    t3 = tj(t2, p2, p3)
    u = t1 + (t2 - t1) * t

    def lerp(a, b, ta, tb):
        w = (u - ta) / (tb - ta)
        return (a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w)
    a1 = lerp(p0, p1, t0, t1); a2 = lerp(p1, p2, t1, t2); a3 = lerp(p2, p3, t2, t3)
    b1 = lerp(a1, a2, t0, t2); b2 = lerp(a2, a3, t1, t3)
    return lerp(b1, b2, t1, t2)


# GPS time of week (what a u-blox / RaceBox calls iTOW), in ms.
_GPS_EPOCH = 315964800.0                 # 1980-01-06 00:00:00 UTC, Unix seconds
_GPS_LEAP = 18.0                         # GPS - UTC leap seconds
_WEEK_MS = 7 * 24 * 3600 * 1000


def gps_itow_ms(unix_s):
    return int((unix_s - _GPS_EPOCH + _GPS_LEAP) * 1000.0) % _WEEK_MS


# ---------------------------------------------------------------------------
#  raceboxdata
# ---------------------------------------------------------------------------
class RaceBoxSim(QObject):
    latestDataChanged = Signal()
    dataReceived = Signal("QVariantMap", arguments=["data"])   # the firmware's own name for it
    connectedChanged = Signal(bool)
    statusUpdated = Signal(str)

    def __init__(self, speed_kmh, parent=None):
        super().__init__(parent)
        self._speed_kmh = speed_kmh      # callable: the simulator's road speed, km/h
        self._data = {}
        self._connected = False
        self._wanted = ""                # MAC the dash asked for ("" = not requested)
        self.enabled = False
        self.hz = 25
        self.fix = 3                     # 3 = 3D, 2 = 2D, 0 = no fix
        self.sats = 16
        self.course = Course(*COURSES[0])
        self.packets = 0
        self.driver = None               # lap_driver.LapDriver, or None: follow the Speed slider
        self.driver_style = None
        self.experience = 0.5            # lap driver: 0 novice .. 1 pro
        self.focus = None                # lap driver habits: None (any), "rare" or one habit
        self.on_drive = None             # host callback(speed_kmh, pedal) while a lap driver drives
        self._reset_motion()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._link = QTimer(self)         # the Bluetooth connect delay
        self._link.setSingleShot(True)
        self._link.timeout.connect(self._link_up)

    def _reset_motion(self):
        self.s = self.course.length - 30.0     # parked 30 m before the line
        self._last_t = None
        self._v = 0.0
        self._acc = 0.0
        self._yaw = 0.0
        self._hdg = self.course.heading(self.s)
        self._last_itow = -1
        self._prev_xy = None
        if getattr(self, "driver_style", None):
            self.set_driver(self.driver_style)

    # -- QML API (same names as the firmware) --------------------------------
    def _get_data(self):
        return self._data

    def _get_connected(self):
        return self._connected

    latestData = Property("QVariantMap", _get_data, notify=latestDataChanged)
    connected = Property(bool, _get_connected, notify=connectedChanged)

    @Slot(str)
    def connectToDevice(self, mac):
        self._wanted = str(mac) or SIM_MAC
        self.statusUpdated.emit("Connecting to " + self._wanted)
        if self._connected:
            self.statusUpdated.emit("Connected")
        elif self.enabled:
            self._link.start(400)
        # else: no RaceBox in range -- the request stays pending, and the
        # simulated RaceBox connects as soon as it is switched on.

    @Slot()
    def disconnectFromDevice(self):
        self._wanted = ""
        self._link.stop()
        self._drop("Disconnected")

    # -- simulator controls --------------------------------------------------
    def set_enabled(self, on):
        self.enabled = bool(on)
        if self.enabled:
            if self._wanted and not self._connected:
                self._link.start(400)
        else:
            self._link.stop()
            self._drop("Connection lost")     # keeps _wanted: reconnects when back on

    def set_hz(self, hz):
        self.hz = max(1, int(hz))
        self._timer.setInterval(int(round(1000.0 / self.hz)))

    def set_driver(self, style):
        """None: the car follows the Speed slider / Demo. "clean" / "mixed" /
        "messy": a lap driver drives it (from 30 m before the line, stopped)."""
        self.driver_style = style or None
        if self.driver_style:
            if self.driver_style in lap_driver.STYLE_EXP:          # (old names: clean / mixed / messy)
                self.experience = lap_driver.STYLE_EXP[self.driver_style]
            self.driver = lap_driver.LapDriver(self.course, self.driver_style,
                                               experience=self.experience, focus=self.focus,
                                               log=lambda t: (sys.stdout.write("[drive] %s\n" % t),
                                                              sys.stdout.flush()))
            self.driver.place(self.s)
            self.driver.v = self._v
        else:
            self.driver = None

    def set_experience(self, exp, focus=None):
        """The lap driver's level (0 novice .. 1 pro) and habit focus (None, "rare"
        or one habit); a driver on the road changes from its next lap."""
        self.experience, self.focus = exp, focus
        if self.driver:
            self.driver.set_experience(exp, focus)

    def hear(self, text):
        """A sentence the phone spoke (webcontrol.say): a lap driver takes coaching."""
        if self.driver:
            self.driver.hear(text)

    def driving(self):
        """True while a lap driver is moving the car (GPS on and streaming)."""
        return bool(self.driver and self._connected)

    def _xy(self, s):
        """Position at s, on the driver's line (offset from the centre line)."""
        x, y = self.course.point(s)
        if self.driver:
            o = self.driver.at(s)[1]
            h = math.radians(self.course.heading(s))
            x -= o * math.cos(h)             # + offset = left of the direction of travel
            y += o * math.sin(h)
        return x, y

    def set_course(self, idx):
        self.course = Course(*COURSES[idx])
        self._reset_motion()

    def status_text(self):
        if not self.enabled:
            return "Off"
        if not self._connected:
            return "On, waiting for the dash to connect" if not self._wanted else "Connecting…"
        v = self._v * 3.6
        txt = "Streaming %d Hz · lap %.2f km · %.0f%% round · %d km/h" % (
            self.hz, self.course.length / 1000.0, 100.0 * self.s / self.course.length, round(v))
        if self.driver:
            d = self.driver
            txt += "\n%s driver%s" % (d.style, ", " + d.focus_name() + " habits" if d.focus else "")
            txt += "\nLap %d · %s · %s" % (d.lap, {"brake": "braking", "off": "off throttle",
                                                  "on": "on throttle"}[d.pedal],
                                          " ".join("%s %d" % (c.name, round(c.v_lim * 3.6))
                                                   for c in d.corners) + " km/h grip")
            if d.habits:
                txt += "\nHabits: " + ", ".join("%s %s" % (k, h["kind"].replace("_", " "))
                                               for k, h in sorted(d.habits.items()))
            if d.last_report:
                txt += "\n" + d.last_report
        return txt

    # -- internals -------------------------------------------------------------
    def _link_up(self):
        if not (self.enabled and self._wanted):
            return
        self._connected = True
        self._last_t = None
        self.connectedChanged.emit(True)
        self.statusUpdated.emit("Connected")
        self.set_hz(self.hz)
        self._timer.start()

    def _drop(self, why):
        self._timer.stop()
        if self._connected:
            self._connected = False
            self.connectedChanged.emit(False)
            self.statusUpdated.emit(why)

    def _tick(self):
        now = time.monotonic()
        dt = (now - self._last_t) if self._last_t is not None else 1.0 / self.hz
        # A late tick (the window in the background: macOS slows its timers) still
        # covers all the time that passed, so the car keeps real pace and lap times
        # stay true (the GPS just has a gap, like a dropout). Over 5 s: a pause.
        dt = min(max(dt, 0.001), 5.0)
        self._last_t = now
        if self.driver:
            steps = max(1, int(math.ceil(dt / 0.05)))
            for _ in range(steps):
                v, _off, pedal = self.driver.step(dt / steps)
            self.s = self.driver.s           # (v: the car's real speed on its own line, as a GPS sees it)
            # heading = the direction the car actually moved, as a GPS reports it
            x1, y1 = self._xy(self.s)
            x0, y0 = self._prev_xy or self._xy(self.s - 2.0)
            if math.hypot(x1 - x0, y1 - y0) > 0.05:
                hdg = (math.degrees(math.atan2(x1 - x0, y1 - y0)) + 360.0) % 360.0
            else:
                hdg = self._hdg
            self._prev_xy = (x1, y1)
            if self.on_drive:
                self.on_drive(v * 3.6, pedal)
        else:
            try:
                v = max(0.0, float(self._speed_kmh())) / 3.6
            except Exception:
                v = 0.0
            self.s = (self.s + v * dt) % self.course.length
            hdg = self.course.heading(self.s)
        x, y = self._xy(self.s)
        lat, lon = self.course.latlon(x, y)
        # smoothed longitudinal acceleration and yaw rate -> g-forces
        k = min(1.0, dt / 0.25)
        self._acc += ((v - self._v) / dt - self._acc) * k
        dh = ((hdg - self._hdg + 540.0) % 360.0) - 180.0
        self._yaw += (dh / dt - self._yaw) * k
        self._v, self._hdg = v, hdg
        # RaceBox convention: braking = +X, a right-hand turn = -Y, at rest Z = +1
        gx = -self._acc / G
        gy = -(v * math.radians(self._yaw)) / G
        # GPS time of the fix, on the rate's grid, always moving forward
        unix = time.time()
        period = int(round(1000.0 / self.hz))
        itow = gps_itow_ms(unix)
        itow -= itow % period
        if self._last_itow >= 0 and itow <= self._last_itow:
            itow = (self._last_itow + period) % _WEEK_MS
        self._last_itow = itow
        tstr = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(unix)) + ".%03d" % (int(unix * 1000) % 1000)
        if self.fix == 0:                 # searching: no position
            lat = lon = 0.0
            spd, hdg, hacc, sats = 0.0, 0.0, 50.0, min(self.sats, 3)
        elif self.fix == 2:
            spd, hacc, sats = v * 3.6, 3.0, min(self.sats, 5)
        else:
            spd, hacc, sats = v * 3.6, 0.5, self.sats
        self._data = {
            "latitude": round(lat, 7), "longitude": round(lon, 7),
            "speedKph": round(spd, 2), "heading": round(hdg, 1),
            "gForceX": round(gx, 3), "gForceY": round(gy, 3), "gForceZ": 1.0,
            "rRateX": 0.0, "rRateY": 0.0, "rRateZ": round(self._yaw, 2),
            "numSVs": int(sats), "batteryStatus": 87, "isCharging": False,
            "timeStr": tstr, "iTOW": itow, "fixStatus": int(self.fix),
            "horizontalAccuracy": hacc, "latLongFlags": 0,
        }
        self.packets += 1
        self.latestDataChanged.emit()
        self.dataReceived.emit(self._data)


def pair_mac_file(data_dir, mac=SIM_MAC):
    """Pair the simulated RaceBox with the dash the way the Genie would: write
    GPS_MAC_Address.txt into the simulator's laptimerdata/ folder (its copy of
    /opt/IC7/laptimerdata/). Leaves a file that already holds a real MAC alone -- the
    simulated RaceBox answers to any address. Returns True if it wrote one."""
    macre = re.compile(r"([0-9A-Fa-f]{2}[:\-]?){5}[0-9A-Fa-f]{2}")
    for name in ("GPS_MAC_Address.txt", "Racebox_MAC_Address.txt"):
        try:
            with open(os.path.join(data_dir, name), encoding="latin-1") as f:
                txt = f.read()
        except OSError:
            continue
        m = macre.search(txt)
        if m and not re.fullmatch(r"(00[:\-]?){5}00", m.group(0)) \
                and not re.match(r"\s*(off|none|disabled?)\b", txt, re.I):
            return False
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "GPS_MAC_Address.txt"), "w") as f:
        f.write(mac + "\n# Simulated GPS, paired by the dash simulator\n")
    return True


# ---------------------------------------------------------------------------
#  tpms
# ---------------------------------------------------------------------------
class TpmsSim(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.src = "usb"                  # "off" | "usb" | "can"
        self.unit = "psi"
        self.receiver = True
        self.psi = [32.0, 32.0, 30.0, 30.0]
        self.temp = [28.0, 28.0, 26.0, 26.0]
        self.low_psi = [25.0, 23.0]       # front, rear alarm thresholds (0 = off)
        self.pairing = -1                 # tire being paired, -1 = none
        self.not_heard = [False] * 4      # per tire: the receiver has lost that sensor
        self.low_batt = [False] * 4       # per tire: low sensor battery (CAN sensors)
        self._hist = [[] for _ in TIRES]  # (time, psi) for the "dropping" alarm
        self._drop_until = [0.0] * 4
        # per tire: the reading frozen when its data stopped (receiver unplugged
        # or sensor not heard) as (kPa, degC, alarm); None while live
        self._held = [None] * 4
        self._st = None
        self._recompute()
        self._clock = QTimer(self)        # expires "dropping" alarms
        self._clock.timeout.connect(self._recompute)
        self._clock.start(1000)

    # -- simulator controls ----------------------------------------------------
    def set_source(self, s):
        self.src = s; self._recompute()

    def set_units(self, u):
        self.unit = u; self._recompute()

    def set_receiver(self, on):
        self.receiver = bool(on); self._recompute()

    def set_low(self, axle, psi):         # axle 0 = front, 1 = rear
        self.low_psi[axle] = float(psi); self._recompute()

    def set_pairing(self, i):
        self.pairing = i; self._recompute()

    def set_not_heard(self, i, on=True):
        self.not_heard[i] = bool(on); self._recompute()

    def set_low_batt(self, i, on=True):
        self.low_batt[i] = bool(on); self._recompute()

    def set_temp(self, i, c):
        self.temp[i] = float(c); self._recompute()

    def set_pressure(self, i, psi):
        now = time.monotonic()
        h = self._hist[i]
        h.append((now, float(psi)))
        while h and now - h[0][0] > 10.0:
            h.pop(0)
        # a fall of 2 psi or more within 10 s reads as "dropping" (a puncture)
        if max(p for _, p in h) - float(psi) >= 2.0:
            self._drop_until[i] = now + 10.0
        self.psi[i] = float(psi)
        self._recompute()

    # -- state -----------------------------------------------------------------
    def _recompute(self):
        on = self.src != "off"
        now = time.monotonic()
        st, pr, tp, al, lb = [], [], [], [], []
        for i in range(4):
            if not on:
                s = 0
            elif self.not_heard[i]:
                s = 3
            elif not self.receiver:
                s = 1
            else:
                s = 2
            if s == 2:
                # live: the sensor's current reading
                lim = self.low_psi[0 if i < 2 else 1]
                kpa, temp = round(self.psi[i] * KPA_PER_PSI, 1), round(self.temp[i], 1)
                alarm = 2 if now < self._drop_until[i] else (1 if lim > 0 and self.psi[i] < lim else 0)
                self._held[i] = (kpa, temp, alarm)
            elif s in (1, 3):
                # no new readings (receiver unplugged / sensor not heard): keep
                # the last one, frozen; slider moves don't reach the dash
                if self._held[i] is None:
                    self._held[i] = (-1, 0.0, 0)
                kpa, temp, alarm = self._held[i]
                if s == 3:
                    alarm = 0
            else:
                kpa, temp, alarm = -1, 0.0, 0
                self._held[i] = None
            st.append(s); pr.append(kpa); tp.append(temp); al.append(alarm)
            lb.append(on and self.src == "can" and self.low_batt[i])
        warn = any(al) or 3 in st or any(lb)
        lows = [int(round(x * KPA_PER_PSI)) if x > 0 else 0 for x in self.low_psi]
        if self.pairing >= 0 and on:
            pmsg = "Pairing %s: waiting for the sensor (deflate / inflate the tire to wake it)" % TIRES[self.pairing]
        else:
            pmsg = ""
        state = (self.src, self.unit, self.receiver, warn, st, pr,
                 tp, al, lb, lows[0], lows[1],
                 self.pairing if on else -1, pmsg)
        if state != self._st:
            self._st = state
            self.changed.emit()

    def _g(i):
        return lambda self: self._st[i]

    source = Property(str, _g(0), notify=changed)
    units = Property(str, _g(1), notify=changed)
    receiverConnected = Property(bool, _g(2), notify=changed)
    warning = Property(bool, _g(3), notify=changed)
    statuses = Property("QVariantList", _g(4), notify=changed)
    pressures = Property("QVariantList", _g(5), notify=changed)
    temperatures = Property("QVariantList", _g(6), notify=changed)
    alarms = Property("QVariantList", _g(7), notify=changed)
    lowBatteries = Property("QVariantList", _g(8), notify=changed)
    lowFront = Property(int, _g(9), notify=changed)
    lowRear = Property(int, _g(10), notify=changed)
    pairingTyre = Property(int, _g(11), notify=changed)
    pairingMessage = Property(str, _g(12), notify=changed)

    def _can_status(self):
        if self._st[0] != "can":
            return ""
        return "receiving" if self._st[2] else "no frames"
    canStatus = Property(str, _can_status, notify=changed)

    @Slot(int, result=str)
    def pressureText(self, i):
        if not (0 <= i < 4) or self._st[5][i] < 0:
            return "--"
        return self._fmt(self._st[5][i])

    @Slot(float, result=str)
    def thresholdText(self, kpa):
        return self._fmt(kpa) if kpa > 0 else "off"

    def _fmt(self, kpa):
        u = self._st[1]
        if u == "bar":
            return "%.2f bar" % (kpa / 100.0)
        if u == "kPa":
            return "%d kPa" % round(kpa)
        return "%.1f psi" % (kpa / KPA_PER_PSI)



# ---------------------------------------------------------------------------
#  Phone sound (webcontrol)
# ---------------------------------------------------------------------------
class WebControlSim(QObject):
    """The firmware's webcontrol object (6.15 sound test 5): say() / beep() play
    on phones listening on the IC7's web page. Here they play on this computer.

    Sentences are spoken in order, each after the one before; beeps play at
    once, even over speech. soundBusy is true until the last say() / beep() has
    finished; then soundFinished(reported) comes, once. reported = true when the
    phone said it finished; false when it didn't answer in time, about 3 s after
    the sound should have ended (so a screen never waits forever). A newer call
    replaces the wait for an older one.

    The panel's "Phones listening" count is soundPhones (0 = nobody: say/beep
    return false, nothing plays). Untick "Phone answers" for a phone that is
    out of range or locked: nothing plays, and soundFinished(false) comes late.
    Assumed (as the firmware note says it never waits forever): with no phone
    listening, soundFinished(false) still comes, the same 3 s late."""
    soundPhonesChanged = Signal()
    soundBusyChanged = Signal()
    soundFinished = Signal(bool, arguments=["reported"])
    laptimerButton = Signal(str, arguments=["buttonId"])   # a LAPTIMER page button was tapped
    buttonsChanged = Signal()                        # (for the panel)
    MAX_SAY = 200
    NO_ANSWER_S = 3.0                   # firmware: ~3 s after the sound should end

    def __init__(self, parent=None, player=None):
        super(WebControlSim, self).__init__(parent)
        self.player = player or os_sound.OsSound()
        self._phones = 1
        self.answers = True             # False: phone out of range / locked
        self._busy = False
        self._speech_end = 0.0          # when the queued speech should be over
        self._wait = None               # (is_done() or None, deadline) for the last call
        self.last = ""                  # last call, for the panel
        self.calls = 0
        self.listeners = []             # callables(text): who hears what the phone says
        self.lt_buttons = []            # the LAPTIMER page: [{id, label, value, confirm}]
        self.lt_open = False            # the page is open on the phone
        self.lt_note = ""               # a problem with the last list, or the last tap
        self._lt_owner = None           # (root passed with the list: the buttons go with it)
        self._poll = QTimer(self)
        self._poll.setInterval(50)
        self._poll.timeout.connect(self._check)

    # -- properties ----------------------------------------------------------
    def set_phones(self, n):
        n = max(0, int(n))
        if n != self._phones:
            self._phones = n
            self.soundPhonesChanged.emit()

    def set_answers(self, on):
        self.answers = bool(on)

    def _get_phones(self):
        return self._phones
    soundPhones = Property(int, _get_phones, notify=soundPhonesChanged)

    def _get_busy(self):
        return self._busy
    soundBusy = Property(bool, _get_busy, notify=soundBusyChanged)

    def _set_busy(self, on):
        if on != self._busy:
            self._busy = on
            self.soundBusyChanged.emit()

    # -- calls ---------------------------------------------------------------
    def _log(self, what, plays):
        self.calls += 1
        note = "" if plays else ("   (no phone listening)" if not self._phones
                                 else "   (phone not answering)")
        self.last = what + note
        sys.stdout.write("[sound] %s\n" % self.last)
        sys.stdout.flush()

    def _expect(self, is_done, ends_at, speech=False):
        """Wait for this call (replacing any older wait)."""
        self._wait = (is_done, ends_at + self.NO_ANSWER_S, speech)
        self._set_busy(True)
        self._poll.start()

    def _check(self):
        if not self._wait:
            self._poll.stop()
            return
        is_done, deadline, speech = self._wait
        reported = bool(is_done and is_done())
        if reported and speech:
            # spoken in order, so all speech is over: drop the estimate
            self._speech_end = min(self._speech_end, time.time())
        if reported or time.time() >= deadline:
            self._wait = None
            self._poll.stop()
            self._set_busy(False)
            self.soundFinished.emit(reported)

    @Slot(str, result=bool)
    def say(self, text):
        text = ("" if text is None else str(text)).strip()[:self.MAX_SAY]
        listening = self._phones > 0
        plays = listening and self.answers
        self._log('say "%s"' % text, plays)
        now = time.time()
        self._speech_end = max(now, self._speech_end) + os_sound.speech_seconds(text)
        job = self.player.say(text) if (plays and text) else None
        if plays and text:
            for f in self.listeners:     # e.g. the GPS's lap driver, taking coaching
                try:
                    f(text)
                except Exception as e:
                    sys.stderr.write("[sound] listener failed: %s\n" % e)
        self._expect(job.done.is_set if job else None, self._speech_end, speech=True)
        return listening

    @Slot(int, int, int, result=bool)
    def beep(self, pitch, ms, times):
        pitch = min(max(int(pitch), 50), 8000)
        ms = min(max(int(ms), 10), 3000)
        times = min(max(int(times), 1), 10)
        listening = self._phones > 0
        plays = listening and self.answers
        self._log("beep %d Hz, %d ms, x%d" % (pitch, ms, times), plays)
        end = time.time() + os_sound.beep_seconds(ms, times)
        played = plays and self.player.beep(pitch, ms, times)
        self._expect((lambda: time.time() >= end) if played else None, end)
        return listening

    # -- the LAPTIMER page (6.15 beta 5) ------------------------------------------
    LT_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,40}$")
    LT_MAX = 24

    def _lt_parse(self, text):
        """(buttons, open) from the dash's JSON, or raise ValueError(why)."""
        data = json.loads(text)
        opened = False
        if isinstance(data, dict):
            opened = bool(data.get("open", False))
            data = data.get("buttons")
        if not isinstance(data, list):
            raise ValueError("not {open, buttons: [...]} or a list")
        if len(data) > self.LT_MAX:
            raise ValueError("%d buttons (up to %d)" % (len(data), self.LT_MAX))
        out, seen = [], set()
        for n, b in enumerate(data, 1):
            if not isinstance(b, dict):
                raise ValueError("button %d isn't {id, label, ...}" % n)
            bid = b.get("id")
            if not isinstance(bid, str) or not self.LT_ID.match(bid):
                raise ValueError("button %d: id %r (letters, digits, _ . - up to 40)" % (n, bid))
            if bid in seen:
                raise ValueError("id %r twice" % bid)
            seen.add(bid)
            label, value = b.get("label", bid), b.get("value", "")
            if isinstance(value, bool) or (value is not None and not isinstance(value, (str, int, float))):
                raise ValueError("button %r: value must be text or a number" % bid)
            label = str(label)
            if value is None:
                value = ""
            elif not isinstance(value, str):     # a number is shown as it is
                value = str(int(value)) if float(value).is_integer() else repr(value)
            if len(label) > 40:
                raise ValueError("button %r: label over 40 letters" % bid)
            if len(value) > 60:
                raise ValueError("button %r: value over 60 letters" % bid)
            out.append(dict(id=bid, label=label, value=value, confirm=bool(b.get("confirm", False))))
        return out, opened

    @Slot(str, result=bool)
    @Slot(str, QObject, result=bool)
    def setLaptimerButtons(self, text, root=None):
        """The dash's buttons for the phone's LAPTIMER page (see the class notes).
        Returns false for a wrong list, which is refused: the old one stays."""
        text = (text or "").strip()
        if not text:
            self._lt_set([], False, "")
            return True
        try:
            buttons, opened = self._lt_parse(text)
        except Exception as e:
            self.lt_note = "Refused (the old list stays): %s" % e
            sys.stdout.write("[laptimer page] %s\n" % self.lt_note)
            sys.stdout.flush()
            self.buttonsChanged.emit()
            return False
        if root is not None and root is not self._lt_owner:
            self._lt_owner = root
            try:
                root.destroyed.connect(lambda *_a, r=root: self._lt_owner_gone(r))
            except Exception:
                pass
        self._lt_set(buttons, opened, "")
        return True

    def _lt_set(self, buttons, opened, note):
        if buttons and not self.lt_buttons:
            self.lt_open = opened                # (open only acts when the buttons appear)
        if not buttons:
            self.lt_open = False
            self._lt_owner = None
        self.lt_buttons, self.lt_note = buttons, note
        self.buttonsChanged.emit()

    def _lt_owner_gone(self, root):
        if root is self._lt_owner:
            self._lt_set([], False, "")

    def set_open(self, on):
        """The phone's LAPTIMER button (open) / CLOSE."""
        self.lt_open = bool(on) and bool(self.lt_buttons)
        self.buttonsChanged.emit()

    def clear_buttons(self):
        """The screen changed (the IC7 app clears the list itself then)."""
        if self.lt_buttons or self.lt_note:
            self._lt_set([], False, "")

    def press(self, bid):
        """A tap on the phone page (after its confirm, if it has one). An id that
        isn't in the current list is ignored."""
        if bid not in [b["id"] for b in self.lt_buttons]:
            return False
        sys.stdout.write("[laptimer page] tap: %s\n" % bid)
        sys.stdout.flush()
        self.lt_note = "Sent: %s" % bid
        self.laptimerButton.emit(bid)
        return True

    def status_text(self):
        voice = self.player.voice or "none found (install espeak-ng)"
        lines = ["Voice: %s" % voice]
        if self.player.speaking:
            q = self.player.queued
            lines.append("Speaking: " + self.player.speaking + ("   (+%d waiting)" % q if q else ""))
        if self.last:
            lines.append("Last: " + self.last)
        lines.append("soundBusy: %s" % ("true" if self._busy else "false"))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
#  Control-panel groups
# ---------------------------------------------------------------------------
def _muted(text=""):
    lab = QLabel(text)
    lab.setStyleSheet("color:#8a93a3;font-size:11px;")
    lab.setWordWrap(True)
    return lab


_FLAT = None


def _slider(lo, hi, value):
    """A horizontal slider. On macOS it uses the Fusion style, like the
    simulator's signal sliders: the native macOS slider animates its knob to a
    new value and leaves a trailing "ghost" knob behind."""
    global _FLAT
    sl = QSlider(Qt.Horizontal)
    if sys.platform == "darwin":
        if _FLAT is None:
            _FLAT = QStyleFactory.create("Fusion")
        sl.setStyle(_FLAT)
    sl.setRange(lo, hi)
    sl.setValue(value)
    sl.setMinimumWidth(40)
    return sl


def _combo(items, min_chars=6):
    c = QComboBox()
    c.addItems(items)
    # size to a few characters, not the longest entry, so the panel never
    # gets wider than the window's fixed control column
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(min_chars)
    return c


def _row(*items):
    """A horizontal row; ints are stretch factors, widgets are added in order."""
    h = QHBoxLayout()
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    for it in items:
        if isinstance(it, int):
            h.addStretch(it)
        else:
            h.addWidget(it)
    return h


def _vbox(box):
    v = QVBoxLayout(box)
    v.setContentsMargins(8, 4, 8, 4)
    v.setSpacing(3)
    return v


def gps_group(sim, on_enable=None):
    box = QGroupBox("GPS  (RaceBox \u2192 raceboxdata)")
    v = _vbox(box)

    en = QCheckBox("Simulate GPS")
    en.setToolTip("A RaceBox in range. Like the firmware it only streams once the\n"
                  "dash calls connectToDevice(); turning it on also pairs it\n"
                  "(writes GPS_MAC_Address.txt if no MAC is set).")
    hz = QSpinBox(); hz.setRange(1, 50); hz.setValue(sim.hz); hz.setSuffix(" Hz")
    hz.setToolTip("Fix rate: a RaceBox Micro runs at 25 Hz")
    v.addLayout(_row(en, 1, QLabel("Rate"), hz))

    if getattr(sim, "slip", None) is not None:      # wheel speed away from the GPS speed
        v.addLayout(_row(QLabel("Hold for"), *wheel_slip.slip_buttons(sim.slip)))

    course = _combo([c[0] for c in COURSES], 10)
    course.setToolTip("Where the simulated car drives: start/finish, then every split\n"
                      "in order, at the Speed slider (or Demo) speed")
    v.addLayout(_row(QLabel("Course"), course))
    course.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    drv = _combo(["Speed slider / Demo", "Lap driver"], 10)
    drv.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    drv.setToolTip("Who drives the simulated car round the course:\n"
                   "  Speed slider / Demo - it follows the dash's speed\n"
                   "  Lap driver - like a person on a track day: consistent, with a\n"
                   "  habit in some corners that lasts a few laps (brakes early, turns\n"
                   "  in early, coasts, ...), and it takes coaching: a tip the dash\n"
                   "  says on the phone (\"Turn 3, brake later\") is applied to the\n"
                   "  corner ahead. It also drives the dash's speed, rpm and gear.\n"
                   "  Set how good it is (Experience) and which habits it gets (Habits).\n"
                   "  Each corner it drives is printed to the console as a [drive] line.")
    v.addLayout(_row(QLabel("Driver"), drv))

    exp = _slider(0, 100, int(round(sim.experience * 100)))
    exp_lbl = QLabel(lap_driver.level_name(sim.experience)); exp_lbl.setFixedWidth(78)
    exp.setToolTip("The lap driver's experience, Novice .. Pro:\n"
                   "  Pro - consistent, no habits (sets a best lap; a coach stays quiet)\n"
                   "  Intermediate - a habit in 1-2 corners at a time, usually fixed when coached\n"
                   "  Novice - habits in up to 5 corners, often not fixed or overdone when\n"
                   "  coached, the odd one-off mistake; less consistent from lap to lap\n"
                   "Changes from the next lap.")
    v.addLayout(_row(QLabel("Experience"), exp, exp_lbl))
    focus_items = [("Any", None), ("Rare tips", "rare"), ("Brake early", "brake_early"),
                   ("Brake late", "brake_late"), ("Slow apex", "slow_apex"), ("Approach line", "line"),
                   ("Turn in early", "early_turnin"), ("Turn in late", "late_turnin"),
                   ("Coasting", "coasting"), ("Late on power", "late_power"),
                   ("Lift (flat corner)", "lift"), ("Brake scatter", "scatter")]
    hab = _combo([t for t, _ in focus_items], 10)
    hab.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    hab.setToolTip("Which habits the lap driver gets:\n"
                   "  Any - all kinds\n"
                   "  Rare tips - the ones behind a coach's rarest prompts: approach line\n"
                   "  (\"approach further left\"), turn-in (\"turn in later\"), coasting, a lift\n"
                   "  One habit - only that one, in every corner that can show it, to hear its\n"
                   "  prompt on purpose (habits come quickly, at any experience)\n"
                   "Line and turn-in habits only go in corners a coach can read them in\n"
                   "(not hairpins); a lift only in a corner taken without braking.")
    v.addLayout(_row(QLabel("Habits"), hab))

    def opts(*_):
        e = exp.value() / 100.0
        exp_lbl.setText(lap_driver.level_name(e))
        sim.set_experience(e, focus_items[hab.currentIndex()][1])
    exp.valueChanged.connect(opts)
    hab.currentIndexChanged.connect(opts)

    def drv_changed(i):
        sim.set_driver("lap" if i else None)
        exp.setEnabled(bool(i)); hab.setEnabled(bool(i))
    exp.setEnabled(False); hab.setEnabled(False)

    fix = _combo(["3D fix", "2D fix", "No fix"], 5)
    sats = QSpinBox(); sats.setRange(0, 40); sats.setValue(sim.sats)
    v.addLayout(_row(QLabel("Fix"), fix, 1, QLabel("Sats"), sats))

    status = _muted(sim.status_text())
    v.addWidget(status)

    def toggled(on):
        sim.set_enabled(on)
        if on and on_enable:
            on_enable()
    en.toggled.connect(toggled)
    hz.valueChanged.connect(sim.set_hz)
    course.currentIndexChanged.connect(sim.set_course)
    drv.currentIndexChanged.connect(drv_changed)
    fix.currentIndexChanged.connect(lambda i: setattr(sim, "fix", (3, 2, 0)[i]))
    sats.valueChanged.connect(lambda n: setattr(sim, "sats", n))
    t = QTimer(box)
    t.timeout.connect(lambda: status.setText(sim.status_text()))
    t.start(500)
    box.enable_box = en                  # (tests / host access)
    return box


def tpms_group(sim):
    box = QGroupBox("TPMS  (tire pressures \u2192 tpms)")
    v = _vbox(box)

    src = _combo(["Off", "USB", "CAN"], 4)
    src.setToolTip("Where the firmware gets tire data (tpms.source): off,\n"
                   "the USB receiver kit, or a Tiremagic CAN receiver")
    src.setCurrentIndex(1)
    units = _combo(["psi", "bar", "kPa"], 3)
    units.setToolTip("The unit the firmware is set to (tpms.units / pressureText)")
    v.addLayout(_row(QLabel("Source"), src, 1, QLabel("Units"), units))

    rec = QCheckBox("Receiver connected"); rec.setChecked(True)
    pair = _combo(["\u2013"] + TIRES, 3)
    pair.setToolTip("A tire whose sensor is being paired (tpms.pairingTyre / pairingMessage)")
    v.addLayout(_row(rec, 1, QLabel("Pairing"), pair))

    lows = []
    for axle in (0, 1):
        sp = QDoubleSpinBox(); sp.setRange(0, 60); sp.setDecimals(1); sp.setSingleStep(0.5)
        sp.setValue(sim.low_psi[axle]); sp.setSpecialValueText("off")
        sp.setToolTip("Low-pressure alarm for the %s tires, psi (0 = off): tpms.%s in kPa.\n"
                      "Dropping 2 psi or more within 10 s raises the 'dropping' alarm."
                      % (("front", "lowFront"), ("rear", "lowRear"))[axle])
        lows.append(sp)
    v.addLayout(_row(QLabel("Low alarm <"), 1, QLabel("front"), lows[0], QLabel("rear"), lows[1]))

    v.addWidget(_muted("Pressure (psi)  \u00b7  air temperature (\u00b0C)"))
    for i, name in enumerate(TIRES):
        nl = QLabel(name); nl.setFixedWidth(20)
        ps = _slider(0, 600, int(sim.psi[i] * 10))
        pl = QLabel("%.1f" % sim.psi[i]); pl.setFixedWidth(30)
        pl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        ts = _slider(-20, 120, int(sim.temp[i]))
        tl = QLabel("%d\u00b0C" % sim.temp[i]); tl.setFixedWidth(36)
        tl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        h = _row(nl, ps, pl, ts, tl)
        h.setStretch(1, 3)
        h.setStretch(3, 2)
        v.addLayout(h)

        def p_changed(val, i=i, pl=pl):
            pl.setText("%.1f" % (val / 10.0)); sim.set_pressure(i, val / 10.0)

        def t_changed(val, i=i, tl=tl):
            tl.setText("%d\u00b0C" % val); sim.set_temp(i, val)
        ps.valueChanged.connect(p_changed)
        ts.valueChanged.connect(t_changed)

    for label, tip, setter in (
            ("Not heard", "Sensors the receiver has stopped hearing (status 3);\n"
                          "any number of tires at once", sim.set_not_heard),
            ("Low batt.", "Low sensor battery (reported by CAN sensors only)", sim.set_low_batt)):
        lab = QLabel(label); lab.setFixedWidth(70); lab.setToolTip(tip)
        boxes = []
        for i, name in enumerate(TIRES):
            cb = QCheckBox(name); cb.setToolTip(tip)
            cb.toggled.connect(lambda on, i=i, f=setter: f(i, on))
            boxes.append(cb)
        v.addLayout(_row(lab, *boxes))

    src.currentIndexChanged.connect(lambda i: sim.set_source(("off", "usb", "can")[i]))
    units.currentTextChanged.connect(sim.set_units)
    rec.toggled.connect(sim.set_receiver)
    lows[0].valueChanged.connect(lambda x: sim.set_low(0, x))
    lows[1].valueChanged.connect(lambda x: sim.set_low(1, x))
    pair.currentIndexChanged.connect(lambda i: sim.set_pairing(i - 1))
    return box


def sound_group(sim):
    box = QGroupBox("Phone sound  (\u2192 webcontrol)")
    v = _vbox(box)
    phones = QSpinBox(); phones.setRange(0, 5); phones.setValue(sim.soundPhones)
    phones.setToolTip("Phones on the IC7's Wi-Fi with the web page open and sound on\n"
                      "(webcontrol.soundPhones). 0 = nobody listening: say() and beep()\n"
                      "return false and nothing plays. Here, this computer plays it.")
    test = QPushButton("Test")
    test.setToolTip("What the phone plays when you tap its speaker button:\n"
                    "two beeps, then \"Sound on\"")

    def do_test():
        sim.beep(880, 150, 2)
        sim.say("Sound on")
    test.clicked.connect(do_test)
    v.addLayout(_row(QLabel("Phones listening"), phones, 1, test))
    ans = QCheckBox("Phone answers"); ans.setChecked(True)
    ans.setToolTip("Untick for a phone that is out of range, locked or has its page\n"
                   "closed: nothing plays, and soundFinished(reported = false)\n"
                   "comes about 3 s after the sound should have ended")
    ans.toggled.connect(sim.set_answers)
    v.addWidget(ans)
    status = _muted(sim.status_text())
    v.addWidget(status)
    phones.valueChanged.connect(sim.set_phones)
    t = QTimer(box)
    t.timeout.connect(lambda: status.setText(sim.status_text()))
    t.start(300)
    box.phones_box = phones              # (tests / host access)
    return box


def laptimer_group(sim):
    """The phone web page's LAPTIMER page (6.15 beta 5): while the dash has sent
    buttons, a LAPTIMER button opens a page of big buttons, two per row - the
    label large, its value under it; CLOSE goes back. A tap sends
    webcontrol.laptimerButton(buttonId) to the dash; a button with confirm: true
    asks "TAP AGAIN TO CONFIRM" first (for 3 s)."""
    box = QGroupBox("Phone LAPTIMER page  (\u2192 webcontrol)")
    v = _vbox(box)
    v.addWidget(_muted("For a passenger or the pits, not for the driver while moving."))
    opener = QPushButton("LAPTIMER")
    opener.setMinimumHeight(34)
    opener.setStyleSheet("font-weight:bold;")
    opener.setToolTip("The LAPTIMER button in the phone page's top bar (while the dash has sent buttons)")
    opener.clicked.connect(lambda: sim.set_open(True))
    v.addWidget(opener)
    grid_host = QWidget()
    grid = QGridLayout(grid_host)
    grid.setContentsMargins(0, 2, 0, 2)
    grid.setSpacing(6)
    v.addWidget(grid_host)
    closer = QPushButton("CLOSE")
    closer.clicked.connect(lambda: sim.set_open(False))
    v.addWidget(closer)
    status = _muted("")
    v.addWidget(status)
    armed = {}                               # id -> QTimer while "TAP AGAIN TO CONFIRM" shows
    widgets = {}

    def face(btn, b, confirming):
        btn._title.setText("TAP AGAIN TO CONFIRM" if confirming else b["label"])
        btn._value.setText(b["label"] if confirming else (b["value"] or " "))
        btn.setStyleSheet("QPushButton { background:#5a2a12; }" if confirming else "")

    def tap(b):
        btn = widgets.get(b["id"])
        if b["confirm"] and b["id"] not in armed:
            t = QTimer(box)
            t.setSingleShot(True)

            def disarm(bid=b["id"]):
                armed.pop(bid, None)
                if bid in widgets:
                    face(widgets[bid], widgets[bid]._b, False)
            t.timeout.connect(disarm)
            t.start(3000)
            armed[b["id"]] = t
            face(btn, b, True)
            return
        t = armed.pop(b["id"], None)
        if t:
            t.stop()
        if btn:
            face(btn, b, False)
        sim.press(b["id"])
        status.setText(sim.lt_note)

    def rebuild():
        ids = [b["id"] for b in sim.lt_buttons]
        for k in list(armed):                # (a confirm in progress survives a value update)
            if k not in ids:
                armed.pop(k).stop()
        widgets.clear()
        while grid.count():
            w = grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, b in enumerate(sim.lt_buttons):
            btn = QPushButton()
            btn.setMinimumHeight(50)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            lay = QVBoxLayout(btn)
            lay.setContentsMargins(8, 4, 8, 4)
            lay.setSpacing(0)
            title, value = QLabel(), QLabel()
            title.setStyleSheet("font-weight:bold;font-size:13px;")
            value.setStyleSheet("color:#8a93a3;font-size:11px;")
            for lab in (title, value):
                lab.setAttribute(Qt.WA_TransparentForMouseEvents)
                lab.setAlignment(Qt.AlignCenter)
                lab.setWordWrap(True)
                lay.addWidget(lab)
            btn._title, btn._value, btn._b = title, value, b
            face(btn, b, b["id"] in armed)
            btn.setToolTip("id: %s%s" % (b["id"], "  (asks to confirm)" if b["confirm"] else ""))
            btn.clicked.connect(lambda _=False, b=b: tap(b))
            widgets[b["id"]] = btn
            grid.addWidget(btn, i // 2, i % 2)
        have = bool(sim.lt_buttons)
        opener.setVisible(have and not sim.lt_open)
        grid_host.setVisible(have and sim.lt_open)
        closer.setVisible(have and sim.lt_open)
        if sim.lt_note and not sim.lt_note.startswith("Sent"):
            status.setText(sim.lt_note)
        elif not have:
            status.setText("No LAPTIMER button: the dash hasn't sent buttons "
                           "(webcontrol.setLaptimerButtons).")
        elif not sim.lt_open:
            status.setText("%d buttons from the dash - LAPTIMER opens them" % len(sim.lt_buttons))
        else:
            status.setText(sim.lt_note or "%d buttons from the dash" % len(sim.lt_buttons))
    sim.buttonsChanged.connect(rebuild)
    rebuild()
    box.grid, box.opener, box.closer = grid, opener, closer     # (tests)
    return box
