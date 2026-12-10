# chat-node enclosure: shared parameters and helpers for every part script.
#
# Round puck for the round board (r 32): a one-piece shell (round wall + flat lid), a base plate that
# carries the speaker firing DOWN through a grille and snaps into the shell, and a translucent LED ring
# flush in the lid over the 12 LEDs. The three touch pads sense through the black lid itself.
#
# Device frame (all parts): millimetres, X right, Y back (USB side), front faces -Y, Z up.
# XY origin at the board centre = KiCad (126, 100): X = 126 - x_kicad, Y = 100 - y_kicad. The puck axis
# is the board centre. Z = 0 at the underside of the base plate (the printed feet go below that).
import os, sys, json, math, traceback

sys.dont_write_bytecode = True
import FreeCAD as App
import Part
from FreeCAD import Vector as V

MECH = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(MECH, "build")

# ───────────────────────── puck envelope ─────────────────────────
AXIS = (0.0, 0.0)
R_OUT = 35.8                        # outer radius, diameter 71.6: the clamp washer grooves leave 1.0 of wall
R_IN = 33.0                         # inner radius of the wall (board r 32: 1.0 all round)
TOP_FILLET = 2.0                    # soft fillet on the top outer edge
BOTTOM_CHAMFER = 0.3
PASSAGE = 32.25                     # the board drops in from below: below board level nothing of the shell may
                                    # come inside this radius except through the notch passages

# ───────────────────────── vertical stack ─────────────────────────
BASE_T = 2.0
SPK_GASKET_T, SPK_GASKET_C = 1.0, 0.8   # speaker flange gasket, free and compressed
SPK_FRONT_Z = BASE_T + SPK_GASKET_C # 2.8 speaker front face (cone down)
SPK_DEPTH, SPK_SHOULDER = 17.5, 11.3
JST_PLUG_H = 10.0                   # JST PH plug + wire bend below the component side
STACK_CLEAR = 1.1                   # JST plug above the speaker basket
PCB_T = 1.6
BOARD_BACK_Z = SPK_FRONT_Z + SPK_SHOULDER + STACK_CLEAR + JST_PLUG_H + PCB_T   # 26.8
BOARD_COMP_Z = BOARD_BACK_Z - PCB_T                                             # 25.2
CEIL_Z = BOARD_BACK_Z               # the lid underside touches the board back (touch pads)
LID_T = 2.5                         # lid; under the markings 2.1
LID_TOP_Z = CEIL_Z + LID_T          # 29.3

# ───────────────────────── board (given, verified against chat-node.kicad_pcb) ─────────────────────────
BOARD_STEP = os.path.join(MECH, "board.step")   # kicad-cli --user-origin 126x100mm: back face Z = 0, parts at +Z
BOARD_R = 32.0
BOARD_FLAT_Y, BOARD_FLAT_X = 31.433, 6.0        # flat at the back for J1
NOTCH_R, NOTCH_RAD = 31.5, 2.0                  # three rim notches (radius as on the board)
NOTCH_ANGLES = (30.0, 150.0, 270.0)
LED_R = 28.0
LED_ANGLES = (15.0, 45.0, 72.0, 108.0, 135.0, 165.0, 195.0, 225.0, 255.0, 285.0, 315.0, 345.0)
LED_SLOT_RAD, LED_SLOT_TAN = 3.48, 3.09         # slot through the board over each reverse-mount LED
LED_TOP_BELOW_BACK = 0.75                       # LED body top, below the board back, inside the slot
TOUCH_PADS = [((0.0, 0.0), 11.0, "wake / stop"), ((-16.0, 0.0), 10.0, "volume down"), ((16.0, 0.0), 10.0, "volume up")]
MIC_XY = [(24.5, 0.0), (-24.5, 0.0)]            # port holes through the board (0.5)
USB_LEGS = [(-4.32, 25.65), (-4.32, 29.83), (4.32, 25.65), (4.32, 29.83)]
USB_LEG_PROUD = 1.01
JST_PLUG_BOX = (9.75, 14.25, 6.5, 12.5)         # PHR-2 plug (4.5 x 6.0) on J2's contacts at (12.0, 9.5),
                                                # with its wires: JST_PLUG_H below the component side
