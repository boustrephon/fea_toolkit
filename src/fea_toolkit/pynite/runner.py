"""Static runner for the PyNite backend.

Wraps :class:`~fea_toolkit.pynite.builder.PyniteBuilder` + PyNite's
``analyze_linear``, returning the same result shape as the OpenSees
``AnalysisBuilder.run_static_analysis`` so the two backends can be compared
directly (see ``docs/pynite_backend.md`` §5).
"""

from __future__ import annotations

from typing import Optional

from .builder import PyniteBuilder, from_pynite_point, from_pynite_vec6

__all__ = ["run_static_pynite"]


def run_static_pynite(
    mesh_model,
    pattern_scales: Optional[dict[str, float]] = None,
    config: Optional[dict] = None,
    log=None,
) -> dict:
    """Build the frozen ``MeshModel`` in PyNite and run a linear static solve.

    The requested load patterns are combined into a single PyNite load
    combination (named ``"PYNITE"``) and solved with ``analyze_linear``.
    Displacements and reactions are read back into the fea_toolkit Z-up frame,
    so the returned dict is directly comparable with
    ``AnalysisBuilder.run_static_analysis(pattern_scales=...)``.

    Args:
        mesh_model: Pre-processed topology from the Preprocessor.
        pattern_scales: Load-pattern name → factor (default: every pattern at
            1.0).  Combined into one superposition, so a single-pattern call
            reproduces a single OpenSees case.
        config: Optional builder-config dict forwarded to
            :class:`~fea_toolkit.pynite.builder.PyniteBuilder`.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog`.

    Returns:
        ``{"nodal_displacements": {node_id: [dx, dy, dz, rx, ry, rz]},
        "reactions": {node_id: {"fx", "fy", "fz", "mx", "my", "mz"}}}`` in
        model units and the fea_toolkit (Z-up) frame.

    Raises:
        ImportError: If PyNiteFEA is not installed (or Python < 3.11).
    """
    builder = PyniteBuilder(mesh_model, config=config, log=log)
    model = builder.build()

    if pattern_scales is None:
        pattern_scales = dict.fromkeys(mesh_model.load_patterns, 1.0)

    combo_name = "PYNITE"
    model.add_load_combo(combo_name, dict(pattern_scales))
    model.analyze_linear()

    displacements: dict[str, list[float]] = {}
    for nid, node in model.nodes.items():
        if combo_name not in node.DX:
            continue
        dx, dy, dz, rx, ry, rz = from_pynite_vec6(
            node.DX[combo_name],
            node.DY[combo_name],
            node.DZ[combo_name],
            node.RX[combo_name],
            node.RY[combo_name],
            node.RZ[combo_name],
        )
        displacements[nid] = [dx, dy, dz, rx, ry, rz]

    reactions: dict[str, dict[str, float]] = {}
    for nid in mesh_model.restraints:
        node = model.nodes.get(nid)
        if node is None or combo_name not in node.RxnFX:
            continue
        fx, fy, fz, mx, my, mz = from_pynite_vec6(
            node.RxnFX[combo_name],
            node.RxnFY[combo_name],
            node.RxnFZ[combo_name],
            node.RxnMX[combo_name],
            node.RxnMY[combo_name],
            node.RxnMZ[combo_name],
        )
        reactions[nid] = {"fx": fx, "fy": fy, "fz": fz, "mx": mx, "my": my, "mz": mz}

    return {"nodal_displacements": displacements, "reactions": reactions}


# ── Modal ──────────────────────────────────────────────────────────
# fea_toolkit (Z-up) mass direction → (PyNite nodal-load direction, PyNite
# mass_direction).  The load magnitude sign is irrelevant (PyNite takes abs),
# but the axis must match: our Z ↔ PyNite Y, our Y ↔ PyNite -Z, our X ↔ PyNite X.
_MASS_DIR_TO_PYNITE = {
    "X": ("FX", "X"),
    "Y": ("FZ", "Z"),
    "Z": ("FY", "Y"),
}


