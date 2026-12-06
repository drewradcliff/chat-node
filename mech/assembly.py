# chat-node ASSEMBLY: shell, base, lens, speaker stand-in and the board (board.step) in the device frame,
# plus the fit check (build/assembly.log). Stand-ins (names ending _standin) cover what the board STEP
# lacks: the USB-C receptacle, the JST header, the screws. Not a part to order.
# Also writes build/assembly_section.step: everything cut through the puck axis and the USB-C mouth.
import os, sys, math
MECH = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/Users/drewradcliff/repos/chat-node/mech"
sys.path.insert(0, MECH)
import params as P
from params import V, common_vol, gap, cyl, box
import FreeCAD as App
import Part
import re

AX, AY = P.AXIS
KICAD_PCB = os.path.join(MECH, "..", "boards", "chat-node", "chat-node.kicad_pcb")   # read only
# courtyards (device frame) of the parts the board STEP has no model for, from the board file
NO_MODEL = {"J2": (-19.75, -11.25, -5.4, 4.0, P.JST_H), "SW2": (20.25, 27.75, 10.9, 16.5, 1.5),
            "SW3": (20.25, 27.75, 5.2, 10.8, 1.5), "U3": (-2.1, 2.1, -12.5, -8.3, 0.8),
            "J1": (-1.82, 8.82, 23.58, 33.0, 3.4)}


def board_pads():
    """Component-side copper pads of every footprint from the board file: [(ref, x, y, half_w, half_h)] in the
    device frame, as axis-aligned boxes (rotated pads are bounded by their larger half-size)."""
    s = open(KICAD_PCB).read()

    def blk(i):
        d = 0
        for k in range(i, len(s)):
            d += {"(": 1, ")": -1}.get(s[k], 0)
            if d == 0:
                return s[i:k + 1]
    out = []
    for m in re.finditer(r'\(footprint "', s):
        b = blk(m.start())
        t = re.search(r'\(translate ([-\d.]+) ([-\d.]+)\)\s*\(rotate ([-\d.]+)\)', b)
        fx, fy, rot = map(float, t.groups())
        th = math.radians(rot)
        ref = re.search(r'\(property "Reference" "([^"]+)"', b).group(1)
        for pm in re.finditer(r'\(pad "[^"]*" (\w+)', b):
            pb = b[pm.start():pm.start() + 600]
            if not re.search(r'\(layers [^)]*"(F\.Cu|\*\.Cu)"', pb):
                continue
            x, y = map(float, re.search(r'\(at ([-\d.]+) ([-\d.]+)', pb).groups())
            w, h = map(float, re.search(r'\(size ([-\d.]+) ([-\d.]+)\)', pb).groups())
            gx = fx + x * math.cos(th) + y * math.sin(th)
            gy = fy - x * math.sin(th) + y * math.cos(th)
            r = max(w, h) / 2
            out.append((ref, 130 - gx, 100 - gy, r, r))
    return out