UFL_XY = (6.0, -16.64)                          # module's U.FL receptacle (STEP)
UFL_PLUG_H = 2.5                                # mated U.FL plug above the module PCB
MODULE_PCB_BELOW = 0.79                         # module PCB underside below the component side
TACT = {"BOOT (SW3)": (16.0, 0.0), "RESET (SW2)": (-13.65, -23.64)}

# ───────────────────────── lid top: markings over the touch pads ─────────────────────────
DISH_D, DISH = 12.0, 0.4            # spherical dish over the centre pad
MARK_L, MARK_W, MARK_D = 5.0, 1.0, 0.4   # recessed "-" and "+" over the volume pads

# ───────────────────────── LED ring (SLA clear resin, translucent) ─────────────────────────
RING_R0, RING_R1 = 26.4, 29.6       # ring 3.2 wide, centred on the LED radius
RING_T = 1.5                        # flush with the lid top
RING_CLEAR = 0.2                    # radial gap ring to groove (each side)
FLOOR_TOP_Z = LID_TOP_Z - RING_T    # 27.8: lid floor 1.0 under the ring
PEG_RAD, PEG_TAN = 2.6, 1.6         # light peg under the ring over each LED, down into the board slot
PEG_BOTTOM_Z = BOARD_BACK_Z - 0.45  # 26.35: 0.3 above the LED top
FOOT_TAN, FOOT_Z0 = 0.8, PEG_BOTTOM_Z   # bayonet foot beside each peg, under the floor (in the board slot)
FOOT_PLAY = 0.1                     # axial play of the feet under the floor
TWIST = 1.0                         # the ring goes in 1.0 mm (at r 28) clockwise of its place, then turns
KEY_CLEAR = 0.15                    # floor hole round peg + foot

# ───────────────────────── microphone ports ─────────────────────────
MIC_HOLE_D = 1.2
MIC_CHAMFER = 0.2
MIC_RECESS_D, MIC_RECESS = 3.8, 0.4     # under the lid, for the foam ring
MIC_FOAM = (1.6, 3.6, 0.5)              # foam ring ID, OD, thickness -> 0.4

# ───────────────────────── USB-C ─────────────────────────
USB_X = 0.0
USB_Z = BOARD_COMP_Z - 1.63         # receptacle centre (model 0..3.26 below the component side)
USB_MOUTH_Y = 32.43
USB_SHELL_W, USB_SHELL_H, USB_SHELL_L = 8.94, 3.26, 7.30
USB_FLAT_Y, USB_FLAT_Z0 = 32.63, 18.5   # local flat on the inside of the wall, 0.2 from the mouth
USB_OPEN_W, USB_OPEN_H, USB_OPEN_R = 13.1, 7.0, 2.0
USB_OPEN_CHAMFER = 0.4
USB_PLUG_W, USB_PLUG_H, USB_PLUG_R = 12.35, 6.5, 1.5

# ───────────────────────── board clamps at the notches ─────────────────────────
CLAMP_BOSS_D = 3.6                  # boss through each notch (0.2 radial clearance in a notch of r 2.0)
CLAMP_WEB_W = 3.0                   # rib from each boss to the wall: narrower than the boss, to clear the notch mouth
CLAMP_PILOT_D = 1.7                 # M2 thread-forming
CLAMP_FACE_GAP = 0.1                # boss face above the component side: the washer bears on the board
CLAMP_SKIN = 0.5                    # lid over the pilot
CLAMP_WASHER_D, CLAMP_WASHER_T = 6.0, 0.5   # DIN 9021 M2
CLAMP_SCREW_L = 4.0                 # M2 x 4 pan head thread-forming
CLAMP_HEAD_D, CLAMP_HEAD_H = 3.8, 1.6
CLAMP_GROOVE_CLEAR = 0.3            # groove in the wall for the washer to pass from below

