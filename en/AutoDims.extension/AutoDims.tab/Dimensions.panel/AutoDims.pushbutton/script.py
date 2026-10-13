# -*- coding: utf-8 -*-
# Based on DimensionAuto by Aleksandr Iamkovoi (MIT) - https://github.com/aiamkovoi/DimensionAuto
__title__ = u"Auto\nDims"
__doc__ = u"""Auto Dims - automatic dimension chains on plan views.

Places dimension chains for walls and columns relative to grids, the way a person would draw them:
  * one through chain per side of the whole selection (element faces plus grid lines);
  * local chains for hidden elements and for walls with openings;
  * a grid-to-grid chain under the grid bubbles, plus an overall dimension;
  * small dimension texts are moved onto leaders so they do not overlap anything.

Spacing is set in mm on paper and multiplied by the view scale. Minimums follow the Russian
drafting standard GOST 2.307-2011 (first row >= 10 mm, row step >= 7 mm on paper).

The dimension type is configured in Revit (the script only checks it): it should have
45-degree ticks instead of arrows.

How to use:
1. Open a PLAN view and pick a dimension type with 45-degree ticks (see DIM_TYPE_NAME below).
2. Select grids, walls and columns (before running, or with a window after), then press Enter.
   A settings window opens; the defaults suit most plans.
3. Click "Build". The whole result is one undo step (Ctrl+Z). Running again does not duplicate
   identical dimensions; dimensions already on the view are treated as obstacles.
"""

import math

try:
    import clr
    IN_REVIT = True
except ImportError:          # running outside Revit (planner autotests)
    IN_REVIT = False

FT_MM = 304.8                # feet -> mm

# =====================================================================
#  SETTINGS  (may be edited)
# =====================================================================

# Linear dimension type. It MUST be set up per the drafting standard: 45-degree tick, dimension line extension
# past extension lines 1-3 mm, extension line gap 1-5 mm, text height 3.5 mm, text above the line.
# Empty = the project's default dimension type.
DIM_TYPE_NAME = u""

# Distances are in mm ON PAPER (multiplied by the view scale in the model). The drafting standard minimums are built into the code.
FIRST_ROW_MM = 10.0          # outline -> first dimension line (standard: at least 10)
ROW_STEP_MM = 8.0            # between parallel dimension lines (standard: at least 7)

# Grouping (in MODEL mm unless stated as "paper")
CLUSTER_GAP_MM = 2000.0      # elements closer than this gap form one group (building) with its own outline chains
EXPOSE_MAX_MM = 4000.0       # a side's through chain takes an element if nothing blocks the way to the chain and the extension line is not longer
MERGE_GAP_MM = 2500.0        # local chains of neighbouring groups on ONE line are merged if the gap is not larger
MERGE_LINE_TOL_MM = 2.0      # "on the same line": tolerance on distance from the outline, mm on PAPER
SNAP_TOL_MM = 6.0            # align neighbouring chains on one side if their lines are closer (mm on PAPER)
FACADE_TOL_MM = 400.0        # an element "faces a side" of the group if it is no farther than this from the group boundary
BINDING_MAX_MM = 1500.0      # binding to the nearest grid OUTSIDE the range: no farther than
BINDING_FALLBACK_MM = 10000.0  # if no grids are nearby: bind to the nearest one, no farther than
COINCIDE_TOL_MM = 3.0        # coordinates closer than this are treated as one (grid takes priority over a face)
AXIS_SPLIT_MAX_MM = 2500.0   # a grid passing through an element shorter than this (pylon, angle) is included in the chain: E-G-E
AXIS_NEAR_MM = 300.0         # a grid next to a face (not through the element) is also included: "20", "50", etc.

# What to build
GLOBAL_CHAINS = True         # through chains on the sides of the whole selection (as a person does); False - per group only
GRID_BUBBLE_ONLY = True      # only grids with a visible bubble on this view take part in dimensions (auxiliary ones do not)
GRID_CHAIN = True            # "grid-to-grid" chain as the outermost row
GRID_OVERALL = True          # overall dimension between the extreme grids (if there are >= 3 grids)
GRID_SIDE_U = u"top"         # where the chain of vertical grids goes if bubbles do not tell: top | bottom
GRID_SIDE_V = u"left"        # where the chain of horizontal grids goes if bubbles do not tell: left | right
GROUP_OVERALL = False        # overall dimension over the element chain (the standard allows it; off by default - fewer dimensions)
DIM_INTERIOR = True          # elements whose faces are in no chain get separate local dimensions
ALIGN_CHAINS = True          # align neighbouring chains on one side to a common line
BOTH_SIDES = False           # True - put the chain on both opposite sides even if they are identical
FORCE_BLOCKED = False        # True - if there is no room, still place the chain (over elements); False - skip it and report

# What to take from the model
INCLUDE_CATEGORIES = [u"OST_Walls", u"OST_StructuralColumns", u"OST_Columns"]   # you can add u"OST_StructuralFoundation", u"OST_GenericModel"
GRID_EXCLUDE_REGEX = u""     # grid names to ignore (regular expression), e.g. u"/" - grids like "4/1"; empty - not used
INTERMEDIATE_FACES = True    # for families (pylons, angles) also take intermediate faces - the inner corner of an L-shaped element, etc.
WALL_INTER_FACES = True      # for walls with openings also take opening edges (inner faces); dimensions follow the openings
INTER_MIN_MM = 50.0          # an intermediate face must be no closer than this to the extreme ones
INTER_MAX_PER_AXIS = 3       # at most this many intermediate faces per axis (otherwise complex families produce noise)
MIN_ELEMENT_MM = 50.0        # elements thinner than this are skipped (junk)
RECOVER_FACE_TOL_MM = 150.0  # a missing end face of a wall (cut by a join) is taken from a neighbour if its face is no farther than
BUBBLE_END0_IS_P0 = False    # does the grid end DatumEnds.End0 coincide with GetEndPoint(0)? In real views it is sometimes the opposite
                             # (checked on your plans): if the grid chain ends up NOT where the bubbles are, switch this

# Texts (if they could not be read from the dimension type)
TEXT_HEIGHT_MM = 3.5         # digit height on paper
DIGIT_WIDTH_RATIO = 0.58     # digit width / digit height at width factor 1.0 (drafting-standard font type A)
SHIFT_MAX_MM = 16.0         # maximum shift of a number along the line on a leader, mm on paper
CAND_MAX = 300
CORRIDOR_MIN_MM = 1700.0      # a local chain needs a free passage outward of at least this (two leader levels), otherwise another side is tried
THROUGH_THIN_MM = 600.0     # a through chain passes through elements no thicker than this (walls across the line)
GROUP_NEAR_MM = 600.0       # elements that did not fit and are closer than this are placed as one common chain
LEADER_LEVELS_MAX = 3        # maximum number of leader "levels" for small dimensions

# Internal
AVOID_GRID_TEXT = True       # dimension numbers must not lie on grid lines (the layout shifts them or moves them onto a leader)
GRID_CLEAR_MM = 0.5          # mm on paper: gap between a number and a grid line




# =====================================================================
#  WINDOW PARAMETERS (which settings are shown and within what limits; defaults come from the settings above)
# =====================================================================

# (setting name, title, hint on what it affects)
UI_CHECKS = [
    ("GLOBAL_CHAINS", u"Through chains on the sides",
     u"One common dimension chain on each side of the whole selection. Turn off if you only need per-building chains."),
    ("GRID_CHAIN", u"Grid-to-grid chain",
     u"Dimensions between adjacent grids - the outermost row, under the bubbles."),
    ("GRID_OVERALL", u"Overall dimension between the extreme grids",
     u"A single dimension from the first to the last grid (if there are three or more grids)."),
    ("GRID_BUBBLE_ONLY", u"Only grids with a bubble on this view",
     u"Auxiliary lines without a bubble do not take part in dimensions."),
    ("DIM_INTERIOR", u"Local dimensions for hidden elements",
     u"Columns, walls and pylons that are not in the common chains get their own short chains (including along wall bodies)."),
    ("WALL_INTER_FACES", u"Dimensions for wall openings",
     u"Width of openings and piers (by opening edges). Turn off if openings need no dimensions."),
    ("AVOID_GRID_TEXT", u"Numbers do not lie on grid lines",
     u"Small numbers are shifted or moved onto leaders so they do not cross grids. Turning it off gives fewer leaders, but numbers may lie on grids."),
    ("GROUP_OVERALL", u"Overall dimension over each element chain",
     u"Adds a total dimension above the chain. Off by default - to keep the number of dimensions minimal."),
    ("BOTH_SIDES", u"Duplicate identical chains on the opposite side",
     u"If chains on both sides are identical, both are placed. By default only one."),
]

# (setting name, title, hint, minimum, maximum, unit, integer?)
UI_NUMBERS = [
    ("FIRST_ROW_MM", u"Offset from outline to first line",
     u"Distance from the building to the first dimension line. Recommended 10-15; below 10 is not allowed (drafting standard minimum). "
     u"More - more room around the plan, but dimensions are farther from it.",
     10, 30, u"mm on paper", False),
    ("ROW_STEP_MM", u"Step between dimension lines",
     u"Distance between parallel dimension lines. Recommended 8-12; below 7 is not allowed (drafting standard minimum). "
     u"More - roomier, but the dimension band is taller.",
     7, 20, u"mm on paper", False),
    ("LEADER_LEVELS_MAX", u"Leader levels for small numbers",
     u"How many leader levels may be used for small dimensions. Recommended 2-4. "
     u"More - fewer overlaps, but a wider band around the dimension.",
     1, 6, u"pcs", True),
    ("CLUSTER_GAP_MM", u"Gap within which walls count as one building",
     u"Recommended 1000-4000. Less - more separate groups and chains; more - larger common chains.",
     200, 10000, u"mm in model", False),
    ("EXPOSE_MAX_MM", u"Maximum extension line length to far elements",
     u"Recommended 3000-6000. More - more faces get into the through chain, but extension lines are longer; "
     u"less - far elements get local chains.",
     1000, 15000, u"mm in model", False),
]


def apply_ui_settings(values):
    """values: {setting name: value} -> module settings (before Params is built). Unknown and invalid
    values are ignored."""
    g = globals()
    checks = set(item[0] for item in UI_CHECKS)
    numbers = dict((item[0], item) for item in UI_NUMBERS)
    for name, val in values.items():
        if name in checks:
            g[name] = bool(val)
        elif name in numbers:
            (_n, _t, _h, lo, hi, _u, is_int) = numbers[name]
            try:
                v = float(val)
            except (TypeError, ValueError):
                continue
            if lo <= v <= hi:
                g[name] = int(round(v)) if is_int else v


# =====================================================================
#  PLANNER  (pure Python - does not use the Revit API)
#  All coordinates are in the local (u, v) system, model mm.
#  u - right, v - up; the system is rotated to the main grid direction.
# =====================================================================

SIDE_OUT = {'top': 1, 'right': 1, 'bottom': -1, 'left': -1}      # "outward" direction along the perpendicular
SIDE_AXIS = {'top': 'u', 'bottom': 'u', 'right': 'v', 'left': 'v'}  # along which axis the chain is measured
SIDE_RU = {'top': u"top", 'bottom': u"bottom", 'right': u"right", 'left': u"left"}
AXES = (('u', ('top', 'bottom')), ('v', ('right', 'left')))
T0 = 0.8                     # mm on paper: gap between the dimension line and the number (level 0)


class Params(object):
    """Planner parameters. *_paper - mm on paper, the rest - model mm."""

    def __init__(self, scale=100.0):
        self.scale = float(scale) if scale and scale > 0 else 100.0
        self.text_h_paper = float(TEXT_HEIGHT_MM)
        self.digit_ratio = float(DIGIT_WIDTH_RATIO)
        self.width_factor = 1.0
        self.first_row_paper = max(float(FIRST_ROW_MM), 10.0)   # drafting standard minimum
        self.row_step_paper = max(float(ROW_STEP_MM), 7.0)      # drafting standard minimum
        self.merge_line_paper = float(MERGE_LINE_TOL_MM)
        self.snap_paper = float(SNAP_TOL_MM)
        self.cluster_gap = float(CLUSTER_GAP_MM)
        self.expose_max = float(EXPOSE_MAX_MM)
        self.merge_gap = float(MERGE_GAP_MM)
        self.facade_tol = float(FACADE_TOL_MM)
        self.binding_max = float(BINDING_MAX_MM)
        self.binding_fallback = float(BINDING_FALLBACK_MM)
        self.coincide_tol = float(COINCIDE_TOL_MM)
        self.axis_split_max = float(AXIS_SPLIT_MAX_MM)
        self.axis_near = float(AXIS_NEAR_MM)
        self.max_levels = max(1, int(LEADER_LEVELS_MAX))
        self.global_chains = GLOBAL_CHAINS
        self.grid_bubble_only = GRID_BUBBLE_ONLY
        self.grid_out_u = -1 if GRID_SIDE_U == u"bottom" else 1
        self.grid_out_v = 1 if GRID_SIDE_V == u"right" else -1
        self.force_blocked = FORCE_BLOCKED
        self.grid_chain = GRID_CHAIN
        self.grid_overall = GRID_OVERALL
        self.group_overall = GROUP_OVERALL
        self.dim_interior = DIM_INTERIOR
        self.align = ALIGN_CHAINS
        self.both_sides = BOTH_SIDES

    def mm(self, paper):
        """mm on paper -> model mm."""
        return paper * self.scale

    def digit_w(self):
        """Width of one digit, mm on paper."""
        return self.text_h_paper * self.digit_ratio * self.width_factor


class RefItem(object):
    """One chain reference: coordinate along the measuring axis + Revit reference object."""

    def __init__(self, pos, ref, kind, label=u"", anchor=None, srcs=None):
        self.pos = pos          # coordinate along the chain, mm
        self.ref = ref          # Reference (an opaque object for the planner)
        self.kind = kind        # 'face' | 'grid'
        self.label = label
        self.anchor = anchor    # where the extension line starts (perpendicular coordinate)
        self.srcs = list(srcs) if srcs else []   # elements whose faces lie at this position (for "coverage" accounting)


class ElemInfo(object):
    """An element (wall/column) in the local system."""

    def __init__(self, key, label, kind, u0, u1, v0, v1, faces_u=None, faces_v=None, element=None):
        self.key = key
        self.label = label
        self.kind = kind
        self.u0, self.u1, self.v0, self.v1 = u0, u1, v0, v1
        self.faces_u = faces_u or []     # [(pos, ref), (pos, ref)] extreme faces, normal || u
        self.faces_v = faces_v or []     # extreme faces, normal || v
        self.element = element
        self.cid = None
        self.all_u = []                  # ALL planar faces with normal || u: [(pos, ref)] - for recovering end faces from neighbours
        self.all_v = []
        self.inter_u = []                # intermediate wall faces (openings etc.): [(pos, ref, area)] - only exported for now
        self.inter_v = []

    def box(self):
        return (self.u0, self.v0, self.u1, self.v1)

    def edge(self, side):
        """Element boundary on side `side` (where extension lines start)."""
        if side == 'top':
            return self.v1
        if side == 'bottom':
            return self.v0
        if side == 'right':
            return self.u1
        return self.u0


