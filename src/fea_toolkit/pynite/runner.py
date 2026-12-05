"""Static runner for the PyNite backend.

Wraps :class:`~fea_toolkit.pynite.builder.PyniteBuilder` + PyNite's
``analyze_linear``, returning the same result shape as the OpenSees
``AnalysisBuilder.run_static_analysis`` so the two backends can be compared
directly (see ``docs/pynite_backend.md`` §5).
"""

from __future__ import annotations

from typing import Optional

from .builder import PyniteBuilder, from_pynite_vec6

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
