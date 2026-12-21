"""A simulated driver for the GPS course: laps that vary like a real person's.

Used by hw_sim.RaceBoxSim when the GPS panel's Driver is set to a lap driver.
Instead of following the Speed slider, the car brakes into each corner, takes a
line through it (outside, inside at the apex, outside again) and drives out.

It drives like a person, which is what a lap-timer coach is built to read:

  * consistent      - from lap to lap the brake points, apex speeds and lines
                      vary only a little (less than a coach's thresholds)
  * habits          - a fault in one corner that lasts a few laps (so a coach
                      sees the pattern): see HABITS. Each one costs real time,
                      but stays inside what a coach treats as "an odd lap".
  * listens         - when the simulated phone says a coaching tip ("Turn 3,
                      brake later"), the driver applies it to the corner ahead:
                      usually fixes the habit, sometimes overcorrects (brakes
                      too late instead), sometimes doesn't manage it.

Experience (0 novice .. 1 pro, see config()): Pro has no habits (it sets a best
lap; the coach should stay quiet); Intermediate has a habit in 1-2 corners at a
time and usually fixes it when coached; Novice has habits in up to 3 corners (a coach tips 3 a lap),
fixes them less often, overdoes it more, and makes the odd one-off mistake.
(The old style names still work: "clean" = Pro, "mixed" = Intermediate,
"messy" = near Novice.) A habit focus picks which habits it gets: "rare" = the
ones behind a coach's rarest prompts (approach line, turn-in, coasting, a lift),
or any one habit, to hear its prompt on purpose.

Each corner it drives is printed as a "[drive]" line (what it did and which
habit it had), and each tip it hears as "[drive] heard ...", so a coaching
prompt can be checked against what really happened.

The courses are simplified (a smooth path through start/finish and the split
points), so the corners are not the real track's, but they are real corners
for the car: grip-limited speeds, braking and lateral g all follow the path.
No Qt here.
"""
import math
import random
import re

G = 9.80665
VTOP = 58.0                 # m/s (~209 km/h): a quick road car on a short straight
A_LAT = 1.10 * G            # cornering grip
BRAKE = 1.00 * G            # normal hard braking
A_ACC0 = 0.55 * G           # launch acceleration, falling with speed (drag)
LIFT = 0.22 * G             # off the throttle in a corner
COAST = 0.10 * G            # off both pedals
SWING = 3.5                 # line: metres either side of the centre line
MAX_OFF = 6.0               # never further than this from the centre (gates are 15+ m)
LINE_S = 3.5                # line: turn-in / exit length = this many seconds at apex
                            # speed (35-220 m), so a fast corner's line is long and
                            # adds little cornering of its own
COACHABLE_KMH = 140         # corners slower than this are tight enough for a coach

# Experience: 1 = pro (no habits), 0.5 = intermediate (the "mixed" driver), 0 = novice.
LEVELS = [(0.0, "Novice"), (0.25, "Club"), (0.5, "Intermediate"), (0.75, "Experienced"), (1.0, "Pro")]
STYLE_EXP = {"clean": 1.0, "mixed": 0.5, "messy": 0.15}
# the habits behind a coach's rarest prompts (approach line, turn-in, coasting, a lift)
RARE = ("line", "early_turnin", "late_turnin", "coasting", "lift")
RARE_WEIGHT = {"line": 4, "early_turnin": 4, "late_turnin": 4, "lift": 4, "coasting": 1}


def level_name(exp):
    return min(LEVELS, key=lambda L: abs(L[0] - exp))[1]


def config(exp, focus=None):
    """Driving settings for an experience level (0 novice .. 1 pro), between the
    novice / intermediate / pro points below. With a habit focus, habits come
    quickly even for a good driver (that's what it's for)."""
    exp = min(1.0, max(0.0, float(exp)))
    pts = {0.0: dict(noise=1.8, p_new=0.40, max_on=3, start=2, lo=4, hi=9, fix=0.35, over=0.30, p_odd=0.08),
           0.5: dict(noise=1.0, p_new=0.18, max_on=2, start=3, lo=3, hi=6, fix=0.70, over=0.15, p_odd=0.0),
           1.0: dict(noise=0.4, p_new=0.0, max_on=0, start=99, lo=1, hi=1, fix=1.0, over=0.0, p_odd=0.0)}
    a, b = (0.0, 0.5) if exp <= 0.5 else (0.5, 1.0)
    w = (exp - a) / (b - a)
    c = {k: pts[a][k] + (pts[b][k] - pts[a][k]) * w for k in pts[a]}
    cfg = dict(noise=c["noise"], p_new=c["p_new"], max_on=int(round(c["max_on"])),
               start=int(round(c["start"])), last=(int(round(c["lo"])), int(round(c["hi"]))),
               fix=c["fix"], over=c["over"], p_odd=c["p_odd"])
    if exp >= 0.95:
        cfg.update(p_new=0.0, max_on=0, start=99)
    if focus:
        cfg.update(p_new=max(cfg["p_new"], 0.35), max_on=max(cfg["max_on"], 2), start=min(cfg["start"], 3),
                   last=(max(cfg["last"][0], 3), max(cfg["last"][1], 6)), p_odd=0.0)
    return cfg



