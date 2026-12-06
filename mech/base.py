# chat-node BASE plate: closes the shell from below, sits in the rebate of the shell rim, carries the
# speaker (cone down) behind a grille, and stands on three printed feet (MJF PA12, black).
# All dimensions are named parameters in params.py (device frame: mm, Z up, front faces -Y).
import os, sys, math
MECH = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/Users/drewradcliff/repos/chat-node/mech"
sys.path.insert(0, MECH)
import params as P
from params import V, cyl, cone, sector
import Part

C = P.SPK_XY


def snap_arm(a):
    """Post at angle a, tangential arm running counter-clockwise, lip at the free end over the flange."""
    r_in = P.SPK_RING_ID / 2
    zt = P.SNAP_TOP_Z
    zl = P.SPK_FLANGE_TOP_Z                       # lip underside = flange top: holds the gasket at SPK_GASKET_C
    post = sector(C, r_in, r_in + 2 * P.SNAP_ARM_T, a - P.SNAP_POST_A, a, P.BASE_T - 0.1, zt)
    arm = sector(C, r_in, r_in + P.SNAP_ARM_T, a - 0.5, a + P.SNAP_ARM_A, zl, zt)
    lip_r0 = P.SPK_D / 2 - P.SNAP_LIP_IN          # overlaps the nominal flange by SNAP_LIP_IN
    lip = sector(C, lip_r0, r_in + 0.01, a + P.SNAP_ARM_A - P.SNAP_LIP_A, a + P.SNAP_ARM_A, zl, zt)
    # 45 degree lead-in above a short land: the flange pushes the lip out on the way down
    z0 = zl + P.SNAP_LIP_LAND
    lip = lip.cut(cone(C[0], C[1], 2 * lip_r0, z0, 2 * (lip_r0 + (zt + 0.5 - z0)), zt + 0.5))
    return post.fuse(arm).fuse(lip)


def build():
    b = cyl(P.AXIS[0], P.AXIS[1], 2 * P.R_BASE, 0, P.BASE_T)
    b = b.makeChamfer(P.BOTTOM_CHAMFER, P.edges_at_z(b, 0))
    # 45 degree bevel under the back rim: hooks over the shelf in the shell rebate
    hx, r1 = P.R_IN - P.HOOK_CLEAR, P.R_BASE + 1
    prof = Part.Face(Part.makePolygon([V(hx - 1, 0, -1), V(r1, 0, -1), V(r1, 0, r1 - hx), V(hx - 1, 0, -1)]))
    cut = prof.revolve(V(0, 0, 0), V(0, 0, 1), P.HOOK_SPAN + 6)
    cut.rotate(V(0, 0, 0), V(0, 0, 1), P.HOOK_ANGLE - P.HOOK_SPAN / 2 - 3)
    cut.translate(V(P.AXIS[0], P.AXIS[1], 0))
    b = b.cut(cut)
    # thinned under the cone (free air) and the grille
    b = b.cut(cyl(C[0], C[1], P.SPK_OPEN_D, P.BASE_T - P.SPK_RECESS, P.BASE_T + 1))
    for x, y in P.grille_holes():
        b = b.cut(cyl(x, y, P.GRILLE_HOLE_D, -1, P.BASE_T + 1))
    # locating ring, broken where the snap arms flex
    r_in = P.SPK_RING_ID / 2
    ring = cyl(C[0], C[1], P.SPK_RING_ID + 2 * P.SPK_RING_WALL, P.BASE_T - 0.1, P.SPK_RING_TOP_Z)
    ring = ring.cut(cyl(C[0], C[1], P.SPK_RING_ID, 0, 10))
    for a in P.SNAP_ANGLES:
        ring = ring.cut(sector(C, r_in - 1, r_in + 5, a, a + P.SNAP_ARM_A + 3, 0, 10))
    b = b.fuse(ring)
    for a in P.SNAP_ANGLES:
        b = b.fuse(snap_arm(a))
    # countersunk screw holes into the shell bosses
    csk = (P.BASE_CSK_D - P.BASE_SCREW_CLEAR_D) / 2
    for x, y in P.base_screws():
        b = b.cut(cyl(x, y, P.BASE_SCREW_CLEAR_D, -1, P.BASE_T + 1))
        b = b.cut(cone(x, y, P.BASE_CSK_D + 0.2, -0.1, P.BASE_SCREW_CLEAR_D, csk))
    # printed feet with a recess for a stick-on bumper
    for x, y in P.feet():
        f = cyl(x, y, P.FOOT_D, -P.FOOT_H, 0.1)
        f = f.makeChamfer(P.FOOT_CHAMFER, P.edges_at_z(f, -P.FOOT_H))
        f = f.cut(cyl(x, y, P.FOOT_PAD_D, -P.FOOT_H - 1, -P.FOOT_H + P.FOOT_PAD_DEPTH))
        b = b.fuse(f)
    return b.removeSplitter()


def open_area():
    n = len(P.grille_holes())
    return n, n * math.pi * P.GRILLE_HOLE_D ** 2 / 4


def main(log):
    s = build()
    bb = s.BoundBox
    log("base valid:", s.isValid(), "solids:", len(s.Solids), "volume cm3: %.2f" % (s.Volume / 1000))
    log("base box X %.2f..%.2f  Y %.2f..%.2f  Z %.2f..%.2f" % (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax))
    if len(s.Solids) != 1:
        raise RuntimeError("base is not one solid")
    n, a = open_area()
    log("grille: %d holes of %.1f, open area %.0f mm2, plate %.1f thick under the cone"
        % (n, P.GRILLE_HOLE_D, a, P.BASE_T - P.SPK_RECESS))
    arm_len = math.radians(P.SNAP_ARM_A) * (P.SPK_RING_ID / 2 + P.SNAP_ARM_T / 2)
    defl = P.SNAP_LIP_IN + P.SPK_D_TOL / 2
    log("snap arms: length %.1f, thickness %.1f, deflection %.2f -> bending strain %.1f %%"
        % (arm_len, P.SNAP_ARM_T, defl, 100 * 1.5 * P.SNAP_ARM_T * defl / arm_len ** 2))
    P.save("base", [("base", s, P.COL_BASE)], log)
    P.write_fab("base", "Base plate", s, {"process": "mjf", "material": "pa12", "color": "black"}, log)


if not __name__.startswith("cn_"):      # run when FreeCAD opens the file, not when another script loads it
    P.run(main, "base")
