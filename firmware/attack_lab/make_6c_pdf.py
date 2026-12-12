"""Build PIXHAWK6C_BENCH_CHECKLIST.pdf from the 6C bench checklist content."""
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle)

OUT = r"C:\Users\princ\Downloads\SPIDERS_OFFLINE\SPIDERS.Mk1-main\firmware\attack_lab\PIXHAWK6C_BENCH_CHECKLIST.pdf"

ss = getSampleStyleSheet()
INK = colors.HexColor("#1f2933")
ACCENT = colors.HexColor("#1d4e89")
MUTED = colors.HexColor("#52606d")
CODE_BG = colors.HexColor("#f2f4f7")
CODE_EDGE = colors.HexColor("#c9d1db")
WARN_BG = colors.HexColor("#fff4e5")
WARN_EDGE = colors.HexColor("#e8a33d")
BOXCOL = colors.HexColor("#b04632")

H1 = ParagraphStyle("H1", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=INK,
                    alignment=TA_LEFT, spaceAfter=4)
SUB = ParagraphStyle("SUB", parent=ss["Normal"], fontName="Helvetica", fontSize=10, leading=13.5, textColor=MUTED,
                     spaceAfter=9)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=12.5, leading=16, textColor=ACCENT,
                    spaceBefore=11, spaceAfter=4, keepWithNext=1)
BODY = ParagraphStyle("BODY", parent=ss["Normal"], fontName="Helvetica", fontSize=9.5, leading=13, textColor=INK,
                      spaceAfter=4)
ITEM = ParagraphStyle("ITEM", parent=BODY, leftIndent=16, firstLineIndent=-12, spaceAfter=3)
SMALL = ParagraphStyle("SMALL", parent=BODY, fontSize=8.7, leading=11.5, textColor=MUTED)
CODE = ParagraphStyle("CODE", fontName="Courier", fontSize=8.0, leading=10.2, textColor=INK)
WIDTH = A4[0] - 36 * mm


def p(text, style=BODY):
    return Paragraph(text, style)


def item(text):
    return Paragraph(f'<font color="#b04632"><b>[ ]</b></font>&nbsp; {text}', ITEM)


def code(text):
    t = Table([[Preformatted(text.strip("\n"), CODE)]], colWidths=[WIDTH])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), CODE_BG), ("BOX", (0, 0), (-1, -1), 0.6, CODE_EDGE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                           ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    t.spaceAfter = 5
    return t


def box(text, bg=WARN_BG, edge=WARN_EDGE):
    t = Table([[Paragraph(text, BODY)]], colWidths=[WIDTH])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("BOX", (0, 0), (-1, -1), 0.8, edge),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    t.spaceAfter = 6
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 10 * mm, "SPIDERS.Mk1 - Pixhawk 6C bench checklist (5 Dec 2026)")
    canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"page {doc.page}")
    canvas.restoreState()


S = []
S += [p("Pixhawk 6C bench checklist - SPIDERS PUSHPAK IDS firmware", H1),
      p("Flash and bench-test <font face='Courier'>firmware/build_out/arducopter_fw14b_mfix.apj</font> on a real "
        "Pixhawk 6C. Goal: confirm it boots cleanly, the IDS runs with no errors, measure the real run time on the "
        "H743 (FW-01), and check the attack detections on real hardware.", SUB)]
S.append(box("<b>This is a bench image, not a release. Do every step with PROPS OFF / motors unpowered.</b> "
             "The 6C is a flight controller - flashing is reversible (reload stock ArduCopter anytime); the risk is "
             "arming with props on, not flashing."))
S.append(p("Difference from SITL and the Erle-Brain: the 6C is a ChibiOS flight controller. There is no SSH - you reach "
           "it over <b>USB (a COM port)</b> or a telemetry radio through a GCS. The 9 PUSHPAK Lua scripts are already "
           "embedded in this image (ROMFS); you only add the test probe on the SD card.", SMALL))

S.append(p("0. What you need", H2))
for t in ["Pixhawk 6C, USB-C cable. A GPS module helps (step 5); not essential.",
          "<font face='Courier'>firmware/build_out/arducopter_fw14b_mfix.apj</font> (SHA-256 a3f2b38a...; see build_out/BUILD_INFO.txt).",
          "Mission Planner or QGroundControl on the PC.",
          "MicroSD card in the 6C (logs and the test probe).",
          "Python with pymavlink (.venv) and MAVProxy, for the attack tests.",
          "<b>Props off / motors disconnected.</b>"]:
    S.append(item(t))

