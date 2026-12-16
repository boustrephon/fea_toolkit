"""PEER 2015/01 — Concrete Column Blind Prediction Contest 2010.

Full-scale RC bridge column (Schoettler et al. 2014; Terzic, Schoettler,
Restrepo & Mahin 2015), tested on the NEES-UCSD shake table under six
consecutive unidirectional ground motions.  This module transcribes the
specimen and provides a raw-OpenSees builder for the column (circular fiber
section) — the P2-dyn validation-suite track 3 anchor.

Specimen (SI: N, m, kg):

- 1.22 m diameter circular column, 7.31 m clear height (aspect ratio 6).
- 18 #11 (35.8 mm) longitudinal bars in a single layer; ``fy = 519 MPa``,
  ``fu = 707 MPa`` (ASTM A706 Grade 60).
- Double #5 (15.9 mm) hoops @ 152 mm on-centre; clear cover 51 mm;
  volumetric confining ratio ``rho_s = 0.95 %``.
- Concrete ``f'c = 40.9 MPa`` (42-day, 5 samples); unit weight 23.6 kN/m³.
- Axial load 2.53 MN (ratio 5.3 %); superstructure mass 2.32 MN (≈236,500 kg).
- Idealized yield displacement 87 mm (drift 1.2 %).

Ground motions (report Table 2.3): EQ1 Loma Prieta Agnew 090 (×1.0);
EQ2 Corralitos 090 (×1.0); EQ3 LGPC 000 (×1.0); EQ4 Corralitos 090 (×1.0);
EQ5 Kobe Takatori 000 (×−0.8); EQ6 LGPC 000 (×1.0).  The transient comparison
against the measured responses is the remaining work (see
``docs/peer2015_01_column_benchmark.md``).

The toolkit has no circular-RC section dataclass, so the fiber section is built
directly with ``ops`` (the same test-only pattern as the Lowes–Altoontash joint
benchmark).  The confined core uses the Mander model
(``model/confinement.mander_confined``).
"""

from __future__ import annotations

import math

# ── Specimen geometry (SI: m) ──
DIAMETER = 1.22
CLEAR_HEIGHT = 7.31
COVER = 0.051  # clear cover to the perimeter hoop
DB_LONG = 0.0358  # #11 longitudinal bar diameter
DB_HOOP = 0.0159  # #5 hoop diameter
HOOP_SPACING = 0.152  # double hoops, on-centre
N_BARS = 18

# ── Materials (SI: Pa) ──
FC = 40.9e6  # 42-day measured concrete strength
FY_LONG = 519e6  # #11 bar yield
FU_LONG = 707e6  # #11 bar ultimate
FY_HOOP = 454e6  # #5 hoop mill-cert yield
ES = 200e9

# ── Loading ──
AXIAL_LOAD = 2.53e6  # N, at the column base
SUPERSTRUCTURE_MASS = 2.32e6 / 9.80665  # kg (≈236,500 kg)


def core_radius() -> float:
    """Radius of the confined core, to the hoop centreline (m)."""
    return DIAMETER / 2.0 - COVER - DB_HOOP


def build_column():
    """Build the column in the current OpenSees domain (3D, ndm=3 ndf=6).

    Returns ``(bottom_node_tag, top_node_tag)``.  The bottom node is fixed; the
    top node carries the superstructure mass (a lumped ``ops.mass``) so a
    caller can run a modal analysis directly.  The axial load and lateral
    push are applied by the caller.
    """
    import openseespy.opensees as ops

    from fea_toolkit.model.confinement import ConfinementData, mander_confined

    # Confined core (Mander).  The "double" hoops double the transverse-steel
    # area, so the effective tie diameter is sqrt(2) × the bar diameter (which
    # reproduces rho_s ≈ 0.95 %).
    core = core_radius()
    conf = mander_confined(
        ConfinementData(
            fc=FC,
            tie_diameter=DB_HOOP * (2.0**0.5),
            tie_spacing=HOOP_SPACING,
            tie_fy=FY_HOOP,
            core_bc=2.0 * core,
            core_dc=2.0 * core,
            tie_config="spiral",
        )
    )
    fcc, ecc, ecu = conf.fcc, conf.ecc, conf.ecu

    # Materials
    ops.uniaxialMaterial("Concrete01", 1, -FC, -0.002, 0.0, -0.004)  # unconfined cover
    ops.uniaxialMaterial("Concrete01", 2, -fcc, -ecc, 0.0, -ecu)  # confined core
    ops.uniaxialMaterial("Steel02", 3, FY_LONG, ES, 0.01, 18.5, 0.925, 0.15)  # rebar

    # Circular fiber section: core, cover, and the 18-bar layer.
    sec_tag = 1
    int_tag = 1
    R = DIAMETER / 2.0
    R_rebar = R - COVER - DB_HOOP - DB_LONG / 2.0
    A_bar = 3.14159265 * DB_LONG**2 / 4.0
    # Torsional rigidity for the fiber section (FiberSection3d requires it;
    # the torsion DOF is unloaded here — the column is flexure-dominated).
    _ec = 4700e6 * math.sqrt(FC / 1.0e6)  # ≈ 3.0e10 Pa
    _g = _ec / (2.0 * (1.0 + 0.2))
    _j = math.pi * DIAMETER**4 / 32.0
    ops.section("Fiber", sec_tag, "-GJ", _g * _j)
    ops.patch("circ", 2, 12, 12, 0.0, 0.0, 0.0, core, 0.0, 360.0)
    ops.patch("circ", 1, 4, 4, 0.0, 0.0, core, R, 0.0, 360.0)
    ops.layer("circ", 3, N_BARS, A_bar, 0.0, 0.0, R_rebar)

    # Domain: a single force-based element from the fixed base to the top.
    ops.node(1, 0.0, 0.0, 0.0)
    ops.node(2, 0.0, 0.0, CLEAR_HEIGHT)
    ops.fix(1, 1, 1, 1, 1, 1, 1)
    ops.geomTransf("Linear", 1, 1.0, 0.0, 0.0)  # vecxz = global X (circular: isotropic)
    ops.beamIntegration("Lobatto", int_tag, sec_tag, 5)
    ops.element("forceBeamColumn", 1, 1, 2, 1, int_tag)

    # Lumped superstructure mass at the top (for modal / transient).
    ops.mass(2, SUPERSTRUCTURE_MASS, SUPERSTRUCTURE_MASS, SUPERSTRUCTURE_MASS, 0.0, 0.0, 0.0)

    return 1, 2