class GridInfo(object):
    """A grid in the local system."""

    def __init__(self, key, name, axis, pos, ref, lo, hi, bubble_side=0, element=None, has_bubble=None):
        self.has_bubble = has_bubble     # True/False - whether a bubble is visible on this view; None - unknown
        self.key = key
        self.name = name
        self.axis = axis            # 'u' - the axis is measured along u (the line runs along v), pos - the u coordinate
        self.pos = pos
        self.ref = ref
        self.lo = lo                # extent of the grid line along the perpendicular coordinate
        self.hi = hi
        self.bubble_side = bubble_side   # +1/-1 - which end has the bubble (along the perpendicular axis), 0 - unknown
        self.element = element


class Cluster(object):
    """A group of nearby elements."""
    _counter = [0]

    def __init__(self, elems):
        Cluster._counter[0] += 1
        self.cid = Cluster._counter[0]
        self.elems = list(elems)
        for e in self.elems:
            e.cid = self.cid
        self.facade = {'top': [], 'right': [], 'bottom': [], 'left': []}
        self.interior = []
        self.u0 = min(e.u0 for e in elems)
        self.u1 = max(e.u1 for e in elems)
        self.v0 = min(e.v0 for e in elems)
        self.v1 = max(e.v1 for e in elems)

    def area(self):
        return (self.u1 - self.u0) * (self.v1 - self.v0)

    def center(self):
        return ((self.u0 + self.u1) / 2.0, (self.v0 + self.v1) / 2.0)

    def boundary(self, side):
        if side == 'top':
            return self.v1
        if side == 'bottom':
            return self.v0
        if side == 'right':
            return self.u1
        return self.u0

    def classify(self, tol):
        """Which elements face each side of the group outline; the rest are interior."""
        f = {'top': [], 'right': [], 'bottom': [], 'left': []}
        for e in self.elems:
            if e.v1 >= self.v1 - tol:
                f['top'].append(e)
            if e.v0 <= self.v0 + tol:
                f['bottom'].append(e)
            if e.u1 >= self.u1 - tol:
                f['right'].append(e)
            if e.u0 <= self.u0 + tol:
                f['left'].append(e)
        self.facade = f
        used = set()
        for lst in f.values():
            for e in lst:
                used.add(id(e))
        self.interior = [e for e in self.elems if id(e) not in used]


class ChainPlan(object):
    """One dimension chain (one dimension line)."""

    def __init__(self, kind, side, items, own=None, gids=None, inner=0.0):
        self.kind = kind                # 'elements' | 'satellite' | 'overall' | 'grids' | 'grids_overall'
        self.side = side
        self.axis = SIDE_AXIS[side]
        self.out = SIDE_OUT[side]
        self.items = items
        self.own = set(own) if own else set()      # id() of the elements the chain "serves"
        self.gids = set(gids) if gids else set()   # ids of groups (for main chains)
        self.inner = inner              # outline boundary (where extension lines start)
        self.inner_lo = inner           # spread of the boundaries of merged chains (so that merging does not "drift")
        self.inner_hi = inner
        self.line = 0.0                 # coordinate of the dimension line along the perpendicular, mm
        self.band = 0.0                 # band from the line outward for texts/leaders, mm
        self.zone = None                # "core": from the outline to the dimension line (u0, v0, u1, v1)
        self.full_zone = None           # core + band of numbers/leaders + numbers beyond the chain ends
        self.texts = []                 # per segment: (level, shift along the line in mm)
        self.max_level = 0
        self.extent = None
        self.warn = []
        self.alt = None                 # fallback variant (opposite side)
        self.weight = 0.0               # placement order: large groups first
        self.dim = None                 # the created Revit dimension (filled in by the executor)
        self._obs = None                # cache: dimension line and numbers (rectangles)
        self._wit = None                # cache: extension lines (rectangles)
        self.is_global = False          # through chain of a side of the whole selection

    def l0_out(self):
        """By default the level 0 number lies on the outer side of the line (above a horizontal one / left of a vertical one)."""
        return self.side in ('top', 'left')

    def rng(self):
        return (self.items[0].pos, self.items[-1].pos)


class Plan(object):
    def __init__(self):
        self.chains = []
        self.clusters = []
        self.skipped = []               # (label, reason)
        self.notes = []


# ---------------------------------------------------------------------
#  Geometry utilities
# ---------------------------------------------------------------------

