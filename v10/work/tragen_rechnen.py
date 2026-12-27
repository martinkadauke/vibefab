"""vibeFab: does this one part hold? Linear elasticity on the exact solid (werkstatt_tragen.py says what pulls where, and what comes out of it means).

Runs in the CAD environment like feature_cad.py: stdin -> stdout, JSON.
  in   component {features, tip}, fest [face numbers], last [face numbers], kraft [N, in the part's own axes], E, nu, schicht [direction the layers are stacked in, or null], radius (mm)
       flaechen: [{i, lc, area}] of the faces named, as the 3D editor listed them (werkstatt_edit_cad.py): the same solid is built here, and a face that is not where it was is an error, not a guess
  out  biegt (mm), spitze {vm, ort}, zug {s, ort} (what pulls the layers apart), knoten, sekunden, netz {p, t, s}: the outside with its stress, for the picture

Ten-node tetrahedra (gmsh), solved with an algebraic multigrid that knows how a body moves as a whole (pyamg). A stress at one point of a sharp corner grows with every finer mesh and means nothing; what breaks a part is the stress over
a small piece of it (theory of critical distances). So every value is the mean over a ball of radius mm, and that hardly depends on the mesh."""
import os
for _n in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):          # (many threads on small matrices only wait for each other: twenty seconds instead of two)
    os.environ.setdefault(_n, '2')
import json
import sys
import tempfile
import time
from pathlib import Path

import gmsh
import numpy as np
import pyamg
from scipy.sparse.linalg import cg
from scipy.spatial import cKDTree
from skfem import Basis, ElementTetP2, ElementVector, FacetBasis, LinearForm, MeshTet
from skfem.helpers import sym_grad
from skfem.models.elasticity import linear_elasticity, linear_stress

import feature_cad as K

ZIEL, HOECHSTENS = 26000, 70000          # (tetrahedra)


def vernetze(solid, groesse, faces):
    """-> (points, tetrahedra, {face number: its triangles}, groesse)"""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / 'teil.brep'
        solid.exportBrep(str(f))
        gmsh.initialize([], readConfigFiles=False)
        try:
            o = gmsh.option.setNumber
            o('General.Terminal', 0)
            o('General.NumThreads', 4)
            o('Geometry.OCCFixDegenerated', 1)
            o('Mesh.MeshSizeMax', groesse)
            o('Mesh.MeshSizeMin', groesse * .18)
            o('Mesh.MeshSizeFromCurvature', 10)
            o('Mesh.Algorithm3D', 10)
            o('Mesh.Optimize', 1)
            gmsh.model.add('teil')
            gmsh.model.occ.importShapes(str(f))
            gmsh.model.occ.synchronize()
            if len(gmsh.model.getEntities(3)) != 1:
                raise ValueError('Das Teil ist kein einzelner geschlossener Körper')
            flaechen = [(t, np.array(gmsh.model.occ.getCenterOfMass(2, t)), gmsh.model.occ.getMass(2, t)) for _, t in gmsh.model.getEntities(2)]
            wo = {}
            for i in faces:
                c, a = np.array(solid.Faces()[i].Center().toTuple()), solid.Faces()[i].Area()
                t, d = min(((t, np.linalg.norm(m - c) + abs(b - a) / max(a, 1e-9) ** .5) for t, m, b in flaechen), key=lambda x: x[1])
                if d > .05 + .01 * a ** .5:
                    raise ValueError('Eine Fläche ist im Netz nicht wiederzufinden')
                wo[i] = t
            gmsh.model.mesh.generate(3)
            tags, xyz, _ = gmsh.model.mesh.getNodes()
            _, tet = gmsh.model.mesh.getElementsByType(4)
            if not len(tet):
                raise ValueError('Diese Form lässt sich nicht vernetzen')
            nr = np.zeros(int(max(tags)) + 1, int)
            nr[np.asarray(tags, int)] = np.arange(len(tags))
            punkte, zellen = np.asarray(xyz).reshape(-1, 3), nr[np.asarray(tet, int)].reshape(-1, 4)
            dreiecke = {}
            for i, t in wo.items():
                _, k = gmsh.model.mesh.getElementsByType(2, t)
                dreiecke[i] = nr[np.asarray(k, int)].reshape(-1, 3)
        finally:
            gmsh.finalize()
    benutzt, neu = np.unique(zellen, return_inverse=True)
    um = np.full(len(punkte), -1)
    um[benutzt] = np.arange(len(benutzt))
    return punkte[benutzt], neu.reshape(-1, 4), {i: um[d] for i, d in dreiecke.items()}


