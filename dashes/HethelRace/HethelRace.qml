/*****************************************************************************
**  HethelRace.qml  —  Lotus-inspired race cluster for the GARW IC7
**                     (derived from the GTDash template; the settings menu lives
**                     in SettingsMenu.qml / SettingBox.qml / Theme.qml /
**                     MonoText.qml / GridBackground.qml, from the AgeSolo dash, MIT license)
**
**  Styling takes its cues from the Emira (Track-mode arched rev bar, big gear
**  in a chamfered shield) and the Evora (yellow-on-green, driver-first layout):
**
**     * an arched, wedge-shaped REV BAR across the top — green -> Lotus yellow
**       -> red — with a white-hot leading edge, a fading comet tail when the
**       revs drop, and a tell-tale marker that holds the peak of each rev.
**       REV BAR COLORS picks ZONES (GREEN / YELLOW / RED FROM rpm, as RaceX),
**       BLEND or ACCENT
**     * a large GEAR digit in the center shield that "pops" on every shift and
**       pulses red at the shift point
**     * SPEED big under the gear, live RPM on the left wing (RPM/SPEED SWAP
**       flips them) and a selectable RIGHT WING slot: 0-60 timer, fuel %,
**       max speed, max rpm, session timer, peak g, a logo image
**       (assets/wing_logo.png — replace the placeholder with your own) or off
**     * race animations, each with an FX: on/off row in the menu — sequential
**       LED shift lights, edge shift strobe, gear roll,
**       redline bloom, limiter stutter, launch band, accel/brake bar, speed
**       streaks, new-best flash, RACE-mode takeover, critical warning banner,
**       cold-oil rev ceiling, shutdown sweep
**     * shift point per gear (Shift by gear group) with a marker on the rev bar
**     * FX demo: selecting an FX row in the menu plays that effect in the live
**       frame with simulated inputs
**     * four side gauges (oil pressure / oil temp / AFR / coolant) that slide
**       in on power-up and pulse red on an engine-damage critical
**     * battery, fuel, telltales, ECU text line, ODO/TRIP and the optional
**       RACE / SPORT buttons along the bottom
**
**  Pure QtQuick 2 core (no
**  QtGraphicalEffects / Controls) so it stays portable to the IC7's Qt 5.12.
**  Telltale icons are PNGs in assets/.
**
**  The accent (RED / GREEN / BLUE settings) defaults to Lotus yellow
**  255/224/0. The background tint (BG RED / GREEN / BLUE) defaults to Lotus
**  green 0/120/74. The green used for bar fills and the rev-bar zone is fixed.
**  THEME switches DARK / LIGHT (dark text on a near-white background) / SUNSET
**  (fixed neon-dusk palette: striped sun, palms, star shift lights, red/blue strobe)
**  / CITY MAP (same palette on a night street-map backdrop with card-style panels).
**
**     Up                  open the settings menu
**     Left / Right        move between settings
**     Up / Down           change the selected value (hold to ramp)
**     EXIT row + Up       save to the resolved config path (see cfgCandidates) & close
**
**  D-pad read from rpmtest.inputsdata (udp_packetdata fallback):
**     up 0x20  down 0x2000  left 0x20000000  right 0x40000000
**  While the menu is open, rpmtest.settings_on_offdata is set to 1.
**
**  Settings file: screen_configs/hethelrace_config.json (an older
**  hethelrace_config.txt is imported once).
**  Stored but with no visual effect: FUEL HIGH.
**
** ===========================================================================
**  IC7 HARDWARE NOTES  (inherited from GTDash — the desktop sim hides these)
** ===========================================================================
**  1. FONTS — the IC7's Qt does NOT alias the generic "sans-serif" to a sans
**     font; it falls back to a SERIF. Bundle a TTF and load it with FontLoader
**     (uiFontR/uiFontB + the `ff` / `menuFont` properties). Repaint the canvas
**     when the font loads.
**
**  2. INPUT — some IC7 backends update rpmtest.inputsdata WITHOUT emitting a
**     property-change signal, so evalEdges() is also POLLED on a Timer.
**
**  3. CANVAS arcTo IS UNRELIABLE on the IC7's Qt 5.12 paint engine. This dash's
**     canvas uses only moveTo/lineTo polygons, fillRect and plain arc().
**
**  4. PERFORMANCE — Canvas is CPU-rasterized, the expensive path on the IC7.
**     There is ONE canvas (`bg`), full-screen, painted ONCE: backdrop, hex
**     weave, unlit rev-bar segments, scale numbers, gear shield. It repaints
**     only when RPM LIMIT / the red start / HIDE TACH NUMS / the accent / the
**     background tint change.
**     EVERYTHING that moves is scene-graph geometry composited on the GPU:
**       * rev bar  — a Repeater of rotated Rectangles (one per 100 rpm) lit by
**                    the integer `litIndex`, so segment bindings re-evaluate
**                    only when the revs cross a segment, not every frame.
**       * readouts — Text/Rectangle nodes bound to their values.
**     Every animation is EVENT-DRIVEN (power-on, gear change, rev drop, a
**     warning becoming active). A steady-cruising dash animates nothing.
**
**  5. CONFIG FILE — IC7 FileIO quirks, handled in loadConfig/saveConfig:
**     (a) READ is one-line-per-open (see readLines()).
**     (b) FileIO does NOT create the file on a read; seed defaults on first
**         run with a SINGLE writetoopenfile() call.
**
**  6. RESOLUTION — the layout is a fixed 800x480.
** ===========================================================================
*****************************************************************************/
import QtQuick 2.7
import FileIO 1.0

