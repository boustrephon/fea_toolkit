"""DesignSafe RC frame benchmark (Bhat & Singh 2024) — G+4 bare frame.

Replays the STKO-generated OpenSees Tcl model for the G+4 *bare* RC frame
(``Model--opensees-model-data/data/G+4 Bare Frame``) directly in OpenSeesPy,
then runs the toolkit's analysis drivers against it.  The dataset's ten
archetypes share one STKO Tcl dialect, so this module is the transcription
anchor for the whole M2 AC3/AC4 tranche (see
``docs/designsafe_rc_frame_benchmark.md``).

Reference
---------
Bhat, Z.M. & Singh, Y. (2024), "Fly ash brick and AAC block masonry infilled
RC frame buildings: OpenSees models and responses", DesignSafe-CI, DOI
``10.17603/ds2-4acg-tt80``.  Diagonal-strut companion: Bhat, Singh & Agarwal
(2024), *Eng. Struct.* 317:118695, DOI ``10.1016/j.engstruct.2024.118695``.

Model (N / mm / MPa)
--------------------
A concentrated-plasticity 3-D RC frame (``-ndm 3 -ndf 6``):

- **120 ``forceBeamColumn``** fiber sections — ``Concrete02`` cover (fc 30 MPa)
  + ``Concrete02`` Mander-confined core + ``Steel02`` rebar (fy 500 MPa,
  Es 210 000 MPa, b = 0.1 %), with ``HingeRadau`` plastic hinges.
- **380 ``zeroLength``** concentrated hinges — ``ModIMKPeakOriented``.
- **190 ``elasticBeamColumn``** elastic interiors.
- **``RCJointModel3D``** rigid panel zones — member ends tied to joint-centre
  nodes via rigid 6-DOF ``zeroLength`` / ``rigidLink beam``.
- Rigid floor diaphragms (master nodes 1–5), base nodes fixed, Rayleigh
  damping (mass- + stiffness-proportional).

Infilled variants (M2 AC4 — ``AAC Block Infill`` / ``Fly Ash Brick Infill``)
add the masonry diagonal struts:

- **380 ``truss``** struts (unit area ``A = 1.0``) spanning each infill panel,
  driven by **12 ``Pinching4``** axial force–deformation materials (compression
  backbone in N, negligible tension, ``dmgType cycle``).  One ``Pinching4``
  material per strut aspect-ratio group, so tags ``70/72/76/79/82/85/87/91/95/
  98/100/103`` appear with multiplicities 80/80/32/16/64/32/20/20/8/4/16/8.

The Tcl→OpenSeesPy translation is line-based and faithful: every OpenSees
*model* command in the sourced files is replayed in the same order, while the
STKO scaffolding (``set``/``proc``/``source``/``getPID``/adaptive loop) and
solver setup are skipped and re-expressed natively by the analysis drivers.

Notes
-----
- ``eleLoad -beamUniform $Wy $Wz <$Wx>`` — the third argument is the axial
  (member-longitudinal) load; the dataset uses it for column self-weight
  (``0.0 0.0 -5.0625``) and the transverse ``$Wz`` for beam gravity.
- ``forceBeamColumn … HingeRadau $secI $lpI $secJ $lpJ $secE`` — the inline
  integration spec is rewritten to an explicit ``beamIntegration`` tag because
  the OpenSeesPy ``element('forceBeamColumn', …)`` wrapper only accepts a tag.
"""

from __future__ import annotations

from pathlib import Path

__all__ = [
    "UNITS",
    "build_bare_frame",
    "build_frame",
    "modal_periods",
    "run_matrix",
    "run_nltha",
    "run_pushover",
    "write_manifest",
]

# ── Model metadata ──
UNITS = {"F": "N", "L": "mm", "T": "C"}  # N/mm/MPa — the dataset's native units

# ── Tcl command classification ──

# STKO scaffolding / Tcl built-ins / solver setup — no model or load
# information, so they are skipped without a warning.
_SKIP_COMMANDS = {
    "wipe",
    "wipeAnalysis",
    "source",
    "set",
    "proc",
    "puts",
    "getPID",
    "getNP",
    "expr",
    "incr",
    "if",
    "else",
    "elseif",
    "foreach",
    "while",
    "for",
    "error",
    "return",
    "lindex",
    "llength",
    "lsearch",
    "lappend",
    "split",
    "read",
    "open",
    "close",
    "clock",
    "after",
    "barrier",
    "break",
    "continue",
    "domainChange",
    "loadConst",
    "analyze",
    "testIter",
    "testNorms",
    "recorder",
    "print",
    "time",
    "format",
    "scan",
    "min",
    "max",
    "abs",
    "double",
    "int",
    # solver setup — re-expressed by the analysis drivers
    "constraints",
    "numberer",
    "system",
    "test",
    "algorithm",
    "integrator",
    "analysis",
    # STKO/Tcl scaffolding with no model content
    "global",
    "file",
    "vwait",
    "STKO_CALL_OnBeforeAnalyze",
    "STKO_CALL_OnAfterAnalyze",
    "CustomFunctionCaller",
}


def _num(token: str) -> float:
    """Parse a Tcl numeric token (``float`` handles ``-0.0``, sci-notation)."""
    return float(token)


def _num_or_str(token: str):
    """Parse a numeric token, keeping non-numeric tokens (e.g. ``cycle``) as-is.

    Used for ``uniaxialMaterial`` arguments: most are numeric, but a few
    materials carry a string option (``Pinching4``'s ``dmgType``).
    """
    try:
        return float(token)
    except ValueError:
        return token


