---
title: "Section Designer (SD) sections — import and roadmap"
description: "Parser support for SAP2000/ETABS Section Designer sections: composite geometry parsed into SDSection.polygons; fibre conversion and fidelity items open."
status: "partial"
tags: [sections, sd-section, parser, fibre, roadmap]
category: [model-features]
related: [parser_coverage.md, element_classification.md, element_properties_config.md]
---


# Section Designer (SD) sections — import and roadmap

> **Status: ⚠️ Partial (geometry + elastic).**  The parsers read Section
> Designer geometry — the E2K `$ SECTION DESIGNER SECTIONS` `POLYCORNER` loops
> *and* the SAP2000/ETABS/SAFE `TABLE: "SECTION DESIGNER PROPERTIES …"` shape
> tables — into `SDSection.polygons` (one `(local 2, local 3)` loop per
> material, holes as `VOID`, coincident void/solid fill pairs resolved).
> Fibre conversion (`to_fiber_patches`) and several fidelity items remain open
> and are listed below.

## 1. What is implemented

`SHAPE "SD Section"` frames resolve to `SDSection` (not a zero-property
placeholder), with the composite cross-section populated in `polygons` — one
closed `(local 2, local 3)` loop per material, a hole stored under the CSI
void marker (`"VOID"` in Section Designer, or the built-in `"None"`/`"NONE"`).
Two text-export dialects feed it:

* **ETABS E2K** (`$ SECTION DESIGNER SECTIONS`): the polygon corners
  (`SHAPETYPE "POLYGON"` + `POLYCORNER … X … Y …`) are read and mapped
  `X` → local 2, `Y` → local 3 (the ETABS frame-section default).  `REF LINE`
  shapes are skipped.
* **SAP2000 / ETABS / SAFE `TABLE:` exports** (`SECTION DESIGNER PROPERTIES
  01 - GENERAL` + the numbered `04–16` shape tables, `io/_sd_sections.py`): the
  *shape definitions* themselves — I/Wide Flange, Channel, Tee, Angle, Double
  Angle, Box/Tube, Pipe, Plate, Solid Rectangle/Circle/Segment/Sector, Polygon
  — are rebuilt into loops, with `Y` → local 2 (depth), `X` → local 3 (width),
  the section `AxisAngle` stored on `SDSection.angle`, and CSI's opening
  material (`"Opening"`) canonicalised to `"VOID"`.

Elastic properties (`A`, `I33`, `I22`, `J`) are read from the export where
present and otherwise computed by `_signed_loop_properties()` in
`model/section_profiles.py` (shoelace / Green's-theorem area, centroid and
second moments, with loops at odd nesting depth subtracted as holes).  A
nested polygon whose material is a void marker is subtracted silently; a
nested polygon with a different, non-void material is ambiguous (an embedded
solid) and is subtracted with a warning.  Coincident void/solid pairs — a
grout fill inside a CHS, a steel core inside a grout opening — are resolved by
nesting the solid fill one level deeper than the void it fills
(`_loop_depths`), so the even/odd outer/hole parity still alternates.

The same polygon loops also drive the extruded representation:
`section_profile_outline()` / `section_plates()` emit the actual perimeter
(centred on the composite centroid) rather than the area-equivalent square the
`GeneralSection`-style fallback would draw.  A multi-polygon composite is
decomposed into **regions** — one outer boundary per disjoint part, each with
its holes — and each region is extruded separately.

## 2. Known limitations (addressable follow-ups)

1. **`J` is the polar second moment, not St. Venant.**  `polygon_props()`
   returns `J = I33 + I22`, which is exact for a circle but only an *upper
   bound* for an arbitrary solid section (it over-counts the warping restraint
   of a non-circular cross-section).  The true St. Venant torsional constant
   needs a section-tools computation — thin-wall `Σ b·t³/3` / Bredt for
   wall-type sections, or a Prandtl stress-function / boundary-element /
   finite-difference solve for solid arbitrary polygons.  This is the intended
   *"section tools"* work item (see §3).

2. **Fiber conversion is not implemented.**  `SDSection.to_fiber_patches()`
   raises `NotImplementedError`, so a nonlinear (fiber) analysis of an SD pier
   cannot be built — the builder refuses (raises `ValueError`) rather than
   degrade to an elastic member.  The eventual path is polygon triangulation
   into concrete patches plus rebar along the `REF LINE` / reinforcement
   records, with per-shape materials (`BASEMATERIAL`, the `MATERIAL` per
   polygon, and rebar).

