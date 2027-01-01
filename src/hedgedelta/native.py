"""delta's Rust core (updater/rust/delta_core), loaded with ctypes. Nothing else is needed to call it.

Each function here uses the Rust library when it is built and falls back to its numpy twin when it is not, so delta
works the same on a computer without Rust; only slower. Build it once with:
    cargo build --release --manifest-path updater/rust/delta_core/Cargo.toml
(delta-admin native does the same.)
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "rust" / "delta_core"
NAME = {"win32": "delta_core.dll", "darwin": "libdelta_core.dylib"}.get(sys.platform, "libdelta_core.so")
VERSION = 2
_lib = None
_tried = False


def library() -> ctypes.CDLL | None:
    global _lib, _tried
    if _tried:
        return _lib
    _tried = True
    if os.environ.get("DELTA_NO_NATIVE"):
        return None
    f = HERE / "target" / "release" / NAME
    if not f.exists():
        return None
    try:
        lib = ctypes.CDLL(str(f))
        lib.delta_core_version.restype = ctypes.c_uint32
        if lib.delta_core_version() != VERSION:
            return None
        P = ctypes.POINTER(ctypes.c_double)
        lib.kalman_slope.argtypes = [P, ctypes.c_size_t, ctypes.c_size_t, P]
        lib.kalman_slope.restype = None
        L = ctypes.POINTER(ctypes.c_int64)
        s = ctypes.c_size_t
        lib.lab_trade.argtypes = [P, P, s, s, L, s, s, s, L, ctypes.c_double, P, P, P]
        lib.lab_trade.restype = ctypes.c_int64
        _lib = lib
    except OSError:
        _lib = None
    return _lib


def on() -> bool:
    return library() is not None


def kalman_slope(x):
    """The Rust Kalman trend of each column, or None when the library is not built (the caller then uses numpy)."""
    import numpy as np

    lib = library()
    if lib is None:
        return None
    a = np.ascontiguousarray(x, dtype=np.float64)
    n, m = a.shape
    out = np.empty(m, dtype=np.float64)
    P = ctypes.POINTER(ctypes.c_double)
    lib.kalman_slope(a.ctypes.data_as(P), n, m, out.ctypes.data_as(P))
    return out


def lab_trade(close, opened, ask, picks, cost: float):
    """The Lab's trading engine in Rust: (value, turned, paid, stuck) as engine.trade gives them, or None without the library."""
    import numpy as np

    lib = library()
    if lib is None:
        return None
    c = np.ascontiguousarray(close, dtype=np.float64)
    o = np.ascontiguousarray(opened, dtype=np.float64)
    pk = np.ascontiguousarray(picks, dtype=np.int64)
    ak = np.ascontiguousarray(ask, dtype=np.int64)
    d, s = c.shape
    many, a, places = pk.shape
    value = np.ones((many, d - int(ak[0])), dtype=np.float64)  # the decision day itself: every portfolio starts at 1
    turned, paid = np.empty(many), np.empty(many)
    P, L = ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_int64)
    stuck = lib.lab_trade(c.ctypes.data_as(P), o.ctypes.data_as(P), d, s, pk.ctypes.data_as(L), many, a, places, ak.ctypes.data_as(L),
                          float(cost), value.ctypes.data_as(P), turned.ctypes.data_as(P), paid.ctypes.data_as(P))
    return value, turned, paid, int(stuck)


def build(told=print) -> bool:
    """Builds the Rust core with cargo. True when it built."""
    import shutil
    import subprocess

    global _tried
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / ("cargo.exe" if sys.platform == "win32" else "cargo"))
    if not Path(cargo).exists() and not shutil.which("cargo"):
        told("Rust is not installed. Get it from https://rustup.rs, then try again. delta works without it, only slower.")
        return False
    told("Building delta's Rust core (a minute the first time)...")
    r = subprocess.run([cargo, "build", "--release", "--manifest-path", str(HERE / "Cargo.toml")], capture_output=True, text=True)
    if r.returncode:
        told(r.stderr[-1500:])
        return False
    _tried = False
    ok = on()
    told("Built: " + str(HERE / "target" / "release" / NAME) if ok else "Built, but it would not load.")
    return ok
