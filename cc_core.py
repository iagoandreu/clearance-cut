"""Clearance Cut - all the working code. RE-IMPORTED ON EVERY COMMAND EVENT.

Nothing may keep state in a module global between events; per-dialog state lives in
the _cc_state module (state()).

TWO COMMANDS

1. Clearance Cut  (parametric)
   Subtracts a tool body grown by a clearance from one or more target bodies. The
   clearance is a user parameter (default name `clearance`): change it in Modify >
   Change Parameters and every cut made with it updates. Timeline, per target
   component: Copy body (tool) -> Offset Faces (all faces, = parameter) -> Combine Cut,
   or, where Offset Faces fails (bones and other many-patch NURBS bodies), Offset
   surface of the tool's faces (= parameter) -> Stitch -> Combine Cut (see grow()).
   Both stay linked to the tool, so editing the tool upstream updates too.

2. Undercut Removal  (static result)
   The targets are pushed onto the tool along an insertion direction (the arrow).
   In the targets' frame the tool then travels along the arrow, from far away to
   where it sits, and every point it passes through has to be empty. That region is
   the tool (grown by the clearance) swept along the arrow to beyond the targets;
   it is cut from every target, so they slide on without interference.

   Method (undercut_removal): the tool is cropped to what can reach the targets
   (box around the targets along the arrow), grown by the clearance once
   (grow_temp: Offset Faces, else per-face Thicken pieces) and subtracted from a
   copy of each target at positions `step` apart along the arrow, only where it can
   touch. Exact booleans; every position keeps >= clearance - step/2, the cut face
   ripples by <= step/2. The removed material goes in a base feature per target
   ("Undercut of ...") and a Combine cut takes it out. A "Towards" vertex/point
   picks the arrow's sense; the arrow can still be flipped.
   (The exact sweep - silhouette walls + Boundary Fill - was dropped: it failed on
   bone NURBS with tangent walls. Backup of that code outside the add-in.)
   Change of tool, direction or clearance: undo / delete and run it again.

   Verification: the tool (no clearance) is moved along the arrow in steps, denser
   near the seated position, and intersected with every cut target. The report
   gives the worst overlap found (should be 0) and the minimum gap at the seat.

UNITS
    Fusion internal is centimetres; dialogs and reports are millimetres.
"""

import adsk.core
import adsk.fusion

import json
import math
import os
import re
import sys
import time
import traceback
import types

C = adsk.core
F = adsk.fusion

ADDIN_DIR = os.path.dirname(os.path.realpath(__file__))
LOG_PATH = os.path.join(ADDIN_DIR, 'ClearanceCut.log')
SETTINGS_PATH = os.path.join(ADDIN_DIR, 'last_settings.json')
VERSION = '1.0.0'
CM = 10.0                      # mm per cm
MM = 0.1                       # cm per mm

CMD_CLR = 'ClearanceCut_Clearance'
CMD_UND = 'ClearanceCut_Undercut'
NAME_CLR = 'Clearance Cut'
NAME_UND = 'Undercut Removal'
RES_CLR = os.path.join(ADDIN_DIR, 'resources', 'Clearance')
RES_UND = os.path.join(ADDIN_DIR, 'resources', 'Undercut')

DEFAULTS = {'param': 'clearance', 'clr_mm': 0.2, 'und_clr_mm': 0.2,
            'keep_sweep': False, 'verify': True, 'preview_und': False, 'preview_clr': False,
            'step_mm': 0.2,
            'steps': 12}

CREASE_DEG = 1.0               # edges sharper than this get a tube when growing
CHORD_CM = 2e-4                # 2 um: tube polylines follow their edge this closely
CROP_MARGIN_CM = 0.1           # 1 mm beyond clearance around the targets' shadow
VOL_TOL = 1e-6                 # cm3 (0.001 mm3): overlap below this is none
SENSE_FILTERS = ['Vertices', 'SketchPoints', 'ConstructionPoints']
DIR_FILTERS = ['SketchLines', 'LinearEdges', 'ConstructionLines',
               'PlanarFaces', 'ConstructionPlanes']


# --------------------------------------------------------------------------- #
# plumbing
# --------------------------------------------------------------------------- #

def log(msg):
    try:
        with open(LOG_PATH, 'a', encoding='utf-8') as fh:
            fh.write('%s  %s\n' % (time.strftime('%H:%M:%S'), msg))
    except Exception:
        pass


def short_error(tb):
    lines = [ln for ln in tb.strip().splitlines() if ln.strip()]
    for ln in reversed(lines):
        if 'Error' in ln or 'error' in ln:
            return ln.strip()[:400]
    return lines[-1][:400] if lines else 'unknown error'


def state():
    st = sys.modules.get('_cc_state')
    if st is None:
        st = types.ModuleType('_cc_state')
        st.graphics = None
        st.last = None
        sys.modules['_cc_state'] = st
    return st


def load_settings():
    o = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding='utf-8') as fh:
            o.update(json.load(fh))
    except Exception:
        pass
    return o


def save_settings(upd):
    o = load_settings()
    o.update(upd)
    try:
        with open(SETTINGS_PATH, 'w', encoding='utf-8') as fh:
            json.dump(o, fh, indent=1)
    except Exception:
        pass


def _esc(t):
    return str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def design(app):
    des = F.Design.cast(app.activeProduct)
    if des is None:
        raise ValueError('Open a design first.')
    if des.designType != F.DesignTypes.ParametricDesignType:
        raise ValueError('This needs a parametric design (Capture Design History on).')
    return des


def _vec(a):
    return C.Vector3D.create(a[0], a[1], a[2])


def _unit(v):
    v = v.copy()
    if v.length < 1e-12:
        raise ValueError('The direction has zero length.')
    v.normalize()
    return v


def _moved(p, d, k):
    q = p.copy()
    q.translateBy(_scaled(d, k))
    return q


def _radius(body):
    bb = body.boundingBox
    return bb.minPoint.distanceTo(bb.maxPoint) / 2.0


def _scaled(v, k):
    v = v.copy()
    v.scaleBy(k)
    return v


def _dot(p, d):
    return p.x * d.x + p.y * d.y + p.z * d.z


