"""Programmatic authoring of :class:`~fea_toolkit.model.sap_data.SAPModelData`.

This module is the package's *model-authoring* surface: the entry point for
building a new model (or editing an existing one) without a CSI text parser.
It produces the same :class:`~fea_toolkit.model.sap_data.SAPModelData` a
``.s2k`` / ``.e2k`` / ``.f2k`` parse would, so every downstream consumer — the
preprocessor, the analysis builder, the viewers, the report — treats it
identically.

Two layers, matching the project's "obtain a ``SAPModelData`` by any means"
stage:

* :func:`new_model` — the *template*: a ``SAPModelData`` with its ten required
  fields empty, a unit system, and a source program.  This is the "start a new
  project" seed.
* :class:`ModelBuilder` — a small, stateful wrapper over a ``SAPModelData`` that
  owns tag allocation and offers one ``add_*`` method per model object.  It is
  deliberately **dumb**: pure object construction, id-stability, and unit
  scaling — no analysis, no topology mutation (that is the preprocessor's job).

Design rules (see ``docs/model_authoring.md``):

* **OpenSees-free.**  Imports nothing from the ``opensees`` package and never
  imports ``openseespy``, so it is safe inside Rhino 8.
* **Id-stability.**  ``add_*`` rejects a duplicate id / name (and a duplicate
  explicit ``tag=``) rather than silently overwriting an existing object.  Tags
  are allocated independently per object kind (nodes, frames, areas), each from
  1, exactly as the parsers do; a caller may override with an explicit ``tag=``
  and the counter advances past it, and auto allocation re-reads the current
  model state so two builders over one model never hand out the same tag.
* **Unit discipline (§4.6).**  By default ``add_material`` takes values already
  in the *model's* unit system (the sanctioned direct-construction exception).
  Passing ``si=True`` authors them in **SI** (Pa, N/m³, kg/m³) and scales each
  exactly once via the canonical ``_unit_scaling`` factors.
"""

from __future__ import annotations

from typing import Any, Optional

from .._unit_scaling import (
    mass_density_scale_factor,
    stress_scale_factor,
    weight_density_scale_factor,
)
from .sap_data import (
    AreaElement,
    AreaUniformLoad,
    FrameDistributedLoad,
    FrameElement,
    FramePointLoad,
    Group,
    JointLoad,
    LoadCase,
    LoadPattern,
    MassSource,
    Material,
    Node,
    Restraint,
    SAPModelData,
    Section,
)

__all__ = ["ModelBuilder", "new_model"]

#: Default unit system for a hand-built model — SI (N, m, C), matching
#: :attr:`SAPModelData.units`.
SI_UNITS: dict[str, str] = {"F": "N", "L": "m", "T": "C"}


def new_model(units: Optional[dict[str, str]] = None, program: str = "SAP2000") -> SAPModelData:
    """Return an empty :class:`~fea_toolkit.model.sap_data.SAPModelData`.

    Fills the ten required fields (``nodes`` … ``frame_auto_mesh``) with empty
    containers and sets ``program`` and ``units``.  This is the template a new
    project starts from; use :class:`ModelBuilder` to populate it, or fill the
    returned model directly.

    Args:
        units: Model unit dict (``{"F": ..., "L": ..., "T": ...}``).  Defaults
            to SI (``{"F": "N", "L": "m", "T": "C"}``).
        program: Source program tag stored on ``SAPModelData.program``
            (``"SAP2000"`` for a hand-built model).

    Returns:
        An empty ``SAPModelData``.

    Examples:
        >>> from fea_toolkit.model.model_builder import new_model
        >>> md = new_model(units={"F": "KN", "L": "m", "T": "C"})
        >>> md.nodes, md.frame_elements
        ({}, {})
    """
    return SAPModelData(
        nodes={},
        restraints={},
        materials={},
        sections={},
        frame_elements={},
        area_elements={},
        frame_assignments={},
        area_assignments={},
        groups={},
        frame_auto_mesh={},
        program=program,
        units=dict(units) if units else dict(SI_UNITS),
    )


