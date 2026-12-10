# chat-node ASSEMBLY: shell, base, LED ring, speaker stand-in, board (board.step), antenna and screws in the
# device frame, plus the fit check (build/assembly.log). Stand-ins (names ending _standin) cover what the board
# STEP lacks or what is off-the-shelf: the JST and U.FL plugs, clamp screws and washers, the FPC antenna. Not a part to order.
# Also writes build/assembly_section.step (cut through the axis and the USB-C mouth) and
# build/assembly_detail.step (close-up wedge through the clamp notch at 30 deg and the LED at 15 deg) for the renders.
import os, sys, math, re
MECH = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/Users/drewradcliff/repos/chat-node/mech"
sys.path.insert(0, MECH)
import params as P
from params import V, common_vol, gap, cyl, box
import FreeCAD as App
import Part

AX, AY = P.AXIS
KICAD_PCB = os.path.join(MECH, "..", "boards", "chat-node", "chat-node.kicad_pcb")   # read only


def board_pads():
    """Component-side copper pads from the board file: [(ref, x, y, half)] in the device frame (rotated pads
    bounded by their larger half-size)."""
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
        fx, fy, rot = map(float, re.search(r'\(translate ([-\d.]+) ([-\d.]+)\)\s*\(rotate ([-\d.]+)\)', b).groups())
        th = math.radians(rot)
        ref = re.search(r'\(property "Reference" "([^"]+)"', b).group(1)
        for pm in re.finditer(r'\(pad "[^"]*" (\w+)', b):
            pb = b[pm.start():pm.start() + 600]
            if not re.search(r'\(layers [^)]*"(F\.Cu|\*\.Cu)"', pb):
                continue
            x, y = map(float, re.search(r'\(at ([-\d.]+) ([-\d.]+)', pb).groups())
            w, h = map(float, re.search(r'\(size ([-\d.]+) ([-\d.]+)\)', pb).groups())
            gx, gy = fx + x * math.cos(th) + y * math.sin(th), fy - x * math.sin(th) + y * math.cos(th)
            out.append((ref, 126 - gx, 100 - gy, max(w, h) / 2))
    return out


