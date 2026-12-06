"""Send a PyNite model into fea-gui and view its geometry.

A PyNite user can author a model with PyNite's own API, import it into a
fea_toolkit :class:`~fea_toolkit.model.mesh_model.MeshModel`, and run analyses
through the PyNite backend (no OpenSees needed).  The results are printed to
stdout; the fea-gui window shows the imported geometry only — the analysis menu
entries are disabled, because they need a parsed SAP2000 model (a
``SAPModelData``) to preprocess, not a ``MeshModel``.

Usage::

    python examples/pynite_gui.py            # print results, then open fea-gui
    python examples/pynite_gui.py --no-gui   # just print results (headless)

Requires PyNiteFEA (``pip install -e ".[pynite]"``); the GUI window also needs
the ``[gui]`` extra (PySide6 / pyvistaqt).
"""

from __future__ import annotations

import argparse
import sys


def build_pynite_frame():
    """Author a two-column, one-beam steel portal frame in PyNite (Y-up)."""
    from Pynite import FEModel3D

    model = FEModel3D()
    # Nodes — PyNite is Y-up, so the "vertical" columns run along +Y.
    model.add_node("1", 0.0, 0.0, 0.0)
    model.add_node("2", 4.0, 0.0, 0.0)
    model.add_node("3", 0.0, 3.0, 0.0)
    model.add_node("4", 4.0, 3.0, 0.0)

    # Material (E, G, nu, rho=weight density, fy).
    model.add_material("Steel", 2.0e11, 7.7e10, 0.3, 7.85e4, 2.5e8)

    # Section (A, Iy=weak, Iz=strong, J).
    model.add_section("SEC1", 0.00509434, 7.6559e-6, 8.3935e-5, 2.0e-6)

    # Members: two columns + one beam.
    model.add_member("M1", "1", "3", "Steel", "SEC1")
    model.add_member("M2", "2", "4", "Steel", "SEC1")
    model.add_member("M3", "3", "4", "Steel", "SEC1")

    # Fixed bases.
    model.def_support("1", True, True, True, True, True, True)
    model.def_support("2", True, True, True, True, True, True)

    # A lateral load at the top-left joint (PyNite global +X), and self-weight
    # (downward = -Y in PyNite) as the mass source for modal analysis.
    model.add_node_load("3", "FX", 1.0e4, "LAT")
    model.add_member_self_weight("FY", -1.0, "DEAD")

    return model


def main(argv=None) -> int:
    args = _parse(argv)

    # ── 1. Author in PyNite, 2. import into fea_toolkit ─────────────
    py_model = build_pynite_frame()
    from fea_toolkit.pynite import import_femodel3d

    mesh = import_femodel3d(
        py_model,
        units={"F": "N", "L": "m", "T": "C"},
        # Name the section's shape; anything omitted here imports as "General".
        section_shapes={"SEC1": "I/Wide Flange"},
    )

    # ── 3. Run analyses through the PyNite backend (no OpenSees) ────
    from fea_toolkit.analysis import run_modal_analysis
    from fea_toolkit.pynite import run_static_pynite

    static = run_static_pynite(mesh, {"LAT": 1.0})
    # `backend="pynite"` is the one-spelling dispatcher over run_modal_pynite.
    modal = run_modal_analysis(mesh, n_modes=3, backend="pynite")

    print("Static displacement at node 3 (m):", static["nodal_displacements"]["3"])
    print("Base reaction at node 1 (N):", static["reactions"].get("1"))
    periods = modal.data["modal"]["periods"]
    print("Modal periods (s):", [round(t, 4) for t in periods])

    # ── 4. Open fea-gui on the imported model ──────────────────────
    if not args.no_gui:
        return _launch_gui(mesh)
    return 0


def _parse(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--no-gui", action="store_true", help="print results without opening the GUI")
    return p.parse_args(argv)


def _launch_gui(mesh) -> int:
    """Open the fea-gui window showing *mesh* (geometry) in 3-D.

    The window shows the imported geometry immediately.  It is geometry-only:
    the Analysis-menu entries stay greyed because they need a parsed SAP2000
    model (``SAPModelData``) to preprocess, and a ``MeshModel`` is already
    preprocessed.  Analysis results are printed to stdout by :func:`main`
    instead.
    """
    from qtpy.QtWidgets import QApplication

    from fea_toolkit.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([sys.argv[0]])
    window = MainWindow(model=mesh)
    window.resize(1200, 800)
    window.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
