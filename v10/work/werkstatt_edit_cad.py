"""The faces, edges and corners of one component for the 3D editor (werkstatt_edit.py).

Runs in the CAD environment like feature_cad.py: stdin {"component": {features, tip, frame}} -> stdout the topology.
Everything is measured on the solid exactly as the next appended feature sees it (feature_cad.build, not cleaned),
so a selector made from it ({"near": a point on that edge or face}) picks the same edge or face again.

Local coordinates (l*) are the component's own mm, the ones features use; world coordinates (w*) are the assembly's,
the ones the 3D view draws."""
import json
import math
import sys

import numpy as np
import cadquery as cq

import feature_cad as K

TOL = 0.02          # chord tolerance of an edge's polyline (mm)


def snap(n):
    """a unit vector; within 1e-7 of a component axis it is that axis exactly (the kernel compares normals tightly)"""
    n = np.asarray(n, dtype=float)
    n = n / (np.linalg.norm(n) or 1.0)
    for i in range(3):
        if abs(abs(n[i]) - 1) < 1e-7:
            out = np.zeros(3)
            out[i] = 1.0 if n[i] > 0 else -1.0
            return out
    return n


def axis_name(n):
    for i, a in enumerate('XYZ'):
        if abs(abs(n[i]) - 1) < 1e-12:
            return ('+' if n[i] > 0 else '-') + a
    return None


def r3(p):
    return [round(float(v), 4) for v in p]


def r12(p):
    """a normal to 12 places: the kernel takes a planar face only within 1e-9 of its normal"""
    return [round(float(v), 12) for v in p]


def edge_points(e):
    """ordered points along one edge (its own parametrisation)"""
    kind = e.geomType()
    if kind == 'LINE':
        return [e.positionAt(0).toTuple(), e.positionAt(1).toTuple()]
    length = e.Length()
    if kind == 'CIRCLE':
        r = e.radius()
        step = 2 * math.acos(max(-1.0, 1 - TOL / max(r, TOL)))
        n = math.ceil((length / r) / max(step, 1e-3))
    else:
        n = length / 0.5
    n = int(min(180, max(8, n)))
    return [e.positionAt(i / n).toTuple() for i in range(n + 1)]


def wire_points(wire):
    """a closed wire as one ordered ring of points (the last point not repeated)"""
    from OCP.BRepTools import BRepTools_WireExplorer
    segs = []
    ex = BRepTools_WireExplorer(wire.wrapped)
    while ex.More():
        segs.append([np.asarray(p) for p in edge_points(cq.Edge(ex.Current()))])
        ex.Next()
    if not segs:
        return []
    if len(segs) == 1:
        s = segs[0]
        return [list(p) for p in (s[:-1] if np.linalg.norm(s[0] - s[-1]) < 1e-6 else s)]
    d = lambda a, b: float(np.linalg.norm(a - b))
    first, second = segs[0], segs[1]
    if min(d(first[0], second[0]), d(first[0], second[-1])) < min(d(first[-1], second[0]), d(first[-1], second[-1])):
        first.reverse()
    ring = list(first)
    for s in segs[1:]:
        if d(ring[-1], s[-1]) < d(ring[-1], s[0]):
            s = s[::-1]
        ring.extend(s[1:])
    if d(ring[0], ring[-1]) < 1e-6:
        ring.pop()
    return [list(p) for p in ring]