# habit: (what the driver does, what a coach should say about it)
HABITS = {
    "brake_early": ("brakes early and rolls to the turn-in", "brake later"),
    "brake_late": ("brakes late, too fast at the turn-in, runs wide", "brake earlier"),
    "slow_apex": ("over-slows: apex speed down", "more speed at the apex"),
    "line": ("approaches off the outside of the track", "approach further left / right"),
    "early_turnin": ("turns in early, apexes early", "turn in later"),
    "late_turnin": ("turns in late, apexes late", "turn in earlier"),
    "coasting": ("comes off the brake early and coasts", "less coasting, throttle sooner"),
    "late_power": ("waits after the apex to get on the power", "earlier on the power"),
    "lift": ("lifts in a corner that's flat out", "steady throttle through, no lift"),
    "scatter": ("brake point all over the place", "same brake marker"),
}
# a coach's tip -> the habit it is about
TIP_HABIT = [(r"brake .*later|brake later", "brake_early"), (r"brake .*earlier|brake earlier", "brake_late"),
             (r"apex speed|more speed at the apex", "slow_apex"), (r"approach", "line"),
             (r"turn in .*later|apex later", "early_turnin"), (r"turn in .*earlier|apex earlier", "late_turnin"),
             (r"coast", "coasting"), (r"on the power", "late_power"), (r"no lift", "lift"),
             (r"same brake marker", "scatter")]
KEEP_BRAKE = ("slow_apex", "line", "early_turnin", "late_turnin", "coasting", "late_power", "lift")
OVERDO = {"brake_early": "brake_late", "brake_late": "brake_early",
          "early_turnin": "late_turnin", "late_turnin": "early_turnin"}


# ---------------------------------------------------------------------------
#  A lap-timer coach's corners (a port of Coach.js: detectCorners() and the
#  curvature in build()), so the driver puts habits only in corners a coach
#  coaches and calls them by the same numbers
# ---------------------------------------------------------------------------
C_DS, C_MIN_R, C_PEAK_R, C_MIN_LEN, C_MERGE, C_SUSTAIN = 2.0, 200.0, 130.0, 12.0, 30.0, 20.0


def _mov_avg(a, w):
    n, h = len(a), w // 2
    out, tot, cnt = [0.0] * n, 0.0, 0
    for i in range(min(n, h)):
        tot += a[i]; cnt += 1
    for i in range(n):
        add, rem = i + h, i - h - 1
        if add < n:
            tot += a[add]; cnt += 1
        if rem >= 0:
            tot -= a[rem]; cnt -= 1
        out[i] = tot / cnt
    return out


def _split_double_apex(absk, s, a, b):
    n, MINSUB, DIP, PEAKGAP = b - a + 1, 35.0, 0.45, 55.0
    if n < 12 or (s[b] - s[a]) < 2 * MINSUB:
        return [(a, b)]
    best, best_sc = -1, 1e9
    for i in range(a + 2, b - 1):
        if absk[i] > absk[i - 1] or absk[i] > absk[i + 1]:
            continue
        lp = rp = 0.0
        ilp, irp = a, i
        for j in range(a, i):
            if absk[j] > lp:
                lp, ilp = absk[j], j
        for j in range(i, b + 1):
            if absk[j] > rp:
                rp, irp = absk[j], j
        lower = min(lp, rp)
        if lower <= 0 or absk[i] / lower > DIP:
            continue
        if s[irp] - s[ilp] < PEAKGAP or s[i] - s[a] < MINSUB or s[b] - s[i] < MINSUB:
            continue
        if absk[i] / lower < best_sc:
            best_sc, best = absk[i] / lower, i
    return [(a, b)] if best < 0 else [(a, best), (best, b)]


def coach_corners(xs, ys):
    """Corners as Coach.js finds them on a lap's line (points every C_DS metres
    from the start line, x east / y north): [(number, apex distance m, left?)]."""
    m = len(xs)
    gs = [i * C_DS for i in range(m)]
    sx, sy = _mov_avg(xs, 11), _mov_avg(ys, 11)
    h = []
    for i in range(m):
        a, b = max(0, i - 1), min(m - 1, i + 1)
        h.append(math.atan2(sy[b] - sy[a], sx[b] - sx[a]))
    for i in range(1, m):
        d = h[i] - h[i - 1]
        while d > math.pi:
            d -= 2 * math.pi
        while d < -math.pi:
            d += 2 * math.pi
        h[i] = h[i - 1] + d
    k = []
    for i in range(m):
        a, b = max(0, i - 1), min(m - 1, i + 1)
        k.append((h[b] - h[a]) / max(C_DS, gs[b] - gs[a]))
    k = _mov_avg(k, 5)
    thr, pthr = 1 / C_MIN_R, 1 / C_PEAK_R
    regions, i = [], 0
    while i < m:
        if abs(k[i]) <= thr:
            i += 1
            continue
        j = i
        while j + 1 < m and abs(k[j + 1]) > thr and (k[j + 1] > 0) == (k[i] > 0):
            j += 1
        regions.append((i, j))
        i = j + 1
    merged = []
    for r in regions:
        if merged:
            p = merged[-1]
            if gs[r[0]] - gs[p[1]] < C_MERGE and (k[r[0]] > 0) == (k[p[0]] > 0):
                mp = max(abs(k[q]) for q in range(p[0], p[1] + 1))
                mr = max(abs(k[q]) for q in range(r[0], r[1] + 1))
                gmin = min(abs(k[q]) for q in range(p[1], r[0] + 1))
                if gmin >= min(mp, mr) * 0.35:
                    merged[-1] = (p[0], r[1])
                    continue
        merged.append(r)
    absk = [abs(x) for x in k]
    parts = []
    for a, b in merged:
        parts += _split_double_apex(absk, gs, a, b)
    out = []
    for a, b in parts:
        pk, ip, held = 0.0, a, 0.0
        for j in range(a, b + 1):
            if absk[j] > pk:
                pk, ip = absk[j], j
            if absk[j] >= pthr:
                held += C_DS
        if pk < pthr or gs[b] - gs[a] < C_MIN_LEN or held < C_SUSTAIN:
            continue
        out.append((len(out) + 1, gs[ip], k[ip] > 0))
    return out


def a_acc(v):
    return A_ACC0 * max(0.04, 1.0 - (v / VTOP) ** 2)


