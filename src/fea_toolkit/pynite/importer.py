"""Import a PyNite ``FEModel3D`` into a fea_toolkit :class:`MeshModel`.

This is the inverse of :class:`~fea_toolkit.pynite.builder.PyniteBuilder`: it
converts a PyNite model (Y-up, ``rho`` = weight density) back into a frozen
``MeshModel`` (Z-up, ``unit_weight``), so a PyNite user can author their model in
PyNite and then view, cross-validate or analyse it in fea_toolkit.

PyNite sections carry only ``A/Iy/Iz/J`` — no shape.  The optional
``section_shapes`` mapping lets the caller name the FEA_TK shape for each PyNite
section; a section absent from the mapping becomes ``"General"`` (whose display
box is back-calculated from ``A/Iy/Iz``).

Coordinate convention (see ``docs/pynite_backend.md`` §3): the same rigid −90°
rotation about X is applied in reverse — PyNite ``(X, Y, Z) → fea_toolkit
(X, −Z, Y)``.
"""

from __future__ import annotations

import warnings
from collections import defaultdict
from typing import Any, Optional

from ..model.mesh_model import MeshModel, NodalSpring
from ..model.sap_data import (
    SHAPE_NAMES,
    AngleSection,
    AreaElement,
    BoxSection,
    ChannelSection,
    CircularSection,
    ConcreteCircularSection,
    ConcreteRectangularSection,
    DoubleAngleSection,
    FrameDistributedLoad,
    FrameElement,
    FramePointLoad,
    FrameRelease,
    ISection,
    JointLoad,
    LoadCombination,
    LoadCombinationEntry,
    LoadPattern,
    Material,
    Node,
    PipeSection,
    RectangularSection,
    Restraint,
    Section,
    ShellSection,
    TeeSection,
)
from ..model.section_properties import (
    angle_props,
    box_props,
    channel_props,
    circle_props,
    double_angle_props,
    i_props,
    pipe_props,
    rect_props,
    tee_props,
)
from ..utils import g_from_units
from .builder import _member_roll_delta, from_pynite_point, from_pynite_vec6

__all__ = ["import_femodel3d"]

#: fea_toolkit's default unit system (SI), used when the caller does not say.
_DEFAULT_UNITS = {"F": "N", "L": "m", "T": "C"}

#: PyNite global force direction → (fea_toolkit direction, intensity sign).
#: PyNite 'FY' (+Y = up) is our +Z, so it maps to 'Z'; PyNite 'FZ' is our −Y.
_DIST_DIR_INV: dict[str, tuple[str, float]] = {
    "FX": ("X", 1.0),
    "FY": ("Z", 1.0),
    "FZ": ("Y", -1.0),
    "Fx": ("LocalX", 1.0),
    "Fy": ("LocalY", 1.0),
    "Fz": ("LocalZ", 1.0),
}

#: Global force/moment direction → 6-vector slot in PyNite's frame.
_FORCE_SLOT = {"FX": 0, "FY": 1, "FZ": 2}
_MOMENT_SLOT = {"MX": 3, "MY": 4, "MZ": 5}


def _stock_member_would_split(model, member) -> bool:
    """True when PyNite's native subdivision would split a stock *member*.

    Replicates ``PhysMember.descritize()``'s collinearity scan without mutating
    the member: PyNite splits a member at every intermediate node whose
    perpendicular distance from the member axis is within its tolerance and
    whose projection lies strictly inside the span.  The builder's frozen member
    overrides ``descritize`` to never split, so it is excluded — its
    single-segment behaviour is the point of that subclass.
    """
    from Pynite.PhysMember import PhysMember as _StockPhysMember

    if type(member).descritize is not _StockPhysMember.descritize:
        return False
    import numpy as np

    Xi, Yi, Zi = member.i_node.X, member.i_node.Y, member.i_node.Z
    Xj, Yj, Zj = member.j_node.X, member.j_node.Y, member.j_node.Z
    v = np.array([Xj - Xi, Yj - Yi, Zj - Zi], dtype=float)
    L = float(np.linalg.norm(v))
    if L == 0:
        return False
    u = v / L
    tol = 1e-12 * (1.0 + L)
    for node in model.nodes.values():
        if node is member.i_node or node is member.j_node:
            continue
        d = np.array([node.X - Xi, node.Y - Yi, node.Z - Zi], dtype=float)
        t = float(np.dot(d, u))
        if t <= 0.0 or t >= L:
            continue
        perp = d - t * u
        if float(np.linalg.norm(perp)) <= tol:
            return True
    return False