def topology(component):
    solid, _ = K.build(component['features'][:component['tip']])
    if solid is None:
        raise ValueError('This component has no solid yet.')
    M = np.asarray(component['frame'], dtype=float)
    R, t = M[:3, :3], M[:3, 3]
    world = lambda p: r3(R @ np.asarray(p, dtype=float) + t)
    wdir = lambda v: r3(R @ np.asarray(v, dtype=float))

    edges = solid.Edges()
    verts = solid.Vertices()
    eix = {e: i for i, e in enumerate(edges)}
    vix = {v: i for i, v in enumerate(verts)}

    out_faces = []
    edge_faces = [[] for _ in edges]
    for fi, f in enumerate(solid.Faces()):
        kind = f.geomType()
        centre = f.Center()
        rec = dict(kind=kind, area=round(f.Area(), 3), lc=r3(centre.toTuple()))
        try:
            n = snap(f.normalAt(centre).toTuple())
        except Exception:
            n = None
        mine = []
        for e in f.Edges():
            i = eix.get(e)
            if i is not None and i not in mine:
                mine.append(i)
                edge_faces[i].append(fi)
        rec['edges'] = mine
        v, tri = f.tessellate(0.15, 0.4)
        pts = [p.toTuple() for p in v]
        if tri:
            big = max(tri, key=lambda k: np.linalg.norm(np.cross(np.subtract(pts[k[1]], pts[k[0]]), np.subtract(pts[k[2]], pts[k[0]]))))
            inner = np.mean([pts[k] for k in big], axis=0)
        else:
            inner = np.asarray(centre.toTuple())
        rec['lp'] = r3(inner)
        rec['tw'] = [c for p in pts for c in world(p)]
        rec['ti'] = [k for tr in tri for k in tr]
        if kind == 'PLANE' and n is not None:
            rec['ln'] = r12(n)
            rec['wn'] = wdir(n)
            name = axis_name(n)
            if name:
                rec['axis'] = name
            outer = wire_points(f.outerWire())
            inners = [wire_points(w) for w in f.innerWires()]
            rec['outline'] = dict(outer=[r3(p) for p in outer], inner=[[r3(p) for p in ring] for ring in inners])
            x, y = K.in_plane_axes(n)
            uv = [(float(np.dot(p, x)), float(np.dot(p, y))) for p in outer] or [(0.0, 0.0)]
            rec['size'] = [round(max(u for u, _ in uv) - min(u for u, _ in uv), 2), round(max(v for _, v in uv) - min(v for _, v in uv), 2)]
        elif kind == 'CYLINDER':
            try:
                g = f._geomAdaptor().Cylinder()
                rec['r'] = round(g.Radius(), 4)
                a = g.Axis()
                rec['laxis'] = r3((a.Direction().X(), a.Direction().Y(), a.Direction().Z()))
            except Exception:
                pass
            if n is not None:
                rec['ln'] = r3(n)
        elif n is not None:
            rec['ln'] = r3(n)
        out_faces.append(rec)

    out_edges = []
    for i, e in enumerate(edges):
        kind = e.geomType()
        poly = edge_points(e)
        rec = dict(kind=kind, len=round(e.Length(), 3), la=r3(poly[0]), lb=r3(poly[-1]), lm=r3(e.positionAt(0.5).toTuple()),
                   faces=edge_faces[i], verts=sorted({vix[v] for v in e.Vertices() if v in vix}),
                   w=[c for p in poly for c in world(p)])
        if kind == 'LINE':
            rec['ldir'] = r3(snap(np.subtract(poly[-1], poly[0])))
        if kind == 'CIRCLE':
            rec['r'] = round(e.radius(), 4)
            try:
                rec['lcentre'] = r3(e.arcCenter().toTuple())
            except Exception:
                pass
            rec['closed'] = bool(np.linalg.norm(np.subtract(poly[0], poly[-1])) < 1e-6)
        out_edges.append(rec)

    out_verts = [dict(lp=r3(v.toTuple()), w=world(v.toTuple())) for v in verts]
    b = solid.BoundingBox()
    return dict(faces=out_faces, edges=out_edges, verts=out_verts, frame=[[round(float(v), 9) for v in row] for row in M.tolist()],
                lbox=dict(min=r3((b.xmin, b.ymin, b.zmin)), max=r3((b.xmax, b.ymax, b.zmax))),
                volume=round(solid.Volume(), 3))


if __name__ == '__main__':
    try:
        job = json.load(sys.stdin)
        json.dump(topology(job['component']), sys.stdout, allow_nan=False, separators=(',', ':'))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
