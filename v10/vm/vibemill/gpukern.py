# -*- coding: utf-8 -*-
"""GPU compute kernels for CAM (CuPy), with an exact CPU fallback. Work that runs better on the GPU goes there, work that runs better on the CPU stays there.

Self-contained (numpy only, cupy if present): it is copied into job packages (compute server `cam-cuda`) or added via sys.path. Computes in float64 using only subtraction and maximum/minimum, so results are bit-identical to numpy (measured on a relief: deviation 0, G-code byte-identical). No float32, no sums on the GPU.

Measured (drop cutter, 2001 × 1456 height field, T3 footprint 3149 cells, every 2nd row):
  i5-14500 1 core 4.9 s · GTX 1060 0.14 s · RTX 4070 Laptop 0.07 s

Switch: VIBEMILL_GPU=0 (or "nein") always uses the CPU. Otherwise the GPU is used if cupy and a card are present.
"""
import os
import sys

import numpy as np

_STAND = {"gpu": None, "grund": ""}


def _dll_pfade():
    """Windows: CUDA-DLLs aus den nvidia-*-Wheels (nvrtc, runtime) suchbar machen, ohne PATH zu verbiegen."""
    if os.name != "nt":
        return
    import importlib.util
    for name in ("nvidia.cuda_nvrtc", "nvidia.cuda_runtime"):
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError):
            spec = None
        for wurzel in (spec.submodule_search_locations or []) if spec else []:
            b = os.path.join(wurzel, "bin")
            if os.path.isdir(b):
                os.add_dll_directory(b)
                os.environ["PATH"] = b + os.pathsep + os.environ.get("PATH", "")


def gpu():
    """The cupy module if the GPU is usable, otherwise None. Checked once (including one compiled kernel)."""
    if _STAND["gpu"] is not None:
        return _STAND["gpu"] or None
    if str(os.environ.get("VIBEMILL_GPU", "")).lower() in ("0", "nein", "aus", "false"):
        _STAND.update(gpu=False, grund="VIBEMILL_GPU=0")
        return None
    try:
        _dll_pfade()
        import cupy as cp
        if cp.cuda.runtime.getDeviceCount() < 1:
            raise RuntimeError("keine CUDA-Karte")
        k = cp.RawKernel(r'extern "C" __global__ void t(double* x){x[threadIdx.x]+=1.0;}', "t")
        a = cp.zeros(4, dtype=cp.float64)
        k((1,), (4,), (a,))
        if float(a.sum()) != 4.0:
            raise RuntimeError("Probe-Kernel rechnet falsch")
        p = cp.cuda.runtime.getDeviceProperties(0)
        name = p["name"].decode() if isinstance(p["name"], bytes) else p["name"]
        _STAND.update(gpu=cp, grund=name)
        return cp
    except Exception as ex:  # noqa: BLE001 - jede Störung heißt: CPU
        _STAND.update(gpu=False, grund="%s: %s" % (type(ex).__name__, str(ex)[:160]))
        return None


def wo():
    """For logs: "GPU <name>" or "CPU (<reason>)"."""
    cp = gpu()
    return ("GPU " + _STAND["grund"]) if cp else ("CPU (%s)" % _STAND["grund"])


# ------------------------------------------------------------------ Drop-Cutter
def drop_zeile_cpu(H, j, tab):
    """CL tip for all i of row j: max over the cutter footprint of (H[i+di, j+dj] − f). Identical to the drop_zeile reference in the CAM finishing module (reference for the GPU)."""
    di, dj, f, n = tab
    nx, ny = H.shape
    cl = np.full(nx, -np.inf)
    for djv in np.unique(dj):
        jj = j + djv
        if jj < 0 or jj >= ny:
            continue
        row = H[:, jj]
        if not np.isfinite(row).any():
            continue
        sel = dj == djv
        dis, fs = di[sel], f[sel]
        pad = np.full(nx + 2 * n, -np.inf)
        pad[n:n + nx] = row
        idx = np.arange(nx)[None, :] + (dis[:, None] + n)
        cand = pad[idx] - fs[:, None]
        cl = np.maximum(cl, cand.max(0))
    return cl


