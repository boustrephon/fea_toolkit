# Soil / foundation springs — import, analysis and visualisation

This document records what the toolkit calls a **spring**, how it differs from a
**link**, and the choices behind importing and drawing them.  It is the owner of
the facts below (`.clinerules` §7.4 — one owner per fact).

## 1. Links vs Springs

CSI distinguishes two kinds of flexible connection object:

| Object | Meaning | Source |
|---|---|---|
| **Spring support** | *"flexible connections to ground … always linear elastic"* — a support condition, not an element.  A 6×6 stiffness matrix at a joint (global / alternate / local axes). | CSI Analysis Reference Manual §4.7 *Spring Supports* |
| **Link/Support element** | A general connection element (one-joint *grounded* or two-joint *connecting*) carrying a *Link/Support property* (Linear, Gap, Hook, Damper, Rubber/Friction Isolator, Plastic‑Wen, …).  Can be nonlinear and zero-length. | CSI Analysis Reference Manual Ch. 14 |

CSI's own tip: *"If a nonlinear spring to ground is needed, use a one-joint
(grounded) link. If springs connect two points, use a two-joint link."*  So a
**spring is the simple, always-linear ground support**; a **link is the general
connection element that can emulate (and generalise) a spring**.

Two spellings of "spring" reach the toolkit, from two file formats:

| Format | Spring object | Parsed by |
|---|---|---|
| `.s2k` / `.$2k` (SAP2000) | **Joint springs** — `JOINT SPRING ASSIGNMENTS 1 - UNCOUPLED` / `2 - COUPLED` | `io/s2k_parser.py` |
| `.f2k` / `.$sf` (SAFE) | **Point / line / area springs** — `SPRING PROPERTY DEFINITIONS …` + assignments | `io/f2k_parser.py` / `io/safe_db_parser.py` |

Both collapse into one resolved representation: `MeshModel.point_springs`, a
list of `NodalSpring` (`node_id`, six per-DOF stiffnesses, `compression_only`).
The `AnalysisBuilder` emits each as a `zeroLength` element to a coincident fixed
ground node, one uniaxial `Elastic` material per enabled DOF (see
`opensees/_constraints.py::_create_point_springs`).

## 2. `CoordSys=Local` means *joint* local axes, not member axes

A joint spring's `CoordSys` is the **joint's** local 1‑2‑3 coordinate system
(CSI §4.3/§4.4), which **defaults to the global X‑Y‑Z axes** unless the joint
carries a joint local-axes assignment that actually rotates it (`JOINT LOCAL
AXES ASSIGNMENTS` — an *advanced* reference-vector assignment, or a nonzero
*angle-only* rotation).  It is **not** the member/frame local axes — the
member-axis reading of `Local` belongs to *frame member loads*, and a joint
spring is a point support with no member to reference.

The importer therefore:

* reads and retains the `CoordSys` token on each `JointSpring`;
* resolves `Global` and `Local` (no rotated joint-local-axes assignment) to
  global;
* emits a `NotImplementedWarning` when a spring is authored in a named
  coordinate system, or in `Local` on a joint whose local axes are actually
  rotated (an advanced assignment, or a nonzero angle-only rotation) — treating
  those as global would silently mis-orient the spring.

**Future work (recorded, not implemented):** keep the six diagonal stiffnesses
in the spring's own axes and orient the OpenSees `zeroLength` element with
`-orient`, rather than rotating into global (which manufactures off-diagonal
coupling that diagonalisation would then drop).

## 3. Coupled 6×6 springs — diagonalise with a warning

OpenSees has **no native element for an arbitrary 6×6 stiffness matrix**:

