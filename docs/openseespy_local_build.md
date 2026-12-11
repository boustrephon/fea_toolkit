---
title: "Custom OpenSeesPy local build — swap recipe"
description: "How to build a local OpenSeesPy wheel and swap it into the import chain on macOS arm64."
status: "draft"
tags: [openseespy, build, macos, fea-toolkit]
category: [opensees]
---
# Custom OpenSeesPy build — swap recipe (macOS arm64)

## 1. Why this document exists

The shipped `openseespymac` wheel (OpenSeesPy 3.8.0.0, Darwin/arm64) has a
couple of gaps that a local rebuild can fix:

- **2D `SFI_MVLEM` is broken** — the parser accepts the MVLEM-style keywords
  (`-matConcrete/-matSteel/-matShear`) but the constructor still performs
  nD-material lookups, aborting with `Null ND material pointer passed`
  for every tag combination. The `MVLEM_3D`/`SFI_MVLEM_3D`/2D `MVLEM`
  elements work fine, so this specific mismatch is likely a stale-source
  artifact that a fresh build from `github.com/OpenSees/OpenSees` fixes.
- **PSUMAT is NOT fixable by rebuilding** — the stub is in the upstream
  OpenSees source itself (`PSUMAT - NOT DEFINED IN THIS VERSION, SOURCE CODE
  RESTRICTED`). Rebuilding the wheel does not unlock it.
- Anything else that needs a newer/different OpenSees snapshot than the
  wheel was built from.

The goal of this guide is to document how to produce a real, self-contained
OpenSeesPy build on macOS arm64 and **swap it into the import chain** so
`import openseespy.opensees as ops` picks it up.

## 2. Current import chain (Darwin/arm64)

```
openseespy.opensees/__init__.py
    -> sys.platform 'darwin'  and  platform.machine() 'arm64'
    -> from openseespymac.opensees import *
    -> loads openseespymac/opensees.so            (installed wheel, 29,508,704 B)
```

`openseespy/opensees/__init__.py` is the gate keeper. The local build outputs
(`openseespy/opensees/opensees.so` + `OpenSeesPy.dylib`) sit in the same
site-packages but are **never imported** — they are unmanaged artifacts of a
manual build that nobody hooked up.

## 3. Two swap strategies

> **Notation used below:** `$SITE_PACKAGES` is the active virtualenv's
> site-packages directory (typically
> `$VIRTUAL_ENV/lib/python3.12/site-packages`); `$CONAN_HOME` is the conan
> cache root used by the build (the shipped wheel's rpath references a
> Conan-cache path — an observation only, not proof the wheel was built
> with conan).  Adjust both to your own machine.

### 3.1 Strategy A — redirect the dispatch (cleanest, no wheel surgery)

Patch `openseespy/opensees/__init__.py` to prefer the local build over the
platform wheel, so both the wheel and the local build coexist. macOS arm64:

```python
# In site-packages/openseespy/opensees/__init__.py, darwin branch:
elif sys.platform.startswith('darwin'):
    if _arch != 'arm64':
        raise RuntimeError(...)
    # Local custom build first: opensees/opensees.so defines all the
    # ops.* names. Importing the local .so directly (rather than going
    # through this __init__ again) avoids recursion.
    from os.path import dirname, join, isfile
    _local_so = join(dirname(__file__), "opensees.so")
    if isfile(_local_so):
        from openseespy.opensees.opensees import *
    else:
        # Wheel fallback ONLY when no local build is present.  If a local
        # .so exists but fails to import, the error propagates (the wheel
        # is not silently substituted) so a broken local build is obvious.
        from openseespymac.opensees import *
```

> Note: `openseespy/opensees/opensees.so` is the *compiled module*; the
> wheel's platform module is `openseespymac.opensees`. The line
> `from openseespy.opensees.opensees import *` imports the local compiled
> module and skips this `__init__.py` (the import machinery treats
> `openseespy.opensees.opensees` as a submodule, not a re-entry).
> If the local `.so` is absent, fall back to the wheel.

This keeps the wheel intact for rollback (just revert the patch). The local
build must be installed *next to* the wheel, i.e. its `.so` + bundled
`.dylibs` must be findable from `openseespy/opensees/`.

### 3.2 Strategy B — replace the wheel binary (surgical)

1. Back up the wheel:
   ```bash
   cd $SITE_PACKAGES
   mv openseespymac/opensees.so openseespymac/opensees.so.wheel-backup
   ```