_KERN_DROP = r"""
extern "C" __global__ void drop_zeilen(const double* A, const double* B, const int nx, const int ny,
        const int* js, const int nj, const int* di, const int* dj, const double* f, const int nf, double* out) {
    // out[r * nx + i] = max_k (M[i+di_k, js[r]+dj_k] - f_k),  M = A (oder min(A, B), wenn B != 0); außerhalb -inf.
    // Nur Subtraktion und Maximum in double: bit-gleich mit numpy.
    long long idx = (long long)blockDim.x * blockIdx.x + threadIdx.x;
    if (idx >= (long long)nx * nj) return;
    int r = idx / nx, i = idx % nx, j = js[r];
    double m = -__longlong_as_double(0x7ff0000000000000LL);
    for (int k = 0; k < nf; k++) {
        int x = i + di[k], y = j + dj[k];
        if (x < 0 || x >= nx || y < 0 || y >= ny) continue;
        long long p = (long long)x * ny + y;
        double v = A[p];
        if (B) { double w = B[p]; v = w < v ? w : v; }
        v = v - f[k];
        m = v > m ? v : m;
    }
    out[idx] = m;
}
"""
_kern = {}


def _kernel(cp):
    if "drop" not in _kern:
        _kern["drop"] = cp.RawKernel(_KERN_DROP, "drop_zeilen")
    return _kern["drop"]


class Feld:
    """One field (e.g. height field H or material MAT0) for many drop-cutter calls: uploaded to the card once, then only computed per row. `min_mit(E)` computes M = min(field, E) without forming the minimum beforehand; after each change to E, push the changed columns with `e_aktualisieren(E, j0, j1)`.
    Without a GPU: the same results via drop_zeile_cpu (numpy)."""

    def __init__(self, A, gpu_ok=True):
        self.A = A
        self.E = None
        self.cp = gpu() if gpu_ok else None
        self._tabs = {}
        if self.cp:
            cp = self.cp
            self.gA = cp.asarray(np.ascontiguousarray(A, dtype=np.float64))
            self.gE = None

    def min_mit(self, E):
        self.E = E
        if self.cp:
            self.gE = self.cp.asarray(np.ascontiguousarray(E, dtype=np.float64))
        return self

    def e_aktualisieren(self, E, j0, j1):
        """E changed in columns j0 … j1−1 (huelle_zeile)."""
        self.E = E
        if self.cp and self.gE is not None:
            j0, j1 = max(int(j0), 0), min(int(j1), E.shape[1])
            if j1 > j0:
                self.gE[:, j0:j1] = self.cp.asarray(E[:, j0:j1])

    def _tab(self, tab):
        k = id(tab)
        if k not in self._tabs:
            cp = self.cp
            di, dj, f, n = tab
            self._tabs[k] = (tab, cp.asarray(np.asarray(di, dtype=np.int32)), cp.asarray(np.asarray(dj, dtype=np.int32)),
                             cp.asarray(np.asarray(f, dtype=np.float64)), int(len(di)))
        return self._tabs[k][1:]

    def zeilen(self, js, tab):
        """CL for several rows: array of shape (nx, len(js))."""
        js = [int(j) for j in js]
        if not self.cp:
            M = self.A if self.E is None else np.minimum(self.A, self.E)
            return np.stack([drop_zeile_cpu(M, j, tab) for j in js], 1) if js else np.empty((self.A.shape[0], 0))
        cp = self.cp
        nx, ny = self.A.shape
        di, dj, f, nf = self._tab(tab)
        gjs = cp.asarray(np.asarray(js, dtype=np.int32))
        out = cp.empty(len(js) * nx, dtype=cp.float64)
        b = self.gE if self.gE is not None else np.uint64(0)
        anzahl = nx * len(js)
        _kernel(cp)(((anzahl + 255) // 256,), (256,),
                    (self.gA, b, np.int32(nx), np.int32(ny), gjs, np.int32(len(js)), di, dj, f, np.int32(nf), out))
        return out.reshape(len(js), nx).get().T

    def zeile(self, j, tab):
        return self.zeilen([j], tab)[:, 0]

    def bereich(self, j, tab, ia, ib):
        return self.zeile(j, tab)[ia:ib + 1]


def selbsttest():
    """Small GPU-versus-CPU comparison on random data; True if bit-identical (or no GPU)."""
    rng = np.random.default_rng(0)
    H = rng.normal(size=(120, 90))
    H[:10] = -np.inf
    E = np.where(rng.random((120, 90)) < 0.5, np.inf, rng.normal(size=(120, 90)))
    di, dj = np.meshgrid(np.arange(-4, 5), np.arange(-4, 5), indexing="ij")
    d = np.hypot(di, dj)
    ok = d <= 4
    tab = (di[ok], dj[ok], (d[ok] * 0.1) ** 2, 4)
    ref = np.stack([drop_zeile_cpu(np.minimum(H, E), j, tab) for j in range(0, 90, 3)], 1)
    g = Feld(H).min_mit(E).zeilen(range(0, 90, 3), tab)
    return bool(np.array_equal(ref, g)), wo()


if __name__ == "__main__":
    print(selbsttest())
    sys.exit(0)
