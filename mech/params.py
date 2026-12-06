# chat-node enclosure: shared parameters and helpers for every part script.
#
# Round "puck": a one-piece shell (round wall + flat lid), a base plate that carries the
# speaker firing DOWN through a grille, and a fixed translucent lens in the centre of the lid
# (status LED shines through it, capacitive touch pad senses through it).
#
# Device frame (all parts): millimetres, X right, Y back (USB side), front faces -Y, Z up.
# XY origin at KiCad point (130, 100) on the board: X = 130 - x_kicad, Y = 100 - y_kicad.
# Z = 0 at the underside of the base plate (the printed feet go below that).
import os, sys, json, math, traceback

sys.dont_write_bytecode = True
import FreeCAD as App
import Part
from FreeCAD import Vector as V

MECH = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(MECH, "build")

# ───────────────────────── puck envelope ─────────────────────────
AXIS = (4.3, 0.7)                   # puck axis in the device frame = KiCad (125.7, 99.3); minimises the radius
                                    # needed by the board outline (+1.0) and the antenna keep-out (+1.5)
R_OUT = 35.2                        # outer radius: diameter 70.4
WALL = 2.2                          # side wall
R_IN = R_OUT - WALL                 # 33.0
LID_T = 2.4                         # lid; lens thickness = LID_T + LID_GAP = 2.7
LID_GAP = 0.3                       # board back below the lid underside (the PCB lands are this tall)
TOP_FILLET = 2.0                    # soft fillet on the top outer edge
BOTTOM_CHAMFER = 0.3                # light chamfer on the outer bottom edges

# ───────────────────────── vertical stack ─────────────────────────
BASE_T = 2.0                        # base plate
SPK_GASKET_T = 1.0                  # foam ring under the speaker flange, free thickness
SPK_GASKET_C = 0.8                  # its designed (compressed) thickness
SPK_FRONT_Z = BASE_T + SPK_GASKET_C # 2.8: speaker front face (flange underside), cone faces down
SPK_DEPTH = 17.5
SPK_SHOULDER = 11.3                 # basket envelope height above the front face
JST_PLUG_H = 10.0                   # JST PH plug + wire bend below the component side
STACK_CLEAR = 1.1                   # JST plug bottom above the speaker basket top (need 1.0)
PCB_T = 1.6
BOARD_BACK_Z = SPK_FRONT_Z + SPK_SHOULDER + STACK_CLEAR + JST_PLUG_H + PCB_T   # 26.8
BOARD_COMP_Z = BOARD_BACK_Z - PCB_T                                             # 25.2
CEIL_Z = BOARD_BACK_Z + LID_GAP     # 27.1 lid underside
LID_TOP_Z = CEIL_Z + LID_T          # 29.5 outer top

# ───────────────────────── board (given) ─────────────────────────
BOARD_STEP = os.path.join(MECH, "board.step")   # kicad-cli --user-origin 130x100mm: back face at Z = 0, parts at +Z
BOARD_X0, BOARD_X1 = -20.0, 28.0
BOARD_Y0, BOARD_Y1 = -15.0, 22.0
BOARD_R = 1.0
TAB_X0, TAB_X1, TAB_Y1 = -2.5, 9.5, 31.5        # USB-C tab at the back
PCB_HOLES = [(24.8, 19.0), (-16.6, 19.0), (-13.0, -12.6)]   # H1, H2, H3
PCB_LAND_D = 5.0                    # lands under the lid at the holes, LID_GAP tall
PIN_HOLES = (0, 2)                  # printed locating pins in H1 and H3; H2 only gets a land
PIN_D = 1.9                         # in the 2.2 mm holes: 0.15 radial
PIN_LEN = 1.2                       # below the board back (board 1.6)
PIN_TIP_CHAMFER = 0.3