def import_femodel3d(
    model,
    units: Optional[dict] = None,
    section_shapes: Optional[dict[str, Any]] = None,
    shell_materials: Optional[dict[Any, str]] = None,
    log=None,
) -> MeshModel:
    """Convert a PyNite ``FEModel3D`` into a frozen :class:`MeshModel`.

    Args:
        model: A PyNite ``FEModel3D`` (from ``Pynite.FEModel3D``).
        units: The model's consistent unit system (``{"F", "L", "T"}``); PyNite
            models are unit-agnostic, so the caller must state them.  Defaults
            to SI (``N`` / ``m`` / ``C``).
        section_shapes: Optional ``{pynite_section_name: str | dict}`` — names
            the FEA_TK shape for a PyNite section.  A ``str`` value is just the
            shape name (e.g. ``"I/Wide Flange"``).  A ``dict`` value also
            supplies the section dimensions — ``{"shape": "I/Wide Flange",
            "depth": 0.3, "bf": 0.2, "tf": 0.02, "tw": 0.01}`` — so the viewer
            draws the true profile, and may set ``"override": True`` to recompute
            ``A/I/J/S/Z`` from those dimensions via
            :mod:`~fea_toolkit.model.section_properties`.  A section absent here
            imports as ``"General"``.
        shell_materials: Optional mapping that pins the material for PyNite
            quads / rectangular plates, keyed either by element name (a ``str``)
            or by the element's copied stiffness pair (an ``(E, nu)`` tuple).
            A *stock* PyNite shell copies only its material's ``E``/``nu`` (not
            the name or weight density), so this is the reliable way to
            disambiguate when several model materials share the same ``E``/``nu``
            but differ in density.  A name key pins one element; an ``(E, nu)``
            key pins every shell sharing that pair (valid when the
            stiffness→material mapping is uniform).  A quad built by our own
            :class:`~fea_toolkit.pynite.builder.PyniteBuilder` carries the
            material name as a side-channel, read back after an explicit
            ``shell_materials[name]`` override and before ``E``/``nu`` matching —
            so our build→import round-trip is lossless with no entry here.
            Without an entry (or a recorded name) the importer picks the first
            ``E``/``nu`` match and warns.
        log: Optional :class:`~fea_toolkit.io.log.PipelineLog`.

    Returns:
        A :class:`~fea_toolkit.model.mesh_model.MeshModel` whose topology and
        properties mirror the PyNite model (in the fea_toolkit Z-up frame).

    Raises:
        NotImplementedError: If the model cannot be represented faithfully —
            tension-only / compression-only members, solved members that PyNite
            subdivided at intermediate nodes, surface pressures on quads/plates,
            enforced (settlement) support displacements, or parametric meshes
            that have not been generated (or need regeneration).  These are
            rejected rather than silently re-mapped to an equivalent the
            ``MeshModel`` cannot carry.

    Notes:
        PyNite's section ``shape`` is not stored, so a ``"General"`` section has
        no display shape or fiber conversion; its 3-D envelope is
        back-calculated from ``A/Iy/Iz`` by the viewer.  PyNite's ``rho`` is
        weight density and maps to ``Material.unit_weight``; ``unit_mass`` is
        derived via :func:`~fea_toolkit.utils.g_from_units`.  PyNite quads and
        rectangular plates carry no section name, and a stock PyNite element
        copies only its material's ``E``/``nu`` (no material name) — our own
        builder records the name as a side-channel, which the importer reads
        back first — so each is imported as an ``AreaElement`` with a
        synthesized ``ShellSection`` whose material is recovered by name when
        recorded, else by matching ``E``/``nu``, and whose membrane stiffness
        modifiers (``kx_mod``/``ky_mod``) are preserved as the section's
        ``f11``/``f22`` modifiers.  When several model materials
        share the same ``E``/``nu`` but differ in weight density, the recovered
        material (and therefore self-weight / mass) is ambiguous for a *stock*
        PyNite model: pass ``shell_materials`` to pin the correct one, or the
        importer warns and assumes the first match.  A ``section_shapes`` entry
        is not consulted for shells.

        A PyNite flagged self-weight load (``self_weight=True``) is imported as
        an explicit :class:`~fea_toolkit.model.sap_data.FrameDistributedLoad`
        with its ``self_weight`` flag preserved, rather than collapsed into a
        ``LoadPattern.self_weight_factor`` (see ``docs/pynite_backend.md`` §4
        "Self-weight on import").  A ``Plate3D`` and a ``Quad3D`` are both full
        shells — bending plus in-plane (membrane) stiffness — so each imports
        as a generic thin shell (``shell_type=None``), never a CSI bending-only
        ``Plate-*`` type.  The builder's ``add_quad`` maps every shell area onto
        a ``Quad3D``, so a build→import round-trip returns quads, not plates.
        Imported materials are
        marked ``_density_explicit=True`` so an explicitly-zero (weightless)
        PyNite density survives :func:`apply_material_defaults`.
    """
    units = dict(units or _DEFAULT_UNITS)
    section_shapes = dict(section_shapes or {})
    shell_materials = dict(shell_materials or {})
    g = g_from_units(units)

    # Reject parametric meshes that have not been generated (or need
    # regeneration): their nodes/elements exist only after ``generate()``, so
    # importing now would silently drop the mesh.  A generated, current mesh's
    # topology already lives in ``model.nodes`` / ``model.quads`` /
    # ``model.plates``, so it imports fine.
    for mname, mesh in getattr(model, "meshes", {}).items():
        if not getattr(mesh, "is_generated", False) or getattr(mesh, "needs_update", False):
            raise NotImplementedError(
                f"PyNite mesh {mname!r} has not been generated (or needs "
                "regeneration); call its generate() method first, then import."
            )

    # ── Nodes (inverse coordinate transform) ──────────────────────
    nodes = {}
    for tag, (name, node) in enumerate(model.nodes.items(), start=1):
        x, y, z = from_pynite_point(node.X, node.Y, node.Z)
        nodes[name] = Node(node_id=name, node_tag=tag, x=x, y=y, z=z)

    # ── Materials (rho = weight density → unit_weight) ─────────────
    materials = {}
    for name, mat in model.materials.items():
        materials[name] = Material(
            name=name,
            type="Steel",  # PyNite stores no material type
            E_mod=mat.E,
            G_mod=mat.G,
            nu=mat.nu,
            unit_weight=mat.rho,
            unit_mass=(mat.rho / g) if g else 0.0,
            Fy=mat.fy,
            _density_explicit=True,
        )

    # ── Sections (Iy→I22, Iz→I33; shape from the optional mapping) ─
    sections, section_key_map = _import_sections(model, section_shapes)

    # ── Areas (quads / rectangular plates → shell areas) ──────────
    area_elements, area_assignments = _import_quads_and_plates(
        model, materials, sections, shell_materials, log
    )

    # ── Members ───────────────────────────────────────────────────
    frame_elements = {}
    frame_assignments = {}
    for tag, (name, member) in enumerate(model.members.items(), start=1):
        if getattr(member, "tension_only", False) or getattr(member, "comp_only", False):
            raise NotImplementedError(
                f"PyNite member {name!r} is tension-only / compression-only, "
                "which the importer cannot represent as a bidirectional "
                "FrameElement."
            )
        # A solved stock PyNite member may be subdivided at intermediate nodes;
        # the importer cannot rebuild those segments (with their loads and
        # releases), so reject rather than silently collapse them.  A
        # builder-owned frozen member has a single sub-member (or none, before
        # solving) and keeps the single-segment path.
        sub_members = getattr(member, "sub_members", None) or {}
        if len(sub_members) > 1:
            raise NotImplementedError(
                f"PyNite member {name!r} is subdivided into {len(sub_members)} "
                "segments; the importer cannot faithfully rebuild a subdivided "
                "member's segments, loads and releases.  Import the model before "
                "solving, or collapse the intermediate nodes."
            )
        # A *stock* member that PyNite's native subdivision would split (an
        # intermediate node lying on its axis) is rejected against the *current*
        # geometry even when ``sub_members`` already holds cached segments, so
        # an added or deleted midpoint node cannot leave stale segmentation.
        # The builder's frozen member is exempt: its overridden ``descritize``
        # never splits, which is the point.
        if _stock_member_would_split(model, member):
            raise NotImplementedError(
                f"PyNite member {name!r} has an intermediate node on its axis "
                "and would be subdivided by PyNite; the importer cannot "
                "represent a subdivided member.  Remove or move the "
                "intermediate node when the intended model does not require "
                "that connection."
            )
        ni = nodes.get(member.i_node.name)
        nj = nodes.get(member.j_node.name)
        angle = member.rotation
        if ni is not None and nj is not None:
            # Reverse the builder's orientation offset so the authored roll
            # round-trips (the builder sets rotation = angle + delta).
            angle = member.rotation - _member_roll_delta((ni.x, ni.y, ni.z), (nj.x, nj.y, nj.z))
        frame_elements[name] = FrameElement(
            elem_id=name,
            elem_tag=tag,
            node_i=member.i_node.name,
            node_j=member.j_node.name,
            angle=angle,
        )
        frame_assignments[name] = section_key_map[(member.section.name, member.material.name)]

    restraints = _import_supports(model)
    if getattr(model, "springs", None):
        raise NotImplementedError(
            f"PyNite model carries {len(model.springs)} inter-node spring "
            "element(s), which the importer cannot preserve in a MeshModel; "
            "remove them or run with the OpenSees backend."
        )
    point_springs = _import_springs(model)
    frame_releases = _import_releases(model)
    joint_loads, frame_dist_loads, frame_point_loads, self_weight_factors = _import_loads(model)
    load_patterns = _import_patterns(model, self_weight_factors)
    load_combinations = _import_combos(model)

    return MeshModel(
        nodes=nodes,
        frame_elements=frame_elements,
        frame_assignments=frame_assignments,
        area_elements=area_elements,
        area_assignments=area_assignments,
        frame_dist_loads=frame_dist_loads,
        materials=materials,
        sections=sections,
        restraints=restraints,
        point_springs=point_springs,
        frame_releases=frame_releases,
        joint_loads=joint_loads,
        frame_point_loads=frame_point_loads,
        load_patterns=load_patterns,
        load_combinations=load_combinations,
        units=units,
    )