def run_modal_pynite(
    mesh_model,
    num_modes: int = 12,
    masses: Optional[dict[str, float]] = None,
    mass_direction: str = "X",
    gravity: Optional[float] = None,
    config: Optional[dict] = None,
    log=None,
) -> dict:
    """Build the frozen ``MeshModel`` in PyNite and run a modal (eigen) solve.

    Mass comes from **either** source, so they never double-count:

    * **member self-mass** (``masses=None``) — the builder's ``rho = unit_weight``
      gives PyNite a consistent member mass in all directions;
    * **lumped nodal mass** (``masses`` given) — PyNite's self-mass is zeroed
      (``ignore_self_mass``) and *masses* (``{node_id: mass}``, model mass units)
      is mapped to ``F = m·g`` nodal loads in *mass_direction*, which PyNite
      converts back to lumped translational mass (``node.M``, translation only)
      — the same diagonal mass OpenSees poses.

    Because PyNite's ``analyze_modal`` converts loads to mass in a *single*
    direction, a full three-direction mass is obtained by calling this once per
    direction (X/Y/Z) and merging — see ``docs/pynite_backend.md`` §5.

    Args:
        mesh_model: Pre-processed topology from the Preprocessor.
        num_modes: Number of modes to extract.
        masses: Optional lumped translational mass per node (model mass units),
            e.g. ``{node_id: m}`` from ``added_masses``.  ``None`` uses member
            self-mass only; when given, member self-mass is ignored so the two
            never double-count.
        mass_direction: Direction to lump *masses* into — ``"X"``, ``"Y"`` or
            ``"Z"`` in the fea_toolkit (Z-up) frame.  Default ``"X"``.
        gravity: Acceleration due to gravity; ``None`` derives it from the
            model's length unit via :func:`~fea_toolkit.utils.g_from_units`.
        config: Optional builder-config dict forwarded to
            :class:`~fea_toolkit.pynite.builder.PyniteBuilder`.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog`.

    Returns:
        ``{"periods": [...], "frequencies": [...], "eigenvalues": [...],
        "num_modes": int, "shapes": {mode: {node_id: (dx, dy, dz)}}}`` — the
        periods/frequencies in the model's own units (seconds / Hz), and shapes
        in the fea_toolkit (Z-up) frame.

    Raises:
        ImportError: If PyNiteFEA is not installed (or Python < 3.11).
        ValueError: If *mass_direction* is not one of X / Y / Z.
    """
    import math

    from ..utils import g_from_units

    direction = mass_direction.strip().upper()
    if direction not in _MASS_DIR_TO_PYNITE:
        raise ValueError(f"mass_direction must be X, Y or Z (got {mass_direction!r})")
    load_dir, pynite_dir = _MASS_DIR_TO_PYNITE[direction]

    if gravity is None:
        gravity = g_from_units(mesh_model.units)

    builder = PyniteBuilder(
        mesh_model, config={**(config or {}), "ignore_self_mass": bool(masses)}, log=log
    )
    model = builder.build()

    if masses:
        # Lumped-mass path: PyNite's self-mass is zeroed (ignore_self_mass) and
        # the lumped masses are fed as nodal loads, converted back by node.M().
        for nid, m in masses.items():
            if m:
                model.add_node_load(nid, load_dir, m * gravity, "MASS")
        model.add_load_combo("MASS", {"MASS": 1.0})
    else:
        # Self-mass path: a mass combo over the self-weight load cases (the
        # builder emits one per pattern with self_weight_factor != 0), which
        # PyNite's consistent_m() converts to member self-mass.
        sw_cases = {
            pname: 1.0
            for pname, lp in mesh_model.load_patterns.items()
            if getattr(lp, "self_weight_factor", 0.0) != 0.0
        }
        model.add_load_combo("MASS", sw_cases)

    model.analyze_modal(num_modes, "MASS", pynite_dir, gravity)

    frequencies = list(model.frequencies)
    periods = [1.0 / f for f in frequencies if f > 0.0]
    eigenvalues = [(2.0 * math.pi * f) ** 2 for f in frequencies if f > 0.0]

    shapes: dict[int, dict[str, tuple[float, float, float]]] = {}
    for i in range(len(frequencies)):
        combo = f"Mode {i + 1}"
        per_node: dict[str, tuple[float, float, float]] = {}
        for nid, node in model.nodes.items():
            if combo not in node.DX:
                continue
            dx, dy, dz = from_pynite_point(node.DX[combo], node.DY[combo], node.DZ[combo])
            per_node[nid] = (dx, dy, dz)
        shapes[i] = per_node

    return {
        "periods": periods,
        "frequencies": frequencies,
        "eigenvalues": eigenvalues,
        "num_modes": len(frequencies),
        "shapes": shapes,
    }
