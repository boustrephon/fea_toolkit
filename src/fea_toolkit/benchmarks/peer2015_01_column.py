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
from pathlib import Path
from typing import Optional

from fea_toolkit._unit_scaling import g_from_units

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

#: The specimen's SI unit system (N / m / °C), used to derive gravity via
#: :func:`~fea_toolkit._unit_scaling.g_from_units` instead of a hardcoded
#: ``9.80665`` literal.
UNITS = {"F": "N", "L": "m", "T": "C"}

#: Calibrated mass-proportional Rayleigh damping ratio ξ (see ``run_transient``).
DAMPING_RATIO = 0.02

#: Calibrated cracked-section factor on the concrete effective elastic modulus.
CONCRETE_EC_FACTOR = 0.6

SUPERSTRUCTURE_MASS = 2.32e6 / g_from_units(UNITS)  # kg (≈236,500 kg)


def core_radius() -> float:
    """Radius of the confined core, to the hoop centreline (m)."""
    return DIAMETER / 2.0 - COVER - DB_HOOP


def build_column(concrete_ec_factor: float = 1.0):
    """Build the column in the current OpenSees domain (3D, ndm=3 ndf=6).  The
    single element uses a ``PDelta`` geometric transformation, so the extracted
    base reactions include P–Δ.

    Args:
        concrete_ec_factor: Factor on the concrete's effective elastic modulus
            (``1.0`` = gross; ``< 1.0`` models the cracked-section stiffness).
            Applied by scaling the peak strain (``E0 = 2·fc/εc``), so the
            initial tangent drops while the strength is unchanged.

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

    # Materials — the peak strains are divided by ``concrete_ec_factor`` so the
    # initial tangent ``2·fc/εc`` is scaled by that factor (the cracked-section
    # effective stiffness).
    epsc = 0.002 / concrete_ec_factor
    ops.uniaxialMaterial("Concrete01", 1, -FC, -epsc, 0.0, -0.004)  # unconfined cover
    ops.uniaxialMaterial(
        "Concrete01", 2, -fcc, -ecc / concrete_ec_factor, 0.0, -ecu
    )  # confined core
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
    ops.geomTransf("PDelta", 1, 1.0, 0.0, 0.0)  # vecxz = global X; P-Delta for base moments
    ops.beamIntegration("Lobatto", int_tag, sec_tag, 5)
    ops.element("forceBeamColumn", 1, 1, 2, 1, int_tag)

    # Lumped superstructure mass at the top (for modal / transient).
    ops.mass(2, SUPERSTRUCTURE_MASS, SUPERSTRUCTURE_MASS, SUPERSTRUCTURE_MASS, 0.0, 0.0, 0.0)

    return 1, 2


# ═══════════════════════════════════════════════════════════════════
# The six test motions (PEER Report 2015/01, Tables 2.2, 2.3 and 3.1)
# ═══════════════════════════════════════════════════════════════════

#: The four distinct records, keyed by their filename in the ground-motion
#: mirror (``data/ground_motion/local/``).  Provenance: PEER NGA-West2.
RECORDS: dict[str, dict[str, object]] = {
    "RSN737_LOMAP_AGW090.AT2": {
        "rsn": 737,
        "event": "Loma Prieta 1989",
        "station": "Agnew State Hospital",
        "component": "090",
    },
    "RSN753_LOMAP_CLS090.AT2": {
        "rsn": 753,
        "event": "Loma Prieta 1989",
        "station": "Corralitos",
        "component": "090",
    },
    "RSN779_LOMAP_LGP000.AT2": {
        "rsn": 779,
        "event": "Loma Prieta 1989",
        "station": "LGPC",
        "component": "000",
    },
    "RSN1120_KOBE_TAK000.AT2": {
        "rsn": 1120,
        "event": "Kobe 1995",
        "station": "Takatori",
        "component": "000",
    },
}

#: The six tests, in sequence: ``(name, record filename, scale factor, measured
#: peak drift ratio, measured peak base moment [N·m], measured peak shear [N])``.
#: The column is not repaired between tests, so the measured response reflects
#: the accumulated damage state, not the input motion alone.
PEER2015_01_TESTS: tuple[tuple[str, str, float, float, float, float], ...] = (
    ("EQ1", "RSN737_LOMAP_AGW090.AT2", 1.0, 0.0085, 3930e3, 500e3),
    ("EQ2", "RSN753_LOMAP_CLS090.AT2", 1.0, 0.0182, 5865e3, 698e3),
    ("EQ3", "RSN779_LOMAP_LGP000.AT2", 1.0, 0.0493, 6600e3, 877e3),
    ("EQ4", "RSN753_LOMAP_CLS090.AT2", 1.0, 0.0233, 3700e3, 400e3),
    ("EQ5", "RSN1120_KOBE_TAK000.AT2", -0.8, 0.0778, 7215e3, 813e3),
    ("EQ6", "RSN779_LOMAP_LGP000.AT2", 1.0, 0.0670, 6506e3, 766e3),
)


def record_path(filename: str) -> str:
    """Resolve a record filename against the ground-motion mirror ``local/``.

    Mirrors :func:`fea_toolkit.benchmarks.ik2005_records.ground_motion_dir`,
    scoped to the ``local`` subfolder where the NGA ``.AT2`` files live.
    """
    root = Path(__file__).resolve().parent.parent.parent.parent / "data" / "ground_motion" / "local"
    return str(root / filename)


def run_transient(
    record_file: str,
    scale_factor: float = 1.0,
    damping_ratio: float = DAMPING_RATIO,
    concrete_ec_factor: float = CONCRETE_EC_FACTOR,
) -> dict:
    """Run one ground-motion transient on the column and return the peak drift.

    Builds the column, applies the axial load (gravity, held through the
    analysis), then imposes the scaled record as a uniform base excitation in
    the global X direction (the shake-table shaking direction) with
    mass-proportional Rayleigh damping anchored at the first elastic mode and a
    Newmark (γ = ½, β = ¼) integrator with a KrylovNewton iteration scheme.
    The element's ``PDelta`` geometric transformation includes P–Δ in the base
    reactions.

    Args:
        record_file: Record filename in the ground-motion mirror (a key of
            :data:`RECORDS`).
        scale_factor: Multiplier on the record (PEER Table 2.3 — EQ5 uses −0.8).
        damping_ratio: Mass-proportional Rayleigh damping ratio ξ.  Default 2 %
            — calibrated to the measured EQ1 peak drift (the column is lightly
            damaged, below yield).
        concrete_ec_factor: Factor on the concrete's effective elastic modulus.
            Default 0.6 — the cracked-section stiffness (ASCE 41 range),
            calibrated to the measured EQ1 peak drift.

    Returns:
        ``{"peak_drift": float, "peak_base_shear": float,
        "peak_base_moment": float, "peak_disp": float, "converged_steps": int,
        "num_steps": int}`` — the peak drift ratio
        (``peak_top_disp / CLEAR_HEIGHT``), the peak base shear (N, the base-node
        ``Fx`` reaction), the peak base bending moment (N·m, the base-node ``My``
        reaction, including P–Δ), the peak top displacement (m), and the
        convergence counts.
    """
    import openseespy.opensees as ops

    from fea_toolkit.io.ground_motion import read_peer_record

    times, accel = read_peer_record(record_path(record_file))
    accel = accel * scale_factor
    dt = float(times[1] - times[0])
    num_steps = len(times)

    ops.wipe()
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    base, top = build_column(concrete_ec_factor)

    # Rayleigh damping — mass-proportional at the first mode (the column's
    # seismic response is first-mode dominated; the rotational DOFs carry no
    # mass, so a two-mode Arpack eigen solve is ill-posed here).
    ops.constraints("Plain")
    ops.numberer("Plain")
    ops.system("FullGeneral")
    eig = ops.eigen(1)
    w1 = math.sqrt(eig[0])
    alpha_m = 2.0 * damping_ratio * w1
    beta_k = 0.0

    # Gravity: axial load at the top (compression in −Z), then hold it.
    ops.timeSeries("Linear", 100)
    ops.pattern("Plain", 100, 100)
    ops.load(top, 0.0, 0.0, -AXIAL_LOAD, 0.0, 0.0, 0.0)
    ops.constraints("Transformation")
    ops.numberer("RCM")
    ops.system("BandGeneral")
    ops.test("NormDispIncr", 1.0e-6, 50)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 1.0)
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise RuntimeError("gravity load step failed to converge")
    ops.loadConst("-time", 0.0)

    # Transient: uniform base excitation in X.
    ops.wipeAnalysis()
    ops.timeSeries("Path", 200, "-dt", dt, "-values", *accel.tolist())
    ops.pattern("UniformExcitation", 200, 1, "-accel", 200)
    ops.rayleigh(alpha_m, beta_k, 0.0, 0.0)
    ops.constraints("Transformation")
    ops.numberer("RCM")
    ops.system("BandGeneral")
    ops.test("NormDispIncr", 1.0e-4, 100)
    ops.algorithm("KrylovNewton")
    ops.integrator("Newmark", 0.5, 0.25)
    ops.analysis("Transient")

    peak = 0.0
    peak_shear = 0.0
    peak_moment = 0.0
    converged = 0
    for _ in range(num_steps):
        ok = ops.analyze(1, dt)
        if ok != 0:
            break
        converged += 1
        peak = max(peak, abs(ops.nodeDisp(top, 1)))
        ops.reactions()
        reac = ops.nodeReaction(base)
        peak_shear = max(peak_shear, abs(reac[0]))  # Fx — base shear
        peak_moment = max(peak_moment, abs(reac[4]))  # My — base bending moment

    ops.wipe()
    return {
        "peak_drift": peak / CLEAR_HEIGHT,
        "peak_disp": peak,
        "peak_base_shear": peak_shear,
        "peak_base_moment": peak_moment,
        "converged_steps": converged,
        "num_steps": num_steps,
    }


def run_matrix() -> list[dict]:
    """Run all six tests and return the model-vs-measured comparison.

    Each row is ``{"name", "record", "scale", "drift", "drift_meas", "shear",
    "shear_meas", "moment", "moment_meas", "converged"}``.  The column is rebuilt
    **fresh** for each test; the physical sequence did not repair the column
    between runs, so the later tests' measured response reflects accumulated
    damage that this fresh-model matrix does not reproduce (see
    ``docs/peer2015_01_column_benchmark.md``).
    """
    rows: list[dict] = []
    for name, rec, scale, d_meas, m_meas, v_meas in PEER2015_01_TESTS:
        r = run_transient(rec, scale_factor=scale)
        rows.append(
            {
                "name": name,
                "record": rec,
                "scale": scale,
                "drift": r["peak_drift"],
                "drift_meas": d_meas,
                "shear": r["peak_base_shear"],
                "shear_meas": v_meas,
                "moment": r["peak_base_moment"],
                "moment_meas": m_meas,
                "converged": r["converged_steps"] == r["num_steps"],
            }
        )
    return rows


def run_sequence(
    damping_ratio: float = DAMPING_RATIO,
    concrete_ec_factor: float = CONCRETE_EC_FACTOR,
    damping_type: str = "mass",
) -> list[dict]:
    """Run the six tests **in sequence** on one column (no repair between runs).

    The column is built and gravity-loaded once, then each record is imposed as
    a uniform base excitation on the **same domain**, so a later test starts
    from the previous test's residual displacement and material damage — the
    physical protocol did not repair the column between runs.  Returns the same
    row shape as :func:`run_matrix`.  If a record fails to converge the
    sequence stops there, since a later record would otherwise start from an
    incomplete damage state.
    """
    import openseespy.opensees as ops

    from fea_toolkit.io.ground_motion import read_peer_record

    ops.wipe()
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    base, top = build_column(concrete_ec_factor)

    # Rayleigh damping — anchored at the first (fresh) mode.
    ops.constraints("Plain")
    ops.numberer("Plain")
    ops.system("FullGeneral")
    eig = ops.eigen(1)
    w1 = math.sqrt(eig[0])
    if damping_type == "stiffness":
        alpha_m = 0.0
        beta_k = 2.0 * damping_ratio / w1
    else:
        alpha_m = 2.0 * damping_ratio * w1
        beta_k = 0.0

    # Gravity (once), then hold it and set the damping.
    ops.timeSeries("Linear", 100)
    ops.pattern("Plain", 100, 100)
    ops.load(top, 0.0, 0.0, -AXIAL_LOAD, 0.0, 0.0, 0.0)
    ops.constraints("Transformation")
    ops.numberer("RCM")
    ops.system("BandGeneral")
    ops.test("NormDispIncr", 1.0e-6, 50)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 1.0)
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise RuntimeError("gravity load step failed to converge")
    ops.loadConst("-time", 0.0)
    ops.rayleigh(alpha_m, beta_k, 0.0, 0.0)

    rows: list[dict] = []
    for i, (name, rec, scale, d_meas, m_meas, v_meas) in enumerate(PEER2015_01_TESTS):
        times, accel = read_peer_record(record_path(rec))
        accel = accel * scale
        dt = float(times[1] - times[0])
        num_steps = len(times)

        # Swap the base excitation for this record — the domain (and its
        # accumulated damage) is retained, but the pseudo-time is reset so the
        # new Path time series starts at its first sample.
        ops.wipeAnalysis()
        ops.setTime(0.0)
        if i > 0:
            ops.remove("loadPattern", 200)
            ops.remove("timeSeries", 200)
        ops.timeSeries("Path", 200, "-dt", dt, "-values", *accel.tolist())
        ops.pattern("UniformExcitation", 200, 1, "-accel", 200)
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1.0e-4, 100)
        ops.algorithm("KrylovNewton")
        ops.integrator("Newmark", 0.5, 0.25)
        ops.analysis("Transient")

        peak = 0.0
        peak_shear = 0.0
        peak_moment = 0.0
        converged = 0
        for _ in range(num_steps):
            ok = ops.analyze(1, dt)
            if ok != 0:
                break
            converged += 1
            peak = max(peak, abs(ops.nodeDisp(top, 1)))
            ops.reactions()
            reac = ops.nodeReaction(base)
            peak_shear = max(peak_shear, abs(reac[0]))
            peak_moment = max(peak_moment, abs(reac[4]))

        rows.append(
            {
                "name": name,
                "record": rec,
                "scale": scale,
                "drift": peak / CLEAR_HEIGHT,
                "drift_meas": d_meas,
                "shear": peak_shear,
                "shear_meas": v_meas,
                "moment": peak_moment,
                "moment_meas": m_meas,
                "converged": converged == num_steps,
            }
        )
        if ok != 0:
            # A failed record leaves the column in an incomplete damage state;
            # the dependent later records would be invalid, so abort the sequence.
            break

    ops.wipe()
    return rows


def write_manifest(path: Optional[str] = None) -> str:
    """Write the six-test comparison manifest (fresh matrix + damage sequence).

    The manifest is the repository-safe record the Quarto report reads: it
    captures the calibrated parameters, the specimen geometry, and the
    model-vs-measured peak drift, base shear and base moment for both the fresh
    per-record matrix and the damage-accumulating sequence.  Written to
    ``docs/assets/peer2015_01/peer2015_01_metrics.json`` by default.
    """
    import json

    if path is None:
        root = (
            Path(__file__).resolve().parent.parent.parent.parent / "docs" / "assets" / "peer2015_01"
        )
        root.mkdir(parents=True, exist_ok=True)
        path = root / "peer2015_01_metrics.json"
    payload = {
        "calibration": {
            "damping_ratio": DAMPING_RATIO,
            "concrete_ec_factor": CONCRETE_EC_FACTOR,
        },
        "specimen": {
            "diameter_m": DIAMETER,
            "clear_height_m": CLEAR_HEIGHT,
            "cover_m": COVER,
            "n_bars": N_BARS,
            "bar_diameter_m": DB_LONG,
            "hoop_diameter_m": DB_HOOP,
            "hoop_spacing_m": HOOP_SPACING,
            "fc_pa": FC,
            "fy_long_pa": FY_LONG,
            "fy_hoop_pa": FY_HOOP,
            "axial_load_n": AXIAL_LOAD,
            "mass_kg": SUPERSTRUCTURE_MASS,
        },
        "tests": [
            {"name": n, "record": r, "scale": s, "drift": d, "shear": v, "moment": m}
            for n, r, s, d, m, v in PEER2015_01_TESTS
        ],
        "matrix": run_matrix(),
        "sequence": run_sequence(),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return str(path)