def checks(log, shell, base, lens, spk, gasket, board):
    bad = []

    def chk(name, vol, limit=1e-4):
        ok = vol <= limit
        log("  %-60s common volume %.4f mm3  %s" % (name, vol, "ok" if ok else "INTERFERENCE"))
        if not ok:
            bad.append(name)

    def need(name, value, minimum, maximum=None):
        ok = value >= minimum - 1e-6 and (maximum is None or value <= maximum + 1e-6)
        rng = "need %.2f" % minimum if maximum is None else "need %.2f..%.2f" % (minimum, maximum)
        log("  %-60s %.2f mm (%s)  %s" % (name, value, rng, "ok" if ok else "OUT OF RANGE"))
        if not ok:
            bad.append(name)

    def info(name, value, note=""):
        log("  %-60s %.2f mm  %s" % (name, value, note))

    body = max(board.Solids, key=lambda s: s.Volume)
    parts = [s for s in board.Solids if not s.isSame(body)]
    can = max(parts, key=lambda s: s.Volume)          # the ESP32 module's shield can
    comps = Part.makeCompound(parts)
    bb, cb = body.BoundBox, can.BoundBox
    log("board body in the device frame: X %.2f..%.2f  Y %.2f..%.2f  Z %.2f..%.2f"
        % (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax))
    log("module shield can: X %.2f..%.2f  Y %.2f..%.2f  Z %.2f..%.2f" % (cb.XMin, cb.XMax, cb.YMin, cb.YMax, cb.ZMin, cb.ZMax))
    usb, plug, ant, legs = P.usb_receptacle(), P.usb_plug(), P.antenna(), P.usb_legs()
    washers, cscrews = P.clamp_washers(), P.clamp_screws()
    nomodel = Part.makeCompound([box(x0, x1, y0, y1, P.BOARD_COMP_Z - h, P.BOARD_COMP_Z)
                                 for x0, x1, y0, y1, h in NO_MODEL.values()])
    extras = Part.makeCompound([usb, legs, P.jst_plug(), P.tact_switches()])
    zb = P.BOARD_BACK_Z

    log("INTERFERENCE (every pair)")
    SI = "board stand-ins (USB, legs, JST plug, tacts)"
    named = [("shell", shell), ("base", base), ("lens", lens), ("board (STEP)", board), (SI, extras),
             ("speaker", spk), ("speaker gasket", gasket), ("clamp washers", washers), ("clamp screws", cscrews)]
    for i in range(len(named)):
        for j in range(i + 1, len(named)):
            (na, a), (nb, b) = named[i], named[j]
            if {na, nb} in ({"board (STEP)", SI}, {"clamp washers", "clamp screws"}):
                continue
            if {na, nb} == {"clamp screws", "shell"}:
                continue                              # the screws thread into the shell bosses: checked below
            chk("%s vs %s" % (na, nb), common_vol(a, b))
    threads = Part.makeCompound([cyl(x, y, 2.01, 0, P.LID_TOP_Z - P.CLAMP_SKIN) for x, y, _ in P.CLAMPS])
    chk("clamp screws vs shell, outside the thread they form", common_vol(cscrews, shell.cut(threads)))

    log("BOARD CLAMPS (M2 x %.0f thread-forming pan head + %.0f x %.1f washer, from below)"
        % (P.CLAMP_SCREW_L, P.CLAMP_WASHER_D, P.CLAMP_WASHER_T))
    zw, zh, zt = P.clamp_screw_z()
    zf = P.clamp_boss_z()
    need("thread engagement in the boss (tip %.2f - boss face %.2f)" % (zt, zf), zt - zf, 3.0)
    need("screw tip below the pilot bottom", P.LID_TOP_Z - P.CLAMP_SKIN - zt, 0.1)
    log("  pilot %.1f mm, %.2f deep; lid over the pilot %.1f mm (not load-bearing: the thread is all below it)"
        % (P.CLAMP_PILOT_D, P.LID_TOP_Z - P.CLAMP_SKIN - zf, P.CLAMP_SKIN))
    pads = board_pads()
    for k, (x, y, (nx, ny)) in enumerate(P.CLAMPS):
        name = "ABC"[k]
        w = cyl(x, y, P.CLAMP_WASHER_D, zw, P.BOARD_COMP_Z)
        reach = w.fuse(cyl(x, y, P.CLAMP_HEAD_D, zh, zw))
        # overlap: from the board edge to the washer rim, measured along the edge normal
        edge = (x - nx * P.CLAMP_OFF, y - ny * P.CLAMP_OFF)
        log("  clamp %s: screw at device (%.2f, %.2f) = KiCad (%.2f, %.2f); washer %.1f lands on the component side "
            "%.2f mm in from the edge through device (%.2f, %.2f) = KiCad (%.2f, %.2f)"
            % (name, x, y, 130 - x, 100 - y, P.CLAMP_WASHER_D, P.CLAMP_WASHER_D / 2 - P.CLAMP_OFF,
               edge[0], edge[1], 130 - edge[0], 100 - edge[1]))
        need("clamp %s washer overlap on the board" % name, P.CLAMP_WASHER_D / 2 - P.CLAMP_OFF, 1.0)
        need("clamp %s washer + head to the board parts (STEP)" % name, gap(reach, comps), 0.5)
        need("clamp %s washer + head to the stand-ins and unmodelled courtyards" % name,
             gap(reach, Part.makeCompound([extras, nomodel])), 0.3)
        dp = min((max(abs(px - x) - hw, 0) ** 2 + max(abs(py - y) - hh, 0) ** 2) ** 0.5 - P.CLAMP_WASHER_D / 2
                 for _, px, py, hw, hh in pads)
        refp = min(pads, key=lambda q: (max(abs(q[1] - x) - q[3], 0) ** 2 + max(abs(q[2] - y) - q[4], 0) ** 2))[0]
        need("clamp %s washer to the nearest component-side pad (%s)" % (name, refp), dp, 0.5)
        hole = min(math.hypot(x - hx, y - hy) - 1.1 - P.CLAMP_WASHER_D / 2 for hx, hy in P.PCB_HOLES)
        info("clamp %s washer to the nearest mounting hole edge" % name, hole)
        need("clamp %s washer to its boss face (it bears on the board)" % name, gap(w, shell), P.CLAMP_FACE_GAP - 0.01)
        info("clamp %s washer to the board" % name, gap(w, body), "(the STEP substrate is 1.51 thick; the real 1.6 board with copper and mask sits on the washer, "
             "clamped up against the land under the lid)")
        path = cyl(x, y, P.CLAMP_WASHER_D + 0.4, -5, zw)
        chk("clamp %s: washer and driver path straight up from below (vs shell)" % name, common_vol(path, shell))
    # 30 N anywhere on the lens: share between the three clamps (rigid board, three point supports)
    (xa, ya, _), (xb, yb, _), (xc, yc, _) = P.CLAMPS
    det = (xb - xa) * (yc - ya) - (xc - xa) * (yb - ya)
    worst, neg = 0.0, 0.0
    for i in range(0, 360, 10):
        for rr in (0.0, P.LENS_D / 4, P.LENS_D / 2):
            px, py = AX + rr * math.cos(math.radians(i)), AY + rr * math.sin(math.radians(i))
            lb = ((xb - px) * (yc - py) - (xc - px) * (yb - py)) / det
            lc = ((xc - px) * (ya - py) - (xa - px) * (yc - py)) / det
            la = 1 - lb - lc
            worst = max(worst, 30 * max(la, lb, lc)); neg = min(neg, 30 * min(la, lb, lc))
    log("  30 N anywhere on the lens: largest clamp load %.1f N (pull on one screw); largest uplift %.1f N, "
        "taken by the lid lands in compression" % (worst, -neg))
    need("30 N press: worst screw pull vs ~%.0f N estimated pull-out (3.25 mm in PA12, factor 4)" % 200, 4 * worst, 0, 200)
    pin_gap = (2.2 - P.PIN_D) / 2
    need("locating pins in H1/H3 (radial clearance)", pin_gap, 0.1, 0.2)

    log("BOARD")
    walls = shell.cut(box(-60, 60, -60, 60, zb - 0.01, 40))
    for i in P.PIN_HOLES:
        walls = walls.cut(cyl(P.PCB_HOLES[i][0], P.PCB_HOLES[i][1], 2.0, 0, 40))
    need("PCB outline to the walls, ribs and clamp bosses (board drops in from below)", gap(body, walls), 0.2)
    lid = shell.common(box(-60, 60, -60, 60, P.CEIL_Z - 0.01, 40))
    need("board back to the lid underside (lands excluded)", gap(body, lid), P.LID_GAP - 0.01, P.LID_GAP + 0.01)
    info("board back to the PCB lands", gap(body, shell), "(seated)")
    need("USB-C shield legs to their pockets in the lid", gap(legs, shell), 0.2)
    need("lowest board part (JST plug) to the base", gap(P.jst_plug(), base), 1.0)
    rx, ry = P.TACT_XY[0]
    reach = Part.makeCompound([box(x - 2, x + 2, y - 1.6, y + 1.6, -20, P.BOARD_COMP_Z - 1.5) for x, y in P.TACT_XY])
    chk("RESET/BOOT straight below, base off (vs shell)", common_vol(reach, shell))

    log("LENS")
    pad_slab = cyl(P.TOUCH_XY[0], P.TOUCH_XY[1], P.TOUCH_D, zb, zb + 0.15)
    cover = common_vol(pad_slab, lens) / pad_slab.Volume
    need("lens bottom over the 11 mm touch pad, coverage within 0.15 (percent)", 100 * cover, 99.99)
    info("lens bottom to the board back", gap(lens, body), "(resting on the board: gravity and the finger push it down)")
    lm = P.load("lens")
    t0, t1 = lm.thickness_over_pad()
    need("lens thickness over the touch pad (max)", t1, 0.0, 2.7)
    info("lens thickness over the touch pad (min, in the finger dish)", t0)
    slot = P.led_slot(zb, zb + 0.5)
    need("LED slot under the lens (percent covered)", 100 * common_vol(slot, cyl(AX, AY, P.LENS_D, zb - 1, 40)) / slot.Volume, 99.99)
    info("LED slot farthest corner from the axis",
         max(math.hypot(P.LED_XY[0] + sx * P.LED_SLOT_X / 2 - AX, P.LED_XY[1] + sy * P.LED_SLOT_Y / 2 - AY)
             for sx in (-1, 1) for sy in (-1, 1)), "(lens radius %.1f)" % (P.LENS_D / 2))
    info("touch pad farthest point from the axis",
         math.hypot(P.TOUCH_XY[0] - AX, P.TOUCH_XY[1] - AY) + P.TOUCH_D / 2, "(lens radius %.1f)" % (P.LENS_D / 2))
    need("LED dimple edge to the touch pad edge (not over the pad)",
         math.hypot(P.LED_XY[0] - P.TOUCH_XY[0], P.LED_XY[1] - P.TOUCH_XY[1]) - P.TOUCH_D / 2 - P.LED_DIMPLE_D / 2, 0.0)
    need("lens to shell (radial fit and flange play)", gap(lens, shell), 0.2)
    need("shell over the lens flange", P.LID_TOP_Z - P.LENS_CB_TOP_Z, 1.0)
    sm = P.load("shell")
    mx, my = P.MIC_XY
    mic_recess = cyl(mx, my, P.MIC_RECESS_D, P.CEIL_Z - 1, P.CEIL_Z + P.MIC_RECESS)
    mic_csk = P.cone(mx, my, P.MIC_HOLE_D, P.LID_TOP_Z - P.MIC_CSK, P.MIC_HOLE_D + 2 * P.MIC_CSK, P.LID_TOP_Z)
    need("shell between the lens counterbore and the mic foam recess", gap(sm.lens_counterbore(), mic_recess), 1.0)
    need("shell between the lens hole and the mic countersink",
         gap(cyl(AX, AY, P.LENS_HOLE_D + 2 * P.LID_HOLE_TOP_CHAMFER, 0, 40), mic_csk), 1.0)
    need("lens flange to the nearest land", min(gap(lens, cyl(x, y, P.PCB_LAND_D, zb, P.CEIL_Z)) for x, y in P.PCB_HOLES), 1.0)
    log("  lens retention: flange %.2f thick, counterbore %.2f deep, flange overlap under the lid %.2f radial; "
        "D-flat at %.1f towards the mic keys its rotation"
        % (P.LENS_FLANGE_TOP_Z - zb, P.LENS_CB_TOP_Z - P.CEIL_Z, (P.LENS_FLANGE_D - P.LENS_HOLE_D) / 2, P.LENS_FLAT))

    log("MICROPHONE")
    need("mic port outside the lens hole (centre distance minus radii)",
         math.hypot(mx - AX, my - AY) - P.LENS_HOLE_D / 2 - P.MIC_HOLE_D / 2, 1.0)
    log("  port %.1f mm, tube %.2f mm + %.1f countersink; foam ring %.1f/%.1f x %.1f compressed to %.2f"
        % (P.MIC_HOLE_D, P.LID_TOP_Z - P.MIC_CSK - P.CEIL_Z - P.MIC_RECESS, P.MIC_CSK,
           P.MIC_FOAM[0], P.MIC_FOAM[1], P.MIC_FOAM[2], P.LID_GAP + P.MIC_RECESS))

    log("SPEAKER")
    need("JST plug to the speaker", gap(P.jst_plug(), spk), 1.0)
    need("module shield can to the speaker magnet", gap(can, spk), 1.0)
    need("all board parts (STEP) to the speaker", gap(comps, spk), 1.0)
    need("board stand-ins to the speaker", gap(extras, spk), 1.0)
    need("speaker rim to the locating ring (radial, nominal)", (P.SPK_RING_ID - P.SPK_D) / 2, 0.15)
    need("speaker to shell (anywhere)", gap(spk, shell), 1.0)
    need("speaker to the clamp screws and washers", gap(spk, Part.makeCompound([cscrews, washers])), 1.0)
    upper = base.common(box(-60, 60, -60, 60, P.BASE_T + 0.05, 40))
    need("base ring and snap arms to the shell (arms flex out %.2f)" % (P.SNAP_LIP_IN + P.SPK_D_TOL / 2),
         gap(upper, shell), P.SNAP_LIP_IN + P.SPK_D_TOL / 2 + 0.2)
    info("snap-arm lips to the flange top", gap(spk, base), "(lips hold the flange; gasket %.1f -> %.1f)"
         % (P.SPK_GASKET_T, P.SPK_GASKET_C))
    log("  free air in front of the cone: %.2f mm (gasket %.1f + base recess %.1f)"
        % (P.SPK_GASKET_C + P.SPK_RECESS, P.SPK_GASKET_C, P.SPK_RECESS))
    bm = P.load("base")
    n, a = bm.open_area()
    old = 62 * math.pi * 2.8 ** 2 / 4                 # old lid grille: 62 holes of 2.8
    need("grille open area, mm2 (old lid grille %.1f)" % old, a, old)
    tab = (P.SPK_XY[0] + math.cos(math.radians(P.SPK_TAB_ANGLE)) * P.SPK_D / 2,
           P.SPK_XY[1] + math.sin(math.radians(P.SPK_TAB_ANGLE)) * P.SPK_D / 2)
    lead = math.hypot(tab[0] - P.JST_XY[0], tab[1] - P.JST_XY[1]) + (P.BOARD_COMP_Z - P.JST_H) - P.SPK_FLANGE_TOP_Z
    log("  speaker tabs to the JST header: about %.0f mm direct; an 80 mm lead leaves about %.0f mm for laying "
        "the base beside the upturned shell" % (lead, 80 - lead))

    log("USB-C")
    need("receptacle mouth to the inner wall flat", P.USB_FLAT_Y - P.USB_MOUTH_Y, 0.0, 0.3)
    need("receptacle to shell", gap(usb, shell), 0.2)
    need("plug overmould (%.2f x %.1f, r %.1f) to the opening" % (P.USB_PLUG_W, P.USB_PLUG_H, P.USB_PLUG_R),
         gap(plug, shell), 0.2)
    need("front stop rib to the board front edge", P.RIB_CLEAR, 0.2, 0.3)
    log("  opening %.1f x %.1f r %.1f centred X %.2f Z %.2f; flat at Y %.1f, outer wall at Y %.2f on the opening axis"
        % (P.USB_OPEN_W, P.USB_OPEN_H, P.USB_OPEN_R, P.USB_X, P.USB_Z, P.USB_FLAT_Y,
           AY + math.sqrt(P.R_OUT ** 2 - (P.USB_X - AX) ** 2)))

    log("ANTENNA KEEP-OUT")
    need("antenna to shell (plastic)", gap(ant, shell), P.ANT_PLASTIC_MIN)
    need("antenna to base (plastic)", gap(ant, base), P.ANT_PLASTIC_MIN)
    need("antenna to lens (plastic)", gap(ant, lens), P.ANT_PLASTIC_MIN)
    for i, (x, y) in enumerate(P.base_screws()):
        scr = cyl(x, y, P.BASE_SCREW_HEAD_D, 0, P.BASE_SCREW_L)
        need("antenna to base screw %d at (%.1f, %.1f) (metal)" % (i + 1, x, y), gap(ant, scr), P.ANT_METAL_MIN)
    for k, (x, y, _) in enumerate(P.CLAMPS):
        scr = cyl(x, y, P.CLAMP_WASHER_D, zh, zt)
        need("antenna to clamp screw + washer %s (metal)" % "ABC"[k], gap(ant, scr), P.ANT_METAL_MIN)
    mag = cyl(P.SPK_XY[0], P.SPK_XY[1], P.SPK_MAGNET_D, P.SPK_BASKET_TOP_Z, P.SPK_BACK_Z)
    bsk = cyl(P.SPK_XY[0], P.SPK_XY[1], P.SPK_BASKET_D, P.SPK_FLANGE_TOP_Z, P.SPK_BASKET_TOP_Z)
    fl = cyl(P.SPK_XY[0], P.SPK_XY[1], P.SPK_D, P.SPK_FRONT_Z, P.SPK_FLANGE_TOP_Z)
    need("antenna to the speaker magnet (metal, goal 12)", gap(ant, mag), 12.0)
    log("  %-60s %.2f mm (stand-in envelope: a solid 37 mm cylinder up to the shoulder)"
        % ("antenna to the speaker basket", gap(ant, bsk)))
    log("  %-60s %.2f mm" % ("antenna to the speaker flange", gap(ant, fl)))
    log("  speaker centre device (%.2f, %.2f), shifted %.1f mm along (%.3f, %.3f) from the axis; its locating ring "
        "ends %.2f mm from the wall" % (P.SPK_XY[0], P.SPK_XY[1], P.SPK_SHIFT, P.SPK_SHIFT_DIR[0], P.SPK_SHIFT_DIR[1],
                                        P.R_IN - P.SPK_SHIFT - P.SPK_RING_ID / 2 - P.SPK_RING_WALL))

    log("BASE / SHELL")
    info("base to shell", gap(base, shell), "(seated on the rim step and the three bosses)")
    for i, (x, y) in enumerate(P.base_screws()):
        scr = cyl(x, y, 2.5, 0, P.BASE_SCREW_L)
        need("base screw %d to the board" % (i + 1), gap(scr, body), 1.0)
        need("base screw %d to the speaker" % (i + 1), gap(scr, spk), 1.0)
    need("base screw tip below the pilot bottom", P.BASE_T + P.BASE_PILOT_DEPTH - P.BASE_SCREW_L, 0.5)
    need("gap under the base (printed feet, no pads)", P.FOOT_H, 4.0)
    log("  gap under the base with %.1f mm bumpers: %.1f mm; feet on radius %.1f (support triangle reaches %.1f "
        "from the axis, lens radius %.1f)" % (P.FOOT_PAD_H, P.FOOT_H - P.FOOT_PAD_DEPTH + P.FOOT_PAD_H, P.FOOT_R,
                                             P.FOOT_R * math.cos(math.radians(60)), P.LENS_D / 2))
    log("ENVELOPE: diameter %.1f, body height %.1f, standing height %.1f (with bumpers %.1f); axis device (%.1f, %.1f)"
        " = KiCad (%.1f, %.1f)" % (2 * P.R_OUT, P.LID_TOP_Z, P.LID_TOP_Z + P.FOOT_H,
                                  P.LID_TOP_Z + P.FOOT_H - P.FOOT_PAD_DEPTH + P.FOOT_PAD_H, AX, AY, 130 - AX, 100 - AY))
    log("RESULT: " + ("all checks pass" if not bad else "FAILED: " + "; ".join(bad)))
    return bad