def rechne(q):
    t0 = time.time()
    solid, _ = K.build(q['component']['features'][:q['component']['tip']])
    if solid is None:
        raise ValueError('Das Teil hat keine Form')
    alle = solid.Faces()
    for f in q['flaechen']:
        c = np.array(alle[f['i']].Center().toTuple()) if f['i'] < len(alle) else np.full(3, 1e9)
        if np.linalg.norm(c - np.array(f['lc'])) > .05 or abs(alle[f['i']].Area() - f['area']) > .02 * f['area'] + .01:
            raise ValueError('Die Flächen passen nicht mehr zur Form')
    V, A = solid.Volume(), solid.Area()
    dick = 2 * V / A          # (the middle thickness: a thin wall wants no element much larger than itself)
    groesse = min(max((V / (.12 * ZIEL)) ** (1 / 3), dick * .5), dick * 2.2)
    for _ in range(4):
        p, t, d = vernetze(solid, groesse, q['fest'] + q['last'])
        if len(t) <= HOECHSTENS:
            break
        groesse *= (len(t) / HOECHSTENS) ** (1 / 3) * 1.25
    else:
        raise ValueError('Die Form ist zu fein gegliedert zum Rechnen')
    zeit = dict(netz=time.time() - t0)
    m = MeshTet(p.T.copy(), t.T.copy())
    if (np.linalg.det(np.stack([m.p[:, m.t[i]] - m.p[:, m.t[0]] for i in (1, 2, 3)], 1).transpose(2, 0, 1)) < 0).any():
        m = m.oriented()
    kanten = {tuple(sorted(x)): i for i, x in enumerate(m.facets.T.tolist())}

    def raender(nummern):
        return np.array(sorted({kanten[tuple(sorted(x))] for i in nummern for x in d[i].tolist() if tuple(sorted(x)) in kanten}), int)
    fest, last = raender(q['fest']), raender(q['last'])
    if not len(fest) or not len(last):
        raise ValueError('Halt oder Last sitzt auf keiner Fläche des Netzes')
    e = ElementVector(ElementTetP2())
    b = Basis(m, e, intorder=2)
    lam, mu = q['E'] * q['nu'] / ((1 + q['nu']) * (1 - 2 * q['nu'])), q['E'] / (2 * (1 + q['nu']))
    Kq = linear_elasticity(lam, mu).assemble(b).tocsr()
    fl = FacetBasis(m, e, facets=last, intorder=2)
    kraft = np.array(q['kraft'], float)
    druck = kraft / fl.dx.sum()
    rhs = LinearForm(lambda v, w: np.einsum('i,i...->...', druck, v)).assemble(fl)
    zu = b.get_dofs(facets=fest).flatten()
    frei = np.setdiff1d(np.arange(b.N), zu)
    Kf = Kq[frei][:, frei].tocsr()
    # how a body moves as a whole, three ways and three turns: what the multigrid has to know
    x, komp = b.doflocs, b.split_indices()
    art = np.zeros(b.N, int)
    for i, k in enumerate(komp):
        art[k] = i
    x0 = x - x.mean(1, keepdims=True)
    B = np.zeros((b.N, 6))
    for i in range(3):
        B[art == i, i] = 1
    for j, (a, c) in enumerate(((0, 1), (1, 2), (2, 0))):
        B[art == a, 3 + j] = -x0[c][art == a]
        B[art == c, 3 + j] = x0[a][art == c]
    zeit['matrix'] = time.time() - t0
    ml = pyamg.smoothed_aggregation_solver(Kf.tobsr((3, 3)), B=B[frei], strength=('symmetric', {'theta': .02}), smooth='jacobi', max_coarse=400)          # (three numbers a node, always together)
    zeit['gitter'] = time.time() - t0
    u = np.zeros(b.N)
    schritte = [0]
    u[frei], info = cg(Kf, rhs[frei], rtol=1e-7, maxiter=900, M=ml.aspreconditioner(cycle='V'), callback=lambda _: schritte.__setitem__(0, schritte[0] + 1))
    if info or not np.isfinite(u).all():
        raise ValueError('Die Rechnung geht nicht auf (%d Schritte). Hält das Teil an den genannten Flächen überhaupt fest?' % schritte[0])
    zeit['geloest'] = time.time() - t0
    reaktion = (Kq @ u - rhs)[zu]
    summe = np.array([reaktion[art[zu] == i].sum() for i in range(3)])
    if np.linalg.norm(summe + kraft) > .02 * np.linalg.norm(kraft):
        raise ValueError('Die Kräfte gehen nicht auf')
    sig = linear_stress(lam, mu)(sym_grad(b.interpolate(u)))          # (3, 3, tetrahedron, point)
    vol = b.dx.sum(1)
    s = (np.asarray(sig) * b.dx).sum(-1) / vol          # (the mean over each tetrahedron)
    s = np.stack([s[0, 0], s[1, 1], s[2, 2], s[0, 1], s[1, 2], s[0, 2]], 1)
    mitte = m.p[:, m.t].mean(1).T
    baum = cKDTree(mitte)
    # only where something could be the worst is the ball worth its time
    vm0 = von_mises(s)
    r = q['radius']
    kandidat = np.argsort(-vm0)[:min(len(vm0), 6000)]
    glatt = s.copy()
    for i, nb in zip(kandidat, baum.query_ball_point(mitte[kandidat], r)):
        w = vol[nb]
        glatt[i] = (s[nb] * w[:, None]).sum(0) / w.sum()
    vm = von_mises(glatt)
    vm[np.setdiff1d(np.arange(len(vm)), kandidat)] = 0
    i = int(np.argmax(vm))
    aus = dict(biegt=float(np.linalg.norm(np.stack([u[k] for k in komp]), axis=0).max()), spitze=dict(vm=float(vm[i]), ort=[round(float(v), 2) for v in mitte[i]]), zug=None)
    if q.get('schicht'):
        n = np.array(q['schicht'], float)
        n /= np.linalg.norm(n)
        T = np.stack([np.stack([glatt[:, 0], glatt[:, 3], glatt[:, 5]], 1), np.stack([glatt[:, 3], glatt[:, 1], glatt[:, 4]], 1), np.stack([glatt[:, 5], glatt[:, 4], glatt[:, 2]], 1)], 1) @ n
        sn = T @ n
        tau = np.sqrt(np.maximum((T ** 2).sum(1) - sn ** 2, 0))
        z = np.sqrt(np.maximum(sn, 0) ** 2 + 2.5 * tau ** 2)
        z[np.setdiff1d(np.arange(len(z)), kandidat)] = 0
        j = int(np.argmax(z))
        aus['zug'] = dict(s=float(z[j]), ort=[round(float(v), 2) for v in mitte[j]])
    # the outside, with the stress at its corners
    ecken, gew = np.zeros(m.p.shape[1]), np.zeros(m.p.shape[1])
    voll = von_mises(s)
    for k in m.t:
        ecken += np.bincount(k, voll * vol, len(ecken))
        gew += np.bincount(k, vol, len(gew))
    ecken /= gew
    aussen = m.boundary_facets()
    tri = m.facets[:, aussen].T.copy()
    eigen = m.t[:, m.f2t[0, aussen]].T
    pq = m.p.T
    n = np.cross(pq[tri[:, 1]] - pq[tri[:, 0]], pq[tri[:, 2]] - pq[tri[:, 0]])
    innen = np.einsum('ij,ij->i', n, pq[eigen].mean(1) - pq[tri].mean(1)) > 0
    tri[innen] = tri[innen][:, [0, 2, 1]]
    kn, tri = np.unique(tri, return_inverse=True)
    verschoben = np.stack([u[b.nodal_dofs[i]] for i in range(3)], 1)
    aus['netz'] = dict(p=pq[kn].round(3).ravel().tolist(), t=tri.reshape(-1, 3).ravel().tolist(), s=ecken[kn].round(4).tolist(), u=verschoben[kn].round(5).ravel().tolist())
    aus.update(knoten=int(b.N), zellen=int(m.t.shape[1]), schritte=schritte[0], sekunden=round(time.time() - t0, 1), zeit={k: round(v, 1) for k, v in zeit.items()}, volumen=V, oberflaeche=A)
    return aus


def von_mises(s):
    a, b, c, d, e, f = s.T
    return np.sqrt(np.maximum(.5 * ((a - b) ** 2 + (b - c) ** 2 + (c - a) ** 2) + 3 * (d * d + e * e + f * f), 0))


if __name__ == '__main__':
    try:
        json.dump(rechne(json.load(sys.stdin)), sys.stdout, allow_nan=False, separators=(',', ':'))
    except Exception as exc:
        print('%s: %s' % (type(exc).__name__, str(exc)[:300]), file=sys.stderr)
        sys.exit(1)