def _rect_props(depth: float, bf: float) -> dict[str, float]:
    """``rect_props`` under the section field names (``bf`` → ``width``)."""
    return rect_props(depth, bf)


#: canonical shape id → (steel subclass, concrete subclass-or-None, spec dim
#: keys, properties function).  The properties function recomputes A/I/J/S/Z
#: from the dims when ``override``; a concrete shape (its ``shape`` string
#: contains "concrete") uses the concrete subclass for the same dims/props.
_SHAPE_SPECS = {
    "I": (ISection, None, ("depth", "bf", "tf", "tw"), i_props),
    "CHS": (PipeSection, None, ("od", "t"), pipe_props),
    "RHS": (BoxSection, None, ("depth", "bf", "tf", "tw"), box_props),
    "CH": (ChannelSection, None, ("depth", "bf", "tf", "tw"), channel_props),
    "C": (CircularSection, ConcreteCircularSection, ("diameter",), circle_props),
    "R": (RectangularSection, ConcreteRectangularSection, ("depth", "bf"), _rect_props),
    "A": (AngleSection, None, ("depth", "bf", "tf", "tw"), angle_props),
    "AA": (DoubleAngleSection, None, ("depth", "bf", "tf", "tw", "dis"), double_angle_props),
    "T": (TeeSection, None, ("depth", "bf", "tf", "tw"), tee_props),
}