| Element | Coupling represented |
|---|---|
| `zeroLength` (uniaxial `Elastic` per DOF) | diagonal only (the toolkit's path) |
| `zeroLengthND` (3D `NDMaterial`) | full 3×3 *translational* block; drops rotations and translation-rotation terms |
| `CoupledZeroLength` | pairwise 2-DOF coupling |
| `twoNodeLink` (+ section) | a beam-like 6×6 (EA/EI/GA/GJ), not an arbitrary matrix |

Even a purpose-built offshore-foundation framework diagonalises its 6×6
monopile-head matrix with `zeroLength` + six `Elastic` materials and lists
off-diagonal coupling via `zeroLengthND` as a future extension.  The toolkit
therefore **diagonalises with an honest warning**:

* The 6×6 is reduced to its diagonal; the off-diagonal terms are retained on the
  raw `JointSpring.off_diagonal` (nothing is irrecoverably lost).
* A `NotImplementedWarning` names each dropped term `(i, j)` whose magnitude
  exceeds the relative threshold `|K_ij| > ε·√(K_ii·K_jj)`, **ε = 1e-3**
  (`_COUPLED_SPRING_DIAG_RATIO` in `opensees/preprocessor.py`) — scale-invariant,
  so one value serves any unit system, and sub-threshold terms are not noisy.
* Uncoupling is **exact** for an uncoupled spring, so the common P‑Y spring case
  (diagonal U1/U2 only) imports with no warning and no loss.

**Future work (recorded, not implemented):** preserve the 3×3 translational
block via `zeroLengthND` when translation-translation coupling is material
(still excludes lateral-rocking translation↔rotation coupling).

## 4. Visualisation

Springs are **support glyphs**, not elements — they render under their own
`"springs"` category, distinct from the link boxes and the rigid restraint
glyphs:

* **Glyph style** — `spring_style`: `"coil"` (a coiled spring, the default) or
  `"box"` (an oriented cuboid), sized from the three translational stiffnesses
  via the same `log1p` sizing as links (`model/link_display.py`), soil-green,
  with the coil oriented along the dominant translational axis.
* **Rigid links** — a link whose property has all six DOFs `Fixed=Yes` is a
  *kinematic tie* with no stiffness magnitude, so it draws as a thin "rigid tie"
  (`RIGID_TIE_FRACTION` of the model diagonal) instead of a stiffness box.

Both are driven by the **Show springs** / **Show links** toggles in the
Visibility drop-down, mirrored in the `show_springs` / `show_links` display
settings.

## 5. Selection & scoping (Phase 2)

Links and springs are first-class in the selection language, but they enter at
*different layers* because they are different kinds:

* **Links are elements** — a two-joint (or grounded one-joint) connection with
  its own SAP label (`L1`, `ISO_1`, …).  They get their own `Selection` field
  (`link_ids`), their own kind (`type=Link`), and the `link=` expression key
  (`link=L1,L2`; `NOT link=L1` to exclude).  A link is named in `id=` only
  through the qualified form `id=Link:L1` — a bare `id=L1` still means
  "frame OR area labelled L1".
* **Springs are node-scoped conditions** — a spring *is* a support at a joint,
  like a restraint, and has no label of its own.  They are scoped through the
  node they attach to: `type=Spring` selects the nodes carrying a spring
  (optionally narrowed by `node=`), and hiding one is spelled as the qualified
  exclusion `Spring:<node_id>`.  There is deliberately **no** `spring_ids`
  field — a spring is keyed by `node_id` end-to-end.

**Unified `Type:Label` reference spelling.**  Every id-bearing field accepts a
qualified `Type:Label` form alongside its bare label, where `Type` is one of
`Frame` / `Area` / `Node` / `Link` / `Spring`.  This is the same spelling
groups (`"Frame:123"`, `"Joint:1"`) and hide/isolate (`"Frame:5"`,
`"Link:L1"`, `"Spring:118"`) already use, so a frame and an area that share a
SAP label can be told apart (`id=Frame:1` vs `id=Area:1`).

**Elements and joints remain distinct kinds.**  `element_ids` (frames+areas),
`node_ids` (joints) and `link_ids` (links) are kept as separate fields rather
than merged into one id list — the split is load-bearing: a member carries a
section/material, a joint carries a restraint/constraint/spring, and the
type-specific criteria (`section=`, `material=`, `constraint=`) depend on that
distinction.  Merging them was considered and **rejected** (this is the
recorded decision; do not re-litigate without a concrete bug).

**View & GUI parity.**  Links and springs now participate in marquee selection,
viewport highlighting (links as a centreline tube, springs as a node-sized
marker), hide/isolate + select-all-visible, and workflow `Selection` scoping
(`resolve_connected` returns `(frames, areas, nodes, links)`).  A spring rides
its node's selection — selecting a node also selects its spring row and
highlights its glyph.

