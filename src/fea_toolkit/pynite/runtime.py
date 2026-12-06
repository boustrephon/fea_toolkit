"""Runtime helpers for the PyNite backend.

* :func:`pynite_available` — can *this* interpreter import ``Pynite``?
* :func:`pynite_unsupported` — the reasons PyNite cannot faithfully model a
  given mesh / model (empty = it can).
* :func:`resolve_backend` — resolve an ``"auto"`` / ``"opensees"`` / ``"pynite"``
  request to the engine that will actually run, falling back when the preferred
  engine is absent and refusing PyNite when it cannot model the model.
"""

from __future__ import annotations

from typing import Optional

__all__ = ["pynite_available", "pynite_unsupported", "resolve_backend"]

_BACKENDS = ("auto", "opensees", "pynite")


def _pynite_import_error() -> Optional[Exception]:
    """The exception raised by ``import Pynite``, or ``None`` when it imports.

    Kept separate from :func:`pynite_available` so ``resolve_backend`` can
    distinguish "PyNiteFEA itself is absent" from "PyNiteFEA is present but one
    of its dependencies failed to import".
    """
    try:
        import Pynite  # noqa: F401

        return None
    except Exception as exc:
        return exc


def pynite_available() -> bool:
    """Return True when PyNiteFEA (``import Pynite``) is available here."""
    return _pynite_import_error() is None


def pynite_unsupported(mesh_model=None, md=None, *, require_mass: bool = False) -> list[str]:
    """Reasons PyNite cannot faithfully model this model (empty = it can).

    The PyNite backend maps frames, quads (4-node shells) and nodal springs, but
    has no primitive for the modelling specs below — a member end offset, a wall
    macro-element, a panel-zone spring, a rigid diaphragm, a link element, a
    joint constraint, a triangular area, a per-frame/area gravity load, or
    (with ``require_mass``) authored nodal masses — would be *silently dropped*,
    so they are reported here and the backend is refused instead.

    Args:
        mesh_model: Preprocessed :class:`~fea_toolkit.model.mesh_model.MeshModel`,
            or ``None`` (no mesh — its capabilities are then unknown and treated
            as ok, but parsed ``md`` constraints are still checked).
        md: Parsed :class:`~fea_toolkit.model.sap_data.SAPModelData`, or ``None``.
        require_mass: When True, also refuse a model that authors nodal masses
            (``added_masses`` / ``added_rotational_masses``) — the PyNite modal
            backend derives member self-mass only and drops them, so a
            joint-mass-only model would return periods that ignore that mass.

    Returns:
        A list of human-readable reasons (possibly empty).
    """
    reasons: list[str] = []
    if md is not None and getattr(md, "constraints", None):
        # Parsed joint constraints are independent of the mesh — a parsed model
        # with constraints must be refused even when no mesh is supplied.
        reasons.append("joint constraints")
    if mesh_model is None:
        return reasons
    frame_end_offsets = getattr(mesh_model, "frame_end_offsets", None) or {}
    if getattr(mesh_model, "offset_rigid_links", None) or any(
        float(getattr(off, comp, 0.0) or 0.0) != 0.0
        for off in frame_end_offsets.values()
        for comp in ("end_i", "end_j", "off_y_i", "off_z_i", "off_y_j", "off_z_j")
    ):
        # Both representations are effective member end offsets (the
        # ``jntOffset`` representation lives in ``frame_end_offsets``), and
        # ``PyniteBuilder`` applies neither.  A frame-end-offset record whose
        # six components are all zero is inert and does not flag the backend.
        reasons.append("member end offsets")
    if getattr(mesh_model, "wall_elements", None):
        reasons.append("shear wall macro-elements")
    if getattr(mesh_model, "panel_zones", None):
        reasons.append("panel-zone springs")
    if getattr(mesh_model, "diaphragm_levels", None):
        reasons.append("rigid diaphragms")
    if getattr(mesh_model, "rigid_body_components", None):
        reasons.append("rigid-body constraints")
    if getattr(mesh_model, "links", None):
        reasons.append("link elements (isolators / connections)")
    loads_only = set(getattr(mesh_model, "loads_only_area_ids", set()))
    sections = getattr(mesh_model, "sections", None) or {}
    area_assignments = getattr(mesh_model, "area_assignments", None) or {}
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
        node_ids = getattr(area, "node_ids", ())
        if len(node_ids) == 3:
            reasons.append("triangular area elements")
            break
        if len(node_ids) == 4:
            sec = sections.get(area_assignments.get(aid, ""))
            if (
                sec is not None
                and str(getattr(sec, "shell_type", "") or "").strip().lower() == "membrane"
            ):
                reasons.append("membrane shell areas")
    # An ordinary (4-node) quad with shell pressure has no faithful PyNite
    # equivalent — the builder rejects it rather than silently dropping it.
    if any(
        not getattr(load, "to_frame", False) and getattr(load, "area_id", "") not in loads_only
        for load in (getattr(mesh_model, "area_uniform_loads", None) or [])
    ):
        reasons.append("shell pressure")

    # Per-frame and area gravity loads have no faithful PyNite equivalent (the
    # builder raises for them); report any assignment with a nonzero multiplier.
    # Load-pattern self-weight is *not* an excluded gravity-load assignment.
    def _nonzero_gravity(loads) -> bool:
        return any(
            float(getattr(load, f"multiplier_{axis}", 0.0) or 0.0) != 0.0
            for load in loads
            for axis in ("x", "y", "z")
        )

    if _nonzero_gravity(getattr(mesh_model, "frame_gravity_loads", None) or []):
        reasons.append("frame gravity loads")
    if _nonzero_gravity(getattr(mesh_model, "area_gravity_loads", None) or []):
        reasons.append("area gravity loads")

    if require_mass and (
        getattr(mesh_model, "added_masses", None)
        or getattr(mesh_model, "added_rotational_masses", None)
    ):
        reasons.append(
            "authored nodal masses (the PyNite modal backend derives member self-mass only)"
        )
    return reasons