3. **Local-axis convention.**  `I33`/`I22` follow the ETABS
   **frame-section** default (`X` → local 2, `Y` → local 3), and the `ANGLE`
   section local-axis angle is applied (a counter-clockwise rotation about
   +local 1).  The axis mapping is confirmed against a real ETABS export whose
   section is a **frame** (``TYPE "FRAME"`` — a polygon whose `ANGLE 90` plus a
   line `ANG 270` must render as the raw SD polygon).  The **wall-pier** (vs
   frame) section default is still not applied, and whether the `ANGLE` is
   already baked into the exported `POLYCORNER` coordinates is still worth
   validating with a non-90 `ANGLE` section.  The SAP2000/ETABS/SAFE
   `TABLE:` parser stores the `AxisAngle` on `SDSection.angle` *unapplied*
   (the shape tables are the section's own cross-section); reconciling this
   with the E2K parser's apply-at-parse behaviour is an open item.  The two
   dialects also **transpose the cross-section axes**: the E2K parser maps
   `X` → local 2, `Y` → local 3 while the `TABLE:` shape tables map `Y` →
   local 2 (depth), `X` → local 3 (width), so the same Section Designer section
   exported through the two dialects reads its local 2/3 axes swapped and may
   render transposed.

4. **Centroid offsets are not populated.**  `cg_offset_2`/`cg_offset_3` (and
   shear-centre `ecc_v2`/`ecc_v3`) stay at zero — the section reference-point
   convention needs the same controlled-export check as item 3.
5. **PyVista end caps for arbitrary hole shapes are not triangulated (future
   development).**  In the PyVista extrusion, a hole's annular end caps are only
   produced when the hole loop shares the outer loop's vertex count (``Q == P``,
   the box case); otherwise the annulus is left **open at the ends**.  Closing
   it needs polygon triangulation of the outer-minus-holes annulus, which is
   hard because (a) the outer and each hole are independent point lists with
   unrelated vertex counts, so there is no trivial edge-pairing, and (b) the
   holes must be subtracted from the outer while keeping the cap winding outward
   for both profile orientations.  Rhino is unaffected — ``rg.Extrusion`` /
   ``AddInnerProfile`` generate their own (correct) caps.
6. **Channel outline.**  The I/Wide Flange, Pipe, Solid Circle, Channel, Angle,
   Double Angle and Box/Tube converters now have golden tests
   (`tests/test_sd_sections.py`); the others (Tee, Plate, Solid
   Rectangle/Segment/Sector, Polygon) are built from the same table rows but
   not validated.  The Channel traces a proper open C (web at the back,
   flanges extending forward, outline area `wt·tt + wb·tb + tw·(h − tt − tb)`),
   and the Angle / Double Angle leg-thickness and Box/Tube hole-centring
   corrections are covered too.  The *reference-point convention* (centroid /
   shear-centre offsets, whether the `AxisAngle` is already baked into the
   exported corners) is still unverified — treat the remaining untested shapes
   as provisional until the controlled-export check in §4 pins it down.

## 3. Future "section tools" (planned)

A small pure-geometry toolkit under `model/` that `SDSection` (and the
parametric sections) can reuse:

- **St. Venant `J` for arbitrary polygons** — replace the polar-moment
  approximation: thin-wall summation / Bredt for thin-walled shapes, and a
  Prandtl / finite-difference / boundary-element solve for solid sections
  (matching how `rect_props` already uses the closed-form rectangular-bar
  series, but generalised to arbitrary polygons).
- **Section moduli `Z33`/`Z22`** from extreme fibres, once the orientation
  (item 3) is pinned down.
- **Polygon fiber meshing** (`SDSection.to_fiber_patches`) — triangulate the
  polygon into concrete patches and place rebar from the reinforcement records.
  (No longer blocked on parsing: the shape tables are already read into
  `polygons` — the remaining work is the meshing itself.)
- **Centroid / shear-centre offsets** once the reference-point convention is
  confirmed.

## 4. Verification plan

Each follow-up above should be validated against a controlled ETABS export
(a small model with one or two hand-computable SD sections, exported at
`ANGLE 0` and a known rotation) so the derived values can be compared with the
numbers ETABS reports in the Section Designer property dialog.