def _build_section(name, material, sec, spec):
    """Build a fea_toolkit ``Section`` from a PyNite section and its spec.

    * a ``str`` spec → a bare :class:`~fea_toolkit.model.sap_data.Section` with
      that shape name (PyNite's ``A/Iy/Iz/J`` kept; display back-calculated);
    * a ``dict`` spec → the shape-specific subclass (``{"shape": …, <dims…>,
      "override": bool}``), so the viewer draws the true profile.
      ``override=True`` recomputes ``A/I/J/S/Z`` from the dimensions via
      :mod:`~fea_toolkit.model.section_properties`; otherwise PyNite's values
      are kept and the dims are display-only.
    """
    A = getattr(sec, "A", 0.0) or 0.0
    I22 = getattr(sec, "Iy", 0.0) or 0.0
    I33 = getattr(sec, "Iz", 0.0) or 0.0
    J = getattr(sec, "J", 0.0) or 0.0
    Z33 = getattr(sec, "Zz", None)
    Z22 = getattr(sec, "Zy", None)

    if isinstance(spec, str):
        return Section(
            name=name,
            shape=spec,
            material=material,
            A=A,
            I22=I22,
            I33=I33,
            J=J,
            Z33=Z33,
            Z22=Z22,
        )

    shape = spec.get("shape", "General")
    entry = _SHAPE_SPECS.get(SHAPE_NAMES.get(shape, "GEN"))
    override = bool(spec.get("override", False))
    if entry is None:
        return Section(
            name=name,
            shape=shape,
            material=material,
            A=A,
            I22=I22,
            I33=I33,
            J=J,
            Z33=Z33,
            Z22=Z22,
        )

    steel_cls, concrete_cls, dim_names, props_fn = entry
    concrete = "concrete" in shape.lower()
    subclass = concrete_cls if (concrete and concrete_cls is not None) else steel_cls
    dims = {k: float(spec[k]) for k in dim_names if k in spec}

    S33 = S22 = None
    if override and props_fn is not None:
        props = props_fn(**dims)
        A = props.get("A", A)
        I22 = props.get("I22", I22)
        I33 = props.get("I33", I33)
        J = props.get("J", J)
        S33 = props.get("S33")
        S22 = props.get("S22")
        Z33 = props.get("Z33")
        Z22 = props.get("Z22")

    return subclass(
        name=name,
        shape=shape,
        material=material,
        A=A,
        I22=I22,
        I33=I33,
        J=J,
        S33=S33,
        S22=S22,
        Z33=Z33,
        Z22=Z22,
        **dims,
    )