# ───────────────────────── antenna: MyAntenna AIWF022 (40 x 8 x 0.2 FPC, 110 mm cable, IPEX 1) ─────────────────────────
ANT_L, ANT_W, ANT_T = 40.0, 8.0, 0.2
ANT_CENTRE_ANGLE = 330.0            # on the wall between the clamps at 270 and 30, near the module's U.FL
ANT_Z0 = 10.0                       # lower edge
ANT_POCKET = 0.3                    # shallow seat in the wall: the FPC lies flush and the board passes it
ANT_MARGIN = 0.5
ANT_SPK_MIN = 10.0

# ───────────────────────── speaker: Same Sky CMS-4017-34SP, centred, firing down ─────────────────────────
SPK_SHIFT = 1.0                     # speaker moved 1 mm away from the JST plug, which reaches r 11.7: the
SPK_SHIFT_DIR = (-12.0 / 15.3, -9.5 / 15.3)     # magnet (r 11.5) needs 1 mm (centred if J2 moves 1 mm out)
SPK_XY = (SPK_SHIFT * SPK_SHIFT_DIR[0], SPK_SHIFT * SPK_SHIFT_DIR[1])
SPK_D, SPK_D_TOL, SPK_FLANGE_T = 40.0, 0.3, 1.7
SPK_BASKET_D, SPK_MAGNET_D = 37.0, 23.0
SPK_GASKET_ID, SPK_GASKET_OD = 36.0, 38.8
SPK_OPEN_D = 35.6
SPK_TAB_ANGLE = 37.0                # solder tabs point at the JST connector
SPK_FLANGE_TOP_Z = SPK_FRONT_Z + SPK_FLANGE_T   # 4.5
SPK_BASKET_TOP_Z = SPK_FRONT_Z + SPK_SHOULDER   # 14.1
SPK_BACK_Z = SPK_FRONT_Z + SPK_DEPTH            # 20.3
SPK_RING_ID = SPK_D + SPK_D_TOL + 0.3           # 40.6
SPK_RING_WALL = 1.3
SPK_RING_TOP_Z = BASE_T + 2.0
SPK_RECESS = 0.6
GRILLE_HOLE_D, GRILLE_PITCH, GRILLE_RINGS = 2.8, 4.0, 4
# speaker held by three screws with washers (the board clamp hardware: M2 x 4 thread-forming + 6 x 0.5 washer) in
# posts on the locating ring; each washer laps the flange. (Replaces three snap arms, which were thin and needed
# supports on an FDM test print.)
SPK_SCREW_ANGLES = (75.0, 180.0, 270.0)     # about the speaker centre: clear of the solder tabs at 37 deg and
                                            # away from the antenna on the wall (295..365 deg)
SPK_SCREW_R = 22.0                  # post centre from the speaker centre: washer laps the flange by 1.0
SPK_POST_D = 5.0                    # post, cut by the locating bore on its inner side
SPK_POST_GAP = 0.1                  # post top below the flange top: the washer bears on the flange first
SPK_PILOT_SKIN = 0.9                # base plate left under the pilot hole

# ───────────────────────── base: seat, snap-on detents, tongues in the clamp grooves ─────────────────────────
LIP_T = 1.2
BASE_CLEAR = 0.2
R_REBATE = R_OUT - LIP_T            # 34.6
R_BASE = R_REBATE - BASE_CLEAR      # 34.4
DETENT_ANGLES = (65.0, 115.0, 205.0, 245.0)     # base arms that click over beads on the wall
DETENT_W = 5.0                      # arm width (tangential)
DETENT_R0, DETENT_R1 = 30.9, 32.3   # arm radial extent
DETENT_LIP = 0.65                   # lip outward from the arm (45 degree both faces)
DETENT_LIP_Z = 9.4                  # foot of the lip's lower face
BEAD_R = 32.45                      # bead inner radius (>= PASSAGE), from the wall at R_IN
BEAD_A = 8.0                        # bead arc, degrees
TONGUE_TOP_Z = BASE_T + 4.0         # tongues rise into the clamp grooves (locate, close the grooves)