S.append(p("1. Flash the firmware", H2))
for t in ["Mission Planner -> Setup -> Firmware -> <b>Load custom firmware</b> -> pick arducopter_fw14b_mfix.apj. "
          "(QGC: Vehicle Setup -> Firmware -> Advanced -> custom firmware file.)",
          "Plug in the 6C over USB when prompted; wait for \"Upload Done\".",
          "It reboots itself after flashing.",
          "To undo later: load stock ArduCopter 4.7.1 the same way."]:
    S.append(item(t))

S.append(p("2. First boot - does it survive on real hardware? (the main unknown)", H2))
S.append(p("This is what SITL could not test. The 19 Nov work found a stack overflow that showed ONLY on the ARM "
           "build, so watch this closely.", SMALL))
for t in ["Connect the GCS over USB; it connects and shows a steady heartbeat.",
          "<b>No boot loop / no watchdog reset:</b> stays connected 2-3 min, no repeated reboots, no \"INTERNAL ERROR\" "
          "or \"Watchdog\" in the Messages tab.",
          "No PANIC, Hard Fault, or IMU errors in Messages.",
          "Setup -> Hardware shows accels/gyros/baro present and healthy."]:
    S.append(item(t))
S.append(box("If it boot-loops or hard-faults: <b>stop</b>, pull a log if you can, and report it - a real hardware bug "
             "to fix first. Reload stock firmware to confirm the board itself is fine."))

S.append(p("3. Confirm it's the PUSHPAK IDS build", H2))
for t in ["Full Parameter List loads.",
          "After scripting is on (step 4), Messages shows: <font face='Courier'>PUSHPAK IDS: BRIDGE "
          "binding=report_confirmed,event_sequence v=2</font>."]:
    S.append(item(t))

S.append(p("4. Enable scripting and the IDS", H2))
S.append(p("Set these (Config -> Full Parameter List), then reboot:", BODY))
for t in ["<font face='Courier'>SCR_ENABLE = 1</font>",
          "<font face='Courier'>SCR_HEAP_SIZE = 400000</font> &nbsp;(9 scripts use ~98% of the 200 KB default - required)",
          "<font face='Courier'>SCR_DEBUG_OPTS = 8</font> &nbsp;(logs Lua memory)",
          "<font face='Courier'>LOG_DISARMED = 1</font> &nbsp;(log while disarmed on the bench)",
          "<font face='Courier'>DISARM_DELAY = 0</font> &nbsp;(no auto-disarm during a test)",
          "Reboot."]:
    S.append(item(t))
S.append(p("After reboot, in Messages:", BODY))
for t in ["<b>No <font face='Courier'>Lua: ...</font> error lines.</b>",
          "<b>No <font face='Courier'>not enough mem, increase SCR_HEAP_SIZE</font>.</b> If seen, raise SCR_HEAP_SIZE further.",
          "You see BRIDGE ... v=2, a STATEMAP line, and periodic SYNC lines."]:
    S.append(item(t))

S.append(p("5. GPS / arming for the bench", H2))
S.append(p("Several detectors only score while armed, so the tests arm the board (props off). Indoors you usually "
           "have no fix. Pick one:", SMALL))
for t in ["<b>A GPS module near a window</b> - wait for 3D fix, then arm normally; or",
          "<b>Force-arm</b> - the attack tool arms with the force-arm magic value (works on real ArduPilot); props off; or",
          "To also run the GNSS tests: set <font face='Courier'>GPS1_TYPE = 14</font> (MAVLink GPS) and let the tool "
          "inject GPS (<font face='Courier'>--gps-inject</font>)."]:
    S.append(item(t))

S.append(p("6. Add the test probe (shows native detector states)", H2))
for t in ["Copy <font face='Courier'>firmware/attack_lab/ids_probe.lua</font> to the SD card at "
          "<font face='Courier'>APM/scripts/ids_probe.lua</font>. The 9 PUSHPAK scripts are already in ROMFS - do NOT "
          "copy those too, or they run twice.",
          "Reboot. Messages should show <font face='Courier'>IDSPROBE READY</font> within ~30 s. "
          "<font face='Courier'>NOBIND</font> = wrong firmware; no line = scripting/heap trouble (step 4)."]:
    S.append(item(t))