def checks(log, shell, base, ring, ring_in, spk, gasket, board):
    bad = []

    def chk(name, vol, limit=1e-4):
        ok = vol <= limit
        log("  %-68s common volume %.4f mm3  %s" % (name, vol, "ok" if ok else "INTERFERENCE"))
        if not ok:
            bad.append(name)

    def need(name, value, minimum, maximum=None, unit="mm"):
        ok = value >= minimum - 1e-6 and (maximum is None or value <= maximum + 1e-6)
        rng = "need %.2f" % minimum if maximum is None else "need %.2f..%.2f" % (minimum, maximum)
        log("  %-68s %.2f %s (%s)  %s" % (name, value, unit, rng, "ok" if ok else "OUT OF RANGE"))
        if not ok:
            bad.append(name)

    def info(name, value, note="", unit="mm"):
        log("  %-68s %.2f %s  %s" % (name, value, unit, note))

    body = max(board.Solids, key=lambda s: s.Volume)
    parts = [s for s in board.Solids if not s.isSame(body)]
    comps = Part.makeCompound(parts)
    can = max(parts, key=lambda s: s.Volume if s.BoundBox.XLength > 15 else 0)    # module shield can
    leds = [s for s in parts if abs(math.hypot(s.BoundBox.Center.x, s.BoundBox.Center.y) - P.LED_R) < 1.0
            and s.BoundBox.ZMax > P.BOARD_BACK_Z - 1.0 and max(s.BoundBox.XLength, s.BoundBox.YLength) < 4.0]
    bb, cb = body.BoundBox, can.BoundBox
    log("board body: X %.2f..%.2f Y %.2f..%.2f Z %.2f..%.2f; module can Z %.2f..%.2f; %d LED bodies in their slots"
        % (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax, cb.ZMin, cb.ZMax, len(leds)))
    zb = P.BOARD_BACK_Z
    jst, ufl, legs = P.jst_plug(), P.ufl_plug(), P.usb_legs()
    washers, cscrews, ant = P.clamp_washers(), P.clamp_screws(), P.antenna_fpc()
    swashers, sscrews = P.spk_washers(), P.spk_screws()
    extras = Part.makeCompound([jst, ufl, legs])
    SI = "stand-ins (JST plug, U.FL plug, USB legs)"

    log("INTERFERENCE (every pair)")
    named = [("shell", shell), ("base", base), ("LED ring", ring), ("board (STEP)", board), (SI, extras),
             ("speaker", spk), ("speaker gasket", gasket), ("clamp washers", washers), ("clamp screws", cscrews),
             ("antenna FPC", ant), ("speaker washers", swashers), ("speaker screws", sscrews)]
    skip = [{"board (STEP)", SI}, {"clamp washers", "clamp screws"}, {"clamp screws", "shell"},
            {"speaker washers", "speaker screws"}, {"speaker screws", "base"}]
    for i in range(len(named)):
        for j in range(i + 1, len(named)):
            (na, a), (nb, b) = named[i], named[j]
            if {na, nb} in skip:
                continue
            chk("%s vs %s" % (na, nb), common_vol(a, b))
    threads = Part.makeCompound([cyl(x, y, 2.01, 0, P.LID_TOP_Z - P.CLAMP_SKIN) for x, y in P.notches()])
    chk("clamp screws vs shell, outside the thread they form", common_vol(cscrews, shell.cut(threads)))
    sthreads = Part.makeCompound([cyl(x, y, 2.01, 0, 10) for x, y in P.spk_screw_xy()])
    chk("speaker screws vs base, outside the thread they form", common_vol(sscrews, base.cut(sthreads)))
    chk("LED ring at its drop-in angle vs shell (before the twist)", common_vol(ring_in, shell))

    log("BOARD AND LID")
    walls = shell.cut(box(-60, 60, -60, 60, zb - 0.01, 40))
    need("board edge to the shell below the lid (the board drops in from below)", gap(body, walls), 0.2)
    info("board back to the lid underside", gap(body, shell.common(box(-60, 60, -60, 60, zb - 0.01, 40))),
         "(touching: the whole lid is the board's land)")
    slab = Part.makeCompound([cyl(x, y, d, zb, zb + 0.15) for (x, y), d, _ in P.TOUCH_PADS])
    cover = common_vol(shell, slab) / slab.Volume
    need("lid within 0.15 of the board over all three touch pads", 100 * cover, 99.9, unit="%")
    need("lid thickness over the touch pads (max)", P.LID_T, 0.0, 2.7)
    info("lid thickness under the centre dish and the - / + marks", P.LID_T - max(P.DISH, P.MARK_D))
    need("USB-C shield legs to their pockets", gap(legs, shell), 0.2)
    need("lowest board part (JST plug) to the base", gap(jst, base), 1.0)
    chk("RESET (SW2) and BOOT (SW3) straight below, base off (vs shell)", common_vol(P.tact_reach(), shell))
    for n, (x, y) in P.TACT.items():
        log("  %s at device (%.2f, %.2f) = KiCad (%.2f, %.2f), %.1f mm from the axis"
            % (n, x, y, 126 - x, 100 - y, math.hypot(x, y)))

    log("BOARD CLAMPS (M2 x %.0f thread-forming pan head + %.0f x %.1f washer, from below, at the notches)"
        % (P.CLAMP_SCREW_L, P.CLAMP_WASHER_D, P.CLAMP_WASHER_T))
    zw, zh, zt = P.clamp_screw_z()
    zf = P.clamp_boss_z()
    need("thread engagement in the boss and lid (tip %.2f - boss face %.2f)" % (zt, zf), zt - zf, 3.0)
    need("screw tip below the pilot bottom", P.LID_TOP_Z - P.CLAMP_SKIN - zt, 0.1)
    need("wall left behind the washer grooves",
         P.R_OUT - (P.NOTCH_R + P.CLAMP_WASHER_D / 2 + P.CLAMP_GROOVE_CLEAR), 1.0)
    need("pilot hole to the LED ring groove (radial wall)",
         P.NOTCH_R - P.CLAMP_PILOT_D / 2 - (P.RING_R1 + P.RING_CLEAR), 0.8)
    pl = board_pads()
    for a, (x, y) in zip(P.NOTCH_ANGLES, P.notches()):
        w = cyl(x, y, P.CLAMP_WASHER_D, zw, P.BOARD_COMP_Z)
        reach = w.fuse(cyl(x, y, P.CLAMP_HEAD_D, zh, zw))
        area = common_vol(cyl(x, y, P.CLAMP_WASHER_D, zb - 1.0, zb - 0.5), body) / 0.5
        log("  clamp at %3.0f deg: screw at device (%.2f, %.2f) = KiCad (%.2f, %.2f); washer bears %.2f mm beyond the "
            "notch edge (notch r %.1f), on %.1f mm2 of board"
            % (a, x, y, 126 - x, 100 - y, P.CLAMP_WASHER_D / 2 - P.NOTCH_RAD, P.NOTCH_RAD, area))
        boss = cyl(x, y, P.CLAMP_BOSS_D, zb - 1.0, zb - 0.5)
        need("    boss to the notch edge, measured on the board STEP (nominal %.2f)"
             % (P.NOTCH_RAD - P.CLAMP_BOSS_D / 2), gap(boss, body), 0.15)
        need("    washer + head to the board parts (STEP)", gap(reach, comps), 0.5)
        dp, refp = min(((max(math.hypot(px - x, py - y) - h, 0) - P.CLAMP_WASHER_D / 2), r) for r, px, py, h in pl)
        need("    washer to the nearest component-side pad (%s)" % refp, dp, 0.5)
        need("    washer to its boss face (it bears on the board)", gap(w, shell), P.CLAMP_FACE_GAP - 0.01)
        chk("    washer and driver path straight up from below (vs shell)",
            common_vol(cyl(x, y, P.CLAMP_WASHER_D + 0.2, -5, zw), shell))
    log("  the notch bosses also locate the board in rotation and take the USB-C plug force")

    log("LED RING")
    need("ring top flush with the lid top", abs(ring.BoundBox.ZMax - P.LID_TOP_Z), 0.0, 0.01)
    need("ring radial clearance in its groove (each side)", P.RING_CLEAR, 0.2)
    info("ring to shell", gap(ring, shell), "(the ring rests on the groove floor)")
    need("ring pegs to the board (inside its LED slots)", gap(ring, body), 0.2)
    if leds:
        need("ring pegs to the LED bodies below them", min(gap(ring, s) for s in leds), 0.2)
    log("  ring %.1f wide (r %.1f..%.1f) over slots r %.2f..%.2f; a %.1f x %.1f light peg ends %.2f above each LED"
        % (P.RING_R1 - P.RING_R0, P.RING_R0, P.RING_R1, P.LED_R - P.LED_SLOT_RAD / 2, P.LED_R + P.LED_SLOT_RAD / 2,
           P.PEG_RAD, P.PEG_TAN, P.PEG_BOTTOM_Z - (zb - P.LED_TOP_BELOW_BACK)))
    log("  held: each bayonet foot laps %.2f mm under the floor after a %.2f deg twist; the pegs in the board slots "
        "(%.2f mm play each way) stop it turning back; keyed by the irregular LED spacing"
        % (P.FOOT_TAN - P.KEY_CLEAR, math.degrees(P.TWIST / P.LED_R), (P.LED_SLOT_TAN - P.PEG_TAN - P.FOOT_TAN) / 2))

    log("MICROPHONES")
    for mx, my in P.MIC_XY:
        need("mic port (%.1f, %.1f): lid wall between port and ring groove" % (mx, my),
             (P.RING_R0 - P.RING_CLEAR) - (math.hypot(mx, my) + P.MIC_HOLE_D / 2 + P.MIC_CHAMFER), 0.5)
        info("  port edge to the ring's inner edge", P.RING_R0 - (math.hypot(mx, my) + P.MIC_HOLE_D / 2))
        info("  port to the nearest LED", min(math.hypot(mx - P.LED_R * math.cos(math.radians(a)),
                                                         my - P.LED_R * math.sin(math.radians(a))) for a in P.LED_ANGLES))
    log("  port %.1f with a %.1f top chamfer; foam ring %.1f/%.1f x %.1f in a %.1f x %.1f recess (squeezed to %.1f): "
        "seals the port path from the speaker's back volume and from stray LED light"
        % (P.MIC_HOLE_D, P.MIC_CHAMFER, *P.MIC_FOAM, P.MIC_RECESS_D, P.MIC_RECESS, P.MIC_RECESS))

    log("SPEAKER (centre at device (%.2f, %.2f): %.1f mm off the axis, away from the JST plug)" % (P.SPK_XY[0], P.SPK_XY[1], P.SPK_SHIFT))
    need("JST plug to the speaker", gap(jst, spk), 1.0)
    need("module shield can to the speaker", gap(can, spk), 1.0)
    need("U.FL plug to the speaker", gap(ufl, spk), 1.0)
    need("all board parts (STEP) to the speaker", gap(comps, spk), 1.0)
    need("speaker to shell", gap(spk, shell), 1.0)
    need("speaker rim to the locating ring (radial, nominal)", (P.SPK_RING_ID - P.SPK_D) / 2, 0.15)
    log("  held by %d x M2 x %.0f thread-forming screws + %.0f x %.1f washers (the board clamp hardware) in posts on the "
        "locating ring" % (len(P.SPK_SCREW_ANGLES), P.CLAMP_SCREW_L, P.CLAMP_WASHER_D, P.CLAMP_WASHER_T))
    z0, z1, zh, zt = P.spk_screw_z()
    lap = P.CLAMP_WASHER_D / 2 - (P.SPK_SCREW_R - P.SPK_D / 2)
    need("washer lap over the flange (nominal)", lap, 0.8)
    need("washer lap, smallest flange pushed fully away from the screw", lap - (P.SPK_RING_ID - P.SPK_D) / 2 - P.SPK_D_TOL / 2, 0.5)
    need("washer to the speaker basket above the flange (radial)", P.SPK_SCREW_R - P.CLAMP_WASHER_D / 2 - P.SPK_BASKET_D / 2, 0.3)
    need("screw shank to the largest flange (radial)", P.SPK_SCREW_R - 1.0 - (P.SPK_D + P.SPK_D_TOL) / 2, 0.5)
    need("thread engagement in the post and base (post top %.2f - tip %.2f)" % (P.spk_post_top_z(), zt),
         P.spk_post_top_z() - zt, 3.0)
    need("screw tip above the pilot bottom", zt - P.SPK_PILOT_SKIN, 0.1)
    need("base left under the pilot", P.SPK_PILOT_SKIN, 0.8)
    need("pilot wall to the locating bore", P.SPK_SCREW_R - P.CLAMP_PILOT_D / 2 - P.SPK_RING_ID / 2, 0.8)
    need("washer to its post (it bears on the flange; gasket %.1f -> %.1f)" % (P.SPK_GASKET_T, P.SPK_GASKET_C),
         gap(swashers, base), P.SPK_POST_GAP - 0.01)
    need("screw heads to the board parts and plugs", gap(sscrews, Part.makeCompound([comps, jst, ufl])), 2.0)
    need("screws and washers to the shell", gap(Part.makeCompound([sscrews, swashers]), shell), 1.0)
    need("screws and washers to the antenna", gap(Part.makeCompound([sscrews, swashers]), ant), 5.0)
    bm = P.load("base")
    n, a = bm.open_area()
    need("grille open area (old lid grille 381.8)", a, 381.7, unit="mm2")

    log("ANTENNA (MyAntenna AIWF022: 40 x 8 x 0.2 FPC, IPEX 1, 110 mm cable)")
    a0, a1 = P.antenna_span()
    log("  on the wall from %.1f to %.1f deg, Z %.1f..%.1f, in a %.1f deep seat (follows the wall, r %.1f)"
        % (a0, a1, P.ANT_Z0, P.ANT_Z0 + P.ANT_W, P.ANT_POCKET, P.R_IN + P.ANT_POCKET))
    need("antenna to the speaker metal", gap(ant, spk), P.ANT_SPK_MIN)
    need("antenna to the clamp screws and washers", gap(ant, Part.makeCompound([cscrews, washers])), 5.0)
    need("antenna to the USB-C receptacle", gap(ant, P.usb_receptacle()), 15.0)
    info("antenna to the board", gap(ant, board))
    ux, uy = P.UFL_XY
    end = (P.R_IN * math.cos(math.radians(a0)), P.R_IN * math.sin(math.radians(a0)))
    cable = math.hypot(ux - end[0], uy - end[1]) + (P.BOARD_COMP_Z - 2.0) - (P.ANT_Z0 + P.ANT_W / 2)
    log("  cable: U.FL at (%.1f, %.1f) out to the wall at %.0f deg and down to the feed: about %.0f of its 110 mm"
        % (ux, uy, a0, cable))

    log("BASE / SHELL")
    info("base to shell", gap(base, shell), "(seated on the wall's bottom face; detent lips rest on the beads)")
    l, t, d, e = bm.detent_numbers()
    need("detent arm bending strain when clicking in", e, 0.0, 3.0, unit="%")
    need("gap under the base (printed feet, no pads)", P.FOOT_H, 4.0)
    log("ENVELOPE: diameter %.1f, body height %.1f, standing %.1f (with bumpers %.1f); axis = board centre = KiCad "
        "(126, 100)" % (2 * P.R_OUT, P.LID_TOP_Z, P.LID_TOP_Z + P.FOOT_H,
                        P.LID_TOP_Z + P.FOOT_H - P.FOOT_PAD_DEPTH + P.FOOT_PAD_H))
    log("RESULT: " + ("all checks pass" if not bad else "FAILED: " + "; ".join(bad)))
    return bad


