"""Wheelspin and lock-up for the simulated car.

The simulator had one speed: the dash's speeddata and the GPS always agreed. Here the
ROAD speed (Speed slider, Demo or lap driver) goes to the GPS, and the WHEEL speed, which the
dash gets as speeddata, moves away from it while a button in the GPS panel is held.
"""
import sys
import time

if "PySide6.QtCore" in sys.modules:
    from PySide6.QtCore import QObject, QTimer
    from PySide6.QtWidgets import QPushButton
else:
    from PyQt5.QtCore import QObject, QTimer
    from PyQt5.QtWidgets import QPushButton

STEP_MS = 40
BUILD_UP_S = 0.4            # button down to full slip
RECOVER_S = 0.5             # button up to full grip
GPS_LATE_S = 0.2            # GPS speed arrives this late (slider and Demo): an estimate, not measured in a car
LOCKED_SLOWING = 25.0       # km/h lost each second with the wheels locked (slider and Demo)


class WheelSlip(QObject):
    def __init__(self, data, lap_driving, parent=None):
        super().__init__(parent)
        self.data = data
        self.lap_driving = lap_driving      # callable: True while a lap driver moves the car
        self.wanted = ""                    # "", "spin" or "lock": the button held down
        self.spin = 0.0                     # 0 grip .. 1 full wheelspin
        self.lock = 0.0                     # 0 rolling .. 1 wheels stopped
        self.lost = 0.0                     # km/h the car has slowed while locked
        self.history = []                   # (time, road speed) for the GPS delay
        self.driven_speed = float(data._v.get("speeddata", 0) or 0)
        self.timer = QTimer(self)
        self.timer.setInterval(STEP_MS)
        self.timer.timeout.connect(self.step)

    def road_speed(self):
        """km/h over the ground, now."""
        return max(0.0, self.driven_speed - self.lost)

    def gps_speed(self):
        """The road speed as the GPS gives it, a little late. Asked for at every GPS packet."""
        now = time.monotonic()
        self.history.append((now, self.road_speed()))
        while len(self.history) > 1 and self.history[1][0] <= now - GPS_LATE_S:
            self.history.pop(0)
        return self.history[0][1]

    def wheel_speed(self, driven_speed):
        """km/h at the wheels, for a new driven speed: what the dash gets."""
        self.driven_speed = float(driven_speed or 0)
        if not (self.spin or self.lock or self.lost):
            return driven_speed
        road = self.road_speed()
        return round((road + self.spin * (25.0 + 0.35 * road)) * (1.0 - self.lock))

    def hold(self, which):
        self.wanted = which
        self.timer.start()

    def release(self):
        self.wanted = ""

    def step(self):
        seconds = STEP_MS / 1000.0

        def towards(value, on):
            change = seconds / BUILD_UP_S if on else -seconds / RECOVER_S
            return max(0.0, min(1.0, value + change))
        self.spin = towards(self.spin, self.wanted == "spin")
        self.lock = towards(self.lock, self.wanted == "lock")
        if self.lap_driving():
            self.lost = 0.0                 # the lap driver sets the GPS speed itself
        elif self.wanted == "lock":
            self.lost = min(self.driven_speed, self.lost + LOCKED_SLOWING * seconds)
        else:
            self.lost = max(0.0, self.lost - LOCKED_SLOWING * seconds)
        self.data.set("speeddata", self.driven_speed)
        if not (self.wanted or self.spin or self.lock or self.lost):
            self.timer.stop()


def slip_buttons(slip):
    buttons = []
    for text, which, tip in (
            ("Wheelspin", "spin", "Hold: the wheels turn faster than the GPS speed"),
            ("Lock-up", "lock", "Hold: the wheels stop, the GPS speed drops more slowly")):
        button = QPushButton(text)
        button.setToolTip(tip)
        button.pressed.connect(lambda which=which: slip.hold(which))
        button.released.connect(slip.release)
        buttons.append(button)
    return buttons
