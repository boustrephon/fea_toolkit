"""Runtime helpers for the PyNite backend.

* :func:`pynite_available` — can *this* interpreter import ``Pynite``?
* :func:`pynite_unsupported` — the reasons PyNite cannot faithfully model a
  given mesh / model (empty = it can).
* :func:`resolve_backend` — resolve an ``"auto"`` / ``"opensees"`` / ``"pynite"``
  request to the engine that will actually run, falling back when the preferred
  engine is absent and refusing PyNite when it cannot model the model.
"""

from __future__ import annotations

__all__ = ["pynite_available", "pynite_unsupported", "resolve_backend"]

_BACKENDS = ("auto", "opensees", "pynite")


def pynite_available() -> bool:
    """Return True when PyNiteFEA (``import Pynite``) is available here."""
    try:
        import Pynite  # noqa: F401

        return True
    except Exception:
        return False


def pynite_unsupported(mesh_model=None, md=None) -> list[str]:
    """Reasons PyNite cannot faithfully model this model (empty = it can).

    The PyNite backend maps frames, quads (4-node shells) and nodal springs, but
    has no primitive for the modelling specs below — a member end offset, a wall
    macro-element, a panel-zone spring, a rigid diaphragm, a joint constraint or
    a triangular area would be *silently dropped*, so they are reported here and
    the backend is refused instead.

    Args:
        mesh_model: Preprocessed :class:`~fea_toolkit.model.mesh_model.MeshModel`,
            or ``None`` (no mesh — capability is then unknown and treated as ok).
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`, or ``None``.

    Returns:
        A list of human-readable reasons (possibly empty).
    """
    reasons: list[str] = []
    if mesh_model is None:
        return reasons
    if getattr(mesh_model, "offset_rigid_links", None) or getattr(
        mesh_model, "frame_end_offsets", None
    ):
        # Both representations are effective member end offsets (the
        # ``jntOffset`` representation lives in ``frame_end_offsets``), and
        # ``PyniteBuilder`` applies neither.
        reasons.append("member end offsets")
    if getattr(mesh_model, "wall_elements", None):
        reasons.append("shear wall macro-elements")
    if getattr(mesh_model, "panel_zones", None):
        reasons.append("panel-zone springs")
    if getattr(mesh_model, "diaphragm_levels", None):
        reasons.append("rigid diaphragms")
    loads_only = set(getattr(mesh_model, "loads_only_area_ids", set()))
    for aid, area in getattr(mesh_model, "area_elements", {}).items():
        if aid in loads_only:
            # Loads-only panels are never mapped to a PyNite quad (see
            # ``PyniteBuilder._add_quads``), so they cannot be flagged.
            continue
        if (
            getattr(area, "inactive", False)
            or getattr(area, "opening", False)
            or getattr(area, "null", False)
        ):
            continue
        if len(getattr(area, "node_ids", ())) == 3:
            reasons.append("triangular area elements")
            break
    if md is not None and getattr(md, "constraints", None):
        reasons.append("joint constraints")
    return reasons


def resolve_backend(requested: str = "auto", *, mesh_model=None, md=None) -> str:
    """Resolve an analysis-backend request to ``"opensees"`` or ``"pynite"``.

    * ``"auto"`` prefers OpenSees (in-process); it falls back to PyNite when
      PyNite is importable, OpenSees is not, **and** PyNite can model the mesh
      (see :func:`pynite_unsupported`).  When neither applies it still resolves
      to ``"opensees"`` — the OpenSees verb may then run out-of-process via its
      configured delegate interpreter.
    * ``"opensees"`` always resolves to ``"opensees"`` (its in-process /
      out-of-process split is the verb's own concern).
    * ``"pynite"`` raises :class:`RuntimeError` when PyNiteFEA is not installed,
      or when it cannot model the mesh (with the reasons).

    Args:
        requested: ``"auto"``, ``"opensees"`` or ``"pynite"``.
        mesh_model: Optional preprocessed ``MeshModel`` for the capability check.
        md: Optional parsed ``SAPModelData`` for the capability check.

    Returns:
        ``"opensees"`` or ``"pynite"``.

    Raises:
        ValueError: If *requested* is not a known backend.
        RuntimeError: If *requested* is ``"pynite"`` and PyNiteFEA is absent or
            cannot model the mesh.
    """
    if requested not in _BACKENDS:
        raise ValueError(f"backend must be one of {_BACKENDS} (got {requested!r})")
    if requested == "pynite":
        if not pynite_available():
            raise RuntimeError(
                "backend 'pynite' requested but PyNiteFEA is not installed — "
                "pip install -e '.[pynite]'"
            )
        unsupported = pynite_unsupported(mesh_model, md)
        if unsupported:
            raise RuntimeError("PyNite cannot solve this model: " + "; ".join(unsupported) + ".")
        return "pynite"
    if requested == "auto":
        from ..opensees.runtime import opensees_available

        if (
            not opensees_available()
            and pynite_available()
            and not pynite_unsupported(mesh_model, md)
        ):
            return "pynite"
    return "opensees"