def cut_save(name, items, board, cut, log):
    sec = [(n + "_cut", s.cut(cut), c) for n, s, c in items + [("board", board, (0.10, 0.42, 0.20))]]
    sec = [(n, s, c) for n, s, c in sec if s.Volume > 1e-6]
    P.save(name, sec, log, folder=P.BUILD)


def main(log):
    shell = P.load("shell").build()
    base = P.load("base").build()
    rm = P.load("ring")
    ring, ring_in = rm.build(), rm.build(inserted=True)
    spk, gasket = P.load("speaker_standin").build()
    board = P.load_board()
    for n, s in (("shell", shell), ("base", base), ("ring", ring), ("speaker", spk), ("gasket", gasket)):
        if not s.isValid():
            raise RuntimeError(n + " is not valid")

    bad = checks(log, shell, base, ring, ring_in, spk, gasket, board)

    items = [("shell", shell, P.COL_SHELL), ("base", base, P.COL_BASE), ("ring", ring, P.COL_RING),
             ("speaker_standin", spk, P.COL_SPK), ("speaker_gasket_standin", gasket, P.COL_GASKET),
             ("jst_plug_standin", P.jst_plug(), P.COL_CONN), ("ufl_plug_standin", P.ufl_plug(), P.COL_METAL),
             ("clamp_screws_standin", P.clamp_screws(), P.COL_METAL),
             ("clamp_washers_standin", P.clamp_washers(), P.COL_METAL),
             ("speaker_screws_standin", P.spk_screws(), P.COL_METAL),
             ("speaker_washers_standin", P.spk_washers(), P.COL_METAL),
             ("antenna_standin", P.antenna_fpc(), P.COL_ANT)]
    cut_save("assembly_section", items, board, P.half_space_beyond(P.AXIS, 1.0, 0.0, 0.0, -20, 60), log)
    # close-up wedge from 8 to 30 deg (cut through the clamp at 30 deg; holds the LED at 15 deg and its ring peg)
    # and a second wedge cut through the LED at 15 deg. Each wedge is turned so its cut face looks at -Y ("back"
    # view) and the two are set side by side: clamp on the left, LED on the right.
    sec = []
    for tag, a1, dx in (("clamp", P.NOTCH_ANGLES[0], -2.0), ("led", 15.0, 18.0)):
        keep = P.sector(P.AXIS, 18.0, 37.0, a1 - 20.0, a1, -10, 40)
        for n, s, c in items + [("board", board, (0.10, 0.42, 0.20))]:
            k = s.common(keep)
            if k.Volume > 1e-6:
                k.rotate(V(0, 0, 0), V(0, 0, 1), -a1)
                k.translate(V(dx, 0, 0))
                sec.append(("%s_%s" % (tag, n), k, c))
    P.save("assembly_detail", sec, log, folder=P.BUILD)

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