# ───────────────────────── feet ─────────────────────────
FOOT_ANGLES = (90.0, 210.0, 330.0)
FOOT_R = 29.0
FOOT_D, FOOT_H = 10.0, 4.5
FOOT_PAD_D, FOOT_PAD_DEPTH, FOOT_PAD_H = 8.3, 0.5, 2.2
FOOT_CHAMFER = 0.6

# ───────────────────────── colours ─────────────────────────
COL_SHELL = (0.16, 0.16, 0.18)
COL_BASE = (0.24, 0.24, 0.26)
COL_RING = (0.93, 0.94, 0.90)
COL_SPK = (0.62, 0.63, 0.66)
COL_GASKET = (0.08, 0.08, 0.08)
COL_METAL = (0.78, 0.78, 0.80)
COL_CONN = (0.92, 0.90, 0.82)
COL_ANT = (0.55, 0.35, 0.10)


# ───────────────────────── geometry helpers ─────────────────────────
def polar(a_deg, r, c=AXIS):
    a = math.radians(a_deg)
    return (c[0] + r * math.cos(a), c[1] + r * math.sin(a))


def notches():
    return [polar(a, NOTCH_R) for a in NOTCH_ANGLES]


def feet():
    return [polar(a, FOOT_R) for a in FOOT_ANGLES]


def tan_box(a_deg, r_mid, rad, t0, t1, z0, z1):
    """Box at angle a_deg: radial extent rad centred on r_mid, tangential from t0 to t1 (mm, counter-clockwise
    positive) about the radial line."""
    b = Part.makeBox(rad, t1 - t0, z1 - z0, V(r_mid - rad / 2, t0, z0))
    b.rotate(V(0, 0, 0), V(0, 0, 1), a_deg)
    return b


def revolve_rz(pts, a0, a1):
    """Revolve a polygon given in (r, z) about the Z axis from angle a0 to a1 (degrees)."""
    w = Part.makePolygon([V(r, 0, z) for r, z in pts] + [V(pts[0][0], 0, pts[0][1])])
    s = Part.Face(w).revolve(V(0, 0, 0), V(0, 0, 1), a1 - a0)
    s.rotate(V(0, 0, 0), V(0, 0, 1), a0)
    return s


def rrect(x0, x1, y0, y1, r, z=0.0):
    """Face of a rounded rectangle. r: one radius or (x0y0, x1y0, x1y1, x0y1)."""
    if not isinstance(r, (tuple, list)):
        r = (r,) * 4
    r00, r10, r11, r01 = r
    e = []

    def line(a, b):
        if (a - b).Length > 1e-9:
            e.append(Part.makeLine(a, b))

    def arc(cx, cy, rad, a0, a1):
        if rad > 1e-9:
            e.append(Part.makeCircle(rad, V(cx, cy, z), V(0, 0, 1), a0, a1))

    line(V(x0 + r00, y0, z), V(x1 - r10, y0, z)); arc(x1 - r10, y0 + r10, r10, 270, 360)
    line(V(x1, y0 + r10, z), V(x1, y1 - r11, z)); arc(x1 - r11, y1 - r11, r11, 0, 90)
    line(V(x1 - r11, y1, z), V(x0 + r01, y1, z)); arc(x0 + r01, y1 - r01, r01, 90, 180)
    line(V(x0, y1 - r01, z), V(x0, y0 + r00, z)); arc(x0 + r00, y0 + r00, r00, 180, 270)
    return Part.Face(Part.Wire(e))


def prism(x0, x1, y0, y1, r, z0, z1):
    return rrect(x0, x1, y0, y1, r, z0).extrude(V(0, 0, z1 - z0))


