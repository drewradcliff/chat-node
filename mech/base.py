# chat-node BASE plate: closes the shell from below and clicks in with four detent arms over beads on the
# wall (pull to remove), carries the speaker (cone down) in a locating ring with three snap arms, fires it
# through a grille, and stands on three printed feet (MJF PA12, black). Three tongues rise into the clamp
# washer grooves of the wall: they key the base and close the grooves.
# All dimensions are named parameters in params.py (device frame: mm, Z up, front faces -Y).
import os, sys, math
MECH = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/Users/drewradcliff/repos/chat-node/mech"
sys.path.insert(0, MECH)
import params as P
from params import V, cyl, cone, sector
import Part

C = P.SPK_XY


def snap_arm(a):
    """Speaker snap: post at angle a, tangential arm counter-clockwise, lip at the free end over the flange."""
    r_in = P.SPK_RING_ID / 2
    zt, zl = P.SNAP_TOP_Z, P.SPK_FLANGE_TOP_Z
    post = sector(C, r_in, r_in + 2 * P.SNAP_ARM_T, a - P.SNAP_POST_A, a, P.BASE_T - 0.1, zt)
    arm = sector(C, r_in, r_in + P.SNAP_ARM_T, a - 0.5, a + P.SNAP_ARM_A, zl, zt)
    lip_r0 = P.SPK_D / 2 - P.SNAP_LIP_IN
    lip = sector(C, lip_r0, r_in + 0.01, a + P.SNAP_ARM_A - P.SNAP_LIP_A, a + P.SNAP_ARM_A, zl, zt)
    z0 = zl + P.SNAP_LIP_LAND
    lip = lip.cut(cone(C[0], C[1], 2 * lip_r0, z0, 2 * (lip_r0 + (zt + 0.5 - z0)), zt + 0.5))
    return post.fuse(arm).fuse(lip)


def detent_arm(a):
    """Arm rising from the base near the wall; its lip clicks over the bead on the wall."""
    half = math.degrees(P.DETENT_W / 2 / P.DETENT_R1)
    zl, r0, r1, l = P.DETENT_LIP_Z, P.DETENT_R0, P.DETENT_R1, P.DETENT_LIP
    top = zl + 2 * l + 0.3
    arm = sector(P.AXIS, r0, r1, a - half, a + half, P.BASE_T - 0.1, top)
    lip = P.revolve_rz([(r1 - 0.01, zl), (r1 + l, zl + l), (r1 + l, zl + l + 0.3), (r1 - 0.01, top)], a - half, a + half)
    return arm.fuse(lip)


def tongue(x, y):
    """Fills the clamp washer groove of the wall above the base (outside the board passage)."""
    t = cyl(x, y, P.CLAMP_WASHER_D + 2 * P.CLAMP_GROOVE_CLEAR - 0.4, P.BASE_T - 0.1, P.TONGUE_TOP_Z)
    return t.cut(cyl(P.AXIS[0], P.AXIS[1], 2 * (P.R_IN + 0.2), 0, 20))


def build():
    b = cyl(P.AXIS[0], P.AXIS[1], 2 * P.R_BASE, 0, P.BASE_T)
    b = b.makeChamfer(P.BOTTOM_CHAMFER, P.edges_at_z(b, 0))
    # thinned under the cone (free air) and the grille
    b = b.cut(cyl(C[0], C[1], P.SPK_OPEN_D, P.BASE_T - P.SPK_RECESS, P.BASE_T + 1))
    for x, y in P.grille_holes():
        b = b.cut(cyl(x, y, P.GRILLE_HOLE_D, -1, P.BASE_T + 1))
    # speaker locating ring, broken where the snap arms flex
    r_in = P.SPK_RING_ID / 2
    ring = cyl(C[0], C[1], P.SPK_RING_ID + 2 * P.SPK_RING_WALL, P.BASE_T - 0.1, P.SPK_RING_TOP_Z)
    ring = ring.cut(cyl(C[0], C[1], P.SPK_RING_ID, 0, 10))
    for a in P.SNAP_ANGLES:
        ring = ring.cut(sector(C, r_in - 1, r_in + 5, a, a + P.SNAP_ARM_A + 3, 0, 10))
    b = b.fuse(ring)
    for a in P.SNAP_ANGLES:
        b = b.fuse(snap_arm(a))
    for a in P.DETENT_ANGLES:
        b = b.fuse(detent_arm(a))
    for x, y in P.notches():
        b = b.fuse(tongue(x, y))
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


def detent_numbers():
    l = P.DETENT_LIP_Z + 2 * P.DETENT_LIP + 0.3 - P.BASE_T
    t = P.DETENT_R1 - P.DETENT_R0
    d = P.DETENT_R1 + P.DETENT_LIP - P.BEAD_R
    return l, t, d, 100 * 1.5 * t * d / l ** 2


def main(log):
    s = build()
    log("base valid:", s.isValid(), "solids:", len(s.Solids), "volume cm3: %.2f" % (s.Volume / 1000))
    if len(s.Solids) != 1:
        raise RuntimeError("base is not one solid")
    n, a = open_area()
    log("grille: %d holes of %.1f, open area %.0f mm2" % (n, P.GRILLE_HOLE_D, a))
    l, t, d, e = detent_numbers()
    log("detent arms: length %.1f, thickness %.1f, deflection %.2f -> strain %.1f %%" % (l, t, d, e))
    P.save("base", [("base", s, P.COL_BASE)], log)
    P.write_fab("base", "Base plate", s, {"process": "mjf", "material": "pa12", "color": "black"}, log)


if not __name__.startswith("cn_"):      # run when FreeCAD opens the file, not when another script loads it
    P.run(main, "base")
