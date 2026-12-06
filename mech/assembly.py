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

AX, AY = P.AXIS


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
    extras = Part.makeCompound([usb, legs, P.jst_plug(), P.tact_switches(), P.pcb_screws()])
    zb = P.BOARD_BACK_Z

    log("INTERFERENCE (every pair)")
    named = [("shell", shell), ("base", base), ("lens", lens), ("board (STEP)", board),
             ("board stand-ins (USB, legs, JST plug, tacts, M2 screws)", extras),
             ("speaker", spk), ("speaker gasket", gasket)]
    for i in range(len(named)):
        for j in range(i + 1, len(named)):
            (na, a), (nb, b) = named[i], named[j]
            if {na, nb} == {"board (STEP)", "board stand-ins (USB, legs, JST plug, tacts, M2 screws)"}:
                continue
            if "M2 screws" in na + nb and "shell" in (na, nb):
                continue                              # the screws thread into the shell: checked below
            chk("%s vs %s" % (na, nb), common_vol(a, b))
    chk("board stand-ins without screws vs shell",
        common_vol(Part.makeCompound([usb, legs, P.jst_plug(), P.tact_switches()]), shell))
    pilots = Part.makeCompound([cyl(x, y, P.PCB_PILOT_D, zb - 0.01, zb + P.PCB_PILOT_DEPTH) for x, y in P.PCB_HOLES])
    shanks = Part.makeCompound([cyl(x, y, 2.0, zb, P.BOARD_COMP_Z + P.PCB_SCREW_L) for x, y in P.PCB_HOLES])
    need("M2 x %.0f screw tip below the pilot bottom" % P.PCB_SCREW_L,
         zb + P.PCB_PILOT_DEPTH - (P.BOARD_COMP_Z + P.PCB_SCREW_L), 0.2)
    log("  M2 thread engagement in the shell: %.2f mm; lid left over the pilot: %.2f mm"
        % (P.BOARD_COMP_Z + P.PCB_SCREW_L - zb, P.LID_TOP_Z - zb - P.PCB_PILOT_DEPTH))

    log("BOARD")
    walls = shell.cut(box(-60, 60, -60, 60, zb - 0.01, 40))
    need("PCB outline to the walls and locating ribs", gap(body, walls), 0.2)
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
    need("lens flange to the nearest PCB land", min(gap(lens, cyl(x, y, P.PCB_LAND_D, zb, P.CEIL_Z)) for x, y in P.PCB_HOLES), 1.0)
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
    info("snap-arm lips to the flange top", gap(spk, base), "(lips hold the flange; gasket %.1f -> %.1f)"
         % (P.SPK_GASKET_T, P.SPK_GASKET_C))
    log("  free air in front of the cone: %.2f mm (gasket %.1f + base recess %.1f)"
        % (P.SPK_GASKET_C + P.SPK_RECESS, P.SPK_GASKET_C, P.SPK_RECESS))
    bm = P.load("base")
    n, a = bm.open_area()
    old = 62 * math.pi * 2.8 ** 2 / 4                 # old lid grille: 62 holes of 2.8
    need("grille open area, mm2 (old lid grille %.1f)" % old, a, old)
    tab = (AX + math.cos(math.radians(P.SPK_TAB_ANGLE)) * P.SPK_D / 2, AY)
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
    for i, (x, y) in enumerate(P.PCB_HOLES):
        scr = cyl(x, y, P.M2_HEAD_D, P.BOARD_COMP_Z - P.M2_HEAD_H, P.BOARD_COMP_Z + P.PCB_SCREW_L)
        need("antenna to PCB screw H%d (metal)" % (i + 1), gap(ant, scr), P.ANT_METAL_MIN)
    d = gap(ant, spk)
    log("  %-60s %.2f mm (goal %.2f: NOT met, the 40 mm speaker sits under the board in a %.0f mm puck)"
        % ("antenna to speaker (metal)", d, P.ANT_METAL_MIN, 2 * P.R_OUT))
    mag = cyl(P.SPK_XY[0], P.SPK_XY[1], P.SPK_MAGNET_D, P.SPK_BASKET_TOP_Z, P.SPK_BACK_Z)
    fl = cyl(P.SPK_XY[0], P.SPK_XY[1], P.SPK_D, P.SPK_FRONT_Z, P.SPK_FLANGE_TOP_Z)
    log("  %-60s %.2f mm; to the flange %.2f mm" % ("  of which: antenna to the magnet", gap(ant, mag), gap(ant, fl)))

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
                ("pcb_screws_standin", P.pcb_screws(), P.COL_METAL),
                ("base_screws_standin", P.base_screw_solids(), P.COL_METAL)]
    items = [("shell", shell, P.COL_SHELL), ("base", base, P.COL_BASE), ("lens", lens, P.COL_LENS),
             ("speaker_standin", spk, P.COL_SPK), ("speaker_gasket_standin", gasket, P.COL_GASKET)] + standins

    # section through the axis and the USB-C mouth (board as one plain green shape)
    cut = section_half()
    sec = [(n + "_section", s.cut(cut), c) for n, s, c in items + [("board", board, (0.10, 0.42, 0.20))]]
    sec = [(n, s, c) for n, s, c in sec if s.Volume > 1e-6]
    P.save("assembly_section", sec, log, folder=P.BUILD)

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