def section_half():
    """Half-space to remove: the +X side of the plane through the axis and the USB-C mouth."""
    dx, dy = P.USB_X - AX, P.USB_MOUTH_Y - AY
    n = math.hypot(dx, dy)
    nx, ny = dy / n, -dx / n
    return P.half_space_beyond(P.AXIS, nx, ny, 0.0, -20, 60)


def main(log):
    shell = P.load("shell").build()
    base = P.load("base").build()
    lens = P.load("lens").build()
    spk, gasket = P.load("speaker_standin").build()
    board = P.load_board()
    for n, s in (("shell", shell), ("base", base), ("lens", lens), ("speaker", spk), ("gasket", gasket)):
        if not s.isValid():
            raise RuntimeError(n + " is not valid")

    bad = checks(log, shell, base, lens, spk, gasket, board)

    standins = [("usb_receptacle_standin", P.usb_receptacle(), P.COL_METAL),
                ("jst_standin", P.jst(), P.COL_CONN),
                ("clamp_screws_standin", P.clamp_screws(), P.COL_METAL),
                ("clamp_washers_standin", P.clamp_washers(), P.COL_METAL),
                ("base_screws_standin", P.base_screw_solids(), P.COL_METAL)]
    items = [("shell", shell, P.COL_SHELL), ("base", base, P.COL_BASE), ("lens", lens, P.COL_LENS),
             ("speaker_standin", spk, P.COL_SPK), ("speaker_gasket_standin", gasket, P.COL_GASKET)] + standins

    # section through the axis and the USB-C mouth (board as one plain green shape)
    cut = section_half()
    sec = [(n + "_section", s.cut(cut), c) for n, s, c in items + [("board", board, (0.10, 0.42, 0.20))]]
    sec = [(n, s, c) for n, s, c in sec if s.Volume > 1e-6]
    P.save("assembly_section", sec, log, folder=P.BUILD)
    # section through clamp C (plane X = its screw axis), to show a clamp
    cx = P.CLAMPS[2][0]
    cut = P.half_space_beyond((cx, 0.0), 1.0, 0.0, 0.0, -20, 60)
    sec = [(n + "_clamp_section", s.cut(cut), c) for n, s, c in items + [("board", board, (0.10, 0.42, 0.20))]]
    sec = [(n, s, c) for n, s, c in sec if s.Volume > 1e-6]
    P.save("assembly_clamp_section", sec, log, folder=P.BUILD)

    doc = App.newDocument("assembly")
    App.ParamGet("User parameter:BaseApp/Preferences/Mod/Import").SetInt("ImportMode", 0)
    before = set(o.Name for o in doc.Objects)
    if App.GuiUp:
        import ImportGui
        ImportGui.insert(P.BOARD_STEP, doc.Name)
    else:
        import Import
        Import.insert(P.BOARD_STEP, doc.Name)
    new = [o for o in doc.Objects if o.Name not in before]
    roots = [o for o in new if not any(p in new for p in o.InList)]
    for o in roots:
        o.Placement = P.board_placement().multiply(o.Placement)
    doc.recompute()
    log("board imported: %d objects, %d root(s)" % (len(new), len(roots)))
    P.save("assembly", items, log, extra_objs=roots, doc=doc)
    if bad:
        raise RuntimeError("fit checks failed")


if not __name__.startswith("cn_"):      # run when FreeCAD opens the file, not when another script loads it
    P.run(main, "assembly")
