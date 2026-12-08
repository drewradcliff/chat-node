# chat-node LED RING: translucent ring flush in the lid over the 12 LEDs (SLA clear resin, translucent).
# Under it, one light peg per LED goes through the lid floor and ends just above the LED, inside the board's
# LED slot. Each peg has a small bayonet foot: the ring is dropped in 1 mm (at r 28) clockwise of its place,
# turned counter-clockwise so the feet slide under the floor, and the board, fitted next, holds the pegs in
# its slots so the ring can neither turn back nor lift out. No glue. The irregular LED spacing keys it.
# All dimensions are named parameters in params.py (device frame: mm, Z up, front faces -Y).
import os, sys, math
MECH = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/Users/drewradcliff/repos/chat-node/mech"
sys.path.insert(0, MECH)
import params as P
from params import V, sector
import Part


def build(inserted=False):
    """The ring at its place (or, inserted=True, at the drop-in angle before the twist)."""
    zt = P.LID_TOP_Z
    ring = sector(P.AXIS, P.RING_R0, P.RING_R1, 0, 360, P.FLOOR_TOP_Z, zt)
    # soft top edges
    ring = ring.makeChamfer(0.2, [e for e in ring.Edges if all(abs(v.Z - zt) < 1e-6 for v in e.Vertexes)])
    half = (P.PEG_TAN + P.FOOT_TAN) / 2
    for a in P.LED_ANGLES:
        peg = P.tan_box(a, P.LED_R, P.PEG_RAD, -half, -half + P.PEG_TAN, P.PEG_BOTTOM_Z, P.FLOOR_TOP_Z + 0.01)
        foot = P.tan_box(a, P.LED_R, P.PEG_RAD, -half + P.PEG_TAN - 0.01, half, P.FOOT_Z0, P.CEIL_Z - P.FOOT_PLAY)
        ring = ring.fuse(peg).fuse(foot)
    # reliefs over the four USB-C shield legs, which stick out of the board back under the ring's edges
    for x, y in P.USB_LEGS:
        ring = ring.cut(P.prism(x - 1.2, x + 1.2, y - 1.6, y + 1.6, 1.19, P.FLOOR_TOP_Z - 1, P.FLOOR_TOP_Z + 0.4))
    ring = ring.removeSplitter()
    if inserted:
        ring.rotate(V(0, 0, 0), V(0, 0, 1), -math.degrees(P.TWIST / P.LED_R))
    return ring


def main(log):
    s = build()
    log("ring valid:", s.isValid(), "solids:", len(s.Solids), "volume cm3: %.3f" % (s.Volume / 1000))
    if len(s.Solids) != 1:
        raise RuntimeError("ring is not one solid")
    log("ring %.1f wide (r %.1f..%.1f), %.1f thick, 12 pegs %.1f x %.1f with %.1f feet; twist %.2f deg to lock"
        % (P.RING_R1 - P.RING_R0, P.RING_R0, P.RING_R1, P.RING_T, P.PEG_RAD, P.PEG_TAN, P.FOOT_TAN,
           math.degrees(P.TWIST / P.LED_R)))
    P.save("ring", [("ring", s, P.COL_RING)], log)
    P.write_fab("ring", "LED ring", s, {"process": "sla", "material": "clear_resin", "color": "translucent"}, log)


if not __name__.startswith("cn_"):      # run when FreeCAD opens the file, not when another script loads it
    P.run(main, "ring")