Item {
    id: root
    width: 800; height: 480

    // ---- data interface (real rpmtest field names, dot-notation) ----------
    property var d: (typeof rpmtest !== 'undefined') ? rpmtest : null
    property real rpm:       demoOn ? demoRpm : (d ? d.rpmdata : 0)
    property real speed:     demoOn ? demoSpeed : (d ? d.speeddata : 0)      // km/h
    property real peakRpm:   0      // session high-water marks (PEAK card); in-memory,
    property real peakSpeed: 0      // km/h canonical -> reset on power cycle
    property real peakOilTemp:     -1e9   // session max, C canonical
    property real peakCoolant:     -1e9   // session max, C canonical
    property real peakOilPressMax: -1e9   // session max, PSI canonical
    property real peakOilPressMin:  1e9   // session min, PSI canonical (low oil press = danger)
    property real peakAfrMax:      -1e9   // session max, AFR canonical (leanest)
    property real peakAfrMin:       1e9   // session min, AFR canonical (richest)
    onSpeedChanged:     if (!demoOn && speed > peakSpeed)   peakSpeed   = speed
    onOiltempChanged:   if (!demoOn && oiltemp > peakOilTemp) peakOilTemp = oiltemp
    onWatertempChanged: if (watertemp > peakCoolant) peakCoolant = watertemp
    onAfrChanged:       { if (afr > peakAfrMax) peakAfrMax = afr;
                          if (afr < peakAfrMin) peakAfrMin = afr; }
    function resetPeaks() {
        peakRpm = 0; peakSpeed = 0;
        peakOilTemp = -1e9; peakCoolant = -1e9;
        peakOilPressMax = -1e9; peakOilPressMin = 1e9;
        peakAfrMax = -1e9; peakAfrMin = 1e9;
        peakGAcc = 0; peakGBrk = 0; accLast = 0; accBest = 0; maxPrev = 0;
        settingsRev += 1;
    }
    property int  gearpos:   demoOn ? demoGear : (d ? d.geardata : 0)
    property real watertemp: d ? d.watertempdata    : 0      // °C
    property real fuel:      d ? d.fueldata         : 0      // 0..100 %
    // ODO / trip, raw from the unit in TENTHS OF A KILOMETER (plain bindings, as in
    // GTDash: confirmed to update on the unit without polling).
    // Number(): the unit does not hand these over as plain numbers, and assigning the
    // raw value straight to a `real` property fails (the reading then stays 0).
    function distNum(v) { var n = Number(v); return isNaN(n) ? 0 : n; }
    property real odoRaw:  d ? distNum(d.odometer0data)    : 0
    property real tripRaw: d ? distNum(d.tripmileage0data) : 0
    property int  inputs:    d ? d.inputsdata       : 0
    // ECU ASCII status text over CAN (e.g. "TPMS Fault", "Slip %"). Host may send
    // it as a string or a NUL-terminated byte array; decode both. The raw read is
    // a binding so it stays reactive; absent in the sim -> "" (line stays hidden).
    // Read as a QML string so the host QByteArray/QString is coerced cleanly (the
    // reference dash does the same). Then sanitize: keep printable ASCII up to the
    // first NUL and trim. This drops the stray control/padding bytes that render as
    // boxes ("[]") while a multi-frame ECU message is still streaming in.
    // ECU ASCII status text (CAN canasciidata), shown raw. Read as a QML string
    // so the host value is coerced cleanly, then drop control / non-printable
    // bytes (which would render as boxes) and trim the ends — without truncating
    // at NULs. No buffering, assembly or rate-limiting: the line always reflects
    // exactly the current value the ECU is sending, and clears when it clears.
    property string canAsciiRaw: d ? d.canasciidata : ""
    readonly property string canAsciiStr: {
        var src = root.canAsciiRaw;
        if (!src) return "";
        var out = "";
        for (var i = 0; i < src.length; i++) {
            var c = src.charCodeAt(i);
            if (c >= 32 && c < 127) out += src.charAt(i);   // keep printable ASCII; drop NUL/control/high bytes
        }
        return root.canAsciiCollapse(out.trim());
    }
    // True if b is the same characters as a in a rotated order once spaces are
    // removed (b is a rotation of a). Recognizes a no-separator repeat that the
    // collapse reordered ("7% Slip" vs "Slip7%", "LTC Off" vs "OffLTC") so the
    // display can hold the version already shown instead of flipping to the garble.
    function canAsciiSameRotation(a, b) {
        // a = fresh candidate, b = the text already on screen. Only treat a as
        // a garbled rotation of b when a has NO separator but b DOES -- i.e. a
        // is the space-stripped, reordered repeat ("Slip7%" of "7% Slip"). Two
        // distinct single words that happen to be rotations (STOP/POST) both
        // lack spaces and so are left alone (hardened residual-risk guard).
        if (a.indexOf(" ") >= 0 || b.indexOf(" ") < 0) return false;
        var x = a.split(" ").join(""), y = b.split(" ").join("");
        if (!x.length || x.length !== y.length || x === y) return false;
        return (x + x).indexOf(y) >= 0;
    }
    // Message severity: faults outrank info. Drives BOTH the min-dwell and the
    // severity-hold gate in canAsciiSettle (one notion, no separate priority).
    function canAsciiSeverity(s) {
        if (!s) return 0;                                   // blank
        return (s.indexOf("FAULT") >= 0 || s === "TPMS") ? 2 : 1;   // 2 = fault-class, 1 = info
    }
    // Collapse a host buffer that does not self-clear and piles a message up.
    // Word-level only: drop word-fragments left by a window that opened or closed
    // mid-word, drop consecutive duplicate words, then collapse an exact repeated
    // phrase to one copy. Distinct messages ("TPMS FAULT", "Boost Control Fault
    // Detected") have no such repeat and pass through untouched.
    // NOTE: a char-level "smallest period" collapse was tried and removed -- it
    // mangled FAULT. Do NOT reintroduce it.
    function canAsciiCollapse(out) {
        if (!out.length) return "";
        var w = out.split(/\s+/);
        // The host window can open or close mid-word, so the first token may be a
        // SUFFIX of the real word ("AULT FAULT", "T FAULT", "ULT FAULT") and the
        // last token a PREFIX of it ("FAULT FAU", "LT FAULT FAU"). Drop those
        // partials. (substring, not endsWith/startsWith, for Qt 5.12.8 V4 safety.)
        if (w.length >= 2) {
            var f = w[0], s = w[1];
            if (f.length < s.length && s.substring(s.length - f.length) === f) w.shift();
        }
        if (w.length >= 2) {
            var e = w[w.length - 1], q = w[w.length - 2];
            if (e.length < q.length && q.substring(0, e.length) === e) w.pop();
        }
        var c = [];                                                // collapse consecutive duplicate words
        for (var a = 0; a < w.length; a++)
            if (a === 0 || w[a] !== w[a - 1]) c.push(w[a]);
        var n = c.length;                                          // collapse an exact repeated phrase
        for (var pp = 1; pp <= (n >> 1); pp++) {
            if (n % pp !== 0) continue;
            var rep = true;
            for (var j = pp; j < n; j++) { if (c[j] !== c[j - pp]) { rep = false; break; } }
            if (rep) return c.slice(0, pp).join(" ");
        }
        return c.join(" ");
    }
    property real oiltemp:   (demoOn && demoKey === "fxCold") ? demoOilT : (d ? d.oiltempdata : 0)      // °C (native)
    property real oilpress:  demoOn ? 58 : (d ? (d.oilpressuredata * 14.5038) : 0)  // native BAR -> PSI (canonical)
    // Smoothed oil-pressure display: sweeps up from 0 as the engine builds
    // pressure on start (and eases down on shut-off) instead of snapping.
    property real oilPressShown: 0
    Behavior on oilPressShown { SmoothedAnimation { velocity: 60 } }   // ~PSI/sec
    onOilpressChanged: { oilPressShown = oilpress;
                         if (demoOn) return;
                         if (oilpress > peakOilPressMax) peakOilPressMax = oilpress;
                         if (oilpress < peakOilPressMin) peakOilPressMin = oilpress; }
    property real afr:       d ? (d.o2data * 14.7)  : 0      // native lambda -> AFR (canonical, x14.7)
    property real battery:   d ? d.batteryvoltagedata : 0    // volts
    property real batteryShown: 0   // debounced volts actually shown (see battery throttle timer)

    // =======================================================================
    //  SETTABLE CONFIG  (the menu writes these directly; persisted to disk)
    // =======================================================================
    // --- engine / tach ---
    property int  rpmredline: 7000     // SHIFT RPM  (tach turns red above this)
    property int  rpmmax:     9000     // RPM LIMIT  (full-scale rpm)
    property int  rpmDamp:    3        // RPM DAMPING (1 = snappy ... 10 = smooth)

    // --- shift point per gear: 0 = use SHIFT RPM. When set, the shift lights,
    //     the red shift flash, the edge strobe and the gear-shield pulse use the
    //     current gear's value, and a marker on the rev bar shows where it is.
    //     The rev-bar color zones, cold rev limit and launch band do not move.
    property int  shiftG1: 0
    property int  shiftG2: 0
    property int  shiftG3: 0
    property int  shiftG4: 0
    property int  shiftG5: 0
    property int  shiftG6: 0
    readonly property bool shiftByGear: shiftG1 > 0 || shiftG2 > 0 || shiftG3 > 0 || shiftG4 > 0 || shiftG5 > 0 || shiftG6 > 0
    function shiftFor(g) {
        var a = [shiftG1, shiftG2, shiftG3, shiftG4, shiftG5, shiftG6];
        var v = (g >= 1 && g <= 6) ? a[g - 1] : 0;
        return v > 0 ? Math.min(v, rpmmax) : rpmredline;
    }
    // The gear is calculated by the OS and can read N / a wrong gear for a moment
    // mid-shift, so it has to hold for 200 ms before the shift point follows it.
    // Neutral and reverse use SHIFT RPM.
    property int  shiftGear: 0
    Timer { id: shiftGearTimer; interval: 200; repeat: false
            onTriggered: root.shiftGear = ((root.inputs & 0x4000000) !== 0) ? 0 : root.gearpos }
    onGearposChanged: shiftGearTimer.restart()
    readonly property int shiftNow: shiftFor(shiftGear)
    property real shiftMark: shiftNow            // marker position; slides when the gear changes
    Behavior on shiftMark { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }

    // --- rev bar colors (as RaceX): ZONES = accent below GREEN FROM, then green,
    //     yellow from YELLOW FROM, red from RED FROM. BLEND = green fading into the
    //     accent, red at SHIFT RPM. ACCENT = accent color, red at SHIFT RPM.
    property int  barColors: 1        // 0 = ACCENT, 1 = ZONES, 2 = BLEND
    property int  greenFrom:  0        // rpm
    property int  yellowFrom: 6000     // rpm
    property int  redFrom:    7000     // rpm
    // rpm where the bar (and its scale numbers) turn red
    readonly property int revRedStart: barColors === 1 ? redFrom : rpmredline

    // --- race animations (each has an FX: row in the menu; all event-driven) ---
    property bool fxSeq:      true     // sequential LED shift lights (replace the three rings)
    property bool fxEdge:     true     // screen-edge strobe at the shift point
    property bool fxRoll:     true     // gear digit rolls up / down on a shift (off = pop)
    property bool fxBloom:    true     // glow widens in the red zone
    property bool fxLimiter:  true     // last segments stutter at RPM LIMIT
    property bool fxLaunch:   false     // launch target band when stationary with revs up
    property bool fxAccel:    true     // accel / brake bar under the big readout
    property bool fxStreaks:  true     // speed streaks in the wings
    property bool fxBest:     false     // MAX readout flashes + counts up on a new best
    property bool fxRace:     false     // RACE input: gauges shrink, gear + bar grow
    property bool fxBanner:   true     // critical warning banner across the center
    property bool fxCold:     false     // blue cold-oil rev ceiling on the bar
    property bool fxShutdown: true     // gauges slide out and back when the engine stops
    readonly property var fxKeys: ["fxSeq","fxEdge","fxRoll","fxBloom","fxLimiter","fxLaunch",
                                   "fxAccel","fxStreaks","fxBest","fxRace","fxBanner","fxCold","fxShutdown"]
    property int  launchRpm:  4000     // LAUNCH RPM: center of the launch target band (+/-300)

    // --- RIGHT WING: what the slot right of the gear shows ---
    //     0 = 0-100 km/h (0-60 mph) timer, 1 = fuel %, 2 = max speed, 3 = max rpm,
    //     4 = session timer, 5 = peak g, 6 = logo image (assets/wing_logo.png), 7 = off
    // GEAR/SPEED SWAP: true puts the big-slot readout (speed, or RPM with RPM/SPEED
    // SWAP) inside the shield and the gear in the big slot underneath it.
    property bool gearSpeedSwap: false
    property int  rightWing: 0
    // LOGO TINT: recolor the logo image so single-color artwork stays visible on
    // either theme. 0 = OFF (image as supplied), 1 = THEME (text color: white on
    // DARK, near-black on LIGHT), 2 = ACCENT. Uses the image's transparency only.
    property int  logoTint: 0
    // LOGO FILE: which image the LOGO option shows. "" = assets/wing_logo.png;
    // otherwise NAME selects assets/wing_logo_NAME.png. The choices are found by
    // listing the assets folder (LogoList.qml, loaded only while LOGO is selected).
    property string wingLogoName: ""
    property bool   wingLogoMissing: false          // chosen file failed to load -> show the default
    onWingLogoNameChanged: wingLogoMissing = false
    readonly property string wingLogoFile: "assets/wing_logo" + ((wingLogoName !== "" && !wingLogoMissing) ? "_" + wingLogoName : "") + ".png"
    Loader {
        id: logoLister
        active: root.rightWing === 6
        source: "LogoList.qml"
        onLoaded: item.folder = Qt.resolvedUrl("assets")
        onStatusChanged: if (status === Loader.Error) console.log("HethelRace: logo list unavailable (Qt.labs.folderlistmodel missing?)")
    }
    readonly property var wingLogos: (logoLister.status === Loader.Ready && logoLister.item) ? logoLister.item.names : []
    // ---- TPMS: tire pressure / temperature (IC7 firmware 6.03 and newer) ----------
    // The firmware exposes a global `tpms` object. Older firmware has no such object,
    // so every read is behind tpmsApi (typeof guard) and the dash runs unchanged there.
    // Read-only use: the dash never calls the tpms setter / pairing functions.
    // Tire order from the firmware: 0 = FL, 1 = FR, 2 = RL, 3 = RR. Pressure arrives in
    // kPa (gauge, -1 = no value yet), temperature in °C.
    property int tpmsMode:       1     // TIRE MONITOR: 0 OFF, 1 ON, 2 ALERT ONLY
    property int tirePressUnits: 2     // 0 PSI, 1 BAR, 2 AUTO (follow the unit's own TPMS setting)
    property int tireTempUnits:  0     // 0 = °C, 1 = °F
    // tire icon color by temperature (both stored in °C): below COLD = blue,
    // above HOT = orange, in between = green
    property real tireTempCold:  40
    property real tireTempHot:   95
    property int  tireColorMode: 1     // TIRE COLORS: 0 ACCENT (the accent R/G/B), 1 TEMP (blue / green / orange; default)
    function tireTempColor(c) { return tireColorMode === 0 ? accentInk : (c < tireTempCold ? "#3aa0ff" : (c > tireTempHot ? "#ff6a1a" : greenInk)); }
    readonly property bool tpmsApi:  typeof tpms !== "undefined" && tpms !== null
    readonly property bool tpmsLive: tpmsApi && tpms.source !== "off"
    readonly property bool tpmsWarn: tpmsLive && tpms.warning === true
    readonly property var  tireKeys: ["tpm", "tps", "tpu", "ttu", "tcm", "tclo", "tchi"]
    // in settings, with no TPMS data to show, the tire rows preview sample values
    readonly property bool tireSample: menuOpen && tpmsMode !== 0 && !tpmsLive && tireKeys.indexOf(menu.focusKey) !== -1
    readonly property var  tireSampleP: [207, 210, 221, 218]      // kPa
    readonly property var  tireSampleT: [tireTempCold - 6, (tireTempCold + tireTempHot) / 2, tireTempHot + 6, (tireTempCold + tireTempHot) / 2 + 8]   // °C: one cold, one hot, two in range
    // the tire view takes over the right wing slot while it has something to show
    readonly property bool tiresShown: tireSample || (tpmsLive && (tpmsMode === 1 || (tpmsMode === 2 && tpmsWarn)))
    property int tireSide: 1           // TIRE POSITION: 0 RIGHT WING, 1 LEFT WING (default)
    readonly property bool tiresLeft:  tiresShown && tireSide === 1
    readonly property bool tiresRight: tiresShown && tireSide === 0
    readonly property bool tireBar: tirePressUnits === 1 || (tirePressUnits === 2 && tpmsApi && tpms.units === "bar")
    function tireNum(v, def) { var n = Number(v); return isNaN(n) ? def : n; }
    function tirePressText(kpa) { return kpa < 0 ? "--" : (tireBar ? (kpa / 100).toFixed(2) : (kpa * 0.1450377).toFixed(1)); }
    function tireTempText(c)    { return Math.round(tireTempUnits === 1 ? c * 9 / 5 + 32 : c) + "\u00B0"; }

    readonly property var rightWingNames: ["0-60 TIMER", "FUEL %", "MAX SPEED", "MAX RPM", "SESSION", "PEAK G", "LOGO", "OFF"]

    // 0-100 km/h (0-60 mph when SPEED UNIT is MPH) timer. Arms at a standstill,
    // starts when the car moves, stops at the target speed; the last time stays
    // up until the next run. Polled (50 ms) so it works without change signals.
    readonly property real accTarget: speedunits === 0 ? 100 : 60 * 1.609     // km/h
    property int  accState: 0          // 0 = waiting for a standstill, 1 = armed, 2 = running, 3 = done
    property real accT0:   0           // ms timestamp of the start
    property real accNow:  0           // running time, s (tenths)
    property real accLast: 0           // last completed run, s
    property real accBest: 0           // best run this session, s
    Timer {
        interval: 50; repeat: true; running: root.rightWing === 0 && !root.selfTest && !root.demoOn
        onTriggered: {
            var sp = root.speed, now = Date.now();
            if (root.accState === 2) {
                var e = (now - root.accT0) / 1000;
                if (sp >= root.accTarget) {
                    root.accLast = e; root.accState = 3;
                    if (root.accBest <= 0 || e < root.accBest) { root.accBest = e; if (root.fxBest) bestAnim.restart(); }
                } else if (sp < 1)  root.accState = 1;          // stopped again: re-arm
                else if (e > 60)    root.accState = 0;          // not a timed run
                else { var t = Math.floor(e * 10) / 10; if (t !== root.accNow) root.accNow = t; }
            } else if (sp < 1) { if (root.accState !== 1) root.accState = 1; }
            else if (root.accState === 1) { root.accT0 = now; root.accNow = 0; root.accState = 2; }
        }
    }

    // session timer: engine-running time since power-on
    property int sessionSec: 0
    Timer { interval: 1000; repeat: true; running: !root.engineOff && !root.selfTest && !root.demoOn; onTriggered: root.sessionSec += 1 }
    function fmtSession(t) {
        var m = Math.floor(t / 60), sec = t % 60;
        if (m < 100) return m + ":" + (sec < 10 ? "0" : "") + sec;                 // m:ss
        return Math.floor(m / 60) + "h" + (m % 60 < 10 ? "0" : "") + (m % 60);      // 1h45
    }

    // peak g: hardest acceleration / braking this session (from the accel bar's g)
    property real peakGAcc: 0
    property real peakGBrk: 0
    onAccelGChanged: { if (demoOn) return; if (accelG > peakGAcc) peakGAcc = accelG; if (-accelG > peakGBrk) peakGBrk = -accelG; }

    // --- color scheme: the accent is built from RGB ---
    property int  red:   255           // default 255/224/0 == Lotus yellow #ffe000
    property int  green: 224
    property int  blue:  0

    // --- background tint: every dark background / panel / border shade is derived
    //     from this color (BG RED / GREEN / BLUE). Default 0/120/74 = Lotus green.
    //     0/0/0 gives a neutral carbon-gray dash.
    property int  bgRed:   0
    property int  bgGreen: 120
    property int  bgBlue:  74
    // --- THEME: 0 = DARK (light text on a dark tinted background), 2 = SUNSET (see
    //     `sunset` below), 1 = LIGHT
    //     (dark text on a near-white background; BG 255/255/255 = pure white).
    property int  theme: 0
    readonly property bool   light: theme === 1
    readonly property bool   sunset: theme >= 2       // neon themes (SUNSET, CITY MAP): fixed palette, stars, police strobe
    readonly property bool   mapBg:  theme === 3      // CITY MAP: night street-map backdrop + card-style panels
    readonly property string outlineCol: mapBg ? "#0b1230" : "#2a0f5c"
    // effective accent / background tint: the RGB settings, except in SUNSET
    readonly property int aR: sunset ? 255 : red
    readonly property int aG: sunset ? 79  : green
    readonly property int aB: sunset ? 176 : blue
    readonly property int tR: mapBg ? 55  : (sunset ? 150 : bgRed)
    readonly property int tG: mapBg ? 85  : (sunset ? 50  : bgGreen)
    readonly property int tB: mapBg ? 200 : (sunset ? 235 : bgBlue)
    readonly property string fg:        light ? "#0b1510" : "#ffffff"     // primary readouts
    readonly property string fg2:       light ? "#24332c" : "#dbeee4"     // secondary text
    readonly property string fgDim:     light ? "#4d6b5e" : "#8fb5a3"     // units / hints
    readonly property string accentInk: light ? ("#" + hx(aR * 0.55) + hx(aG * 0.55) + hx(aB * 0.55)) : accent   // accent for text + thin lines
    readonly property string greenInk:  light ? "#0c8a48" : lotusGreen
    readonly property string redSoft:   light ? "#c81414" : "#ff7777"
    // shade of the tint. DARK: channel = tint * k + lift (lift = neutral gray floor).
    // LIGHT: the same role mapped onto white — white pulled toward the tint by k,
    // then darkened a little so borders / panels stay visible on a white tint.
    function bgC(c, k, lift) { return light ? (255 - (255 - c) * k * 0.9 - lift * 0.6 - k * 60) : (c * k + lift); }
    function bgS(k, lift) { return "#" + hx(bgC(tR, k, lift)) + hx(bgC(tG, k, lift)) + hx(bgC(tB, k, lift)); }
    function bgA(k, lift, a) {      // CSS rgba() string for the Canvas (center glow: lift 0; hex weave: lift > 0)
        function c(v) { return Math.max(0, Math.min(255, Math.round(v))); }
        if (light) {
            var m = lift > 0 ? 0.5 : 1.0, al = lift > 0 ? a * 1.5 : a * 0.45;
            return "rgba(" + c(tR * m) + "," + c(tG * m) + "," + c(tB * m) + "," + Number(al).toFixed(3) + ")";
        }
        return "rgba(" + c(tR * k + lift) + "," + c(tG * k + lift) + "," + c(tB * k + lift) + "," + Number(a).toFixed(3) + ")";
    }
    readonly property color bgPanel: Qt.rgba(Math.max(0, bgC(tR, 0.158, 7)) / 255, Math.max(0, bgC(tG, 0.158, 7)) / 255,
                                             Math.max(0, bgC(tB, 0.158, 7)) / 255, mapBg ? 0.93 : 0.84)
    readonly property int   bgKey: bgRed * 65536 + bgGreen * 256 + bgBlue + theme * 16777216

    // --- units ---
    property int  speedunits: 0        // 0 = km/h, 1 = mph
    property int  distunits:  2        // odometer + trip: 0 = km, 1 = miles, 2 = AUTO (follow SPEED UNIT)
    readonly property int distEff: distunits === 2 ? (speedunits === 1 ? 1 : 0) : distunits
    property int  tempunits:  0        // coolant 0 = °C, 1 = °F

    // --- bar-gauge ranges ---
    property real coolantHigh:   110   // °C (canonical) — coolant turns red at/above
    property real coolantLow:    60    // °C (canonical)
    property int  fuelHigh:      90
    property int  fuelLow:       15    // % — fuel bar turns red below this
    property int  fuelDamp:      6     // FUEL DAMP 0 = raw ... 20 = heaviest (default 6: ~5 s window; 20: ~16 s)
    property real oilTempHigh:   130   // °C (canonical)
    property real oilTempLow:    80    // °C (canonical)
    property int  oilTempUnits:  0     // 0 = °C, 1 = °F, 2 = OFF (blank)
    property real oilPressHigh:  90    // PSI (canonical)
    property real oilPressLow:   15    // PSI (canonical)
    property int  oilPressUnits: 1     // 0 = PSI, 1 = BAR, 2 = OFF  (sensor native BAR)
    property real batteryHigh:   14.8
    property real batteryLow:    11.8
    property real afrHigh:       1.02   // O2 limits stored in LAMBDA (1.02 = 15.0 AFR)
    property real afrLow:        0.82   //                            (0.82 = 12.0 AFR)
    property int  afrSource:     1     // O2 DISPLAY: 0 = AFR, 1 = LAMBDA, 2 = OFF
                                       // (o2data is native lambda -> afr is canonical AFR)
    // afr is canonical AFR; afrShown converts it to the selected display unit
    readonly property real afrShown: afrSource === 1 ? afr / 14.7   // LAMBDA
                                   : afr                            // AFR  (OFF hides the gauge)

    // Each unit/source setting has an OFF state (the highest value) that hides
    // that side gauge entirely — both its panel box (static layer) and its live
    // content (dynamic layer): oil-temp/oil-press/coolant OFF=2, AFR OFF=3.
    readonly property bool showOilTemp:  oilTempUnits  <= 1                 // °C/°F only; OFF(2) blank
    readonly property bool showOilPress: oilPressUnits !== 2
    readonly property bool showCoolant:  tempunits     !== 2
    readonly property bool showAfr:      afrSource     !== 2
    readonly property bool showPeak:     showPeakGauge                       // PEAK card occupies a chosen corner slot
    property bool showPeakGauge:     false  // SHOW PEAK GAUGE menu toggle (default off)
    property int  peakGaugePosition: 1      // PEAK POSITION: 1=top-left 2=top-right 3=bottom-left 4=bottom-right
    // which metrics the PEAK card lists (default RPM+SPEED = original behavior)
    property bool peakShowRpm:      true
    property bool peakShowSpeed:    true
    property bool peakShowAfr:      false
    property bool peakShowOilTemp:  false
    property bool peakShowOilPress: false
    property bool peakShowCoolant:  false
    // {label,text} per enabled metric, converted to the user's units at read time
    readonly property var peakRows: {
        var a = [];
        var rpmRow = { label: "RPM", text: String(Math.round(peakRpm)) };
        var spdRow = { label: (speedunits === 0 ? "KM/H" : "MPH"),
                       text: String(Math.round(speedunits === 0 ? peakSpeed : peakSpeed / 1.609)) };
        if (placementSwap) { if (peakShowSpeed) a.push(spdRow); if (peakShowRpm) a.push(rpmRow); }
        else               { if (peakShowRpm) a.push(rpmRow); if (peakShowSpeed) a.push(spdRow); }
        if (peakShowAfr)      a.push({ label: (afrSource === 1 ? "\u03BB" : "AFR"),
                                       text: peakFmtAfr(peakAfrMin) + "\u2013" + peakFmtAfr(peakAfrMax) });
        if (peakShowOilTemp)  a.push({ label: "OIL T", text: peakFmtTemp(peakOilTemp, oilTempUnits) });
        if (peakShowOilPress) a.push({ label: "OIL P", text: peakFmtPressRange(peakOilPressMin, peakOilPressMax) });
        if (peakShowCoolant)  a.push({ label: "COOL",  text: peakFmtTemp(peakCoolant, tempunits) });
        return a;
    }
    readonly property int peakRowH: Math.max(9, Math.min(24, Math.floor((54 - (Math.max(1, peakRows.length) - 1)) / Math.max(1, peakRows.length))))
    readonly property int peakMaxVal: { var m = 1; for (var i = 0; i < peakRows.length; i++) m = Math.max(m, peakRows[i].text.length);  return m; }
    readonly property int peakMaxLab: { var m = 1; for (var j = 0; j < peakRows.length; j++) m = Math.max(m, peakRows[j].label.length); return m; }
    // ONE uniform font for the whole card: the largest that fits the row height
    // and the longest label/value, so every row matches (no per-cell shrink)
    readonly property int peakFont: Math.max(9, Math.min(20, peakRowH - 2,
                                     Math.floor(84 / (peakMaxVal * 0.60)),
                                     Math.floor(58 / (peakMaxLab * 0.60))))
    // vertically center the list in the space under the PEAK header
    readonly property int peakColY: Math.round(25 + Math.max(0,
                                     (54 - (peakRows.length * peakRowH + Math.max(0, peakRows.length - 1))) / 2))
    function peakFmtTemp(c, units) {
        if (c <= -1e8) return "--";
        return String(Math.round(units === 1 ? c * 9/5 + 32 : c)) + (units === 1 ? "\u00B0F" : "\u00B0C");
    }
    function peakFmtPressRange(lo, hi) {
        if (hi <= -1e8) return "--";
        if (oilPressUnits === 0) return String(Math.round(lo)) + "\u2013" + String(Math.round(hi)) + " PSI";
        return (lo / 14.5038).toFixed(1) + "\u2013" + (hi / 14.5038).toFixed(1) + " BAR";
    }
    function peakFmtAfr(a) {
        if (a <= -1e8 || a >= 1e8) return "--";
        return afrSource === 1 ? (a / 14.7).toFixed(2) : a.toFixed(1);
    }
    // peak-card corner coordinates + which corner gauge the card displaces
    readonly property real peakX: (peakGaugePosition === 2 || peakGaugePosition === 4) ? 612 : 12
    readonly property real peakY: (peakGaugePosition === 1 || peakGaugePosition === 2) ? 184 : 276
    readonly property bool peakAtOilPress: showPeak && peakGaugePosition === 1
    readonly property bool peakAtAfr:      showPeak && peakGaugePosition === 2
    readonly property bool peakAtOilTemp:  showPeak && peakGaugePosition === 3
    readonly property bool peakAtCoolant:  showPeak && peakGaugePosition === 4
    function peakOccupies(k) {
        return (k === "oilpress" && peakAtOilPress) || (k === "afr"     && peakAtAfr)
            || (k === "oiltemp"  && peakAtOilTemp)  || (k === "coolant" && peakAtCoolant);
    }

    // --- display ---
    property int  nightlight: 0        // 0..100 night dimmer (0 = off)

    // accent color assembled from the RGB scheme (CSS hex for the Canvas)
    function hx(n) { n = Math.max(0, Math.min(255, Math.round(n))); var s = n.toString(16); return (s.length < 2 ? "0" : "") + s; }
    readonly property string accent: "#" + hx(aR) + hx(aG) + hx(aB)
    // rpm-needle smoothing. The spring chases rpmDisplay toward the live rpm.
    // RPM DAMPING 1..10 sets the rpm-needle spring stiffness: 1 = snappiest
    // (tracks a throttle blip tightly), 10 = a calm, lazy gliding needle.
    // Geometric scale — each step multiplies stiffness by a constant ratio
    // (~0.63), so the *perceived* change is even across 1..10 instead of
    // bunching at the stiff end. Measured settle (step to 5000 rpm, to within
    // 2%), desktop sim — approximate, confirm feel on hardware:
    //    damp  spring  settle        damp  spring  settle
    //     1     55.0   ~25 ms         6      5.2   ~175 ms
    //     2     34.4   ~50 ms         7      3.3   ~300 ms
    //     3*    21.5   ~75 ms         8      2.0   ~475 ms
    //     4     13.4   ~100 ms        9      1.3   ~900 ms
    //     5      8.4   ~150 ms        10     0.8   ~1400 ms
    //   (* = default)
    readonly property real springVal: 55.0 * Math.pow(0.8 / 55.0, (Math.max(1, Math.min(10, rpmDamp)) - 1) / 9.0)

    // ---- bundled UI font ---------------------------------------------------
    // The IC7's Qt does not alias the generic "sans-serif" to a sans font (it
    // falls back to a serif), so we ship DejaVu Sans and use it explicitly.
    FontLoader { id: uiFontR; source: "assets/DejaVuSans.ttf"
        onStatusChanged: if (status === FontLoader.Ready) root.fontsReady() }
    // display face for the neon themes (NEON FONT setting). Used only for text made
    // of digits / A-Z / basic punctuation, which it covers; everything else (units
    // with a degree sign or lambda, icons, the menu rows) stays in DejaVu.
    FontLoader { id: uiFontD; source: "assets/pricedown.ttf" }
    property bool neonFont: true
    property bool menuGrid: true       // MENU GRID: moving tile background behind the settings screen
    readonly property bool   dispOn:   sunset && neonFont && uiFontD.status === FontLoader.Ready
    readonly property string dispFont: dispOn ? uiFontD.name : menuFont
    readonly property bool   dispBold: !dispOn          // single-weight face: no synthetic bold
    FontLoader { id: uiFontB; source: "assets/DejaVuSans-Bold.ttf"
        onStatusChanged: if (status === FontLoader.Ready) root.fontsReady() }
    // quoted family name for Canvas ctx.font; falls back until the font loads
    readonly property string ff: (uiFontR.status === FontLoader.Ready)
                                 ? ('"' + uiFontR.name + '"') : "sans-serif"
    // unquoted family name for QML Text elements (the ListView menu)
    readonly property string menuFont: (uiFontR.status === FontLoader.Ready)
                                       ? uiFontR.name : "sans-serif"
    function fontsReady() {
        if (typeof bg !== 'undefined') bg.requestPaint();
        // (the tach, readout layer and ListView menu are all item-based; their
        //  bindings re-render on their own when menuFont changes as the font
        //  loads — bg is the only canvas, so it is the only manual repaint)
    }

    // ---- decoded telltales (inputsdata bits) ------------------------------
    property bool tRace:     demoRace || (inputs & 0x800000)
    property bool tSport:    inputs & 0x1000000
    property bool tLeft:     inputs & 0x40
    property bool tRight:    inputs & 0x80
    // The raw turn bits above track the car's flasher relay (i.e. the actual bulb).
    // Mirror that state directly so the dash telltale lights and darkens in sync
    // with the bulb. It's refreshed each 50 ms by the input poll below (the same
    // path the D-pad uses, robust on backends that don't emit change signals). No
    // dash-side blink timer is applied here, so there is only one blinker (the
    // relay) -- that both keeps them in phase and avoids the earlier beat that
    // dropped blinks.
    property bool tLeftActive:  false
    property bool tRightActive: false

    // ---- spring-damped rpm + animation clock ------------------------------
    property real rpmDisplay: 0
    // damping 0.55 settles fast with little overshoot (was 0.30 = bouncy/slow).
    readonly property real springDamp: 0.30 + springVal * 0.025   // paired to the stiffness: clean settle, ~no bounce across the range
    Behavior on rpmDisplay { SpringAnimation { spring: root.springVal; damping: root.springDamp; epsilon: 1 } }
    onRpmChanged: { rpmDisplay = rpm; if (!demoOn && rpm > peakRpm) peakRpm = rpm; engCheck(); }

    // ---- power-on self-test sweep ------------------------------------------
    //  On boot, sweep the tach 0 -> max -> 0 while every telltale and shift
    //  light is lit, then hand over to live data. `selfTest` gates the readouts
    //  so the sweep value (not the engine-off placeholder) is shown. rpmShown is
    //  what the tach, rpm number and shift lights read.
    property bool  selfTest: true
    property real  sweepRpm: 0
    property real  settle:   0   // 0 = showing the swept value, 1 = eased onto live
    // during the test the tach sweeps up, then eases from the peak onto the live
    // value so nothing snaps when the test hands over to real data
    readonly property real rpmShown: selfTest ? (sweepRpm * (1 - settle) + rpmDisplay * settle) : rpmDisplay
    // 0..1 sweep progress; drives every bar during the power-on self-test
    readonly property real sweepFrac: Math.max(0, Math.min(1, sweepRpm / Math.max(1, rpmmax)))
    SequentialAnimation {
        id: bootSweep; running: false
        // sweep the tach + every bar up to full
        NumberAnimation { target: root; property: "sweepRpm"; from: 0; to: root.rpmmax; duration: 850; easing.type: Easing.OutCubic }
        PauseAnimation  { duration: 200 }
        // then ease everything from full down onto the real live values (no snap)
        NumberAnimation { target: root; property: "settle";   from: 0; to: 1;            duration: 700; easing.type: Easing.InOutCubic }
        ScriptAction    { script: root.selfTest = false }
    }

    // ---- fuel-bar damping --------------------------------------------------
    //  Tank fuel sloshes under cornering / braking / hills, so the bar is eased
    //  toward the live reading with a velocity limit: rapid slosh averages out
    //  because the bar can only move so fast and the transient targets cancel.
    //  FUEL DAMP 0 = raw/instant; 1 = light (settles in ~1-2s) ... 20 = heaviest
    //  (slow glide, ~8-10s, ignores transient slosh). fuelLevel is what every
    //  fuel readout reads (bar fill, low-fuel color, pump telltale).
    readonly property real fuelVel: Math.max(8.0, 75.0 - (fuelDamp - 1) * 8.0)   // %/sec: 75 at damp 1, down to a floor of 8 from damp 10 up
    property real fuelDisplay: 0
    Behavior on fuelDisplay { SmoothedAnimation { velocity: root.fuelVel } }
    // ---- trimmed-mean (median-window) fuel filter --------------------------
    //  Ring buffer of raw samples, sorted each tick; only the CENTER slice is
    //  averaged, so slosh spikes/dropouts sort to the ends and get discarded
    //  (no matching opposite transient needed to cancel them). fuelDamp sets the
    //  window: 0 = raw/off, 1 -> 6 samples (~1.5s) ... 9 -> 30 (~7.5s) ... 20 -> 63 (~16s). The
    //  filtered value feeds the smooth glide above.
    property var  fuelBuf: []
    readonly property int fuelWin: (fuelDamp <= 0) ? 1 : (3 + fuelDamp * 3)
    property real fuelFiltered: 0
    // Sample straight from the firmware when it is there: some IC7 builds update
    // fueldata without a change signal, which would leave the `fuel` binding stale
    // (same refinement as RaceX's FuelFilter).
    function fuelNow() {
        if (root.d && root.d.fueldata !== undefined) {
            var v = Number(root.d.fueldata);
            if (!isNaN(v)) return v;
        }
        return root.fuel;
    }
    function fuelSampleTick() {
        if (fuelDamp <= 0) return;                             // raw mode: filter idle
        var b = root.fuelBuf;
        b.push(root.fuelNow());
        while (b.length > root.fuelWin) b.shift();
        root.fuelBuf = b;
        var n = b.length;
        var a = b.slice().sort(function(x, y){ return x - y; });
        var center = Math.max(1, Math.round(n * 0.4));   // keep ~40% of the window
        var trim = Math.floor((n - center) / 2);         // drop the low/high ends
        var sum = 0, cnt = 0;
        for (var i = trim; i < n - trim; i++) { sum += a[i]; cnt++; }
        root.fuelFiltered = cnt > 0 ? sum / cnt : a[Math.floor(n / 2)];
    }
    Timer { interval: 250; repeat: true; running: root.fuelDamp > 0; onTriggered: root.fuelSampleTick() }
    onFuelFilteredChanged: fuelDisplay = fuelFiltered
    readonly property real fuelLevel: (fuelDamp <= 0) ? fuel : fuelDisplay
    // fuel bar fill fraction — follows the self-test sweep, else the live level
    readonly property real fuelBarFrac: selfTest ? (sweepFrac * (1 - settle) + (fuelLevel / 100) * settle) : fuelLevel / 100

    // Rev-lag debug overlay: set true to compare raw vs smoothed rpm when
    // tuning a dash's needle response. Off for normal use.
    property bool showRawRpm: false
    // Raw-sensor overlay: set true to see the RAW values the host sends, to
    // verify unit/scale assumptions (e.g. is oilpressuredata really PSI?). Off
    // for normal use.
    property bool showRawSensors: false

    // ---- repaint ----------------------------------------------------------
    //  The dash is declarative scene-graph nodes apart from the static `bg`
    //  canvas (chrome painted once). The tach ticks/glow, readouts, telltales
    //  and buttons update themselves through bindings — there is no per-frame
    //  canvas to pump. `bg` repaints only when a chrome-changing setting (rpm
    //  scale, side-gauge units) changes; those handlers live just below.

    // ---- derived ----------------------------------------------------------
    property bool overrev: rpmShown >= shiftNow      // crossed the shift value (per gear, see shiftNow)
    // engine off / key-on-engine-off: rpm sits at 0 (a running engine idles well
    // above 0). Used to show a centerd placeholder instead of a lone right-aligned
    // "0", which looks lost in the fixed-width box until the car starts.
    property bool engineOff: !selfTest && Math.round(rpmShown) < 1
    // RPM / Speed placement: false (default) keeps RPM big on top with speed
    // below; true swaps them. Each value keeps its own formatting (fixed-width
    // rpm, speed unit, engine-off dashes); only the slot it occupies changes.
    property bool placementSwap: false
    // Hide the 1k tach scale numbers when true (default false = shown).
    property bool hideTachNums: false
    // Hide the three shift lights below the tach when true (default false).
    property bool hideShiftLights: false
    property bool showModeButtons: false   // RACE/SPORT buttons hidden unless enabled (some models lack them)
    property int  vShift: 0                 // V-SHIFT: move whole dash up/down (tall-driver aid), +/-40px
    property int  speedShown: (speedunits === 0) ? speed : Math.round(speed / 1.609)
    property string gearLabel: {
        if ((root.inputs & 0x4000000) !== 0) return "R";   // reverse bit forces "R"
        switch (gearpos) {
            case 0: return "N"; case 9: return "P"; case 10: return "R";
            default: return (gearpos >= 1 && gearpos <= 8) ? String(gearpos) : "N";
        }
    }

    // ---- side-gauge helpers (one set per 'kind'; called from the declarative
    //  delegates below). Each reads live root.* values, so the QML bindings that
    //  call them update automatically when a reading or setting changes — no
    //  canvas repaint involved.
    function gaugeShown(k) {
        return k === "oiltemp" ? showOilTemp : k === "oilpress" ? showOilPress
             : k === "afr"     ? showAfr     : showCoolant;
    }
    function gaugeLabel(k) {
        return k === "oiltemp" ? "OIL TEMP" : k === "oilpress" ? "OIL PRESS"
             : k === "afr"     ? "AFR"      : "COOLANT";
    }
    function gaugeWarn(k) {
        if (k === "oiltemp")  return oiltemp  >= oilTempHigh;
        if (k === "oilpress") return (engRun && oilPressShown <= oilPressLow) || oilPressShown >= oilPressHigh;
        if (k === "afr")      { var l = afr / 14.7; return l < afrLow || l > afrHigh; }
        return watertemp >= coolantHigh;   // coolant
    }
    function gaugeFrac(k) {
        var f;
        if (k === "oiltemp")       f = (oiltemp  - oilTempLow)  / Math.max(1, oilTempHigh  - oilTempLow);
        else if (k === "oilpress") f = (oilPressShown - oilPressLow) / Math.max(1, oilPressHigh - oilPressLow);
        else if (k === "afr")    { var l = afr / 14.7; f = (l - afrLow) / Math.max(0.001, afrHigh - afrLow); }
        else                       f = (watertemp - coolantLow) / Math.max(1, coolantHigh - coolantLow);
        return Math.max(0, Math.min(1, f));
    }
    function gaugeVal(k) {
        if (k === "oiltemp")  return String(Math.round(oilTempUnits === 0 ? oiltemp : oiltemp * 9/5 + 32));
        if (k === "oilpress") return oilPressUnits === 0 ? String(Math.round(oilPressShown)) : (oilPressShown / 14.5038).toFixed(1);
        if (k === "afr")      return afrSource === 0 ? afrShown.toFixed(1) : afrShown.toFixed(2);
        return String(Math.round(tempunits === 0 ? watertemp : watertemp * 9/5 + 32));   // coolant
    }
    function gaugeUnit(k) {
        if (k === "oiltemp")  return oilTempUnits  === 0 ? "\u00B0C" : "\u00B0F";
        if (k === "oilpress") return oilPressUnits === 0 ? "PSI" : "BAR";
        if (k === "afr")      return afrSource === 1 ? "\u03BB" : "";
        return tempunits === 0 ? "\u00B0C" : "\u00B0F";   // coolant
    }

    // odo/trip distance conversion (km native -> selected unit)
    // Miles use the exact factor 0.621371. RaceX and other dashes on the unit use
    // 0.62, so they read 0.22 % lower in miles (about 11 miles at 5,000).
    readonly property real distFactor: (distEff === 0) ? 1.0 : 0.621371
    readonly property string distUnit: (distEff === 0) ? " km" : " mi"


    // =======================================================================
    //  THE GAUGE — a STATIC canvas layer (painted once; repainted only when a
    //  setting that changes the chrome does) under a declarative, GPU-composited
    //  layer for everything that moves.
    // =======================================================================
    onRevRedStartChanged:   bg.requestPaint()
    onRpmmaxChanged:        bg.requestPaint()
    onHideTachNumsChanged:  bg.requestPaint()
    onAccentChanged:        bg.requestPaint()
    onBgKeyChanged:         bg.requestPaint()

    property bool blinkOn: true          // shared 420 ms blink phase (warnings / shift flash)

    // =======================================================================
    //  HETHEL RACE visuals — shared geometry, color and animation state
    // =======================================================================
    // ---- rev-bar arch geometry. The bar is a slice of a very large circle whose
    //      center sits far below the screen, so the segments fan along a shallow
    //      arch across the top (Emira Track-mode style). Angles are degrees from
    //      vertical: -arcHalf (0 rpm, left) .. +arcHalf (RPM LIMIT, right).
    readonly property real arcCx:   400
    readonly property real arcCy:   1458
    readonly property real arcRi:   1356      // inner radius (segment roots)
    readonly property real arcHalf: 14.9
    readonly property int  segCount: Math.floor(rpmmax / 100) + 1
    readonly property real segPitch: (2 * arcHalf * Math.PI / 180) * 1378 / Math.max(1, segCount - 1)
    readonly property real segW:     Math.max(2, segPitch - 2.6)
    function arcTheta(v) { return -arcHalf + Math.max(0, Math.min(1, v / Math.max(1, rpmmax))) * 2 * arcHalf; }
    function arcRo(v)    { return arcRi + 36 + 14 * Math.max(0, Math.min(1, v / Math.max(1, rpmmax))); }   // wedge: taller toward the limit
    // index of the last lit segment. An int, so the ~90 segment bindings only
    // re-evaluate when the revs actually cross a segment — not on every frame.
    readonly property int litIndex: Math.floor((rpmShown + 30) / 100)

    // ---- Lotus palette: the accent (RED/GREEN/BLUE settings) is the yellow; the
    //      green is fixed. The rev bar runs green -> yellow -> red.
    readonly property string lotusGreen: sunset ? "#2ee6d6" : "#1fd071"     // bar-fill color (teal in SUNSET)
    function segColor(v) {
        var acc = Qt.rgba(aR / 255, aG / 255, aB / 255, 1);
        // zone colors: Lotus green / yellow / red, or teal / orange / hot pink in SUNSET
        var zg = sunset ? [46, 230, 214] : [31, 208, 113];
        var zy = sunset ? [255, 176, 58] : [255, 224, 0];
        var zr = sunset ? [255, 45, 111] : [255, 41, 41];
        if (barColors === 1) {                                    // ZONES
            if (v >= redFrom)    return Qt.rgba(zr[0] / 255, zr[1] / 255, zr[2] / 255, 1);
            if (v >= yellowFrom) return Qt.rgba(zy[0] / 255, zy[1] / 255, zy[2] / 255, 1);
            if (v >= greenFrom)  return Qt.rgba(zg[0] / 255, zg[1] / 255, zg[2] / 255, 1);
            return acc;
        }
        if (v >= rpmredline) return Qt.rgba(zr[0] / 255, zr[1] / 255, zr[2] / 255, 1);
        if (barColors === 0) return acc;                          // ACCENT
        var t = (v / Math.max(1, rpmredline) - 0.42) / 0.30;      // BLEND: green->accent over 42%..72% of SHIFT RPM
        t = Math.max(0, Math.min(1, t));
        return Qt.rgba((zg[0] + (aR - zg[0]) * t) / 255,
                       (zg[1] + (aG - zg[1]) * t) / 255,
                       (zg[2] + (aB - zg[2]) * t) / 255, 1);
    }

    // ---- power-on intro: side gauges slide in from the edges and the center
    //      fades up while the rev bar does its self-test sweep.
    property real intro: 0
    NumberAnimation { id: introAnim; target: root; property: "intro"; from: 0; to: 1; duration: 900; easing.type: Easing.OutCubic }

    // ---- gear-change pop: the gear digit punches up and settles, with an accent
    //      flash behind it. Event-driven (runs only on a gear change).
    property real gearScale: 1
    property real gearFlash: 0
    ParallelAnimation {
        id: gearPop
        SequentialAnimation {
            NumberAnimation { target: root; property: "gearScale"; to: 1.30; duration: 60 }
            NumberAnimation { target: root; property: "gearScale"; to: 1.00; duration: 280; easing.type: Easing.OutBack }
        }
        NumberAnimation { target: root; property: "gearFlash"; from: 0.8; to: 0; duration: 450; easing.type: Easing.OutQuad }
    }
    // gear roll: the old digit slides out and the new one slides in — up on an
    // upshift, down on a downshift. FX: GEAR ROLL off falls back to the pop.
    property string gearLast: "N"       // digit shown before the latest change
    property string gearOld:  "N"       // digit sliding out
    property real   gearRoll: 1         // 0 = old digit showing ... 1 = new digit settled
    property int    gearDir:  1         // +1 upshift, -1 downshift
    function gearOrd(l) { return l === "R" ? -1 : ((l === "N" || l === "P") ? 0 : parseInt(l)); }
    NumberAnimation { id: gearRollAnim;  target: root; property: "gearRoll";  from: 0;   to: 1; duration: 230; easing.type: Easing.OutCubic }
    NumberAnimation { id: gearFlashAnim; target: root; property: "gearFlash"; from: 0.8; to: 0; duration: 450; easing.type: Easing.OutQuad }
    onGearLabelChanged: {
        gearOld = gearLast; gearLast = gearLabel;
        if (selfTest) return;
        gearDir = gearOrd(gearLabel) >= gearOrd(gearOld) ? 1 : -1;
        if (fxRoll) { gearRollAnim.restart(); gearFlashAnim.restart(); }
        else gearPop.restart();
    }

    // ---- limiter stutter: at RPM LIMIT the last lit segments flicker fast
    readonly property bool limiting: fxLimiter && !selfTest && rpmShown >= rpmmax - 150
    property bool limPhase: true
    Timer { interval: 55; repeat: true; running: root.limiting; onTriggered: root.limPhase = !root.limPhase }

    // ---- launch mode: stationary with the revs up -> target band on the bar
    readonly property bool launchArmed: fxLaunch && !selfTest && speed < 3 && rpmShown >= 2000 && gearLabel !== "R"
    readonly property bool launchReady: launchArmed && Math.abs(rpmShown - launchRpm) <= 300
    property real launchFlash: 0
    NumberAnimation { id: launchGo; target: root; property: "launchFlash"; from: 1; to: 0; duration: 900; easing.type: Easing.OutQuad }
    onLaunchArmedChanged: if (!launchArmed && fxLaunch && speed >= 3) launchGo.restart()

    // ---- accel / brake bar: longitudinal g from the change in road speed over
    //      the last 0.5 s (10 Hz sampling; 1 g = 35.3 km/h per second)
    property var  spdBuf: []
    property real accelG: 0
    Timer {
        interval: 100; repeat: true; running: root.fxAccel || root.rightWing === 5
        onTriggered: {
            var b = root.spdBuf; b.push(root.speed); if (b.length > 6) b.shift();
            var g = (b.length > 1) ? (b[b.length - 1] - b[0]) / ((b.length - 1) * 0.1) / 35.3 : 0;
            g = Math.max(-1.2, Math.min(1.2, g));
            if (Math.abs(g - root.accelG) >= 0.02 || (g === 0 && root.accelG !== 0)) root.accelG = g;
        }
    }

    // ---- new-best flash: when the right wing shows MAX SPEED / MAX RPM and the
    //      session max is beaten, the value counts up and flashes green once the
    //      run-up ends. A new best 0-60 time flashes the same way.
    readonly property real maxTarget: rightWing === 2 ? (speedunits === 0 ? peakSpeed : peakSpeed / 1.609)
                                    : rightWing === 3 ? peakRpm : 0
    property real maxPrev: 0
    property real bestFlash: 0
    NumberAnimation { id: bestAnim; target: root; property: "bestFlash"; from: 1; to: 0; duration: 1100; easing.type: Easing.OutQuad }
    Timer { id: bestSettle; interval: 500; repeat: false; onTriggered: if (root.fxBest && !root.selfTest) bestAnim.restart() }
    onMaxTargetChanged: { if (maxTarget > maxPrev + 1) bestSettle.restart(); maxPrev = maxTarget; }

    // ---- RACE mode takeover (RACE input, 0x800000): the side gauges shrink back
    //      and the gear + rev bar grow.
    readonly property bool raceOn: fxRace && tRace
    property real raceAmt: raceOn ? 1 : 0
    Behavior on raceAmt { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }

    // ---- critical warning takeover: low oil pressure / coolant overtemp slide a
    //      red banner across the center (in, hold, out). The side box keeps pulsing.
    readonly property bool critOil:  !selfTest && showOilPress && engRun && oilPressShown <= oilPressLow
    readonly property bool critCool: !selfTest && showCoolant && watertemp >= coolantHigh
    readonly property bool critAny:  critOil || critCool
    property real bannerX: -800
    property string bannerText: ""
    SequentialAnimation {
        id: bannerAnim
        NumberAnimation { target: root; property: "bannerX"; from: -800; to: 0;   duration: 320; easing.type: Easing.OutCubic }
        PauseAnimation  { duration: 2600 }
        NumberAnimation { target: root; property: "bannerX"; from: 0;    to: 800; duration: 320; easing.type: Easing.InCubic }
    }
    // 700 ms confirm so the oil-pressure build-up at engine start does not fire it
    Timer { id: critConfirm; interval: 700; repeat: false
            onTriggered: if (root.critAny && root.fxBanner) {
                root.bannerText = root.critOil ? "LOW OIL PRESSURE" : "COOLANT OVERTEMP";
                bannerAnim.restart(); } }
    onCritOilChanged:  if (critOil)  critConfirm.restart()
    onCritCoolChanged: if (critCool) critConfirm.restart()

    // ---- cold-engine rev ceiling: until the oil reaches OIL TEMP LOW the bar
    //      shows a blue band above a reduced ceiling, which rises from 55 % of
    //      SHIFT RPM (50 deg C below OIL TEMP LOW) to 100 % as the oil warms.
    readonly property bool coldActive: fxCold && !selfTest && showOilTemp && oiltemp < oilTempLow
    readonly property real coldCeil: rpmredline * (0.55 + 0.45 * Math.max(0, Math.min(1, (oiltemp - (oilTempLow - 50)) / 50)))
    readonly property int  coldIndex: coldActive ? Math.ceil(coldCeil / 100) : 99999

    // ---- shutdown sweep: when a running engine stops, everything slides / fades
    //      out (mirror of the power-on intro), then returns for key-on readings.
    // Triggered from the RAW rpm with hysteresis (running above 300, stopped below
    // 50), so it fires at once and does not wait for the damped needle to reach 0.
    property bool engRun: false
    property bool engRunDemo: false        // "running" came from the FX demo's simulated rpm
    function engCheck() {
        if (rpm > 300) { if (!engRun) engRunDemo = demoOn; engRun = true; }
        else if (rpm < 50 && engRun) {
            engRun = false;
            // a real stop, or the Shutdown sweep demo itself — never the end of another demo
            var show = demoOn ? (demoKey === "fxShutdown") : !engRunDemo;
            if (show && fxShutdown && !selfTest) shutdownAnim.restart();
        }
    }
    SequentialAnimation {
        id: shutdownAnim
        NumberAnimation { target: root; property: "intro"; to: 0; duration: 520; easing.type: Easing.InCubic }
        PauseAnimation  { duration: 500 }
        NumberAnimation { target: root; property: "intro"; to: 1; duration: 700; easing.type: Easing.OutCubic }
    }

    // ---- rev tell-tale: a marker that rides the peak of each rev, holds for a
    //      moment, then falls back (race-tach tell-tale). Idle when revs are steady.
    property real rpmTell: 0
    onRpmShownChanged: {
        if (selfTest) return;
        if (rpmShown >= rpmTell) { tellFall.stop(); rpmTell = rpmShown; tellHold.restart(); }
        else if (!tellFall.running && !tellHold.running) tellHold.restart();
    }
    onRpmTellChanged: if (rpmTell < rpmShown) { tellFall.stop(); rpmTell = rpmShown; }
    Timer { id: tellHold; interval: 1400; repeat: false; onTriggered: tellFall.start() }
    NumberAnimation { id: tellFall; target: root; property: "rpmTell"; to: 0; duration: 1800; easing.type: Easing.InQuad }

    // ---- live dash view (wrapped so the settings page can show a preview) --
    Rectangle { anchors.fill: parent; z: -3; color: root.bgS(0.042, 1) }   // settings-screen backdrop
    // Moving tile grid behind the settings screen (GridBackground.qml, from the
    // AgeSolo dash). A GPU shader that animates only while the menu is open; the
    // MENU GRID setting turns it off (plain backdrop above).
    GridBackground {
        anchors.fill: parent
        z: -2
        opacity: (root.menuGrid && root.menuOpen) ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 420 } }
        visible: opacity > 0
        backColor:   root.bgS(0.058, 2)
        backColor2:  root.bgS(0.033, 1)
        tileColor:   root.bgS(0.292, 18)
        tileColor2:  root.bgS(0.150, 6)
        edgeColor:   root.bgS(1.1, 60)
        accentColor: root.accent
        tilt: 0.7
    }
    Item {
        id: dashView
        width: 800; height: 480
        // 0 = full screen, 1 = shrunk into the settings frame (x 446, y 86, 43.5 %)
        property real menuAmt: root.menuOpen ? 1 : 0
        Behavior on menuAmt { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
        transformOrigin: Item.TopLeft
        x: 446 * menuAmt; y: 86 * menuAmt
        scale: 1 - 0.565 * menuAmt
        Item {
            id: dashShift
            anchors.fill: parent
            transform: Translate { y: root.vShift }   // V-SHIFT lives here so the live preview shows it too

    // ---- STATIC layer ------------------------------------------------------
    Canvas {
        id: bg
        anchors.fill: parent
        antialiasing: true
        renderStrategy: Canvas.Cooperative

        onPaint: {
            var ctx = getContext("2d");
            ctx.clearRect(0, 0, width, height);
            drawBackdrop(ctx);       // green-black gradient, center glow, hex weave, bottom bar
            drawArcStatic(ctx);      // unlit rev-bar segments + hairline
            drawArcNumbers(ctx);     // 1k scale labels under the bar
            drawCenterStatic(ctx);   // gear shield + wings
        }

        function drawBackdrop(ctx) {
            var g = ctx.createLinearGradient(0, 0, 0, height);
            g.addColorStop(0.0, root.bgS(0.033, 1)); g.addColorStop(0.55, root.bgS(0.117, 4)); g.addColorStop(1.0, root.bgS(0.042, 1));
            ctx.fillStyle = g; ctx.fillRect(0, 0, width, height);
            if (root.mapBg) { drawMap(ctx); } else if (root.sunset) { drawSunset(ctx); } else {
            // deep-green glow behind the gear
            var rg = ctx.createRadialGradient(400, 205, 10, 400, 205, 330);
            rg.addColorStop(0.0, root.bgA(1, 0, 0.42)); rg.addColorStop(1.0, root.bgA(1, 0, 0));
            ctx.fillStyle = rg; ctx.fillRect(0, 60, width, 310);
            // faint hexagon weave, fading out from the center
            var R = 15, dx = R * Math.sqrt(3), dy = R * 1.5;
            ctx.lineWidth = 1;
            for (var row = 0; row * dy < 250; row++) {
                var y = 130 + row * dy;
                for (var col = 0; col * dx < 460; col++) {
                    var x = 170 + col * dx + ((row % 2) ? dx / 2 : 0);
                    var dd = Math.sqrt((x - 400) * (x - 400) + (y - 215) * (y - 215) * 1.6);
                    var al = 0.20 * (1 - dd / 240);
                    if (al < 0.012) continue;
                    ctx.strokeStyle = root.bgA(1.1, 60, al);
                    ctx.beginPath();
                    for (var k = 0; k < 6; k++) {
                        var a = (60 * k + 30) * Math.PI / 180;
                        if (k === 0) ctx.moveTo(x + R * Math.cos(a), y + R * Math.sin(a));
                        else         ctx.lineTo(x + R * Math.cos(a), y + R * Math.sin(a));
                    }
                    ctx.closePath(); ctx.stroke();
                }
            }
            }
            // bottom bar
            ctx.fillStyle = root.bgS(0.142, 6); ctx.fillRect(0, 366, width, 44);
            ctx.fillStyle = root.bgS(0.508, 29); ctx.fillRect(0, 366, width, 2);
            ctx.fillStyle = root.accentInk; ctx.fillRect(330, 366, 140, 2);
            ctx.fillStyle = root.bgS(0.325, 14); ctx.fillRect(0, 408, width, 2);
        }

        // SUNSET theme backdrop: dusk sky, a striped setting sun on the horizon and
        // palm silhouettes in the wings (all static, painted once)
        function drawSunset(ctx) {
            var g = ctx.createLinearGradient(0, 0, 0, 366);
            g.addColorStop(0.0, "#0c0422"); g.addColorStop(0.45, "#2a0f5c"); g.addColorStop(0.82, "#6a1f7c"); g.addColorStop(1.0, "#b83b78");
            ctx.fillStyle = g; ctx.fillRect(0, 0, width, 366);
            ctx.save();
            ctx.beginPath(); ctx.rect(0, 0, width, 366); ctx.clip();
            var sg = ctx.createLinearGradient(0, 240, 0, 366);
            sg.addColorStop(0.0, "rgba(255,214,90,0.42)"); sg.addColorStop(1.0, "rgba(255,70,150,0.42)");
            ctx.fillStyle = sg;
            ctx.beginPath(); ctx.arc(400, 366, 126, Math.PI, 2 * Math.PI); ctx.fill();
            ctx.fillStyle = "rgba(70,20,110,0.85)";                 // horizon stripes across the sun
            for (var i = 0; i < 6; i++) ctx.fillRect(264, 286 + i * 14, 272, 2 + i * 1.6);
            ctx.restore();
            palm(ctx, 236, 366, 112, -16); palm(ctx, 292, 366, 76, 10);
            palm(ctx, 564, 366, 112, 16);  palm(ctx, 508, 366, 76, -10);
        }
        // CITY MAP theme backdrop: a night-mode street map — angled city blocks with
        // blue buildings, a sand beach and the sea (an invented layout, painted once)
        function drawMap(ctx) {
            ctx.fillStyle = "#2a3350"; ctx.fillRect(0, 0, width, 366);            // roads show through the gaps
            ctx.save();
            ctx.beginPath(); ctx.rect(0, 0, width, 366); ctx.clip();
            ctx.translate(400, 190); ctx.rotate(-0.36);
            for (var i = -5; i <= 5; i++) {
                for (var j = -5; j <= 5; j++) {
                    var bx = i * 122 - 52, by = j * 88 - 36;
                    ctx.fillStyle = "#19213a"; ctx.fillRect(bx, by, 106, 74);     // city block
                    var h = ((i * 7 + j * 13) % 5 + 5) % 5;                       // which buildings this block gets
                    if (h < 3) building(ctx, bx + 10, by + 10, 38 + h * 9, 22);
                    if (h === 1 || h === 4) building(ctx, bx + 58, by + 36, 34, 26);
                    if (h === 2) building(ctx, bx + 14, by + 44, 22, 18);
                }
            }
            // beach + sea on the right (a wavy coast, diagonal on screen)
            ctx.fillStyle = "#6f6440";
            ctx.beginPath(); ctx.moveTo(250, -500);
            ctx.quadraticCurveTo(210, -200, 262, -40); ctx.quadraticCurveTo(300, 90, 236, 250); ctx.quadraticCurveTo(210, 380, 250, 520);
            ctx.lineTo(900, 520); ctx.lineTo(900, -500); ctx.closePath(); ctx.fill();
            var wg = ctx.createLinearGradient(310, 0, 620, 0);
            wg.addColorStop(0.0, "#1e62b8"); wg.addColorStop(1.0, "#0f2f6e");
            ctx.fillStyle = wg;
            ctx.beginPath(); ctx.moveTo(322, -500);
            ctx.quadraticCurveTo(286, -200, 334, -40); ctx.quadraticCurveTo(372, 90, 310, 250); ctx.quadraticCurveTo(284, 380, 322, 520);
            ctx.lineTo(900, 520); ctx.lineTo(900, -500); ctx.closePath(); ctx.fill();
            ctx.restore();
            // calm the center so the readouts stay legible
            var vg = ctx.createRadialGradient(400, 215, 30, 400, 215, 360);
            vg.addColorStop(0.0, "rgba(8,12,34,0.80)"); vg.addColorStop(0.55, "rgba(8,12,34,0.55)"); vg.addColorStop(1.0, "rgba(8,12,34,0.25)");
            ctx.fillStyle = vg; ctx.fillRect(0, 0, width, 366);
        }
        function building(ctx, x, y, w, h) {       // extruded block: darker side, lighter roof offset up-left
            ctx.fillStyle = "#1f3f8c"; ctx.fillRect(x, y, w, h);
            ctx.fillStyle = "#3566cc"; ctx.fillRect(x - 3, y - 5, w, h);
        }
        function palm(ctx, x, base, h, lean) {
            var tx = x + lean, ty = base - h, col = "#12052a";
            ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = Math.max(3, h * 0.045);
            ctx.beginPath(); ctx.moveTo(x, base); ctx.quadraticCurveTo(x + lean * 0.15, base - h * 0.6, tx, ty); ctx.stroke();
            var angs = [-172, -140, -108, -72, -40, -8, 22, 158], len = h * 0.52;
            for (var i = 0; i < angs.length; i++) {
                var a = angs[i] * Math.PI / 180, cx = Math.cos(a), sy = Math.sin(a);
                var ex = tx + len * cx, ey = ty + len * sy + len * 0.30;      // tip droops
                ctx.beginPath(); ctx.moveTo(tx, ty);
                ctx.quadraticCurveTo(tx + len * 0.55 * cx, ty + len * 0.55 * sy - len * 0.22, ex, ey);
                ctx.quadraticCurveTo(tx + len * 0.50 * cx, ty + len * 0.50 * sy + len * 0.04, tx, ty);
                ctx.fill();
            }
        }

        // unlit baseline segments, one per 100 rpm (the lit ones are scene-graph
        // Rectangles drawn exactly over these)
        function drawArcStatic(ctx) {
            for (var v = 0; v <= root.rpmmax; v += 100) {
                var th = root.arcTheta(v) * Math.PI / 180;
                var major = (v % 1000 === 0), redZone = (v >= root.revRedStart);
                var ri = major ? root.arcRi - 7 : root.arcRi, ro = root.arcRo(v);
                var rm = (ri + ro) / 2;
                ctx.save();
                ctx.translate(root.arcCx + rm * Math.sin(th), root.arcCy - rm * Math.cos(th));
                ctx.rotate(th);
                ctx.fillStyle = redZone ? (root.light ? "#f0c0c0" : "#571a1a") : (major ? root.bgS(0.525, 44) : root.bgS(0.317, 20));
                ctx.fillRect(-root.segW / 2, -(ro - ri) / 2, root.segW, ro - ri);
                ctx.restore();
            }
            // hairline under the bar
            var a0 = (-90 - root.arcHalf) * Math.PI / 180, a1 = (-90 + root.arcHalf) * Math.PI / 180;
            ctx.strokeStyle = root.bgS(0.508, 29); ctx.lineWidth = 2;
            ctx.beginPath(); ctx.arc(root.arcCx, root.arcCy, root.arcRi - 12, a0, a1); ctx.stroke();
        }

        function drawArcNumbers(ctx) {
            if (root.hideTachNums) return;
            ctx.font = "bold 19px " + root.ff; ctx.textAlign = "center"; ctx.textBaseline = "middle";
            var rLbl = root.arcRi - 24;
            for (var n = 0; n * 1000 <= root.rpmmax; n++) {
                var th = root.arcTheta(n * 1000) * Math.PI / 180;
                ctx.fillStyle = (n * 1000 >= root.revRedStart) ? root.redSoft : root.fg2;
                ctx.fillText(String(n), root.arcCx + rLbl * Math.sin(th), root.arcCy - rLbl * Math.cos(th));
            }
        }

        function drawCenterStatic(ctx) {
            // chamfered gear shield (center 400,200)
            shield(ctx, 400, 200, 66, 62, 20);
            var g = ctx.createLinearGradient(0, 138, 0, 262);
            g.addColorStop(0, root.bgS(0.25, 12)); g.addColorStop(1, root.bgS(0.083, 3));
            ctx.fillStyle = g; ctx.fill();
            shield(ctx, 400, 200, 66, 62, 20); ctx.strokeStyle = root.accentInk; ctx.lineWidth = 2.5; ctx.stroke();
            shield(ctx, 400, 200, 59, 55, 17); ctx.strokeStyle = root.bgS(0.508, 29); ctx.lineWidth = 1.5; ctx.stroke();
            // wings: hairline + three slashes each side, pointing at the shield
            ctx.lineWidth = 2; ctx.strokeStyle = root.bgS(0.508, 29);
            ctx.beginPath(); ctx.moveTo(200, 236); ctx.lineTo(296, 236); ctx.stroke();
            ctx.beginPath(); ctx.moveTo(504, 236); ctx.lineTo(600, 236); ctx.stroke();
            ctx.fillStyle = root.accentInk;
            for (var i = 0; i < 3; i++) {
                ctx.globalAlpha = 1.0 - i * 0.3;
                slash(ctx, 322 - i * 9, 229, 1); slash(ctx, 478 + i * 9, 229, -1);
            }
            ctx.globalAlpha = 1.0;
        }
        function shield(ctx, cx, cy, hw, hh, c) {
            ctx.beginPath();
            ctx.moveTo(cx - hw + c, cy - hh); ctx.lineTo(cx + hw - c, cy - hh);
            ctx.lineTo(cx + hw, cy - hh + c); ctx.lineTo(cx + hw, cy + hh - c);
            ctx.lineTo(cx + hw - c, cy + hh); ctx.lineTo(cx - hw + c, cy + hh);
            ctx.lineTo(cx - hw, cy + hh - c); ctx.lineTo(cx - hw, cy - hh + c);
            ctx.closePath();
        }
        function slash(ctx, x, y, dir) {   // small slanted bar (14 px tall, 5 px wide)
            ctx.beginPath();
            ctx.moveTo(x, y); ctx.lineTo(x + 5, y); ctx.lineTo(x + 5 - dir * 6, y + 14); ctx.lineTo(x - dir * 6, y + 14);
            ctx.closePath(); ctx.fill();
        }
    }

    // ---- REV BAR (declarative, GPU-composited) -----------------------------
    //  One Rectangle per 100 rpm, rotated onto the arch, lit by `litIndex`.
    //  Lighting is instant; un-lighting fades, which leaves a short comet tail
    //  when the revs drop. A wide low-opacity sibling per segment is the glow.
    //  Past SHIFT RPM the whole lit bar turns red and flashes.
    Item {
        id: tachLit
        anchors.fill: parent

        Repeater {
            model: root.segCount
            delegate: Item {
                id: seg
                readonly property int    v:      index * 100
                readonly property bool   major:  (v % 1000) === 0
                readonly property bool   lit:    index <= root.litIndex
                readonly property real   th:     root.arcTheta(v)
                readonly property real   thR:    th * Math.PI / 180
                readonly property real   ri:     major ? root.arcRi - 7 : root.arcRi
                readonly property real   ro:     root.arcRo(v) + 7 * root.raceAmt      // RACE mode: lit bar grows
                readonly property real   rmid:   (ri + ro) / 2
                readonly property real   px:     root.arcCx + rmid * Math.sin(thR)
                readonly property real   py:     root.arcCy - rmid * Math.cos(thR)
                readonly property color  zoneCol: root.segColor(v)
                readonly property color  litCol:  root.overrev ? "#ff2a2a" : zoneCol
                readonly property bool   hot:    root.fxBloom && v >= root.revRedStart             // redline bloom
                readonly property bool   cold:   index >= root.coldIndex && v < root.revRedStart   // cold-oil band
                readonly property bool   lim:    root.limiting && index > root.litIndex - 6        // limiter stutter

                Rectangle {   // soft glow (wider + stronger in the red zone)
                    width: root.segW + (seg.hot ? 18 : 9); height: seg.ro - seg.ri + (seg.hot ? 22 : 12); radius: 5
                    antialiasing: true
                    color: seg.litCol
                    opacity: seg.lit ? (seg.hot ? 0.30 : 0.17) : 0
                    x: seg.px - width / 2; y: seg.py - height / 2
                    rotation: seg.th
                }
                Rectangle {   // lit segment (overdraws the dim baseline on bg)
                    width: root.segW; height: seg.ro - seg.ri
                    antialiasing: true
                    color: (seg.lit || !seg.cold) ? seg.litCol : "#3a9dff"
                    opacity: seg.lit ? ((seg.lim && !root.limPhase) ? 0.10
                                        : ((root.overrev && !root.blinkOn) ? 0.45 : 1))
                                     : (seg.cold ? 0.55 : 0)
                    Behavior on opacity { NumberAnimation { duration: seg.lit ? 0 : 170 } }   // fade OUT only -> comet tail
                    x: seg.px - width / 2; y: seg.py - height / 2
                    rotation: seg.th
                }
            }
        }

        // white-hot leading edge riding the live rev position
        Item {
            id: revHead
            visible: root.rpmShown > 60
            readonly property real th:  root.arcTheta(root.rpmShown)
            readonly property real thR: th * Math.PI / 180
            readonly property real ro:  root.arcRo(root.rpmShown) + 7 * root.raceAmt
            readonly property bool hot: root.fxBloom && root.rpmShown >= root.revRedStart
            readonly property real rm:  (root.arcRi + ro) / 2
            Rectangle {
                width: root.segW + (revHead.hot ? 34 : 14); height: revHead.ro - root.arcRi + (revHead.hot ? 34 : 18); radius: 9
                antialiasing: true; color: revHead.hot ? "#ff5a3a" : root.fg; opacity: revHead.hot ? 0.30 : 0.16
                Behavior on width { NumberAnimation { duration: 180 } }
                x: root.arcCx + revHead.rm * Math.sin(revHead.thR) - width / 2
                y: root.arcCy - revHead.rm * Math.cos(revHead.thR) - height / 2
                rotation: revHead.th
            }
            Rectangle {
                width: Math.max(3, root.segW * 0.7); height: revHead.ro - root.arcRi + 6
                antialiasing: true; color: root.fg
                x: root.arcCx + revHead.rm * Math.sin(revHead.thR) - width / 2
                y: root.arcCy - revHead.rm * Math.cos(revHead.thR) - height / 2
                rotation: revHead.th
            }
        }

        // tell-tale marker (peak of the last rev; holds, then falls back)
        Rectangle {
            id: tellMark
            readonly property real th:  root.arcTheta(root.rpmTell)
            readonly property real thR: th * Math.PI / 180
            readonly property real ro:  root.arcRo(root.rpmTell) + 5
            readonly property real rm:  (root.arcRi + ro) / 2
            width: 3; height: ro - root.arcRi + 4
            antialiasing: true
            color: root.rpmTell >= root.revRedStart ? "#ff5555" : root.accentInk
            opacity: (!root.selfTest && root.rpmTell > root.rpmShown + 150) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: 200 } }
            x: root.arcCx + rm * Math.sin(thR) - width / 2
            y: root.arcCy - rm * Math.cos(thR) - height / 2
            rotation: th
        }
    }

    // ---- markers on the rev bar: launch target band --------------------------
    Item {
        id: barMarks
        anchors.fill: parent
        Item {        // shift point for the current gear (only when a per-gear value is set)
            id: shiftPin
            readonly property real th:  root.arcTheta(root.shiftMark)
            readonly property real thR: th * Math.PI / 180
            readonly property real ro:  root.arcRo(root.shiftMark)
            // only in a forward gear: in neutral, reverse or park there is no shift to mark
            opacity: (root.shiftByGear && !root.selfTest && root.shiftGear >= 1 && root.shiftGear <= 6) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: 200 } }
            visible: opacity > 0.01
            Rectangle {   // pointer just outside the bar
                width: 7; height: 14; radius: 2; antialiasing: true
                color: root.fg; border.width: 1; border.color: root.accentInk
                x: root.arcCx + (shiftPin.ro + 11) * Math.sin(shiftPin.thR) - width / 2
                y: root.arcCy - (shiftPin.ro + 11) * Math.cos(shiftPin.thR) - height / 2
                rotation: shiftPin.th
            }
            Rectangle {   // hairline across the bar at that rpm
                readonly property real rm: (root.arcRi + shiftPin.ro) / 2
                width: 2; height: shiftPin.ro - root.arcRi + 2; antialiasing: true
                color: root.fg; opacity: 0.7
                x: root.arcCx + rm * Math.sin(shiftPin.thR) - width / 2
                y: root.arcCy - rm * Math.cos(shiftPin.thR) - height / 2
                rotation: shiftPin.th
            }
        }
        Repeater {    // launch band edges (LAUNCH RPM +/- 300)
            model: [ -300, 300 ]
            Rectangle {
                readonly property real v:   root.launchRpm + modelData
                readonly property real th:  root.arcTheta(v)
                readonly property real thR: th * Math.PI / 180
                readonly property real ro:  root.arcRo(v) + 12
                readonly property real rm:  (root.arcRi - 10 + ro) / 2
                width: 4; height: ro - root.arcRi + 10; radius: 2
                antialiasing: true
                color: root.launchReady ? root.lotusGreen : root.fg
                opacity: root.launchArmed ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: 160 } }
                visible: opacity > 0.01
                x: root.arcCx + rm * Math.sin(thR) - width / 2
                y: root.arcCy - rm * Math.cos(thR) - height / 2
                rotation: th
            }
        }
    }

    // ---- DYNAMIC readout layer (declarative) -------------------------------
    //  Every readout is a scene-graph Text/Rectangle node bound to its value, so
    //  only the node that changed re-renders (on the GPU).
    Item {
        id: readouts
        anchors.fill: parent

        // ===== shift lights: top center, above the crown of the rev bar. Each
        // lights by its inputsdata bit OR by rpm (90 / 95 / 100 % of SHIFT RPM);
        // past the shift point everything lit flashes.
        Row {
            visible: !root.hideShiftLights && !root.fxSeq && !root.sunset
            anchors.horizontalCenter: parent.horizontalCenter
            y: 14; spacing: 18
            Repeater {
                model: [ { bit: 0x80000,  rpmFrac: 0.90 },
                         { bit: 0x100000, rpmFrac: 0.95 },
                         { bit: 0x200000, rpmFrac: 1.00 } ]   // shift 1 / 2 / 3
                Image {
                    source: "assets/shiftlight.png"
                    height: 24
                    width: implicitHeight > 0 ? 24 * implicitWidth / implicitHeight : 34
                    fillMode: Image.PreserveAspectFit
                    smooth: true; antialiasing: true
                    opacity: {
                        var lit = ((root.inputs & modelData.bit) !== 0)
                                  || (root.rpmShown >= root.shiftNow * modelData.rpmFrac);
                        if (!lit) return 0.0;
                        return root.overrev ? (root.blinkOn ? 1.0 : 0.0) : 1.0;
                    }
                }
            }
        }

        // ===== sequential shift lights (FX: SEQ SHIFT LIGHTS): 12 LEDs that fill
        // from both ends toward the center — green, yellow, red — from 82 % to
        // 100 % of SHIFT RPM, then the whole row flashes. The three inputsdata
        // shift bits light the outer / middle / inner pairs as well.
        Row {
            visible: !root.hideShiftLights && root.fxSeq && !root.sunset
            anchors.horizontalCenter: parent.horizontalCenter
            y: 20; spacing: 6
            Repeater {
                model: 12
                Rectangle {
                    readonly property int  pair: index < 6 ? index : 11 - index          // 0 = outer ... 5 = center
                    readonly property int  bit:  pair < 2 ? 0x80000 : (pair < 4 ? 0x100000 : 0x200000)
                    readonly property bool lit:  root.rpmShown >= root.shiftNow * (0.82 + 0.036 * pair)
                                                 || (root.inputs & bit) !== 0
                    width: 22; height: 10; radius: 5
                    color: !lit ? root.bgS(0.208, 16)
                         : (root.overrev ? (root.blinkOn ? "#ff2a2a" : (root.light ? "#f0b4b4" : "#3a0d0d"))
                         : (pair < 2 ? root.lotusGreen : (pair < 4 ? "#ffe000" : "#ff2a2a")))
                    border.width: 1; border.color: lit ? root.fg : root.bgS(0.508, 29)
                }
            }
        }

        // ===== SUNSET theme shift lights: five stars that fill left to right from
        // 60 % to 100 % of SHIFT RPM (the shift bits light stars 3 / 4 / 5 too); at
        // the shift point all five flash red / blue.
        Row {
            visible: !root.hideShiftLights && root.sunset
            anchors.horizontalCenter: parent.horizontalCenter
            y: 4; spacing: 12
            Repeater {
                model: 5
                Text {
                    readonly property int  bit: index === 2 ? 0x80000 : (index === 3 ? 0x100000 : (index === 4 ? 0x200000 : 0))
                    readonly property bool lit: root.rpmShown >= root.shiftNow * (0.60 + 0.10 * index)
                                                || (bit !== 0 && (root.inputs & bit) !== 0)
                    text: lit ? "\u2605" : "\u2606"
                    color: !lit ? root.bgS(0.508, 29)
                         : (root.overrev ? (root.blinkOn ? "#ff2d55" : "#3d7bff") : "#fff4c2")
                    font.family: root.menuFont; font.pixelSize: 34
                    scale: lit ? 1.0 : 0.85
                    Behavior on scale { NumberAnimation { duration: 140; easing.type: Easing.OutBack } }
                }
            }
        }

        // ===== gear, in the shield (center 400,200) =====
        Rectangle {   // accent flash behind the digit on a gear change
            x: 343; y: 146; width: 114; height: 108; radius: 12
            color: root.accent; opacity: root.gearFlash * 0.55
            visible: opacity > 0.01
        }
        Rectangle {   // red "shift now" pulse inside the shield
            x: 343; y: 146; width: 114; height: 108; radius: 12
            color: "#ff2a2a"
            opacity: (root.overrev && root.blinkOn) ? 0.38 : 0
            Behavior on opacity { NumberAnimation { duration: 110 } }
            visible: opacity > 0.01
        }
        Rectangle {   // green "GO" flash when a launch moves off
            x: 343; y: 146; width: 114; height: 108; radius: 12
            color: root.lotusGreen; opacity: root.launchFlash * 0.7
            visible: opacity > 0.01
        }
        Item {
            x: root.gearSpeedSwap ? 320 : 334; y: root.gearSpeedSwap ? 262 : 138; width: root.gearSpeedSwap ? 160 : 132; height: root.gearSpeedSwap ? 62 : 124   // big slot under the shield when GEAR/SPEED SWAP is on
            opacity: root.intro
            clip: root.gearRoll < 1          // only while a roll is in flight (the pop must not be clipped)
            Text {   // outgoing digit
                visible: root.gearRoll < 1
                text: root.gearOld
                color: root.fg; opacity: 1 - root.gearRoll
                font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.gearSpeedSwap ? (root.dispOn ? 70 : 56) : (root.dispOn ? 134 : 104)
                anchors.centerIn: parent
                anchors.verticalCenterOffset: -1 - root.gearDir * root.gearRoll * (root.gearSpeedSwap ? 50 : 96)
            }
            Text {   // current digit
                text: root.gearLabel
                color: root.overrev ? (root.light ? "#a01010" : "#ffe9e9") : (root.raceAmt > 0.5 ? root.accentInk : root.fg)
                opacity: 0.25 + 0.75 * root.gearRoll
                font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.gearSpeedSwap ? (root.dispOn ? 70 : 56) : (root.dispOn ? 134 : 104)
                anchors.centerIn: parent
                anchors.verticalCenterOffset: -1 + root.gearDir * (1 - root.gearRoll) * (root.gearSpeedSwap ? 50 : 96)
                scale: root.gearScale * (1 + 0.10 * root.raceAmt)
            }
        }

        // ===== primary readout: big, under the shield. Default = SPEED; the
        //       RPM/SPEED SWAP setting puts RPM here instead. =====
        Text {
            id: bigNum
            readonly property bool isRpm: root.placementSwap
            text: root.engineOff ? (isRpm ? "––––" : "–––")
                                 : (isRpm ? String(Math.round(root.rpmShown / 10) * 10) : String(root.speedShown))
            color: root.engineOff ? root.bgS(0.325, 63)
                 : ((isRpm && root.overrev) ? (root.blinkOn ? "#ff4040" : "#ff8a8a") : root.fg)
            font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.gearSpeedSwap ? (isRpm ? (root.dispOn ? 54 : 40) : (root.dispOn ? 68 : 52)) : (root.dispOn ? 74 : 58)
            style: root.sunset ? Text.Outline : Text.Normal; styleColor: root.outlineCol     // keeps it readable over the sun
            anchors.horizontalCenter: parent.horizontalCenter
            y: root.gearSpeedSwap ? (195 - height / 2) : (root.dispOn ? 252 : 260); opacity: root.intro   // inside the shield when swapped
        }
        Text {
            readonly property bool launchMsg: root.launchFlash > 0.05 || root.launchArmed
            text: root.launchFlash > 0.05 ? "GO"
                : root.launchArmed ? (root.launchReady ? "READY" : (root.rpmShown < root.launchRpm ? "REV UP" : "TOO HIGH"))
                : (bigNum.isRpm ? "RPM" : (root.speedunits === 0 ? "KM/H" : "MPH"))
            color: launchMsg ? ((root.launchFlash > 0.05 || root.launchReady) ? root.greenInk : root.fg)
                             : (root.engineOff ? root.bgS(0.325, 63) : (root.sunset ? "#fff4c2" : root.accentInk))
            font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.gearSpeedSwap ? ((launchMsg ? 12 : 11) + (root.dispOn ? 2 : 0)) : ((launchMsg ? 17 : 14) + (root.dispOn ? 2 : 0))
            style: root.sunset ? Text.Outline : Text.Normal; styleColor: root.outlineCol
            font.letterSpacing: root.gearSpeedSwap ? 1 : 3
            anchors.horizontalCenter: parent.horizontalCenter
            y: root.gearSpeedSwap ? 239 : (root.dispOn ? 327 : 325); opacity: root.intro
        }
        Text {   // GEAR/SPEED SWAP: label under the gear, which now sits in the big slot
            visible: root.gearSpeedSwap
            text: "GEAR"
            color: root.engineOff ? root.bgS(0.325, 63) : (root.sunset ? "#fff4c2" : root.accentInk)
            font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: 14 + (root.dispOn ? 2 : 0)
            style: root.sunset ? Text.Outline : Text.Normal; styleColor: root.outlineCol
            font.letterSpacing: 3
            anchors.horizontalCenter: parent.horizontalCenter
            y: root.dispOn ? 327 : 325; opacity: root.intro
        }

        // ===== left wing: the secondary live readout (RPM by default) =====
        Text {
            visible: !root.tiresLeft
            text: bigNum.isRpm ? (root.speedunits === 0 ? "KM/H" : "MPH") : "RPM"
            color: root.engineOff ? root.bgS(0.325, 63) : ((!bigNum.isRpm && root.overrev) ? "#ff5555" : root.accentInk)
            font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.dispOn ? 16 : 12; font.letterSpacing: 2
            x: 248 - width / 2; y: 168; opacity: root.intro
        }
        Text {
            visible: !root.tiresLeft
            text: root.engineOff ? (bigNum.isRpm ? "–––" : "––––")
                                 : (bigNum.isRpm ? String(root.speedShown) : String(Math.round(root.rpmShown / 10) * 10))
            color: root.engineOff ? root.bgS(0.325, 63)
                 : ((!bigNum.isRpm && root.overrev) ? (root.blinkOn ? "#ff4040" : "#ff8a8a") : root.fg)
            font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.dispOn ? 44 : 34
            x: 248 - width / 2; y: root.dispOn ? 178 : 183; opacity: root.intro
        }
        // ===== right wing: selectable slot (RIGHT WING setting) =====
        Text {
            visible: root.rightWing < 6 && !root.tiresRight
            text: root.rightWing === 0 ? (root.speedunits === 0 ? "0-100 KM/H" : "0-60 MPH")
                : root.rightWing === 1 ? "FUEL"
                : root.rightWing === 2 ? (root.speedunits === 0 ? "MAX KM/H" : "MAX MPH")
                : root.rightWing === 3 ? "MAX RPM"
                : root.rightWing === 4 ? "SESSION" : "PEAK G"
            color: root.greenInk
            font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.dispOn ? 16 : 12; font.letterSpacing: 2
            x: 552 - width / 2; y: 168; opacity: root.intro
        }
        Text {
            id: maxVal
            visible: root.rightWing < 6 && !root.tiresRight
            property real shown: root.maxTarget
            Behavior on shown { enabled: root.fxBest; NumberAnimation { duration: 380; easing.type: Easing.OutCubic } }   // count up
            text: root.rightWing === 0 ? (root.accState === 2 ? root.accNow.toFixed(1)
                                          : (root.accLast > 0 ? root.accLast.toFixed(2) : "\u2013\u2013.\u2013"))
                : root.rightWing === 1 ? (Math.round(root.fuelLevel) + "%")
                : root.rightWing === 2 ? String(Math.round(shown))
                : root.rightWing === 3 ? String(Math.round(shown / 10) * 10)
                : root.rightWing === 4 ? root.fmtSession(root.sessionSec)
                : ("+" + root.peakGAcc.toFixed(1) + " \u2212" + root.peakGBrk.toFixed(1))
            color: root.bestFlash > 0.03 ? root.greenInk
                 : (root.rightWing === 0 && root.accState === 2) ? root.accentInk
                 : (root.rightWing === 1 && !root.selfTest && root.fuelLevel < root.fuelLow) ? "#ff5050" : root.fg2
            scale: 1 + 0.16 * root.bestFlash
            font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: (root.rightWing === 5 ? 25 : 34) + (root.dispOn ? 9 : 0)
            // fixed-width slot between the shield and the side box: anything too
            // wide shrinks to fit instead of running into the box
            x: 490; width: 116; horizontalAlignment: Text.AlignHCenter
            fontSizeMode: Text.HorizontalFit; minimumPixelSize: 12
            height: 44; verticalAlignment: Text.AlignVCenter
            y: 181; opacity: root.intro
        }

        // RIGHT WING = LOGO: shows assets/wing_logo.png (your own image; a PNG with a
        // transparent background works best). Scaled to fit a 136 x 86 box, aspect
        // kept. Loaded only when the option is selected.
        Image {
            id: wingLogo
            visible: root.rightWing === 6 && root.logoTint === 0 && !root.tiresRight
            source: root.rightWing === 6 ? root.wingLogoFile : ""
            // chosen file missing / unreadable: fall back to the default image (deferred
            // one tick, because changing the source from inside this handler would loop)
            onStatusChanged: if (status === Image.Error && root.wingLogoName !== "" && !root.wingLogoMissing) logoFallback.restart()
            Timer { id: logoFallback; interval: 0; repeat: false; onTriggered: root.wingLogoMissing = true }
            x: 472; y: 146; width: 136; height: 86      // full width between the gear shield and the side box
            fillMode: Image.PreserveAspectFit
            smooth: true; mipmap: true; antialiasing: true
            opacity: root.intro
        }
        ShaderEffect {   // tinted copy: the image's alpha filled with one color (core QtQuick, no GraphicalEffects)
            visible: root.rightWing === 6 && root.logoTint !== 0 && wingLogo.status === Image.Ready && !root.tiresRight
            width: wingLogo.paintedWidth; height: wingLogo.paintedHeight
            x: wingLogo.x + (wingLogo.width - width) / 2; y: wingLogo.y + (wingLogo.height - height) / 2
            opacity: root.intro
            property variant src: wingLogo
            property color tint: root.logoTint === 2 ? root.accent : root.fg
            fragmentShader: "
                varying highp vec2 qt_TexCoord0;
                uniform sampler2D src;
                uniform lowp vec4 tint;
                uniform lowp float qt_Opacity;
                void main() {
                    lowp float a = texture2D(src, qt_TexCoord0).a;
                    gl_FragColor = vec4(tint.rgb * a, a) * qt_Opacity;
                }"
        }

        // ===== TPMS tire view (takes the left or right wing slot; see TIRE MONITOR / TIRE POSITION) =====
        // Top-down car with four tires; pressure (large) and temperature beside each.
        // Tire fill follows temperature (blue cold / green in range / orange hot; see
        // TIRE COLD / TIRE HOT); last known = dimmed, not heard = grey outline,
        // alarm (low pressure / pressure drop) = flashing red, sensor battery low = amber rim.
        Item {
            id: tireView
            visible: root.tiresShown
            x: root.tireSide === 1 ? 192 : 472; y: 146; width: 136; height: 86; opacity: root.intro
            Rectangle {   // car body
                x: 56; y: 6; width: 24; height: 62; radius: 9
                color: "transparent"; border.width: 2; border.color: root.fgDim
            }
            Rectangle { x: 61; y: 22; width: 14; height: 2; color: root.fgDim }    // windshield
            Rectangle { x: 61; y: 52; width: 14; height: 2; color: root.fgDim }    // rear glass
            Repeater {
                model: 4
                Item {
                    id: tw
                    readonly property bool lhs:    index % 2 === 0
                    readonly property bool fAxle:  index < 2
                    readonly property real kpa:    root.tireSample ? root.tireSampleP[index] : (root.tpmsLive ? root.tireNum(tpms.pressures[index], -1) : -1)
                    readonly property real degC:   root.tireSample ? root.tireSampleT[index] : (root.tpmsLive ? root.tireNum(tpms.temperatures[index], 0) : 0)
                    readonly property int  stat:   root.tireSample ? 2 : (root.tpmsLive ? root.tireNum(tpms.statuses[index], 0) : 0)
                    readonly property int  alarm:  root.tireSample ? 0 : (root.tpmsLive ? root.tireNum(tpms.alarms[index], 0) : 0)
                    readonly property bool lowBat: !root.tireSample && root.tpmsLive && tpms.lowBatteries[index] === true
                    readonly property bool hasVal: kpa >= 0 && stat !== 0
                    readonly property bool lost:   stat === 3
                    width: 136; height: 86
                    Rectangle {   // the tire
                        x: tw.lhs ? 44 : 82; y: tw.fAxle ? 9 : 45; width: 10; height: 20; radius: 3
                        color: tw.alarm !== 0 ? (root.blinkOn ? "#ff3030" : "#7a1010")
                             : (!tw.hasVal || tw.lost) ? "transparent"
                             : root.tireTempColor(tw.degC)
                        opacity: (tw.stat === 1 && tw.alarm === 0) ? 0.45 : 1     // last known value: dimmed
                        border.width: (tw.lowBat || !tw.hasVal || tw.lost) ? 2 : 0
                        border.color: tw.lowBat ? "#ffb000" : "#808080"
                    }
                    Text {   // pressure
                        text: tw.hasVal ? root.tirePressText(tw.kpa) : "--"
                        color: tw.alarm !== 0 ? "#ff5050" : (tw.lost ? root.fgDim : root.fg)
                        font.family: root.ff; font.bold: true; font.pixelSize: 15
                        x: tw.lhs ? 0 : 95; width: 41; y: tw.fAxle ? 4 : 40; height: 18
                        horizontalAlignment: tw.lhs ? Text.AlignRight : Text.AlignLeft
                        verticalAlignment: Text.AlignVCenter
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: 9
                    }
                    Item {   // sensor battery low (reported by the CAN receiver only): small battery icon, outer edge of the temperature row
                        visible: tw.lowBat
                        x: tw.lhs ? 1 : 122; y: tw.fAxle ? 24 : 60; width: 13; height: 7
                        Rectangle { width: 11; height: 7; radius: 1; color: "transparent"; border.width: 1; border.color: "#ffb000" }
                        Rectangle { x: 11; y: 2; width: 2; height: 3; color: "#ffb000" }       // terminal
                        Rectangle { x: 2; y: 2; width: 2; height: 3; color: "#ff5050" }        // one bar left
                    }
                    Text {   // temperature
                        text: tw.hasVal ? root.tireTempText(tw.degC) : ""
                        color: tw.lost ? root.fgDim : root.fg2
                        font.family: root.ff; font.pixelSize: 11
                        x: tw.lhs ? 0 : 95; width: 41; y: tw.fAxle ? 21 : 57; height: 13
                        horizontalAlignment: tw.lhs ? Text.AlignRight : Text.AlignLeft
                        verticalAlignment: Text.AlignVCenter
                    }
                }
            }
            Text {   // units caption under the car
                text: (root.tireBar ? "BAR" : "PSI") + "  \u00B7  " + (root.tireTempUnits === 1 ? "\u00B0F" : "\u00B0C") + (root.tireSample ? "  \u00B7  SAMPLE" : "")
                color: root.tpmsWarn ? "#ff5050" : root.accentInk
                font.family: root.ff; font.bold: true; font.pixelSize: 9; font.letterSpacing: 1
                anchors.horizontalCenter: parent.horizontalCenter; y: 73
            }
        }

        // ===== four side gauges (chrome + content; slide in on power-up) =====
        Repeater {
            model: [
                { kind: "oilpress", bx: 12,  by: 184 },
                { kind: "oiltemp",  bx: 12,  by: 276 },
                { kind: "afr",      bx: 612, by: 184 },
                { kind: "coolant",  bx: 612, by: 276 }
            ]
            delegate: Item {
                id: cell
                width: 176; height: 84
                property bool   isRight: modelData.bx > 400
                x: modelData.bx + (isRight ? 1 : -1) * (1 - root.intro) * 110
                y: modelData.by
                opacity: root.intro * (1 - 0.30 * root.raceAmt)
                scale: 1 - 0.14 * root.raceAmt                       // RACE mode: shrink toward the screen edge
                transformOrigin: isRight ? Item.Right : Item.Left
                readonly property bool coldTag: modelData.kind === "oiltemp" && root.coldActive
                visible: root.selfTest || (root.gaugeShown(modelData.kind) && !root.peakOccupies(modelData.kind))
                property bool   warn:    !root.selfTest && root.gaugeWarn(modelData.kind)
                // engine-damage criticals flash (low oil pressure / coolant overtemp)
                property bool   critical: !root.selfTest
                                      && ((modelData.kind === "oilpress" && root.engRun && root.oilPressShown <= root.oilPressLow)
                                       || (modelData.kind === "coolant"  && root.watertemp >= root.coolantHigh))
                property real   frac:    root.selfTest ? (root.sweepFrac * (1 - root.settle) + root.gaugeFrac(modelData.kind) * root.settle) : root.gaugeFrac(modelData.kind)
                property string valStr:  root.gaugeVal(modelData.kind)
                property string unitStr: root.gaugeUnit(modelData.kind)

                Rectangle {   // panel
                    anchors.fill: parent; radius: 6
                    color: root.bgPanel
                    border.width: 2; border.color: cell.warn ? "#ff4a4a" : root.bgS(0.508, 29)
                }
                Rectangle {   // red wash that pulses while a critical is active
                    anchors.fill: parent; radius: 6; color: "#ff2a2a"
                    opacity: (cell.critical && root.blinkOn) ? 0.26 : 0
                    Behavior on opacity { NumberAnimation { duration: 260 } }
                    visible: opacity > 0.01
                }
                Rectangle {   // CITY MAP: card-style accent line along the top
                    visible: root.mapBg
                    x: 2; y: 2; width: parent.width - 4; height: 3
                    color: cell.warn ? "#ff4a4a" : root.accent
                }
                Rectangle {   // accent spine on the outer edge
                    visible: !root.mapBg
                    x: cell.isRight ? parent.width - 5 : 1; y: 12; width: 4; height: parent.height - 24
                    color: cell.warn ? "#ff4a4a" : root.accentInk
                }
                Text {   // label
                    text: root.gaugeLabel(modelData.kind) + (cell.coldTag ? "  COLD" : "")
                    color: cell.warn ? root.redSoft : (cell.coldTag ? (root.light ? "#1565c0" : "#5ab0ff") : root.accentInk)
                    font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.dispOn ? 17 : 13; font.letterSpacing: 1
                    x: cell.isRight ? (parent.width - 16 - width) : 16; y: 7
                }
                Text {   // value
                    id: gVal
                    text: cell.valStr
                    color: cell.warn ? "#ff5050" : root.fg
                    font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.dispOn ? 44 : 34
                    x: cell.isRight ? (gUnit.visible ? (gUnit.x - width - 6) : (parent.width - 16 - width)) : 16; y: root.dispOn ? 18 : 22
                }
                Text {   // unit
                    id: gUnit
                    visible: cell.unitStr !== ""
                    text: cell.unitStr; color: root.fgDim
                    font.family: root.menuFont; font.bold: true; font.pixelSize: 14
                    x: cell.isRight ? (parent.width - 16 - width) : (gVal.x + gVal.width + 8); y: 42
                }
                Rectangle { x: 16; y: 70; width: 144; height: 8; color: root.bgS(0.242, 15) }  // bar track
                Rectangle {   // bar fill (low..high): green in band, red out of band
                    x: 16; y: 70; height: 8
                    width: cell.frac > 0 ? Math.max(6, 144 * cell.frac) : 0
                    Behavior on width { enabled: !root.selfTest; SmoothedAnimation { velocity: 260 } }
                    color: cell.warn ? "#ff3b30" : root.lotusGreen
                }
                Repeater {   // notches at 25 / 50 / 75 %
                    model: 3
                    Rectangle { x: 16 + 36 * (index + 1) - 1; y: 70; width: 2; height: 8; color: root.bgS(0.117, 4) }
                }
            }
        }

        // ===== speed streaks: lines in the wings that lengthen with road speed =====
        Repeater {
            model: 8
            Rectangle {
                readonly property bool rhs:   index >= 4
                readonly property int  i:     index % 4
                readonly property real frac:  Math.max(0, Math.min(1, root.speed / 240))
                height: 2; antialiasing: true
                width: frac * 118 * (1 - i * 0.2)
                Behavior on width { SmoothedAnimation { velocity: 140 } }
                color: (i % 2) ? root.lotusGreen : root.accent
                opacity: (root.fxStreaks && width > 2) ? (0.22 + 0.5 * frac) * root.intro : 0
                visible: opacity > 0.01
                x: rhs ? 482 : 318 - width
                y: 262 + i * 19
                transformOrigin: rhs ? Item.Left : Item.Right
                rotation: rhs ? 16 : -16
            }
        }

        // ===== accel / brake bar: center-out, green right = accelerating, red left = braking =====
        Item {
            visible: root.fxAccel && !root.selfTest
            opacity: root.intro
            Rectangle { x: 300; y: 349; width: 200; height: 5; color: root.bgS(0.242, 15) }
            Rectangle {
                y: 349; height: 5
                width: Math.min(100, Math.abs(root.accelG) * 100)
                Behavior on width { SmoothedAnimation { velocity: 400 } }
                x: root.accelG >= 0 ? 400 : 400 - width
                color: root.accelG >= 0 ? root.lotusGreen : "#ff3b30"
            }
            Rectangle { x: 399; y: 346; width: 2; height: 11; color: root.fg2 }
        }

        // ===== critical warning banner (slides in from the left, holds, slides out) =====
        Item {
            x: root.bannerX; y: 268; width: 800; height: 62
            visible: bannerAnim.running
            Rectangle { anchors.fill: parent; color: "#e6c01010" }
            Rectangle { width: parent.width; height: 3; color: "#ffffff" }
            Rectangle { width: parent.width; height: 3; y: parent.height - 3; color: "#ffffff" }
            Text {
                anchors.centerIn: parent
                text: "\u26A0  " + root.bannerText + "  \u26A0"
                color: root.blinkOn ? "#ffffff" : "#ffd0d0"
                font.family: root.menuFont; font.bold: true; font.pixelSize: 32; font.letterSpacing: 3
            }
        }

        // ===== PEAK card (takes over a corner slot when SHOW PEAK GAUGE is on) =====
        Item {
            id: peakCard
            x: root.peakX; y: root.peakY; width: 176; height: 84
            visible: root.showPeak && !root.selfTest    // self-test runs the gauge sweep in this slot; PEAK takes over after
            Rectangle {
                anchors.fill: parent; radius: 6
                color: root.bgPanel; border.width: 2; border.color: root.bgS(0.508, 29)
            }
            Rectangle { visible: root.mapBg; x: 2; y: 2; width: parent.width - 4; height: 3; color: root.accent }
            Rectangle { x: root.peakX > 400 ? parent.width - 5 : 1; y: 12; width: 4; height: parent.height - 24; color: root.lotusGreen }
            Text {
                text: "PEAK"; color: root.accentInk
                font.family: root.dispFont; font.bold: root.dispBold; font.pixelSize: root.dispOn ? 17 : 13; font.letterSpacing: 1
                x: 16; y: 7
            }
            Column {                                 // one row per enabled peak metric; font auto-scales to fit
                x: 16; y: root.peakColY; width: 148; spacing: 1
                Repeater {
                    model: root.peakRows
                    delegate: Item {
                        width: 148; height: root.peakRowH
                        Text {
                            text: modelData.label; color: root.fgDim
                            font.family: root.menuFont; font.bold: true; font.pixelSize: root.peakFont
                            anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter
                            width: 60; fontSizeMode: Text.HorizontalFit; minimumPixelSize: 8
                        }
                        Text {
                            text: modelData.text; color: root.fg
                            font.family: root.menuFont; font.bold: true; font.pixelSize: root.peakFont
                            anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                            horizontalAlignment: Text.AlignRight; width: 84
                            fontSizeMode: Text.HorizontalFit; minimumPixelSize: 9
                        }
                    }
                }
            }
        }

        // ===== battery readout (bottom bar, left) =====
        Item {
            id: bat
            property bool  warn: root.batteryShown < root.batteryLow || root.batteryShown > root.batteryHigh
            property color col:  (!root.selfTest && warn) ? "#ff5050" : root.accentInk
            readonly property real realLvl: Math.max(0, Math.min(1, (root.batteryShown - root.batteryLow)
                                 / Math.max(0.1, root.batteryHigh - root.batteryLow)))
            property real  lvl:  root.selfTest ? (root.sweepFrac * (1 - root.settle) + realLvl * root.settle) : realLvl
            Rectangle { x: 18; y: 378; width: 30; height: 20; color: "transparent"
                        border.color: bat.col; border.width: 2 }           // body
            Rectangle { x: 48; y: 384; width: 3;  height: 8;  color: bat.col }   // nub
            Rectangle { x: 20; y: 380; width: 26 * bat.lvl; height: 16; color: bat.col }  // level
            Text {
                id: vText
                text: root.batteryShown.toFixed(1) + "V"
                color: (!root.selfTest && bat.warn) ? root.redSoft : root.fg
                font.family: root.dispFont; font.bold: root.dispBold; font.italic: true; font.pixelSize: root.dispOn ? 36 : 28
                x: 62; y: 387 - height / 2 - 3
            }
            Image {   // SERVICE wrench, right of the voltage. Hidden (not dimmed)
                      // unless the SERVICE bit (0x400000) is tripped.
                visible: root.selfTest || (root.inputs & 0x400000) !== 0
                source: "assets/service.png"
                height: 26
                width: implicitHeight > 0 ? 26 * implicitWidth / implicitHeight : 22
                fillMode: Image.PreserveAspectFit; smooth: true; antialiasing: true
                x: vText.x + vText.width + 16
                y: 388 - height / 2
            }
        }

        // ===== fuel bar (bottom bar, right): 12 segments =====
        Rectangle { x: 622; y: 378; width: 160; height: 20; color: root.bgS(0.192, 10) }   // track bg
        Repeater {
            model: 12
            delegate: Rectangle {
                x: 625 + index * 13; y: 381; width: 10; height: 14
                readonly property bool low: !root.selfTest && root.fuelLevel < root.fuelLow
                color: (index < Math.round(root.fuelBarFrac * 12))
                       ? (low ? "#ff4444" : root.lotusGreen)
                       : root.bgS(0.292, 18)
                opacity: (low && !root.blinkOn && index < Math.round(root.fuelBarFrac * 12)) ? 0.45 : 1   // low fuel pulses
                Behavior on opacity { NumberAnimation { duration: 260 } }
            }
        }

        // ===== odo / trip: lower-right normally; when the mode buttons are
        //       hidden, move up into the freed button space (right-aligned) =====
        Text {
            text: "ODO " + Math.floor(Math.floor(root.odoRaw * root.distFactor + 0.0001) / 10) + root.distUnit     // whole units completed (never rounded up)
            color: root.fg2; font.family: root.menuFont; font.bold: true; font.pixelSize: 13
            x: 782 - width; y: (root.showModeButtons ? 457 : 424) - height / 2 - 1
        }
        Text {
            text: "TRIP " + (Math.floor(root.tripRaw * root.distFactor + 0.0001) / 10).toFixed(1) + root.distUnit            // tenths, as RaceX
            color: root.fg2; font.family: root.menuFont; font.bold: true; font.pixelSize: 13
            x: 782 - width; y: (root.showModeButtons ? 471 : 438) - height / 2 - 1
        }
    }


    // ====================================================================
    //  TELLTALES — icon set (assets/*.png), lit from inputsdata bits
    // ====================================================================
    Timer { interval: 420; repeat: true; running: true
            onTriggered: root.blinkOn = !root.blinkOn }
    // Battery readout debounce: raw volts jitter ~0.02 V and flip the shown tenth
    // (14.1<->14.2) every frame, reading as flicker. Only move the displayed value
    // once the live reading has drifted clearly past it (0.08 V deadband), sampled
    // a few times a second.
    Timer {
        interval: 400; repeat: true; running: true
        onTriggered: {
            if (root.batteryShown === 0 || Math.abs(root.battery - root.batteryShown) >= 0.08)
                root.batteryShown = root.battery;
        }
    }

    Image {   // fuel pump icon: white (fuel.png) normally, red warning
              // (fuel_level_warning.png) once the level drops below FUEL LOW
        source: root.fuelLevel < root.fuelLow ? "assets/fuel_level_warning.png"
                                              : (root.light ? "assets/fuel_dark.png" : "assets/fuel.png")
        x: 590; y: 366 + 22 - height/2; height: 20
        fillMode: Image.PreserveAspectFit; smooth: true
        opacity: root.fuelLevel < root.fuelLow ? 1.0 : 0.85
    }

    Row {   // telltale row
        x: 28; y: 417; spacing: 12
        Repeater {
            model: [
                { src: "high_beam",            bit: 0x10 },
                { src: "sidelight",            bit: 0x800 },     // sidelights (green)
                { src: "rear_fog",             bit: 0x08 },      // rear fog (amber)
                { src: "brake_warning",        bit: 0x8000100 },   // brake | handbrake
                { src: "oil_pressure_warning", bit: 0x200 },
                { src: "battery_warning",      bit: 0x02 },
                { src: "seatbelt_warning",     bit: 0x400 },
                { src: "abs_warning",          bit: 0x20000 },
                { src: "tc_warning",           bit: 0x10000 },    // traction control (amber)
                { src: "mil_warning",          bit: 0x40000 },
                { src: "airbag_warning",       bit: 0x8000 },
                { src: "door_open",            bit: 0x4000 }
            ]
            Item {
                id: ttCell
                height: 26
                width: ttImg.width
                readonly property bool isTc:  modelData.src === "tc_warning"
                readonly property bool tcOff: (root.inputs & 0x10000000) !== 0   // TC OFF bit
                Image {
                    id: ttImg
                    source: "assets/" + modelData.src + ".png"
                    height: 26
                    // Size to the glyph's true width (capped at 40) so the Row
                    // gives every icon the same 12px gap.
                    width: Math.min(40, implicitHeight > 0 ? 26 * implicitWidth / implicitHeight : 36)
                    fillMode: Image.PreserveAspectFit
                    smooth: true; antialiasing: true
                    // lit when its bit is set; the TC symbol also lights when TC
                    // is switched OFF, so the OFF tag sits on a lit icon
                    opacity: (root.selfTest || (root.inputs & modelData.bit) || (ttCell.isTc && ttCell.tcOff)) ? 1.0 : 0.22
                    Behavior on opacity { NumberAnimation { duration: 160 } }
                }
                Rectangle {   // dark backing so "OFF" reads over the amber symbol
                    visible: ttCell.isTc && ttCell.tcOff
                    anchors.centerIn: ttImg
                    width: offTxt.implicitWidth + 4; height: offTxt.implicitHeight + 1; radius: 2
                    color: "#000000"; opacity: 0.6
                }
                Text {   // small "OFF" across the traction icon when TC is disabled
                    id: offTxt
                    visible: ttCell.isTc && ttCell.tcOff
                    anchors.centerIn: ttImg
                    text: "OFF"; color: "#ffffff"
                    font.family: root.menuFont; font.bold: true; font.pixelSize: 9
                }
            }
        }
    }

    // ECU ASCII status line (CAN canasciidata), lower-left below the telltales.
    // This is a cycling status line: the ECU rotates DISTINCT messages through it
    // (FAULT, TPMS, LTC, SLIP%, ...) and also flashes misaligned fragments
    // ("AULT FAULT"), lone partials ("LT", single letters) and empty pulses.
    // Pipeline: (1) canAsciiStr collapses each value's own repetition/partials;
    // (2) a 120 ms settle accepts a value only after it holds steady that long, so
    // single-frame blips never reach the screen while a message the ECU rests on
    // shows. Each settled message REPLACES the previous (no accumulation). An empty
    // value arms a 3 s timer; 3 s of continuous quiet blanks the line.
    // (3) Nuisance pattern: "TPMS" followed by a (repeating) "FAULT" is ONE occurrence
    // -- the FAULT keeps re-showing until the next TPMS. Occurrences are tallied
    // cumulatively (repeats or other text in between do NOT reset the count). After
    // canAsciiSuppressAfter occurrences this power cycle, the whole TPMS fault latches
    // off: the "TPMS" and the FAULTs that belong to it (the repeating "FAULT FAULT")
    // stop showing for the session. A FAULT that is NOT in a TPMS-fault context (no
    // preceding TPMS, or after other text such as "OIL FAULT" / "LTC") still shows.
    // Latch lives in memory only -> a power cycle restores it.
    Text {
        id: canAsciiText
        property string pending: root.canAsciiStr    // latest collapsed value
        property int canAsciiPairs: 0                 // TPMS->FAULT occurrences this power cycle (cumulative)
        property bool canAsciiAwaitFault: false       // last settled message was TPMS (next FAULT counts once)
        property bool canAsciiInFault: false          // inside a TPMS-fault context (its FAULTs repeat)
        property bool canAsciiHushed: false           // TPMS fault latched off for the session
        readonly property int canAsciiSuppressAfter: 5  // hush after this many TPMS->FAULT occurrences (0 = never)
        readonly property int canAsciiDwellMs: 900      // min ms a committed message holds before a non-higher-severity one may replace it
        onPendingChanged: canAsciiSettle.restart()    // debounce: ignore sub-120 ms blips
        visible: text.length > 0
        text: ""
        x: 28; y: 451
        width: 580; elide: Text.ElideRight
        color: root.light ? "#9a5f00" : "#ffcf6b"                              // amber ECU message
        font.family: root.menuFont; font.bold: true; font.pixelSize: 16
        Timer {
            id: canAsciiSettle
            interval: 120; repeat: false
            onTriggered: {
                var c = canAsciiText.pending;
                if (!c) {
                    canAsciiClearTimer.restart();             // empty -> arm blank
                } else {
                    var show = c;
                    if (c === "TPMS") {
                        if (canAsciiText.canAsciiSuppressAfter > 0
                            && canAsciiText.canAsciiPairs >= canAsciiText.canAsciiSuppressAfter)
                            canAsciiText.canAsciiHushed = true;          // enough occurrences -> latch off
                        canAsciiText.canAsciiAwaitFault = true;          // a FAULT may follow
                        canAsciiText.canAsciiInFault = true;             // entering the TPMS-fault context
                        if (canAsciiText.canAsciiHushed) show = "";
                    } else if (c === "FAULT") {
                        if (canAsciiText.canAsciiAwaitFault) {           // first FAULT after a TPMS = one occurrence
                            canAsciiText.canAsciiAwaitFault = false;
                            if (!canAsciiText.canAsciiHushed) canAsciiText.canAsciiPairs += 1;
                        }
                        if (canAsciiText.canAsciiHushed && canAsciiText.canAsciiInFault) show = "";   // hush repeating TPMS-fault FAULT
                        // a FAULT outside a TPMS-fault context keeps showing
                    } else {
                        canAsciiText.canAsciiAwaitFault = false;
                        canAsciiText.canAsciiInFault = false;            // other text ends the TPMS-fault context
                    }
                    // If the new value is just a space-stripped rotation of what is
                    // already on screen (host re-sent a no-separator repeat that the
                    // collapse reordered, e.g. "7% Slip" -> "Slip7%"), keep the version
                    // already shown rather than swapping to the reordered one.
                    if (show && canAsciiText.text && show !== canAsciiText.text
                        && root.canAsciiSameRotation(show, canAsciiText.text)) show = canAsciiText.text;
                    // Min on-screen dwell + severity hold (one gate). A fault-class
                    // message (sev 2) interrupts at once -- whether it replaces info
                    // or another fault -- so the TPMS/FAULT path is unchanged. Anything
                    // else (info) waits until the showing message has had its dwell, so
                    // a fast ECU rotation stays readable. Severity is only info=1 /
                    // fault=2 here, so "interrupt" reduces to "candidate is a fault".
                    // canAsciiDwell fires at dwell-end and re-runs this settle.
                    if (show && canAsciiText.text && show !== canAsciiText.text
                        && root.canAsciiSeverity(show) !== 2 && canAsciiDwell.running)
                        return;                              // hold current message through its dwell
                    canAsciiClearTimer.stop();
                    if (show !== canAsciiText.text) {
                        canAsciiText.text = show;
                        if (show) canAsciiDwell.restart(); else canAsciiDwell.stop();
                    }
                }
            }
        }
        Timer {
            id: canAsciiClearTimer
            interval: 3000; repeat: false
            onTriggered: { canAsciiText.text = ""; canAsciiText.canAsciiAwaitFault = false; canAsciiText.canAsciiInFault = false; }   // quiet ends the context
        }
        Timer {                                          // minimum on-screen dwell for a committed message
            id: canAsciiDwell
            interval: canAsciiText.canAsciiDwellMs; repeat: false
            onTriggered: canAsciiSettle.restart()        // re-evaluate the latest pending now the dwell elapsed
        }
    }

    Rectangle {   // RACE MODE button
        x: 636; y: 414; width: 72; height: 32; radius: 5
        visible: root.showModeButtons
        color: root.tRace ? "#2a1414" : root.bgS(0.2, 8)
        border.color: root.tRace ? "#ff5555" : root.bgS(0.508, 29); border.width: 1
        Column {
            anchors.centerIn: parent; spacing: 0
            Text { text: "RACE"; anchors.horizontalCenter: parent.horizontalCenter
                   color: root.tRace ? "#ff6666" : root.fgDim; font.family: root.menuFont; font.bold: true; font.pixelSize: 13 }
            Text { text: "MODE"; anchors.horizontalCenter: parent.horizontalCenter
                   color: root.tRace ? "#ff6666" : root.fgDim; font.family: root.menuFont; font.pixelSize: 8 }
        }
    }

    Rectangle {   // SPORT MODE button (inputsdata 0x1000000)
        x: 714; y: 414; width: 72; height: 32; radius: 5
        visible: root.showModeButtons
        color: root.tSport ? "#2a2608" : root.bgS(0.2, 8)
        border.color: root.tSport ? root.accent : root.bgS(0.508, 29); border.width: 1
        Column {
            anchors.centerIn: parent; spacing: 0
            Text { text: "SPORT"; anchors.horizontalCenter: parent.horizontalCenter
                   color: root.tSport ? root.accent : root.fgDim; font.family: root.menuFont; font.bold: true; font.pixelSize: 13 }
            Text { text: "MODE"; anchors.horizontalCenter: parent.horizontalCenter
                   color: root.tSport ? root.accent : root.fgDim; font.family: root.menuFont; font.pixelSize: 8 }
        }
    }

    Image {   // left indicator (mirrors the flasher relay)
        source: "assets/left_indicator.png"
        x: 36; y: 18; height: 50; fillMode: Image.PreserveAspectFit
        smooth: true
        visible: root.tLeftActive
    }
    Image {   // right indicator
        source: "assets/right_indicator.png"
        x: 718; y: 18; height: 50; fillMode: Image.PreserveAspectFit
        smooth: true
        visible: root.tRightActive
    }
    // ---- screen-edge shift strobe (FX: EDGE SHIFT FLASH): accent bars down both
    //      edges that flash at the shift point — readable in peripheral vision
    Repeater {
        model: [ { x: 0, w: 12, o: 1.0 }, { x: 12, w: 14, o: 0.35 }, { x: 788, w: 12, o: 1.0 }, { x: 774, w: 14, o: 0.35 } ]
        Rectangle {
            x: modelData.x; y: 0; width: modelData.w; height: 366
            // SUNSET: alternating red / blue (left and right swap each blink)
            color: root.sunset ? (((modelData.x < 400) === root.blinkOn) ? "#ff2d55" : "#2f6bff") : root.accent
            opacity: (root.fxEdge && root.overrev && (root.blinkOn || root.sunset)) ? modelData.o : 0
            Behavior on opacity { NumberAnimation { duration: 70 } }
            visible: opacity > 0.01
        }
    }
    // ---- settings focus outline (drawn inside the dash so it shrinks with it; the
    //      border is thick because the dash is shown at 43.5 % in the settings frame)
    Rectangle {
        visible: root.focusRect !== null
        x: root.focusRect ? root.focusRect[0] : 0;     y: root.focusRect ? root.focusRect[1] : 0
        width: root.focusRect ? root.focusRect[2] : 0; height: root.focusRect ? root.focusRect[3] : 0
        color: "transparent"; radius: 10
        border.width: 6; border.color: root.fg
        opacity: root.focusPulse
    }
    }   // end dashShift
        // ---- NIGHTLIGHT dimmer: inside dashView so the live preview shows it,
        //      but outside dashShift so V-SHIFT does not move it (full coverage)
        Rectangle {
            anchors.fill: parent
            color: "#000000"
            opacity: root.nightlight / 100 * 0.7
            visible: root.nightlight > 0
        }
    }   // ---- end dashView (live-preview source) --------------------------

    // =======================================================================
    //  SETTINGS — config file, D-pad, and the scrolling menu (single file)
    // =======================================================================
    // Settings are one JSON file (as in the AgeSolo dash). Its folder is resolved at
    // startup (resolveCfgDir): v4 firmware used /opt/Garw_IC7/..., v5+ /opt/IC7/....
    // An older hethelrace_config.txt (key=value lines) in the same folder is
    // imported once and then left alone.
    property string cfgDir: "/opt/IC7/screen_configs/"
    readonly property var cfgDirs: [ "/opt/Garw_IC7/screen_configs/", "/opt/IC7/screen_configs/" ]
    FileIO {
        id: cfg
        source: root.cfgDir + "hethelrace_config.json"
        onError: console.log("HethelRace FileIO: " + msg)
    }
    FileIO {
        id: cfgOld
        source: root.cfgDir + "hethelrace_config.txt"
        onError: console.log("HethelRace FileIO (old config): " + msg)
    }

    // Every persisted setting, by property name (the JSON key is the same name).
    readonly property var cfgKeys: [
        "rpmredline", "rpmmax", "rpmDamp",
        "shiftG1", "shiftG2", "shiftG3", "shiftG4", "shiftG5", "shiftG6",
        "barColors", "greenFrom", "yellowFrom", "redFrom",
        "theme", "neonFont", "menuGrid", "red", "green", "blue", "bgRed", "bgGreen", "bgBlue", "nightlight", "vShift",
        "speedunits", "distunits", "placementSwap", "gearSpeedSwap", "rightWing", "wingLogoName", "logoTint",
        "hideTachNums", "hideShiftLights", "showModeButtons",
        "coolantHigh", "coolantLow", "tempunits", "fuelHigh", "fuelLow", "fuelDamp",
        "oilTempHigh", "oilTempLow", "oilTempUnits", "oilPressHigh", "oilPressLow", "oilPressUnits",
        "batteryHigh", "batteryLow", "afrHigh", "afrLow", "afrSource", "tpmsMode", "tireSide", "tirePressUnits", "tireTempUnits", "tireColorMode", "tireTempCold", "tireTempHot",
        "showPeakGauge", "peakGaugePosition", "peakShowRpm", "peakShowSpeed", "peakShowAfr",
        "peakShowOilTemp", "peakShowOilPress", "peakShowCoolant",
        "fxSeq", "fxEdge", "fxRoll", "fxBloom", "fxLimiter", "fxLaunch", "launchRpm",
        "fxAccel", "fxStreaks", "fxBest", "fxRace", "fxBanner", "fxCold", "fxShutdown"
    ]

    // IC7 FileIO READ CONTRACT (verified on hardware): the reader returns ONE line
    // per open, and only the FIRST readopenfile() after each open works; the index
    // selects the line. So re-open before every single line.
    function readLines(f, maxLines) {
        var out = [];
        for (var i = 0; i < maxLines; i++) {
            var ln = "";
            try { f.openforreading(); ln = f.readopenfile(i); f.close(); }
            catch (e) { console.log("HethelRace: read line " + i + " failed (" + e + ")"); }
            if (ln === "" || ln === undefined || ln === null) break;
            out.push(String(ln));
        }
        return out;
    }
    // Pick the folder that exists on this unit: one that already holds a config
    // (new or old) wins; otherwise the first that accepts a write.
    function resolveCfgDir() {
        var i;
        for (i = 0; i < root.cfgDirs.length; i++) {
            root.cfgDir = root.cfgDirs[i];
            if (readLines(cfg, 1).length > 0 || readLines(cfgOld, 1).length > 0) return;
        }
        for (i = 0; i < root.cfgDirs.length; i++) {
            root.cfgDir = root.cfgDirs[i];
            saveConfig();                                    // seed defaults
            if (readLines(cfg, 1).length > 0) return;        // write stuck -> folder exists
        }
        root.cfgDir = root.cfgDirs[root.cfgDirs.length - 1]; // fallback
    }
    function applyCfg(k, v) {
        if (root.cfgKeys.indexOf(k) === -1 || v === undefined || v === null || v === "") return;
        if (typeof root[k] === "string") { root[k] = String(v); return; }
        if (typeof root[k] === "boolean") root[k] = (v === true || v === 1 || v === "1" || v === "true");
        else { var n = Number(v); if (!isNaN(n)) root[k] = n; }
    }
    function sanitizeCfg() {       // keep hand-edited values inside what the dash can show
        root.fuelDamp = clamp(root.fuelDamp, 0, 20); root.distunits = clamp(root.distunits, 0, 2);
        root.theme = clamp(root.theme, 0, 3); root.rightWing = clamp(root.rightWing, 0, 7);
        root.tpmsMode = clamp(root.tpmsMode, 0, 2); root.tireSide = clamp(root.tireSide, 0, 1); root.tirePressUnits = clamp(root.tirePressUnits, 0, 2); root.tireTempUnits = clamp(root.tireTempUnits, 0, 1); root.tireColorMode = clamp(root.tireColorMode, 0, 1);
        root.tireTempCold = clamp(root.tireTempCold, -20, 150); root.tireTempHot = clamp(root.tireTempHot, root.tireTempCold, 200);
        root.logoTint = clamp(root.logoTint, 0, 2); root.barColors = clamp(root.barColors, 0, 2);
        root.bgRed = clamp(root.bgRed, 0, 255); root.bgGreen = clamp(root.bgGreen, 0, 255); root.bgBlue = clamp(root.bgBlue, 0, 255);
        root.red = clamp(root.red, 0, 255); root.green = clamp(root.green, 0, 255); root.blue = clamp(root.blue, 0, 255);
    }
    // returns "json", "legacy" (old .txt imported), "none" (nothing found) or
    // "error" (JSON present but invalid: defaults kept, file NOT overwritten)
    function loadConfig() {
        var i, lines = readLines(cfg, 400);
        if (lines.length > 0) {
            try {
                var obj = JSON.parse(lines.join("\n"));
                for (i = 0; i < root.cfgKeys.length; i++)
                    if (obj.hasOwnProperty(root.cfgKeys[i])) applyCfg(root.cfgKeys[i], obj[root.cfgKeys[i]]);
                if (!obj.hasOwnProperty("barColors") && obj.hasOwnProperty("barColours")) applyCfg("barColors", obj.barColours);   // key was renamed
                sanitizeCfg();
                return "json";
            } catch (e) {
                console.log("HethelRace: config JSON invalid, keeping defaults and not overwriting (" + e + ")");
                return "error";
            }
        }
        var old = readLines(cfgOld, 200);                    // one-time import of key=value lines
        if (old.length > 0) {
            for (i = 0; i < old.length; i++) {
                var eq = old[i].indexOf("=");
                if (eq > 0) {
                    var ok = old[i].substring(0, eq).trim();
                    applyCfg(ok === "barColours" ? "barColors" : ok, old[i].substring(eq + 1).trim());   // key was renamed
                }
            }
            sanitizeCfg();
            return "legacy";
        }
        return "none";
    }
    function saveConfig() {
        try {
            var obj = {};
            for (var i = 0; i < root.cfgKeys.length; i++) {
                var v = root[root.cfgKeys[i]];
                obj[root.cfgKeys[i]] = (typeof v === "number") ? Math.round(v * 100) / 100 : v;   // no 0.1+0.2 noise
            }
            cfg.open(); cfg.writetoopenfile(JSON.stringify(obj, null, 2) + "\n"); cfg.close();   // single write
        } catch (e) { console.log("HethelRace: could not write config (" + e + ")"); }
    }
    // First run: if no config is found, write the current defaults so the file
    // exists (FileIO does not create it on a read).
    Component.onCompleted: {
        // Tell the host firmware that warnings are handled locally, so it does
        // NOT draw its own warning-light bar over the dash. Hardware-only flag
        // (the property is absent in the desktop sim), so the write is guarded.
        if (root.d) { try { root.d.DISABLE_WARNING_OVERLAY = "YES_WARNINGS_HANDLED_LOCALLY"; } catch (e) {} }
        resolveCfgDir();         // pick /opt/Garw_IC7 vs /opt/IC7 (whichever exists on this unit)
        var how = loadConfig();
        if (how === "none" || how === "legacy") saveConfig();   // write the JSON (never over an invalid one)
        fuelDisplay = fuelNow();   // start the damped bar at the live level (no boot sweep)
        fuelFiltered = fuelDisplay;   // seed the trimmed-mean filter
        oilPressShown = oilpress;   // start oil pressure at live (boot self-test owns the boot sweep)
        bootSweep.start();    // power-on self-test sweep
        introAnim.start();    // gauges slide / fade in alongside it
        gearLast = gearLabel; maxPrev = maxTarget; shiftGear = gearpos;
    }

    // ---- D-pad (inputsdata bits via root.inputs; udp_packetdata fallback) --
    function udp()    { return (root.d && root.d.udp_packetdata !== undefined) ? root.d.udp_packetdata : 0; }
    function dUp()    { return ((root.inputs & 0x20) !== 0)       || ((udp() & 0x01) !== 0); }
    function dDown()  { return ((root.inputs & 0x2000) !== 0)     || ((udp() & 0x02) !== 0); }
    function dLeft()  { return ((root.inputs & 0x20000000) !== 0) || ((udp() & 0x04) !== 0); }
    function dRight() { return ((root.inputs & 0x40000000) !== 0) || ((udp() & 0x08) !== 0); }

    // ---- menu model --------------------------------------------------------
    property bool menuOpen: false
    property int  settingsRev: 0      // bumped on every value change -> menu value text re-reads
    property bool pUp: false
    property bool pDown: false
    property bool pLeft: false
    property bool pRight: false

    // The menu's groups and rows: {k: key, label: text}. A row's value, limits,
    // help and visibility come from valueText / applyKey / helpText / rowHidden.
    readonly property var menuGroups: [
        { name: "Engine", rows: [
            { k: "shift",  label: "Shift rpm" },      { k: "limit",  label: "Rpm limit" },
            { k: "rdamp",  label: "Rpm damping" },    { k: "bcol",   label: "Bar colors" },
            { k: "gfrom",  label: "Green from" },     { k: "yfrom",  label: "Yellow from" },
            { k: "rfrom",  label: "Red from" } ] },
        { name: "Shift by gear", rows: [
            { k: "sg1", label: "1st gear" }, { k: "sg2", label: "2nd gear" }, { k: "sg3", label: "3rd gear" },
            { k: "sg4", label: "4th gear" }, { k: "sg5", label: "5th gear" }, { k: "sg6", label: "6th gear" } ] },
        { name: "Display", rows: [
            { k: "theme",  label: "Theme" },          { k: "nfont",  label: "Neon font" },
            { k: "red",    label: "Accent red" },     { k: "green",  label: "Accent green" },
            { k: "blue",   label: "Accent blue" },    { k: "bgr",    label: "Bg red" },
            { k: "bgg",    label: "Bg green" },       { k: "bgb",    label: "Bg blue" },
            { k: "night",  label: "Nightlight" },     { k: "vshift", label: "V-shift" },
            { k: "mgrid",  label: "Menu grid" } ] },
        { name: "Layout", rows: [
            { k: "speed",  label: "Speed unit" },     { k: "dist",   label: "Dist unit" },
            { k: "swap",   label: "Rpm/speed swap" },
            { k: "gswap",  label: "Gear/speed swap" }, { k: "rwing",  label: "Right wing" },
            { k: "lfile",  label: "Logo file" },
            { k: "ltint",  label: "Logo tint" },      { k: "htn",    label: "Hide tach nums" },
            { k: "hsl",    label: "Hide shift lights" }, { k: "mbtn", label: "Mode buttons" } ] },
        { name: "Coolant & fuel", rows: [
            { k: "cun",    label: "Coolant unit" },   { k: "chi",    label: "Coolant high" },
            { k: "clo",    label: "Coolant low" },    { k: "fhi",    label: "Fuel high" },
            { k: "flo",    label: "Fuel low" },       { k: "fdmp",   label: "Fuel damp" } ] },
        { name: "Oil", rows: [
            { k: "otun",   label: "Temp unit" },      { k: "othi",   label: "Temp high" },
            { k: "otlo",   label: "Temp low" },       { k: "opun",   label: "Press unit" },
            { k: "ophi",   label: "Press high" },     { k: "oplo",   label: "Press low" } ] },
        { name: "Bat, AFR, tires", rows: [
            { k: "bhi",    label: "Battery high" },   { k: "blo",    label: "Battery low" },
            { k: "asrc",   label: "AFR source" },     { k: "ahi",    label: "AFR high" },
            { k: "alo",    label: "AFR low" },
            { k: "tpm",    label: "Tire monitor" },   { k: "tps",    label: "Tire position" },
            { k: "tpu",    label: "Tire press unit" },
            { k: "ttu",    label: "Tire temp unit" }, { k: "tcm",    label: "Tire colors" },
            { k: "tclo",   label: "Tire cold below" },
            { k: "tchi",   label: "Tire hot above" } ] },
        { name: "Peak card", rows: [
            { k: "pkon",   label: "Show" },           { k: "pkpos",  label: "Position" },
            { k: "pkrpm",  label: "Rpm" },            { k: "pkspd",  label: "Speed" },
            { k: "pkafr",  label: "AFR" },            { k: "pkotm",  label: "Oil temp" },
            { k: "pkopr",  label: "Oil press" },      { k: "pkcol",  label: "Coolant" },
            { k: "pkrst",  label: "Reset peaks" } ] },
        { name: "FX shift", rows: [
            { k: "fxSeq",     label: "Seq shift lights" }, { k: "fxEdge",    label: "Edge flash" },
            { k: "fxRoll",    label: "Gear roll" },        { k: "fxBloom",   label: "Redline bloom" },
            { k: "fxLimiter", label: "Limiter stutter" },  { k: "fxLaunch",  label: "Launch mode" },
            { k: "lrpm",      label: "Launch rpm" } ] },
        { name: "FX drive", rows: [
            { k: "fxAccel",   label: "Accel/brake bar" },  { k: "fxStreaks", label: "Speed streaks" },
            { k: "fxBest",    label: "New-best flash" },   { k: "fxRace",    label: "Race takeover" },
            { k: "fxBanner",  label: "Warning banner" },   { k: "fxCold",    label: "Cold rev limit" },
            { k: "fxShutdown", label: "Shutdown sweep" } ] },
        { name: "Save & Exit", action: true, glyph: "\u25CB", rows: [] }
    ]
    // the PEAK: * picker rows appear only while SHOW PEAK GAUGE is on
    readonly property var peakItemKeys: ["pkrpm","pkspd","pkafr","pkotm","pkopr","pkcol","pkrst"]
    // a PEAK: * picker row is collapsed and skipped while SHOW PEAK GAUGE is off,
    // without changing the model identity (which would reset the selector to top)
    // the GREEN/YELLOW/RED FROM rows appear only while REV BAR COLORS is ZONES
    readonly property var zoneItemKeys: ["gfrom","yfrom","rfrom"]
    function rowHidden(k) { return (!showPeakGauge && peakItemKeys.indexOf(k) !== -1)
                                || (barColors !== 1 && zoneItemKeys.indexOf(k) !== -1)
                                || (!fxLaunch && k === "lrpm")
                                || (rightWing !== 6 && (k === "ltint" || k === "lfile"))
                                || (tpmsMode === 0 && (k === "tps" || k === "tpu" || k === "ttu" || k === "tcm" || k === "tclo" || k === "tchi"))
                                || (tireColorMode === 0 && (k === "tclo" || k === "tchi"))
                                || (!sunset && k === "nfont"); }
    function isFx(k) { return k.indexOf("fx") === 0; }
    function isSg(k) { return k.length === 3 && k.indexOf("sg") === 0; }       // per-gear shift rows sg1..sg6
    readonly property var fxHelp: ({
        fxSeq:      "12 LEDs fill from both ends to the center from 82% of SHIFT RPM, then flash. Off = the three rings.",
        fxEdge:     "Accent bars down both screen edges strobe at SHIFT RPM.",
        fxRoll:     "Gear digit rolls up on an upshift, down on a downshift. Off = pop.",
        fxBloom:    "The glow behind the bar widens and strengthens in the red zone.",
        fxLimiter:  "The last lit segments flicker when the revs reach RPM LIMIT.",
        fxLaunch:   "Stationary with revs over 2000: a target band on the bar, READY in the band, GO when you move.",
        fxAccel:    "Bar under the big readout: green right = accelerating, red left = braking (from road speed).",
        fxStreaks:  "Lines in the wings that lengthen with road speed.",
        fxBest:     "RIGHT WING max speed / max RPM count up and flash green on a new best; so does a best 0-60 time.",
        fxRace:     "RACE input on: the side gauges shrink back, the gear and rev bar grow.",
        fxBanner:   "Low oil pressure / coolant overtemp slide a red banner across the center for 3 s.",
        fxCold:     "Until the oil reaches OIL TEMP LOW, a blue band marks a reduced rev ceiling that rises as it warms.",
        fxShutdown: "When the engine stops, the gauges slide out and back in."
    })
    // toggles + exit aren't hold-to-ramp; everything else is.
    readonly property var noRamp: ["tpm", "tps", "tpu", "ttu", "tcm", "gswap", "lfile", "mgrid", "nfont", "ltint", "theme", "bcol", "rwing", "speed", "dist", "cun", "otun", "opun", "asrc", "swap", "pkon", "pkpos", "pkrpm", "pkspd", "pkafr", "pkotm", "pkopr", "pkcol", "pkrst", "htn", "hsl", "mbtn", "exit"]
    function isRampable(k) { return noRamp.indexOf(k) === -1 && !isFx(k); }
    function helpText(k) {
        if (isFx(k)) return fxHelp[k];
        if (isSg(k)) return "Shift point for this gear. MAIN = use Shift rpm (Engine). When set, the shift lights and shift flash follow it in this gear and a marker shows it on the rev bar. Go below 2000 to return to MAIN.";
        switch (k) {
        case "bgr": case "bgg": case "bgb": return "Background tint (0-255): backdrop, panels and borders. Default 0/120/74 = Lotus green; 0/0/0 = carbon gray. Not used by the SUNSET / CITY MAP themes.";
        case "theme": return "DARK: light text on a dark background. LIGHT: dark text on near-white. SUNSET: neon dusk with palms. CITY MAP: night street map with card panels. Both use star shift lights, a red/blue shift strobe and fixed colors.";
        case "mgrid": return "Moving tile grid behind this settings screen. OFF = plain background (lighter on the graphics chip).";
        case "nfont": return "Use the Pricedown display font for the gear, numbers and labels in the SUNSET / CITY MAP themes. OFF = the standard font.";
        case "gswap": return "Swap the gear and the big readout: the speed (or RPM) goes large inside the shield and the gear moves underneath it.";
        case "lfile": return "Which image LOGO shows. DEFAULT = assets/wing_logo.png. Any PNG named wing_logo_NAME.png in the assets folder is listed here as NAME."
                             + (logoLister.status === Loader.Error ? " (This unit cannot list files, so only DEFAULT is offered.)" : "");
        case "ltint": return "Recolor the logo: OFF = as supplied, THEME = text color (white on DARK, black on LIGHT), ACCENT = accent color. For single-color logos.";
        case "lrpm": return "Center of the launch target band (\u00B1300 rpm).";
        case "rwing": return ((root.tpmsLive && root.tpmsMode === 1 && root.tireSide === 0) ? "The tire view is using this slot (Tire position = RIGHT WING); press Up / Down to move the tires to the LEFT WING and get this readout back. " : "") + "Readout right of the gear: 0-100 km/h (0-60 mph) timer, fuel %, max speed, max RPM, session timer, peak g, a logo image (assets/wing_logo.png), or off.";
        case "shift": return "RPM where the redline / shift lights begin.";
        case "limit": return "Full-scale RPM at the top of the tach sweep.";
        case "rdamp": return "Needle smoothing (1 = sharp \u2192 10 = smooth).";
        case "bcol": return "ZONES: green, yellow, then red at the rpm set below. BLEND: green fading to the accent, red at SHIFT RPM. ACCENT: accent color, red at SHIFT RPM.";
        case "gfrom": return "The bar is green from this rpm; below it, the accent color. 0 = green from the start.";
        case "yfrom": return "The bar turns yellow from this rpm. Set it equal to RED FROM to leave yellow out.";
        case "rfrom": return "The bar turns red from this rpm to the end of the scale.";
        case "red": case "green": case "blue": return "Accent color (0-255). Default 255/224/0 = Lotus yellow. Not used by the SUNSET / CITY MAP themes.";
        case "speed": return "Units for the speed readout. The odometer and trip follow it while Dist unit is AUTO.";
        case "dist": return "Units for ODO / TRIP: KM, MI, or AUTO to follow Speed unit.";
        case "chi": return "Coolant warns above this temperature.";
        case "clo": return "Coolant shown cold below this temperature.";
        case "cun": return "Coolant temperature units.";
        case "fhi": return "Fuel sender reading for a full tank.";
        case "flo": return "Low-fuel warning below this.";
        case "fdmp": return "Smooths fuel slosh. 0 = raw, 6 = about 5 s of readings, 20 = about 16 s. Higher is steadier in long corners but slower to show a refuel or a real low level.";
        case "othi": return "Oil-temperature warning above this.";
        case "otlo": return "Oil shown cold below this temperature.";
        case "otun": return "Oil-temperature units (or OFF).";
        case "ophi": return "Oil-pressure warning above this.";
        case "oplo": return "Low oil-pressure warning below this.";
        case "opun": return "Oil-pressure units (or OFF).";
        case "bhi": return "Battery warning above this voltage.";
        case "blo": return "Battery warning below this voltage.";
        case "ahi": return "AFR warning above this (lean).";
        case "alo": return "AFR warning below this (rich).";
        case "asrc": return "AFR readout: AFR, Lambda, or OFF.";
        case "tpm":  return "Tire pressure / temperature (needs IC7 firmware 6.03+ with TPMS set up on the unit). ON: the tire view takes the wing chosen in Tire position. ALERT ONLY: it appears only while there is a tire warning. " + (root.tpmsApi ? (root.tpmsLive ? "TPMS detected." : "TPMS source is OFF on the unit.") : "This firmware has no TPMS: nothing changes on the dash.");
        case "tps":  return "Where the TPMS tire view goes. LEFT WING: replaces the small RPM / speed readout left of the gear (the Right wing choice in Layout stays as set). RIGHT WING: replaces the Right wing readout.";
        case "tpu":  return "Tire pressure in PSI or BAR. AUTO follows the unit's own TPMS units setting.";
        case "ttu":  return "Tire temperature in \u00B0C or \u00B0F.";
        case "tcm":  return "Tire icon color. ACCENT: the accent R/G/B from Display. TEMP: blue when cold, green in range, orange when hot (set the two temperatures below).";
        case "tclo": return "Tire icons turn blue below this temperature (cold tires).";
        case "tchi": return "Tire icons turn orange above this temperature (overheating). Between the two they are green.";
        case "night": return "Night-time dimming level.";
        case "swap": return "Put RPM (instead of SPEED) in the big readout under the gear.";
        case "htn": return "Hide the small numbers under the rev bar.";
        case "hsl": return "Hide the three shift lights above the rev bar.";
        case "mbtn": return "Show the RACE / SPORT mode buttons.";
        case "pkon": return "Show the PEAK (session-high) card.";
        case "pkpos": return "Which corner the PEAK card sits in.";
        case "pkrpm": case "pkspd": case "pkafr": case "pkotm": case "pkopr": case "pkcol":
            return "Include this reading on the PEAK card.";
        case "pkrst": return "Clear the stored session peaks.";
        case "vshift": return "Move the whole dash up / down for your seating height.";
        case "exit": return "Save all settings and close the menu.";
        }
        return "";
    }

    function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

    // dir = +1 (Up) / -1 (Down). Steps / clamps are chosen per setting.
    function applyKey(k, dir) {
        if (isFx(k)) { root[k] = !root[k]; root.settingsRev += 1; return; }
        if (isSg(k)) {      // MAIN (0) -> starts from Shift rpm; stepping below 2000 returns to MAIN
            var sp = "shiftG" + k.charAt(2), sv = root[sp];
            sv = (sv <= 0) ? root.rpmredline : sv + dir * 100;
            root[sp] = (sv < 2000) ? 0 : Math.min(sv, root.rpmmax);
            root.settingsRev += 1; return;
        }
        switch (k) {
        case "lrpm":   root.launchRpm    = clamp(root.launchRpm + dir * 100, 2300, root.rpmmax - 300); break;
        case "rwing":  // tire view sitting on the right wing: the first press hands the slot back
                       // (tires move to the left wing) instead of changing a readout nobody can see
                       if (root.tpmsLive && root.tpmsMode === 1 && root.tireSide === 0) root.tireSide = 1;
                       else root.rightWing = ((root.rightWing + dir) % 8 + 8) % 8;
                       break;
        case "theme":  root.theme        = ((root.theme + dir) % 4 + 4) % 4; break;
        case "nfont":  root.neonFont     = !root.neonFont; break;
        case "mgrid":  root.menuGrid     = !root.menuGrid; break;
        case "gswap":  root.gearSpeedSwap = !root.gearSpeedSwap; break;
        case "lfile":  { var ll = [""].concat(root.wingLogos), li = ll.indexOf(root.wingLogoName);
                         root.wingLogoName = ll[((li < 0 ? 0 : li) + dir + ll.length) % ll.length]; } break;
        case "ltint":  root.logoTint     = ((root.logoTint + dir) % 3 + 3) % 3; break;
        case "bgr":    root.bgRed        = clamp(root.bgRed   + dir * 5, 0, 255); break;
        case "bgg":    root.bgGreen      = clamp(root.bgGreen + dir * 5, 0, 255); break;
        case "bgb":    root.bgBlue       = clamp(root.bgBlue  + dir * 5, 0, 255); break;
        case "shift":  root.rpmredline   = clamp(root.rpmredline + dir * 100, 2000, root.rpmmax - 100); break;
        case "limit":  root.rpmmax       = clamp(root.rpmmax     + dir * 100, 4000, 12000); break;
        case "rdamp":  root.rpmDamp      = clamp(root.rpmDamp    + dir,        1,    10);    break;
        case "bcol":   root.barColors   = ((root.barColors + dir) % 3 + 3) % 3; break;
        // zone starts stay ordered: green <= yellow <= red <= RPM LIMIT
        case "gfrom":  root.greenFrom    = clamp(root.greenFrom  + dir * 100, 0, Math.min(root.yellowFrom, root.rpmmax)); break;
        case "yfrom":  root.yellowFrom   = clamp(root.yellowFrom + dir * 100, root.greenFrom, Math.min(root.redFrom, root.rpmmax)); break;
        case "rfrom":  root.redFrom      = clamp(root.redFrom    + dir * 100, root.yellowFrom, root.rpmmax); break;
        case "red":    root.red          = clamp(root.red        + dir * 5,    0,    255);   break;
        case "green":  root.green        = clamp(root.green      + dir * 5,    0,    255);   break;
        case "blue":   root.blue         = clamp(root.blue       + dir * 5,    0,    255);   break;
        case "speed":  root.speedunits   = (root.speedunits === 0) ? 1 : 0;   break;
        case "dist":   root.distunits    = ((root.distunits + dir) % 3 + 3) % 3;   break;
        case "chi":    root.coolantHigh  = clamp(root.coolantHigh + dir * (root.tempunits === 1 ? 5/9 : 1), 60, 150);  break;
        case "clo":    root.coolantLow   = clamp(root.coolantLow  + dir * (root.tempunits === 1 ? 5/9 : 1), 0,  140);  break;
        case "cun":    root.tempunits    = ((root.tempunits + dir) % 3 + 3) % 3;    break;
        case "fhi":    root.fuelHigh     = clamp(root.fuelHigh + dir, 0, 100); break;
        case "flo":    root.fuelLow      = clamp(root.fuelLow  + dir, 0, 100); break;
        case "fdmp":   root.fuelDamp     = clamp(root.fuelDamp + dir, 0, 20);   break;
        case "othi":   root.oilTempHigh  = clamp(root.oilTempHigh + dir * (root.oilTempUnits === 1 ? 5/9 : 1), 0, 250); break;
        case "otlo":   root.oilTempLow   = clamp(root.oilTempLow  + dir * (root.oilTempUnits === 1 ? 5/9 : 1), 0, 250); break;
        case "otun":   root.oilTempUnits = ((root.oilTempUnits + dir) % 3 + 3) % 3; break;
        case "pkon":   root.showPeakGauge = !root.showPeakGauge; break;
        case "pkpos":  root.peakGaugePosition = ((root.peakGaugePosition - 1 + dir) % 4 + 4) % 4 + 1; break;
        case "pkrpm":  root.peakShowRpm      = !root.peakShowRpm;      break;
        case "pkspd":  root.peakShowSpeed    = !root.peakShowSpeed;    break;
        case "pkafr":  root.peakShowAfr      = !root.peakShowAfr;      break;
        case "pkotm":  root.peakShowOilTemp  = !root.peakShowOilTemp;  break;
        case "pkopr":  root.peakShowOilPress = !root.peakShowOilPress; break;
        case "pkcol":  root.peakShowCoolant  = !root.peakShowCoolant;  break;
        case "pkrst":  if (dir > 0) root.resetPeaks(); break;
        case "ophi":   root.oilPressHigh = clamp(root.oilPressHigh + dir * (root.oilPressUnits === 1 ? 1.45038 : 1), 0, 200); break;
        case "oplo":   root.oilPressLow  = clamp(root.oilPressLow  + dir * (root.oilPressUnits === 1 ? 1.45038 : 1), 0, 200); break;
        case "opun":   root.oilPressUnits= ((root.oilPressUnits + dir) % 3 + 3) % 3; break;
        case "bhi":    root.batteryHigh  = clamp(root.batteryHigh + dir * 0.1, 0, 20); break;
        case "blo":    root.batteryLow   = clamp(root.batteryLow  + dir * 0.1, 0, 20); break;
        case "ahi":    root.afrHigh      = clamp(root.afrHigh + dir * (root.afrSource === 0 ? 0.1/14.7 : 0.01), 0.5, 1.5); break;
        case "alo":    root.afrLow       = clamp(root.afrLow  + dir * (root.afrSource === 0 ? 0.1/14.7 : 0.01), 0.5, 1.5); break;
        case "asrc":   root.afrSource    = ((root.afrSource + dir) % 3 + 3) % 3; break;
        case "tpm":    root.tpmsMode       = ((root.tpmsMode + dir) % 3 + 3) % 3; break;
        case "tps":    root.tireSide       = root.tireSide === 0 ? 1 : 0; break;
        case "tpu":    root.tirePressUnits = ((root.tirePressUnits + dir) % 3 + 3) % 3; break;
        case "ttu":    root.tireTempUnits  = root.tireTempUnits === 0 ? 1 : 0; break;
        case "tcm":    root.tireColorMode  = root.tireColorMode === 0 ? 1 : 0; break;
        case "tclo":   root.tireTempCold   = clamp(root.tireTempCold + dir * (root.tireTempUnits === 1 ? 5/9 : 1), -20, root.tireTempHot); break;
        case "tchi":   root.tireTempHot    = clamp(root.tireTempHot  + dir * (root.tireTempUnits === 1 ? 5/9 : 1), root.tireTempCold, 200); break;
        case "night":  root.nightlight   = clamp(root.nightlight + dir * 5, 0, 100); break;
        case "swap":   root.placementSwap = !root.placementSwap; break;
        case "htn":    root.hideTachNums  = !root.hideTachNums;  break;
        case "hsl":    root.hideShiftLights = !root.hideShiftLights; break;
        case "mbtn":   root.showModeButtons = !root.showModeButtons; break;
        case "vshift": root.vShift = clamp(root.vShift + dir * 2, -40, 40); break;
        }
        root.settingsRev += 1;          // tells the menu to re-read the value text
    }

    // value shown on the right of each row
    function valueText(k) {
        if (isFx(k)) return root[k] ? "ON" : "OFF";
        if (isSg(k)) { var gv = root["shiftG" + k.charAt(2)]; return gv > 0 ? String(gv) : "MAIN"; }
        switch (k) {
        case "lrpm":   return String(root.launchRpm);
        case "theme":  return root.theme === 1 ? "LIGHT" : (root.theme === 2 ? "SUNSET" : (root.theme === 3 ? "CITY MAP" : "DARK"));
        case "nfont":  return root.neonFont ? "ON" : "OFF";
        case "mgrid":  return root.menuGrid ? "ON" : "OFF";
        case "gswap":  return root.gearSpeedSwap ? "TRUE" : "FALSE";
        case "lfile":  return root.wingLogoName === "" ? "DEFAULT"
                            : (root.wingLogoName.length > 14 ? root.wingLogoName.substring(0, 13) + "\u2026" : root.wingLogoName);
        case "ltint":  return root.logoTint === 1 ? "THEME" : root.logoTint === 2 ? "ACCENT" : "OFF";
        case "bgr":    return String(root.bgRed);
        case "bgg":    return String(root.bgGreen);
        case "bgb":    return String(root.bgBlue);
        case "rwing":  return (root.tpmsLive && root.tpmsMode === 1 && root.tireSide === 0) ? "TIRES (TPMS)"
                            : (root.rightWing === 0 && root.speedunits === 0) ? "0-100 TIMER" : root.rightWingNames[root.rightWing];
        case "shift":  return String(root.rpmredline);
        case "limit":  return String(root.rpmmax);
        case "rdamp":  return String(root.rpmDamp);
        case "bcol":   return root.barColors === 1 ? "ZONES" : root.barColors === 2 ? "BLEND" : "ACCENT";
        case "gfrom":  return String(root.greenFrom);
        case "yfrom":  return String(root.yellowFrom);
        case "rfrom":  return String(root.redFrom);
        case "red":    return String(root.red);
        case "green":  return String(root.green);
        case "blue":   return String(root.blue);
        case "speed":  return root.speedunits === 0 ? "KM/H" : "MPH";
        case "dist":   return root.distunits === 0 ? "KM" : (root.distunits === 1 ? "MI" : (root.distEff === 1 ? "AUTO (MI)" : "AUTO (KM)"));
        case "chi":    return (root.tempunits === 1 ? Math.round(root.coolantHigh * 9/5 + 32) : Math.round(root.coolantHigh)) + "\u00B0";
        case "clo":    return (root.tempunits === 1 ? Math.round(root.coolantLow  * 9/5 + 32) : Math.round(root.coolantLow))  + "\u00B0";
        case "cun":    return root.tempunits === 0 ? "\u00B0C" : root.tempunits === 1 ? "\u00B0F" : "OFF";
        case "fhi":    return root.fuelHigh + "%";
        case "flo":    return root.fuelLow  + "%";
        case "fdmp":   return String(root.fuelDamp);
        case "othi":   return (root.oilTempUnits === 1 ? Math.round(root.oilTempHigh * 9/5 + 32) : Math.round(root.oilTempHigh)) + "\u00B0";
        case "otlo":   return (root.oilTempUnits === 1 ? Math.round(root.oilTempLow  * 9/5 + 32) : Math.round(root.oilTempLow))  + "\u00B0";
        case "otun":   return root.oilTempUnits === 0 ? "\u00B0C" : root.oilTempUnits === 1 ? "\u00B0F" : "OFF";
        case "pkon":   return root.showPeakGauge ? "TRUE" : "FALSE";
        case "pkpos":  return root.peakGaugePosition === 1 ? "1 TL" : root.peakGaugePosition === 2 ? "2 TR" : root.peakGaugePosition === 3 ? "3 BL" : "4 BR";
        case "pkrpm":  return root.peakShowRpm      ? "TRUE" : "FALSE";
        case "pkspd":  return root.peakShowSpeed    ? "TRUE" : "FALSE";
        case "pkafr":  return root.peakShowAfr      ? "TRUE" : "FALSE";
        case "pkotm":  return root.peakShowOilTemp  ? "TRUE" : "FALSE";
        case "pkopr":  return root.peakShowOilPress ? "TRUE" : "FALSE";
        case "pkcol":  return root.peakShowCoolant  ? "TRUE" : "FALSE";
        case "pkrst":  return "PUSH \u25B2";
        case "ophi":   return root.oilPressUnits === 1 ? (root.oilPressHigh / 14.5038).toFixed(1) : String(Math.round(root.oilPressHigh));
        case "oplo":   return root.oilPressUnits === 1 ? (root.oilPressLow  / 14.5038).toFixed(1) : String(Math.round(root.oilPressLow));
        case "opun":   return root.oilPressUnits === 0 ? "PSI" : root.oilPressUnits === 1 ? "BAR" : "OFF";
        case "bhi":    return root.batteryHigh.toFixed(1) + "V";
        case "blo":    return root.batteryLow.toFixed(1) + "V";
        case "ahi":    return root.afrSource === 0 ? (root.afrHigh * 14.7).toFixed(1) : root.afrHigh.toFixed(2) + "\u03BB";
        case "alo":    return root.afrSource === 0 ? (root.afrLow  * 14.7).toFixed(1) : root.afrLow.toFixed(2)  + "\u03BB";
        case "asrc":   return root.afrSource === 0 ? "AFR" : root.afrSource === 1 ? "LAMBDA" : "OFF";
        case "tpm":    return root.tpmsMode === 0 ? "OFF" : root.tpmsMode === 1 ? "ON" : "ALERT ONLY";
        case "tps":    return root.tireSide === 0 ? "RIGHT WING" : "LEFT WING";
        case "tpu":    return root.tirePressUnits === 0 ? "PSI" : root.tirePressUnits === 1 ? "BAR" : "AUTO";
        case "ttu":    return root.tireTempUnits === 0 ? "\u00B0C" : "\u00B0F";
        case "tcm":    return root.tireColorMode === 0 ? "ACCENT" : "TEMP";
        case "tclo":   return root.tireTempText(root.tireTempCold);
        case "tchi":   return root.tireTempText(root.tireTempHot);
        case "night":  return root.nightlight === 0 ? "OFF" : String(root.nightlight);
        case "swap":   return root.placementSwap ? "TRUE" : "FALSE";
        case "htn":    return root.hideTachNums  ? "TRUE" : "FALSE";
        case "hsl":    return root.hideShiftLights ? "TRUE" : "FALSE";
        case "mbtn":   return root.showModeButtons ? "TRUE" : "FALSE";
        case "vshift": return (root.vShift > 0 ? "+" : "") + root.vShift + " px";
        case "exit":   return "SAVE";
        }
        return "";
    }

    function openMenu()  { menuOpen = true;  try { if (root.d) root.d.settings_on_offdata = 1; } catch (e) {} }
    function closeMenu() { menuOpen = false; try { if (root.d) root.d.settings_on_offdata = 0; } catch (e) {} }

    // ---- input handling (edge detection; polled as well as signal-driven) ---
    //  Menu closed: Up opens it. Menu open: Left / Right move, Up / Down act
    //  (open a group, change a value; numeric values repeat while held).
    function evalEdges() {
        var u = dUp(), dn = dDown(), l = dLeft(), r = dRight();
        if (!menuOpen) {
            if (u && !pUp) openMenu();
        } else {
            if (l && !pLeft)  menu.move(-1);
            if (r && !pRight) menu.move(1);
            if (u && !pUp)    menu.press(1);
            if (dn && !pDown) menu.press(-1);
            if ((!u && pUp) || (!dn && pDown)) menu.release();
        }
        pUp = u; pDown = dn; pLeft = l; pRight = r;
        // mirror the flasher/bulb state (poll-driven; works without change signals)
        root.tLeftActive  = ((root.inputs & 0x40) !== 0);
        root.tRightActive = ((root.inputs & 0x80) !== 0);
    }
    Connections {
        target: root.d
        ignoreUnknownSignals: true
        function onInputsdataChanged()     { root.evalEdges(); }
        function onUdp_packetdataChanged() { root.evalEdges(); }
    }
    // Some backends update inputsdata without emitting a change signal, so the
    // Connections above may never fire on the hardware. Poll as a fallback —
    // evalEdges() is edge-triggered (via pUp/pDown/...), so this is harmless.
    Timer {
        interval: 30; running: true; repeat: true
        onTriggered: root.evalEdges()
    }

    // ---- settings focus (as in AgeSolo): a pulsing outline around the part of the
    //      dash the selected menu row edits. [x, y, w, h] in dash coordinates, or
    //      null for rows that affect the whole screen (theme, colors, V-shift, edge flash ...).
    readonly property var focusRect: {
        var k = menuOpen ? menu.focusKey : "";
        if (k === "") return null;
        var bar = [26, 42, 748, 140], oilP = [8, 180, 184, 92], oilT = [8, 272, 184, 92];
        var afrB = [608, 180, 184, 92], cool = [608, 272, 184, 92], rw = [468, 142, 142, 92];
        switch (k) {
        case "shift": case "limit": case "rdamp": case "bcol": case "gfrom": case "yfrom": case "rfrom":
        case "htn": case "fxBloom": case "fxLimiter": case "fxCold": case "fxLaunch": case "lrpm": return bar;
        case "hsl": case "fxSeq":                 return [222, 2, 356, 44];
        case "sg1": case "sg2": case "sg3": case "sg4": case "sg5": case "sg6": return bar;
        // (no outline for fxEdge: it would sit on top of the edge bars the demo is showing)
        case "fxRoll":                            return gearSpeedSwap ? [312, 256, 176, 74] : [328, 132, 144, 136];
        case "gswap":                             return [296, 132, 208, 216];      // the shield and the slot under it
        // the speed readout: big under the gear, or on the left wing when RPM/SPEED SWAP is on
        case "speed":                             return placementSwap ? [190, 160, 144, 72] : (gearSpeedSwap ? [328, 132, 144, 136] : [296, 258, 208, 90]);
        case "swap":                              return [190, 134, 316, 216];      // both readouts it swaps
        case "dist":                              return showModeButtons ? [636, 446, 156, 32] : [636, 412, 156, 34];
        case "rwing": case "lfile": case "ltint": case "fxBest": return rw;
        case "tpm": case "tps": case "tpu": case "ttu": case "tcm": case "tclo": case "tchi":
                                                  return tireSide === 1 ? [rw[0] - 280, rw[1], rw[2], rw[3]] : rw;
        case "mbtn":                              return [630, 409, 162, 42];
        case "chi": case "clo": case "cun":       return cool;
        case "fhi": case "flo": case "fdmp":      return [582, 370, 208, 36];
        case "othi": case "otlo": case "otun":    return oilT;
        case "ophi": case "oplo": case "opun":    return oilP;
        case "bhi": case "blo":                   return [10, 370, 196, 36];
        case "ahi": case "alo": case "asrc":      return afrB;
        case "pkon": case "pkpos": case "pkrpm": case "pkspd": case "pkafr": case "pkotm": case "pkopr": case "pkcol": case "pkrst":
                                                  return [peakX - 4, peakY - 4, 184, 92];
        case "fxAccel":                           return [292, 340, 216, 22];
        case "fxStreaks":                         return [194, 246, 412, 100];
        case "fxBanner":                          return [2, 262, 796, 74];
        }
        return null;
    }
    property real focusPulse: 1
    SequentialAnimation {
        running: root.focusRect !== null
        loops: Animation.Infinite
        onRunningChanged: if (!running) root.focusPulse = 1
        NumberAnimation { target: root; property: "focusPulse"; to: 0.25; duration: 500; easing.type: Easing.InOutSine }
        NumberAnimation { target: root; property: "focusPulse"; to: 1;    duration: 500; easing.type: Easing.InOutSine }
    }

    // ---- FX demo -------------------------------------------------------------
    //  The effects are event-driven, so parked in the settings menu most of them
    //  would never play. While an FX row that is ON is selected, the live frame is
    //  fed SIMULATED inputs that trigger that one effect on a loop ("DEMO" shows
    //  above the frame). The simulated values replace rpm / speed / gear (and oil
    //  temp / pressure, RACE input) only while this is active; session peaks, the
    //  0-60 timer, peak g and the session timer ignore them.
    readonly property string demoKey: {
        var rev = settingsRev;                               // re-check after a toggle
        if (!menuOpen) return "";
        var k = menu.focusKey;
        if (k === "lrpm") return fxLaunch ? "fxLaunch" : "";
        if (isSg(k)) return k;
        return (k !== "" && isFx(k) && root[k]) ? k : "";
    }
    readonly property bool demoOn: demoKey !== ""
    // entering / leaving a demo jumps the speed: drop the accel history so the jump
    // is never read as a real acceleration (keeps PEAK G clean)
    onDemoOnChanged: { spdBuf = []; accelG = 0; }
    property real demoT: 0             // seconds since this demo started (wall clock, so it never runs slow)
    property real demoPrev: 0
    property real demoStart: 0
    property real demoRpm: 0
    property real demoSpeed: 0
    property int  demoGear: 3
    property real demoOilT: 90
    property bool demoRace: false
    onDemoKeyChanged: { demoT = 0; demoPrev = -1; demoStart = Date.now(); demoRace = false; if (demoOn) demoStep(); }
    function demoTri(t, period) { var p = (t % period) / period; return p < 0.5 ? p * 2 : 2 - p * 2; }   // 0..1..0
    function demoStep() {
        var t = demoT, k = demoKey, c, r = 3000, sp = 100, g = 3;
        if (isSg(k)) {                                       // that gear, revs climbing to its shift point
            g = parseInt(k.charAt(2)); c = t % 4.0;
            var sgv = shiftFor(g);
            r = c < 2.2 ? sgv * (0.55 + 0.45 * c / 2.2) : (c < 3.4 ? sgv + 250 : sgv * 0.55); sp = 40 + g * 25;
        } else if (k === "fxSeq" || k === "fxEdge" || k === "fxBloom") {
            c = t % 4.0;                                     // climb to the shift point, hold past it, drop
            r = c < 2.2 ? shiftNow * (0.55 + 0.45 * c / 2.2) : (c < 3.4 ? shiftNow + 250 : shiftNow * 0.55);
            if (k === "fxBloom") r = c < 2.2 ? revRedStart - 1500 + 1900 * c / 2.2 : (c < 3.4 ? revRedStart + 400 : revRedStart - 1500);
            sp = 130;
        } else if (k === "fxLimiter") {
            c = t % 4.0; r = c < 1.8 ? rpmmax * (0.6 + 0.4 * c / 1.8) : (c < 3.3 ? rpmmax : rpmmax * 0.6); sp = 150;
        } else if (k === "fxRoll") {
            g = [1, 2, 3, 4, 3, 2][Math.floor(t / 0.9) % 6]; r = 4200; sp = 30 + g * 22;
        } else if (k === "fxLaunch") {
            c = t % 5.0;                                     // rev up into the band, hold, go
            r = c < 1.6 ? 2100 + (launchRpm - 2100) * c / 1.6 : launchRpm;
            sp = c < 3.6 ? 0 : 25; g = 1;
        } else if (k === "fxAccel") {
            sp = 60 + 90 * demoTri(t, 5.0); r = 3000 + 2500 * demoTri(t, 5.0);
        } else if (k === "fxStreaks") {
            sp = 240 * demoTri(t, 6.0); r = 2500 + 3500 * demoTri(t, 6.0); g = 4;
        } else if (k === "fxBest") {
            r = 4500; sp = 120;
            if (Math.floor(t / 2.2) !== Math.floor(demoPrev / 2.2)) bestAnim.restart();
        } else if (k === "fxRace") {
            r = 4500; sp = 120; demoRace = (t % 3.2) > 1.0;
        } else if (k === "fxBanner") {
            r = 3500; sp = 90;
            if (Math.floor(t / 4.4) !== Math.floor(demoPrev / 4.4)) {
                bannerText = (Math.floor(t / 4.4) % 2) ? "COOLANT OVERTEMP" : "LOW OIL PRESSURE"; bannerAnim.restart();
            }
        } else if (k === "fxCold") {
            r = 2500; sp = 60; demoOilT = oilTempLow - 55 + 60 * ((t % 6.0) / 6.0);    // oil warming -> ceiling rises
        } else if (k === "fxShutdown") {
            c = t % 5.0; r = c < 1.5 ? 3000 : 0; sp = 0; g = 0;      // run, then stop -> sweep out and back
        }
        demoRpm = Math.max(0, Math.min(rpmmax, r)); demoSpeed = sp; demoGear = g;
    }
    Timer { interval: 50; repeat: true; running: root.demoOn; onTriggered: { root.demoPrev = root.demoT; root.demoT = (Date.now() - root.demoStart) / 1000; root.demoStep(); } }

    // ---- settings screen -----------------------------------------------------
    //  The two-level menu (SettingsMenu.qml, from the AgeSolo dash) slides in on
    //  the left while the LIVE dash shrinks into the frame on the right (see
    //  dashView.menuAmt), so every change is seen on the real thing. The help
    //  line for the selected row sits under the frame.
    SettingsMenu {
        id: menu
        z: 5
        target: root
        open: root.menuOpen
        schema: root.menuGroups
        labelFont: root.menuFont
        valueFont: root.menuFont
        cText:   root.fg
        cBox:    root.bgS(0.292, 18)
        cPanel:  root.bgS(0.117, 4)
        cPinned: root.bgS(0.525, 44)
        cAccent: root.accentInk
        onExitRequested: { root.saveConfig(); root.closeMenu(); }
    }
    Item {
        z: 4
        opacity: dashView.menuAmt
        visible: opacity > 0.01
        Text {
            x: 446; y: 66; text: root.demoOn ? "DEMO" : "LIVE"; color: root.demoOn ? root.accentInk : root.fgDim
            font.pixelSize: 12; font.bold: true; font.letterSpacing: 2; font.family: root.menuFont
        }
        Rectangle {      // frame around the shrunken dash
            x: 444; y: 84; width: 352; height: 213
            color: "transparent"; border.width: 2; border.color: root.accentInk
        }
        Rectangle {      // backing so the help stays readable over the moving grid
            visible: root.menuGrid
            x: 440; y: 303; width: 356; height: helpLine.height + 14
            color: root.bgS(0.117, 4); opacity: 0.90
            border.width: 1; border.color: root.bgS(0.292, 18)
        }
        Text {           // help for the selected row (or how to navigate)
            id: helpLine
            x: 446; y: 310; width: 346; wrapMode: Text.WordWrap
            text: menu.focusKey !== "" ? root.helpText(menu.focusKey)
                : (menu.level === 0 ? "Pick a group with Left / Right, then Up or Down to open it. Save & Exit stores the settings."
                                    : "Up or Down returns to the groups.")
            color: root.fg2; font.pixelSize: 15; font.family: root.menuFont
        }
    }

    // ---- rev-lag debug readout (OFF by default). Flip showRawRpm to true to
    //      compare the raw rpm (from rpmtest) against the smoothed value on the
    //      needle while tuning a dash: if "raw" tracks the rev but "disp" trails,
    //      the lag is the spring (tune RPM DAMPING); if "raw" itself trails, the
    //      lag is upstream in the rpmdata feed. Sits below the cowl line (y:54).
    Rectangle {
        visible: root.showRawRpm
        x: 4; y: 54; width: dbgText.implicitWidth + 8; height: dbgText.implicitHeight + 4
        color: "#000000"; opacity: 0.55; radius: 4
    }
    Text {
        id: dbgText
        visible: root.showRawRpm
        x: 8; y: 56
        color: "#ffd23a"
        font.pixelSize: 14; font.bold: true
        font.family: uiFontR.status === FontLoader.Ready ? uiFontR.name : "sans-serif"
        text: "raw " + Math.round(root.rpm)
              + "   disp " + Math.round(root.rpmDisplay)
              + "   \u0394 " + Math.round(root.rpm - root.rpmDisplay)
    }

    // ---- raw-sensor readout (OFF by default). Flip showRawSensors to true to
    //      see the RAW values the host sends, to check unit/scale assumptions
    //      (e.g. is oilpressuredata really PSI?). Stacks under the rev-lag line.
    Rectangle {
        visible: root.showRawSensors
        x: 4; y: 76; width: rawSensText.implicitWidth + 8; height: rawSensText.implicitHeight + 4
        color: "#000000"; opacity: 0.55; radius: 4
    }
    Text {
        id: rawSensText
        visible: root.showRawSensors
        x: 8; y: 78
        color: "#7ee787"
        font.pixelSize: 13; font.bold: true
        font.family: uiFontR.status === FontLoader.Ready ? uiFontR.name : "sans-serif"
        text: "oilP=" + (root.d ? root.d.oilpressuredata : "?")
              + "  oilT=" + (root.d ? root.d.oiltempdata : "?")
              + "  cool=" + (root.d ? root.d.watertempdata : "?")
              + "  o2=" + (root.d ? root.d.o2data : "?")
              + "  spd=" + (root.d ? root.d.speeddata : "?")
    }
}