def _replay(ops, text: str, source: str, stats: dict) -> None:
    """Replay the OpenSees model commands in ``text`` through ``ops``.

    Args:
        ops: The ``openseespy.opensees`` module (or a recording proxy).
        text: The raw Tcl source of one file.
        source: The file name, for warnings.
        stats: A ``dict`` accumulating per-file counters (mutated in place).
    """
    in_fiber = False
    in_pattern = False
    integ_tag = 100000  # synthetic beamIntegration tags, above the model's range

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "$" in line:
            continue  # Tcl variable / GM setup / scaffolding — not a model command
        tokens = line.split()
        cmd = tokens[0]
        if cmd.startswith("-"):
            continue  # line-continuation fragment (e.g. recorder options)

        if cmd == "model":
            # model basic -ndm 3 -ndf 6
            ops.model("basic", "-ndm", int(tokens[2]), "-ndf", int(tokens[4]))
            stats["model"] = stats.get("model", 0) + 1
            continue

        if cmd == "}":
            in_fiber = False
            in_pattern = False
            continue

        if cmd in _SKIP_COMMANDS:
            continue

        if cmd == "timeSeries":
            # Linear is the gravity time series; Path is ground-motion setup
            # (handled by the NLTHA driver).
            if tokens[1] == "Linear":
                ops.timeSeries("Linear", int(tokens[2]))
        elif cmd == "uniaxialMaterial":
            ops.uniaxialMaterial(tokens[1], int(tokens[2]), *[_num_or_str(t) for t in tokens[3:]])
            stats["material"] = stats.get("material", 0) + 1
        elif cmd == "section":
            if tokens[1] == "Fiber":
                brace = tokens.index("{")
                # args are option/value pairs (e.g. "-GJ 1e14"); convert the
                # numeric values, keep the option keywords.
                args = [t if t.startswith("-") else _num(t) for t in tokens[3:brace]]
                ops.section("Fiber", int(tokens[2]), *args)
                in_fiber = True
                stats["fiber_section"] = stats.get("fiber_section", 0) + 1
            else:  # Elastic
                ops.section("Elastic", int(tokens[2]), *[_num(t) for t in tokens[3:]])
                stats["elastic_section"] = stats.get("elastic_section", 0) + 1
        elif cmd == "fiber":
            if in_fiber:
                mat_token = tokens[4]
                if mat_token.endswith("}"):
                    mat_token = mat_token[:-1]
                    in_fiber = False  # the closing brace rides on the last fiber
                ops.fiber(_num(tokens[1]), _num(tokens[2]), _num(tokens[3]), int(mat_token))
        elif cmd == "node":
            tag = int(tokens[1])
            ops.node(tag, _num(tokens[2]), _num(tokens[3]), _num(tokens[4]))
            if "-mass" in tokens:
                mi = tokens.index("-mass")
                ops.mass(tag, *[_num(t) for t in tokens[mi + 1 : mi + 7]])
            stats["node"] = stats.get("node", 0) + 1
        elif cmd == "mass":
            ops.mass(int(tokens[1]), *[_num(t) for t in tokens[2:8]])
        elif cmd == "geomTransf":
            ops.geomTransf(tokens[1], int(tokens[2]), *[_num(t) for t in tokens[3:]])
        elif cmd == "element":
            integ_tag = _replay_element(ops, tokens, stats, integ_tag)
        elif cmd == "rigidLink":
            # rigidLink beam master slave
            ops.rigidLink(tokens[1], int(tokens[2]), int(tokens[3]))
            stats["rigid_link"] = stats.get("rigid_link", 0) + 1
        elif cmd == "fix":
            ops.fix(int(tokens[1]), *[int(t) for t in tokens[2:8]])
        elif cmd == "rigidDiaphragm":
            ops.rigidDiaphragm(int(tokens[1]), int(tokens[2]), int(tokens[3]))
        elif cmd == "equalDOF":
            ops.equalDOF(int(tokens[1]), int(tokens[2]), *[int(t) for t in tokens[3:]])
        elif cmd == "pattern":
            ops.pattern(tokens[1], int(tokens[2]), int(tokens[3]))
            in_pattern = True
        elif cmd == "load":
            if in_pattern:
                ops.load(int(tokens[1]), *[_num(t) for t in tokens[2:8]])
        elif cmd == "eleLoad":
            if in_pattern:
                _replay_eleload(ops, tokens)
                stats["eleload"] = stats.get("eleload", 0) + 1
        elif cmd == "rayleigh":
            ops.rayleigh(*[_num(t) for t in tokens[1:5]])
        elif cmd == "eigen":
            # eigen run is owned by the analysis drivers, not the build replay
            continue
        else:
            import warnings

            warnings.warn(f"{source}: unhandled Tcl command '{cmd}' skipped")


