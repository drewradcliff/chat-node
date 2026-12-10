# chat-node BASE plate: closes the shell from below and clicks in with four detent arms over beads on the
# wall (pull to remove), carries the speaker (cone down) in a locating ring, held by three screws with washers
# in posts on that ring, fires it through a grille, and stands on three printed feet (MJF PA12, black). Three tongues rise into the clamp
# washer grooves of the wall: they key the base and close the grooves.
# All dimensions are named parameters in params.py (device frame: mm, Z up, front faces -Y).
import os, sys, math
MECH = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/Users/drewradcliff/repos/chat-node/mech"
sys.path.insert(0, MECH)
import params as P
from params import V, cyl, cone, sector
import Part

C = P.SPK_XY


def screw_post(x, y):
    """Post for a speaker screw: a stub on the locating ring, open to the bore on its inner side."""
    post = cyl(x, y, P.SPK_POST_D, P.BASE_T - 0.1, P.spk_post_top_z())
    return post.cut(cyl(C[0], C[1], P.SPK_RING_ID, 0, 10))


def pilot_bottom_z():
    return P.SPK_PILOT_SKIN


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
    # speaker locating ring with three screw posts
    ring = cyl(C[0], C[1], P.SPK_RING_ID + 2 * P.SPK_RING_WALL, P.BASE_T - 0.1, P.SPK_RING_TOP_Z)
    ring = ring.cut(cyl(C[0], C[1], P.SPK_RING_ID, 0, 10))
    b = b.fuse(ring)
    for x, y in P.spk_screw_xy():
        b = b.fuse(screw_post(x, y))
    for x, y in P.spk_screw_xy():
        b = b.cut(cyl(x, y, P.CLAMP_PILOT_D, pilot_bottom_z(), 10))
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
    log("speaker screw posts: %d of %.1f at r %.1f from the speaker centre, top Z %.2f, pilot %.1f from Z %.2f"
        % (len(P.SPK_SCREW_ANGLES), P.SPK_POST_D, P.SPK_SCREW_R, P.spk_post_top_z(), P.CLAMP_PILOT_D, pilot_bottom_z()))
    P.save("base", [("base", s, P.COL_BASE)], log)
    P.write_fab("base", "Base plate", s, {"process": "mjf", "material": "pa12", "color": "black"}, log)


if not __name__.startswith("cn_"):      # run when FreeCAD opens the file, not when another script loads it
    P.run(main, "base")