def _scale(value: Optional[float], factor: float) -> Optional[float]:
    """Scale a numeric value by *factor*, leaving ``None`` / zero untouched."""
    if value is None:
        return None
    if value == 0:
        return value
    return value * factor


class ModelBuilder:
    """Build (or edit) a :class:`~fea_toolkit.model.sap_data.SAPModelData`.

    The builder wraps a ``SAPModelData`` (a fresh one by default) and allocates
    OpenSees tags as objects are added.  Every ``add_*`` method returns the
    object it created; the working model is the public :attr:`model` attribute.

    Attributes:
        model: The ``SAPModelData`` being built.  ``build()`` returns it.

    Examples:
        >>> from fea_toolkit.model.model_builder import ModelBuilder
        >>> from fea_toolkit.model.sap_data import ISection
        >>> b = ModelBuilder(units={"F": "N", "L": "m", "T": "C"})
        >>> base = b.add_node("1", 0.0, 0.0, 0.0)
        >>> top = b.add_node("2", 0.0, 0.0, 10.0)
        >>> restraint = b.add_restraint(base.node_id, [1, 1, 1, 1, 1, 1])
        >>> steel = b.add_material("Steel", "Steel", E_mod=2.0e11, Fy=2.5e8, si=True)
        >>> section = b.add_section(ISection(name="COL", shape="I/Wide Flange", material="Steel",
        ...                                  A=0.01, I33=1e-4, I22=1e-4, J=1e-6,
        ...                                  depth=0.3, bf=0.3, tw=0.01, tf=0.015))
        >>> frame = b.add_frame("1", base.node_id, top.node_id, section="COL")
        >>> md = b.build()
    """

    def __init__(
        self,
        model: Optional[SAPModelData] = None,
        units: Optional[dict[str, str]] = None,
        program: str = "SAP2000",
    ) -> None:
        """Wrap *model*, or a fresh one built by :func:`new_model`.

        When *model* is given, tag allocation continues from the highest tag
        already present in each object kind, so editing an existing model never
        re-tags or collides with it (the id-stability contract).

        Args:
            model: An existing ``SAPModelData`` to edit in place.  ``None``
                builds a new one from *units* / *program*.
            units: Units for a freshly-built model; ignored when *model* is set.
            program: Source program tag for a freshly-built model.
        """
        self.model = model if model is not None else new_model(units=units, program=program)
        self._node_tag = self.model.max_node_tag() + 1
        self._frame_tag = (
            max((f.elem_tag for f in self.model.frame_elements.values()), default=0) + 1
        )
        self._area_tag = max((a.area_tag for a in self.model.area_elements.values()), default=0) + 1

    @property
    def units(self) -> dict[str, str]:
        """The model's unit dict."""
        return self.model.units

    # ── Build ────────────────────────────────────────────────────────

    def build(self) -> SAPModelData:
        """Return the working model.

        Returns:
            The :class:`~fea_toolkit.model.sap_data.SAPModelData`.

        Note:
            Material defaults are **not** applied here; call
            :meth:`~fea_toolkit.model.sap_data.SAPModelData.apply_material_defaults`
            explicitly once materials are in place (the same step the examples
            perform), so a caller authoring explicit values is never surprised.
        """
        return self.model

    @staticmethod
    def _reject_duplicate(store: dict, key: str, kind: str) -> None:
        if key in store:
            raise ValueError(
                f"{kind} {key!r} already exists; refusing to silently overwrite it "
                "(remove it first, or choose a new id)"
            )

    @staticmethod
    def _reject_duplicate_tag(store: dict, attr: str, tag: int, kind: str) -> None:
        """Reject an explicit *tag* already carried by an object in *store*."""
        if any(getattr(obj, attr) == tag for obj in store.values()):
            raise ValueError(f"{kind} tag {tag} already in use; choose an unused tag")

    # ── Nodes and restraints ─────────────────────────────────────────

    def add_node(
        self,
        node_id: str,
        x: float,
        y: float,
        z: float,
        *,
        is_special: bool = False,
        tag: Optional[int] = None,
    ) -> Node:
        """Add a :class:`~fea_toolkit.model.sap_data.Node`.

        Args:
            node_id: SAP2000 joint label (kept as a string, e.g. ``"1"``).
            x: Global X coordinate (model length units).
            y: Global Y coordinate.
            z: Global Z coordinate.
            is_special: SAP ``SpecialJt`` flag.
            tag: Explicit OpenSees node tag; ``None`` allocates the next one.

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.Node`.

        Raises:
            ValueError: If *node_id* or *tag* already exists.
        """
        nid = str(node_id)
        self._reject_duplicate(self.model.nodes, nid, "node")
        if tag is None:
            tag = max(self._node_tag, self.model.max_node_tag() + 1)
        else:
            tag = int(tag)
            self._reject_duplicate_tag(self.model.nodes, "node_tag", tag, "node")
        node = Node(
            node_id=nid,
            node_tag=tag,
            x=float(x),
            y=float(y),
            z=float(z),
            is_special=is_special,
        )
        self.model.nodes[nid] = node
        self._node_tag = max(self._node_tag, node.node_tag + 1)
        return node

    def add_restraint(self, node_id: str, dofs: list[int]) -> Restraint:
        """Add a :class:`~fea_toolkit.model.sap_data.Restraint` at *node_id*.

        Args:
            node_id: Joint label the restraint applies to.
            dofs: Six flags ``[U1, U2, U3, R1, R2, R3]``, ``1`` = fixed.

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.Restraint`.

        Raises:
            ValueError: If a restraint already exists at *node_id*.
        """
        nid = str(node_id)
        if nid in self.model.restraints:
            raise ValueError(
                f"restraint at node {nid!r} already exists; refusing to silently "
                "overwrite it (remove it first, or reassign via a separate operation)"
            )
        restraint = Restraint([int(d) for d in dofs])
        self.model.restraints[nid] = restraint
        return restraint

    # ── Materials and sections ───────────────────────────────────────

    def add_material(
        self,
        name: str,
        type: str,
        *,
        grade: Optional[str] = None,
        E_mod: float = 0.0,
        G_mod: float = 0.0,
        nu: float = 0.0,
        unit_weight: float = 0.0,
        unit_mass: float = 0.0,
        Fy: Optional[float] = None,
        Fu: Optional[float] = None,
        Fc: Optional[float] = None,
        eFc: Optional[float] = None,
        eff_Fy: Optional[float] = None,
        eff_Fu: Optional[float] = None,
        si: bool = False,
        extra: Optional[dict[str, Any]] = None,
    ) -> Material:
        """Add a :class:`~fea_toolkit.model.sap_data.Material`.

        Args:
            name: Material name (referenced by sections).
            type: Material type — ``"Steel"``, ``"Concrete"``, ``"Rebar"``, …
            grade: Optional grade label.
            E_mod: Young's modulus.
            G_mod: Shear modulus.
            nu: Poisson's ratio (dimensionless, never scaled).
            unit_weight: Weight density (force / length³).
            unit_mass: Mass density (mass / length³).
            Fy: Nominal yield strength.
            Fu: Nominal ultimate strength.
            Fc: Concrete unconfined compressive strength.
            eFc: Confined compressive strength.
            eff_Fy: Effective yield strength.
            eff_Fu: Effective ultimate strength.
            si: When ``True``, the strength/modulus and density values are
                authored in **SI** (Pa, N/m³, kg/m³) and scaled once to the
                model's unit system; when ``False`` (default) they are taken as
                already in model units (the direct-construction exception).
            extra: Any additional material properties, stored on
                :attr:`~fea_toolkit.model.sap_data.Material.extra`.

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.Material`.

        Raises:
            ValueError: If *name* already exists.
        """
        self._reject_duplicate(self.model.materials, name, "material")
        if si:
            ssf = stress_scale_factor(self.units)
            wdsf = weight_density_scale_factor(self.units)
            mdsf = mass_density_scale_factor(self.units)
            E_mod = _scale(E_mod, ssf) or 0.0
            G_mod = _scale(G_mod, ssf) or 0.0
            unit_weight = _scale(unit_weight, wdsf) or 0.0
            unit_mass = _scale(unit_mass, mdsf) or 0.0
            Fy = _scale(Fy, ssf)
            Fu = _scale(Fu, ssf)
            Fc = _scale(Fc, ssf)
            eFc = _scale(eFc, ssf)
            eff_Fy = _scale(eff_Fy, ssf)
            eff_Fu = _scale(eff_Fu, ssf)
        material = Material(
            name=name,
            type=type,
            grade=grade,
            E_mod=E_mod,
            G_mod=G_mod,
            nu=nu,
            unit_weight=unit_weight,
            unit_mass=unit_mass,
            Fy=Fy,
            Fu=Fu,
            Fc=Fc,
            eFc=eFc,
            eff_Fy=eff_Fy,
            eff_Fu=eff_Fu,
            extra=dict(extra) if extra else {},
        )
        self.model.materials[name] = material
        return material

    def add_section(self, section: Section) -> Section:
        """Register a (pre-built) :class:`~fea_toolkit.model.sap_data.Section`.

        The section's :attr:`~fea_toolkit.model.sap_data.Section.name` is its
        key.  Sections are polymorphic, so the caller constructs the right
        subclass (:class:`ISection`, :class:`RectangularSection`, …) itself —
        the builder only registers it, keeping section geometry in one place.

        Args:
            section: The section to register.

        Returns:
            The section (unchanged).

        Raises:
            ValueError: If a section of the same name already exists.
        """
        self._reject_duplicate(self.model.sections, section.name, "section")
        self.model.sections[section.name] = section
        return section

    # ── Assignment ───────────────────────────────────────────────────

    def assign_section(self, element_id: str, section_name: str) -> None:
        """Assign a section to a frame element.

        Args:
            element_id: Frame element id (SAP label).
            section_name: A section name already added with :meth:`add_section`.
        """
        self.model.frame_assignments[str(element_id)] = section_name

    def assign_area(self, area_id: str, section_name: str) -> None:
        """Assign a section to an area element.

        Args:
            area_id: Area element id (SAP label).
            section_name: A section name already added with :meth:`add_section`.
        """
        self.model.area_assignments[str(area_id)] = section_name

    # ── Elements ─────────────────────────────────────────────────────

    def add_frame(
        self,
        element_id: str,
        node_i: str,
        node_j: str,
        *,
        section: Optional[str] = None,
        angle: float = 0.0,
        tag: Optional[int] = None,
        **kwargs: Any,
    ) -> FrameElement:
        """Add a :class:`~fea_toolkit.model.sap_data.FrameElement`.

        Args:
            element_id: SAP frame label.
            node_i: Joint label at the I-end.
            node_j: Joint label at the J-end.
            section: Section name to assign (convenience for
                :meth:`assign_section`).
            angle: Rotation about the local x-axis (degrees).
            tag: Explicit OpenSees element tag; ``None`` allocates the next one.
            **kwargs: Passed through to
                :class:`~fea_toolkit.model.sap_data.FrameElement` (e.g.
                ``cardinal_point``, ``parent_id``).  Unknown names raise
                ``TypeError``, so a typo cannot silently change the element.

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.FrameElement`.

        Raises:
            ValueError: If *element_id* or *tag* already exists.
        """
        eid = str(element_id)
        self._reject_duplicate(self.model.frame_elements, eid, "frame element")
        if tag is None:
            tag = max(
                self._frame_tag,
                max((f.elem_tag for f in self.model.frame_elements.values()), default=0) + 1,
            )
        else:
            tag = int(tag)
            self._reject_duplicate_tag(self.model.frame_elements, "elem_tag", tag, "frame element")
        frame = FrameElement(
            elem_id=eid,
            elem_tag=tag,
            node_i=str(node_i),
            node_j=str(node_j),
            angle=angle,
            **kwargs,
        )
        self.model.frame_elements[eid] = frame
        self._frame_tag = max(self._frame_tag, frame.elem_tag + 1)
        if section is not None:
            self.assign_section(eid, section)
        return frame

    def add_area(
        self,
        area_id: str,
        node_ids: list[str],
        *,
        thickness: float = 0.0,
        section: Optional[str] = None,
        tag: Optional[int] = None,
        **kwargs: Any,
    ) -> AreaElement:
        """Add an :class:`~fea_toolkit.model.sap_data.AreaElement`.

        Args:
            area_id: SAP area label.
            node_ids: Ordered corner joints (3+ for a triangle/quad/polygon).
            thickness: Shell thickness (model length units).
            section: Section name to assign (convenience for
                :meth:`assign_area`).
            tag: Explicit OpenSees element tag; ``None`` allocates the next one.
            **kwargs: Passed through to
                :class:`~fea_toolkit.model.sap_data.AreaElement` (e.g.
                ``opening``, ``null``, ``parent_id``).

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.AreaElement`.

        Raises:
            ValueError: If *area_id* or *tag* already exists.
        """
        aid = str(area_id)
        self._reject_duplicate(self.model.area_elements, aid, "area element")
        if tag is None:
            tag = max(
                self._area_tag,
                max((a.area_tag for a in self.model.area_elements.values()), default=0) + 1,
            )
        else:
            tag = int(tag)
            self._reject_duplicate_tag(self.model.area_elements, "area_tag", tag, "area element")
        area = AreaElement(
            area_id=aid,
            area_tag=tag,
            node_ids=[str(n) for n in node_ids],
            thickness=thickness,
            **kwargs,
        )
        self.model.area_elements[aid] = area
        self._area_tag = max(self._area_tag, area.area_tag + 1)
        if section is not None:
            self.assign_area(aid, section)
        return area

    # ── Loads and mass ───────────────────────────────────────────────

    def add_load_pattern(
        self,
        name: str,
        pattern_type: str,
        self_weight_factor: float = 0.0,
        auto_data: Optional[dict[str, Any]] = None,
    ) -> LoadPattern:
        """Add a :class:`~fea_toolkit.model.sap_data.LoadPattern`.

        Args:
            name: Pattern name (e.g. ``"DEAD"``).
            pattern_type: SAP pattern type (``"Dead"``, ``"Live"``, ``"Wind"``, …).
            self_weight_factor: Self-weight multiplier for this pattern.
            auto_data: Extra ``AUTO*`` table data.

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.LoadPattern`.

        Raises:
            ValueError: If *name* already exists.
        """
        self._reject_duplicate(self.model.load_patterns, name, "load pattern")
        pattern = LoadPattern(
            name=name,
            pattern_type=pattern_type,
            self_weight_factor=self_weight_factor,
            auto_data=dict(auto_data) if auto_data else {},
        )
        self.model.load_patterns[name] = pattern
        return pattern

    def add_load_case(
        self,
        case_name: str,
        case_type: str,
        *,
        design_type_option: str = "",
        design_type: str = "",
        design_action_option: str = "",
        design_action: str = "Non-Composite",
        initial_condition: str = "Zero",
        modal_case: str = "",
        run_case: bool = False,
        case_data: Optional[dict[str, Any]] = None,
    ) -> LoadCase:
        """Add a :class:`~fea_toolkit.model.sap_data.LoadCase`.

        Args:
            case_name: Case name.
            case_type: SAP case type (``"LinStatic"``, ``"Modal"``, …).
            design_type_option: Design-type option column (usually ``""``).
            design_type: Design type (``"DEAD"``, ``"WIND"``, …).
            design_action_option: Design-action option column (usually ``""``).
            design_action: Design action (``"Non-Composite"``, …).
            initial_condition: Initial condition (``"Zero"``).
            modal_case: Modal case reference for a spectrum case.
            run_case: Whether the case is run.
            case_data: The ``CASE - …`` assignment blocks.

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.LoadCase`.

        Raises:
            ValueError: If *case_name* already exists.
        """
        self._reject_duplicate(self.model.load_cases, case_name, "load case")
        case = LoadCase(
            case_name=case_name,
            case_type=case_type,
            design_type_option=design_type_option,
            design_type=design_type,
            design_action_option=design_action_option,
            design_action=design_action,
            initial_condition=initial_condition,
            modal_case=modal_case,
            run_case=run_case,
            case_data=dict(case_data) if case_data else {},
        )
        self.model.load_cases[case_name] = case
        return case

    def add_distributed_load(
        self,
        pattern: str,
        frame_id: str,
        direction: str,
        *,
        load_type: str = "Force",
        shape: str = "Uniform",
        val_a: float = 0.0,
        val_b: float = 0.0,
        rdist_a: float = 0.0,
        rdist_b: float = 1.0,
        dist_a: float = 0.0,
        dist_b: float = 0.0,
        coord_sys: str = "GLOBAL",
    ) -> FrameDistributedLoad:
        """Add a :class:`~fea_toolkit.model.sap_data.FrameDistributedLoad`.

        Args:
            pattern: Load-pattern name.
            frame_id: Frame element the load acts on.
            direction: ``"Gravity"``, ``"X"``, ``"Y"``, ``"Z"``, or a local axis.
            load_type: ``"Force"`` or ``"Moment"``.
            shape: ``"Uniform"``, ``"Linear"`` or ``"Trapezoidal"``.
            val_a: Intensity at the start — force per unit length for
                ``"Force"``, moment per unit length for ``"Moment"``.
            val_b: Intensity at the end — same units as ``val_a``; forced equal
                to ``val_a`` when ``shape="Uniform"``.
            rdist_a: Relative distance of the start (0..1).
            rdist_b: Relative distance of the end (0..1).
            dist_a: Absolute distance of the start (model units).
            dist_b: Absolute distance of the end (model units).
            coord_sys: Coordinate system (``"GLOBAL"``).

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.FrameDistributedLoad`.
        """
        if shape == "Uniform":
            val_b = val_a
        load = FrameDistributedLoad(
            pattern=pattern,
            frame_id=str(frame_id),
            direction=direction,
            load_type=load_type,
            shape=shape,
            val_a=val_a,
            val_b=val_b,
            rdist_a=rdist_a,
            rdist_b=rdist_b,
            dist_a=dist_a,
            dist_b=dist_b,
            coord_sys=coord_sys,
        )
        self.model.frame_dist_loads.append(load)
        return load

    def add_point_load(
        self,
        pattern: str,
        frame_id: str,
        direction: str,
        load_type: str,
        value: float,
        rdist: float,
        dist: float,
        *,
        coord_sys: str = "GLOBAL",
    ) -> FramePointLoad:
        """Add a :class:`~fea_toolkit.model.sap_data.FramePointLoad`.

        Args:
            pattern: Load-pattern name.
            frame_id: Frame element the load acts on.
            direction: ``"Gravity"``, ``"X"``, ``"Y"``, ``"Z"``, or a local axis.
            load_type: ``"Force"`` or ``"Moment"``.
            value: Magnitude (force or moment, model units).
            rdist: Relative distance from the I-end (0..1).
            dist: Absolute distance from the I-end (model units).
            coord_sys: Coordinate system (``"GLOBAL"``).

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.FramePointLoad`.
        """
        load = FramePointLoad(
            pattern=pattern,
            frame_id=str(frame_id),
            direction=direction,
            load_type=load_type,
            value=value,
            rdist=rdist,
            dist=dist,
            coord_sys=coord_sys,
        )
        self.model.frame_point_loads.append(load)
        return load

    def add_joint_load(
        self,
        pattern: str,
        node_id: str,
        *,
        fx: float = 0.0,
        fy: float = 0.0,
        fz: float = 0.0,
        mx: float = 0.0,
        my: float = 0.0,
        mz: float = 0.0,
        coord_sys: str = "GLOBAL",
    ) -> JointLoad:
        """Add a :class:`~fea_toolkit.model.sap_data.JointLoad`.

        Args:
            pattern: Load-pattern name.
            node_id: Joint the load is applied at.
            fx: Force component X (model units).
            fy: Force component Y (model units).
            fz: Force component Z (model units).
            mx: Moment component X (model units).
            my: Moment component Y (model units).
            mz: Moment component Z (model units).
            coord_sys: Coordinate system (``"GLOBAL"``).

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.JointLoad`.
        """
        load = JointLoad(
            pattern=pattern,
            node_id=str(node_id),
            fx=fx,
            fy=fy,
            fz=fz,
            mx=mx,
            my=my,
            mz=mz,
            coord_sys=coord_sys,
        )
        self.model.joint_loads.append(load)
        return load

    def add_area_uniform_load(
        self,
        pattern: str,
        area_id: str,
        *,
        direction: str = "Gravity",
        value: float = 0.0,
        coord_sys: str = "GLOBAL",
        to_frame: bool = False,
        distribution: str = "TwoWay",
    ) -> AreaUniformLoad:
        """Add an :class:`~fea_toolkit.model.sap_data.AreaUniformLoad`.

        Args:
            pattern: Load-pattern name.
            area_id: Area element the pressure acts on.
            direction: ``"Gravity"``, ``"X"``, ``"Y"``, ``"Z"``, or a local axis.
            value: Pressure (force/area, model units).
            coord_sys: Coordinate system (``"GLOBAL"``).
            to_frame: ``True`` → apply to the panel edge frames instead.
            distribution: ``"OneWay"`` or ``"TwoWay"`` (for ``to_frame=True``).

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.AreaUniformLoad`.
        """
        load = AreaUniformLoad(
            pattern=pattern,
            area_id=str(area_id),
            coord_sys=coord_sys,
            direction=direction,
            value=value,
            to_frame=to_frame,
            distribution=distribution,
        )
        self.model.area_uniform_loads.append(load)
        return load

    def add_mass_source(
        self,
        name: str,
        *,
        elements: bool = False,
        masses: bool = False,
        loads: bool = False,
        is_default: bool = False,
        load_pattern: Optional[dict[str, float]] = None,
    ) -> MassSource:
        """Add a :class:`~fea_toolkit.model.sap_data.MassSource`.

        Args:
            name: Mass-source name.
            elements: Include element self-mass.
            masses: Include added nodal masses.
            loads: Include load-derived mass.
            is_default: Mark as the default source.
            load_pattern: ``{pattern name: factor}`` when ``loads=True``.

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.MassSource`.

        Raises:
            ValueError: If *name* already exists.
        """
        self._reject_duplicate(self.model.mass_sources, name, "mass source")
        source = MassSource(
            name=name,
            elements=elements,
            masses=masses,
            loads=loads,
            is_default=is_default,
            load_pattern=dict(load_pattern) if load_pattern else {},
        )
        self.model.mass_sources[name] = source
        return source

    def add_group(
        self,
        name: str,
        *,
        color: Optional[str] = None,
        objects: Optional[list[str]] = None,
    ) -> Group:
        """Add a :class:`~fea_toolkit.model.sap_data.Group`.

        Args:
            name: Group name.
            color: Optional display colour.
            objects: Member references (``"Frame:1"``, ``"Area:2"``, ``"Joint:1"``).

        Returns:
            The created :class:`~fea_toolkit.model.sap_data.Group`.

        Raises:
            ValueError: If *name* already exists.
        """
        self._reject_duplicate(self.model.groups, name, "group")
        group = Group(name=name, color=color, objects=list(objects) if objects else [])
        self.model.groups[name] = group
        return group