def _replay_element(ops, tokens: list[str], stats: dict, integ_tag: int) -> int:
    etype = tokens[1]
    if etype == "elasticBeamColumn":
        tag, i, j = int(tokens[2]), int(tokens[3]), int(tokens[4])
        ops.element(
            "elasticBeamColumn",
            tag,
            i,
            j,
            _num(tokens[5]),
            _num(tokens[6]),
            _num(tokens[7]),
            _num(tokens[8]),
            _num(tokens[9]),
            _num(tokens[10]),
            int(tokens[11]),
        )
        stats["elastic_beam"] = stats.get("elastic_beam", 0) + 1
    elif etype == "forceBeamColumn":
        tag, i, j = int(tokens[2]), int(tokens[3]), int(tokens[4])
        transf = int(tokens[5])
        if len(tokens) > 6 and tokens[6] == "HingeRadau":
            # inline integration → explicit beamIntegration tag
            sec_i, lp_i = int(tokens[7]), _num(tokens[8])
            sec_j, lp_j = int(tokens[9]), _num(tokens[10])
            sec_e = int(tokens[11])
            ops.beamIntegration("HingeRadau", integ_tag, sec_i, lp_i, sec_j, lp_j, sec_e)
            ops.element("forceBeamColumn", tag, i, j, transf, integ_tag)
            integ_tag += 1
        else:
            ops.element("forceBeamColumn", tag, i, j, transf, int(tokens[6]))
        stats["force_beam"] = stats.get("force_beam", 0) + 1
    elif etype == "zeroLength":
        tag, i, j = int(tokens[2]), int(tokens[3]), int(tokens[4])
        rest = tokens[5:]
        assert rest[0] == "-mat"
        mats = [int(t) for t in rest[1:7]]
        assert rest[7] == "-dir"
        dirs = [int(t) for t in rest[8:14]]
        args = ["-mat", *mats, "-dir", *dirs]
        if len(rest) > 14:
            assert rest[14] == "-orient"
            args += ["-orient", *[_num(t) for t in rest[15:21]]]
        ops.element("zeroLength", tag, i, j, *args)
        stats["zero_length"] = stats.get("zero_length", 0) + 1
    elif etype == "truss":
        # element truss $tag $i $j $A $matTag — masonry diagonal strut (A = 1.0,
        # the Pinching4 material carries the axial force directly).
        tag, i, j = int(tokens[2]), int(tokens[3]), int(tokens[4])
        ops.element("truss", tag, i, j, _num(tokens[5]), int(tokens[6]))
        stats["truss"] = stats.get("truss", 0) + 1
    else:
        import warnings

        warnings.warn(f"unhandled element type '{etype}' skipped")
    return integ_tag


def _replay_eleload(ops, tokens: list[str]) -> None:
    # eleLoad -ele <tags…> -type -beamUniform <vals…>
    i = 2
    ele_tags: list[int] = []
    while tokens[i] != "-type":
        ele_tags.append(int(tokens[i]))
        i += 1
    load_type = tokens[i + 1]
    vals = [_num(t) for t in tokens[i + 2 :]]
    ops.eleLoad("-ele", *ele_tags, "-type", load_type, *vals)


# ═══════════════════════════════════════════════════════════════
# Builders
# ═══════════════════════════════════════════════════════════════

#: Files sourced in the order ``main.tcl`` sources them.
_SOURCED_FILES = (
    "definitions.tcl",
    "materials.tcl",
    "sections.tcl",
    "nodes.tcl",
    "RCJointModel3D.tcl",
    "elements.tcl",
    "analysis_steps.tcl",
)


def build_frame(tcl_dir, ops=None) -> dict:
    """Build a G+4 frame (bare or infilled) in the current OpenSees domain.

    Replays every sourced model file (materials, sections, nodes, the
    ``RCJointModel3D`` rigid joints, elements) plus the constraints, gravity
    ``eleLoad`` pattern and Rayleigh damping from ``analysis_steps.tcl``.  The
    same replay builds the bare frame and the infilled variants — the infilled
    ``materials.tcl`` adds the 12 ``Pinching4`` diagonal-strut materials and the
    ``elements.tcl`` adds the 380 ``truss`` struts (the STKO node numbering
    differs per archetype, so each model is built from its own directory).  The
    gravity pattern is defined but inert until an analysis run, so this builder
    serves both the modal check and the static/transient drivers.

    This is the **reference transcription**, not the toolkit-under-test path.
    The published model is a STKO-generated Tcl export (not a SAP2000
    ``.s2k``/``.e2k``), and it uses components the SAP-based
    Preprocessor/AnalysisBuilder pipeline does not model — the
    ``RCJointModel3D`` rigid panel-zone procedure, the deprecated
    ``ModIMKPeakOriented`` 24-argument hinge, and the ``Pinching4`` masonry
    struts.  Routing this model through the pipeline would first require a
    SAP-model reconstruction plus those model-layer extensions; the pipeline
    itself is exercised by the SAC / IK-2005 / Scott–Fenves benchmarks.

    Args:
        tcl_dir: Path to a model directory (``G+4 Bare Frame``, ``G+4 Infilled
            Frame/AAC Block Infill/Full``, or ``…/Fly Ash Brick Infill/Full``).
        ops: The ``openseespy.opensees`` module.  Imported lazily when ``None``.

    Returns:
        A ``dict`` of per-file element/node counts for the build smoke test.
    """
    if ops is None:
        import openseespy.opensees as ops

    ops.wipe()
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    stats: dict = {}
    tcl_dir = Path(tcl_dir)
    for fname in _SOURCED_FILES:
        path = tcl_dir / fname
        if not path.exists():
            raise FileNotFoundError(f"missing model file: {path}")
        _replay(ops, path.read_text(), fname, stats)
    return stats


# ── Legacy aliases ──
build_bare_frame = build_frame  # pre-strut name; kept for callers/tests


