# chat-node SHELL: round wall plus flat lid in one piece (MJF PA12, black).
# The board hangs under the lid (lands at the three screw holes), the lens sits in the centre hole
# with its flange trapped in a counterbore under the lid, the base plate closes it from below.
# All dimensions are named parameters in params.py (device frame: mm, Z up, front faces -Y).
import os, sys, math
MECH = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/Users/drewradcliff/repos/chat-node/mech"
sys.path.insert(0, MECH)
import params as P
from params import V, box, cyl, cone
import Part

AX, AY = P.AXIS


def lens_counterbore():
    """The pocket under the lid that takes the lens flange: round, with a flat towards the mic."""
    ux, uy, _ = P.mic_dir()
    cb = cyl(AX, AY, P.LENS_CB_D, P.CEIL_Z - 0.5, P.LENS_CB_TOP_Z)
    return cb.cut(P.half_space_beyond(P.AXIS, ux, uy, P.LENS_CB_FLAT, P.CEIL_Z - 1, P.LENS_CB_TOP_Z + 1))


def inner_features():
    """Everything that hangs from the lid or stands on the wall, before clipping to the cavity."""
    f = []
    # local flat on the inside of the round wall at the USB-C mouth
    f.append(box(-50, 50, P.USB_FLAT_Y, 60, P.USB_FLAT_Z0, P.CEIL_Z + 0.5))
    # lands at the three mounting holes, printed locating pins in two of them
    for i, (x, y) in enumerate(P.PCB_HOLES):
        f.append(cyl(x, y, P.PCB_LAND_D, P.BOARD_BACK_Z, P.CEIL_Z + 0.5))
        if i in P.PIN_HOLES:
            z0, c = P.BOARD_BACK_Z - P.PIN_LEN, P.PIN_TIP_CHAMFER
            pin = cyl(x, y, P.PIN_D, z0 + c, P.BOARD_BACK_Z + 0.01).fuse(cone(x, y, P.PIN_D - 2 * c, z0, P.PIN_D, z0 + c))
            f.append(pin)
    # board clamps: land over the board edge, stub boss beside it (cut back 0.25 from the board edge)
    for x, y, (nx, ny) in P.CLAMPS:
        f.append(cyl(x, y, P.CLAMP_LAND_D, P.BOARD_BACK_Z, P.CEIL_Z + 0.5))
        boss = cyl(x, y, P.CLAMP_BOSS_D, P.clamp_boss_z(), P.CEIL_Z + 0.5)
        d = P.CLAMP_OFF - P.RIB_CLEAR                     # screw axis to the cut, towards the board
        boss = boss.cut(P.half_space_beyond((x, y), -nx, -ny, d, 0, 40))
        f.append(boss)
    # base screw bosses: full-height columns tied into the wall by a radial web
    for a, (x, y) in zip(P.BASE_SCREW_ANGLES, P.base_screws()):
        f.append(cyl(x, y, P.BASE_BOSS_D, P.BASE_T, P.CEIL_Z + 0.5))
        f.append(P.radial_box(P.AXIS, a, P.BASE_SCREW_R, P.R_IN + 1, P.BASE_BOSS_D, P.BASE_T, P.CEIL_Z + 0.5))
    # board locating ribs: a stop at the front edge (takes the plug insertion force) and two ribs
    # either side of the USB tab
    c = P.RIB_CLEAR
    f.append(box(P.FRONT_RIB_X[0], P.FRONT_RIB_X[1], P.BOARD_Y0 - c - P.RIB_T, P.BOARD_Y0 - c,
                 P.RIB_BOTTOM_Z, P.CEIL_Z + 0.5))
    for x0, x1 in ((P.TAB_X0 - c - P.RIB_T, P.TAB_X0 - c), (P.TAB_X1 + c, P.TAB_X1 + c + P.RIB_T)):
        f.append(box(x0, x1, P.TAB_RIB_Y0, 60, P.RIB_BOTTOM_Z, P.CEIL_Z + 0.5))
    return f


def hook_shelf():
    """45 degree shelf in the rebate at the back: the base plate's bevelled edge rests on it."""
    r, h = P.R_IN, P.HOOK_SIZE
    prof = Part.Face(Part.makePolygon([V(r, 0, 0), V(r + h + 0.2, 0, 0), V(r + h + 0.2, 0, h), V(r + h, 0, h), V(r, 0, 0)]))
    sh = prof.revolve(V(0, 0, 0), V(0, 0, 1), P.HOOK_SPAN)
    sh.rotate(V(0, 0, 0), V(0, 0, 1), P.HOOK_ANGLE - P.HOOK_SPAN / 2)
    sh.translate(V(AX, AY, 0))
    return sh


def usb_opening():
    y_in = P.USB_FLAT_Y - 1
    o = Part.Face(P.rrect_xz(P.USB_X, P.USB_Z, P.USB_OPEN_W, P.USB_OPEN_H, P.USB_OPEN_R, y_in)).extrude(V(0, 20, 0))
    return o