def box(x0, x1, y0, y1, z0, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def cyl(x, y, d, z0, z1):
    return Part.makeCylinder(d / 2.0, z1 - z0, V(x, y, z0))


def cone(x, y, d0, z0, d1, z1):
    return Part.makeCone(d0 / 2.0, d1 / 2.0, z1 - z0, V(x, y, z0))


def sector(c, r0, r1, a0, a1, z0, z1):
    """Annular sector around c from angle a0 to a1 (degrees, counter-clockwise)."""
    s = Part.makeCylinder(r1, z1 - z0, V(0, 0, z0), V(0, 0, 1), a1 - a0)
    if r0 > 0:
        s = s.cut(Part.makeCylinder(r0, z1 - z0 + 2, V(0, 0, z0 - 1)))
    s.rotate(V(0, 0, 0), V(0, 0, 1), a0)
    s.translate(V(c[0], c[1], 0))
    return s


def radial_box(c, a_deg, r0, r1, w, z0, z1):
    """Box from radius r0 to r1 along direction a_deg from c, width w."""
    b = box(r0, r1, -w / 2, w / 2, z0, z1)
    b.rotate(V(0, 0, 0), V(0, 0, 1), a_deg)
    b.translate(V(c[0], c[1], 0))
    return b


def half_space_beyond(c, ux, uy, d, z0, z1, size=200.0):
    """Everything at distance >= d from c along (ux, uy)."""
    return radial_box(c, math.degrees(math.atan2(uy, ux)), d, d + size, 2 * size, z0, z1)


def xz_prism(pts, y0, y1):
    """Extrude a polygon given in (x, z) along Y."""
    w = Part.makePolygon([V(x, y0, z) for x, z in pts] + [V(pts[0][0], y0, pts[0][1])])
    return Part.Face(w).extrude(V(0, y1 - y0, 0))


def rrect_xz(xc, zc, w, h, r, y):
    """Wire of a rounded rectangle in the XZ plane at Y = y."""
    k = r * (1 - math.sqrt(0.5))
    x0, x1, z0, z1 = xc - w / 2, xc + w / 2, zc - h / 2, zc + h / 2
    p = lambda x, z: V(x, y, z)
    e = [Part.makeLine(p(x0 + r, z0), p(x1 - r, z0)),
         Part.Arc(p(x1 - r, z0), p(x1 - k, z0 + k), p(x1, z0 + r)).toShape(),
         Part.makeLine(p(x1, z0 + r), p(x1, z1 - r)),
         Part.Arc(p(x1, z1 - r), p(x1 - k, z1 - k), p(x1 - r, z1)).toShape(),
         Part.makeLine(p(x1 - r, z1), p(x0 + r, z1)),
         Part.Arc(p(x0 + r, z1), p(x0 + k, z1 - k), p(x0, z1 - r)).toShape(),
         Part.makeLine(p(x0, z1 - r), p(x0, z0 + r)),
         Part.Arc(p(x0, z0 + r), p(x0 + k, z0 + k), p(x0 + r, z0)).toShape()]
    return Part.Wire(e)


def fuse_all(shapes):
    s = shapes[0]
    for o in shapes[1:]:
        s = s.fuse(o)
    return s.removeSplitter()


def edges_at_z(shape, z, tol=1e-6):
    return [e for e in shape.Edges if all(abs(v.Z - z) < tol for v in e.Vertexes)]


def common_vol(a, b):
    c = a.common(b)
    return c.Volume if not c.isNull() else 0.0


def gap(a, b):
    return a.distToShape(b)[0]


def grille_holes():
    """Concentric rings of holes in front of the cone: [(x, y)]."""
    cx, cy = SPK_XY
    pts = [(cx, cy)]
    for k in range(1, GRILLE_RINGS + 1):
        r = k * GRILLE_PITCH
        n = int(math.pi / math.asin(GRILLE_PITCH / (2 * r)) + 1e-9)   # chord between holes >= pitch
        for i in range(n):
            a = 2 * math.pi * (i + 0.5 * (k % 2)) / n
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts




# ───────────────────────── board and stand-ins ─────────────────────────
def board_placement():
    """board.step: origin at KiCad (126, 100), back face at Z = 0, parts at +Z, X = x_kicad - 126.
    Rotate 180 degrees about Y (X -> -X, Z -> -Z), then lift the back face to BOARD_BACK_Z."""
    return App.Placement(V(0, 0, BOARD_BACK_Z), App.Rotation(V(0, 1, 0), 180))


def load_board():
    s = Part.Shape()
    s.read(BOARD_STEP)
    s.Placement = board_placement()
    return s


def usb_receptacle():
    return box(USB_X - USB_SHELL_W / 2, USB_X + USB_SHELL_W / 2, USB_MOUTH_Y - USB_SHELL_L, USB_MOUTH_Y,
               USB_Z - USB_SHELL_H / 2, USB_Z + USB_SHELL_H / 2)


def usb_legs():
    return Part.makeCompound([cyl(x, y, 1.0, BOARD_BACK_Z, BOARD_BACK_Z + USB_LEG_PROUD) for x, y in USB_LEGS])


def usb_plug():
    y0 = USB_MOUTH_Y + 0.5
    return Part.Face(rrect_xz(USB_X, USB_Z, USB_PLUG_W, USB_PLUG_H, USB_PLUG_R, y0)).extrude(V(0, 50, 0))


def jst_plug():
    x0, x1, y0, y1 = JST_PLUG_BOX
    return box(x0, x1, y0, y1, BOARD_COMP_Z - JST_PLUG_H, BOARD_COMP_Z)


def ufl_plug():
    """Mated U.FL (IPEX 1) plug on the module's receptacle, cable leaving towards the antenna."""
    x, y = UFL_XY
    z1 = BOARD_COMP_Z - MODULE_PCB_BELOW
    return box(x - 1.5, x + 1.5, y - 1.5, y + 1.5, z1 - UFL_PLUG_H, z1)


def tact_reach():
    """Space straight below RESET and BOOT for a finger or a pin, base off."""
    return Part.makeCompound([cyl(x, y, 4.0, -20, BOARD_COMP_Z - 1.6) for x, y in TACT.values()])


def clamp_screw_z():
    """(washer bottom, head bottom, screw tip) Z of a clamp screw."""
    zw = BOARD_COMP_Z - CLAMP_WASHER_T
    return zw, zw - CLAMP_HEAD_H, zw + CLAMP_SCREW_L


def spk_screw_xy():
    return [(SPK_XY[0] + SPK_SCREW_R * math.cos(math.radians(a)), SPK_XY[1] + SPK_SCREW_R * math.sin(math.radians(a)))
            for a in SPK_SCREW_ANGLES]


def spk_screw_z():
    """(washer bottom, washer top = head bottom, head top, screw tip) Z of a speaker screw, washer on the flange."""
    zw = SPK_FLANGE_TOP_Z
    return zw, zw + CLAMP_WASHER_T, zw + CLAMP_WASHER_T + CLAMP_HEAD_H, zw + CLAMP_WASHER_T - CLAMP_SCREW_L


def spk_post_top_z():
    return SPK_FLANGE_TOP_Z - SPK_POST_GAP


def spk_washers():
    z0, z1, _, _ = spk_screw_z()
    return Part.makeCompound([cyl(x, y, CLAMP_WASHER_D, z0, z1) for x, y in spk_screw_xy()])


def spk_screws():
    _, z1, zh, zt = spk_screw_z()
    return Part.makeCompound([cyl(x, y, CLAMP_HEAD_D, z1, zh).fuse(cyl(x, y, 2.0, zt, z1)) for x, y in spk_screw_xy()])


def clamp_boss_z():
    return BOARD_COMP_Z + CLAMP_FACE_GAP


def clamp_washers():
    zw, _, _ = clamp_screw_z()
    return Part.makeCompound([cyl(x, y, CLAMP_WASHER_D, zw, BOARD_COMP_Z) for x, y in notches()])


def clamp_screws():
    zw, zh, zt = clamp_screw_z()
    return Part.makeCompound([cyl(x, y, CLAMP_HEAD_D, zh, zw).fuse(cyl(x, y, 2.0, zw, zt)) for x, y in notches()])


def antenna_span():
    """(a0, a1) degrees of the FPC on the wall."""
    half = math.degrees(ANT_L / 2 / (R_IN + ANT_POCKET - ANT_T))
    return ANT_CENTRE_ANGLE - half, ANT_CENTRE_ANGLE + half


def antenna_fpc():
    a0, a1 = antenna_span()
    r1 = R_IN + ANT_POCKET
    return sector(AXIS, r1 - ANT_T, r1, a0, a1, ANT_Z0, ANT_Z0 + ANT_W)


def touch_pads():
    return Part.makeCompound([cyl(x, y, d, BOARD_BACK_Z - 0.035, BOARD_BACK_Z) for (x, y), d, _ in TOUCH_PADS])


def led_slot(a_deg, z0, z1):
    return tan_box(a_deg, LED_R, LED_SLOT_RAD, -LED_SLOT_TAN / 2, LED_SLOT_TAN / 2, z0, z1)


# ───────────────────────── logging, saving, fab files ─────────────────────────
class Log:
    def __init__(self, name):
        os.makedirs(BUILD, exist_ok=True)
        self.f = open(os.path.join(BUILD, name + ".log"), "w")

    def __call__(self, *a):
        msg = " ".join(str(x) for x in a)
        self.f.write(msg + "\n"); self.f.flush()
        try:
            print(msg)
        except Exception:
            pass


def load(name):
    """Import a sibling part script as a module (without running its main)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("cn_" + name, os.path.join(MECH, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def save(doc_name, items, log, extra_objs=None, doc=None, folder=None):
    """items: [(name, shape, colour)]. Saves <doc_name>.FCStd and a coloured <doc_name>.step."""
    folder = folder or MECH
    doc = doc or App.newDocument(doc_name)
    objs = []
    for name, shape, col in items:
        if not shape.isValid():
            raise RuntimeError(name + ": shape is not valid")
        o = doc.addObject("Part::Feature", name)
        o.Shape = shape
        objs.append((o, col))
    doc.recompute()
    if App.GuiUp:
        for o, col in objs:
            o.ViewObject.ShapeColor = col
    out = [o for o, _ in objs] + list(extra_objs or [])
    doc.saveAs(os.path.join(folder, doc_name + ".FCStd"))
    step = os.path.join(folder, doc_name + ".step")
    if App.GuiUp:
        import ImportGui
        ImportGui.export(out, step)
        log("exported", step, "(coloured, GUI)")
    else:
        import Import
        Import.export(out, step)
        log("exported", step, "(console build: no colours)")
    return doc


def features(shape):
    try:
        bb = shape.optimalBoundingBox(False, False)
    except Exception:
        bb = shape.BoundBox
    size = sorted([bb.XLength, bb.YLength, bb.ZLength], reverse=True)
    return {"volume_cm3": round(shape.Volume / 1000.0, 3), "area_cm2": round(shape.Area / 100.0, 2),
            "size_x_mm": round(size[0], 2), "size_y_mm": round(size[1], 2), "size_z_mm": round(size[2], 2)}


def write_fab(part, title, shape, options, log):
    fab = {"kind": "3dp", "name": title, "source": part + ".step", "qty": 1,
           "options": options, "features": features(shape)}
    with open(os.path.join(MECH, part + ".fab.json"), "w") as f:
        json.dump(fab, f, indent=2); f.write("\n")
    log("fab:", json.dumps(fab["features"]))


def run(main, name):
    """Run a part script's main, log errors, and leave FreeCAD (the GUI would keep running)."""
    log = Log(name)
    code = 0
    try:
        main(log)
        log("OK")
    except Exception:
        log(traceback.format_exc())
        code = 1
    log.f.close()
    sys.stdout.flush()
    os._exit(code)