# board clamps: thread-forming screws from below into stub bosses hanging from the lid just outside the
# board outline; a large washer under the pan head overlaps the board's component side and clamps it up
# against a land under the lid
CLAMP_OFF = 1.9                     # screw axis outside the board edge (0.25 gap + 0.85 pilot + 0.8 wall)
CLAMPS = [(BOARD_X0 - CLAMP_OFF, 11.0, (-1, 0)),          # A: left edge, back part (J2 blocks the middle)
          (-10.0, BOARD_Y0 - CLAMP_OFF, (0, -1)),         # B: front edge, as far right as the antenna allows
          (21.5, BOARD_Y1 + CLAMP_OFF, (0, 1))]           # C: back edge, right of the USB tab
                                    # (x, y, outward normal of the board edge); the right edge is blocked by
                                    # the module (X <= 27), RESET/BOOT (X <= 27.75) and the wall
CLAMP_WASHER_D, CLAMP_WASHER_T = 6.0, 0.5       # DIN 9021 M2 (2.2 x 6 x 0.5)
CLAMP_SCREW_L = 4.0                 # M2 x 4 pan head thread-forming
CLAMP_HEAD_D, CLAMP_HEAD_H = 3.8, 1.6
CLAMP_PILOT_D = 1.7
CLAMP_BOSS_D = 5.4                  # stub boss round the screw
CLAMP_FACE_GAP = 0.1                # boss face above the board's component side: the washer bears on the board
CLAMP_LAND_D = 6.0                  # land under the lid over the clamp, LID_GAP tall
CLAMP_SKIN = 0.6                    # lid left over the pilot hole

TOUCH_XY, TOUCH_D = (0.0, -2.7), 11.0           # copper pad on the board back (TS1)
LED_XY = (0.0, 4.7)                             # reverse-mount LED D1, shines up through a slot
LED_SLOT_X, LED_SLOT_Y = 3.48, 3.08             # slot in the board (Edge.Cuts of D1)
USB_LEGS = [(-0.82, 25.72), (-0.82, 29.90), (7.82, 25.72), (7.82, 29.90)]
USB_LEG_PROUD = 1.0                 # shield legs + solder above the board back
USB_LEG_POCKET_W = 2.4              # slot around each pair of legs, in the lid underside
USB_LEG_POCKET_Y0, USB_LEG_POCKET_Y1 = 24.2, 31.4
USB_LEG_POCKET_TOP = BOARD_BACK_Z + 1.4         # 0.4 over the legs; leaves 1.3 of lid

# ───────────────────────── lens (SLA clear resin, translucent) ─────────────────────────
LENS_HOLE_D = 24.0                  # hole in the lid
LENS_CLEAR = 0.2                    # radial, lens to hole and flange to counterbore
LENS_D = LENS_HOLE_D - 2 * LENS_CLEAR           # 23.6
LENS_FLANGE_D = 27.4
LENS_CB_D = LENS_FLANGE_D + 2 * LENS_CLEAR      # 27.8 counterbore under the lid
LENS_CB_TOP_Z = LID_TOP_Z - 1.1     # 28.4: 1.1 of lid left over the flange
LENS_FLANGE_TOP_Z = LENS_CB_TOP_Z - 0.2         # 0.2 axial play: the lens rests on the board
LENS_FLAT = 12.5                    # D-flat of the flange towards the mic (clears the mic gasket, keys rotation)
LENS_CB_FLAT = LENS_FLAT + LENS_CLEAR
LENS_DISH_D, LENS_DISH = 20.0, 0.35 # shallow spherical finger dish
LENS_TOP_CHAMFER = 0.2
LID_HOLE_TOP_CHAMFER = 0.3
LED_DIMPLE_D, LED_DIMPLE = 3.0, 0.8 # light-spreading dimple in the lens underside, over the LED slot