def _import_sections(model, section_shapes):
    """Build fea_toolkit sections, resolving the material PyNite keeps per-member.

    PyNite ties material to the *member* (``add_member(..., material, section)``)
    while fea_toolkit ties material to the *section* (``Section.material``).  A
    PyNite section used with several materials is split into one fea_toolkit
    section per material (suffixed ``[material]``, with a ``#N`` suffix appended
    when that name would collide with an authored section or another split).
    """
    section_materials: dict[str, set[str]] = defaultdict(set)
    for member in model.members.values():
        section_materials[member.section.name].add(member.material.name)

    sections: dict[str, Section] = {}
    key_map: dict[tuple[str, str], str] = {}
    # Authored section names are reserved; a split section (``[material]``
    # suffix) must never collide with an authored name or another allocation.
    taken: set[str] = set(model.sections.keys())
    for sec_name, mat_names in section_materials.items():
        sec = model.sections[sec_name]
        spec = section_shapes.get(sec_name, "General")
        for mat_name in sorted(mat_names):
            if len(mat_names) == 1:
                ft_name = sec_name
            else:
                base = f"{sec_name} [{mat_name}]"
                ft_name = base
                counter = 2
                while ft_name in taken:
                    ft_name = f"{base} #{counter}"
                    counter += 1
            taken.add(ft_name)
            sections[ft_name] = _build_section(ft_name, mat_name, sec, spec)
            key_map[(sec_name, mat_name)] = ft_name
    return sections, key_map


def _import_quads_and_plates(model, materials, sections, shell_materials, log) -> tuple[dict, dict]:
    """Import PyNite quads/plates as shell areas + synthesized ``ShellSection``s.

    PyNite's ``Quad3D`` / ``Plate3D`` store only their ``i/j/m/n_node``
    references, a thickness ``t`` and the material's ``E``/``nu`` (copied at
    construction) — no section name and no material name.  The material is
    recovered via :func:`_resolve_shell_material`, and one synthetic
    :class:`~fea_toolkit.model.sap_data.ShellSection` (thickness + material,
    thin-shell default) is created per element, so the round-trip back through
    :class:`~fea_toolkit.pynite.builder.PyniteBuilder` reproduces the same quads.
    The quad's membrane stiffness modifiers (``kx_mod``/``ky_mod``) are preserved
    on the synthesized section as its ``f11``/``f22`` modifiers, and a surface
    pressure (which has no ``AreaElement`` equivalent) is rejected.  Both a
    ``Plate3D`` and a ``Quad3D`` are full shells — bending plus in-plane
    (membrane) stiffness — so each is imported as a generic thin shell
    (``shell_type=None``) rather than a CSI bending-only ``Plate-*`` type.

    Returns:
        ``(area_elements, area_assignments)``.  Synthetic shell sections are
        added to *sections* (and a synthesized material to *materials*) in
        place.
    """
    area_elements: dict[str, AreaElement] = {}
    area_assignments: dict[str, str] = {}
    taken = set(sections)

    elements: list[tuple[str, Any, bool]] = []
    for name, quad in getattr(model, "quads", {}).items():
        elements.append((name, quad, False))
    for name, plate in getattr(model, "plates", {}).items():
        elements.append((name, plate, True))

    for area_tag, (name, el, _is_plate) in enumerate(elements, start=1):
        node_ids = [
            el.i_node.name,
            el.j_node.name,
            el.m_node.name,
            el.n_node.name,
        ]
        thickness = getattr(el, "t", 0.0) or 0.0
        # A surface pressure has no ``AreaElement`` equivalent here — reject
        # rather than silently retain the element while dropping its pressure.
        pressures = getattr(el, "pressures", None) or []
        if pressures:
            raise NotImplementedError(
                f"PyNite shell/plate {name!r} carries surface pressure(s) "
                f"{pressures!r}, which the importer cannot represent; remove the "
                "pressure or run with the OpenSees backend."
            )
        material_name = _resolve_shell_material(model, el, name, materials, shell_materials, log)
        # Allocate a unique section name and a unique area id independently, so
        # a plate can never replace a same-named quad (or vice versa).
        sec_name = name
        counter = 2
        while sec_name in taken:
            sec_name = f"{name} #{counter}"
            counter += 1
        taken.add(sec_name)
        area_id = name
        counter = 2
        while area_id in area_elements:
            area_id = f"{name} #{counter}"
            counter += 1
        # Preserve the membrane stiffness modifiers (PyNite kx_mod/ky_mod → the
        # f11/f22 shell modifiers) so the round-trip is lossless.  A zero value
        # is a real modifier (zero in-plane stiffness in that direction), so
        # only an *absent* or ``None`` value defaults to 1.0.
        kx_mod = getattr(el, "kx_mod", None)
        kx_mod = 1.0 if kx_mod is None else float(kx_mod)
        ky_mod = getattr(el, "ky_mod", None)
        ky_mod = 1.0 if ky_mod is None else float(ky_mod)
        mods: dict[str, float] = {}
        if kx_mod != 1.0:
            mods["f11"] = kx_mod
        if ky_mod != 1.0:
            mods["f22"] = ky_mod
        sections[sec_name] = ShellSection(
            name=sec_name,
            shape="Shell",
            material=material_name,
            thickness=thickness,
            modifiers=mods,
            # PyNite's ``Plate3D`` and ``Quad3D`` are both full shells —
            # bending plus in-plane (membrane) stiffness — so neither is
            # labelled a CSI bending-only ``Plate-*`` modelling type; the
            # generic thin-shell default (``None``) applies to both.
            shell_type=None,
        )
        area_elements[area_id] = AreaElement(
            area_id=area_id,
            area_tag=area_tag,
            node_ids=node_ids,
            thickness=thickness,
        )
        area_assignments[area_id] = sec_name

    return area_elements, area_assignments