def build():
    H = P.LID_TOP_Z
    body = cyl(AX, AY, 2 * P.R_OUT, 0, H)
    body = body.makeFillet(P.TOP_FILLET, P.edges_at_z(body, H))
    body = body.makeChamfer(P.BOTTOM_CHAMFER, P.edges_at_z(body, 0))
    body = body.cut(cyl(AX, AY, 2 * P.R_IN, -1, P.CEIL_Z))
    body = body.cut(cyl(AX, AY, 2 * P.R_REBATE, -1, P.BASE_T))

    clip = cyl(AX, AY, 2 * P.R_IN + 1.0, P.BASE_T, P.CEIL_Z + 0.5)
    for feat in inner_features():
        v0 = body.Volume
        body = body.fuse(feat.common(clip))
        if body.Volume < v0 - 1e-6:
            raise RuntimeError("fusing an inner feature failed")

    cuts = []
    # lens: hole, counterbore for the flange, small chamfer on top
    cuts.append(cyl(AX, AY, P.LENS_HOLE_D, P.CEIL_Z - 1, H + 1))
    cuts.append(lens_counterbore())
    c = P.LID_HOLE_TOP_CHAMFER
    cuts.append(cone(AX, AY, P.LENS_HOLE_D, H - c, P.LENS_HOLE_D + 2 * c + 0.2, H + 0.1))
    # microphone: straight port, countersink on top, recess for the foam ring underneath
    mx, my = P.MIC_XY
    cuts.append(cyl(mx, my, P.MIC_HOLE_D, P.BOARD_BACK_Z - 1, H + 1))
    cuts.append(cone(mx, my, P.MIC_HOLE_D, H - P.MIC_CSK, P.MIC_HOLE_D + 2 * P.MIC_CSK + 0.2, H + 0.1))
    cuts.append(cyl(mx, my, P.MIC_RECESS_D, P.CEIL_Z - 1, P.CEIL_Z + P.MIC_RECESS))
    # pockets for the USB-C shield legs sticking out of the board back
    w = P.USB_LEG_POCKET_W
    for x in sorted(set(x for x, _ in P.USB_LEGS)):
        cuts.append(P.prism(x - w / 2, x + w / 2, P.USB_LEG_POCKET_Y0, P.USB_LEG_POCKET_Y1, w / 2 - 0.01,
                            P.CEIL_Z - 1, P.USB_LEG_POCKET_TOP))
    # pilot holes
    for x, y, _ in P.CLAMPS:
        cuts.append(cyl(x, y, P.CLAMP_PILOT_D, P.clamp_boss_z() - 1, P.LID_TOP_Z - P.CLAMP_SKIN))
    for x, y in P.base_screws():
        cuts.append(cyl(x, y, P.BASE_PILOT_D, P.BASE_T - 1, P.BASE_T + P.BASE_PILOT_DEPTH))
    # USB-C opening through the round wall
    cuts.append(usb_opening())
    for cu in cuts:
        body = body.cut(cu)
    body = body.fuse(hook_shelf()).removeSplitter()

    # chamfer the outside edge of the USB opening (edges on the outer cylinder inside the opening box)
    ch = P.USB_OPEN_CHAMFER
    hw, hh = P.USB_OPEN_W / 2 + 0.01, P.USB_OPEN_H / 2 + 0.01
    sel = []
    for e in body.Edges:
        bb = e.BoundBox
        if (bb.XMin > P.USB_X - hw and bb.XMax < P.USB_X + hw and bb.ZMin > P.USB_Z - hh and bb.ZMax < P.USB_Z + hh
                and bb.YMin > P.USB_FLAT_Y + 1.0
                and all(abs(math.hypot(v.X - AX, v.Y - AY) - P.R_OUT) < 1e-3 for v in e.Vertexes)):
            sel.append(e)
    try:
        body = body.makeChamfer(ch, sel)
    except Exception as ex:
        print("USB opening chamfer failed:", ex)
    return body.removeSplitter()


def main(log):
    s = build()
    log("shell valid:", s.isValid(), "solids:", len(s.Solids), "volume cm3: %.2f" % (s.Volume / 1000))
    bb = s.BoundBox
    log("shell box X %.2f..%.2f  Y %.2f..%.2f  Z %.2f..%.2f" % (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax))
    if len(s.Solids) != 1:
        raise RuntimeError("shell is not one solid")
    log("outer diameter %.1f, height %.1f, axis device (%.1f, %.1f) = KiCad (%.1f, %.1f)"
        % (2 * P.R_OUT, P.LID_TOP_Z, AX, AY, 130 - AX, 100 - AY))
    log("mic tube: %.2f long (hole %.1f, countersink %.1f), foam recess %.1f x %.1f"
        % (P.LID_TOP_Z - P.MIC_CSK - P.CEIL_Z - P.MIC_RECESS, P.MIC_HOLE_D, P.MIC_CSK, P.MIC_RECESS_D, P.MIC_RECESS))
    log("clamp bosses: face Z %.2f, pilot %.1f x %.2f deep, %.1f of lid over it; over the lens flange: %.2f; "
        "over the USB leg pockets: %.2f"
        % (P.clamp_boss_z(), P.CLAMP_PILOT_D, P.LID_TOP_Z - P.CLAMP_SKIN - P.clamp_boss_z(), P.CLAMP_SKIN,
           P.LID_TOP_Z - P.LENS_CB_TOP_Z,
           P.LID_TOP_Z - P.USB_LEG_POCKET_TOP))
    P.save("shell", [("shell", s, P.COL_SHELL)], log)
    P.write_fab("shell", "Shell", s, {"process": "mjf", "material": "pa12", "color": "black"}, log)


if not __name__.startswith("cn_"):      # run when FreeCAD opens the file, not when another script loads it
    P.run(main, "shell")