def modal_periods(tcl_dir, n_modes: int = 6) -> list[float]:
    """Build the bare frame and return its first ``n_modes`` periods (s).

    The modal check uses the initial (elastic) tangent stiffness, so it runs
    without the gravity analysis; the committed DesignSafe periods are the
    comparison target.  This is the reference Tcl-transcription driver (raw
    ``ops``), not the toolkit Preprocessor/AnalysisBuilder pipeline — see
    :func:`build_frame`.
    """
    import math

    import openseespy.opensees as ops

    build_frame(tcl_dir, ops=ops)
    eigenvals = ops.eigen(n_modes)
    return [2.0 * math.pi / math.sqrt(max(ev, 1e-30)) for ev in eigenvals]


# ═══════════════════════════════════════════════════════════════
# Ground motions + transient (NLTHA)
# ═══════════════════════════════════════════════════════════════

#: g → mm/s² scale factor for the ground-motion records (they are in units of g).
_G_TO_MM_S2 = 9810.0


def _read_gm_pair(gm_dir, pair_id: int) -> tuple[float, float, float, str, str]:
    """Read one ground-motion pair's (dtx, dty, duration, x_file, y_file).

    The dataset stores 80 components (40 pairs) with metadata in
    ``GroundMotionInfo/{GMFileNames,GMTimeSteps,GMNumPoints}.txt``; pair ``p``
    uses components ``2p`` and ``2p+1`` (1-based names).  The two components may
    have different sample intervals, so each is returned separately; callers use
    ``min(dtx, dty)`` as the integration interval.
    """
    gm_dir = Path(gm_dir)
    info = gm_dir / "GroundMotionInfo"
    names = (info / "GMFileNames.txt").read_text().split()
    dts = [float(x) for x in (info / "GMTimeSteps.txt").read_text().split()]
    npts = [int(x) for x in (info / "GMNumPoints.txt").read_text().split()]
    xi, yi = 2 * pair_id, 2 * pair_id + 1
    dtx, dty = dts[xi], dts[yi]
    nx, ny = npts[xi], npts[yi]
    duration = max(dtx * nx, dty * ny)
    x_file = str(gm_dir / "histories" / f"{names[xi]}.txt")
    y_file = str(gm_dir / "histories" / f"{names[yi]}.txt")
    return dtx, dty, duration, x_file, y_file


#: Adaptive time-stepping parameters (from the dataset's ``analysis_steps.tcl``).
_ADAPTIVE_PARAMS = {
    "max_factor": 1.0,
    "min_factor": 1e-6,
    "max_factor_increment": 1.5,
    "min_factor_increment": 1e-6,
    "max_iter": 200,
    "desired_iter": 100,
}


def _run_adaptive(ops, duration: float, dt: float, max_steps=None) -> tuple[int, int, float]:
    """Run the adaptive KrylovNewton transient loop (the dataset's algorithm).

    Starts at the GM's native ``dt`` and only *shrinks* the time step (factor ≤
    1) when a step converges slowly or fails, targeting ~100 iterations per
    step.  Returns ``(ok, n_steps_done, t_end)`` where ``n_steps_done`` counts
    only the converged steps (the recorder row count) and ``t_end`` is the final
    simulation time.
    """
    p = _ADAPTIVE_PARAMS
    time_tolerance = abs(dt) * 1e-8

    factor = 1.0
    time = 0.0
    ok = 0
    n_done = 0
    while abs(time) < abs(duration):
        if max_steps is not None and n_done >= max_steps:
            break
        time_increment = dt * factor
        if abs(time + time_increment) > abs(duration) - time_tolerance:
            time_increment = duration - time
        ok = ops.analyze(1, time_increment)
        if ok == 0:
            num_iter = ops.testIter()
            factor_increment = min(p["max_factor_increment"], p["desired_iter"] / max(num_iter, 1))
            factor = min(p["max_factor"], factor * factor_increment)
            time += time_increment
            n_done += 1
        else:
            factor_increment = max(p["min_factor_increment"], p["desired_iter"] / p["max_iter"])
            factor *= factor_increment
            if factor < p["min_factor"]:
                break
    return ok, n_done, time


def _parse_analysis_steps(tcl_dir) -> tuple[tuple[float, float, float, float], tuple[int, ...]]:
    """Parse the Rayleigh coefficients and Drift-recorder node chain.

    Both are model-specific — the STKO node numbering and the infill stiffness
    change them across the bare/infilled archetypes — so ``run_nltha`` reads
    them from the model's own ``analysis_steps.tcl`` rather than hardcoding the
    bare-frame values.  Returns ``(rayleigh, drift_nodes)`` where ``drift_nodes``
    is the six-node chain behind the ``recorder Drift … -iNode … -jNode …``
    command (base … roof of one column line).
    """
    text = (Path(tcl_dir) / "analysis_steps.tcl").read_text().replace("\\\n", " ")
    rayleigh = None
    drift_nodes = None
    for line in text.splitlines():
        tokens = line.split()
        if not tokens:
            continue
        if tokens[0] == "rayleigh" and rayleigh is None:
            rayleigh = tuple(float(t) for t in tokens[1:5])
        elif (
            "recorder" in tokens
            and "Drift" in tokens
            and "-iNode" in tokens
            and drift_nodes is None
        ):
            i = tokens.index("-iNode")
            j = tokens.index("-jNode")
            i_nodes = tokens[i + 1 : j]
            drift_nodes = (*(int(t) for t in i_nodes), int(tokens[j + len(i_nodes)]))
    if rayleigh is None or drift_nodes is None:
        raise ValueError(f"could not parse Rayleigh/Drift from {tcl_dir}/analysis_steps.tcl")
    return rayleigh, drift_nodes