2. Copy the local build into the platform package:
   ```bash
   cp openseespy/opensees/opensees.so      openseespymac/opensees.so
   cp openseespy/opensees/OpenSeesPy.dylib openseespymac/OpenSeesPy.dylib
   # plus any dylibs it needs (see `otool -L`), typically the local .dylibs:
   cp -R openseespy/.dylibs openseespymac/.dylibs
   ```
3. Fix rpath so `@rpath/OpenSeesPy.dylib` resolves, or make the local build
   self-contained (`@loader_path/...` paths are relative to the `.so` location,
   which is why the local `openseespy/.dylibs` layout works).
4. Smoke-test with `examples/verify_openseespy.py`.

> Generally prefer **Strategy A** — it is non-destructive, keeps the wheel,
> and makes rollback trivial.

## 4. Building a real local OpenSeesPy wheel

The cleanest path is to build from the OpenSeesPy source that fetches and
compiles the upstream OpenSees:

```bash
git clone --recursive https://github.com/OpenSees/OpenSees
#  └─ includes the mvlem/FSAM element + material sources (open-source)
#  (Do NOT set GIT_SSL_NO_VERIFY=true — if your clone fails TLS
#   verification, fix your local CA trust configuration instead of
#   disabling certificate checks.)

cd OpenSees
# follow the OpenSeesPy build instructions for your platform.
# On macOS arm64 you typically need a conan toolchain.  The shipped wheel's
# rpath references a Conan-cache path, but that is an observation only — not
# proof the wheel was built with conan.  Verify the actual embedded path
# yourself with the documented inspection command (`otool -L` on the .so /
# OpenSeesPy.dylib).
```

The Kolozvari **MVLEM/SFI-MVLEM/FSAM** sources live in the official OpenSees
repo under `SRC/element/` / `SRC/material/nD/` and are open-source, so a
rebuild picks up the correct 2D parser. **PSUMAT** is the only excluded
material — its `PlaneStressUserMaterial` source is deliberately empty.

### 4.1 Verified CMake build recipe (macOS arm64, 2026-12-10)

The route below was verified end-to-end on an M2 MacBook Air and is simpler
than the conan route in §4: it builds the `OpenSeesPy` module directly from the
`zhuminjie/OpenSeesPy` source tree (a fork of OpenSees that adds the Python
bindings), with a plain CMake configure — no conan toolchain required.

**Toolchain** (all native, no interpreter): Apple Clang 21 for C/C++ (from the
Xcode Command Line Tools) and Homebrew GNU Fortran for MUMPS.

```bash
# 0. Source in a NON-iCloud location (see gotcha 1 below)
git clone https://github.com/zhuminjie/OpenSeesPy.git ~/Projects/OpenSeesPy-src

# 1. Eigen symlink (once; the build looks for <Eigen/Eigen>, Homebrew ships <eigen3/Eigen>)
ln -sf /opt/homebrew/include/eigen3/Eigen /opt/homebrew/include/Eigen

# 2. Configure
cd ~/Projects/OpenSeesPy-src && mkdir -p build && cd build
cmake .. \
  -DPython_EXECUTABLE=/path/to/venv/bin/python \
  -DMUMPS_DIR=/path/to/mumps/build \
  -DCMAKE_BUILD_TYPE=Release

# 3. Build the module target (~30–50 min)
make OpenSeesPy -j8
```

Then install via **Strategy B** (§3.2): the artifact is `build/OpenSeesPy.dylib`,
and the active binary to replace is `openseespymac/opensees.so`:

```bash
VENV=/path/to/venv
cp -p $VENV/lib/python3.12/site-packages/openseespymac/opensees.so /tmp/opensees.so.bak
cp -p build/OpenSeesPy.dylib $VENV/lib/python3.12/site-packages/openseespymac/opensees.so
```

**Gotchas (each cost real time):**

1. **iCloud eviction** — build from a location *outside* `~/Documents`.  With
   "Desktop & Documents in iCloud" enabled, macOS evicts file *contents* to the
   cloud (the files keep their names/sizes but carry the `compressed,dataless`
   flag).  A `-j8` build then fails with `fatal error: cannot open file
   '...cpp': Operation timed out` on the evicted sources.  `~/Projects` is not
   iCloud-managed.  (Probe: `ls -lO <file>` — a clean file has no `dataless`
   in the flags column.)
2. **Capital `-DPython_EXECUTABLE`** — the `CMakeLists.txt` uses
   `find_package(Python)`, which ignores the lowercase `PYTHON_EXECUTABLE`.
   Point it at the venv Python so the link uses Homebrew `libpython3.12`
   (not a conda Python).  Confirm with
   `grep -E 'Python_LIBRARIES|Python_INCLUDE' build/CMakeCache.txt`.