def _match_materials_by_e_nu(model, element) -> list[str]:
    """All model materials whose ``E``/``nu`` match a quad/plate's copied values."""
    E = getattr(element, "E", None)
    nu = getattr(element, "nu", None)
    return [
        name
        for name, mat in model.materials.items()
        if getattr(mat, "E", None) == E and getattr(mat, "nu", None) == nu
    ]


def _resolve_shell_material(model, element, name, materials, shell_materials, log) -> str:
    """Resolve the material name for one imported quad/plate.

    Resolution order:

    1. an explicit ``shell_materials[name]`` override — pins this element's
       material;
    2. a ``material_name`` attribute recorded on the element by our own
       :meth:`~fea_toolkit.pynite.builder.PyniteBuilder._add_quads` — makes the
       build→import round-trip lossless (a stock-PyNite element has none);
    3. an explicit ``shell_materials[(E, nu)]`` override — one entry pins the
       material for every shell sharing that stiffness pair (valid when the
       stiffness→material mapping is uniform);
    4. a unique material whose ``E``/``nu`` match the element's copies;
    5. several ``E``/``nu`` matches — the choice is arbitrary for elastic
       stiffness but *does* matter when their weight densities differ (it
       changes self-weight / mass), so that case is warned about;
    6. no match — a fresh weightless steel material is synthesized.
    """
    E = getattr(element, "E", None)
    nu = getattr(element, "nu", None)

    override = shell_materials.get(name, "")
    if not override:
        # Our own build→import round-trip records the material name on the
        # element (see ``PyniteBuilder._add_quads``); a stock-PyNite element
        # has no such attribute.
        override = getattr(element, "material_name", "") or ""
    if not override:
        override = shell_materials.get((E, nu), "")
    if override:
        mat = materials.get(override)
        # Accept the pinned material only when its E *and* nu match the
        # element's copied elastic values — a name override that pins a material
        # of a different stiffness would silently change the shell.  Density may
        # still differ (that is exactly what a pin disambiguates).  The imported
        # ``materials`` are fea_toolkit ``Material`` objects (``E_mod``/``nu``).
        if mat is not None and getattr(mat, "E_mod", None) == E and getattr(mat, "nu", None) == nu:
            return override
        _warn(
            log,
            f"shell {name}: pinned material {override!r} does not match the "
            "element's copied E/nu; falling back to E/nu matching",
        )

    candidates = _match_materials_by_e_nu(model, element)
    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        densities = {getattr(model.materials[c], "rho", None) for c in candidates}
        chosen = candidates[0]
        if len(densities) > 1:
            _warn(
                log,
                f"shell {name}: E/nu match several materials with different "
                f"weight densities ({', '.join(sorted(candidates))}); assumed "
                f"{chosen!r}.  Pass shell_materials={{'{name}': '<material>'}} "
                "to disambiguate.",
            )
        return chosen
    return _synthesize_shell_material(element, name, materials)


def _warn(log, message: str) -> None:
    """Surface an import caveat via the pipeline log, or a stdlib warning."""
    if log is not None and hasattr(log, "warning"):
        log.warning("pynite", message)
    else:
        warnings.warn(message, UserWarning, stacklevel=2)


def _synthesize_shell_material(element, element_name, materials) -> str:
    """Create a minimal material for a quad/plate whose ``E``/``nu`` match none.

    This is a defensive fallback: PyNite raises during construction if a
    quad/plate's material is missing from the model, so a live element should
    always match — but a hand-constructed element with a copied ``E``/``nu``
    that no longer matches anything is given a fresh weightless steel material.
    """
    E = getattr(element, "E", 0.0) or 0.0
    nu = getattr(element, "nu", 0.0) or 0.0
    # A zero Poisson's ratio is a valid material (G = E/2), so guard on the
    # denominator being nonzero rather than ``nu`` being truthy.
    G = E / (2.0 * (1.0 + nu)) if (1.0 + nu) != 0.0 else 0.0
    base = f"{element_name}_mat"
    name = base
    counter = 2
    while name in materials:
        name = f"{base}_{counter}"
        counter += 1
    materials[name] = Material(
        name=name,
        type="Steel",
        E_mod=E,
        G_mod=G,
        nu=nu,
        unit_weight=0.0,
        unit_mass=0.0,
        _density_explicit=True,
    )
    return name