S.append(p("7. Bridge the USB link to UDP (so the attack tools can connect)", H2))
S.append(p("The attack tools speak UDP MAVLink; the 6C is on a USB COM port. Find the port in Mission Planner's "
           "dropdown (e.g. COM7), close Mission Planner, then:", BODY))
S.append(code("mavproxy.py --master COM7,115200 --out udp:127.0.0.1:14550 --out udp:127.0.0.1:14551"))
for t in ["MAVProxy connects and shows the heartbeat.",
          "14550 = trusted GCS link, 14551 = attack link. (Alternative: Mission Planner Ctrl+F -> MAVLink -> add two "
          "UDP outputs.)"]:
    S.append(item(t))

S.append(p("8. Measure the real run time (FW-01 - the number we don't have)", H2))
for t in ["Run armed (props off) ~1 min with MAVProxy connected so it logs; disarm; pull the newest .BIN from the SD card.",
          "Read it:"]:
    S.append(item(t))
S.append(code(r".venv\Scripts\python.exe scripts\read_idst_log.py <path-to>.BIN"))
S.append(item("Record IDST MaxUs / P99Us / Overruns (5 Hz IDS task) and IDSP (per packet). <b>First real H743 numbers.</b> "
              "Target: well under the printed budgets, 0 overruns. Overruns = an FW-01 finding."))

S.append(p("9. Run the attack detections on hardware", H2))
S.append(p("With MAVProxy running (step 7):", BODY))
S.append(code(".venv\\Scripts\\python.exe firmware\\attack_lab\\check_link.py udpin:0.0.0.0:14551\n"
              ".venv\\Scripts\\python.exe firmware\\attack_lab\\bench_attacks.py --test param --arm "
              "--props-removed --force-arm --gps-inject \\\n"
              "    --gcs udpin:0.0.0.0:14550 --rogue udpin:0.0.0.0:14551"))
for t in ["check_link.py shows <font face='Courier'>TWO-WAY comms OK</font>.",
          "Run each test (param, command, mission, gcs-link, offboard; gps-jump/gps-drag need GPS1_TYPE 14). Or all with "
          "bench_session.py <font face='Courier'>--no-ssh</font> (it can't SSH the 6C; read the console in Mission Planner/MAVProxy).",
          "For each, watch for <font face='Courier'>[PIDS] &lt;DET&gt; THREAT</font>, <font face='Courier'>PUSHPAK IDS: ...</font>, "
          "and IDSPROBE state changes.",
          "<b>Expect lower scores than SITL:</b> several Lua checks fire only while flying. Native AP_IDS (armed-based) "
          "is the main thing to confirm on a bench."]:
    S.append(item(t))

S.append(p("10. Pass / fail for the bench", H2))
for t in ["Boots and runs with no reset, hard fault, or IMU error (step 2).",
          "Scripts load, 0 Lua errors, bridge announces v2 (step 4).",
          "IDST.MaxUs under budget, 0 overruns (step 8).",
          "Each attack raises its expected native detector (step 9).",
          "No alarms while nothing is being attacked."]:
    S.append(item(t))
S.append(box("If all hold, the firmware is validated on the 6C bench. <b>Flight still needs</b> a clean signed release "
             "build (FW-00) and HITL - the bench does not clear it to fly."))

S.append(p("11. Restore when done", H2))
for t in ["Remove <font face='Courier'>APM/scripts/ids_probe.lua</font> from the SD card.",
          "Put back any parameter a test changed (tools restore what they change; double-check FENCE_ENABLE, "
          "ARMING_CHECK, ATC_ANGLE_MAX, WP_SPD, RTL_ALT_M).",
          "To return the board to normal, reload stock ArduCopter 4.7.1."]:
    S.append(item(t))

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                        bottomMargin=17 * mm, title="Pixhawk 6C bench checklist", author="SPIDERS.Mk1",
                        subject="Bench checklist for flashing and testing the PUSHPAK IDS firmware on a Pixhawk 6C")
doc.build(S, onFirstPage=footer, onLaterPages=footer)
print("wrote", OUT)
