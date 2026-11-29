---
title: "Licence and Disclaimer"
description: "Licensing terms for fea_toolkit (GPL-3.0-or-later), the absence of any warranty, how the toolkit is distributed (source, by git clone, not PyPI), and the third-party dependency licences — including the OpenSees core and OpenSeesPy commercial-redistribution clauses."
status: "complete"
tags: [licence, gpl, warranty, disclaimer, distribution, opensees, openseespy, legal]
category: [about]
related: [openseespy_local_build.md, rhino_export.md, workflow.md]
---
# Licence and Disclaimer

> **No warranty.** `fea_toolkit` is distributed in the hope that it will be
> useful, but **without any warranty, express or implied**, including without
> limitation the implied warranties of merchantability, fitness for a
> particular purpose and non-infringement. The entire risk as to the quality
> and performance of the software is with you.
>
> **Engineering judgement is required.** The toolkit performs finite-element
> analysis and design checks. Every result must be independently verified by a
> suitably qualified engineer before it is relied upon for design,
> construction or assessment. Nothing produced by this software is a
> substitute for engineering judgement or for the applicable design code.

## 1. Licence

`fea_toolkit` is free software, licensed under the **GNU General Public
License, version 3 or later** (SPDX: `GPL-3.0-or-later`).

The full licence text ships with the source as
[`LICENSE`](https://github.com/boustrephon/fea_toolkit/blob/main/LICENSE),
and is also available from the
[GNU project](https://www.gnu.org/licenses/gpl-3.0.html).

**You may** use, study, modify and redistribute the toolkit — including
commercially — provided you honour the licence.

**Distributing the toolkit (or a modified version) obliges you to:**

1. keep the copyright notice and the licence text intact;
2. mark modified versions as changed;
3. make the **corresponding source** of the whole work available under the
   GPL-3.0-or-later — a closed-source derivative may not be distributed;
4. state the absence of warranty (GPL-3.0 §15).

Running the toolkit internally carries **no** distribution obligation:
research, teaching and internal use inside an organisation are unrestricted.
GPL-3.0 does not extend to network use — delivering an analysis *service* over
the network does not by itself trigger the source-availability duty (that
would require AGPL, which this project does not use).

## 2. Distribution

`fea_toolkit` is currently distributed **as source, by git clone only**:

```bash
git clone https://github.com/boustrephon/fea_toolkit.git
cd fea_toolkit
pip install -e ".[report]"       # add [mesh-remesh] for Gmsh remeshing
```

It is **not published on PyPI**, so `pip install fea_toolkit` will not find it
and there is no released wheel to install. Because distribution is
source-only, GPL-3.0 obligations arise only when *you* redistribute the source
or a modified copy — and the git history is the record of provenance.

## 3. Third-party dependencies

`fea_toolkit` depends on the following packages. None of them are vendored or
re-bundled by this project; they are installed from their own distributions
under their own terms.

| Package | Required? | Licence |
|---|---|---|
| `openseespy` (with the platform binary `openseespylinux` / `openseespywin` / `openseespymac`) | yes | OpenSeesPy licence — see below |
| OpenSees (core, embedded in `openseespy`) | yes | UC Regents (non-commercial / internal use) — see below |
| `numpy` | yes | BSD-3-Clause |
| `matplotlib` | yes | Matplotlib licence (PSF-based, BSD-compatible) |
| `pyvista` | yes | MIT |
| VTK (pulled in by PyVista) | yes | BSD-3-Clause |
| `gmsh` — `[mesh-remesh]` extra | optional | **GPL-2.0-or-later** |
| `pandas` — `[report]` extra | optional | BSD-3-Clause |
| `imageio` — animated GIF export | optional | BSD-2-Clause |
| `h5py` — HDF5 stage/result files | optional | BSD-3-Clause |
| `opstool` | not required | **GPL-3.0** |
| `opsvis` | not required | **GPL-3.0-or-later** |

`opstool` and `opsvis` are **not** dependencies of this project: the NPZ
results schema is merely *aligned* with opstool's ODB dimension naming, and the
`docs/references/` example scripts are annotated OpenSees examples included for
reference. Install them yourself only if you use those third-party tools
directly.

Rhino 8 and its SDKs (`Rhino`, `RhinoCommon`, `rhinoscriptsyntax`,
`scriptcontext`) are proprietary software from McNeel, supplied by the host
application and **not** distributed here. The `fea_toolkit.rhino` subpackage
runs inside that host; GPL-3.0 applies to the subpackage's source, while the
host remains governed by McNeel's own terms.

## 4. OpenSees and OpenSeesPy: commercial redistribution requires licences

`fea_toolkit` builds and drives OpenSees models, but it does **not** bundle or
redistribute OpenSees (the finite-element framework) or OpenSeesPy (the Python
binding). Both carry their own licences, which are more restrictive than
GPL-3.0 in one important respect.

### 4.1 OpenSees (core)

OpenSees's copyright notice (reproduced verbatim in
[`OpenSees-COPYRIGHT.txt`](https://github.com/boustrephon/fea_toolkit/blob/main/OpenSees-COPYRIGHT.txt))
grants:

- use, reproduction, modification and distribution to educational, research and
  non-profit entities for **non-commercial purposes only**; and
- use, reproduction and modification by other entities for **internal purposes
  only**.

Incorporation of OpenSees into a product for **commercial distribution**
requires a licence from the University of California Office of Technology
Licensing (2150 Shattuck Avenue #510, Berkeley, CA 94720-1620, (510) 643-7201).

### 4.2 OpenSeesPy

OpenSeesPy carries its own licence. Verbatim from the `openseespy`
distribution:

> OpenSeesPy is free for research, education, and internal use. Commercial
> redistribution of OpenSeesPy, such as, but not limited to, an application or
> cloud-based service that uses `import openseespy`, requires a license similar
> to that required for commercial redistribution of OpenSees.exe. Contact
> Dr. Minjie Zhu (zhum@oregonstate.edu) for commercial licensing details.

In practical terms:

- **Internal use is free**, within the entity-specific scope the OpenSees
  core notice grants (§4.1).  Using `fea_toolkit` (and therefore OpenSeesPy
  and the OpenSees core it embeds) inside your organisation for analysis
  requires no OpenSees licence — for educational, research and non-profit
  entities that internal use must be **non-commercial**, while other entities
  are granted **internal** use.
- **Redistribution is not.** Shipping an application, or operating a
  cloud-based service, that imports `openseespy` requires a commercial licence
  from Oregon State University — and a commercial distribution that embeds the
  OpenSees core also requires a licence from the UC Office of Technology
  Licensing. These obligations are **independent of** and **additional to**
  `fea_toolkit`'s own GPL-3.0 terms — choosing a permissive licence for this
  project would not remove them.

- **Invoking a separately-installed OpenSees is a different case.**  Nothing
  above restricts an application that contains **no OpenSees code** and drives
  an `OpenSees` interpreter the *user* installed and licensed: the clauses bite
  on shipping the software, not on calling it.  That is the basis of the
  future packaged-GUI option in [`docs/gui_roadmap.md`](gui_roadmap.md) §5 and
  P22 of [`docs/_pending_work.md`](_pending_work.md) — a bundle that ships no
  OpenSees binary or module and shells out to whatever OpenSees the user has.
  Whatever build the user installs carries its own terms.

If you intend to distribute a product or run a service built on this toolkit,
confirm your OpenSees and OpenSeesPy licensing position with Oregon State
University and the UC Office of Technology Licensing before release.

### 4.3 Packaging into an executable (Nuitka) changes this

The "shell out" case above holds only while the bundle ships **no OpenSees
code**. A Nuitka "standalone" build does the opposite: it compiles `fea_toolkit`
and **embeds** `openseespy` — the OpenSees core library plus its bundled
BLAS/LAPACK and GCC runtime libraries — into the executable and its `.dist`
directory. That bundle is a redistribution of OpenSees/OpenSeesPy, so:

- the OpenSees copyright notice must be reproduced verbatim
  ([`OpenSees-COPYRIGHT.txt`](https://github.com/boustrephon/fea_toolkit/blob/main/OpenSees-COPYRIGHT.txt))
  and the OpenSeesPy notice included;
- publishing the bundle — including as a GitHub Release asset — is **commercial
  redistribution** and requires a licence from Oregon State University (and, for
  the OpenSees core, the UC Office of Technology Licensing) *before* release;
- building and running it inside GitHub Actions alone is internal use, but any
  stored or published artifact must be treated as a distribution.

The bundled components and their licences are recorded in
[`THIRD-PARTY-NOTICES.md`](https://github.com/boustrephon/fea_toolkit/blob/main/THIRD-PARTY-NOTICES.md);
the `--license` flag on the command-line entry points prints the same short-form
notice. Build tooling lives in
[`scripts/build_nuitka.sh`](https://github.com/boustrephon/fea_toolkit/blob/main/scripts/build_nuitka.sh)
(the `--with-opensees` mode is gated behind `OPENSEES_COMMERCIAL_LICENCE=1`) and
[`.github/workflows/release.yml`](https://github.com/boustrephon/fea_toolkit/blob/main/.github/workflows/release.yml),
which builds the "separate" (no OpenSeesPy) executable on tag push.

## 5. Third-party software, data and trademarks

### 5.1 SAP2000 and CSi

**SAP2000®, ETABS®, SAFE® and CSi® are registered trademarks of Computers and
Structures, Inc. (CSI).** `fea_toolkit` is an **independent interoperability tool**: it is
not affiliated with, authorised by, sponsored by, or endorsed by CSI. The
SAP2000 name is used only to identify the `.s2k` text file format that this
project reads — a nominative use. No CSI logo or other CSI branding is used or
redistributed by this project.

The toolkit **reads** `.s2k` text files that you export from SAP2000. It does
not decompile, modify, redistribute or embed SAP2000, and it does not
circumvent any technical protection measure. Your own SAP2000 licence terms
govern your use of SAP2000 and of its output.

CSI's software and its **documentation** are copyrighted, and CSI states that
reproduction of its documentation without written authorisation is prohibited.
This project therefore **cites or links to** CSI material instead of copying
it, and contributors must not paste CSI manual text, tables or figures into
this repository.

### 5.2 Imported data

Data read from third-party files is converted **as-is**:

- tables and records that the importer does not recognise may be **silently
  skipped** (an unrecognised area load type, for example);
- units default silently (to `mm`) when the `PROGRAM CONTROL` table is absent
  or unrecognised.

The converted model must therefore be cross-checked against the source model —
mass, reactions, load totals and section properties — before its results are
relied upon. See the warranty notice at the top of this page.

### 5.3 Your data stays local

Parsing, analysis and export run entirely on your machine. `fea_toolkit` makes
**no network calls and transmits no telemetry**, so model data never leaves the
machine it is processed on.

You are responsible for having the right to process the files you supply
(client confidentiality, NDAs, export control). Do not commit client or
proprietary model data to this repository — `local/` and `data/` are excluded
from version control for exactly that reason.

## 6. Support and verification

The toolkit is provided as-is, with no support, maintenance or
fitness-for-purpose commitment of any kind and, as noted above, no warranty.
Validation evidence for the implemented procedures is recorded in the
per-feature documentation and in `tests/`; it is not a certification, and it
does not transfer design responsibility away from the engineer using the
software.