# ───────────────────────── microphone port ─────────────────────────
MIC_XY = (17.0, 10.29)
MIC_HOLE_D = 1.5
MIC_CSK = 0.8                       # 45 degree countersink from the lid top
MIC_RECESS_D = 4.4                  # recess in the lid underside for the foam ring
MIC_RECESS = 0.4                    # recess depth: foam ring 1.0 -> 0.7 (LID_GAP + MIC_RECESS)
MIC_FOAM = (2.0, 4.0, 1.0)          # foam ring ID, OD, thickness

# ───────────────────────── USB-C opening ─────────────────────────
USB_X = 3.5
USB_Z = BOARD_COMP_Z - 1.58         # 23.62: receptacle centre
USB_MOUTH_Y = 32.5
USB_SHELL_W, USB_SHELL_H, USB_SHELL_L = 8.94, 3.16, 7.30
USB_FLAT_Y = 32.7                   # local flat on the inside of the round wall, 0.2 from the mouth
USB_FLAT_Z0 = 18.5                  # the flat starts here (leaves the bottom of the back free for the speaker)
USB_OPEN_W, USB_OPEN_H = 13.1, 7.0  # rounded-rectangle opening through the wall
USB_OPEN_R = 2.0
USB_OPEN_CHAMFER = 0.4
USB_PLUG_W, USB_PLUG_H = 12.35, 6.5 # largest overmould the USB-C spec allows
USB_PLUG_R = 1.5                    # assumed corner radius of that overmould

# ───────────────────────── board locating / support ribs (hang from the lid) ─────────────────────────
RIB_CLEAR = 0.25                    # rib to board edge
RIB_T = 2.0
RIB_BOTTOM_Z = BOARD_COMP_Z - 0.6   # 24.6
FRONT_RIB_X = (-6.0, 6.0)           # stop at the board's front edge (with clamp boss B): takes the plug force
TAB_RIB_Y0 = 23.3                   # ribs either side of the USB tab, from here to the wall

# ───────────────────────── ESP32 module / antenna keep-out ─────────────────────────
ANT_X0, ANT_X1 = 9.0, 27.0
ANT_Y0, ANT_Y1 = -21.0, -15.0
MODULE_H = 3.2
ANT_PLASTIC_MIN = 1.5
ANT_METAL_MIN = 15.0

# ───────────────────────── speaker connector (JST PH, vertical) ─────────────────────────
JST_XY = (-15.0, -0.7)
JST_X, JST_Y, JST_H = 5.0, 8.0, 6.6

# ───────────────────────── RESET / BOOT tact switches (component side) ─────────────────────────
TACT_XY = [(24.0, 13.7), (24.0, 8.0)]

# ───────────────────────── speaker: Same Sky CMS-4017-34SP (bought), on the base, firing down ─────────────────────────
SPK_SHIFT = 10.5                    # speaker moved away from the antenna, along the line from the antenna's
SPK_SHIFT_DIR = (-4.7 / 16.39, 15.7 / 16.39)    # nearest corner (9, -15) through the axis; limit: the locating
SPK_XY = (AXIS[0] + SPK_SHIFT * SPK_SHIFT_DIR[0], AXIS[1] + SPK_SHIFT * SPK_SHIFT_DIR[1])   # ring 0.9 from the wall
SPK_D = 40.0
SPK_D_TOL = 0.3
SPK_FLANGE_T = 1.7
SPK_BASKET_D = 37.0                 # stand-in envelope between flange and shoulder
SPK_MAGNET_D = 23.0
SPK_GASKET_ID, SPK_GASKET_OD = 36.0, 38.8
SPK_OPEN_D = 35.6                   # free area in front of the cone
SPK_TAB_ANGLE = 215.0               # solder tabs point at the JST connector
SPK_FLANGE_TOP_Z = SPK_FRONT_Z + SPK_FLANGE_T   # 4.5
SPK_BASKET_TOP_Z = SPK_FRONT_Z + SPK_SHOULDER   # 14.1
SPK_BACK_Z = SPK_FRONT_Z + SPK_DEPTH            # 20.3

