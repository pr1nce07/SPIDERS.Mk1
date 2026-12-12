"""Build BENCH_ERLE_BRAIN3_GUIDE.pdf: step-by-step commands for bench-testing the PUSHPAK firmware IDS."""
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

OUT = r"C:\Users\princ\Downloads\SPIDERS_OFFLINE\SPIDERS.Mk1-main\firmware\attack_lab\BENCH_ERLE_BRAIN3_GUIDE.pdf"

ss = getSampleStyleSheet()
INK = colors.HexColor("#1f2933")
ACCENT = colors.HexColor("#1d4e89")
MUTED = colors.HexColor("#52606d")
CODE_BG = colors.HexColor("#f2f4f7")
CODE_EDGE = colors.HexColor("#c9d1db")
WARN_BG = colors.HexColor("#fff4e5")
WARN_EDGE = colors.HexColor("#e8a33d")

H1 = ParagraphStyle("H1", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=20, leading=24, textColor=INK,
                    alignment=TA_LEFT, spaceAfter=4)
SUB = ParagraphStyle("SUB", parent=ss["Normal"], fontName="Helvetica", fontSize=10.5, leading=14, textColor=MUTED,
                     spaceAfter=10)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=13.5, leading=17, textColor=ACCENT,
                    spaceBefore=12, spaceAfter=5, keepWithNext=1)
H3 = ParagraphStyle("H3", parent=ss["Heading3"], fontName="Helvetica-Bold", fontSize=10.5, leading=13.5, textColor=INK,
                    spaceBefore=7, spaceAfter=3, keepWithNext=1)
BODY = ParagraphStyle("BODY", parent=ss["Normal"], fontName="Helvetica", fontSize=9.5, leading=13, textColor=INK,
                      spaceAfter=4)
SMALL = ParagraphStyle("SMALL", parent=BODY, fontSize=8.5, leading=11, textColor=MUTED)
CELL = ParagraphStyle("CELL", parent=BODY, fontSize=8.3, leading=10.5, spaceAfter=0)
CELLB = ParagraphStyle("CELLB", parent=CELL, fontName="Helvetica-Bold")
CODE = ParagraphStyle("CODE", fontName="Courier", fontSize=8.2, leading=10.4, textColor=INK)
WIDTH = A4[0] - 36 * mm


def p(text, style=BODY):
    return Paragraph(text, style)


def code(text, label=None):
    """A shaded block of commands; label says where to run them."""
    rows = []
    if label:
        rows.append([Paragraph(f"<b>{label}</b>", ParagraphStyle("L", parent=SMALL, textColor=ACCENT))])
    rows.append([Preformatted(text.strip("\n"), CODE)])
    t = Table(rows, colWidths=[WIDTH])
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


