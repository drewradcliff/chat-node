# chat-node SHELL: round wall plus flat lid in one piece (MJF PA12, black).
# The board sits directly under the lid (its back touches the lid over the touch pads) and is clamped up
# against it at the three rim notches; the translucent LED ring sits flush in a groove of the lid, on a
# floor with a light hole over each LED; the base plate clicks in from below.
# All dimensions are named parameters in params.py (device frame: mm, Z up, front faces -Y).
import os, sys, math
MECH = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/Users/drewradcliff/repos/chat-node/mech"
sys.path.insert(0, MECH)
import params as P
from params import V, box, cyl, cone, sector
import Part

AX, AY = P.AXIS


def key_hole(a_deg):
    """Floor hole under the ring at one LED: takes the peg and its foot at the insertion angle and the peg at
    its final place (tangential mm, counter-clockwise positive, about the LED's radial line)."""
    t0 = -(P.PEG_TAN + P.FOOT_TAN) / 2 - P.TWIST - P.KEY_CLEAR       # peg trailing edge when inserted
    t1 = -(P.PEG_TAN + P.FOOT_TAN) / 2 + P.PEG_TAN + P.KEY_CLEAR     # peg leading edge at its place
    return P.tan_box(a_deg, P.LED_R, P.PEG_RAD + 2 * P.KEY_CLEAR, t0, t1, P.CEIL_Z - 1, P.FLOOR_TOP_Z + 0.1)


def washer_groove(x, y):
    """Vertical groove in the wall so the clamp washer can come up from below."""
    return cyl(x, y, P.CLAMP_WASHER_D + 2 * P.CLAMP_GROOVE_CLEAR, -1, P.clamp_boss_z())


def detent_bead(a):
    """Bead on the inside of the wall: 45 degree faces both ways; the base arm's lip clicks over it and its
    lower face rests on the bead's upper face (line z = r - DETENT_R1 + DETENT_LIP_Z)."""
    zl, r0, r1 = P.DETENT_LIP_Z, P.BEAD_R, P.R_IN + 0.3
    k = r0 - P.DETENT_R1                    # where the bead crest meets the lip line
    pts = [(r1, zl - 1.0), (r0, zl + k - 0.3), (r0, zl + k), (r1, zl + (r1 - P.DETENT_R1))]
    pts[0] = (r1, zl + k - 0.3 - (r1 - r0))
    return P.revolve_rz(pts, a - P.BEAD_A / 2, a + P.BEAD_A / 2)


def inner_features():
    f = []
    # flat on the inside of the wall at the USB-C mouth (only above the speaker)
    f.append(box(-50, 50, P.USB_FLAT_Y, 60, P.USB_FLAT_Z0, P.CEIL_Z + 0.5))
    # clamp bosses through the notches, webbed to the wall
    for a, (x, y) in zip(P.NOTCH_ANGLES, P.notches()):
        f.append(cyl(x, y, P.CLAMP_BOSS_D, P.clamp_boss_z(), P.CEIL_Z + 0.5))
        f.append(P.radial_box(P.AXIS, a, P.NOTCH_R, P.R_IN + 1.0, P.CLAMP_BOSS_D, P.clamp_boss_z(), P.CEIL_Z + 0.5))
    # beads for the base detents
    for a in P.DETENT_ANGLES:
        f.append(detent_bead(a))
    return f


def usb_opening():
    return Part.Face(P.rrect_xz(P.USB_X, P.USB_Z, P.USB_OPEN_W, P.USB_OPEN_H, P.USB_OPEN_R, P.USB_FLAT_Y - 1)
                     ).extrude(V(0, 20, 0))