SPK_RING_ID = SPK_D + SPK_D_TOL + 0.3           # 40.6 locating ring on the base
SPK_RING_WALL = 1.3
SPK_RING_TOP_Z = BASE_T + 2.0       # 4.0
SPK_RECESS = 0.6                    # base thinned under the cone: free air = gasket + recess
GRILLE_HOLE_D = 2.8
GRILLE_PITCH = 4.0                  # ring and hole spacing: web 1.2
GRILLE_RINGS = 4

# snap arms: tangential cantilevers on the base, the lip at the free end hooks over the flange
SNAP_ANGLES = (40.0, 160.0, 280.0)  # post angle; the arm runs counter-clockwise from it (clear of the
                                    # wall towards the shift and of the solder tabs)
SNAP_POST_A = 6.0                   # post width, degrees
SNAP_ARM_A = 28.0                   # arm length, degrees (about 10 mm)
SNAP_LIP_A = 5.0
SNAP_ARM_T = 1.2                    # radial thickness
SNAP_TOP_Z = SPK_FLANGE_TOP_Z + 1.7 # 6.2
SNAP_LIP_IN = 0.5                   # lip overlap on the flange (radial)
SNAP_LIP_LAND = 0.4                 # vertical land of the lip before the 45 degree lead-in

# ───────────────────────── base fixing: M2.5 x 8 thread-forming countersunk, into shell bosses ─────────────────────────
BASE_SCREW_R = 30.0                 # from the axis
BASE_SCREW_ANGLES = (5.0, 185.0, 240.0)         # > 15 mm from the antenna, outside the board, clear of the
                                    # speaker (which now fills the back) and of the clamp screws' paths
BASE_BOSS_D = 6.0
BASE_PILOT_D = 2.1
BASE_PILOT_DEPTH = 7.0              # from the base top
BASE_SCREW_CLEAR_D = 2.9
BASE_CSK_D = 5.2                    # 90 degree countersink
BASE_SCREW_HEAD_D = 5.0
BASE_SCREW_L = 8.0

# ───────────────────────── base seat (rebate in the shell rim) ─────────────────────────
LIP_T = 1.2                         # shell wall left outside the base plate
BASE_CLEAR = 0.2                    # radial gap base edge to rebate
R_REBATE = R_OUT - LIP_T            # 34.0
R_BASE = R_REBATE - BASE_CLEAR      # 33.8
HOOK_ANGLE, HOOK_SPAN = 90.0, 50.0  # bevel hook at the back rim (no screw fits there): the base hooks under a
HOOK_SIZE = 1.0                     # 45 degree shelf in the rebate, then swings down onto the screws
HOOK_CLEAR = 0.25

# ───────────────────────── feet ─────────────────────────
FOOT_ANGLES = (40.0, 160.0, 280.0)  # 120 degrees apart, clear of the grille (which moved with the speaker)
FOOT_R = 28.5                       # from the axis
FOOT_D, FOOT_H = 10.0, 4.5          # printed feet: gap under the base 4.5 bare, more with pads
FOOT_PAD_D, FOOT_PAD_DEPTH = 8.3, 0.5   # recess for an 8 mm stick-on bumper
FOOT_PAD_H = 2.2                    # 3M Bumpon SJ5302 (7.9 x 2.2)
FOOT_CHAMFER = 0.6

# ───────────────────────── colours ─────────────────────────
COL_SHELL = (0.16, 0.16, 0.18)      # black PA12
COL_BASE = (0.24, 0.24, 0.26)
COL_LENS = (0.93, 0.94, 0.90)       # translucent white resin
COL_SPK = (0.62, 0.63, 0.66)
COL_GASKET = (0.08, 0.08, 0.08)
COL_METAL = (0.78, 0.78, 0.80)
COL_CONN = (0.92, 0.90, 0.82)


# ───────────────────────── geometry helpers ─────────────────────────
def polar(a_deg, r, c=AXIS):
    a = math.radians(a_deg)
    return (c[0] + r * math.cos(a), c[1] + r * math.sin(a))