def table(header, rows, widths):
    data = [[Paragraph(h, CELLB) for h in header]] + [[Paragraph(c, CELL) for c in r] for r in rows]
    t = Table(data, colWidths=[w * WIDTH for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e4ebf5")),
                           ("GRID", (0, 0), (-1, -1), 0.4, CODE_EDGE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    t.spaceAfter = 6
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 10 * mm, "SPIDERS.Mk1 - Erle-Brain 3 bench test guide (2 Dec 2026)")
    canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"page {doc.page}")
    canvas.restoreState()


S = []
S += [p("Erle-Brain 3 bench test: step-by-step commands", H1),
      p("Hardware bench testing of the PUSHPAK firmware IDS (native AP_IDS, GNSS integrity engine, Lua scripts) "
        "on an Erle-Brain 3 over SSH, using the same attacks as the SITL firmware attack lab. Every step is a command "
        "to copy and paste. Based on firmware/attack_lab/BENCH_ERLE_BRAIN3.md.", SUB)]

S.append(box("<b>Safety.</b> Remove the propellers before you start. Better: leave the ESCs unpowered or the motor "
             "wires disconnected. Most tests arm the vehicle and one changes its flight mode. Test indoors, with the "
             "vehicle restrained. GNSS attacks are done by injecting GPS data over MAVLink, never by radio: "
             "transmitting fake GNSS signals is illegal outside a licensed, shielded facility."))

S.append(p("What you need", H2))
S.append(table(["Item", "Where"], [
    ["Firmware for Erle-Brain 3 (static ARM Linux build, 0 warnings, not yet run on a board)",
     "firmware\\build_out_pxfmini\\arducopter_pxfmini"],
    ["Launcher and parameter file (copied to the board)", "firmware\\attack_lab\\start_bench_erle.sh, bench.parm"],
    ["Test-only probe that shows native AP_IDS states (copied to the board, removed afterwards)",
     "firmware\\attack_lab\\ids_probe.lua"],
    ["Bench attack runner (runs on the PC, one command per test)", "firmware\\attack_lab\\bench_attacks.py"],
    ["Windows PowerShell with ssh/scp (built into Windows 11) and the project's Python", "SPIDERS.Mk1-main\\.venv"],
    ["The board and the PC on the same network; SSH login to the board", "-"],
], [0.58, 0.42]))
S.append(p("All PC commands are for <b>Windows PowerShell</b>, run from the project folder. The bench runner was "
           "checked end to end against an ArduPilot SITL set up exactly like the board (same UDP links, GPS by "
           "injection only); the expected results in step 9 come from that run.", SMALL))

S.append(p("Step 1. Open PowerShell and set your addresses (once per session)", H2))
S.append(p("Find the PC's address on the network the board is on (IPv4 Address of that adapter):"))
S.append(code("ipconfig", "PC - PowerShell"))
S.append(p("Then set the variables. Replace the example values with your board login and the two addresses. Erle "
           "images are often set up with user <b>erle</b> (password <b>holaerle</b>) and the board's own Wi-Fi at "
           "10.0.0.1; check your board."))
S.append(code(r'''cd C:\Users\princ\Downloads\SPIDERS_OFFLINE\SPIDERS.Mk1-main
$BOARD = "erle@10.0.0.1"      # board login
$PC    = "10.0.0.2"           # this PC's address on the board's network
$PY    = ".venv\Scripts\python.exe"
$LAB   = "firmware\attack_lab\bench_attacks.py"''', "PC - PowerShell"))

S.append(p("Step 2. Allow the MAVLink ports through the Windows firewall (once)", H2))
S.append(code('New-NetFirewallRule -DisplayName "SPIDERS bench UDP" -Direction Inbound -Protocol UDP `\n'
              '    -LocalPort 14550-14552 -Action Allow', "PC - PowerShell as Administrator"))
S.append(p("If Windows asks whether Python may use the network, allow it on private networks.", SMALL))

S.append(p("Step 3. Check the SSH connection", H2))
S.append(code('ssh $BOARD "uname -a; cat /etc/os-release | head -2"', "PC - PowerShell"))
S.append(p("You should see an <b>armv7l</b> Linux kernel. Type the board password when asked."))

S.append(p("Step 4. Copy the firmware and test files to the board", H2))
S.append(code(r'''ssh $BOARD "mkdir -p ~/pushpak/scripts ~/pushpak/logs ~/pushpak/storage"
scp firmware\build_out_pxfmini\arducopter_pxfmini "${BOARD}:~/pushpak/"
scp firmware\attack_lab\start_bench_erle.sh firmware\attack_lab\bench.parm "${BOARD}:~/pushpak/"
scp firmware\attack_lab\ids_probe.lua "${BOARD}:~/pushpak/scripts/"
ssh $BOARD "cd ~/pushpak && sed -i 's/\r$//' start_bench_erle.sh bench.parm"
ssh $BOARD "cd ~/pushpak && chmod +x arducopter_pxfmini start_bench_erle.sh && ls -l"''',
              "PC - PowerShell"))
S.append(p("Check that the firmware starts on this board (it should print its usage text, not "
           "\"Exec format error\"):"))
S.append(code('ssh $BOARD "~/pushpak/arducopter_pxfmini --help 2>&1 | head -5"', "PC - PowerShell"))
S.append(p("The nine PUSHPAK Lua scripts are built into the firmware. Do <b>not</b> copy them into scripts/ as well, "
           "or each one runs twice. bench.parm sets: SCR_ENABLE 1, SCR_HEAP_SIZE 400000, SCR_DEBUG_OPTS 8, "
           "LOG_DISARMED 1, GPS1_TYPE 14 (GPS from MAVLink injection), DISARM_DELAY 0 (no auto-disarm on the bench).",
           SMALL))

S.append(p("Step 5. Stop Erle's own autopilot", H2))
S.append(p("Erle images start ArduPilot as a system service. Two autopilots must not run at once. Find it:"))
S.append(code(r'''ssh $BOARD "systemctl list-units --type=service --all | grep -i -E 'apm|ardu|copter'"
ssh $BOARD "pgrep -a -f arducopter || echo 'no autopilot running'"''', "PC - PowerShell"))
S.append(p("Stop the service you found (replace <b>apm</b> with its name), then check again that none is running:"))
S.append(code(r'''ssh -t $BOARD "sudo systemctl stop apm"
ssh $BOARD "pgrep -a -f arducopter || echo 'no autopilot running'"''', "PC - PowerShell"))

S.append(p("Step 6. Start the PUSHPAK firmware (window A, keep it open)", H2))
S.append(code(r'ssh -t $BOARD "~/pushpak/start_bench_erle.sh $PC"', "PC - PowerShell window A"))
S.append(p("Type the sudo password if asked. Leave this window open: it is the autopilot's console. It sends "
           "MAVLink to the PC on UDP <b>14550</b> (trusted GCS), <b>14551</b> (attack link) and <b>14552</b> "
           "(SPIDERS GCS, optional). It uses its own parameter storage in ~/pushpak/storage, so Erle's normal "
           "configuration is not changed. To stop it later: Ctrl+C in this window."))

S.append(p("Step 7. Open a second PowerShell window (window B) and set the variables again", H2))
S.append(code(r'''cd C:\Users\princ\Downloads\SPIDERS_OFFLINE\SPIDERS.Mk1-main
$BOARD = "erle@10.0.0.1"; $PC = "10.0.0.2"
$PY = ".venv\Scripts\python.exe"; $LAB = "firmware\attack_lab\bench_attacks.py"''', "PC - PowerShell window B"))
S.append(p("Optional: to watch everything in the SPIDERS GCS too, start it as usual and connect it to "
           "<b>udp:0.0.0.0:14552</b>. It only listens."))

S.append(p("Step 8. First run: check the link (no attack, not armed)", H2))
S.append(code(r'& $PY $LAB --test benign --gps-inject --baseline 15 --after 15', "PC - PowerShell window B"))
S.append(p("Expected: \"trusted link up: autopilot SYSID 1\", then \"probe: READY\" within 30 s, and at the end "
           "<b>RESULT: PASS (no alarms)</b>. If it says \"no autopilot heartbeat\", see Troubleshooting."))

S.append(PageBreak())
S.append(p("Step 9. Run the attack tests (one command each, about 1 to 2 minutes each)", H2))
S.append(p("Each command: connects, injects GPS, arms (props off), watches a 30 s baseline, runs the attack, "
           "watches 30 s more, restores what it changed, disarms, prints a summary and saves it. Run them in this "
           "order. Wait for each to finish."))
ARM = "--arm --props-removed --force-arm --gps-inject"
tests = [
    ("9.1  Benign, armed (false alarms on real sensor noise)", "benign", "Nothing on any layer: RESULT PASS."),
    ("9.2  GNSS jump (150 m for 6 s)", "gps-jump",
     "native GPS SUSPECTED 0.17 s, CONFIRMED 0.99 s; Lua GPS SUSPECTED 0.09 s."),
    ("9.3  GNSS drag-off (1.5 m/s for 25 s, held 10 s, then released)", "gps-drag",
     "native and Lua GPS at about 36 s, i.e. when the spoof is released. The GNSS engine is the layer that should see "
     "the drag while it happens: check IDSG in the log (step 10)."),
    ("9.4  Rogue commands (BRAKE, speed, LOITER, disarm, LAND from SYSID 42)", "command",
     "native COMMAND CONFIRMED 0.09 s. Lua COMMAND stays quiet on a bench (it only scores mode changes while flying)."),
    ("9.5  Rogue parameter writes (4 sensitive parameters, restored afterwards)", "param",
     "native PARAMETER CONFIRMED 0.2 s; Lua PARAMETER SUSPECTED 0.4 s, CONFIRMED 3.4 s."),
    ("9.6  Rogue mission upload", "mission",
     "native MISSION SUSPECTED 0.24 s; Lua MISSION SUSPECTED 0.35 s. Re-upload your own mission afterwards."),
    ("9.7  Telemetry link disruption (trusted GCS heartbeat off 8 s, 3 times)", "gcs-link",
     "native RC_LINK (telemetry loss) CONFIRMED 2.85 s; Lua MAVLINK SUSPECTED 6.2 s."),
    ("9.8  Offboard hijack (GCS silent, SYSID 42 sets GUIDED and streams targets)", "offboard",
     "native OFFBOARD CONFIRMED 0.4 s; Lua OFFBOARD SUSPECTED 2.8 s, CONFIRMED 5.9 s; also native COMMAND, RC_LINK and "
     "Lua MAVLINK."),
    ("9.9  Benign offboard (trusted GCS flies GUIDED with a setpoint stream)", "trusted-offboard",
     "native quiet. Lua OFFBOARD \"not converging\" fires because a vehicle on a bench cannot fly to the target; the "
     "runner reports this as PASS on the bench. In flight (SITL lab) this test raises nothing."),
]
for title, name, expect in tests:
    S.append(KeepTogether([p(title, H3), code(f"& $PY $LAB --test {name} {ARM}", "PC - PowerShell window B"),
                           p(f"<b>Expected</b> (SITL stand-in, armed on the ground): {expect}", SMALL)]))
S.append(KeepTogether([
    p("9.10  RC jamming (you switch the RC transmitter off and on)", H3),
    p("Needs an RC receiver on the Erle-Brain and its transmitter switched on. The runner prints "
      "<b>RC TRANSMITTER OFF now</b> and <b>RC TRANSMITTER ON now</b> three times, 4 s apart: follow it."),
    code(f"& $PY $LAB --test rc-manual {ARM}", "PC - PowerShell window B"),
    p("<b>Expected</b> (SITL flight lab): native RC_LINK CONFIRMED about 1.1 s after the first loss; Lua RC_LINK "
      "SUSPECTED about 1.2 s. Skip this test if there is no RC receiver.", SMALL)]))
S.append(p("IMU attack (lab FW-TC-04) cannot be done on real hardware: a physical IMU cannot be biased in software.",
           SMALL))
S.append(p("Results are printed and saved in <b>validation\\firmware\\bench\\</b> as &lt;test&gt;-&lt;time&gt;.json "
           "and .txt. The bench numbers will differ from the expected values above: real sensors, real timing, and a "
           "vehicle that is not flying."))

S.append(p("Step 10. Copy the logs and read the run-time (efficiency) records", H2))
S.append(code(r'''mkdir validation\firmware\bench\logs -Force
scp "${BOARD}:~/pushpak/logs/*.BIN" validation\firmware\bench\logs\
dir validation\firmware\bench\logs
& $PY scripts\read_idst_log.py validation\firmware\bench\logs\00000001.BIN''', "PC - PowerShell window B"))
S.append(p("Use the newest .BIN from the dir listing. read_idst_log.py reports the worst and 99th-percentile run "
           "time of the 5 Hz IDS task (IDST) and of the per-packet path (IDSP), and overruns against the 500/900 us "
           "and 180 us budgets. These are real measurements on the Erle-Brain's Raspberry Pi 3, not Pixhawk figures. "
           "IDSG rows in the same log show the GNSS engine state (6 WARNING, 7 ALARM) for the GNSS tests."))

S.append(p("Step 11. Finish and put the board back", H2))
S.append(p("Stop the firmware: press <b>Ctrl+C</b> in window A. Then:"))
S.append(code(r'''ssh $BOARD "rm ~/pushpak/scripts/ids_probe.lua"
ssh -t $BOARD "sudo systemctl start apm"
Remove-NetFirewallRule -DisplayName "SPIDERS bench UDP"''', "PC - PowerShell (last line as Administrator)"))
S.append(p("Use the service name from step 5 instead of apm. The firewall rule can also be kept for the next session.",
           SMALL))

S.append(p("Troubleshooting", H2))
S.append(table(["Symptom", "Cause and fix"], [
    ["\"no autopilot heartbeat on the trusted link\"", "Firmware not running (window A), wrong $PC address, or the "
     "Windows firewall blocks UDP 14550-14552 (step 2). Check: ping the board; restart step 6 with the right $PC."],
    ["\"Exec format error\" in step 4", "The binary does not match the board. Erle-Brain 2 (Raspberry Pi 2) needs an "
     "erlebrain2 build instead of pxfmini."],
    ["Firmware exits at start, or sensor/SPI errors in window A", "Erle's own service still running (step 5), or a "
     "different board revision. Copy the messages from window A."],
    ["\"probe: NOBIND\"", "The firmware has no ids:get_channel binding: the wrong binary is running."],
    ["\"probe: READY\" never appears", "Lua scripts not running: check window A for \"Lua:\" errors; check that "
     "ids_probe.lua is in ~/pushpak/scripts."],
    ["\"could not arm\"", "Keep --force-arm (the bench storage has no sensor calibration) and --gps-inject (GPS comes "
     "only from injection, GPS1_TYPE 14)."],
    ["\"the vehicle disarmed during the baseline\"", "Auto-disarm: bench.parm sets DISARM_DELAY 0. If you changed the "
     "storage, delete ~/pushpak/storage and restart step 6."],
    ["\"not enough mem, increase SCR_HEAP_SIZE\" in window A", "bench.parm sets 400000; delete ~/pushpak/storage and "
     "restart so the defaults are applied."],
    ["Results differ from the expected values", "Expected: real sensor noise and timing, and the vehicle is not "
     "flying (several Lua checks only score while flying)."],
], [0.35, 0.65]))

S.append(p("What each message means", H2))
S.append(table(["Line printed by the runner", "Meaning"], [
    ["native &lt;DET&gt; SUSPECTED/CONFIRMED conf x.xx", "A native AP_IDS detector changed state (from ids_probe.lua). "
     "SUSPECTED at confidence 0.45, CONFIRMED at 0.75."],
    ["Lua &lt;DET&gt; SUSPECTED/CONFIRMED conf x.xx", "A PUSHPAK Lua script's result (PIDS|1|LUA line)."],
    ["[PIDS] &lt;DET&gt; THREAT LVn ...", "Native AP_IDS relaying a Lua result to the GCS."],
    ["Lua: ...", "A script error. Should never appear: report it."],
    ["false alarms during baseline", "Alarms before the attack started: should be 0."],
], [0.4, 0.6]))

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                        bottomMargin=17 * mm, title="Erle-Brain 3 bench test guide", author="SPIDERS.Mk1",
                        subject="Step-by-step commands for hardware bench testing of the PUSHPAK firmware IDS")
doc.build(S, onFirstPage=footer, onLaterPages=footer)
print("wrote", OUT)