def mark_cuts():
    """Shallow dish over the centre pad, recessed '-' and '+' over the volume pads."""
    zt = P.LID_TOP_Z
    c, h = P.DISH_D / 2, P.DISH
    R = (c * c + h * h) / (2 * h)
    (cx, cy), _, _ = P.TOUCH_PADS[0]
    cuts = [Part.makeSphere(R, V(cx, cy, zt - h + R))]
    l, w, d = P.MARK_L, P.MARK_W, P.MARK_D
    (mx, my), _, _ = P.TOUCH_PADS[1]
    cuts.append(P.prism(mx - l / 2, mx + l / 2, my - w / 2, my + w / 2, w / 2 - 0.01, zt - d, zt + 1))
    (px, py), _, _ = P.TOUCH_PADS[2]
    cuts.append(P.prism(px - l / 2, px + l / 2, py - w / 2, py + w / 2, w / 2 - 0.01, zt - d, zt + 1))
    cuts.append(P.prism(px - w / 2, px + w / 2, py - l / 2, py + l / 2, w / 2 - 0.01, zt - d, zt + 1))
    return cuts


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
    # LED ring groove, floor holes (keyholes) over the LEDs
    cuts.append(sector(P.AXIS, P.RING_R0 - P.RING_CLEAR, P.RING_R1 + P.RING_CLEAR, 0, 360, P.FLOOR_TOP_Z, H + 1))
    for a in P.LED_ANGLES:
        cuts.append(key_hole(a))
    # microphone ports, small top chamfer, foam ring recess underneath
    for mx, my in P.MIC_XY:
        cuts.append(cyl(mx, my, P.MIC_HOLE_D, P.CEIL_Z - 1, H + 1))
        c = P.MIC_CHAMFER
        cuts.append(cone(mx, my, P.MIC_HOLE_D, H - c, P.MIC_HOLE_D + 2 * c + 0.2, H + 0.1))
        cuts.append(cyl(mx, my, P.MIC_RECESS_D, P.CEIL_Z - 1, P.CEIL_Z + P.MIC_RECESS))
    # pockets for the USB-C shield legs sticking out of the board back
    w = 2.4
    for x in sorted(set(x for x, _ in P.USB_LEGS)):
        cuts.append(P.prism(x - w / 2, x + w / 2, 24.5, 31.0, w / 2 - 0.01, P.CEIL_Z - 1, P.CEIL_Z + P.USB_LEG_PROUD + 0.4))
    # clamp pilots and washer grooves
    for x, y in P.notches():
        cuts.append(cyl(x, y, P.CLAMP_PILOT_D, P.clamp_boss_z() - 1, H - P.CLAMP_SKIN))
        cuts.append(washer_groove(x, y))
    # antenna seat in the wall
    a0, a1 = P.antenna_span()
    m = math.degrees(P.ANT_MARGIN / P.R_IN)
    cuts.append(sector(P.AXIS, P.R_IN - 1, P.R_IN + P.ANT_POCKET, a0 - m, a1 + m,
                       P.ANT_Z0 - P.ANT_MARGIN, P.ANT_Z0 + P.ANT_W + P.ANT_MARGIN))
    # USB-C opening
    cuts.append(usb_opening())
    cuts += mark_cuts()
    for cu in cuts:
        body = body.cut(cu)
    body = body.removeSplitter()

    # chamfer the outside edge of the USB opening
    hw, hh = P.USB_OPEN_W / 2 + 0.01, P.USB_OPEN_H / 2 + 0.01
    sel = [e for e in body.Edges
           if e.BoundBox.XMin > P.USB_X - hw and e.BoundBox.XMax < P.USB_X + hw and e.BoundBox.ZMin > P.USB_Z - hh
           and e.BoundBox.ZMax < P.USB_Z + hh and e.BoundBox.YMin > P.USB_FLAT_Y + 1.0
           and all(abs(math.hypot(v.X - AX, v.Y - AY) - P.R_OUT) < 1e-3 for v in e.Vertexes)]
    try:
        body = body.makeChamfer(P.USB_OPEN_CHAMFER, sel).removeSplitter()
    except Exception as ex:
        print("USB opening chamfer failed:", ex)
    return body


def main(log):
    s = build()
    log("shell valid:", s.isValid(), "solids:", len(s.Solids), "volume cm3: %.2f" % (s.Volume / 1000))
    if len(s.Solids) != 1:
        raise RuntimeError("shell is not one solid")
    log("outer diameter %.1f, body height %.1f; lid %.1f (%.1f under the markings); ring groove %.1f..%.1f, "
        "floor %.1f under it" % (2 * P.R_OUT, P.LID_TOP_Z, P.LID_T, P.LID_T - P.DISH, P.RING_R0 - P.RING_CLEAR,
                                P.RING_R1 + P.RING_CLEAR, P.FLOOR_TOP_Z - P.CEIL_Z))
    log("clamp bosses: face Z %.2f, pilot %.1f to Z %.2f (%.2f deep), %.1f of lid over it; washer grooves leave "
        "%.2f of wall" % (P.clamp_boss_z(), P.CLAMP_PILOT_D, P.LID_TOP_Z - P.CLAMP_SKIN,
                          P.LID_TOP_Z - P.CLAMP_SKIN - P.clamp_boss_z(), P.CLAMP_SKIN,
                          P.R_OUT - (P.NOTCH_R + P.CLAMP_WASHER_D / 2 + P.CLAMP_GROOVE_CLEAR)))
    P.save("shell", [("shell", s, P.COL_SHELL)], log)
    P.write_fab("shell", "Shell", s, {"process": "mjf", "material": "pa12", "color": "black"}, log)


if not __name__.startswith("cn_"):      # run when FreeCAD opens the file, not when another script loads it
    P.run(main, "shell")