def run_nltha(
    tcl_dir, gm_dir, pair_id: int, n_steps=None, out_dir=None, adaptive: bool = True
) -> dict:
    """Run one ground-motion-pair transient on a G+4 frame (bare or infilled).

    Builds the model, runs gravity, applies the bi-directional excitation
    (``timeSeries Path`` in units of g × 9810 → mm/s², ``UniformExcitation`` in
    DOF 1 and 2 — each component uses its own sample interval, and their
    minimum is the integration step) and integrates with Newmark γ=½ β=¼ +
    KrylovNewton.  By default the dataset's adaptive time-stepping loop is used
    (shrink ``dt`` on slow/failed steps); pass ``adaptive=False`` for fixed
    ``dt``.  The Rayleigh coefficients and the Drift-recorder node chain are
    read from the model's ``analysis_steps.tcl`` (they differ across
    archetypes).  Records ``DISPX`` / ``DISPY`` and the drift node
    displacements, returning their peaks.

    Like :func:`build_frame`, this is the reference Tcl-transcription driver
    (raw ``ops`` analysis), not the toolkit Preprocessor/AnalysisBuilder
    pipeline — see that function's docstring for why.

    Args:
        tcl_dir: A ``G+4 …`` model directory (bare or one of the infilled dirs).
        gm_dir: The ground-motion directory (the ``2475`` folder).
        pair_id: 0-based ground-motion pair index (0..39).
        n_steps: Cap the number of converged transient steps (``None`` = full
            record).
        out_dir: Directory for the recorder files (a temp dir when ``None``).
        adaptive: Use the adaptive time-stepping loop (default) or fixed ``dt``.

    Returns:
        ``{"ok", "dt", "dtx", "dty", "duration", "t_end", "n_steps",
        "peak_disp_x", "peak_disp_y", "peak_drift_x", "peak_drift_y",
        "dispx_file", "dispy_file"}`` — ``dt`` is the integration interval
        (``min(dtx, dty)``), ``t_end`` the actual simulated endpoint, ``n_steps``
        the number of *completed* transient steps, and the peaks are length-5
        lists over the five floor-master nodes / levels.
    """
    import math as _math
    import tempfile

    import openseespy.opensees as ops

    out_dir = Path(out_dir) if out_dir else Path(tempfile.mkdtemp())
    build_frame(tcl_dir, ops=ops)
    rayleigh, drift_nodes = _parse_analysis_steps(tcl_dir)

    # ── Gravity ──
    ops.constraints("Penalty", 1e13, 1e13)
    ops.numberer("RCM")
    ops.system("UmfPack")
    ops.test("NormDispIncr", 0.001, 100)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 0.1)
    ops.analysis("Static")
    for _ in range(10):
        if ops.analyze(1) != 0:
            raise RuntimeError("gravity analysis failed to converge before loadConst")
    ops.loadConst("-time", 0.0)

    # ── Ground motion ──
    dtx, dty, duration, x_file, y_file = _read_gm_pair(gm_dir, pair_id)
    dt = min(dtx, dty)
    ops.timeSeries("Path", 100, "-dt", dtx, "-filePath", x_file, "-factor", _G_TO_MM_S2)
    ops.timeSeries("Path", 101, "-dt", dty, "-filePath", y_file, "-factor", _G_TO_MM_S2)
    ops.pattern("UniformExcitation", 200, 1, "-accel", 100)  # X
    ops.pattern("UniformExcitation", 201, 2, "-accel", 101)  # Y
    ops.rayleigh(*rayleigh)

    # ── Transient ──
    ops.wipeAnalysis()
    ops.constraints("Penalty", 1e13, 1e13)
    ops.numberer("RCM")
    ops.system("UmfPack")
    ops.test("NormDispIncr", 0.001, 100)
    ops.algorithm("KrylovNewton")
    ops.integrator("Newmark", 0.5, 0.25)
    ops.analysis("Transient")
    dispx_file = str(out_dir / f"DISPX_{pair_id}.txt")
    dispy_file = str(out_dir / f"DISPY_{pair_id}.txt")
    ops.recorder("Node", "-file", dispx_file, "-time", "-node", 1, 2, 3, 4, 5, "-dof", 1, "disp")
    ops.recorder("Node", "-file", dispy_file, "-time", "-node", 1, 2, 3, 4, 5, "-dof", 2, "disp")
    # Interstory drift is computed in post-processing from the column-node
    # displacements (the OpenSeesPy `recorder('Drift', …)` command has a broken
    # `-jNode` parser, so we record the six column nodes and divide ourselves).
    # `drift_nodes` is parsed from the model's Drift recorder (model-specific).
    drift_x_file = str(out_dir / f"DriftDispX_{pair_id}.txt")
    drift_y_file = str(out_dir / f"DriftDispY_{pair_id}.txt")
    ops.recorder("Node", "-file", drift_x_file, "-time", "-node", *drift_nodes, "-dof", 1, "disp")
    ops.recorder("Node", "-file", drift_y_file, "-time", "-node", *drift_nodes, "-dof", 2, "disp")

    if adaptive:
        ok, n_run, t_end = _run_adaptive(ops, duration, dt, max_steps=n_steps)
    else:
        n_total = int(_math.floor(duration / dt))
        n_requested = min(n_total, n_steps) if n_steps else n_total
        ok = 0
        n_run = 0
        for _ in range(n_requested):
            ok = ops.analyze(1, dt)
            if ok != 0:
                break
            n_run += 1
        t_end = n_run * dt

    def _peak(path: str, time_col: bool) -> list[float]:
        import numpy as _np

        data = _np.loadtxt(path)
        if data.ndim == 1:
            data = data.reshape(1, -1)
        start = 1 if time_col else 0
        return [_np.abs(data[:, i]).max() for i in range(start, data.shape[1])]

    def _drift_peak(path: str) -> list[float]:
        import numpy as _np

        data = _np.loadtxt(path)  # columns: time + one per drift node
        if data.ndim == 1:
            data = data.reshape(1, -1)
        z = [ops.nodeCoord(n)[2] for n in drift_nodes]
        peaks = []
        for k in range(len(drift_nodes) - 1):
            height = z[k + 1] - z[k]
            drift = (data[:, k + 2] - data[:, k + 1]) / height
            peaks.append(_np.abs(drift).max())
        return peaks

    return {
        "ok": ok,
        "dt": dt,
        "dtx": dtx,
        "dty": dty,
        "duration": duration,
        "t_end": t_end,
        "n_steps": n_run,
        "peak_disp_x": _peak(dispx_file, True),
        "peak_disp_y": _peak(dispy_file, True),
        "peak_drift_x": _drift_peak(drift_x_file),
        "peak_drift_y": _drift_peak(drift_y_file),
        "dispx_file": dispx_file,
        "dispy_file": dispy_file,
    }