def box_intersects(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def inflate(b, m):
    return (b[0] - m, b[1] - m, b[2] + m, b[3] + m)


def elem_gap(a, b):
    gu = max(a.u0 - b.u1, b.u0 - a.u1, 0.0)
    gv = max(a.v0 - b.v1, b.v0 - a.v1, 0.0)
    return math.hypot(gu, gv)


def seg_rect_hit(px, py, qx, qy, rx0, ry0, rx1, ry1):
    """Whether segment PQ intersects a rectangle (Liang-Barsky)."""
    dx = qx - px
    dy = qy - py
    t0, t1 = 0.0, 1.0
    for (p, q) in ((-dx, px - rx0), (dx, rx1 - px), (-dy, py - ry0), (dy, ry1 - py)):
        if p == 0:
            if q < 0:
                return False
        else:
            r = q / float(p)
            if p < 0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return True


def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def segs_cross(ax, ay, bx, by, cx, cy, dx, dy):
    """Proper intersection of segments AB and CD."""
    o1 = _orient(ax, ay, bx, by, cx, cy)
    o2 = _orient(ax, ay, bx, by, dx, dy)
    o3 = _orient(cx, cy, dx, dy, ax, ay)
    o4 = _orient(cx, cy, dx, dy, bx, by)
    return (o1 * o2 < 0) and (o3 * o4 < 0)


def build_clusters(elems, gap):
    """Connected components of elements by gap <= gap. Large groups first."""
    n = len(elems)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if elem_gap(elems[i], elems[j]) <= gap:
                ri = find(i)
                rj = find(j)
                if ri != rj:
                    parent[rj] = ri
    groups = {}
    order = []
    for i in range(n):
        r = find(i)
        if r not in groups:
            groups[r] = []
            order.append(r)
        groups[r].append(elems[i])
    clusters = [Cluster(groups[r]) for r in order]
    clusters.sort(key=lambda c: -c.area())
    return clusters


# ---------------------------------------------------------------------
#  Occupied zones (so chains of different groups do not intersect)
# ---------------------------------------------------------------------

class Layout(object):
    def __init__(self, prm):
        self.prm = prm
        self.boxes = []      # (element id, bbox)
        self.zones = []      # chains with a placed zone
        self.fixed = []      # rectangles of dimensions already on the view (not ours): they must not be crossed

    def add_elems(self, elems):
        for e in elems:
            self.boxes.append((id(e), e.box()))

    def add_chain(self, ch):
        if ch not in self.zones:
            self.zones.append(ch)

    def remove_chain(self, ch):
        if ch in self.zones:
            self.zones.remove(ch)

    def blocking(self, ch):
        """How many conflicts a chain has: foreign elements in its zone and intersections with real lines/numbers of other chains."""
        prm = self.prm
        m = prm.mm(1.0)
        n = 0
        zone = ch.zone
        for (eid, b) in self.boxes:
            if eid in ch.own:
                continue
            if box_intersects(zone, inflate(b, m)):
                n += 1
        my_dim = dimline_rect(ch, prm)
        my_wit = witness_rects(ch, prm)
        for r in self.fixed:
            if box_intersects(my_dim, r):
                n += 1
                continue
            for w in my_wit:
                if box_intersects(w, r):
                    n += 1
                    break
        if not self.zones:
            return n
        near = prm.mm(7.0)
        for o in self.zones:
            if o is ch:
                continue
            if ch.gids and o.gids and (ch.gids & o.gids):
                continue        # chains of one group do not interfere with each other at outline corners
            o_dim = dimline_rect(o, prm)
            hit = False
            if box_intersects(my_dim, o_dim):
                hit = True
            if not hit:
                for w in witness_rects(o, prm):
                    if box_intersects(my_dim, w):
                        hit = True
                        break
            if not hit:
                for w in my_wit:
                    if box_intersects(w, o_dim):
                        hit = True
                        break
            if not hit:
                for r in chain_text_rects(o, prm):
                    if box_intersects(my_dim, r):
                        hit = True
                        break
            if not hit and o.axis == ch.axis:
                a0, a1 = ch.rng()
                b0, b1 = o.rng()
                if a0 < b1 and b0 < a1 and abs(o.line - ch.line) < near:
                    hit = True       # parallel dimension lines closer than 7 mm (drafting standard minimum)
            if hit:
                n += 1
        return n

    def edge(self, side, with_elems=True, with_zones=True):
        """The outermost coordinate on side `side` among elements/zones (None if empty)."""
        best = None
        pool = []
        if with_elems:
            pool += [b for (i, b) in self.boxes]
        if with_zones:
            pool += [c.full_zone or c.zone for c in self.zones if c.zone is not None]
        for b in pool:
            if side == 'top':
                val = b[3]
                if best is None or val > best:
                    best = val
            elif side == 'right':
                val = b[2]
                if best is None or val > best:
                    best = val
            elif side == 'bottom':
                val = b[1]
                if best is None or val < best:
                    best = val
            else:
                val = b[0]
                if best is None or val < best:
                    best = val
        return best


# ---------------------------------------------------------------------
#  Chain: references
# ---------------------------------------------------------------------

def merge_items(items, tol):
    """Sort by coordinate + collapse coinciding ones (grid takes priority over a face); sources are merged."""
    items = sorted(items, key=lambda i: (i.pos, 0 if i.kind == 'grid' else 1))
    out = []
    for it in items:
        if out and abs(it.pos - out[-1].pos) <= tol:
            last = out[-1]
            if it.kind == 'grid' and last.kind != 'grid':
                it.srcs = list(last.srcs) + list(it.srcs)
                out[-1] = it
            else:
                last.srcs = list(last.srcs) + list(it.srcs)
            continue
        out.append(it)
    return out


def face_exposed(e, pos, side, elems, tol):
    """A face (position pos along the chain) is visible from side `side`: the extension line does not hit a foreign element."""
    axis = SIDE_AXIS[side]
    edge = e.edge(side)
    for o in elems:
        if o is e:
            continue
        if side == 'top':
            if not o.v1 > edge + tol:
                continue
        elif side == 'bottom':
            if not o.v0 < edge - tol:
                continue
        elif side == 'right':
            if not o.u1 > edge + tol:
                continue
        else:
            if not o.u0 < edge - tol:
                continue
        lo, hi = (o.u0, o.u1) if axis == 'u' else (o.v0, o.v1)
        if lo + tol < pos < hi - tol:
            return False
    return True


def attach_grids(items, axis, grids, prm, single):
    """Add grids to the faces: those through the range + binding to the nearest outside ones (for a single element - to ONE)."""
    tol = prm.coincide_tol
    lo = min(i.pos for i in items)
    hi = max(i.pos for i in items)
    cand = [g for g in grids if g.axis == axis]
    # which grids inside the range are needed: through a short element (E-G-E), in a gap between elements,
    # or next to a face; a grid inside a long wall far from faces does not split the chain
    spans = []
    seen = set()
    for it in items:
        for e in it.srcs:
            if id(e) in seen:
                continue
            seen.add(id(e))
            a0, a1 = (e.u0, e.u1) if axis == 'u' else (e.v0, e.v1)
            spans.append((a0, a1))
    face_pos = [it.pos for it in items]

    def wanted(g):
        inside_any = False
        for (a0, a1) in spans:
            if a0 - tol <= g.pos <= a1 + tol:
                inside_any = True
                if a1 - a0 <= prm.axis_split_max:
                    return True                      # through a short element
        if not inside_any:
            return True                              # in a gap between elements
        for (a0, a1) in spans:                       # next to an element face, but not through it
            if a0 - tol <= g.pos <= a1 + tol:
                continue
            for p in face_pos:
                if abs(g.pos - p) <= prm.axis_near:
                    return True
        return False

    chosen = [g for g in cand if lo - tol <= g.pos <= hi + tol and wanted(g)]
    below = [g for g in cand if g.pos < lo - tol]
    above = [g for g in cand if g.pos > hi + tol]
    nb = max(below, key=lambda x: x.pos) if below else None
    na = min(above, key=lambda x: x.pos) if above else None
    db = (lo - nb.pos) if nb is not None else None
    da = (na.pos - hi) if na is not None else None
    if single:
        # single element: if a grid passes through it - E-G-E; otherwise bind to ONE nearest grid
        if not chosen:
            opts = []
            if db is not None and db <= prm.binding_max:
                opts.append((db, nb))
            if da is not None and da <= prm.binding_max:
                opts.append((da, na))
            if opts:
                opts.sort(key=lambda x: x[0])
                chosen.append(opts[0][1])
    else:
        # building/group: bind to the nearest grids on both sides
        if nb is not None and db <= prm.binding_max:
            chosen.append(nb)
        if na is not None and da <= prm.binding_max:
            chosen.append(na)
    inside_cnt = len([g for g in cand if lo - tol <= g.pos <= hi + tol])
    if not chosen and cand and inside_cnt == 0:
        # no grids nearby: bind to the nearest one while it is not too far
        def dist(g):
            if g.pos < lo:
                return lo - g.pos
            if g.pos > hi:
                return g.pos - hi
            return 0.0
        g = min(cand, key=dist)
        if dist(g) <= prm.binding_fallback:
            chosen.append(g)
    out = list(items)
    for g in chosen:
        out.append(RefItem(g.pos, g.ref, 'grid', g.name, None))
    return merge_items(out, tol)


def side_items(cl, side, grids, prm):
    """Chain references on side `side` of group cl: visible faces of facade elements + grids + binding."""
    axis = SIDE_AXIS[side]
    tol = prm.coincide_tol
    items = []
    for e in cl.facade[side]:
        faces = e.faces_u if axis == 'u' else e.faces_v
        for (pos, ref) in faces:
            if face_exposed(e, pos, side, cl.elems, tol):
                items.append(RefItem(pos, ref, 'face', e.label, e.edge(side), [e]))
    if len(items) < 1:
        return []
    return attach_grids(items, axis, grids, prm, len(cl.elems) == 1)


GLOBAL_GAP_MAX = 12000.0     # mm: a through chain breaks if the gap between neighbouring references is larger
GLOBAL_BOTH_MIN_ELEMS = 3    # through chains on both sides of an axis are always placed if each has at least this many elements


def global_side_items(elems, side, grids, prm):
    """Through chain of a side of the whole selection: faces of ALL elements that have nothing blocking them on this side
    and whose extension line is not longer than EXPOSE_MAX. Returns (list_of_reference_chains, boundary)."""
    axis = SIDE_AXIS[side]
    out = SIDE_OUT[side]
    tol = prm.coincide_tol
    if side == 'top':
        B = max(e.v1 for e in elems)
    elif side == 'bottom':
        B = min(e.v0 for e in elems)
    elif side == 'right':
        B = max(e.u1 for e in elems)
    else:
        B = min(e.u0 for e in elems)
    maxd = prm.expose_max - prm.mm(prm.first_row_paper)
    items = []
    for e in elems:
        dist = (B - e.edge(side)) * out
        if dist > maxd + 1e-6:
            continue
        faces = e.faces_u if axis == 'u' else e.faces_v
        if not faces:
            continue
        ok = True
        for (pos, ref) in faces:
            if not face_exposed(e, pos, side, elems, tol):
                ok = False
                break
        if not ok:
            continue
        for (pos, ref) in faces:
            items.append(RefItem(pos, ref, 'face', e.label, e.edge(side), [e]))
    if len(items) < 2:
        return [], B
    items = merge_items(items, tol)
    # cut into sections at large gaps (different buildings far apart - different chains)
    runs = [[items[0]]]
    for it in items[1:]:
        if it.pos - runs[-1][-1].pos > GLOBAL_GAP_MAX:
            runs.append([it])
        else:
            runs[-1].append(it)
    res = []
    for r in runs:
        if len(r) < 2:
            continue
        res.append(attach_grids(r, axis, grids, prm, False))
    return res, B


def covers(a_items, b_items, tol):
    """All positions of b are present in a."""
    for it in b_items:
        found = False
        for jt in a_items:
            if abs(it.pos - jt.pos) <= tol:
                found = True
                break
        if not found:
            return False
    return True


# ---------------------------------------------------------------------
#  Texts: what fits goes in the centre, the rest goes outward / onto leaders in a staggered order
# ---------------------------------------------------------------------

def level_d(prm, level):
    """Bottom edge of a number on a leader of the given level, mm on paper from the dimension line (outward)."""
    h = prm.text_h_paper
    return (T0 + h + 1.8) + (level - 1) * (h + 1.6)


def band_paper(prm, max_level, l0_out):
    h = prm.text_h_paper
    if max_level <= 0:
        return (T0 + h + 0.8) if l0_out else 2.0
    return level_d(prm, max_level) + h + 0.8


def to_world(axis, along, perp):
    """(along the chain, across) -> (u, v)."""
    if axis == 'u':
        return (along, perp)
    return (perp, along)


def text_world_rect(ch, prm, level, a0, a1):
    """Rectangle of a number in model mm. a0, a1 - bounds along the chain (model mm)."""
    sc = prm.scale
    h = prm.text_h_paper
    if level == 0:
        # default position in Revit: above a horizontal line / left of a vertical one
        if ch.axis == 'u':
            return (a0, ch.line + T0 * sc, a1, ch.line + (T0 + h) * sc)
        return (ch.line - (T0 + h) * sc, a0, ch.line - T0 * sc, a1)
    d = level_d(prm, level)
    if ch.axis == 'u':
        if ch.out > 0:
            return (a0, ch.line + d * sc, a1, ch.line + (d + h) * sc)
        return (a0, ch.line - (d + h) * sc, a1, ch.line - d * sc)
    if ch.out > 0:
        return (ch.line + d * sc, a0, ch.line + (d + h) * sc, a1)
    return (ch.line - (d + h) * sc, a0, ch.line - d * sc, a1)


def leader_world(ch, prm, mid, x, level):
    """Leader: from the dimension line (segment midpoint) to the number's shelf. Returns ((u,v),(u,v)) in model mm."""
    sc = prm.scale
    d = level_d(prm, level)
    p = to_world(ch.axis, mid * sc, ch.line)
    q = to_world(ch.axis, x * sc, ch.line + ch.out * (d - 0.3) * sc)
    return p, q


def _plan_texts(items, prm, l0_out, blocked, leader_blocked, LV):
    """For each chain segment choose the position of the number.

    Returns (texts, max_level, extent_model_mm, unresolved_count):
      texts[i] = (level, shift_along_line_model_mm)
        level 0, shift 0     - number in its place (centred on the segment);
        level 0, shift != 0  - number moved outward past the chain end (onto the line extension);
        level >= 1           - number on a leader raised outward by a "floor" (staggered order).
    blocked(level, x0, x1)         - True if the number (mm on paper along the chain) hits a foreign object;
    leader_blocked(mid, x, level)  - the same for the leader.
    """
    n = len(items) - 1
    if n <= 0:
        return [], 0, None, 0
    sc = prm.scale
    h = prm.text_h_paper
    dw = prm.digit_w()
    pad = 0.8
    gap = 0.8
    xs = [it.pos / sc for it in items]
    ws = []
    for i in range(n):
        val = int(round(items[i + 1].pos - items[i].pos))
        ws.append(len(str(abs(val))) * dw)

    texts = [None] * n
    boxes = {}
    leaders = []        # (mid, x, y_of_end) - mm on paper

    def put(level, x0, x1):
        boxes.setdefault(level, []).append((x0, x1))

    def unput(level):
        boxes[level].pop()

    def free(level, x0, x1):
        for (p0, p1) in boxes.get(level, []):
            if x0 < p1 + gap and p0 < x1 + gap:
                return False
        if level >= 1:
            d = level_d(prm, level)
            for (m2, x2, qy2) in leaders:
                if seg_rect_hit(m2, 0.0, x2, qy2, x0 - 0.3, d, x1 + 0.3, d + h):
                    return False
        if blocked is not None and blocked(level, x0, x1):
            return False
        return True

    def leader_ok(m, x, level):
        qy = level_d(prm, level) - 0.3
        if l0_out:
            for (b0, b1) in boxes.get(0, []):
                if seg_rect_hit(m, 0.0, x, qy, b0 - 0.3, T0 - 0.2, b1 + 0.3, T0 + h + 0.3):
                    return False
        for lv in range(1, level):
            d = level_d(prm, lv)
            for (b0, b1) in boxes.get(lv, []):
                if seg_rect_hit(m, 0.0, x, qy, b0 - 0.3, d, b1 + 0.3, d + h):
                    return False
        for (m2, x2, qy2) in leaders:
            if segs_cross(m, 0.0, x, qy, m2, 0.0, x2, qy2):
                return False
        if leader_blocked is not None and leader_blocked(m, x, level):
            return False
        return True

    small = []
    for i in range(n):
        seglen = xs[i + 1] - xs[i]
        mid = (xs[i] + xs[i + 1]) / 2.0
        x0, x1 = mid - ws[i] / 2.0, mid + ws[i] / 2.0
        if seglen >= ws[i] + 2 * pad:
            if not (blocked is not None and blocked(0, x0, x1)):
                texts[i] = (0, 0.0)
                put(0, x0, x1)
                continue
            # the centre is occupied by a foreign object: shift the number ALONG the segment (it stays inside it)
            slack = (seglen - ws[i] - 2 * pad) / 2.0
            k = 1
            moved = False
            while k * 0.5 <= slack + 1e-9 and not moved:
                for sgn in (1.0, -1.0):
                    s = sgn * k * 0.5
                    if free(0, x0 + s, x1 + s):
                        texts[i] = (0, s * sc)
                        put(0, x0 + s, x1 + s)
                        moved = True
                        break
                k += 1
            if moved:
                continue
        small.append(i)

    # 1) small END segments: move the number outward along the line (drafting standard rule)
    ends = [0] if n == 1 else [0, n - 1]
    for i in ends:
        if i not in small:
            continue
        mid = (xs[i] + xs[i + 1]) / 2.0
        if n == 1:
            opts = [(xs[1] + pad, xs[1] + pad + ws[i]), (xs[0] - pad - ws[i], xs[0] - pad)]
        elif i == 0:
            opts = [(xs[0] - pad - ws[i], xs[0] - pad)]
        else:
            opts = [(xs[n] + pad, xs[n] + pad + ws[i])]
        for (x0, x1) in opts:
            if free(0, x0, x1):
                texts[i] = (0, ((x0 + x1) / 2.0 - mid) * sc)
                put(0, x0, x1)
                small.remove(i)
                break

    # 2) the remaining small ones - leaders. Backtracking search: first try to fit in 1 floor, then 2, 3
    centre = (xs[0] + xs[-1]) / 2.0
    step = 0.5
    order = sorted(small)
    overflow = 0
    budget = [2500]            # total search budget per chain (otherwise dense chains blow up the running time)
    if order:
        solved = False
        for lmax in range(1, LV + 1):
            if budget[0] <= 0:
                break
            cand_lists = []
            for i in order:
                mid = (xs[i] + xs[i + 1]) / 2.0
                w = ws[i]
                smax = max(SHIFT_MAX_MM, 2.2 * w)
                toward = -1.0 if mid > centre else 1.0
                cl = []
                for level in range(1, lmax + 1):
                    k = 0
                    while k * step <= smax + 1e-9:
                        for sgn in ((0.0,) if k == 0 else (toward, -toward)):
                            s = sgn * k * step
                            cl.append((level * 6.0 + abs(s), level, s))
                        k += 1
                cl.sort(key=lambda c: c[0])
                cand_lists.append(cl[:CAND_MAX])
            assign = [None] * len(order)

            def rec(k):
                if k == len(order):
                    return True
                budget[0] -= 1
                if budget[0] <= 0:
                    return False
                i = order[k]
                mid = (xs[i] + xs[i + 1]) / 2.0
                w = ws[i]
                for (cost, level, s) in cand_lists[k]:
                    x = mid + s
                    x0, x1 = x - w / 2.0, x + w / 2.0
                    if not free(level, x0, x1):
                        continue
                    if not leader_ok(mid, x, level):
                        continue
                    put(level, x0, x1)
                    leaders.append((mid, x, level_d(prm, level) - 0.3))
                    assign[k] = (level, s)
                    if rec(k + 1):
                        return True
                    leaders.pop()
                    unput(level)
                    assign[k] = None
                return False

            if rec(0):
                solved = True
                break
        if solved:
            for k, i in enumerate(order):
                texts[i] = (assign[k][0], assign[k][1] * sc)
        else:
            # could not separate within the budget: greedy, one by one; whatever did not fit goes to the top floor (we will warn)
            for k in range(len(order)):
                texts[order[k]] = None
            boxes_backup = dict((lv, list(v)) for lv, v in boxes.items())
            for lv in list(boxes.keys()):
                if lv >= 1:
                    boxes[lv] = []
            del leaders[:]
            for i in order:
                mid = (xs[i] + xs[i + 1]) / 2.0
                w = ws[i]
                smax = max(SHIFT_MAX_MM, 2.2 * w)
                toward = -1.0 if mid > centre else 1.0
                cl = []
                for level in range(1, LV + 1):
                    k = 0
                    while k * step <= smax + 1e-9:
                        for sgn in ((0.0,) if k == 0 else (toward, -toward)):
                            s = sgn * k * step
                            cl.append((level * 6.0 + abs(s), level, s))
                        k += 1
                cl.sort(key=lambda c: c[0])
                placed_i = False
                for (cost, level, s) in cl[:CAND_MAX + 30]:
                    x = mid + s
                    if free(level, x - w / 2.0, x + w / 2.0) and leader_ok(mid, x, level):
                        texts[i] = (level, s * sc)
                        put(level, x - w / 2.0, x + w / 2.0)
                        leaders.append((mid, x, level_d(prm, level) - 0.3))
                        placed_i = True
                        break
                if not placed_i:
                    lv = LV
                    texts[i] = (lv, 0.0)
                    put(lv, mid - w / 2.0, mid + w / 2.0)
                    leaders.append((mid, mid, level_d(prm, lv) - 0.3))
                    overflow += 1

    max_level = 0
    for t in texts:
        if t[0] > max_level:
            max_level = t[0]
    xs_all = []
    for i in range(n):
        mid = (xs[i] + xs[i + 1]) / 2.0
        lvl, sh = texts[i]
        c = mid + sh / sc
        xs_all.append(c - ws[i] / 2.0)
        xs_all.append(c + ws[i] / 2.0)
    extent = (min(xs_all) * sc, max(xs_all) * sc) if xs_all else None
    return texts, max_level, extent, overflow


def plan_texts(items, prm, l0_out, blocked=None, leader_blocked=None):
    """Number positions of a chain (see _plan_texts). On dense chains, if the numbers could not be separated
    in the given number of "floors", try two more floors (up to 5): a taller band, but without overlaps."""
    res = _plan_texts(items, prm, l0_out, blocked, leader_blocked, prm.max_levels)
    if res[3] and prm.max_levels < 5:
        res2 = _plan_texts(items, prm, l0_out, blocked, leader_blocked, min(5, prm.max_levels + 2))
        if res2[3] < res[3]:
            return res2
    return res


def apply_texts(ch, prm, res):
    ch.texts, ch.max_level, ch.extent, ovf = res
    ch.band = prm.mm(band_paper(prm, ch.max_level, ch.l0_out()))
    ch.warn = [w for w in ch.warn if not w.startswith(u"numbers")]
    if ovf:
        ch.warn.append(u"numbers (%d pcs) could not be separated without overlaps - move them manually" % ovf)


def finalize_texts(ch, prm):
    apply_texts(ch, prm, plan_texts(ch.items, prm, ch.l0_out()))


def chain_zone(ch, prm, full=False):
    """The rectangle a chain occupies.

    "Core" (full=False) - from the outline to the dimension line (+ tick extension): used to check intersections during placement.
    Full zone (full=True) - plus the band of numbers/leaders and numbers beyond the chain ends: used to place the outer rows.
    """
    m0 = ch.items[0].pos
    m1 = ch.items[-1].pos
    if full and ch.extent:
        m0 = min(m0, ch.extent[0])
        m1 = max(m1, ch.extent[1])
    e = prm.mm(2.0)
    m0 -= e
    m1 += e
    reach = ch.band if full else prm.mm(2.0)
    if ch.out > 0:
        p0, p1 = ch.inner, ch.line + reach
    else:
        p0, p1 = ch.line - reach, ch.inner
    if ch.axis == 'u':
        return (m0, p0, m1, p1)
    return (p0, m0, p1, m1)


def set_line(ch, line, prm):
    ch.line = line
    ch.zone = chain_zone(ch, prm)
    ch.full_zone = chain_zone(ch, prm, True)


def place_chain(ch, prm, layout, push_max=8, accept=None):
    """First row (>= 10 mm on paper from the outline), then move out by the row step while there are intersections.
    If that still fails, try squeezing slightly (9, 8, 7 mm: the drafting standard allows 7 mm between lines)."""
    base = ch.inner + ch.out * prm.mm(prm.first_row_paper)
    for k in range(push_max + 1):
        set_line(ch, base + ch.out * k * prm.mm(prm.row_step_paper), prm)
        if layout.blocking(ch) == 0 and (accept is None or accept(ch)):
            return True
    for fr in (9.0, 8.0, 7.0):
        if fr >= prm.first_row_paper:
            continue
        set_line(ch, ch.inner + ch.out * prm.mm(fr), prm)
        if layout.blocking(ch) == 0 and (accept is None or accept(ch)):
            ch.warn.append(u"outline offset reduced to %.0f mm" % fr)
            return True
    set_line(ch, base, prm)
    return False


# ---------------------------------------------------------------------
#  Global number layout: after all chains are placed, numbers must not overlap
#  foreign numbers, dimension lines and elements (drafting standard rule)
# ---------------------------------------------------------------------

def dimline_rect(ch, prm):
    pts = [it.pos for it in ch.items]
    ext = prm.mm(1.5)
    a0, a1 = min(pts) - ext, max(pts) + ext
    t = prm.mm(0.25)
    if ch.axis == 'u':
        return (a0, ch.line - t, a1, ch.line + t)
    return (ch.line - t, a0, ch.line + t, a1)


def witness_rects(ch, prm):
    """Extension lines of a chain as thin rectangles (to check that numbers do not cross them)."""
    out = []
    t = prm.mm(0.1)
    for it in ch.items:
        st = it.anchor if it.anchor is not None else ch.line - ch.out * prm.mm(6.0)
        en = ch.line + ch.out * prm.mm(2.0)
        lo, hi = (st, en) if st < en else (en, st)
        if ch.axis == 'u':
            out.append((it.pos - t, lo, it.pos + t, hi))
        else:
            out.append((lo, it.pos - t, hi, it.pos + t))
    return out


def chain_text_rects(ch, prm):
    out = []
    for i in range(len(ch.items) - 1):
        a = ch.items[i].pos
        b = ch.items[i + 1].pos
        mid = (a + b) / 2.0
        w = len(str(abs(int(round(b - a))))) * prm.digit_w() * prm.scale
        lvl, sh = ch.texts[i]
        out.append(text_world_rect(ch, prm, lvl, mid + sh - w / 2.0, mid + sh + w / 2.0))
    return out


def _cache_obstacles(ch, prm):
    ch._obs = [dimline_rect(ch, prm)] + chain_text_rects(ch, prm)
    ch._wit = witness_rects(ch, prm)


def grid_boxes(grids, prm):
    """Grids as thin rectangle obstacles for numbers (model mm)."""
    w = prm.mm(GRID_CLEAR_MM + 0.15)
    out = []
    for g in grids or []:
        if g.axis == 'u':
            out.append((g.pos - w, g.lo, g.pos + w, g.hi))
        else:
            out.append((g.lo, g.pos - w, g.hi, g.pos + w))
    return out


def _has_conflict(ch, obs, wit, prm, gobs=(), lobs=None):
    """Whether the current position of a chain's numbers/leaders overlaps foreign objects (grids - for numbers only)."""
    sc = prm.scale
    rects = chain_text_rects(ch, prm)
    for i, r in enumerate(rects):
        for b in gobs:
            if box_intersects(r, b):
                return True
        for b in obs:
            if box_intersects(r, b):
                return True
        for b in wit:
            if box_intersects(r, b):
                return True
        lvl, sh = ch.texts[i]
        if lvl >= 1:
            mid = (ch.items[i].pos + ch.items[i + 1].pos) / 2.0
            p, q = leader_world(ch, prm, mid / sc, (mid + sh) / sc, lvl)
            for b in (obs if lobs is None else lobs):
                if seg_rect_hit(p[0], p[1], q[0], q[1], b[0], b[1], b[2], b[3]):
                    return True
    return False


def refine_texts(chains, elems, prm, grids=None):
    """Re-plan the numbers of chains whose numbers overlap foreign numbers, dimension lines, extension lines
    and elements (drafting standard rule). Other chains are left alone (fast)."""
    sc = prm.scale
    m_el = prm.mm(0.5)
    el_boxes = [inflate(e.box(), m_el) for e in elems]
    el_ids = [id(e) for e in elems]
    g_boxes = grid_boxes(grids, prm) if AVOID_GRID_TEXT else []
    for ch in chains:
        _cache_obstacles(ch, prm)
    ex_al = prm.mm(25.0)
    ex_pp = prm.mm(30.0)
    for rnd in range(2):
        changed = False
        order = list(chains) if rnd == 0 else list(reversed(chains))
        for ch in order:
            z = ch.full_zone or chain_zone(ch, prm, True)
            if ch.axis == 'u':
                reg = (z[0] - ex_al, z[1] - ex_pp, z[2] + ex_al, z[3] + ex_pp)
            else:
                reg = (z[0] - ex_pp, z[1] - ex_al, z[2] + ex_pp, z[3] + ex_al)
            obs = [b for b in el_boxes if box_intersects(reg, b)]
            wit = []
            for o in chains:
                if o is ch:
                    continue
                oz = o.full_zone or o.zone
                if oz is None or not box_intersects(reg, oz):
                    continue
                obs += [b for b in o._obs if box_intersects(reg, b)]
                wit += [b for b in o._wit if box_intersects(reg, b)]
            gobs = [b for b in g_boxes if box_intersects(reg, b)]
            lobs = None
            if getattr(ch, 'through', False):
                # a through chain runs along the body of its own walls: a number leader may cross these walls (numbers may not)
                own_boxes = [el_boxes[k] for k in range(len(el_boxes)) if el_ids[k] in ch.own]
                lobs = [b for b in obs if b not in own_boxes]
            if not _has_conflict(ch, obs, wit, prm, gobs, lobs):
                continue

            def blocked(level, x0, x1, ch=ch, obs=obs, wit=wit, gobs=gobs):
                r = text_world_rect(ch, prm, level, x0 * sc, x1 * sc)
                for b in gobs:
                    if box_intersects(r, b):
                        return True
                for b in obs:
                    if box_intersects(r, b):
                        return True
                for b in wit:
                    if box_intersects(r, b):
                        return True
                return False

            def leader_blocked(mid, x, level, ch=ch, obs=(obs if lobs is None else lobs)):
                p, q = leader_world(ch, prm, mid, x, level)
                for b in obs:
                    if seg_rect_hit(p[0], p[1], q[0], q[1], b[0], b[1], b[2], b[3]):
                        return True
                return False

            old = list(ch.texts)
            res = plan_texts(ch.items, prm, ch.l0_out(), blocked, leader_blocked)
            if res[3] and (not old or ch.max_level >= res[1]):
                continue          # obstacles did not give a better result - keep the previous variant
            apply_texts(ch, prm, res)
            ch.full_zone = chain_zone(ch, prm, True)
            _cache_obstacles(ch, prm)
            if old != ch.texts:
                changed = True
        if not changed:
            break


# ---------------------------------------------------------------------
#  Chain candidates -> selection -> merging -> placement
# ---------------------------------------------------------------------

def new_chain(kind, side, items, cl, prm):
    ch = ChainPlan(kind, side, items, own=[id(e) for e in cl.elems], gids=[cl.cid], inner=cl.boundary(side))
    ch.weight = cl.area()
    finalize_texts(ch, prm)
    return ch


def neighbors(ch, pool, prm):
    """How many chains of OTHER groups lie on the same line nearby (the chain will merge with them)."""
    tol = prm.mm(prm.merge_line_paper)
    n = 0
    for o in pool:
        if o is ch or (o.gids & ch.gids):
            continue
        if o.side != ch.side or abs(o.inner - ch.inner) > tol:
            continue
        a0, a1 = ch.rng()
        b0, b1 = o.rng()
        if max(b0 - a1, a0 - b1, 0.0) <= prm.merge_gap:
            n += 1
    return n


def build_served(chains):
    """Which faces of which elements are already in chains: {(element id, axis): [positions]}."""
    d = {}
    for ch in chains:
        for it in ch.items:
            for e in it.srcs:
                d.setdefault((id(e), ch.axis), []).append(it.pos)
    return d


def item_served(it, axis, served, tol):
    if not it.srcs:
        return True
    for e in it.srcs:
        ps = served.get((id(e), axis))
        if not ps:
            return False
        ok = False
        for p in ps:
            if abs(p - it.pos) <= tol:
                ok = True
                break
        if not ok:
            return False
    return True


def needs_chain(ch, served, tol):
    """A chain is needed if it has at least one face that is not in the chains already built."""
    for it in ch.items:
        if it.kind == 'face' and not item_served(it, ch.axis, served, tol):
            return True
    return False


def collect_candidates(clusters, grids, prm, served=None, gbound=None):
    """For each group and axis: chains on both sides (if there is something to measure and it is not yet dimensioned).
    gbound - side boundaries where a through chain already stands: a group lying on this boundary gets no separate chain."""
    groups = []
    for cl in clusters:
        for axis, sides in AXES:
            c = []
            for s in sides:
                if gbound and s in gbound and abs(cl.boundary(s) - gbound[s]) <= prm.facade_tol:
                    continue
                if cl.facade[s]:
                    it = side_items(cl, s, grids, prm)
                    if len(it) >= 2:
                        ch = new_chain('elements', s, it, cl, prm)
                        if served is not None and not needs_chain(ch, served, prm.coincide_tol):
                            continue
                        c.append(ch)
            if c:
                groups.append((cl.center(), axis, c))
    return groups


def select_candidates(groups, prm, sel_centre):
    """Keep a minimum of chains: do not duplicate a subset (drafting standard rule), identical ones - one side."""
    pool = []
    for (ctr, axis, c) in groups:
        pool += c
    tol = prm.coincide_tol
    chosen = []
    for (ctr, axis, c) in groups:
        if len(c) == 1:
            chosen.append(c[0])
            continue
        a, b = c
        ab = covers(a.items, b.items, tol)      # b is entirely inside a
        ba = covers(b.items, a.items, tol)
        if ab and ba and prm.both_sides:
            chosen.append(a)
            chosen.append(b)
        elif ab and ba:
            if axis == 'u':
                pref = 'top' if ctr[1] >= sel_centre[1] else 'bottom'
            else:
                pref = 'right' if ctr[0] >= sel_centre[0] else 'left'
            sa = (neighbors(a, pool, prm), 1 if a.side == pref else 0)
            sb = (neighbors(b, pool, prm), 1 if b.side == pref else 0)
            if sa >= sb:
                a.alt = b
                chosen.append(a)
            else:
                b.alt = a
                chosen.append(b)
        elif ab:
            chosen.append(a)
        elif ba:
            chosen.append(b)
        else:
            chosen.append(a)
            chosen.append(b)
    return chosen


def merge_chains(chains, prm):
    """Chains of neighbouring groups on one line (and with a small gap) are merged into one continuous chain."""
    tol_line = prm.mm(prm.merge_line_paper)
    tol = prm.coincide_tol
    chains = list(chains)
    changed = True
    while changed:
        changed = False
        for i in range(len(chains)):
            for j in range(i + 1, len(chains)):
                a, b = chains[i], chains[j]
                if a.side != b.side or a.kind != 'elements' or b.kind != 'elements':
                    continue
                if a.is_global or b.is_global:
                    continue
                if max(a.inner, b.inner, a.inner_hi) - min(a.inner, b.inner, a.inner_lo) > tol_line and \
                   max(a.inner, b.inner, b.inner_hi) - min(a.inner, b.inner, b.inner_lo) > tol_line:
                    continue
                if max(a.inner_hi, b.inner_hi) - min(a.inner_lo, b.inner_lo) > tol_line:
                    continue          # against "drift": the whole merged group must lie within the tolerance
                a0, a1 = a.rng()
                b0, b1 = b.rng()
                if max(b0 - a1, a0 - b1, 0.0) > prm.merge_gap:
                    continue
                items = merge_items(a.items + b.items, tol)
                inner = max(a.inner, b.inner) if a.out > 0 else min(a.inner, b.inner)
                m = ChainPlan('elements', a.side, items, own=a.own | b.own, gids=a.gids | b.gids, inner=inner)
                m.weight = max(a.weight, b.weight)
                m.inner_lo = min(a.inner_lo, b.inner_lo)
                m.inner_hi = max(a.inner_hi, b.inner_hi)
                m.warn = list(a.warn) + list(b.warn)
                finalize_texts(m, prm)
                chains[i] = m
                del chains[j]
                changed = True
                break
            if changed:
                break
    return chains


def add_overall(ch, prm):
    """Overall dimension over a chain (if GROUP_OVERALL is on)."""
    ov = ChainPlan('overall', ch.side, [ch.items[0], ch.items[-1]], own=ch.own, gids=ch.gids,
                   inner=ch.line + ch.out * ch.band)
    finalize_texts(ov, prm)
    set_line(ov, ch.line + ch.out * max(prm.mm(prm.row_step_paper), ch.band + prm.mm(2.0)), prm)
    return ov


# ---------------------------------------------------------------------
#  Coverage: elements whose faces are in no chain (interior, hidden by others)
# ---------------------------------------------------------------------

def covered_positions(e, axis, chains):
    """Positions of faces of element e along axis that are already in chains (with e as the source)."""
    pos = []
    for ch in chains:
        if ch.axis != axis or ch.kind not in ('elements', 'satellite'):
            continue
        for it in ch.items:
            for s in it.srcs:
                if s is e:
                    pos.append(it.pos)
                    break
    return pos


def missing_axes(e, axis, chains, tol):
    """Whether an element needs a local chain along axis `axis`.

    Column/pylon: if NOT ALL of its faces got into chains specifically from it (a pylon hidden behind a neighbour cannot be
    "read" from coinciding coordinates of foreign faces - extension lines will not reach it).
    Wall: if its faces along this axis do not (both) lie in one common chain - then the dimension is read by positions.
    """
    faces = e.faces_u if axis == 'u' else e.faces_v
    if not faces:
        return False
    if e.kind == 'Column':
        have = covered_positions(e, axis, chains)
        for (p, ref) in faces:
            ok = False
            for q in have:
                if abs(p - q) <= tol:
                    ok = True
                    break
            if not ok:
                return True
        return False
    ext = [faces[0][0], faces[-1][0]]
    ext = [min(p for (p, r) in faces), max(p for (p, r) in faces)]
    for ch in chains:
        if ch.axis != axis or ch.kind not in ('elements', 'satellite'):
            continue
        pos = [it.pos for it in ch.items]
        if all(any(abs(x - q) <= tol for q in pos) for x in ext):
            return False
    return True


def group_pending(pending, prm):
    """Group the elements that did not fit by axis and proximity (bounding boxes inflated by GROUP_NEAR_MM intersect).
    Returns [(cluster, axis, [elements])]."""
    res = []
    for axis in ('u', 'v'):
        items = [(cl, e) for (cl, e, a) in pending if a == axis]
        used = [False] * len(items)
        for i in range(len(items)):
            if used[i]:
                continue
            used[i] = True
            grp = [i]
            k = 0
            while k < len(grp):
                bi = inflate(items[grp[k]][1].box(), GROUP_NEAR_MM)
                for j in range(len(items)):
                    if not used[j] and box_intersects(bi, items[j][1].box()):
                        used[j] = True
                        grp.append(j)
                k += 1
            res.append((items[i][0], axis, [items[j][1] for j in grp]))
    return res


def corridor(e, side, all_el):
    """Free distance (mm) from the face of element e outward to the nearest foreign element overlapping it in width."""
    best = 1e9
    for o in all_el:
        if o is e:
            continue
        if side in ('left', 'right'):
            if o.v1 <= e.v0 + 1.0 or o.v0 >= e.v1 - 1.0:
                continue
            d = (e.u0 - o.u1) if side == 'left' else (o.u0 - e.u1)
        else:
            if o.u1 <= e.u0 + 1.0 or o.u0 >= e.u1 - 1.0:
                continue
            d = (e.v0 - o.v1) if side == 'bottom' else (o.v0 - e.v1)
        if d >= -1.0 and d < best:
            best = d
    return best


def through_chain(els, axis, side0, all_el, grids, prm, layout):
    """Through chain ACROSS a group of thin elements (walls crossing the line): the dimension line runs along the body of the group,
    extension lines have zero length. This is how wall thicknesses and inner cells are dimensioned when there is no room outside.
    The line is chosen so that numbers on the line itself (level 0) do not land on foreign elements."""
    tol = prm.coincide_tol
    sc = prm.scale
    h = prm.text_h_paper
    if axis == 'u':
        rng = [(e.v0, e.v1) for e in els]
        sides = ['top', 'bottom']
    else:
        rng = [(e.u0, e.u1) for e in els]
        sides = ['right', 'left']
    if side0 in sides:
        sides.remove(side0)
        sides.insert(0, side0)
    pts = set()
    for (a, b) in rng:
        pts.add(round((a + b) / 100.0) * 50.0)
        c = a + 100.0
        while c < b:
            pts.add(round(c / 50.0) * 50.0)
            c += 150.0
    mean_c = sum(r[0] + r[1] for r in rng) / (2.0 * len(rng))
    best = None
    for c in sorted(pts):
        hit = []
        for e in els:
            lo, hi = (e.v0, e.v1) if axis == 'u' else (e.u0, e.u1)
            thin = (e.u1 - e.u0) if axis == 'u' else (e.v1 - e.v0)
            if thin <= THROUGH_THIN_MM and lo + 50.0 <= c <= hi - 50.0:
                hit.append(e)
        if len(hit) < 2:
            continue
        strict = [inflate(e.box(), prm.mm(0.5)) for e in all_el if e not in hit]
        faces = []
        for e in hit:
            fs = e.faces_u if axis == 'u' else e.faces_v
            for (pos, ref) in fs:
                faces.append(RefItem(pos, ref, 'face', e.label, c, [e]))
        items = merge_items(faces, tol)
        if len(items) < 3:
            continue
        a0, a1 = items[0].pos, items[-1].pos
        for sd in sides:
            sg = SIDE_OUT[sd]
            t0, t1 = c + sg * T0 * sc, c + sg * (T0 + h + 0.8) * sc
            lo, hi = (t0, t1) if t0 < t1 else (t1, t0)
            strip = (a0, lo, a1, hi) if axis == 'u' else (lo, a0, hi, a1)
            if any(box_intersects(strip, b) for b in strict):
                continue
            ch = ChainPlan('satellite', sd, list(items), own=[id(e) for e in hit], gids=[], inner=c)
            ch.weight = 0.0
            ch.through = True
            finalize_texts(ch, prm)
            set_line(ch, c, prm)
            if layout.blocking(ch) != 0:
                continue
            if any(box_intersects(dimline_rect(ch, prm), b) for b in strict):
                continue
            bad = False
            for r in chain_text_rects(ch, prm):
                if any(box_intersects(r, b) for b in strict):
                    bad = True
                    break
            if bad:
                continue
            key = (-len(hit), 0 if sd == sides[0] else 1, abs(c - mean_c))
            if best is None or key < best[0]:
                best = (key, ch)
    return best[1] if best else None


def plan_satellites(clusters, grids, prm, layout, chains, plan):
    out = []
    tol = prm.coincide_tol
    failed = []            # labels of elements that found no room
    disabled = []          # interior elements when DIM_INTERIOR = False
    pending = []           # (cluster, element, axis): a single chain did not fit
    all_el0 = [x for c0 in clusters for x in c0.elems]
    for cl in clusters:
        interior_ids = set(id(e) for e in cl.interior)
        for e in cl.elems:
            for axis, sides in AXES:
                if not missing_axes(e, axis, chains + out, tol):
                    continue
                if id(e) in interior_ids and not prm.dim_interior:
                    if e.label not in disabled:
                        disabled.append(e.label)
                    continue
                keep_cid = e.cid
                single = Cluster([e])
                single.classify(prm.facade_tol)
                e.cid = keep_cid
                cu, cv = cl.center()
                eu, ev = (e.u0 + e.u1) / 2.0, (e.v0 + e.v1) / 2.0
                if axis == 'u':
                    order = ['top', 'bottom'] if ev >= cv else ['bottom', 'top']
                else:
                    order = ['right', 'left'] if eu >= cu else ['left', 'right']
                if len(order) == 2 and corridor(e, order[0], all_el0) < CORRIDOR_MIN_MM and \
                        corridor(e, order[1], all_el0) > corridor(e, order[0], all_el0):
                    order = [order[1], order[0]]      # the preferred side is tight (a foreign element is nearby): try the other one first
                placed = None
                for s in order:
                    it = side_items(single, s, grids, prm)
                    if len(it) < 2:
                        continue
                    ch = ChainPlan('satellite', s, it, own=[id(e)], gids=[], inner=e.edge(s))
                    ch.weight = 0.0
                    finalize_texts(ch, prm)
                    if place_chain(ch, prm, layout, push_max=4):
                        placed = ch
                        break
                if placed is None:
                    pending.append((cl, e, axis))
                    continue
                layout.add_chain(placed)
                out.append(placed)

    all_el = [e for cl in clusters for e in cl.elems]
    # elements that did not fit as singles: one common chain per group of neighbouring elements (as a person does -
    # one line outside the group, extension lines pass through the neighbours)
    for gcl, axis, els in group_pending(pending, prm):
        sides = AXES[0][1] if axis == 'u' else AXES[1][1]
        cu = sum((e.u0 + e.u1) / 2.0 for e in els) / len(els)
        cv = sum((e.v0 + e.v1) / 2.0 for e in els) / len(els)
        ccu, ccv = gcl.center()
        if axis == 'u':
            order = ['top', 'bottom'] if cv >= ccv else ['bottom', 'top']
        else:
            order = ['right', 'left'] if cu >= ccu else ['left', 'right']
        placed = None
        if len(els) >= 2:
            for s in order:
                faces_items = []
                for e in els:
                    fs = e.faces_u if axis == 'u' else e.faces_v
                    for (pos, ref) in fs:
                        faces_items.append(RefItem(pos, ref, 'face', e.label, e.edge(s), [e]))
                if len(faces_items) < 2:
                    continue
                faces_items = merge_items(faces_items, tol)
                if len(faces_items) < 2:
                    continue
                items = attach_grids(faces_items, axis, grids, prm, False)
                if s == 'top':
                    B = max(e.v1 for e in els)
                elif s == 'bottom':
                    B = min(e.v0 for e in els)
                elif s == 'right':
                    B = max(e.u1 for e in els)
                else:
                    B = min(e.u0 for e in els)
                gb = (min(e.u0 for e in els), min(e.v0 for e in els), max(e.u1 for e in els), max(e.v1 for e in els))
                gb = inflate(gb, GROUP_NEAR_MM)
                own = [id(e) for e in all_el if box_intersects(gb, e.box())]
                ch = ChainPlan('satellite', s, items, own=own, gids=[], inner=B)
                ch.weight = 0.0
                finalize_texts(ch, prm)
                strict = [inflate(e.box(), prm.mm(1.0)) for e in all_el if e not in els]

                def line_clear(c, strict=strict):
                    if any(box_intersects(dimline_rect(c, prm), b) for b in strict):
                        return False
                    for r in chain_text_rects(c, prm):
                        if any(box_intersects(r, b) for b in strict):
                            return False
                    return True

                if place_chain(ch, prm, layout, push_max=8, accept=line_clear):
                    placed = ch
                    break
        if placed is None and len(els) >= 2:
            placed = through_chain(els, axis, order[0], all_el, grids, prm, layout)
        if placed is not None:
            layout.add_chain(placed)
            out.append(placed)
        else:
            for e in els:
                if e.label not in failed:
                    failed.append(e.label)

    def summary(labels, reason):
        if not labels:
            return
        shown = u", ".join(labels[:6])
        if len(labels) > 6:
            shown += u" ... (+%d)" % (len(labels) - 6)
        plan.skipped.append((u"elements: %d" % len(labels), u"%s (%s)" % (reason, shown)))

    summary(failed, u"local dimensions did not fit next to the element without intersections - place them manually")
    summary(disabled, u"interior elements are not dimensioned because DIM_INTERIOR = False")
    return out


# ---------------------------------------------------------------------
#  Aligning neighbouring chains to one line
# ---------------------------------------------------------------------

def harmonize(chains, layout, prm):
    tol = prm.mm(prm.snap_paper)
    by_side = {}
    for ch in chains:
        if ch.kind in ('elements', 'satellite'):
            by_side.setdefault(ch.side, []).append(ch)
    for side, lst in by_side.items():
        out = SIDE_OUT[side]
        lst = sorted(lst, key=lambda c: c.line * out)
        i = 0
        while i < len(lst):
            grp = [lst[i]]
            j = i + 1
            while j < len(lst) and abs(lst[j].line - grp[-1].line) <= tol:
                grp.append(lst[j])
                j += 1
            i = j
            if len(grp) < 2:
                continue
            # align only chains that do not overlap along the axis (stand "side by side", not "one above another")
            target = grp[-1].line
            for ch in grp:
                if abs(ch.line - target) < 1e-6 or ch.is_global:
                    continue
                overl = False
                for o in grp:
                    if o is ch:
                        continue
                    a0, a1 = ch.rng()
                    b0, b1 = o.rng()
                    if a0 < b1 and b0 < a1:
                        overl = True
                        break
                if overl:
                    continue
                old_line = ch.line
                layout.remove_chain(ch)
                set_line(ch, target, prm)
                if layout.blocking(ch) != 0:
                    set_line(ch, old_line, prm)
                layout.add_chain(ch)


# ---------------------------------------------------------------------
#  Grid chains (global, outermost)
# ---------------------------------------------------------------------

def grid_side(gs, axis, prm):
    """Side of the grid chain: where the grid bubbles are (by majority); if unclear - per settings (top / left)."""
    s = sum(g.bubble_side for g in gs)
    if s > 0:
        out = 1
    elif s < 0:
        out = -1
    else:
        out = prm.grid_out_u if axis == 'u' else prm.grid_out_v
    if axis == 'u':
        return 'top' if out > 0 else 'bottom'
    return 'right' if out > 0 else 'left'


def select_main_grids(grids, prm, plan):
    """Main grids: with a visible bubble on this view. Auxiliary lines (without a bubble) do not take part in dimensions."""
    if GRID_EXCLUDE_REGEX:
        try:
            import re
            rx = re.compile(GRID_EXCLUDE_REGEX)
            kept = []
            dropped = []
            for g in grids:
                if rx.search(g.name or u""):
                    dropped.append(g)
                else:
                    kept.append(g)
            if dropped:
                plan.notes.append(u"Grids excluded by name (GRID_EXCLUDE_REGEX): %s" % u", ".join([g.name for g in dropped][:10]))
            grids = kept
        except Exception:
            pass
    if not prm.grid_bubble_only:
        return list(grids)
    used = []
    excluded = []
    for axis in ('u', 'v'):
        ag = [g for g in grids if g.axis == axis]
        main = [g for g in ag if g.has_bubble is not False]
        if len(main) >= 2 and len(main) < len(ag):
            used += main
            excluded += [g for g in ag if g.has_bubble is False]
        else:
            used += ag
    if excluded:
        names = [g.name for g in excluded]
        shown = u", ".join(names[:8]) + (u" ... (+%d)" % (len(names) - 8) if len(names) > 8 else u"")
        plan.notes.append(u"Grids without a visible bubble on this view were excluded (auxiliary): %d pcs - %s. "
                          u"To include them, set GRID_BUBBLE_ONLY = False." % (len(names), shown))
    return used


def plan_grid_chains(grids, prm, layout, plan, skip_exists=None):
    out = []
    for axis, sides in AXES:
        gs = sorted([g for g in grids if g.axis == axis], key=lambda g: g.pos)
        gs = [g for i, g in enumerate(gs) if i == 0 or g.pos - gs[i - 1].pos > prm.coincide_tol]
        if len(gs) < 2:
            continue
        if skip_exists is not None and skip_exists(gs):
            plan.notes.append(u"grid chain (%s) already exists on the view - skipped" %
                              (u"horizontal" if axis == 'u' else u"vertical"))
            continue
        side = grid_side(gs, axis, prm)
        items = [RefItem(g.pos, g.ref, 'grid', g.name, None) for g in gs]
        ch = ChainPlan('grids', side, items, own=[], gids=[], inner=0.0)
        finalize_texts(ch, prm)
        e_el = layout.edge(side, True, False)
        e_zo = layout.edge(side, False, True)
        cands = []
        if e_el is not None:
            cands.append(e_el + ch.out * prm.mm(prm.first_row_paper))
        if e_zo is not None:
            cands.append(e_zo + ch.out * prm.mm(2.0))
        for o in layout.zones:
            if o.side == side and o.kind in ('elements', 'satellite', 'overall'):
                cands.append(o.line + ch.out * prm.mm(prm.row_step_paper))
        line = (max(cands) if ch.out > 0 else min(cands)) if cands else 0.0
        ch.inner = line - ch.out * prm.mm(2.0)
        set_line(ch, line, prm)
        layout.add_chain(ch)
        bub = [g for g in gs if g.bubble_side != 0]
        if bub:
            ends = [(g.hi if g.bubble_side > 0 else g.lo) for g in bub]
            far = (min(ends) if ch.out > 0 else max(ends))
            if (ch.out > 0 and ch.line >= far) or (ch.out < 0 and ch.line <= far):
                ch.warn.append(u"the grid chain runs past the bubbles - you may want to extend the grids on the view")
        out.append(ch)
        if prm.grid_overall and len(gs) >= 3:
            ov = ChainPlan('grids_overall', side, [items[0], items[-1]], own=[], gids=[], inner=ch.line + ch.out * ch.band)
            finalize_texts(ov, prm)
            set_line(ov, ch.line + ch.out * max(prm.mm(prm.row_step_paper), ch.band + prm.mm(2.0)), prm)
            layout.add_chain(ov)
            out.append(ov)
    return out


# ---------------------------------------------------------------------
#  Main planner function
# ---------------------------------------------------------------------

def _global_chains(elems, grids, prm, sel_centre):
    """Through chains of the sides: two per axis (both sides), extra ones (subsets/identical) are dropped."""
    groups = []
    for axis, sides in AXES:
        c = []
        for s in sides:
            runs, B = global_side_items(elems, s, grids, prm)
            for it in runs:
                ch = ChainPlan('elements', s, it, own=[id(e) for e in elems], gids=[0], inner=B)
                ch.weight = 1e18
                ch.is_global = True
                finalize_texts(ch, prm)
                c.append(ch)
        # sections of one side do not interfere with each other: compare sides only when there is one section each
        by_side = {}
        for ch in c:
            by_side.setdefault(ch.side, []).append(ch)
        if len(by_side) == 2 and all(len(v) == 1 for v in by_side.values()):
            nsrc = []
            for ch in c:
                ids = set()
                for it in ch.items:
                    for s in it.srcs:
                        ids.add(id(s))
                nsrc.append(len(ids))
            if min(nsrc) >= GLOBAL_BOTH_MIN_ELEMS:
                # large plan: dimensions are placed on both sides even if the numbers coincide (the drafting standard allows repeats)
                for ch in c:
                    groups.append((sel_centre, axis, [ch]))
            else:
                groups.append((sel_centre, axis, c))
        else:
            for ch in c:
                groups.append((sel_centre, axis, [ch]))
    return select_candidates(groups, prm, sel_centre)


def _try_place(ch, prm, layout, plan, placed, what):
    ok = place_chain(ch, prm, layout)
    if not ok and ch.alt is not None:
        alt = ch.alt
        if place_chain(alt, prm, layout):
            ch, ok = alt, True
    if not ok:
        if not prm.force_blocked:
            plan.skipped.append((what(ch), u"no room without intersections - place it manually"))
            return None
        ch.warn.append(u"no free space without intersections was found")
    layout.add_chain(ch)
    placed.append(ch)
    return ch


def add_inter_faces(elems):
    """Walls with openings: opening edges (inner faces) are added to the wall faces so that dimensions follow the openings.
    Idempotent (a repeated call adds nothing)."""
    for e in elems:
        if e.kind != u"Wall":
            continue
        for (inter, faces) in ((e.inter_u, e.faces_u), (e.inter_v, e.faces_v)):
            for it in inter:
                p, r = it[0], it[1]
                if any(abs(p - q) <= 1.0 for (q, rr) in faces):
                    continue
                faces.append((p, r))
            faces.sort(key=lambda f: f[0])


def plan_all(elems, grids_all, prm, grid_exists=None, fixed=None):
    """Elements + grids -> list of chains (Plan). fixed - rectangles of already existing dimensions (obstacles)."""
    plan = Plan()
    if not elems:
        return plan
    if WALL_INTER_FACES:
        add_inter_faces(elems)
    grids = select_main_grids(grids_all, prm, plan)
    clusters = build_clusters(elems, prm.cluster_gap)
    for c in clusters:
        c.classify(prm.facade_tol)
    plan.clusters = clusters
    sel_centre = ((min(e.u0 for e in elems) + max(e.u1 for e in elems)) / 2.0,
                  (min(e.v0 for e in elems) + max(e.v1 for e in elems)) / 2.0)

    layout = Layout(prm)
    layout.add_elems(elems)
    layout.fixed = list(fixed or [])

    def what(ch):
        return u"chain %s: %s" % (SIDE_RU.get(ch.side, ch.side), describe_chain(ch))

    placed = []
    served = {}
    # 1) through chains of the sides of the whole selection (as a person draws: one line along a row/column)
    if prm.global_chains and len(elems) >= 2:
        gch = _global_chains(elems, grids, prm, sel_centre)
        for ch in gch:
            _try_place(ch, prm, layout, plan, placed, what)
        served = build_served(placed)

    # 2) outline chains of groups (buildings) - only what is not in the through chains
    gbound = {}
    for ch in placed:
        if ch.is_global:
            gbound[ch.side] = ch.inner
    groups = collect_candidates(clusters, grids, prm, served if placed else None, gbound)
    chosen = select_candidates(groups, prm, sel_centre)
    chosen = merge_chains(chosen, prm)
    chosen.sort(key=lambda c: (-len(c.items), -c.weight))
    for ch in chosen:
        _try_place(ch, prm, layout, plan, placed, what)

    # 3) local chains for faces that did not land anywhere
    sats = plan_satellites(clusters, grids, prm, layout, placed, plan)
    placed += sats

    if prm.align:
        harmonize(placed, layout, prm)

    extra = []
    if prm.group_overall:
        for ch in list(placed):
            if ch.kind == 'elements' and len(ch.items) > 3:
                ov = add_overall(ch, prm)
                layout.add_chain(ov)
                extra.append(ov)

    plan.chains = placed + extra
    if prm.grid_chain:
        plan.chains += plan_grid_chains(grids, prm, layout, plan, grid_exists)
    refine_texts(plan.chains, elems, prm, grids_all)
    return plan


def describe_chain(ch):
    """Chain text for the log, e.g. 200 - 20 - 2530 ..."""
    vals = []
    for i in range(len(ch.items) - 1):
        vals.append(str(int(round(ch.items[i + 1].pos - ch.items[i].pos))))
    return u" - ".join(vals)


# =====================================================================
#  REVIT ADAPTER  (works only inside Revit / pyRevit)
# =====================================================================

NORMAL_COS = 0.995           # a face is "parallel" to the axis if the cosine of the angle is at least this (~5.7 degrees)
FACE_POS_TOL_MM = 2.0        # faces within this tolerance of the extreme one count as "extreme"


def exc_text(ex):
    try:
        return u"%s" % ex
    except Exception:
        try:
            return repr(ex)
        except Exception:
            return u"error"


def eid_int(eid):
    """Number from an ElementId (Revit 2024+: .Value, earlier: .IntegerValue)."""
    try:
        return int(eid.Value)
    except Exception:
        return int(eid.IntegerValue)


def fold_angle(a):
    """Bring an angle into the range (-45 deg, 45 deg] - axes of an orthogonal grid."""
    q = math.pi / 2.0
    a = a % q
    if a > math.pi / 4.0:
        a -= q
    return a


class Frame(object):
    """Local coordinate system (u, v) rotated by angle theta; coordinates in mm."""

    def __init__(self, theta):
        if abs(theta) < 1e-6:
            theta = 0.0
        self.theta = theta
        self.c = math.cos(theta)
        self.s = math.sin(theta)

    def to_local_ft(self, x, y):
        """World feet -> mm of the local system."""
        return ((x * self.c + y * self.s) * FT_MM, (-x * self.s + y * self.c) * FT_MM)

    def to_local_vec(self, x, y):
        return (x * self.c + y * self.s, -x * self.s + y * self.c)

    def to_world_ft(self, u, v):
        """mm of the local system -> world feet."""
        return ((u * self.c - v * self.s) / FT_MM, (u * self.s + v * self.c) / FT_MM)


def detect_theta(angles, view_phi):
    """Angle of the main direction from a list of line angles (grids/walls): the most frequent one, closest to the view's "right"."""
    rels = [fold_angle(a - view_phi) for a in angles]
    if not rels:
        return view_phi
    best, best_cnt = None, -1
    tol = math.radians(0.5)
    for r in rels:
        mem = [x for x in rels if abs(x - r) <= tol]
        if len(mem) > best_cnt or (len(mem) == best_cnt and abs(r) < abs(best)):
            best, best_cnt = r, len(mem)
    mem = [x for x in rels if abs(x - best) <= tol]
    return view_phi + sum(mem) / float(len(mem))


if IN_REVIT:
    clr.AddReference("RevitAPI")
    clr.AddReference("RevitAPIUI")

    from Autodesk.Revit.DB import (
        FilteredElementCollector, BuiltInCategory, BuiltInParameter,
        Dimension, DimensionType, Grid, Wall, FamilyInstance,
        XYZ, Line, Reference, ReferenceArray,
        ElementId, Transaction, TransactionGroup,
        Options, ViewPlan, PlanarFace, Solid, GeometryInstance,
        FailureProcessingResult, IFailuresPreprocessor,
        DatumEnds, ElementTypeGroup,
    )
    try:
        from Autodesk.Revit.DB import DimensionStyleType
    except Exception:
        DimensionStyleType = None
    from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
    from pyrevit import forms, script

    doc = __revit__.ActiveUIDocument.Document
    uidoc = __revit__.ActiveUIDocument
    view = doc.ActiveView
    output = script.get_output()

    def category_ids():
        res = set()
        for name in INCLUDE_CATEGORIES:
            try:
                res.add(int(getattr(BuiltInCategory, name)))
            except Exception:
                pass
        return res

    class DimFailureSwallower(IFailuresPreprocessor):
        """Instead of the error dialog, deletes problematic dimensions and dismisses warnings."""

        def __init__(self):
            self.had_errors = []

        def PreprocessFailures(self, failuresAccessor):
            failures = failuresAccessor.GetFailureMessages()
            for f in failures:
                try:
                    sev = f.GetSeverity()
                    desc = f.GetDescriptionText()
                    if sev == sev.Error:
                        self.had_errors.append(desc)
                        ids = f.GetFailingElementIds()
                        if ids and ids.Count > 0:
                            failuresAccessor.DeleteElements(ids)
                        else:
                            failuresAccessor.ResolveFailure(f)
                    elif sev == sev.Warning:
                        failuresAccessor.DeleteWarning(f)
                except Exception:
                    try:
                        failuresAccessor.ResolveFailure(f)
                    except Exception:
                        pass
            return FailureProcessingResult.Continue

    class PickFilter(ISelectionFilter):
        """Only grids and elements of the needed categories fall into the selection window."""

        def __init__(self, cat_ids):
            self.cat_ids = cat_ids

        def AllowElement(self, e):
            try:
                if isinstance(e, Grid):
                    return True
                c = e.Category
                if c is None:
                    return False
                return eid_int(c.Id) in self.cat_ids
            except Exception:
                return False

        def AllowReference(self, ref, point):
            return False

    # -----------------------------------------------------------------
    #  References to faces and grids
    # -----------------------------------------------------------------

    def symbol_to_instance_ref(sym_ref, instance):
        """Reference from GetSymbolGeometry() -> instance reference (in the stable representation the type id is replaced by the instance id).

        From the symbol: "{typeId}:1:RVTLINK/{face}"  ->  for the instance: "{instanceId}:1:RVTLINK/{face}"
        """
        try:
            stable = sym_ref.ConvertToStableRepresentation(doc)
            colon_idx = stable.index(":")
            new_stable = str(eid_int(instance.Id)) + stable[colon_idx:]
            return Reference.ParseFromStableRepresentation(doc, new_stable)
        except Exception:
            return None

    def get_grid_ref(grid):
        try:
            opt = Options()
            opt.ComputeReferences = True
            opt.IncludeNonVisibleObjects = True
            opt.View = view
            geo = grid.get_Geometry(opt)
            if geo:
                for item in geo:
                    if isinstance(item, Line) and item.Reference:
                        return item.Reference
            crv = grid.Curve
            if crv and crv.Reference:
                return crv.Reference
        except Exception:
            pass
        return None

    def element_label(e):
        try:
            cname = e.Category.Name if e.Category else u"Element"
        except Exception:
            cname = u"Element"
        return u"%s [%d]" % (cname, eid_int(e.Id))

    def scan_geometry(e, fr, nonvisible, is_family):
        """Walks the element geometry: outline points and planar faces parallel to the axes (pos, ref, area)."""
        opt = Options()
        opt.ComputeReferences = True
        opt.IncludeNonVisibleObjects = nonvisible
        opt.View = view
        geo = e.get_Geometry(opt)
        pts = []
        fu = []
        fv = []
        if not geo:
            return pts, fu, fv

        def take_solid(sol, xf, family):
            for edge in sol.Edges:
                try:
                    crv = edge.AsCurve()
                    for k in (0, 1):
                        p = crv.GetEndPoint(k)
                        if xf is not None:
                            p = xf.OfPoint(p)
                        pts.append(fr.to_local_ft(p.X, p.Y))
                except Exception:
                    continue
            for face in sol.Faces:
                try:
                    if not isinstance(face, PlanarFace):
                        continue
                    ref = face.Reference
                    if ref is None:
                        continue
                    n = face.FaceNormal
                    o = face.Origin
                    if xf is not None:
                        n = xf.OfVector(n)
                        o = xf.OfPoint(o)
                    nu, nv = fr.to_local_vec(n.X, n.Y)
                    pu, pv = fr.to_local_ft(o.X, o.Y)
                    if abs(nu) < NORMAL_COS and abs(nv) < NORMAL_COS:
                        continue
                    if family:
                        ref = symbol_to_instance_ref(ref, e)
                        if ref is None:
                            continue
                    try:
                        area = face.Area
                    except Exception:
                        area = 0.0
                    if abs(nu) >= NORMAL_COS:
                        fu.append((pu, ref, area))
                    else:
                        fv.append((pv, ref, area))
                except Exception:
                    continue

        for item in geo:
            try:
                if isinstance(item, GeometryInstance):
                    xf = item.Transform
                    if is_family:
                        sym = item.GetSymbolGeometry()
                        if not sym:
                            continue
                        for si in sym:
                            if isinstance(si, Solid) and si.Faces.Size > 0:
                                take_solid(si, xf, True)
                    else:
                        inst = item.GetInstanceGeometry()
                        if inst:
                            for si in inst:
                                if isinstance(si, Solid) and si.Faces.Size > 0:
                                    take_solid(si, None, False)
                elif isinstance(item, Solid) and item.Faces.Size > 0:
                    take_solid(item, None, False)
            except Exception:
                continue
        return pts, fu, fv

    def dedupe_faces(faces):
        """[(pos, ref, area)] -> [(pos, ref)] without duplicates by position (the face with the larger area stays)."""
        faces = sorted(faces, key=lambda f: f[0])
        groups = []
        for f in faces:
            if groups and abs(f[0] - groups[-1][-1][0]) <= FACE_POS_TOL_MM:
                groups[-1].append(f)
            else:
                groups.append([f])
        out = []
        for g in groups:
            best = g[0]
            for f in g:
                if f[2] > best[2]:
                    best = f
            out.append((best[0], best[1]))
        return out

    def inter_faces(faces, lo, hi):
        """Interior planar faces [(pos, ref, area)] (opening edges etc.), one per position (with the largest area)."""
        cand = [f for f in faces if lo + INTER_MIN_MM < f[0] < hi - INTER_MIN_MM]
        cand.sort(key=lambda f: f[0])
        groups = []
        for f in cand:
            if groups and abs(f[0] - groups[-1][-1][0]) <= FACE_POS_TOL_MM:
                groups[-1].append(f)
            else:
                groups.append([f])
        out = []
        for g in groups[:12]:
            best = g[0]
            for f in g:
                if f[2] > best[2]:
                    best = f
            out.append((best[0], best[1], best[2]))
        return out

    def read_element(e, fr):
        """Element -> ElemInfo in the local system, or (None, reason)."""
        is_family = isinstance(e, FamilyInstance)
        pts, fu, fv = scan_geometry(e, fr, False, is_family)
        if not pts and not fu and not fv:
            pts, fu, fv = scan_geometry(e, fr, True, is_family)
            if not pts and not fu and not fv:
                return None, u"no geometry on this view"
        if not fu and not fv:
            return None, u"no planar faces parallel to the grid axes (rotated or curved)"
        if pts:
            u0 = min(p[0] for p in pts)
            u1 = max(p[0] for p in pts)
            v0 = min(p[1] for p in pts)
            v1 = max(p[1] for p in pts)
        else:
            us = [x[0] for x in fu]
            vs = [x[0] for x in fv]
            if not us or not vs:
                return None, u"could not determine the extents"
            u0, u1, v0, v1 = min(us), max(us), min(vs), max(vs)
        if (u1 - u0) < MIN_ELEMENT_MM or (v1 - v0) < MIN_ELEMENT_MM:
            return None, u"too small (< %d mm)" % int(MIN_ELEMENT_MM)

        def extremes(faces, lo, hi):
            out = []
            for target in (lo, hi):
                best = None
                for (pos, ref, area) in faces:
                    if abs(pos - target) <= FACE_POS_TOL_MM:
                        if best is None or area > best[2]:
                            best = (pos, ref, area)
                if best is not None:
                    out.append((best[0], best[1]))
            return out

        def intermediates(faces, lo, hi):
            cand = [f for f in faces if lo + INTER_MIN_MM < f[0] < hi - INTER_MIN_MM]
            cand.sort(key=lambda f: f[0])
            groups = []
            for f in cand:
                if groups and abs(f[0] - groups[-1][-1][0]) <= FACE_POS_TOL_MM:
                    groups[-1].append(f)
                else:
                    groups.append([f])
            out = []
            for g in groups[:INTER_MAX_PER_AXIS]:
                best = g[0]
                for f in g:
                    if f[2] > best[2]:
                        best = f
                out.append((best[0], best[1]))
            return out

        faces_u = extremes(fu, u0, u1)
        faces_v = extremes(fv, v0, v1)
        if len(faces_u) < 2 or len(faces_v) < 2:
            # not enough faces on the extent planes: adding invisible geometry
            try:
                p2, fu2, fv2 = scan_geometry(e, fr, True, is_family)
                fu = fu + fu2
                fv = fv + fv2
                faces_u = extremes(fu, u0, u1)
                faces_v = extremes(fv, v0, v1)
            except Exception:
                pass
        if is_family and INTERMEDIATE_FACES:
            faces_u = faces_u + intermediates(fu, u0, u1)
            faces_v = faces_v + intermediates(fv, v0, v1)
        if not faces_u and not faces_v:
            return None, u"no faces on the extent planes"
        info = ElemInfo(str(eid_int(e.Id)), element_label(e), u"Wall" if isinstance(e, Wall) else u"Column",
                        u0, u1, v0, v1, faces_u, faces_v, e)
        info.all_u = dedupe_faces(fu)
        info.all_v = dedupe_faces(fv)
        if info.kind == u"Wall":
            info.inter_u = inter_faces(fu, u0, u1)
            info.inter_v = inter_faces(fv, v0, v1)
        return info, None

    def recover_faces(elems):
        """A wall end cut by a geometry join has no face with a reference. Take the coplanar face of a neighbour
        (at joins, walls lie flush). Returns the number of recovered faces."""
        tol = RECOVER_FACE_TOL_MM
        fixed = 0
        for e in elems:
            for axis in ('u', 'v'):
                lo, hi = (e.u0, e.u1) if axis == 'u' else (e.v0, e.v1)
                faces = e.faces_u if axis == 'u' else e.faces_v
                for target in (lo, hi):
                    if any(abs(p - target) <= FACE_POS_TOL_MM for (p, r) in faces):
                        continue
                    best = None
                    for o in elems:
                        if o is e:
                            continue
                        olo, ohi = (o.u0, o.u1) if axis == 'u' else (o.v0, o.v1)
                        if abs(olo - target) > tol and abs(ohi - target) > tol:
                            continue
                        for (p, r) in (o.all_u if axis == 'u' else o.all_v):
                            d = abs(p - target)
                            if d <= tol and (best is None or d < best[0]):
                                best = (d, p, r)
                    if best is None:
                        continue
                    faces.append((best[1], best[2]))
                    if axis == 'u':
                        if target == lo:
                            e.u0 = min(e.u0, best[1]) if best[1] < e.u0 else e.u0
                        else:
                            e.u1 = max(e.u1, best[1]) if best[1] > e.u1 else e.u1
                    else:
                        if target == lo:
                            e.v0 = min(e.v0, best[1]) if best[1] < e.v0 else e.v0
                        else:
                            e.v1 = max(e.v1, best[1]) if best[1] > e.v1 else e.v1
                    fixed += 1
        return fixed

    def read_grid(g, fr):
        """Grid -> GridInfo, or (None, reason)."""
        try:
            crv = g.Curve
            if not isinstance(crv, Line):
                return None, u"not straight (arc/multi-segment)"
            p0 = crv.GetEndPoint(0)
            p1 = crv.GetEndPoint(1)
            u0, v0 = fr.to_local_ft(p0.X, p0.Y)
            u1, v1 = fr.to_local_ft(p1.X, p1.Y)
            du, dv = u1 - u0, v1 - v0
            length = math.hypot(du, dv)
            if length < 1.0:
                return None, u"zero length"
            ref = get_grid_ref(g)
            if ref is None:
                return None, u"could not get a reference"
            if abs(dv) / length >= NORMAL_COS:
                axis, pos = 'u', (u0 + u1) / 2.0
                lo, hi = min(v0, v1), max(v0, v1)
                perp0, perp1 = v0, v1
            elif abs(du) / length >= NORMAL_COS:
                axis, pos = 'v', (v0 + v1) / 2.0
                lo, hi = min(u0, u1), max(u0, u1)
                perp0, perp1 = u0, u1
            else:
                return None, u"not parallel to the main grid axes"
            side = 0
            has_bubble = None
            try:
                b0 = bool(g.IsBubbleVisibleInView(DatumEnds.End0, view))
                b1 = bool(g.IsBubbleVisibleInView(DatumEnds.End1, view))
                has_bubble = bool(b0 or b1)
                # which end of the Grid.Curve corresponds to DatumEnds.End0 depends on the model/view (see BUBBLE_END0_IS_P0)
                ends = []
                if b0:
                    ends.append('p0' if BUBBLE_END0_IS_P0 else 'p1')
                if b1:
                    ends.append('p1' if BUBBLE_END0_IS_P0 else 'p0')
                if len(ends) == 1:
                    pb, po = (perp0, perp1) if ends[0] == 'p0' else (perp1, perp0)
                    side = 1 if pb > po else -1
            except Exception:
                side = 0
                has_bubble = None
            return GridInfo(str(eid_int(g.Id)), g.Name, axis, pos, ref, lo, hi, side, g, has_bubble), None
        except Exception as ex:
            return None, exc_text(ex)

    # -----------------------------------------------------------------
    #  Dimension type
    # -----------------------------------------------------------------

    def linear_dim_types():
        res = []
        try:
            for t in FilteredElementCollector(doc).OfClass(DimensionType):
                try:
                    if DimensionStyleType is not None and t.StyleType != DimensionStyleType.Linear:
                        continue
                    res.append(t)
                except Exception:
                    continue
        except Exception:
            pass
        return res

    def type_name(t):
        try:
            return t.Name
        except Exception:
            try:
                return t.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
            except Exception:
                return u""

    def pick_dim_type(notes):
        """Type from DIM_TYPE_NAME, otherwise the default type for linear dimensions."""
        want = (DIM_TYPE_NAME or u"").strip()
        if want:
            for t in linear_dim_types():
                if type_name(t) == want:
                    return t
            notes.append(u"Dimension type '%s' not found - the default type was used." % want)
        try:
            tid = doc.GetDefaultElementTypeId(ElementTypeGroup.LinearDimensionType)
            t = doc.GetElement(tid)
            if t is not None:
                return t
        except Exception:
            pass
        return None

    def read_type_metrics(dt, prm):
        """Digit height and width factor are taken from the dimension type (otherwise from the settings)."""
        if dt is None:
            return
        try:
            p = dt.get_Parameter(BuiltInParameter.TEXT_SIZE)
            if p is not None:
                h = p.AsDouble() * FT_MM
                if 1.0 <= h <= 10.0:
                    prm.text_h_paper = h
        except Exception:
            pass
        try:
            p = dt.get_Parameter(BuiltInParameter.TEXT_WIDTH_SCALE)
            if p is not None:
                w = p.AsDouble()
                if 0.3 <= w <= 3.0:
                    prm.width_factor = w
        except Exception:
            pass

    def audit_dim_type(dt):
        """Warnings if the dimension type does not meet the drafting standard (45-degree ticks)."""
        msgs = []
        if dt is None:
            return msgs
        try:
            p = dt.get_Parameter(BuiltInParameter.DIM_STYLE_TICK_MARK)
            if p is not None:
                tid = p.AsElementId()
                if tid is None or eid_int(tid) <= 0:
                    msgs.append(u"The dimension type has no tick mark set. Building drawings need 45-degree ticks (drafting standard).")
                else:
                    tm = doc.GetElement(tid)
                    name = (type_name(tm) if tm is not None else u"") or u""
                    low = name.lower()
                    ok = False
                    for k in (u"засечк", u"диагонал", u"diagonal", u"tick", u"slash", u"наклон"):
                        if k in low:
                            ok = True
                    if not ok:
                        msgs.append(u"The dimension type uses '%s', which is not a tick mark. 45-degree ticks are required (drafting standard) "
                                    u"(set them in the dimension type properties or specify DIM_TYPE_NAME)." % name)
        except Exception:
            pass
        return msgs

    # -----------------------------------------------------------------
    #  Creating dimensions
    # -----------------------------------------------------------------

    def scan_existing_dims(fr, prm):
        """Dimensions already on the view: obstacle rectangles in local coordinates (by the dimension extents),
        sets of references (to avoid duplicating identical ones) and sets of element ids (for grid chains)."""
        rects = []
        rep_sets = []
        id_sets = []
        m = prm.mm(2.0)
        try:
            col = FilteredElementCollector(doc, view.Id).OfClass(Dimension)
        except Exception:
            return rects, rep_sets, id_sets
        for d in col:
            try:
                refs = [r for r in d.References]
            except Exception:
                refs = []
            reps = None
            if refs:
                id_sets.append(set(eid_int(r.ElementId) for r in refs))
                try:
                    reps = frozenset(r.ConvertToStableRepresentation(doc) for r in refs)
                    rep_sets.append(reps)
                except Exception:
                    reps = None
            try:
                bb = d.get_BoundingBox(view)
                if bb is None:
                    continue
                pts = [fr.to_local_ft(x, y) for x in (bb.Min.X, bb.Max.X) for y in (bb.Min.Y, bb.Max.Y)]
                rects.append(((min(p[0] for p in pts) - m, min(p[1] for p in pts) - m,
                               max(p[0] for p in pts) + m, max(p[1] for p in pts) + m), reps))
            except Exception:
                continue
        return rects, rep_sets, id_sets

    def make_grid_exists_checker(id_sets):
        """Whether the view has a dimension that already references all grids of the chain."""
        def exists(gs):
            want = set()
            for g in gs:
                try:
                    want.add(eid_int(g.element.Id))
                except Exception:
                    return False
            for s in id_sets:
                if want <= s:
                    return True
            return False
        return exists

    def chain_reps(ch):
        try:
            return frozenset(it.ref.ConvertToStableRepresentation(doc) for it in ch.items)
        except Exception:
            return None

    def create_dimension(ch, fr, dim_type):
        ra = ReferenceArray()
        for it in ch.items:
            ra.Append(it.ref)
        a0 = ch.items[0].pos
        a1 = ch.items[-1].pos
        if ch.axis == 'u':
            x0, y0 = fr.to_world_ft(a0, ch.line)
            x1, y1 = fr.to_world_ft(a1, ch.line)
        else:
            x0, y0 = fr.to_world_ft(ch.line, a0)
            x1, y1 = fr.to_world_ft(ch.line, a1)
        ln = Line.CreateBound(XYZ(x0, y0, 0), XYZ(x1, y1, 0))
        if dim_type is not None:
            return doc.Create.NewDimension(view, ln, ra, dim_type)
        return doc.Create.NewDimension(view, ln, ra)

    def dim_segments(dim):
        """List of dimension "segments"; for a single-segment dimension - the dimension itself."""
        try:
            segs = list(dim.Segments)
            if segs:
                return segs
        except Exception:
            pass
        return [dim]

    def try_enable_leader(dim):
        """Turn on the leader of a dimension (if this Revit version has such an instance parameter)."""
        for name in ("DIM_LEADER", "DIM_LEADER_TYPE"):
            try:
                bip = getattr(BuiltInParameter, name, None)
                if bip is None:
                    continue
                p = dim.get_Parameter(bip)
                if p is not None and not p.IsReadOnly:
                    p.Set(1)
                    return True
            except Exception:
                continue
        return False

    def adjust_texts(ch, fr, prm, stats):
        """Move the numbers of small segments onto leaders / past the chain end (per the planner's plan)."""
        dim = ch.dim
        n = len(ch.items) - 1
        need = [i for i in range(n) if ch.texts[i][0] != 0 or abs(ch.texts[i][1]) > 0.5]
        if not need:
            return
        segs = dim_segments(dim)
        if len(segs) != n:
            stats['mismatch'] += 1
            return
        keyed = []
        for s in segs:
            try:
                tp = s.TextPosition
                u, v = fr.to_local_ft(tp.X, tp.Y)
                keyed.append((u if ch.axis == 'u' else v, s))
            except Exception:
                stats['mismatch'] += 1
                return
        keyed.sort(key=lambda t: t[0])
        sc = prm.scale
        h = prm.text_h_paper
        dflt_sign = 1.0 if ch.axis == 'u' else -1.0
        moved_any = False
        for i in need:
            lvl, sh = ch.texts[i]
            s = keyed[i][1]
            try:
                if not s.IsTextPositionAdjustable():
                    stats['not_adjustable'] += 1
                    continue
                tp = s.TextPosition
                u, v = fr.to_local_ft(tp.X, tp.Y)
                if ch.axis == 'u':
                    along, perp = u, v
                else:
                    along, perp = v, u
                along += sh
                if lvl >= 1:
                    default_c = ch.line + dflt_sign * (T0 + h / 2.0) * sc
                    target_c = ch.line + ch.out * (level_d(prm, lvl) + h / 2.0) * sc
                    perp += (target_c - default_c)
                if ch.axis == 'u':
                    nu, nv = along, perp
                else:
                    nu, nv = perp, along
                x, y = fr.to_world_ft(nu, nv)
                s.TextPosition = XYZ(x, y, tp.Z)
                stats['moved'] += 1
                moved_any = True
            except Exception:
                stats['not_adjustable'] += 1
        if moved_any:
            if try_enable_leader(dim):
                stats['leader_on'] += 1
            else:
                stats['leader_unknown'] += 1

    def dim_alive(dim):
        try:
            return dim is not None and dim.IsValidObject and doc.GetElement(dim.Id) is not None
        except Exception:
            return False

    # -----------------------------------------------------------------
    #  Report
    # -----------------------------------------------------------------

    SIDE_NAMES = {'top': u"top", 'bottom': u"bottom", 'left': u"left", 'right': u"right"}
    KIND_NAMES = {'elements': u"element chain", 'satellite': u"local chain", 'overall': u"overall dimension",
                  'grids': u"grid chain", 'grids_overall': u"grid overall dimension"}

    def print_report(plan, stats, prm, dt_name, notes, n_alive):
        output.print_md(u"## Auto Dims - result")
        output.print_md(u"- View scale: **1:%d**, dimension type: **%s**, digit height: **%.1f mm**" %
                        (int(prm.scale), dt_name or u"project default", prm.text_h_paper))
        output.print_md(u"- Element groups: **%d**, chains: **%d**, dimensions created: **%d**" %
                        (len(plan.clusters), len(plan.chains), n_alive))
        output.print_md(u"- Numbers moved onto leaders / past the chain ends: **%d**" % stats['moved'])
        if stats['exists']:
            output.print_md(u"- Already on the view (skipped): **%d**" % stats['exists'])
        if stats['fail']:
            output.print_md(u"### Could not create (%d)" % len(stats['fail']))
            for (what, why) in stats['fail']:
                output.print_md(u"- %s - %s" % (what, why))
        if stats['deleted']:
            output.print_md(u"- Revit itself deleted problematic dimensions on completion: **%d**" % stats['deleted'])
        if stats['moved'] and not stats['leader_on']:
            notes.append(u"Numbers of small dimensions were moved to their places, but leaders could not be turned on automatically. "
                         u"If they have no leader lines - turn on the leader in the dimension / dimension type properties.")
        if stats['not_adjustable'] or stats['mismatch']:
            output.print_md(u"- Could not shift numbers: **%d** (segments do not support moving) / "
                            u"segments not matched: **%d**" % (stats['not_adjustable'], stats['mismatch']))
        warns = [(ch, w) for ch in plan.chains for w in ch.warn]
        if warns or plan.skipped or notes or plan.notes:
            output.print_md(u"### Needs attention")
            for n in notes + plan.notes:
                output.print_md(u"- %s" % n)
            for (label, why) in plan.skipped:
                output.print_md(u"- skipped **%s**: %s" % (label, why))
            agg = {}
            order = []
            for (ch, w) in warns:
                if w.startswith(u"outline offset reduced"):
                    key = u"%d chains have the outline offset reduced to 7-9 mm (the drafting standard allows 7 mm between lines)"
                    agg[key] = agg.get(key, 0) + 1
                    if key not in order:
                        order.append(key)
                    continue
                output.print_md(u"- %s (%s): %s" % (KIND_NAMES.get(ch.kind, ch.kind), SIDE_NAMES.get(ch.side, ch.side), w))
            for key in order:
                output.print_md(u"- " + (key % agg[key]))

    # -----------------------------------------------------------------
    #  main
    # -----------------------------------------------------------------

    # -----------------------------------------------------------------
    #  Settings window
    # -----------------------------------------------------------------

    def fmt_num(v):
        return (u"%g" % v)

    def show_settings_dialog(type_names):
        """Window with the launch parameters. Returns ({name: value}, dimension_type_name), or None if Cancel was pressed."""
        clr.AddReference("PresentationFramework")
        clr.AddReference("PresentationCore")
        clr.AddReference("WindowsBase")
        from System.Windows import (Window, Thickness, TextWrapping, HorizontalAlignment, VerticalAlignment,
                                    WindowStartupLocation, SizeToContent, SystemParameters, FontWeights,
                                    GridLength)
        from System.Windows.Controls import (StackPanel, CheckBox, TextBlock, TextBox, ComboBox, Button, ScrollViewer,
                                             DockPanel, Dock, Grid, ColumnDefinition, ScrollBarVisibility,
                                             Orientation, Separator)
        from System.Windows.Media import Brushes

        win = Window()
        win.Title = u"Auto Dims - settings"
        win.Width = 640
        win.SizeToContent = SizeToContent.Height
        win.MaxHeight = SystemParameters.WorkArea.Height * 0.92
        win.WindowStartupLocation = WindowStartupLocation.CenterScreen
        win.FontSize = 13
        try:
            from System.Windows.Interop import WindowInteropHelper
            from System.Diagnostics import Process
            WindowInteropHelper(win).Owner = Process.GetCurrentProcess().MainWindowHandle
        except Exception:
            pass

        root = DockPanel()
        win.Content = root

        # --- bottom button panel ---
        bar = DockPanel()
        bar.Margin = Thickness(12, 8, 12, 12)
        DockPanel.SetDock(bar, Dock.Bottom)
        btn_reset = Button()
        btn_reset.Content = u"Reset to defaults"
        btn_reset.Padding = Thickness(12, 4, 12, 4)
        DockPanel.SetDock(btn_reset, Dock.Left)
        bar.Children.Add(btn_reset)
        right = StackPanel()
        right.Orientation = Orientation.Horizontal
        right.HorizontalAlignment = HorizontalAlignment.Right
        btn_ok = Button()
        btn_ok.Content = u"Build"
        btn_ok.IsDefault = True
        btn_ok.Padding = Thickness(18, 4, 18, 4)
        btn_ok.Margin = Thickness(0, 0, 8, 0)
        btn_cancel = Button()
        btn_cancel.Content = u"Cancel"
        btn_cancel.IsCancel = True
        btn_cancel.Padding = Thickness(18, 4, 18, 4)
        right.Children.Add(btn_ok)
        right.Children.Add(btn_cancel)
        bar.Children.Add(right)
        root.Children.Add(bar)

        err = TextBlock()
        err.Foreground = Brushes.Red
        err.TextWrapping = TextWrapping.Wrap
        err.Margin = Thickness(14, 0, 14, 0)
        DockPanel.SetDock(err, Dock.Bottom)
        root.Children.Add(err)

        # --- scrollable content ---
        scroll = ScrollViewer()
        scroll.VerticalScrollBarVisibility = ScrollBarVisibility.Auto
        body = StackPanel()
        body.Margin = Thickness(14, 12, 14, 4)
        scroll.Content = body
        root.Children.Add(scroll)

        def heading(text, top=10):
            tb = TextBlock()
            tb.Text = text
            tb.FontWeight = FontWeights.Bold
            tb.FontSize = 14
            tb.Margin = Thickness(0, top, 0, 6)
            return tb

        def note(text, left=0):
            tb = TextBlock()
            tb.Text = text
            tb.Foreground = Brushes.Gray
            tb.FontSize = 11.5
            tb.TextWrapping = TextWrapping.Wrap
            tb.Margin = Thickness(left, 0, 0, 0)
            return tb

        intro = note(u"The defaults suit most plans. Change only what you need. "
                     u"Distances 'on paper' are multiplied by the view scale.")
        intro.Margin = Thickness(0, 0, 0, 4)
        body.Children.Add(intro)

        # --- dimension type ---
        body.Children.Add(heading(u"Dimension type", 8))
        type_box = ComboBox()
        type_items = [u"Project default"] + list(type_names)
        for t in type_items:
            type_box.Items.Add(t)
        sel = 0
        want = (DIM_TYPE_NAME or u"").strip()
        if want and want in type_names:
            sel = type_names.index(want) + 1
        type_box.SelectedIndex = sel
        body.Children.Add(type_box)
        body.Children.Add(note(u"The type should be set up per the drafting standard: 45-degree tick, digit height 2.5-3.5 mm, number above the line."))

        # --- what to build ---
        body.Children.Add(heading(u"What to build"))
        check_boxes = {}
        defaults_checks = {}
        for (name, title, hint) in UI_CHECKS:
            cb = CheckBox()
            cb.Content = title
            cb.FontWeight = FontWeights.SemiBold
            cb.IsChecked = bool(globals()[name])
            cb.Margin = Thickness(0, 4, 0, 0)
            body.Children.Add(cb)
            body.Children.Add(note(hint, 20))
            check_boxes[name] = cb
            defaults_checks[name] = bool(globals()[name])

        # --- distances and numbers ---
        body.Children.Add(heading(u"Distances and numbers"))
        boxes = {}
        defaults_num = {}
        for (name, title, hint, lo, hi, unit, is_int) in UI_NUMBERS:
            row = Grid()
            row.Margin = Thickness(0, 6, 0, 0)
            c0 = ColumnDefinition()
            c1 = ColumnDefinition()
            c1.Width = GridLength(170)
            row.ColumnDefinitions.Add(c0)
            row.ColumnDefinitions.Add(c1)
            left = StackPanel()
            t = TextBlock()
            t.Text = title
            t.FontWeight = FontWeights.SemiBold
            t.TextWrapping = TextWrapping.Wrap
            left.Children.Add(t)
            left.Children.Add(note(hint))
            left.Margin = Thickness(0, 0, 10, 0)
            Grid.SetColumn(left, 0)
            row.Children.Add(left)
            right_col = StackPanel()
            tbx = TextBox()
            tbx.Text = fmt_num(globals()[name])
            tbx.Width = 80
            tbx.HorizontalAlignment = HorizontalAlignment.Left
            tbx.Padding = Thickness(3, 2, 3, 2)
            right_col.Children.Add(tbx)
            right_col.Children.Add(note(u"%s  (range %s to %s)" % (unit, fmt_num(lo), fmt_num(hi))))
            right_col.VerticalAlignment = VerticalAlignment.Top
            Grid.SetColumn(right_col, 1)
            row.Children.Add(right_col)
            body.Children.Add(row)
            boxes[name] = (tbx, lo, hi, is_int, title)
            defaults_num[name] = fmt_num(globals()[name])

        result = {'ok': False}

        def on_ok(sender, args):
            vals = {}
            bad = None
            for (name, cb) in check_boxes.items():
                vals[name] = (cb.IsChecked == True)
            for (name, (tbx, lo, hi, is_int, title)) in boxes.items():
                tbx.BorderBrush = Brushes.Gray
                try:
                    v = float((tbx.Text or u"").strip().replace(u",", u"."))
                except ValueError:
                    v = None
                if v is None or v < lo or v > hi or (is_int and v != int(v)):
                    tbx.BorderBrush = Brushes.Red
                    if bad is None:
                        bad = u"'%s': enter %s from %s to %s." % (
                            title, u"an integer" if is_int else u"a number", fmt_num(lo), fmt_num(hi))
                else:
                    vals[name] = int(v) if is_int else v
            if bad:
                err.Text = bad
                return
            i = type_box.SelectedIndex
            result['values'] = vals
            result['type'] = u"" if i <= 0 else type_names[i - 1]
            result['ok'] = True
            win.Close()

        def on_reset(sender, args):
            for (name, cb) in check_boxes.items():
                cb.IsChecked = defaults_checks[name]
            for (name, (tbx, lo, hi, is_int, title)) in boxes.items():
                tbx.Text = defaults_num[name]
                tbx.BorderBrush = Brushes.Gray
            err.Text = u""
            type_box.SelectedIndex = sel

        btn_ok.Click += on_ok
        btn_reset.Click += on_reset
        win.ShowDialog()
        if not result['ok']:
            return None
        return result['values'], result['type']

    def main():
        if not isinstance(view, ViewPlan):
            forms.alert(u"Open a plan view (floor, ceiling, structural) and run the script again.", title=__title__)
            return

        cat_ids = category_ids()

        # --- selection: pre-selected elements or a selection window ---
        selected = []
        try:
            pre = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
            pre = [e for e in pre if e is not None and (isinstance(e, Grid) or
                   (e.Category is not None and eid_int(e.Category.Id) in cat_ids))]
        except Exception:
            pre = []
        if pre:
            selected = pre
        else:
            try:
                refs = uidoc.Selection.PickObjects(
                    ObjectType.Element, PickFilter(cat_ids),
                    u"Select grids, walls and columns with a window, then press Enter")
            except Exception:
                return          # Esc
            selected = [doc.GetElement(r.ElementId) for r in refs]
        if not selected:
            forms.alert(u"Nothing selected.", title=__title__)
            return

        grid_elems = []
        elem_objs = []
        seen = set()
        for e in selected:
            if e is None:
                continue
            i = eid_int(e.Id)
            if i in seen:
                continue
            seen.add(i)
            if isinstance(e, Grid):
                grid_elems.append(e)
                continue
            try:
                if e.Category is None or eid_int(e.Category.Id) not in cat_ids:
                    continue
                if isinstance(e, FamilyInstance) and e.SuperComponent is not None:
                    continue
            except Exception:
                continue
            elem_objs.append(e)
        if not elem_objs:
            forms.alert(u"The selection contains no walls or columns.", title=__title__)
            return


        # --- launch parameters (window); if the window fails, work with the default settings ---
        try:
            names = sorted(set(type_name(t) for t in linear_dim_types()))
            res = show_settings_dialog(names)
        except Exception as ex:
            res = ({}, DIM_TYPE_NAME)
            output.print_md(u"- The settings window failed to open (%s) - default values were used." % exc_text(ex))
        if res is None:
            return          # Cancel
        apply_ui_settings(res[0])
        globals()['DIM_TYPE_NAME'] = res[1]

        notes = []
        # --- local coordinate system: by the grids, closest to the view's "right" direction ---
        try:
            rd = view.RightDirection
            phi = math.atan2(rd.Y, rd.X)
        except Exception:
            phi = 0.0
        angles = []
        for g in grid_elems:
            try:
                d = g.Curve.Direction
                angles.append(math.atan2(d.Y, d.X))
            except Exception:
                pass
        if not angles:                       # no grids - take the wall directions
            for e in elem_objs:
                try:
                    if isinstance(e, Wall):
                        d = e.Location.Curve.Direction
                        angles.append(math.atan2(d.Y, d.X))
                except Exception:
                    pass
        theta = detect_theta(angles, phi)
        fr = Frame(theta)
        if abs(theta - phi) > math.radians(0.01):
            notes.append(u"The grids are rotated relative to the view by %.2f deg - dimensions were built along the grids." %
                         math.degrees(theta - phi))

        grids = []
        for g in grid_elems:
            gi, why = read_grid(g, fr)
            if gi is None:
                try:
                    nm = g.Name
                except Exception:
                    nm = u"?"
                notes.append(u"Grid %s skipped: %s" % (nm, why))
            else:
                grids.append(gi)

        elems = []
        skipped_pre = []
        for e in elem_objs:
            try:
                info, why = read_element(e, fr)
            except Exception as ex:
                info, why = None, exc_text(ex)
            if info is None:
                skipped_pre.append((element_label(e), why))
            else:
                elems.append(info)

        if not elems:
            forms.alert(u"Could not read the geometry of any element (see the output window).", title=__title__)
            for (lbl, why) in skipped_pre:
                output.print_md(u"- skipped **%s**: %s" % (lbl, why))
            return

        # --- view and dimension type parameters ---
        try:
            scale = int(view.Scale)
        except Exception:
            scale = 100
        prm = Params(scale)
        dim_type = pick_dim_type(notes)
        read_type_metrics(dim_type, prm)
        notes += audit_dim_type(dim_type)
        dt_name = type_name(dim_type) if dim_type is not None else u""

        # --- dimensions already on the view: obstacles and "already exists" ---
        fixed, ex_reps, ex_ids = scan_existing_dims(fr, prm)

        # --- wall ends cut by a geometry join: take coplanar faces of neighbours ---
        nrec = recover_faces(elems)
        if nrec:
            notes.append(u"Recovered faces on walls with a geometry join: %d (coplanar faces of neighbouring elements were used)." % nrec)

        # --- plan: first a "clean" one, to find out which dimensions are already on the view (their rectangles are not obstacles) ---
        grid_chk = make_grid_exists_checker(ex_ids)
        plan = plan_all(elems, grids, prm, grid_chk, None)
        if fixed:
            planned = set()
            for ch in plan.chains:
                rp = chain_reps(ch)
                if rp is not None:
                    planned.add(rp)
            rects = [r for (r, rp) in fixed if rp is None or rp not in planned]
            if rects:
                plan = plan_all(elems, grids, prm, grid_chk, rects)
        plan.skipped = skipped_pre + plan.skipped

        if not plan.chains:
            forms.alert(u"Nothing to place: no chains were found.", title=__title__)
            return

        stats = {'moved': 0, 'not_adjustable': 0, 'mismatch': 0, 'fail': [], 'deleted': 0,
                 'leader_on': 0, 'leader_unknown': 0, 'exists': 0}
        failure_handler = DimFailureSwallower()
        tg = TransactionGroup(doc, u"Auto Dims")
        tg.Start()
        t = None
        try:
            t = Transaction(doc, u"Auto Dims")
            opts = t.GetFailureHandlingOptions()
            opts.SetFailuresPreprocessor(failure_handler)
            t.SetFailureHandlingOptions(opts)
            t.Start()
            created = []
            for ch in plan.chains:
                what = u"%s (%s): %s" % (KIND_NAMES.get(ch.kind, ch.kind), SIDE_NAMES.get(ch.side, ch.side),
                                         describe_chain(ch))
                reps = chain_reps(ch)
                if reps is not None and reps in ex_reps:
                    stats['exists'] += 1          # an identical dimension already exists on the view
                    continue
                try:
                    dim = create_dimension(ch, fr, dim_type)
                except Exception as ex:
                    stats['fail'].append((what, exc_text(ex)))
                    continue
                if dim is None:
                    stats['fail'].append((what, u"Revit did not create the dimension"))
                    continue
                ch.dim = dim
                created.append(ch)
            doc.Regenerate()           # without regeneration TextPosition is unavailable
            for ch in created:
                try:
                    adjust_texts(ch, fr, prm, stats)
                except Exception:
                    stats['not_adjustable'] += 1
            t.Commit()
            tg.Assimilate()
        except Exception as ex:
            try:
                if t is not None and t.HasStarted() and not t.HasEnded():
                    t.RollBack()
            except Exception:
                pass
            try:
                tg.RollBack()
            except Exception:
                pass
            forms.alert(u"Error:\n%s" % exc_text(ex), title=__title__)
            return

        n_alive = 0
        for ch in plan.chains:
            if ch.dim is not None:
                if dim_alive(ch.dim):
                    n_alive += 1
                else:
                    stats['deleted'] += 1
        print_report(plan, stats, prm, dt_name, notes, n_alive)

    if __name__ == "__main__":
        main()