def _import_supports(model) -> dict[str, Restraint]:
    restraints: dict[str, Restraint] = {}
    for name, node in model.nodes.items():
        # An enforced (settled) displacement is not a zero-displacement
        # support: a Restraint can only fix a DOF to zero, so reject a nonzero
        # settlement rather than silently dropping it.
        enforced = (
            getattr(node, "EnforcedDX", None),
            getattr(node, "EnforcedDY", None),
            getattr(node, "EnforcedDZ", None),
            getattr(node, "EnforcedRX", None),
            getattr(node, "EnforcedRY", None),
            getattr(node, "EnforcedRZ", None),
        )
        if any(v is not None and float(v) != 0.0 for v in enforced):
            raise NotImplementedError(
                f"PyNite node {name!r} carries an enforced (settlement) "
                "displacement, which the importer cannot represent — a Restraint "
                "only fixes a DOF to zero.  Model the settlement as an explicit "
                "load or run with the OpenSees backend."
            )
        # A DOF is restrained when its support flag is set, or when an explicitly
        # prescribed zero displacement (``Enforced… == 0``) fixes it — a zero
        # settlement restrains the DOF even when the support flag is false.
        # ``None`` stays free unless the support flag is set.  Inverse of the
        # builder's Z→Y swap: [U1,U2,U3,R1,R2,R3] ← [DX,DZ,DY,RX,RZ,RY].
        dof_fixed = (
            bool(node.support_DX) or enforced[0] is not None,
            bool(node.support_DZ) or enforced[2] is not None,
            bool(node.support_DY) or enforced[1] is not None,
            bool(node.support_RX) or enforced[3] is not None,
            bool(node.support_RZ) or enforced[5] is not None,
            bool(node.support_RY) or enforced[4] is not None,
        )
        if not any(dof_fixed):
            continue
        restraints[name] = Restraint([int(f) for f in dof_fixed])
    return restraints


def _import_springs(model) -> list[NodalSpring]:
    """Map PyNite support springs onto fea_toolkit nodal (point) springs.

    A bidirectional PyNite spring (``direction is None``) maps to a
    :class:`~fea_toolkit.model.mesh_model.NodalSpring` stiffness; a
    unidirectional spring (``'+'`` / ``'-'``) has no bidirectional linear
    equivalent in the mesh, so it is rejected rather than silently dropped.
    The DOF order inverts the builder's Z→Y swap: ``[UX, UY, UZ, RX, RY, RZ]``
    ← PyNite ``[DX, DZ, DY, RX, RZ, RY]``.
    """
    springs: list[NodalSpring] = []
    for name, node in model.nodes.items():
        py = (
            node.spring_DX,
            node.spring_DZ,
            node.spring_DY,
            node.spring_RX,
            node.spring_RZ,
            node.spring_RY,
        )
        stiffness = [0.0] * 6
        has_spring = False
        for index, value in enumerate(py):
            k = value[0] if value else None
            if k is None or k == 0.0:
                continue
            direction = value[1] if value else None
            if direction is not None:
                raise NotImplementedError(
                    f"PyNite spring on node {name!r} has a unidirectional "
                    f"(compression/tension-only) direction {direction!r}, which "
                    "the importer cannot represent — use a bidirectional spring "
                    "or model the one-way behaviour explicitly."
                )
            stiffness[index] = float(k)
            has_spring = True
        if has_spring:
            springs.append(NodalSpring(node_id=name, stiffness=stiffness))
    return springs


def _import_releases(model) -> dict[str, FrameRelease]:
    releases: dict[str, FrameRelease] = {}
    for name, member in model.members.items():
        flags = list(member.Releases)
        if any(flags):
            releases[name] = FrameRelease(
                frame_id=name,
                end_i=[int(x) for x in flags[0:6]],
                end_j=[int(x) for x in flags[6:12]],
            )
    return releases


#: PyNite moment direction → (fea_toolkit axis, sign) — the global moment
#: vector transforms like the force vector under the inverse rotation, while a
#: member-local moment keeps the builder's member-local convention (local axes
#: stay aligned under the Z→Y rotation, so ``Mx``/``My``/``Mz`` map 1:1).
_MOMENT_DIR_INV = {
    "MX": ("X", 1.0),
    "MY": ("Z", 1.0),
    "MZ": ("Y", -1.0),
    "Mx": ("LocalX", 1.0),
    "My": ("LocalY", 1.0),
    "Mz": ("LocalZ", 1.0),
}