# ═══════════════════════════════════════════════════════════════
# Pushover
# ═══════════════════════════════════════════════════════════════


def run_pushover(
    tcl_dir,
    control_node: int = 5,
    control_dof: int = 1,
    max_drift: float = 0.05,
    n_steps: int = 300,
    max_base_shear: float = 6.0e6,
) -> dict:
    """Run a load-controlled pushover on the bare frame.

    Gravity is applied first, then an inverted-triangular lateral load pattern
    (proportional to floor height, unit total) is ramped up monotonically with
    ``LoadControl`` while the roof drift is recorded.  The base shear is the
    applied lateral force (= load factor × 1 N), so no reaction query is
    needed.  This is the reference Tcl-transcription driver (raw ``ops``), not
    the toolkit Preprocessor/AnalysisBuilder pipeline — see :func:`build_frame`.

    Args:
        tcl_dir: The ``G+4 Bare Frame`` model directory.
        control_node: Roof-master node whose drift is recorded (node 5).
        control_dof: DOF pushed (1 = X, 2 = Y).
        max_drift: Stop early if this roof drift is reached.
        n_steps: Number of load increments.
        max_base_shear: Stop early if this base shear (N) is reached.

    Returns:
        ``{"ok", "drift", "base_shear"}`` — ``drift`` is the roof drift
        (fraction) and ``base_shear`` the applied base shear (N) at each step.
    """
    import openseespy.opensees as ops

    build_frame(tcl_dir, ops=ops)

    # ── Gravity ──
    ops.constraints("Penalty", 1e13, 1e13)
    ops.numberer("RCM")
    ops.system("UmfPack")
    ops.test("NormDispIncr", 0.001, 100)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 0.1)
    ops.analysis("Static")
    for _ in range(10):
        if ops.analyze(1) != 0:
            raise RuntimeError("gravity analysis failed to converge before loadConst")
    ops.loadConst("-time", 0.0)

    # ── Inverted-triangular lateral pattern (unit total load) ──
    floor_nodes = (1, 2, 3, 4, 5)  # the five rigid-diaphragm masters
    heights = [ops.nodeCoord(n)[2] for n in floor_nodes]
    total_h = sum(heights)
    ops.timeSeries("Linear", 98)
    ops.pattern("Plain", 98, 98)
    for n, h in zip(floor_nodes, heights):
        f = h / total_h
        ops.load(n, *([f if i == control_dof - 1 else 0.0 for i in range(6)]))

    ops.wipeAnalysis()
    ops.constraints("Penalty", 1e13, 1e13)
    ops.numberer("RCM")
    ops.system("UmfPack")
    ops.test("NormDispIncr", 0.001, 100)
    ops.algorithm("Newton")
    load_incr = max_base_shear / n_steps
    ops.integrator("LoadControl", load_incr)
    ops.analysis("Static")

    height = ops.nodeCoord(control_node)[2]
    drift: list[float] = []
    base_shear: list[float] = []
    ok = 0
    for step in range(1, n_steps + 1):
        ok = ops.analyze(1)
        if ok != 0:
            break
        roof_disp = ops.nodeDisp(control_node)[control_dof - 1]
        drift.append(roof_disp / height)
        base_shear.append(step * load_incr)
        if abs(roof_disp) / height >= max_drift:
            break
    return {"ok": ok, "drift": drift, "base_shear": base_shear}


# ═══════════════════════════════════════════════════════════════
# 40-pair NLTHA matrix runner
# ═══════════════════════════════════════════════════════════════


def _missing_gm_files(gm_dir) -> list[int]:
    """Return the GM record numbers (``1`` … ``80``) absent from ``histories/``.

    Each of the three G+4 ``2475`` folders is missing a different subset of the
    80 components, and — critically — the records *differ* across the folders
    (same file name, different earthquake/scaling), so a missing record cannot
    be reconstructed by copying from another folder.  The matrix runner skips a
    pair whose component file is absent rather than substituting a wrong record.
    """
    hist = Path(gm_dir) / "histories"
    return [i for i in range(1, 81) if not (hist / f"{i}.txt").exists()]