def _extent(body, d):
    """(min, max) of p.d over the body's bounding-box corners: conservative."""
    bb = body.boundingBox
    lo, hi = bb.minPoint, bb.maxPoint
    vals = [_dot(C.Point3D.create(x, y, z), d)
            for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    return min(vals), max(vals)


def _centre(body):
    bb = body.boundingBox
    lo, hi = bb.minPoint, bb.maxPoint
    return C.Point3D.create((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2)


def _native(body):
    return body.nativeObject or body


def _local_matrix(body):
    """World -> the body's component space."""
    m = C.Matrix3D.create()
    occ = body.assemblyContext
    if occ is not None:
        m = occ.transform2.copy()
        m.invert()
    return m


def group_targets(tool, targets):
    """[(component, [native target bodies])] in first-seen order."""
    seen = {}
    order = []
    tk = _native(tool).entityToken
    for t in targets:
        n = _native(t)
        if n.entityToken == tk:
            raise ValueError('The tool body is also a target.')
        if n.entityToken in seen:
            raise ValueError('"%s" is selected twice (or two instances of the same component '
                             'are targets - make the component independent first).' % n.name)
        seen[n.entityToken] = True
        comp = n.parentComponent
        for g in order:
            if g[0] == comp:
                g[1].append((t, n))
                break
        else:
            order.append((comp, [(t, n)]))
    return order


def _timeline_cleanup(des, start):
    """Delete every timeline item created since index `start`, newest first."""
    tl = des.timeline
    end = tl.markerPosition
    for i in range(end - 1, start - 1, -1):
        try:
            tl.item(i).entity.deleteMe()
        except Exception:
            log('cleanup: could not delete timeline item %d\n%s' % (i, traceback.format_exc()))


# --------------------------------------------------------------------------- #
# direction
# --------------------------------------------------------------------------- #

def direction_of(ent):
    """(unit vector, origin point) of a line or the normal of a plane."""
    ot = ent.objectType
    if ot == F.SketchLine.classType():
        g = F.SketchLine.cast(ent).worldGeometry
        return _unit(g.startPoint.vectorTo(g.endPoint)), g.startPoint
    if ot == F.BRepEdge.classType():
        e = F.BRepEdge.cast(ent)
        a, b = e.startVertex.geometry, e.endVertex.geometry
        return _unit(a.vectorTo(b)), a
    if ot == F.ConstructionAxis.classType():
        g = F.ConstructionAxis.cast(ent).geometry
        return _unit(g.direction), g.origin
    if ot == F.BRepFace.classType():
        fa = F.BRepFace.cast(ent)
        ok, n = fa.evaluator.getNormalAtPoint(fa.pointOnFace)
        return _unit(n), fa.pointOnFace
    if ot == F.ConstructionPlane.classType():
        g = F.ConstructionPlane.cast(ent).geometry
        return _unit(g.normal), g.origin
    raise ValueError('Pick a line, an edge, an axis or a plane for the direction.')


# --------------------------------------------------------------------------- #
# 1. clearance cut (parametric)
# --------------------------------------------------------------------------- #

def ensure_param(des, name, value_cm):
    if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', name or ''):
        raise ValueError('"%s" is not a valid parameter name.' % name)
    expr = '%s mm' % ('%.6f' % (value_cm * CM)).rstrip('0').rstrip('.')
    p = des.userParameters.itemByName(name)
    if p is None:
        if des.allParameters.itemByName(name) is not None:
            raise ValueError('"%s" is a model parameter; use another name.' % name)
        p = des.userParameters.add(name, C.ValueInput.createByString(expr), 'mm',
                                   'Clearance of Clearance Cut')
    elif abs(p.value - value_cm) > 1e-9:
        p.expression = expr
    return p


def _is_crease(e):
    """Edge between two faces whose normals differ by more than CREASE_DEG."""
    fs = list(e.faces)
    if len(fs) != 2 or fs[0] == fs[1]:
        return False
    for p in _samples(e.evaluator, 5):
        ok1, n1 = fs[0].evaluator.getNormalAtPoint(p)
        ok2, n2 = fs[1].evaluator.getNormalAtPoint(p)
        if ok1 and ok2 and math.degrees(n1.angleTo(n2)) > CREASE_DEG:
            return True
    return False


def _union(tbm, acc, x):
    if acc is None:
        return x
    if not tbm.booleanOperation(acc, x, F.BooleanTypes.UnionBooleanType):
        raise RuntimeError('a union failed while growing the tool')
    return acc


def _on_planes(e, planes, tol=1e-4):
    for p in _samples(e.evaluator, 5):
        if not any(abs(_dot(p, n) - off) < tol for n, off in planes):
            return False
    return True


def crease_tubes(tool, c_cm, planes=None):
    """Temporary body: every point within c of a sharp edge. Each edge is followed by
    a polyline within CHORD_CM of it (curve strokes) and covered by cylinders and
    spheres of radius c + CHORD_CM, so the true tube is inside it."""
    tbm = F.TemporaryBRepManager.get()
    r = c_cm + CHORD_CM
    acc = None
    n = 0
    for e in tool.edges:
        if not _is_crease(e) or (planes and _on_planes(e, planes)):
            continue
        n += 1
        ev = e.evaluator
        ok, t0, t1 = ev.getParameterExtents()
        ok, pts = ev.getStrokes(t0, t1, CHORD_CM)
        if not ok or not pts:
            pts = [e.startVertex.geometry, e.endVertex.geometry]
        piece = None
        prev = None
        for p in pts:
            piece = _union(tbm, piece, tbm.createSphere(p, r))
            if prev is not None and prev.distanceTo(p) > 1e-6:
                piece = _union(tbm, piece, tbm.createCylinderOrCone(prev, r, p, r))
            prev = p
        acc = _union(tbm, acc, piece)
    return acc, n


def grow_pieces(des, tool, c_cm, info=None, planes=None):
    """Temporary body (world): the tool grown by c, built as the Minkowski sum
    piece by piece - for bodies Offset Faces cannot grow (bones: many NURBS patches
    meeting a cut plane at a sharp edge). Every point within c of the tool is
    within c of a face interior (along its normal: the face thickened by c), of a
    sharp edge (crease_tubes) or of a vertex on one (the tubes' spheres):
      Copy -> Unstitch (one sheet per face) -> Thicken each sheet by c, outward
      -> union of tool, slabs and tubes in the TemporaryBRepManager.
    Helper features are deleted. About half a minute for a 170-face bone."""
    root = des.rootComponent
    fe = root.features
    tl = des.timeline
    tbm = F.TemporaryBRepManager.get()
    prev = des.activeOccurrence
    des.activateRootComponent()
    start = tl.markerPosition
    t0 = time.time()
    try:
        cp = fe.copyPasteBodies.add(tool)
        us = fe.unstitchFeatures.add(C.ObjectCollection.createWithArray([cp.bodies.item(0)]),
                                     False)
        faces = C.ObjectCollection.create()
        for b in us.bodies:
            for f in b.faces:
                faces.add(f)
        slabs = None
        for sign in (1.0, -1.0):
            try:
                th = fe.thickenFeatures.add(fe.thickenFeatures.createInput(
                    faces, C.ValueInput.createByReal(sign * c_cm), False,
                    F.FeatureOperations.NewBodyFeatureOperation, False))
            except Exception:
                continue
            solids = [b for b in th.bodies if b.isSolid]
            p = _inside_point(solids[0]) if solids else None
            if p is not None and tool.pointContainment(p) != F.PointContainment.PointInsidePointContainment:
                slabs = [tbm.copy(b) for b in solids]
                break
            th.deleteMe()
        if slabs is None:
            raise ValueError('Could not thicken the faces of "%s" by the clearance.' % tool.name)
        acc = tbm.copy(tool)
        for x in slabs:
            acc = _union(tbm, acc, x)
        tubes, n_crease = crease_tubes(tool, c_cm, planes)
        if tubes is not None:
            acc = _union(tbm, acc, tubes)
        if info is not None:
            info['grow'] = 'pieces: %d slabs, %d sharp edges (fixed, %.1f s)' % (
                len(slabs), n_crease, time.time() - t0)
        return acc
    finally:
        _timeline_cleanup(des, start)
        if prev is not None:
            prev.activate()


def grow(des, comp, tool, c_cm, vi_pos, vi_neg, to_local=None, info=None, near=None):
    """The tool grown by c, as a new solid body of `comp` (features stay in the
    timeline). vi_pos / vi_neg: the distance and its negative as ValueInputs
    (expressions keep it parametric). Tried in order, kept when it is a solid whose
    volume grew (bodies made from meshes sometimes have their faces turned in, so
    the 'outward' sign is checked, not assumed):
      1. Copy body + Offset Faces on all faces - exact, parametric, sharp edges
         extended; fails on many-patch NURBS bodies ('could not create a vertex');
      2. Offset (surface) of all faces + Stitch 0.01 mm - parametric, works on smooth
         bones (FibulaPlanner does this), fails where a sharp edge leaves gaps;
      3. grow_pieces() - exact Minkowski sum, any body, but a FIXED body (base
         feature): a later change of the parameter does not reach it.
    to_local: world -> comp matrix, for the fixed body of route 3."""
    fe = comp.features
    tl = des.timeline
    v0 = tool.volume
    errs = []
    start = tl.markerPosition
    try:
        cp = fe.copyPasteBodies.add(tool)
        tok = cp.bodies.item(0).entityToken
        for vi in (vi_pos, vi_neg):
            try:
                body = des.findEntityByToken(tok)[0]
                of = fe.offsetFacesFeatures.add(
                    fe.offsetFacesFeatures.createInput(list(body.faces), vi))
            except Exception as exc:
                errs.append('offset faces: %s' % short_error(str(exc)))
                continue
            body = des.findEntityByToken(tok)[0]
            if body.isSolid and body.volume > v0:
                if info is not None:
                    info['grow'] = 'offset faces'
                return body
            of.deleteMe()
    except Exception as exc:
        errs.append('copy: %s' % short_error(str(exc)))
    _timeline_cleanup(des, start)
    for vi in (vi_pos, vi_neg):
        start = tl.markerPosition
        try:
            fc = C.ObjectCollection.create()
            for f in tool.faces:
                fc.add(f)
            of = fe.offsetFeatures.add(fe.offsetFeatures.createInput(
                fc, vi, F.FeatureOperations.NewBodyFeatureOperation, False))
            col = C.ObjectCollection.create()
            for b in of.bodies:
                if not b.isSolid:
                    col.add(b)
            sf = fe.stitchFeatures.add(fe.stitchFeatures.createInput(
                col, C.ValueInput.createByString('0.01 mm'),
                F.FeatureOperations.NewBodyFeatureOperation))
            body = sf.bodies.item(0) if sf.bodies.count else None
            if body is not None and body.isSolid and body.volume > v0:
                if info is not None:
                    info['grow'] = 'offset + stitch'
                return body
            errs.append('offset + stitch: no larger solid')
        except Exception as exc:
            errs.append('offset + stitch: %s' % short_error(str(exc)))
        _timeline_cleanup(des, start)
    log('grow: parametric routes failed (%s); building it piece by piece' % '; '.join(errs))
    if near:
        # only the part of the tool around the targets: much faster on a long bone
        tbm = F.TemporaryBRepManager.get()
        box, planes = _aabb(near, c_cm + CROP_MARGIN_CM)
        crop = tbm.copy(tool)
        tbm.booleanOperation(crop, box, F.BooleanTypes.IntersectionBooleanType)
        if crop.volume < 1e-9:
            raise ValueError('The tool is not near the targets: nothing to cut.')
        temp = grow_temp(des, crop, c_cm, planes, info)
    else:
        temp = grow_pieces(des, tool, c_cm, info)
    if to_local is not None:
        F.TemporaryBRepManager.get().transform(temp, to_local)
    bf = fe.baseFeatures.add()
    bf.startEdit()
    comp.bRepBodies.add(temp, bf)
    bf.finishEdit()
    bf.timelineObject.name = '%s +%.3g mm (fixed)' % (tool.name, c_cm * CM)
    return bf.bodies.item(0)


def _activate_for(des, body):
    occ = body.assemblyContext
    if occ is not None:
        occ.activate()
    else:
        des.activateRootComponent()


def clearance_cut(app, tool, targets, pname, value_cm):
    des = design(app)
    if value_cm < 0:
        raise ValueError('The clearance cannot be negative.')
    groups = group_targets(tool, targets)
    ensure_param(des, pname, value_cm)
    how = []
    try:
        for comp, pairs in groups:
            _activate_for(des, pairs[0][0])
            fe = comp.features
            if value_cm > 0:
                info = {}
                grown = grow(des, comp, tool, value_cm, C.ValueInput.createByString(pname),
                             C.ValueInput.createByString('-' + pname),
                             _local_matrix(pairs[0][0]), info,
                             [F.TemporaryBRepManager.get().copy(t) for t, _n in pairs])
                how.append(info.get('grow', '?'))
            else:
                grown = fe.copyPasteBodies.add(tool).bodies.item(0)
            grown.name = '%s +%s' % (tool.name, pname)
            for i, (t, n) in enumerate(pairs):
                tc = C.ObjectCollection.create()
                tc.add(grown)
                ci = fe.combineFeatures.createInput(n, tc)
                ci.operation = F.FeatureOperations.CutFeatureOperation
                ci.isKeepToolBodies = i < len(pairs) - 1
                cf = fe.combineFeatures.add(ci)
                cf.timelineObject.name = 'Clearance cut %s' % n.name
    finally:
        des.activateRootComponent()
    return how


def min_gap_mm(app, a, b):
    try:
        return app.measureManager.measureMinimumDistance(a, b).value * CM
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# 2. undercut removal
# --------------------------------------------------------------------------- #

def _samples(ev, n=7):
    ok, t0, t1 = ev.getParameterExtents()
    pts = []
    if not ok:
        return pts
    for k in range(n):
        ok, p = ev.getPointAtParameter(t0 + (t1 - t0) * (k + 0.5) / n)
        if ok:
            pts.append(p)
    return pts


def _flush(tbm):
    """After a caught kernel failure Fusion keeps raising that error from
    TemporaryBRepManager.get() until some other call succeeds: make one on the
    instance we already hold (never call get() for this)."""
    try:
        tbm.createSphere(C.Point3D.create(0, 0, 0), 1.0)
    except Exception:
        pass


def _inside_point(cb):
    for fa in cb.faces:
        ok, n = fa.evaluator.getNormalAtPoint(fa.pointOnFace)
        if not ok:
            continue
        for dl in (1e-3, 1e-4, 1e-2, 1e-5):
            q = fa.pointOnFace.copy()
            v = n.copy()
            v.scaleBy(-dl)
            q.translateBy(v)
            if cb.pointContainment(q) == F.PointContainment.PointInsidePointContainment:
                return q
    return None


def _bb_overlap(a, b, pad=0.0):
    p, q = a.boundingBox, b.boundingBox
    return (p.minPoint.x - pad <= q.maxPoint.x and q.minPoint.x - pad <= p.maxPoint.x and
            p.minPoint.y - pad <= q.maxPoint.y and q.minPoint.y - pad <= p.maxPoint.y and
            p.minPoint.z - pad <= q.maxPoint.z and q.minPoint.z - pad <= p.maxPoint.z)


def _aabb(bodies, pad):
    """Box around the bodies' bounding boxes, grown by pad; and its six planes."""
    tbm = F.TemporaryBRepManager.get()
    lo = [min(getattr(b.boundingBox.minPoint, k) for b in bodies) - pad for k in 'xyz']
    hi = [max(getattr(b.boundingBox.maxPoint, k) for b in bodies) + pad for k in 'xyz']
    box = tbm.createBox(C.OrientedBoundingBox3D.create(
        C.Point3D.create(*[(lo[i] + hi[i]) / 2 for i in range(3)]),
        C.Vector3D.create(1, 0, 0), C.Vector3D.create(0, 1, 0),
        hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]))
    axes = [C.Vector3D.create(1, 0, 0), C.Vector3D.create(0, 1, 0), C.Vector3D.create(0, 0, 1)]
    planes = [(axes[i], v) for i in range(3) for v in (lo[i], hi[i])]
    return box, planes


def crop_tool(tool_w, targets_w, d, clr_cm):
    """The part of the tool that can matter: only tool points whose path along d
    passes within the clearance of a target. Box aligned with d: across, the
    targets' shadow + clearance + margin; along d, from behind the tool to past
    the targets. A long bone under a small guide shrinks to a few faces.
    Returns (crop, planes of the box's cutting faces) - edges on those planes are
    artefacts of the crop, far from the targets."""
    tbm = F.TemporaryBRepManager.get()
    a = C.Vector3D.create(1, 0, 0) if abs(d.x) < 0.9 else C.Vector3D.create(0, 1, 0)
    w = d.crossProduct(a)
    w.normalize()
    u = w.crossProduct(d)
    u.normalize()
    pts = []
    for t in targets_w:
        bb = t.boundingBox
        lo, hi = bb.minPoint, bb.maxPoint
        pts += [C.Point3D.create(x, y, z) for x in (lo.x, hi.x) for y in (lo.y, hi.y)
                for z in (lo.z, hi.z)]
    m = clr_cm + CROP_MARGIN_CM
    us = [_dot(p, u) for p in pts]
    ws = [_dot(p, w) for p in pts]
    lo_t, _hi_t = _extent(tool_w, d)
    s0 = lo_t - 1.0
    s1 = max(_dot(p, d) for p in pts) + m
    u0, u1, w0, w1 = min(us) - m, max(us) + m, min(ws) - m, max(ws) + m
    o = C.Point3D.create(0, 0, 0)
    ctr = _moved(_moved(_moved(o, d, (s0 + s1) / 2), u, (u0 + u1) / 2), w, (w0 + w1) / 2)
    box = tbm.createBox(C.OrientedBoundingBox3D.create(ctr, d, w, s1 - s0, w1 - w0, u1 - u0))
    crop = tbm.copy(tool_w)
    tbm.booleanOperation(crop, box, F.BooleanTypes.IntersectionBooleanType)
    if crop.volume < 1e-9:
        return None, None
    return crop, [(u, u0), (u, u1), (w, w0), (w, w1), (d, s1)]


def grow_temp(des, temp, c_cm, planes, info):
    """Temporary body grown by c (helpers deleted): Offset Faces when it works,
    else grow_pieces() without tubes on the crop's artificial edges (planes)."""
    root = des.rootComponent
    fe = root.features
    tl = des.timeline
    tbm = F.TemporaryBRepManager.get()
    prev = des.activeOccurrence
    des.activateRootComponent()
    start = tl.markerPosition
    try:
        hb = fe.baseFeatures.add()
        hb.startEdit()
        root.bRepBodies.add(temp, hb)
        hb.finishEdit()
        tok = hb.bodies.item(0).entityToken
        v0 = hb.bodies.item(0).volume
        for sign in (1.0, -1.0):
            body = des.findEntityByToken(tok)[0]
            try:
                of = fe.offsetFacesFeatures.add(fe.offsetFacesFeatures.createInput(
                    list(body.faces), C.ValueInput.createByReal(sign * c_cm)))
            except Exception:
                continue
            body = des.findEntityByToken(tok)[0]
            if body.isSolid and body.volume > v0:
                info['grow'] = 'offset faces'
                return tbm.copy(body)
            of.deleteMe()
        return grow_pieces(des, des.findEntityByToken(tok)[0], c_cm, info, planes)
    finally:
        _timeline_cleanup(des, start)
        if prev is not None:
            prev.activate()


def _overlap(tbm, a, b):
    try:
        x = tbm.copy(a)
        tbm.booleanOperation(x, b, F.BooleanTypes.IntersectionBooleanType)
        return x.volume, x
    except Exception:
        _flush(tbm)
        return 0.0, None


def verify_insertion(tool_w, targets_w, d, steps):
    """Move the tool along d (targets' frame) and intersect. Worst overlap per target."""
    tbm = F.TemporaryBRepManager.get()
    lo_t, _ = _extent(tool_w, d)
    hi = max(_extent(t, d)[1] for t in targets_w)
    span = max(hi - lo_t, 0.0) + 0.1
    ss = [0.0] + [span * (k / float(steps)) ** 2 for k in range(1, steps + 1)]
    worst = [(0.0, 0.0)] * len(targets_w)
    for s in ss:
        moved = tbm.copy(tool_w)
        m = C.Matrix3D.create()
        m.translation = _scaled(d, s)
        tbm.transform(moved, m)
        for i, t in enumerate(targets_w):
            if not _bb_overlap(t, moved):
                continue
            vol, _x = _overlap(tbm, t, moved)
            if vol > worst[i][0]:
                worst[i] = (vol, s)
    return worst, len(ss), span


class Cancelled(Exception):
    pass


# Retry offsets along d (fractions of the step) when the kernel fails on nearly
# coincident faces - e.g. re-running on a target already cut with the same tool.
# 0.02 * step stays far below the step/2 the guarantee already allows for.
NUDGES = (0.0, 0.004, -0.004, 0.02)


def _subtract_at(tbm, cut, grown, clip, d, s, step_cm):
    """cut - (grown moved s along d, clipped). Returns (new cut, 1 if it touched)."""
    last = None
    for k in NUDGES:
        c = tbm.copy(grown)
        m = C.Matrix3D.create()
        m.translation = _scaled(d, s + k * step_cm)
        tbm.transform(c, m)
        if not _bb_overlap(c, cut):
            return cut, 0
        try:
            tbm.booleanOperation(c, clip, F.BooleanTypes.IntersectionBooleanType)
            if c.volume < 1e-9:
                return cut, 0
            keep = tbm.copy(cut)
            if tbm.booleanOperation(keep, c, F.BooleanTypes.DifferenceBooleanType):
                return keep, 1
        except RuntimeError as e:
            last = e
        _flush(tbm)
    raise RuntimeError('the subtraction failed at %.2f mm along the arrow (%s)'
                       % (s * CM, str(last).split(' -')[0] if last else 'no result'))


def undercut_removal(app, tool, targets, d, clr_cm, step_cm, progress=None):
    """What has to go from each target so it slides onto the tool along d, keeping
    the clearance. Nothing changes in the design.

    In a target's frame the tool travels along d, from far away to where it sits:
    it occupies tool + s*d for every s >= 0. The tool - cropped to what can reach
    the targets, and grown by the clearance - is subtracted from a copy of each
    target at positions `step` apart along d, only over the stretch where it can
    touch that target. Between two positions a point of the path is at most
    step/2 from one of them, so every position of the tool keeps at least
    clearance - step/2 from what is left (exact booleans, no approximation
    beyond that); the cut face is rippled by up to step/2. (The exact sweep -
    silhouette walls + Boundary Fill - failed on real bone NURBS: tangent walls.)
    Returns ([{'cut', 'removed', 'positions', 'hits'} per target], info, crop)."""
    des = design(app)
    tbm = F.TemporaryBRepManager.get()
    t0 = time.time()
    if step_cm <= 0:
        raise ValueError('The step must be greater than 0.')
    tool_w = tbm.copy(tool)
    targets_w = [tbm.copy(t) for t in targets]
    crop, planes = crop_tool(tool_w, targets_w, d, clr_cm)
    if crop is None:
        raise ValueError('Moving along the arrow, the tool never comes near the targets: '
                         'nothing to remove. Check the direction.')
    c_eff = max(clr_cm, step_cm / 2.0)
    info = {'tool_faces': '%d -> %d after crop' % (tool_w.faces.count, crop.faces.count),
            'grown_mm': round(c_eff * CM, 3),
            'guaranteed_mm': round((c_eff - step_cm / 2.0) * CM, 3)}
    grown = grow_temp(des, crop, c_eff, planes, info)
    info['secs_grow'] = round(time.time() - t0, 1)
    g_lo, g_hi = _extent(grown, d)
    plan = []
    for t in targets_w:
        t_lo, t_hi = _extent(t, d)
        a, b = max(0.0, t_lo - g_hi), t_hi - g_lo
        if b < a:
            plan.append([])
            continue
        n = max(1, int(math.ceil((b - a) / step_cm)))
        plan.append([a + (b - a) * k / n for k in range(n + 1)])
    total = sum(len(x) for x in plan)
    done = 0
    results = []
    for i, t in enumerate(targets_w):
        clip, _pl = _aabb([t], 0.02)
        cut = tbm.copy(t)
        hits = 0
        for s in plan[i]:
            if progress is not None and progress(done, total):
                raise Cancelled()
            done += 1
            cut, hit = _subtract_at(tbm, cut, grown, clip, d, s, step_cm)
            hits += hit
        removed = tbm.copy(t)
        if hits:
            tbm.booleanOperation(removed, cut, F.BooleanTypes.DifferenceBooleanType)
        results.append({'cut': cut, 'removed': removed if hits else None,
                        'positions': len(plan[i]), 'hits': hits})
    info['secs'] = round(time.time() - t0, 1)
    return results, info, crop


def undercut_cut(app, tool, targets, d, clr_cm, step_cm, keep_removed, verify, steps,
                 progress=None):
    des = design(app)
    groups = group_targets(tool, targets)
    results, info, crop = undercut_removal(app, tool, targets, d, clr_cm, step_cm, progress)
    tbm = F.TemporaryBRepManager.get()
    index = {}
    for i, t in enumerate(targets):
        index[_native(t).entityToken] = i
    try:
        for comp, pairs in groups:
            _activate_for(des, pairs[0][0])
            fe = comp.features
            for t, n in pairs:
                r = results[index[n.entityToken]]
                if r['removed'] is None or r['removed'].volume < 1e-9:
                    continue
                loc = tbm.copy(r['removed'])
                tbm.transform(loc, _local_matrix(t))
                bf = fe.baseFeatures.add()
                bf.startEdit()
                comp.bRepBodies.add(loc, bf)
                bf.finishEdit()
                bf.timelineObject.name = 'Undercut of %s (%s)' % (n.name, tool.name)
                rb = bf.bodies.item(0)
                rb.name = 'Undercut of %s' % n.name
                tc = C.ObjectCollection.create()
                tc.add(rb)
                ci = fe.combineFeatures.createInput(n, tc)
                ci.operation = F.FeatureOperations.CutFeatureOperation
                ci.isKeepToolBodies = keep_removed
                cf = fe.combineFeatures.add(ci)
                cf.timelineObject.name = 'Undercut cut %s' % n.name
                if keep_removed:
                    rb.isLightBulbOn = False
    finally:
        des.activateRootComponent()
    res = {'info': info, 'names': [t.name for t in targets],
           'removed_mm3': [round(r['removed'].volume * 1000, 3) if r['removed'] else 0.0
                           for r in results],
           'positions': [r['positions'] for r in results]}
    if verify:
        worst, n, span = verify_insertion(crop, [tbm.copy(t) for t in targets], d, steps)
        res['verify'] = {'worst_mm3': [round(w[0] * 1000, 4) for w in worst],
                         'at_mm': [round(w[1] * CM, 2) for w in worst],
                         'positions': n, 'travel_mm': round(span * CM, 1)}
    res['gap_mm'] = [min_gap_mm(app, tool, t) for t in targets]
    return res


# --------------------------------------------------------------------------- #
# graphics
# --------------------------------------------------------------------------- #

def clear_graphics(app):
    st = state()
    if st.graphics is not None:
        try:
            st.graphics.deleteMe()
        except Exception:
            pass
        st.graphics = None
    try:
        app.activeViewport.refresh()
    except Exception:
        pass


def show_bodies(app, items):
    """items: [(temp body, (r, g, b, a))]."""
    clear_graphics(app)
    des = F.Design.cast(app.activeProduct)
    if des is None:
        return
    g = des.rootComponent.customGraphicsGroups.add()
    for body, col in items:
        if body is None:
            continue
        cg = g.addBRepBody(body)
        cg.color = C.CustomGraphicsSolidColorEffect.create(C.Color.create(*col))
    state().graphics = g
    app.activeViewport.refresh()


# --------------------------------------------------------------------------- #
# dialogs
# --------------------------------------------------------------------------- #

def _sel(inputs, cid):
    s = inputs.itemById(cid)
    return [s.selection(i).entity for i in range(s.selectionCount)] if s else []


def _one(inputs, cid):
    v = _sel(inputs, cid)
    return v[0] if v else None


def _add_bodies(inputs, with_dir):
    s = inputs.addSelectionInput('tool', 'Tool body', 'The body that is subtracted')
    s.addSelectionFilter('SolidBodies')
    s.setSelectionLimits(1, 1)
    s = inputs.addSelectionInput('targets', 'Targets', 'Bodies to cut')
    s.addSelectionFilter('SolidBodies')
    s.setSelectionLimits(1, 0)
    if with_dir:
        s = inputs.addSelectionInput('dirsel', 'Direction',
                                     'Line, edge or axis, or a plane (its normal)')
        for f in DIR_FILTERS:
            s.addSelectionFilter(f)
        s.setSelectionLimits(1, 1)
        s = inputs.addSelectionInput('sense', 'Towards (optional)',
                                     'A vertex or point: the arrow points to its side')
        for f in SENSE_FILTERS:
            s.addSelectionFilter(f)
        s.setSelectionLimits(0, 1)
        s.tooltip = ('Optional. Pick a vertex or point and the arrow turns to point towards '
                     'its side of the tool. Clicking the arrow still flips it.')


def on_created(app, cmd):
    o = load_settings()
    inputs = cmd.commandInputs
    cid = cmd.parentCommandDefinition.id
    clear_graphics(app)
    des = F.Design.cast(app.activeProduct)
    if cid == CMD_CLR:
        cmd.setDialogInitialSize(360, 260)
        cmd.okButtonText = 'Cut'
        _add_bodies(inputs, False)
        p = des.userParameters.itemByName(o['param']) if des else None
        val = p.value if p is not None else o['clr_mm'] * MM
        pn = inputs.addStringValueInput('param', 'Parameter', o['param'])
        pn.tooltip = ('User parameter that holds the clearance. Change it later in '
                      'Change Parameters and every cut made with it follows.')
        inputs.addValueInput('clr', 'Clearance', 'mm', C.ValueInput.createByReal(val))
        b = inputs.addBoolValueInput('preview', 'Preview', True, '', o['preview_clr'])
        b.tooltip = ('Show the cut live. Fast on simple bodies; on bones (built piece by '
                     'piece) each change takes about a minute.')
        inputs.addTextBoxCommandInput('info', '', 'The tool is copied, grown by the clearance '
                                      'on every face and subtracted. The tool itself stays.',
                                      3, True)
    else:
        cmd.setDialogInitialSize(380, 420)
        cmd.okButtonText = 'Remove undercut'
        _add_bodies(inputs, True)
        di = inputs.addDirectionCommandInput('arrow', 'Insertion')
        di.tooltip = 'The targets slide onto the tool this way. Click the arrow to flip it.'
        di.isVisible = False
        p = des.userParameters.itemByName(o['param']) if des else None
        val = p.value if p is not None else o['und_clr_mm'] * MM
        inputs.addValueInput('clr', 'Clearance', 'mm', C.ValueInput.createByReal(val))
        st = inputs.addValueInput('step', 'Step', 'mm',
                                  C.ValueInput.createByReal(o['step_mm'] * MM))
        st.tooltip = ('The tool is subtracted at positions this far apart along the arrow. '
                      'Guaranteed gap: clearance - step/2. Smaller: smoother cut, slower.')
        b = inputs.addBoolValueInput('preview', 'Show undercut', True, '', o['preview_und'])
        b.tooltip = ('Preview in red the material that blocks the insertion (coarse: twice '
                     'the step). Recomputed on every change: can take several seconds.')
        inputs.addBoolValueInput('verify', 'Verify insertion', True, '', o['verify'])
        inputs.addBoolValueInput('keep', 'Keep removed material (hidden)', True, '',
                                 o['keep_sweep'])
        inputs.addTextBoxCommandInput('info', '', 'Pick the tool, the targets and a direction.',
                                      6, True)


def point_of(ent):
    ot = ent.objectType
    if ot == F.BRepVertex.classType():
        return F.BRepVertex.cast(ent).geometry
    if ot == F.SketchPoint.classType():
        return F.SketchPoint.cast(ent).worldGeometry
    if ot == F.ConstructionPoint.classType():
        return F.ConstructionPoint.cast(ent).geometry
    raise ValueError('Pick a vertex or a point for "Towards".')


def _base_dir(inputs):
    """(direction before the arrow's flip, arrow origin). With a 'Towards' point the
    direction is turned to point to that point's side of the tool (or of the
    direction entity when no tool is picked yet)."""
    ent = _one(inputs, 'dirsel')
    if ent is None:
        return None, None
    d, o = direction_of(ent)
    tool = _one(inputs, 'tool')
    if tool is not None:
        o = _centre(tool)
    pt = _one(inputs, 'sense')
    if pt is not None and _dot(o.vectorTo(point_of(pt)), d) < 0:
        d.scaleBy(-1)
    return d, o


def _dir(inputs):
    d, _o = _base_dir(inputs)
    if d is not None and inputs.itemById('arrow').isDirectionFlipped:
        d.scaleBy(-1)
    return d


def _place_arrow(inputs):
    arrow = inputs.itemById('arrow')
    d, o = _base_dir(inputs)
    if d is None:
        arrow.isVisible = False
        return
    arrow.setManipulator(o, d)
    arrow.isVisible = True


def on_input_changed(app, cmd, changed_id):
    inputs = cmd.commandInputs
    if cmd.parentCommandDefinition.id != CMD_UND:
        return
    if changed_id in ('dirsel', 'tool', 'sense'):
        try:
            _place_arrow(inputs)
        except Exception as exc:
            inputs.itemById('info').formattedText = '<b>%s</b>' % _esc(exc)
    if changed_id in ('preview',) and not inputs.itemById('preview').value:
        clear_graphics(app)


def on_validate(cmd):
    inputs = cmd.commandInputs
    if _one(inputs, 'tool') is None or not _sel(inputs, 'targets'):
        return False
    if inputs.itemById('clr').value < 0:
        return False
    if cmd.parentCommandDefinition.id == CMD_UND:
        return _one(inputs, 'dirsel') is not None and inputs.itemById('step').value > 0
    return bool(re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', inputs.itemById('param').value))


def on_preview(app, cmd, args):
    inputs = cmd.commandInputs
    cid = cmd.parentCommandDefinition.id
    box = inputs.itemById('info')
    if cid == CMD_CLR:
        if not inputs.itemById('preview').value:
            return
        try:
            clearance_cut(app, _one(inputs, 'tool'), _sel(inputs, 'targets'),
                          inputs.itemById('param').value, inputs.itemById('clr').value)
            box.formattedText = 'Preview of the cut. OK keeps it.'
        except Exception as exc:
            box.formattedText = '<b>%s</b>' % _esc(_msg(exc))
        return
    if not inputs.itemById('preview').value:
        clear_graphics(app)
        box.formattedText = ('Arrow: the way the targets slide onto the tool. '
                             'Tick "Show undercut" to see what is removed.')
        return
    try:
        tool, targets = _one(inputs, 'tool'), _sel(inputs, 'targets')
        group_targets(tool, targets)
        results, info, _crop = undercut_removal(
            app, tool, targets, _dir(inputs), inputs.itemById('clr').value,
            2 * inputs.itemById('step').value)
        show_bodies(app, [(r['removed'], (230, 40, 40, 255)) for r in results])
        lines = ['<b>To remove</b> (red, coarse preview):']
        for t, r in zip(targets, results):
            v = r['removed'].volume if r['removed'] else 0.0
            lines.append('%s: %s' % (_esc(t.name), '%.2f mm³' % (v * 1000) if v > VOL_TOL
                                     else 'nothing'))
        lines.append('%.1f s.' % info['secs'])
        box.formattedText = '<br/>'.join(lines)
    except Exception as exc:
        log(traceback.format_exc())
        clear_graphics(app)
        box.formattedText = '<b>%s</b>' % _esc(_msg(exc))


def _msg(exc):
    return str(exc) if isinstance(exc, ValueError) else short_error(traceback.format_exc())


def format_undercut(res):
    lines = []
    v = res.get('verify')
    for i, name in enumerate(res['names']):
        s = '%s: removed %.2f mm³' % (name, res['removed_mm3'][i])
        g = res['gap_mm'][i]
        if g is not None:
            s += ', min gap %.3f mm' % g
        if v:
            w = v['worst_mm3'][i]
            s += ', insertion %s' % ('OK' if w <= VOL_TOL * 1000 else
                                     'INTERFERES %.4f mm³ at %.2f mm' % (w, v['at_mm'][i]))
        lines.append(s)
    if v:
        lines.append('Checked %d positions over %.1f mm of travel.' % (v['positions'],
                                                                     v['travel_mm']))
    inf = res['info']
    lines.append('Tool grown %.3f mm (%s); every position of the insertion keeps at least '
                 '%.3f mm. Tool %s. %.1f s.' % (inf['grown_mm'], inf.get('grow', '?'),
                                               inf['guaranteed_mm'], inf['tool_faces'],
                                               inf['secs']))
    return '\n'.join(lines)


def on_execute(app, ui, cmd):
    inputs = cmd.commandInputs
    cid = cmd.parentCommandDefinition.id
    clear_graphics(app)
    tool, targets = _one(inputs, 'tool'), _sel(inputs, 'targets')
    clr = inputs.itemById('clr').value
    try:
        if cid == CMD_CLR:
            pname = inputs.itemById('param').value
            save_settings({'param': pname, 'clr_mm': clr * CM,
                           'preview_clr': inputs.itemById('preview').value})
            how = clearance_cut(app, tool, targets, pname, clr)
            gaps = [(t.name, min_gap_mm(app, tool, t)) for t in targets]
            text = 'Clearance %.3f mm (parameter "%s").\n' % (clr * CM, pname) + '\n'.join(
                '%s: min gap to tool %s' % (n, '%.3f mm' % g if g is not None else '?')
                for n, g in gaps)
            if any('fixed' in h for h in how):
                text += ('\n\nOffset Faces cannot grow "%s", so its grown copy was built piece '
                         'by piece and is FIXED at %.3f mm: changing "%s" will not update this '
                         'cut - undo and run again instead.' % (tool.name, clr * CM, pname))
                ui.messageBox(text, NAME_CLR)
            log(text)
            state().last = text
            return
        keep = inputs.itemById('keep').value
        verify = inputs.itemById('verify').value
        step = inputs.itemById('step').value
        save_settings({'und_clr_mm': clr * CM, 'keep_sweep': keep, 'verify': verify,
                       'preview_und': inputs.itemById('preview').value, 'step_mm': step * CM})
        pd = ui.createProgressDialog()
        pd.isCancelButtonShown = True
        pd.show(NAME_UND, 'Subtracting the tool along the arrow: %v of %m', 0, 1, 0)

        def progress(done, total):
            pd.maximumValue = max(total, 1)
            pd.progressValue = done
            adsk.doEvents()
            return pd.wasCancelled
        try:
            res = undercut_cut(app, tool, targets, _dir(inputs), clr, step, keep, verify,
                               load_settings()['steps'], progress)
        except Cancelled:
            pd.hide()
            ui.messageBox('Cancelled: nothing was changed.', NAME_UND)
            return
        finally:
            pd.hide()
        text = format_undercut(res)
        state().last = res
        log(text)
        ui.messageBox(text, NAME_UND)
    except ValueError as exc:
        ui.messageBox(str(exc), NAME_CLR if cid == CMD_CLR else NAME_UND)
    except Exception:
        tb = traceback.format_exc()
        log(tb)
        ui.messageBox('Failed: %s\n\nFull traceback in\n%s' % (short_error(tb), LOG_PATH),
                      NAME_CLR if cid == CMD_CLR else NAME_UND)


def on_destroy(app, cmd):
    clear_graphics(app)


# --------------------------------------------------------------------------- #
# installation
# --------------------------------------------------------------------------- #

COMMANDS = [
    (CMD_CLR, NAME_CLR, 'Subtract a tool body grown by a clearance (a user parameter) '
     'from target bodies. Parametric: change the parameter and the cuts follow.', RES_CLR),
    (CMD_UND, NAME_UND, 'Cut from the targets everything that would stop them sliding onto '
     'the tool along a direction (arrow), with a clearance, and verify the insertion.', RES_UND),
]
PSI_ENTRIES = [(CMD_CLR, 'implant'), (CMD_UND, 'implant')]


def _install_native(app, ui, created_handler_factory):
    names = []
    for cid, name, tip, res in COMMANDS:
        old = ui.commandDefinitions.itemById(cid)
        if old:
            old.deleteMe()
        cd = ui.commandDefinitions.addButtonDefinition(
            cid, name, tip, res if os.path.isdir(res) else '')
        cd.commandCreated.add(created_handler_factory())
        names.append(cid)
    return ', '.join(names)


def _uninstall_native(ui):
    for cid, _n, _t, _r in COMMANDS:
        cd = ui.commandDefinitions.itemById(cid)
        if cd:
            cd.deleteMe()


def install(*args):
    res = _install_native(*args)
    import psi_tab
    ui = args[1]
    for cid, group in PSI_ENTRIES:
        psi_tab.place(ui, ui.commandDefinitions.itemById(cid), group)
    return res


def uninstall(ui):
    import psi_tab
    for cid, _g in PSI_ENTRIES:
        psi_tab.unplace(ui, cid)
    _uninstall_native(ui)


# --------------------------------------------------------------------------- #
# dev bridge
# --------------------------------------------------------------------------- #

def _bodies(app):
    d = F.Design.cast(app.activeProduct)
    out = list(d.rootComponent.bRepBodies)
    for occ in d.rootComponent.allOccurrences:
        out += list(occ.bRepBodies)
    return out


def _named(app, name):
    for b in _bodies(app):
        if b.name == name:
            return b
    raise ValueError('no body %r' % name)


def dev_ping(app, job):
    return {'version': VERSION, 'document': app.activeDocument.name}


def dev_exec(app, job):
    out = {}
    exec(job['code'], {'adsk': adsk, 'app': app, 'out': out, 'core': sys.modules[__name__]})
    return out


def dev_clearance(app, job):
    tool = _named(app, job['tool'])
    targets = [_named(app, n) for n in job['targets']]
    how = clearance_cut(app, tool, targets, job.get('param', 'clearance'), job['clr_mm'] * MM)
    return {'how': how, 'gaps_mm': [min_gap_mm(app, tool, t) for t in targets],
            'vols_mm3': [t.volume * 1000 for t in targets]}


def dev_undercut(app, job):
    tool = _named(app, job['tool'])
    targets = [_named(app, n) for n in job['targets']]
    d = _unit(_vec(job['dir']))
    step = job.get('step_mm', 0.2) * MM
    if job.get('analyse_only'):
        results, info, _crop = undercut_removal(app, tool, targets, d, job['clr_mm'] * MM, step)
        return {'info': info, 'removed_mm3': [r['removed'].volume * 1000 if r['removed'] else 0
                                              for r in results],
                'positions': [r['positions'] for r in results],
                'hits': [r['hits'] for r in results]}
    return undercut_cut(app, tool, targets, d, job['clr_mm'] * MM, step, job.get('keep', False),
                        job.get('verify', True), job.get('steps', 12))


def dev_reinstall(app, job):
    shell = sys.modules.get('ClearanceCut') or next(
        (m for k, m in sys.modules.items() if k.endswith('ClearanceCut')
         and hasattr(m, '_created_factory')), None)
    if shell is None:
        return {'error': 'shell module not found'}
    ui = app.userInterface
    uninstall(ui)
    return {'buttons': install(app, ui, shell._created_factory)}


DEV_COMMANDS = {'ping': dev_ping, 'exec': dev_exec, 'clearance': dev_clearance,
                'undercut': dev_undercut, 'reinstall': dev_reinstall}