3. **The artifact name** — the module is `build/OpenSeesPy.dylib`, installed as
   `openseespymac/opensees.so` (that is what `import openseespy.opensees`
   loads on arm64).  Verify the link is clean before installing:
   `otool -L build/OpenSeesPy.dylib` (no `libtcl`, no `not found` entries).

### 4.2 Why the raw-cmake build is *not* self-contained

The §4.1 recipe produces a module that imports and runs **on the build
machine** but is **not portable**.  `otool -L build/OpenSeesPy.dylib` shows
absolute paths into Homebrew plus a stray conda Python:

```
@rpath/OpenSeesPy.dylib
/opt/homebrew/opt/python@3.12/Frameworks/Python.framework/Versions/3.12/Python
@rpath/libpython3.10.dylib            # resolves to ~/miniforge3/lib
/opt/homebrew/opt/hdf5/lib/libhdf5.320.dylib
```

Three causes — none of them fixed by choosing a different OpenSeesPy source
version:

1. **HDF5 is a hard requirement since 3.8.**  `CMakeLists.txt` carries
   `find_package(HDF5 REQUIRED)` (the new HDF5 output database).  A raw
   configure links whatever HDF5 CMake finds on the host — here Homebrew's
   `libhdf5.320.dylib`.  (The 3.7.x trees pulled in Homebrew `libaec` /
   `libgfortran` the same way, so "going back" does not help.)

2. **`find_package(Python)` mixes interpreters.**  We configured with
   `-DPython_EXECUTABLE=<venv>/bin/python` (3.12), but because
   `Python_LIBRARIES` was not pre-defined, the CMakeLists falls through to
   `find_package(Python COMPONENTS Interpreter Development)`.  On a machine
   that also has a miniforge/conda Python, that resolves the *interpreter* to
   the venv 3.12 but the *development library* to the conda 3.10 — so both are
   linked and the binary gains `@rpath/libpython3.10.dylib`.  Evidence in
   `build/CMakeCache.txt`: `_Python3_INCLUDE_DIR=…/miniforge3/include/python3.10`
   alongside `_Python_INCLUDE_DIR=…/python@3.12/…`.

3. **Self-containment is a packaging step, not a compile step.**  The shipped
   wheels are self-contained because the platform packages (`openseespy-mac`
   et al.) build with **conan** (pinned deps) and bundle the `.dylibs`, then
   rewrite rpaths.  A plain `cmake` + `make` never does that bundling.

**Bottom line:** no newer repository version yields a self-contained binary
from raw `cmake`/`make`; self-containment comes from the conan + bundling
flow.  For use on *this* machine the §4.1 recipe is fine (all deps resolve
locally).  To distribute, replicate the conan/bundling flow — or accept the
platform wheel.

Item 2 is the one genuinely fixable rough edge: the CMakeLists could pin
`Python3_*` to `Python_EXECUTABLE` (or warn when interpreter and dev library
disagree).  The official conan flow pre-defines `Python_LIBRARIES` — see the
`if (NOT DEFINED Python_LIBRARIES)` guard at `CMakeLists.txt:395` — which is
exactly what bypasses this footgun, but the raw-cmake path is left exposed.
That is a candidate for a small upstream PR, independent of the Joint3D fix
(now OpenSees/OpenSees PR #1882).

## 5. Verifying the swap worked

```python
import openseespy.opensees as ops
print(ops.__file__)          # must point at the build you expect
# confirm SFI_MVLEM_3D constructs (fast):
ops.wipe(); ops.model('basic','-ndm',3,'-ndf',6)
# ... create FSAM + Steel02 + ConcreteCM, then:
ops.element('SFI_MVLEM_3D', 1, 1,2,3,4, 2, '-thick', 0.3, 0.3,
            '-width', 2.0, 2.0, '-mat', 5, 6, '-CoR', 0.4)   # -> ok
```

Run `import openseespy.opensees as ops` in the same venv the toolkit uses and
check the module file; if it points at `openseespymac` you are still on the
wheel — remove the dispatch override or check `PYTHONPATH`.

## 6. Reverting

- **Strategy A**: revert the `openseespy/opensees/__init__.py` patch.
- **Strategy B**: `mv openseespymac/opensees.so.wheel-backup openseespymac/opensees.so`.

Both are safe because the wheel's own `opensees.so` is never re-downloaded
unless you reinstall `openseespy`, `openseespymac`, or the `openseespy-mac`
specifically.
