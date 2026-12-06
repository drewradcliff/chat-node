# chat-node LENS: fixed translucent disc in the centre of the lid (SLA clear resin, translucent).
# Flush with the lid top, rests on the board back over the touch pad; its flange is trapped between
# the counterbore under the lid and the board, so it can neither be pushed in nor pulled out.
# The status LED shines through a small dimple in its underside. Does not move.
# All dimensions are named parameters in params.py (device frame: mm, Z up, front faces -Y).
import os, sys, math
MECH = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/Users/drewradcliff/repos/chat-node/mech"
sys.path.insert(0, MECH)
import params as P
from params import V, cyl
import Part

AX, AY = P.AXIS


def build():
    zb, zt = P.BOARD_BACK_Z, P.LID_TOP_Z
    body = cyl(AX, AY, P.LENS_D, zb, zt)
    body = body.makeChamfer(P.LENS_TOP_CHAMFER, P.edges_at_z(body, zt))
    ux, uy, _ = P.mic_dir()
    fl = cyl(AX, AY, P.LENS_FLANGE_D, zb, P.LENS_FLANGE_TOP_Z)
    fl = fl.cut(P.half_space_beyond(P.AXIS, ux, uy, P.LENS_FLAT, zb - 1, zt + 1))
    s = body.fuse(fl)
    # shallow spherical finger dish
    c, h = P.LENS_DISH_D / 2, P.LENS_DISH
    R = (c * c + h * h) / (2 * h)
    s = s.cut(Part.makeSphere(R, V(AX, AY, zt - h + R)))
    # light-spreading dimple over the LED slot (underside)
    c, h = P.LED_DIMPLE_D / 2, P.LED_DIMPLE
    R = (c * c + h * h) / (2 * h)
    s = s.cut(Part.makeSphere(R, V(P.LED_XY[0], P.LED_XY[1], zb + h - R)))
    return s.removeSplitter()


def thickness_over_pad():
    """(min, max) lens thickness over the touch pad, from the dish geometry."""
    c, h = P.LENS_DISH_D / 2, P.LENS_DISH
    R = (c * c + h * h) / (2 * h)
    full = P.LID_TOP_Z - P.BOARD_BACK_Z
    d = math.hypot(P.TOUCH_XY[0] - AX, P.TOUCH_XY[1] - AY)
    rmin = max(0.0, d - P.TOUCH_D / 2)
    dish = lambda r: max(0.0, h - (R - math.sqrt(R * R - r * r))) if r < c else 0.0
    return full - dish(rmin), full - dish(min(c, d + P.TOUCH_D / 2))


def main(log):
    s = build()
    bb = s.BoundBox
    log("lens valid:", s.isValid(), "solids:", len(s.Solids), "volume cm3: %.3f" % (s.Volume / 1000))
    log("lens box X %.2f..%.2f  Y %.2f..%.2f  Z %.2f..%.2f" % (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax))
    if len(s.Solids) != 1:
        raise RuntimeError("lens is not one solid")
    t0, t1 = thickness_over_pad()
    log("thickness over the touch pad: %.2f .. %.2f (rim %.2f, dish %.2f deep, %.0f wide)"
        % (t0, t1, P.LID_TOP_Z - P.BOARD_BACK_Z, P.LENS_DISH, P.LENS_DISH_D))
    P.save("lens", [("lens", s, P.COL_LENS)], log)
    P.write_fab("lens", "Lens", s, {"process": "sla", "material": "clear_resin", "color": "translucent"}, log)


if not __name__.startswith("cn_"):      # run when FreeCAD opens the file, not when another script loads it
    P.run(main, "lens")