#: Committed response files → (result key suffix, has-time-column).
_RESPONSE_SPEC = (
    ("disp_x", "DISPX", True),
    ("disp_y", "DISPY", True),
    ("drift_x", "DriftX", False),
    ("drift_y", "DriftY", False),
)


def _committed_peak(path, time_col: bool, t_end=None, ref_time_path=None) -> list[float]:
    """Peak of a committed response, aligned to the simulated time window.

    Slices the committed history to the same physical time window as the
    simulated run (``t_end``) on its own time column when present.  Responses
    without a time column (the Drift files) are sliced by row count, taken from
    a companion reference time grid (the DISPX/DISPY file that shares the same
    reference sampling).
    """
    import numpy as _np

    data = _np.loadtxt(path)
    if data.ndim == 1:
        data = data.reshape(1, -1)
    n_cols = data.shape[1]
    if t_end is not None:
        if time_col:
            data = data[data[:, 0] <= t_end]
        elif ref_time_path is not None:
            times = _np.loadtxt(ref_time_path)[:, 0]
            n_rows = int(_np.searchsorted(times, t_end, side="right"))
            data = data[:n_rows]
    start = 1 if time_col else 0
    if data.shape[0] == 0:
        return [0.0] * (n_cols - start)
    return [_np.abs(data[:, i]).max() for i in range(start, n_cols)]


def _max_rel_error(mine, ref) -> float:
    return max(abs(m - r) / max(r, 1e-12) for m, r in zip(mine, ref))


#: Companion reference time grid for the timestamp-less Drift responses — the
#: DISPX/DISPY file from the same simulation, whose time column is the grid the
#: drift rows sit on.
_DRIFT_TIME_GRID = {"drift_x": "DISPX", "drift_y": "DISPY"}


def _peak_errors(resp_dir, pair, res) -> dict:
    """Compare the simulated peaks in ``res`` to the committed responses.

    Each committed history is aligned to the simulated run's physical time
    window (``res["t_end"]``); the timestamp-less Drift files are aligned via
    their companion DISPX/DISPY reference time grid.
    """
    errors = {}
    for key, fname, tcol in _RESPONSE_SPEC:
        ref_path = resp_dir / f"{fname}_{pair}.txt"
        if ref_path.exists():
            ref_time_path = None
            if not tcol:
                ref_time_path = resp_dir / f"{_DRIFT_TIME_GRID[key]}_{pair}.txt"
                if not ref_time_path.exists():
                    # The timestamp-less Drift history cannot be aligned to the
                    # simulated time window without its companion DISPX/DISPY
                    # reference time grid — leave the comparison unavailable
                    # rather than raising on the missing grid file.
                    errors[f"{key}_max_rel_err"] = None
                    continue
            ref = _committed_peak(ref_path, tcol, res["t_end"], ref_time_path)
            errors[f"{key}_max_rel_err"] = _max_rel_error(res[f"peak_{key}"], ref)
        else:
            errors[f"{key}_max_rel_err"] = None
    return errors


def _run_pair_worker(args):
    """One matrix worker (module-level for the process pool)."""
    tcl_dir, gm_dir, pair_id, n_steps = args
    return pair_id, run_nltha(str(tcl_dir), str(gm_dir), pair_id, n_steps=n_steps)


def run_matrix(
    tcl_dir,
    gm_dir,
    resp_dir,
    n_procs: int = 4,
    pairs=None,
    n_steps=None,
    out_dir=None,
) -> dict:
    """Run the NLTHA matrix over ``pairs`` in parallel; compare peaks vs committed.

    Each pair runs ``run_nltha`` in its own process (OpenSeesPy is single-
    threaded, so this is the only way to parallelise).  The per-pair peak
    comparison against the committed ``DISPX/DISPY/DriftX/DriftY`` files is
    then aggregated into a summary (optionally written as JSON).  A pair whose
    ground-motion component file is absent from ``gm_dir`` is skipped (the
    records differ across the dataset's folders, so they are not back-filled).

    Args:
        tcl_dir: The model directory (``G+4 Bare Frame`` or an infilled dir).
        gm_dir: The ground-motion directory (the ``2475`` folder).
        resp_dir: The committed-responses directory (``Responsse at MCE/…/2475``).
        n_procs: Number of parallel worker processes.
        pairs: Pair indices to run (default: all 0..39).
        n_steps: Cap steps per pair (``None`` = full record).
        out_dir: Write ``designsafe_matrix.json`` here when given.

    Returns:
        A summary dict ``{"n_pairs", "n_skipped", "n_converged",
        "overall_max_rel_err", "pairs": [{pair, ok, n_steps, …_max_rel_err}, …]}``.
    """
    import json
    import multiprocessing as _mp
    from concurrent.futures import ProcessPoolExecutor

    pairs = list(pairs) if pairs is not None else list(range(40))
    missing = set(_missing_gm_files(gm_dir))
    runnable = [p for p in pairs if (2 * p + 1) not in missing and (2 * p + 2) not in missing]
    skipped = [p for p in pairs if p not in runnable]
    tcl_dir, gm_dir, resp_dir = Path(tcl_dir), Path(gm_dir), Path(resp_dir)

    ctx = _mp.get_context("spawn")
    with ProcessPoolExecutor(max_workers=n_procs, mp_context=ctx) as ex:
        results = dict(
            ex.map(_run_pair_worker, [(str(tcl_dir), str(gm_dir), p, n_steps) for p in runnable])
        )

    rows = []
    for p in runnable:
        res = results[p]
        row = {"pair": p, "ok": res["ok"], "n_steps": res["n_steps"]}
        row.update(_peak_errors(resp_dir, p, res))
        rows.append(row)

    n_converged = sum(1 for r in rows if r["ok"] == 0)
    overall = {}
    for key, _, _ in _RESPONSE_SPEC:
        errs = [r[f"{key}_max_rel_err"] for r in rows if r[f"{key}_max_rel_err"] is not None]
        overall[f"{key}_max_rel_err"] = max(errs) if errs else None
    summary = {
        "n_pairs": len(rows),
        "n_skipped": skipped,
        "n_converged": n_converged,
        "overall_max_rel_err": overall,
        "pairs": rows,
    }
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "designsafe_matrix.json").write_text(json.dumps(summary, indent=2))
    return summary