def _import_loads(model):
    """Return ``(joint_loads, frame_dist_loads, frame_point_loads, self_weight_factors)``.

    ``self_weight_factors`` is always empty: a flagged PyNite self-weight load
    is kept as an explicit :class:`FrameDistributedLoad` (its ``self_weight``
    flag preserved) rather than collapsed into a pattern ``self_weight_factor``,
    so static analysis retains the span load and a modal path that needs the
    consistent-mass treatment can still see the flag.
    """
    joint_loads: list[JointLoad] = []
    frame_dist_loads: list[FrameDistributedLoad] = []
    frame_point_loads: list[FramePointLoad] = []

    # ── Nodal loads (full 6-vector inverse transform; coalesced per node+case) ──
    joint_load_map: dict[tuple[str, str], list[float]] = {}
    for node_name, node in model.nodes.items():
        for direction, P, case in node.NodeLoads:
            vec = [0.0] * 6
            slot = _FORCE_SLOT.get(direction, _MOMENT_SLOT.get(direction))
            if slot is None:
                continue
            vec[slot] = P
            fx, fy, fz, mx, my, mz = from_pynite_vec6(*vec)
            acc = joint_load_map.setdefault((node_name, case), [0.0] * 6)
            acc[0] += fx
            acc[1] += fy
            acc[2] += fz
            acc[3] += mx
            acc[4] += my
            acc[5] += mz

    joint_loads = [
        JointLoad(
            pattern=case,
            node_id=nid,
            fx=v[0],
            fy=v[1],
            fz=v[2],
            mx=v[3],
            my=v[4],
            mz=v[5],
        )
        for (nid, case), v in joint_load_map.items()
    ]

    # ── Member loads ──────────────────────────────────────────────
    for member in model.members.values():
        length = member.L() or 1.0
        for dist in member.DistLoads:
            direction, w1, w2, x1, x2, case, self_weight = dist
            mapped = _DIST_DIR_INV.get(direction)
            if mapped is None:
                continue
            ft_dir, sign = mapped
            frame_dist_loads.append(
                FrameDistributedLoad(
                    pattern=case,
                    frame_id=member.name,
                    direction=ft_dir,
                    load_type="Force",
                    shape="Uniform" if w1 == w2 else "Linear",
                    val_a=w1 * sign,
                    val_b=w2 * sign,
                    rdist_a=x1 / length,
                    rdist_b=x2 / length,
                    dist_a=x1,
                    dist_b=x2,
                    # Preserve PyNite's self_weight flag so a rebuilt member
                    # keeps the consistent-mass treatment instead of ordinary
                    # load-derived mass.
                    self_weight=bool(self_weight),
                )
            )

        for pt in member.PtLoads:
            direction, P, x, case = pt
            mapped = _DIST_DIR_INV.get(direction)
            if mapped is not None:
                ft_dir, sign, load_type = mapped[0], mapped[1], "Force"
            else:
                moment = _MOMENT_DIR_INV.get(direction)
                if moment is None:
                    continue
                ft_dir, sign, load_type = moment[0], moment[1], "Moment"
            frame_point_loads.append(
                FramePointLoad(
                    pattern=case,
                    frame_id=member.name,
                    direction=ft_dir,
                    load_type=load_type,
                    value=P * sign,
                    rdist=x / length,
                    dist=x,
                )
            )

    return joint_loads, frame_dist_loads, frame_point_loads, {}


def _import_patterns(model, self_weight_factors: dict[str, float]) -> dict[str, LoadPattern]:
    """Create one LoadPattern per load case.

    ``self_weight_factors`` is always empty in practice — self-weight travels as
    explicit flagged :class:`FrameDistributedLoad` records (see
    :func:`_import_loads`) — so each pattern's ``self_weight_factor`` is 0.0.
    """
    case_names: set[str] = set(self_weight_factors)
    for node in model.nodes.values():
        case_names.update(case for _, _, case in node.NodeLoads)
    for member in model.members.values():
        case_names.update(d[5] for d in member.DistLoads)
        case_names.update(p[3] for p in member.PtLoads)
    for combo in model.load_combos.values():
        case_names.update(combo.factors.keys())

    patterns: dict[str, LoadPattern] = {}
    for name in sorted(case_names):
        patterns[name] = LoadPattern(
            name=name,
            pattern_type="Other",
            self_weight_factor=self_weight_factors.get(name, 0.0),
        )
    return patterns


def _import_combos(model) -> dict[str, LoadCombination]:
    combos: dict[str, LoadCombination] = {}
    for name, combo in model.load_combos.items():
        if combo.combo_tags and "modal" in combo.combo_tags:  # skip modal-mode combos only
            continue
        entries = [
            LoadCombinationEntry(name=case, factor=factor, kind="case")
            for case, factor in combo.factors.items()
        ]
        combos[name] = LoadCombination(name=name, combo_type="Linear Add", entries=entries)
    return combos