def resolve_backend(
    requested: str = "auto", *, mesh_model=None, md=None, opensees_python=None, require_mass=False
) -> str:
    """Resolve an analysis-backend request to ``"opensees"`` or ``"pynite"``.

    * ``"auto"`` prefers OpenSees (in-process, or via the configured delegate
      interpreter *opensees_python* when it can run analyses); it falls back to
      PyNite when PyNite is importable, OpenSees is not runnable, **and** PyNite
      can model the mesh (see :func:`pynite_unsupported`).  When neither applies
      it still resolves to ``"opensees"`` — the OpenSees verb may then run
      out-of-process via its configured delegate interpreter.
    * ``"opensees"`` always resolves to ``"opensees"`` (its in-process /
      out-of-process split is the verb's own concern).
    * ``"pynite"`` raises :class:`RuntimeError` when PyNiteFEA is not installed,
      or when it cannot model the mesh (with the reasons).

    Args:
        requested: ``"auto"``, ``"opensees"`` or ``"pynite"``.
        mesh_model: Optional preprocessed ``MeshModel`` for the capability check.
        md: Optional parsed ``SAPModelData`` for the capability check.
        opensees_python: Optional path to the interpreter that runs OpenSees
            out-of-process, considered when deciding whether OpenSees is
            available under ``"auto"`` (mirrors ``resolve_opensees_python``).
        require_mass: When True, refuse PyNite for a model that authors nodal
            masses (``added_masses`` / ``added_rotational_masses``) that the
            modal backend drops — see :func:`pynite_unsupported`.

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
        err = _pynite_import_error()
        if err is not None:
            # A bare ``ModuleNotFoundError: No module named 'Pynite'`` means
            # PyNiteFEA itself is absent; anything else (a dependency import
            # error, a version guard, a platform loader failure) surfaces the
            # underlying error so the user can fix the dependency rather than
            # re-install PyNiteFEA.
            if isinstance(err, ModuleNotFoundError) and getattr(err, "name", None) == "Pynite":
                raise RuntimeError(
                    "backend 'pynite' requested but PyNiteFEA is not installed.  "
                    "PyNiteFEA requires Python 3.11 or newer — switch to Python 3.11+ "
                    "and run pip install -e '.[pynite]'."
                ) from err
            raise RuntimeError(
                f"backend 'pynite' requested but importing PyNiteFEA failed "
                f"({type(err).__name__}: {err}); a PyNiteFEA dependency may be "
                "missing or incompatible."
            ) from err
        unsupported = pynite_unsupported(mesh_model, md, require_mass=require_mass)
        if unsupported:
            raise RuntimeError("PyNite cannot solve this model: " + "; ".join(unsupported) + ".")
        return "pynite"
    if requested == "auto":
        from ..opensees.runtime import opensees_runnable

        if (
            not opensees_runnable(opensees_python)
            and pynite_available()
            and not pynite_unsupported(mesh_model, md, require_mass=require_mass)
        ):
            return "pynite"
    return "opensees"