# ═══════════════════════════════════════════════════════════════
# Validation manifest (read by papers/designsafe_rc_frame.qmd)
# ═══════════════════════════════════════════════════════════════

#: The four transcribed G+4 archetypes → (model, GM, response) dirs relative to
#: the ``Model--opensees-model-data`` root.  The fly-ash Full archetype is
#: omitted because its ``materials.tcl`` is missing from the dataset.
_ARCHETYPES = {
    "bare": (
        "data/G+4 Bare Frame",
        "Input--ground-motions/data/Ground Motions at MCE/G+4 Bare Frame/2475",
        "Input--ground-motions/Output--responses-at-maximum-considered-earthquake/data/Responsse at MCE/G +4 Bare Frame/2475",
    ),
    "aac_full": (
        "data/G+4 Infilled Frame/AAC Block Infill/Full",
        "Input--ground-motions/data/Ground Motions at MCE/G+4 Infilled Frame/Full/2475",
        "Input--ground-motions/Output--responses-at-maximum-considered-earthquake/data/Responsse at MCE/G + 4 Infilled Frame/AAC Block/Fully Infilled/2475",
    ),
    "aac_pilotis": (
        "data/G+4 Infilled Frame/AAC Block Infill/Pilotis",
        "Input--ground-motions/data/Ground Motions at MCE/G+4 Infilled Frame/Pilotis/2475",
        "Input--ground-motions/Output--responses-at-maximum-considered-earthquake/data/Responsse at MCE/G + 4 Infilled Frame/AAC Block/Pilotis/2475",
    ),
    "flyash_pilotis": (
        "data/G+4 Infilled Frame/Fly Ash Brick Infill/Pilotis",
        "Input--ground-motions/data/Ground Motions at MCE/G+4 Infilled Frame/Pilotis/2475",
        "Input--ground-motions/Output--responses-at-maximum-considered-earthquake/data/Responsse at MCE/G + 4 Infilled Frame/Fly Ash Brick/Pilotis/2475",
    ),
}

#: A ground-motion pair whose both component files exist, per archetype.
_VALIDATION_PAIR = {"bare": 0, "aac_full": 1, "aac_pilotis": 0, "flyash_pilotis": 0}

#: The three G+4 ground-motion ``2475`` folders (for the availability table).
_GM_FOLDERS = {
    "bare": "Input--ground-motions/data/Ground Motions at MCE/G+4 Bare Frame/2475",
    "full": "Input--ground-motions/data/Ground Motions at MCE/G+4 Infilled Frame/Full/2475",
    "pilotis": "Input--ground-motions/data/Ground Motions at MCE/G+4 Infilled Frame/Pilotis/2475",
}


def write_manifest(ds_root, out_dir, n_steps: int = 200) -> dict:
    """Run the short-slice NLTHA validation and write ``designsafe_metrics.json``.

    Builds each transcribed archetype (recording the element census), runs a
    short slice of one complete ground-motion pair, compares the ``DISPX`` /
    ``DISPY`` / ``DriftX`` / ``DriftY`` peaks against the committed responses,
    and records the per-folder ground-motion availability.  The JSON is read by
    ``papers/designsafe_rc_frame.qmd``.

    Args:
        ds_root: The dataset ``Model--opensees-model-data`` folder.
        out_dir: Directory for ``designsafe_metrics.json``.
        n_steps: Transient steps per archetype (``None`` = full record).

    Returns:
        The manifest dict (also written to ``out_dir/designsafe_metrics.json``).
    """
    import json

    ds_root = Path(ds_root)
    manifest = {"archetypes": {}, "ground_motions": {}}
    for key, (tcl_rel, gm_rel, resp_rel) in _ARCHETYPES.items():
        tcl_dir, gm_dir, resp_dir = ds_root / tcl_rel, ds_root / gm_rel, ds_root / resp_rel
        stats = build_frame(tcl_dir)
        pair = _VALIDATION_PAIR[key]
        res = run_nltha(str(tcl_dir), str(gm_dir), pair, n_steps=n_steps)
        errors = _peak_errors(resp_dir, pair, res)
        manifest["archetypes"][key] = {
            "model_dir": tcl_rel,
            "pair": pair,
            "ok": res["ok"],
            "n_steps": res["n_steps"],
            "census": dict(stats),
            "errors": errors,
        }
    for key, gm_rel in _GM_FOLDERS.items():
        missing = _missing_gm_files(ds_root / gm_rel)
        manifest["ground_motions"][key] = {
            "missing_files": missing,
            "missing_pairs": sorted({(f - 1) // 2 for f in missing}),
        }
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "designsafe_metrics.json").write_text(json.dumps(manifest, indent=2))
    return manifest