def base_screws():
    return [polar(a, BASE_SCREW_R) for a in BASE_SCREW_ANGLES]


def feet():
    return [polar(a, FOOT_R) for a in FOOT_ANGLES]


def mic_dir():
    """Unit vector from the axis to the microphone and the distance."""
    dx, dy = MIC_XY[0] - AXIS[0], MIC_XY[1] - AXIS[1]
    d = math.hypot(dx, dy)
    return dx / d, dy / d, d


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
    """board.step: origin at KiCad (130, 100), back face at Z = 0, parts at +Z, X = x_kicad - 130.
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
    """The four shield legs sticking out of the board back."""
    return Part.makeCompound([cyl(x, y, 1.0, BOARD_BACK_Z, BOARD_BACK_Z + USB_LEG_PROUD) for x, y in USB_LEGS])


def usb_plug():
    """Overmould of a plugged-in cable, 0.5 short of the receptacle mouth."""
    y0 = USB_MOUTH_Y + 0.5
    return Part.Face(rrect_xz(USB_X, USB_Z, USB_PLUG_W, USB_PLUG_H, USB_PLUG_R, y0)).extrude(V(0, 50, 0))


def jst():
    x, y = JST_XY
    return box(x - JST_X / 2, x + JST_X / 2, y - JST_Y / 2, y + JST_Y / 2, BOARD_COMP_Z - JST_H, BOARD_COMP_Z)


def jst_plug():
    x, y = JST_XY
    return box(x - JST_X / 2, x + JST_X / 2, y - JST_Y / 2, y + JST_Y / 2, BOARD_COMP_Z - JST_PLUG_H, BOARD_COMP_Z)


def antenna():
    return box(ANT_X0, ANT_X1, ANT_Y0, ANT_Y1, BOARD_COMP_Z - MODULE_H, BOARD_COMP_Z)


def tact_switches():
    return Part.makeCompound([box(x - 2, x + 2, y - 1.6, y + 1.6, BOARD_COMP_Z - 1.5, BOARD_COMP_Z)
                              for x, y in TACT_XY])


def clamp_screw_z():
    """(washer bottom, head bottom, screw tip) Z of a clamp screw."""
    zw = BOARD_COMP_Z - CLAMP_WASHER_T
    return zw, zw - CLAMP_HEAD_H, zw + CLAMP_SCREW_L


def clamp_washers():
    zw, _, _ = clamp_screw_z()
    return Part.makeCompound([cyl(x, y, CLAMP_WASHER_D, zw, BOARD_COMP_Z) for x, y, _ in CLAMPS])


def clamp_screws():
    """M2 pan head + shank (the washer is separate)."""
    zw, zh, zt = clamp_screw_z()
    return Part.makeCompound([cyl(x, y, CLAMP_HEAD_D, zh, zw).fuse(cyl(x, y, 2.0, zw, zt)) for x, y, _ in CLAMPS])


def clamp_boss_z():
    return BOARD_COMP_Z + CLAMP_FACE_GAP


def base_screw_solids():
    """Countersunk M2.5 x 8 from below: head in the base plate, shank up into the boss."""
    out = []
    for x, y in base_screws():
        h = cone(x, y, BASE_SCREW_HEAD_D, 0.0, 2.5, (BASE_SCREW_HEAD_D - 2.5) / 2)
        out.append(h.fuse(cyl(x, y, 2.5, 0.0, BASE_SCREW_L)))
    return Part.makeCompound(out)


def touch_pad():
    return cyl(TOUCH_XY[0], TOUCH_XY[1], TOUCH_D, BOARD_BACK_Z - 0.035, BOARD_BACK_Z)


def led_slot(z0, z1):
    x, y = LED_XY
    return box(x - LED_SLOT_X / 2, x + LED_SLOT_X / 2, y - LED_SLOT_Y / 2, y + LED_SLOT_Y / 2, z0, z1)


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