class Corner(object):
    def __init__(self, name, apex, right, v_lim):
        self.name, self.apex, self.right, self.v_lim = name, apex, right, v_lim
        self.v_lim_c = v_lim                 # (from the centre line: for sorting corners into kinds)
        self.coachable = v_lim * 3.6 < COACHABLE_KMH
        self.flat = False                    # taken without braking (from the last clean plan)
        self.brake_m = 0.0                   # its usual braking distance (same)
        self.gap = 1e9                       # metres from the previous coached corner's apex


def _wrap(d, n):
    """Signed shortest distance on a loop of n metres."""
    return (d + n / 2.0) % n - n / 2.0


class LapDriver(object):
    def __init__(self, course, style="mixed", seed=None, log=None, experience=None, focus=None):
        self.course = course
        self.experience = STYLE_EXP.get(style, 0.5) if experience is None else float(experience)
        self.focus = focus or None          # None, "rare" or one habit (a HABITS key)
        self.cfg = config(self.experience, self.focus)
        self.style = level_name(self.experience)
        self.rnd = random.Random(seed)
        self.log = log                      # callable(str) for the "[drive]" lines
        self.n = n = max(100, int(course.length))
        self.ds = course.length / n
        # grip-limited speed along the path, from curvature over 12 m
        self.vlim, self.right = [], []
        for i in range(n):
            s = i * self.ds
            h1, h2 = course.heading(s - 6.0), course.heading(s + 6.0)
            dh = ((h2 - h1 + 540.0) % 360.0) - 180.0        # + = turning right
            k = abs(math.radians(dh)) / 12.0
            self.vlim.append(min(VTOP, math.sqrt(A_LAT / k)) if k > 1e-6 else VTOP)
            self.right.append(dh > 0)
        self.corners = self._find_corners()
        self.hold_until = 0                 # no new habits before this lap (a coach's first laps)
        self.habits = {}                    # corner name -> {kind, mag, laps}
        self.gone = {}                      # corner name -> (kind, lap) of a habit that just wore off
        self.last_odd = {}                  # corner name -> (kind, lap) of the last one-off mistake
        self.s = 0.0
        self.v = 0.0
        self.lap = 0
        self.last_report = ""
        self.pedal = "on"
        self.k = [1.0] * n                  # metres on the car's line per metre of centre line
        self._new_lap()
        self._match_coach()
        self._path_physics()
        self._plan()

    # -- course ----------------------------------------------------------------
    def _find_corners(self):
        n, vl, win = self.n, self.vlim, int(60 / self.ds)
        cand = []
        for i in range(n):
            if vl[i] >= 0.92 * VTOP:
                continue
            if all(vl[i] <= vl[(i + d) % n] for d in range(-win, win + 1)):
                cand.append(i)
        keep = []
        for i in cand:                       # one per corner: merge minima within 80 m
            if keep and abs(_wrap(i - keep[-1], n)) * self.ds < 80:
                if vl[i] < vl[keep[-1]]:
                    keep[-1] = i
                continue
            keep.append(i)
        if len(keep) > 1 and abs(_wrap(keep[0] - keep[-1], n)) * self.ds < 80:
            keep.pop(0 if vl[keep[-1]] < vl[keep[0]] else -1)
        keep.sort()
        return [Corner("T%d" % (k + 1), i, self.right[i], vl[i]) for k, i in enumerate(keep)]

    def _turn_in(self, c, off):
        """Where a coach would put this corner's turn-in, on the clean line (`off`):
        the corner is where it's tighter than 200 m radius; the turn-in is where the
        car has turned 15 % of it (at least 8 degrees), counted from 40 m before,
        the heading taken from the position 8 m back (as Coach.js does).
        Keeps (index, threshold rad, heading-turned function) for turn-in habits."""
        n, ds, vl = self.n, self.ds, self.vlim
        v200 = math.sqrt(A_LAT * 200.0)
        r0 = r1 = c.apex
        while vl[(r0 - 1) % n] < v200 and (c.apex - r0) * ds < 400:
            r0 -= 1
        while vl[(r1 + 1) % n] < v200 and (r1 - c.apex) * ds < 400:
            r1 += 1
        i0 = r0 - int(40 / ds)
        back = max(1, int(round(8.0 / ds)))
        course = self.course

        def pos(i):
            s = i * ds
            x, y = course.point(s)
            h = math.radians(course.heading(s))
            o = off[i % n]
            return x - o * math.cos(h), y + o * math.sin(h)

        def head(i):
            (x0, y0), (x1, y1) = pos(i - back), pos(i)
            return math.degrees(math.atan2(x1 - x0, y1 - y0))
        h0 = head(i0)

        def turned(i):
            return abs(math.radians(((head(i) - h0 + 540.0) % 360.0) - 180.0))
        tot = turned(r1)
        th = max(math.radians(8), 0.15 * tot)
        ti = i0
        while ti < r1 and turned(ti) < th:
            ti += 1
        c.ti, c.th, c.turned = ti, th, turned

    def _path_physics(self):
        """Speeds are the car's real speed on its own line (what its GPS reports):
        the grip limit comes from the line's own curvature, and braking / coasting /
        acceleration act over the line's real length (k metres per metre of centre
        line - under 1 on the inside of a corner)."""
        n, ds, off, course = self.n, self.ds, self._base_off, self.course
        P = []
        for i in range(n):
            x, y = course.point(i * ds)
            h = math.radians(course.heading(i * ds))
            P.append((x - off[i] * math.cos(h), y + off[i] * math.sin(h)))
        self.k = [math.hypot(P[(i + 1) % n][0] - P[i - 1][0], P[(i + 1) % n][1] - P[i - 1][1]) / (2 * ds)
                  for i in range(n)]
        w = max(1, int(round(6.0 / ds)))
        vl = []
        for i in range(n):
            (ax, ay), (bx, by), (cx, cy) = P[(i - 2 * w) % n], P[i], P[(i + 2 * w) % n]
            h1, h2 = math.atan2(bx - ax, by - ay), math.atan2(cx - bx, cy - by)
            dh = abs((h2 - h1 + math.pi) % (2 * math.pi) - math.pi)
            length = sum(self.k[(i + d) % n] for d in range(-2 * w, 2 * w)) * ds
            kap = dh / max(1e-6, length / 2.0)
            vl.append(min(VTOP, math.sqrt(A_LAT / kap)) if kap > 1e-6 else VTOP)
        self.vlim = vl
        for c in self.corners:
            c.v_lim = min(vl[(c.apex + d) % n] for d in range(-int(20 / ds), int(20 / ds) + 1))

    def _match_coach(self):
        """Find the corners a coach would (on this lap's clean line), and use them:
        only those take habits, and they get the coach's numbers (T1 = its Turn 1).
        The driver's other bends are called B1, B2, ..."""
        n, ds, off = self.n, self.ds, self._base_off
        xs, ys = [], []
        s = 0.0
        while s < self.course.length:
            i = int(s / ds) % n
            x, y = self.course.point(s)
            h = math.radians(self.course.heading(s))
            xs.append(x - off[i] * math.cos(h))
            ys.append(y + off[i] * math.sin(h))
            s += C_DS
        self.coach_turns = coach_corners(xs, ys)
        bends = 0
        for c in self.corners:
            best = None
            for num, sa, left in self.coach_turns:
                d = abs(_wrap(sa / ds - c.apex, n)) * ds
                if d < 60 and (best is None or d < best[0]):
                    best = (d, num)
            if best:
                c.name, c.coachable = "T%d" % best[1], True
            else:
                bends += 1
                c.name, c.coachable = "B%d" % bends, False
        coached = [c for c in self.corners if c.coachable]
        for i, c in enumerate(coached):
            prev = coached[i - 1]
            c.gap = (_wrap(c.apex - prev.apex, n) % n) * ds if len(coached) > 1 else 1e9

    def new_session(self):
        """A lap timer started a new session: drive clean for its coach's first laps
        (they set its targets), then the habits come, one at a time."""
        self.habits.clear()
        self.hold_until = self.lap + 3       # (heard during session lap 2: habits from session lap 4)
        for k, pr in enumerate(self.params):
            pr["habit"] = None
            pr["odd"] = None
        self._replan()
        if self.log:
            self.log("new session heard: clean laps for the coach's first laps, habits from lap %d" % self.hold_until)

    def set_experience(self, exp, focus=None):
        """Change the driver's level / habit focus from the next lap on (habits it
        has now carry on, and wear off or get coached away as usual)."""
        self.experience = min(1.0, max(0.0, float(exp)))
        self.focus = focus or None
        self.cfg = config(self.experience, self.focus)
        self.style = level_name(self.experience)
        if self.focus:                       # habits of other kinds go (it's a test of that one)
            want = self._focus_kinds()
            for name in list(self.habits):
                if self.habits[name]["kind"] not in want:
                    del self.habits[name]

    def focus_name(self):
        return {"rare": "rare tips"}.get(self.focus, (self.focus or "any").replace("_", " "))

    def _focus_kinds(self):
        if self.focus == "rare":
            return set(RARE)
        if self.focus in HABITS:
            return {self.focus}
        return set(HABITS)

    # -- habits ----------------------------------------------------------------
    def _habit_kinds(self, c):
        kinds = ["brake_early", "brake_late", "slow_apex", "line", "early_turnin",
                 "late_turnin", "coasting", "late_power", "scatter"]
        if c.flat:
            kinds = ["lift", "slow_apex", "line", "early_turnin", "late_turnin", "late_power"]
        if c.brake_m < 45:                   # short braking: no room to coast / brake harder / later
            kinds = [k for k in kinds if k not in ("coasting", "slow_apex", "brake_late")]
        if c.gap < 150:                      # right after another corner: no approach to read
            kinds = [k for k in kinds if k not in ("early_turnin", "late_turnin", "line", "coasting")]
        if c.v_lim_c * 3.6 < 70:             # a hairpin: too short a turn-in to read a line in
            kinds = [k for k in kinds if k != "line"]
        if c.v_lim_c * 3.6 < 60:
            kinds = [k for k in kinds if k not in ("early_turnin", "late_turnin")]
        if self.focus:                       # only the habits asked for (none if this corner can't show them)
            want = self._focus_kinds()
            kinds = [k for k in kinds if k in want]
        return kinds

    def _new_habit(self, c, kind=None, laps=None):
        r = self.rnd
        if not kind:
            kinds = self._habit_kinds(c)
            if not kinds:
                return None
            # rare tips: the line and turn-in ones first wherever the corner can show them
            wts = [RARE_WEIGHT.get(k, 1) if self.focus == "rare" else 1 for k in kinds]
            kind = r.choices(kinds, weights=wts)[0]
        mag = {"brake_early": r.uniform(15, 35), "brake_late": r.uniform(10, 22),
               "slow_apex": r.uniform(4, 9), "line": r.uniform(4.6, 5.6),
               "early_turnin": r.uniform(11, 18), "late_turnin": r.uniform(11, 18),
               "coasting": r.uniform(1.0, 1.6), "late_power": r.uniform(20, 40),
               "lift": r.uniform(5, 9), "scatter": r.uniform(28, 40)}[kind]
        lo, hi = self.cfg["last"]
        return dict(kind=kind, mag=mag, laps=laps if laps is not None else r.randint(max(1, lo), max(1, hi)))

    def _age_habits(self):
        """Once a lap: habits wear off; new ones appear (style permitting)."""
        cfg, r = self.cfg, self.rnd
        for name in list(self.habits):
            h = self.habits[name]
            h["laps"] -= 1
            if h["laps"] <= 0:
                del self.habits[name]
                self.gone[name] = (h["kind"], self.lap)
                if self.log:
                    self.log("%s: sorted out its %s habit by itself" % (name, h["kind"].replace("_", " ")))
        if self.lap < cfg["start"] or self.lap < self.hold_until:
            return
        new = 0
        cs = self.corners[:]
        r.shuffle(cs)
        for c in cs:                         # (one new habit a lap, two for a novice)
            if len(self.habits) >= cfg["max_on"] or new >= (2 if self.experience < 0.25 else 1):
                break
            # (the first lap habits may start - just after a coach's watching laps - always gets one)
            first = self.hold_until and self.lap == self.hold_until and not self.habits and cfg["max_on"] > 0
            if c.coachable and c.name not in self.habits and (first or r.random() < cfg["p_new"]):
                h = self._new_habit(c)
                if h:
                    self.habits[c.name] = h
                    new += 1

    # -- a lap's plan ------------------------------------------------------------
    def _new_lap(self):
        """Draw this lap's driving (noise, habits, the odd mistake) and plan it."""
        r, cfg = self.rnd, self.cfg
        if self.lap > 0:
            self._age_habits()
        nz = cfg["noise"]
        self.params = []
        for c in self.corners:
            h = self.habits.get(c.name)
            odd = None
            if not h and c.coachable and self.lap >= self.hold_until and r.random() < cfg["p_odd"]:
                odd = self._new_habit(c, laps=1)             # a one-off mistake, this lap only
                if odd:
                    self.last_odd[c.name] = (odd["kind"], self.lap)
            self.params.append(dict(
                bg=BRAKE * (1 + r.gauss(0, 0.012 * nz)),         # +-1 % braking: +-1 m brake point
                f=0.985 - abs(r.gauss(0, 0.003 * nz)),           # apex speed vs grip
                shift=r.gauss(0, 1.2 * nz),                      # apex position, m
                swing=SWING * (1 + r.gauss(0, 0.04 * nz)),
                scat=self._scatter_draw(),               # a scatter habit's draw (early / late)
                habit=h, odd=odd))
        self._plan()

    def _scatter_draw(self):
        """This lap's brake point for a scatter habit: early one lap, late the next
        (now and then twice the same way), never quite the same - spread enough that
        a coach's "mean distance from the median of the last 4" goes over 12 m."""
        r = self.rnd
        self._scat_side = -getattr(self, "_scat_side", 1) if r.random() < 0.8 else getattr(self, "_scat_side", 1)
        return self._scat_side * r.uniform(0.6, 1.0)

    def _plan(self, blend_at=None):
        # the plan without habits first: where each corner's braking starts and from
        # what speed, so a habit can move the brake point by just what it should
        self._build(habits=False)
        base = {}
        for p in self.plan:
            base[p["corner"].name] = (p.get("brake_m"), p.get("entry"), p["min"])
            p["corner"].flat = p.get("brake_m") is None
            p["corner"].brake_m = p.get("brake_m") or 0.0
        if any((pr["habit"] or pr["odd"] or {}).get("kind") in ("early_turnin", "late_turnin") for pr in self.params):
            for c in self.corners:
                if c.coachable:
                    self._turn_in(c, self._base_off)
        for pr in self.params:
            pr["bgk"] = 1.0
        # habits that keep the usual brake point: check it stayed put, else brake a
        # little harder / softer and plan again (a slower apex or a coast changes
        # how long the braking takes)
        for _ in range(3):
            self._build(habits=True, base=base, blend_at=blend_at)
            again = False
            for k, p in enumerate(self.plan):
                b0 = base.get(p["corner"].name)
                if p["kind"] in KEEP_BRAKE and b0 and b0[0] and p.get("brake_m"):
                    err = p["brake_m"] - b0[0]             # + = braking starts earlier
                    if abs(err) > 3.0:
                        pr = self.params[k]
                        pr["bgk"] = min(1.35, max(0.75, pr["bgk"] * (p["brake_m"] / max(10.0, b0[0])) ** 0.9))
                        again = True
            if not again:
                break

    def _build(self, habits=True, base=None, blend_at=None):
        n, ds = self.n, self.ds
        cap = list(self.vlim)
        dec = [BRAKE] * n
        off = [0.0] * n
        lifts = []                           # (first, last, decel) applied after braking
        self.plan = []
        idx = lambda i: int(round(i)) % n    # noqa: E731
        m = lambda metres: int(round(metres / ds))  # noqa: E731
        for k, c in enumerate(self.corners):
            pr = self.params[k]
            hb = (pr["habit"] or pr["odd"]) if habits else None
            kind, mag = (hb["kind"], hb["mag"]) if hb else (None, 0.0)
            f, bg, shift, swing = pr["f"], pr["bg"], pr["shift"], pr["swing"]
            wide = 0.0
            entry_in = 0.0                   # approach this far in from the outside
            b0 = base.get(c.name) if base else None
            v_ap0 = c.v_lim * f
            slow = 0.0                       # km/h scrubbed off into the apex (same brake point)
            if kind == "slow_apex":
                slow = mag
            elif kind == "line":
                entry_in, slow = mag, 0.04 * v_ap0 * 3.6    # (a worse line: a slower corner)
            elif kind in ("early_turnin", "late_turnin"):
                slow = 0.03 * v_ap0 * 3.6                   # (an early / late apex is slower)
            elif kind == "brake_late":
                wide = 2.0
            a = c.apex + m(shift)
            la = a
            if kind == "early_turnin":
                wide = 2.0                   # an early apex runs wide at the exit
            v_ap = c.v_lim * f
            # speed through the corner: the grip limit, scaled, moved with the apex
            for d in range(-m(150), m(150) + 1):
                i = idx(a + d)
                cap[i] = min(cap[i], self.vlim[idx(c.apex + d)] * f)
            prev = self.corners[k - 1].apex if len(self.corners) > 1 else c.apex - n // 2
            span = min(m(300), (c.apex - prev) % n or n)
            # brake point moves: early = reach apex speed early and roll; late = brake harder
            # and later, carry too much speed into the corner, scrub it off at the apex
            sc = pr["scat"] if kind == "scatter" else 0.0
            early = mag if kind == "brake_early" else mag * max(0.0, sc)
            late = 1.0 if kind == "brake_late" else min(1.0, 1.4 * max(0.0, -sc))
            if early > 0:
                for d in range(-m(15 + early), 1):
                    cap[idx(a + d)] = min(cap[idx(a + d)], v_ap)
            if late > 0:
                fe = 1.0 + 0.08 * late                   # entry speed, over the grip (sliding)
                bg = min(1.3 * G, bg * (1.0 + 0.22 * late))
                # (from 40 m past the previous corner's apex at most: never faster there)
                for d in range(-min(m(150), max(0, span - m(40))), 1):
                    i = idx(a + d)
                    cap[i] = max(cap[i], min(VTOP, self.vlim[idx(c.apex + d)] * f * fe))
                v_ap = v_ap * (1.0 + 0.02 * late)
                for d in range(-m(5), m(3) + 1):
                    cap[idx(a + d)] = max(cap[idx(a + d)], v_ap)
                # scrubbing it off after the apex takes about a second (shorter in a
                # hairpin: a long one there would ruin the exit, which a coach ignores)
                L = min(35.0, max(8.0, 1.0 * v_ap0))
                for d in range(m(min(10.0, L / 2)), m(3 + L) + 1):
                    cap[idx(a + d)] = min(cap[idx(a + d)], v_ap0 * 0.96)
                lifts.append((a + m(3), a + m(3 + L), 0.4 * G))
            if slow and b0 and b0[0] and b0[1] and b0[1] > v_ap:
                # over-slowing from the same brake point: brakes a little harder, to a
                # slower apex (the earlier corner cap was set at the usual speed)
                v_lo = max(5.0, v_ap - slow / 3.6)
                bg = min(1.3 * G, bg * (b0[1] ** 2 - v_lo ** 2) / (b0[1] ** 2 - v_ap ** 2))
                dv = v_ap - v_lo                 # slower round the apex only (fading out by 60 m)
                for d in range(-m(60), m(60) + 1):
                    i, x = idx(a + d), abs(d * ds)
                    w = 1.0 if x <= 15 else 0.5 * (1 + math.cos(math.pi * (x - 15) / 45.0))
                    cap[i] = min(cap[i], self.vlim[idx(c.apex + d)] * f - dv * w)
                v_ap = v_lo
            bg *= pr.get("bgk", 1.0) if habits else 1.0
            for d in range(-span, 1):
                dec[idx(a + d)] = bg
            if kind == "coasting" and b0 and b0[0]:
                # same brake point, but off the brake early (braking harder), then rolls
                # to the apex on neither pedal - slower than the grip allows on the way in
                d0, v_e = b0[0], b0[1]
                cm = min(0.6 * d0, mag * v_ap)               # metres rolling
                # (no more than braking at 1.25 g can make up: else the brake point moves)
                cm = min(cm, (2.5 * G * d0 - (v_e ** 2 - v_ap ** 2)) / (2.5 * G - 2 * COAST))
                c0 = a - m(cm)
                v_c2 = v_ap ** 2 + 2 * COAST * cm
                if v_e ** 2 > v_c2 and d0 - cm > 10:
                    bgc = min(1.3 * G, (v_e ** 2 - v_c2) / (2 * (d0 - cm))) * pr.get("bgk", 1.0)
                    for d in range(-span, 1):
                        dec[idx(c0 + d)] = bgc
                    for i in range(c0, a + 1):
                        cap[i % n] = min(cap[i % n], math.sqrt(v_ap ** 2 + 2 * COAST * (a - i) * ds))
                lifts.append((c0, a, COAST))
            elif kind == "late_power":
                for d in range(0, m(mag) + 1):
                    cap[idx(a + d)] = min(cap[idx(a + d)], v_ap)
            elif kind == "lift":
                v_dip = max(5.0, v_ap - mag / 3.6)
                for d in range(-m(5), m(25) + 1):
                    cap[idx(a + d)] = min(cap[idx(a + d)], v_dip)
                lifts.append((a - m(40), a + m(25), 0.3 * G))
            # the line: outside -> inside at the apex -> outside, plus running wide
            inside = -1.0 if c.right else 1.0               # offsets: + = left
            l_out = min(220.0, max(35.0, LINE_S * v_ap0))
            v_app = max(self.vlim[idx(c.apex - d)] for d in range(0, m(150), max(1, m(10))))
            l_in = min(220.0, max(0.8 * l_out, LINE_S * 0.5 * (v_ap0 + v_app)))
            wc, ww = 0.9 * l_out, 0.7 * l_out                # running wide: centre, half width
            for d in range(-m(3 * l_in), m(3 * l_out) + 1):
                dist = d * ds
                u = dist / (l_in if dist < 0 else l_out)
                au = abs(u)
                env = 1.0 if au <= 2 else 0.5 * (1 + math.cos(math.pi * (au - 2)))
                o = inside * swing * math.cos(math.pi * u / 2) * env
                if entry_in and dist < 0:                    # not out on the outside for the approach
                    o += inside * entry_in * (0.5 * (1 - math.cos(math.pi * (au - 0.15) / 0.35))
                                              if au < 0.5 else 1.0) * env * (au > 0.15)
                if wide and abs(dist - wc) <= ww:
                    o -= inside * wide * 0.5 * (1 + math.cos(math.pi * (dist - wc) / ww))
                off[idx(la + d)] += o
            if kind in ("early_turnin", "late_turnin") and hasattr(c, "ti"):
                # turn-in habits move the line, not the braking (same brake point): the car
                # starts turning (its heading swings) mag metres before / after the usual
                # turn-in - towards the inside early, or held out wide for longer
                early_ti = kind == "early_turnin"
                at = c.ti + m(-mag if early_ti else 0)          # where the heading must differ
                need = c.th - c.turned(c.ti - m(mag)) if early_ti else c.turned(c.ti + m(mag)) - c.th
                D = 50.0
                A = min(4.0, max(0.0, need + 0.04) * 2 * D / math.pi)
                sign = inside if early_ti else -inside
                for d in range(-m(D / 2), m(D / 2 + 70) + 1):
                    x = d * ds + D / 2
                    if x <= D:
                        w = 0.5 * (1 - math.cos(math.pi * x / D))       # in over D
                    else:
                        w = 0.5 * (1 + math.cos(math.pi * min(1.0, (x - D) / 70.0)))   # back over 70 m
                    off[idx(at + d)] += sign * A * w
            self.plan.append(dict(corner=c, kind=kind, mag=mag, odd=bool(pr["odd"] and habits), a=a,
                                  bg=bg, f=f, shift=shift, reported=False))
        for first, last, dcl in lifts:
            for i in range(int(first), int(last) + 1):
                dec[i % n] = dcl
        # feasible speed: accelerate forward, brake backward (around the loop)
        v = cap[:]
        for _ in range(3):
            for i in range(n):
                p = v[i - 1]
                v[i] = min(v[i], math.sqrt(p * p + 2 * a_acc(p) * ds * self.k[i]))
            for i in range(n - 1, -1, -1):
                q = v[(i + 1) % n]
                v[i] = min(v[i], math.sqrt(q * q + 2 * dec[i] * ds * self.k[i]))
        for p in self.plan:
            self._measure(p, v)
        if not habits:
            self._base_off = [MAX_OFF * math.tanh(o / MAX_OFF) for o in off]
            return
        self.prof = v
        # a soft limit (no kinks where two corners' lines overlap)
        off = [MAX_OFF * math.tanh(o / MAX_OFF) for o in off]
        raw = off[:]
        if blend_at is not None and getattr(self, "off", None):
            cur = self.off                   # mid-lap: ease from the line being driven, ahead of the car
            k = m(150)
            for i in range(k):
                j = (blend_at + i) % n
                w = i / float(k)
                off[j] = cur[j] * (1 - w) + off[j] * w
        elif getattr(self, "_raw", None):    # a new lap: ease from last lap's line over 200 m
            old, k = self._raw, m(200)       # (its own line runs on past the start line)
            for i in range(min(k, n)):
                w = i / float(k)
                off[i] = old[i] * (1 - w) + off[i] * w
        self._raw = raw
        self.off = off

    def _measure(self, p, v):
        """Brake point, entry and minimum speed of a planned corner."""
        n, ds = self.n, self.ds
        a = p["a"]
        # the slowest point around the apex (not a lift after it)
        mi = min(range(a - int(40 / ds), a + int(3 / ds) + 1), key=lambda i: v[i % n])
        j, start, top = mi, None, v[mi % n]
        for _ in range(int(500 / ds)):       # back up to where the slowing-down began
            i0, i1 = (j - 1) % n, j % n
            top = max(top, v[i0])
            if v[i0] < top - 0.5:            # speed was rising there (not a ripple): done
                break
            if (v[i0] ** 2 - v[i1] ** 2) / (2 * ds * self.k[i1]) > 0.3 * G:
                start = i0                   # braking (the earliest one wins)
            j -= 1
        p["min"] = v[mi % n]
        if start is not None:
            p["brake_m"] = _wrap(p["corner"].apex - start, n) * ds
            p["entry"] = v[start % n]
        else:
            p["brake_m"] = None

    def report(self, p):
        c = p["corner"]
        parts = ["Lap %d %s %s:" % (self.lap, c.name, "right" if c.right else "left")]
        if p["brake_m"] is not None:
            parts.append("brake %d m before apex from %d km/h (%.2f g)" %
                         (round(p["brake_m"]), round(p["entry"] * 3.6), p["bg"] / G))
        else:
            parts.append("no braking")
        parts.append("min %d km/h (grip %d)" % (round(p["min"] * 3.6), round(c.v_lim * 3.6)))
        if p["kind"]:
            what, tip = HABITS[p["kind"]]
            parts.append("%s: %s (a coach would say: %s)" % ("MISTAKE" if p["odd"] else "HABIT", what, tip))
        return parts[0] + " " + ", ".join(parts[1:])

    def _say(self, p):
        p["reported"] = True
        self.last_report = self.report(p)
        if self.log:
            self.log(self.last_report)

    # -- coaching ------------------------------------------------------------------
    def hear(self, text):
        """What the phone said. A lap timer's first lap call ("Lap 1, ...") = a new
        session; a coaching tip ("Turn 3, brake later") is applied to that corner.
        One call can hold several sentences ("Lap 7, 1 01.72. Turn 1, ...")."""
        for part in re.split(r"\.\s+(?=[A-Z])", (text or "").strip()):
            if re.match(r"\s*Lap 1,", part):
                self.new_session()
            else:
                self._tip(part)

    def _tip(self, text):
        """A coaching tip: usually fixes the habit, sometimes overdoes it, sometimes not."""
        m = re.match(r"\s*Turn\s+(\d+),\s*(.+?)\.?$", text or "")
        if not m or re.search(r"\bbetter\b", m.group(2)):
            return
        tip = m.group(2).lower()
        kind = next((h for pat, h in TIP_HABIT if re.search(pat, tip)), None)
        if not kind:
            return
        # the corner it's about: the next coachable corner ahead (a coach speaks before
        # the corner), the one with that habit if there's a choice
        ahead = []
        for c in self.corners:
            d = _wrap(c.apex - self.s / self.ds, self.n) * self.ds
            if c.coachable and -20 < d < 700:
                ahead.append((d, c))
        ahead.sort(key=lambda x: x[0])
        def has(c, k):
            hk = (self.habits.get(c.name) or {}).get("kind")
            return hk == k or (hk == "scatter" and k in ("brake_early", "brake_late"))
        # "apex later" on a corner it brakes early for: rolling to the turn-in puts the
        # slowest point early, so a coach calls it an early apex - the same habit
        if kind == "early_turnin" and re.search(r"apex later", tip):
            hk = (self.habits.get("T" + m.group(1)) or {}).get("kind")
            if hk == "brake_early":
                kind = "brake_early"
        c = next((c for c in self.corners if c.name == "T" + m.group(1)), None)   # the coach's own number
        if c is None:
            if not ahead:
                return
            c = next((c for d, c in ahead if has(c, kind)), ahead[0][1])
        h = self.habits.get(c.name)
        if h and h["kind"] == "scatter" and kind in ("brake_early", "brake_late"):
            kind = "scatter"                 # a lap's "brake later / earlier" on a scattered corner
        r, cfg = self.rnd, self.cfg
        note = 'heard "%s" -> %s: ' % (text, c.name)
        if h and kind == "slow_apex" and h["kind"] in ("line", "early_turnin", "late_turnin", "coasting"):
            if self.log:                     # the coach saw the speed it costs, not the cause yet
                self.log(note + "pushes for apex speed, but keeps its %s habit" % h["kind"].replace("_", " "))
            return
        if not h or h["kind"] != kind:
            why = ""
            g = self.gone.get(c.name)
            o = self.last_odd.get(c.name)
            if g and g[0] == kind and self.lap - g[1] <= 1:
                why = " (it wore off last lap: the coach is a lap behind)"
            elif o and o[0] == kind and self.lap - o[1] <= 1:
                why = " (that was a one-off mistake last lap)"
            elif any(hh["kind"] == kind for hh in self.habits.values()):
                why = " (%s has one)" % ", ".join(k for k, hh in self.habits.items() if hh["kind"] == kind)
            if self.log:
                self.log(note + "no %s habit there%s, carries on" % (kind.replace("_", " "), why))
            return
        roll = r.random()
        if roll < cfg["fix"]:
            del self.habits[c.name]
            note += "fixes its %s habit" % kind.replace("_", " ")
        elif roll < cfg["fix"] + cfg["over"] and kind in OVERDO:
            self.habits[c.name] = self._new_habit(c, OVERDO[kind], laps=r.randint(2, 4))
            self.habits[c.name]["mag"] *= 0.7
            note += "overdoes it: now %s" % OVERDO[kind].replace("_", " ")
        else:
            note += "tries, but keeps its %s habit" % kind.replace("_", " ")
        if self.log:
            self.log(note)
        k = self.corners.index(c)
        self.params[k]["habit"] = self.habits.get(c.name)
        self.params[k]["odd"] = None
        self._replan()

    def _replan(self):
        """Plan the rest of this lap again (after coaching), keeping which corners
        have been reported already."""
        done = {p["corner"].name for p in self.plan if p["reported"]}
        self._plan(blend_at=int(self.s / self.ds))
        for p in self.plan:
            p["reported"] = p["corner"].name in done

    # -- driving -------------------------------------------------------------------
    def at(self, s):
        """(planned speed m/s, line offset m) at distance s."""
        x = (s % self.course.length) / self.ds
        i = int(x) % self.n
        j = (i + 1) % self.n
        f = x - int(x)
        oj = self._raw[0] if j == 0 else self.off[j]   # this lap's own line across the seam
        return (self.prof[i] + (self.prof[j] - self.prof[i]) * f,
                self.off[i] + (oj - self.off[i]) * f)

    def path_scale(self, s):
        """Metres the car travels on its line per metre of centre line at s (under 1
        on the inside of a corner). Its real speed = planned speed x this."""
        L = self.course.length

        def pos(q):
            q %= L
            x, y = self.course.point(q)
            h = math.radians(self.course.heading(q))
            o = self.at(q)[1]
            return x - o * math.cos(h), y + o * math.sin(h)
        (x0, y0), (x1, y1) = pos(s - 1.0), pos(s + 1.0)
        return math.hypot(x1 - x0, y1 - y0) / 2.0

    def place(self, s):
        """Start (or restart) here, stopped. Like leaving the pits it drives an out
        lap first: it starts half a lap back, so lap 1 is a flying lap."""
        L = self.course.length
        self.s = (s - min(0.5 * L, 900.0)) % L
        self.v = 0.0

    def step(self, dt):
        """Drive dt seconds. Returns (speed m/s, line offset m, pedal) where pedal
        is "brake", "off" (lifting / coasting) or "on"."""
        target, _ = self.at(self.s)
        v0 = self.v
        if target > v0:
            v = min(target, v0 + a_acc(v0) * dt)
        else:
            v = max(target, v0 - 1.4 * G * dt)
        acc = (v - v0) / dt if dt > 0 else 0.0
        self.pedal = "brake" if acc < -0.3 * G else ("off" if acc < -0.03 * G else "on")
        s_old = self.s
        k = self.k[int(self.s / self.ds) % self.n]
        self.s = (self.s + v * dt / k) % self.course.length      # (v is the speed on the car's line)
        self.v = v
        if self.s < s_old:                   # crossed start/finish
            # a corner just before the line whose report is still due belongs to the
            # lap that drove it: report it now, from this lap's plan
            for p in self.plan:
                if not p["reported"] and p["a"] * self.ds <= s_old:
                    self._say(p)
            self.lap += 1
            self._new_lap()
            if self.log:
                on = ", ".join("%s %s" % (k, h["kind"].replace("_", " ")) for k, h in sorted(self.habits.items()))
                self.log("Lap %d (%s driver%s): habits: %s" % (self.lap, self.style,
                                                              ", " + self.focus_name() if self.focus else "", on or "none"))
        for p in self.plan:                  # report each corner as the car leaves it (this lap's apex only)
            past = self.s - p["a"] * self.ds
            if not p["reported"] and 60 <= past < 200:
                self._say(p)
        _, o = self.at(self.s)
        return v, o, self.pedal
