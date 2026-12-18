"""Analysis-builder mixin: section creation."""

import logging
from typing import Optional

import openseespy.opensees as ops

from ..model.sap_data import ShellSection
from ..utils import DEFAULT_E_S_PA, stress_scale_factor
from ._fiber_role_materials import resolve_fiber_role_material
from .shell_families import (
    is_orthotropic_section,
    isotropic_membrane_plate_section,
    orthotropic_plate_constants,
    quad_to_tri,
    resolved_shell_element,
)

logger = logging.getLogger(__name__)


class SectionMixin:
    """Frame/shell section creation (incl. fiber sections with shear aggregation and layered-shell sections)."""

    def _create_layered_shell_sections(self) -> None:
        """Create ``LayeredShell`` sections for nonlinear shell analysis.

        Reads ``mesh_model.layered_shell_sections`` (populated by the
        Preprocessor from the config's ``shell_layers`` dict) and calls
        ``ops.section('LayeredShell', tag, nLayer, matTag1, t1, ...)``
        for each section.

        Each layer's nD material must already exist in ``self.material_tags``
        (created by :meth:`_create_nd_materials`).  Section tags are stored
        in ``self._shell_sec_tags`` keyed by section name, making them
        available for :meth:`_create_shell_elements` to reference when
        creating shell elements with layered sections.

        .. important::

           This method always recreates the ``ops.section()`` domain
           object for every mapped section, even when the tag already
           appears in ``self._shell_sec_tags``.  This is necessary
           because :meth:`build_domain` calls ``ops.wipe()`` at the
           start of each build, which destroys all previously created
           section objects — they must be re-registered with the new
           domain.  Section tags remain stable across builds.

        The LayeredShell section is used with ShellNLDKGQ or ShellDKGQ
        elements for nonlinear shear wall analysis where through-thickness
        layering of concrete and rebar is needed.  Each layer is defined by:

        * ``matTag`` — reference to an nD material tag
        * ``thickness`` — layer thickness (same units as model)

        .. note::

           OpenSees ``LayeredShell`` section syntax takes only
           ``(matTag, thickness)`` pairs per layer — the ``nIP``
           argument found in the ``ShellFiberLayer`` dataclass is
           metadata for display purposes only.

        Typical wall cross-section stacking (outside → inside):

        1. Cover concrete (unconfined), e.g. 40 mm, ``ConcreteS``
        2. Smeared rebar, e.g. 2 mm, ``J2PlateFibre``
        3. Core concrete (confined), e.g. 300 mm, ``ConcreteS``
        4. Smeared rebar, e.g. 2 mm, ``J2PlateFibre``
        5. Cover concrete (unconfined), e.g. 40 mm, ``ConcreteS``

        .. note::

           When ``mesh_model.layered_shell_sections`` is empty, this method
           is a no-op — existing behaviour is unchanged.
        """
        if not self.mesh_model.layered_shell_sections:
            return

        _max_sec = max(self.section_tags.values(), default=0)
        _max_shell = max(self._shell_sec_tags.values(), default=0)
        next_tag = max(_max_sec, _max_shell) + 1

        created = 0
        for name, lss in self.mesh_model.layered_shell_sections.items():
            n_layers = len(lss.layers)
            if n_layers == 0:
                self._log.warning("sections", f"Layered section '{name}' has no layers — skipping")
                continue
            flat_args = []
            skip_section = False
            for layer in lss.layers:
                # Check skipped set first — this catches stale tags from
                # a previous build where a now-skipped material still has
                # a tag in self.material_tags.
                if layer.nd_material in self._skipped_nd_materials:
                    self._log.warning(
                        "sections",
                        f"nD material '{layer.nd_material}' for layered section '{name}' "
                        f"was skipped during material creation (unsupported type) — "
                        f"skipping section '{name}'",
                    )
                    skip_section = True
                    break
                mat_tag = self.material_tags.get(layer.nd_material)
                if mat_tag is None:
                    # Also check dedicated nD material tag namespace
                    nd_tags = getattr(self, "_nd_material_tags", {})
                    mat_tag = nd_tags.get(layer.nd_material)
                if mat_tag is None:
                    self._log.warning(
                        "sections",
                        f"nD material '{layer.nd_material}' not found for layered section "
                        f"'{name}' — skipping section",
                    )
                    skip_section = True
                    break
                # LayeredShell syntax: matTag, thickness only (nIP not accepted)
                flat_args.extend([mat_tag, layer.thickness])
            if skip_section:
                self._skipped_shell_sec_names.add(name)
                continue

            # Reuse pre-assigned tag if one exists (stable across builds)
            if name in self._shell_sec_tags:
                tag = self._shell_sec_tags[name]
            else:
                tag = next_tag
                self._shell_sec_tags[name] = tag
                next_tag += 1

            ops.section("LayeredShell", tag, n_layers, *flat_args)
            created += 1

        self._log.info("sections", f"Created {created} layered shell section(s)")

    def _active_frame_section_names(self) -> set[str]:
        """Return section names assigned to active (non-inactive) frame elements.

        Split / meshed parents are marked ``inactive`` and are never created
        in the OpenSees domain, so their section assignments must not drive
        fiber validation or section creation.
        """
        assignments = self.mesh_model.frame_assignments or {}
        return {
            assignments[eid]
            for eid, elem in self.mesh_model.frame_elements.items()
            if not getattr(elem, "inactive", False) and eid in assignments
        }

    def _create_sections(self) -> None:
        """Create OpenSees sections from MeshModel sections.

        Assigns section tags sequentially if they are not already
        populated in ``self.section_tags`` (from MeshModel).
        """
        self._log.info("sections", "Creating sections...")

        # Ensure normal-section tags don't collide with layered-shell tags
        _max_sec = max(self.section_tags.values(), default=0)
        _max_shell = max(self._shell_sec_tags.values(), default=0)
        next_tag = (
            max(_max_sec, _max_shell) + 1 if (self.section_tags or self._shell_sec_tags) else 1
        )

        # In fiber mode, only create the sections an active frame element
        # actually uses.  An unused definition (e.g. a GeneralSection never
        # assigned to a frame, or a section left only on an inactive
        # split/meshed parent) must not be turned into a fiber section — and
        # must not raise the "no fiber patches" error.  Shell sections are
        # created by ``_create_shell_elements``, so the skip is frame-only.
        create_fiber = self.config.get("create_fiber_sections", False)
        active_frame_secs = self._active_frame_section_names() if create_fiber else None

        for sec_name, sec in self.mesh_model.sections.items():
            if (
                create_fiber
                and not isinstance(sec, ShellSection)
                and sec_name not in active_frame_secs
            ):
                continue
            if sec_name not in self.section_tags:
                self.section_tags[sec_name] = next_tag
                next_tag += 1
            tag = self.section_tags[sec_name]
            self._create_single_section(sec, tag)

    def _create_single_section(self, sec, tag: int) -> None:
        """Create a single OpenSees section."""
        mods = getattr(sec, "modifiers", {}) or {}
        # ── Fiber section path (frame sections only) ────────────
        if self.config.get("create_fiber_sections"):
            from ..model.sap_data import ShellSection as _ShellSec

            if not isinstance(sec, _ShellSec):
                # A fiber section's A/I come from its fiber patches, so the
                # AMod/I2Mod/I3Mod stiffness modifiers the elastic path folds in
                # cannot be represented — a reduced-stiffness section (e.g. the
                # DAM's 0.8 factors) would be silently dropped.  Reject it.
                reduced = {k: mods.get(k, 1.0) for k in ("AMod", "I2Mod", "I3Mod")}
                if any(abs(v - 1.0) > 1e-12 for v in reduced.values()):
                    raise ValueError(
                        f"Fiber sections cannot apply stiffness modifiers "
                        f"(AMod/I2Mod/I3Mod); section {sec.name!r} carries {reduced}. "
                        "Disable create_fiber_sections or remove the "
                        "reduced-stiffness step before a fiber analysis."
                    )
                mat = self.mesh_model.materials.get(sec.material)
                if mat is None:
                    # Missing material reference — generic steel SI defaults
                    # scaled to model units (same convention as
                    # apply_material_defaults).
                    _ssf = stress_scale_factor(self.units)
                    E_mod = 200e9 * _ssf
                    G_mod = 80e9 * _ssf
                else:
                    E_mod = mat.E_mod or 200e9
                    G_mod = mat.shear_modulus(E_mod)

                _A = getattr(sec, "A", 0.0) or 0.0
                _J = getattr(sec, "J", 0.0) or 0.0
                if _J <= 0.0:
                    self._log.warning(
                        "sections",
                        f"Section '{sec.name}': no torsion constant (J={_J}) — the "
                        "fiber section is emitted with zero torsional rigidity, which "
                        "leaves the torsion DOF singular in 3D and makes force-based "
                        "elements (forceBeamColumn / nonlinearBeamColumn) fail with "
                        "'could not invert flexibility'.  Set J on the section (a "
                        "parsed .s2k provides it from the frame-section properties).",
                    )

                # Create material(s) appropriate for the section type
                # Use a continuously incrementing counter so that every
                # fiber material gets a unique tag (tag-based offsets
                # collide when e.g. concrete sec 1 uses 500001-500003
                # and steel sec 2 tries 500002).
                if not hasattr(self, "_next_fiber_mat_tag"):
                    _max_all = max(
                        max(self.material_tags.values(), default=0),
                        max(self.section_tags.values(), default=0),
                        max(self._shell_sec_tags.values(), default=0),
                    )
                    self._next_fiber_mat_tag = max(_max_all, 1000000) + 1
                materials_map: dict[str, int] = {}
                for role in sec.fiber_roles():
                    mt = self._next_fiber_mat_tag
                    self._next_fiber_mat_tag += 1
                    materials_map[role] = mt
                    self._create_fiber_role_material(role, sec, mt)
                # Create fiber section (after to_fiber_patches succeeds)
                try:
                    entries = sec.to_fiber_patches(materials=materials_map, nfy=8, nfz=4)
                except NotImplementedError as exc:
                    # Refuse to degrade to an elastic section: a nonlinear
                    # analysis on an elastic member is meaningless.
                    raise ValueError(
                        f"Fiber sections were requested (create_fiber_sections=True) "
                        f"but section '{sec.name}' (tag {tag}) does not implement "
                        f"to_fiber_patches().  Use a typed section (ISection, "
                        f"PipeSection, ConcreteRectangularSection, …) or disable "
                        f"fiber sections."
                    ) from exc

                # When shear aggregation is enabled the fiber section must
                # live at an internal tag so the SectionAggregator can take
                # the public ``tag`` (elements keep referencing ``tag``).
                fiber_tag = tag
                if self.config.get("aggregate_shear"):
                    fiber_tag = self._next_fiber_mat_tag
                    self._next_fiber_mat_tag += 1
                ops.section("Fiber", fiber_tag, "-GJ", _J)
                for entry in entries:
                    if entry[0] in ("rect", "circ", "quad"):
                        ops.patch(*entry)
                    elif entry[0] == "straight":
                        ops.layer("straight", *entry[1:])
                    elif entry[0] == "circ_layer":
                        ops.layer("circ", *entry[1:])

                # ── Shear-flexible aggregation (opt-in) ───────────
                if self.config.get("aggregate_shear"):
                    # Section shear DOFs are only engaged by flexibility-
                    # based elements; Euler-Bernoulli (dispBeamColumn /
                    # elasticBeamColumn) elements never compute section
                    # shear deformation, so aggregation would be silently
                    # inert.  Warn once per build.  The relevant element
                    # type is the fibre rebuild type (fiber_element_type),
                    # not the base elastic element_type.
                    _etype = self.config.get("fiber_element_type", "") or self.config.get(
                        "element_type", ""
                    )
                    if _etype != "forceBeamColumn" and not getattr(
                        self, "_warned_shear_element", False
                    ):
                        import warnings

                        warnings.warn(
                            f"aggregate_shear is set but fiber_element_type={_etype!r} does not "
                            "engage section shear DOFs (Euler-Bernoulli element). The "
                            "shear aggregation will have no effect — set "
                            "fiber_element_type='forceBeamColumn' so the pushover rebuild "
                            "uses a flexibility-based element.",
                            UserWarning,
                            stacklevel=2,
                        )
                        self._warned_shear_element = True
                    self._wrap_fiber_section_with_shear(tag, fiber_tag, G_mod, _A, sec=sec)

                self._log.debug(
                    "sections", f"Section {tag}: {sec.name} (Fiber, {len(entries)} patches)"
                )
                return  # fiber path done

        # ── Elastic section path (including ShellSections) ──────
        mat = self.mesh_model.materials.get(sec.material)
        if mat is None:
            self._log.warning(
                "sections",
                f"Section {sec.name}: material '{sec.material}' not found, using defaults",
            )
            # Missing material reference — generic steel SI defaults scaled
            # to model units (same convention as apply_material_defaults).
            _ssf = stress_scale_factor(self.units)
            E_mod = 200e9 * _ssf
            G_mod = 80e9 * _ssf
        else:
            E_mod = mat.E_mod
            G_mod = mat.shear_modulus()

        _A = getattr(sec, "A", 0.0) or 0.0
        _I33 = getattr(sec, "I33", 0.0) or 0.0
        _I22 = getattr(sec, "I22", 0.0) or 0.0
        _J = getattr(sec, "J", 0.0) or 0.0

        # Stiffness modifiers
        amod = mods.get("AMod", 1.0)
        i33mod = mods.get("I3Mod", 1.0)
        i22mod = mods.get("I2Mod", 1.0)
        jmod = mods.get("JMod", 1.0)

        if self.config.get("use_elastic_sections", True):
            ops.section(
                "Elastic", tag, E_mod, _A * amod, _I33 * i33mod, _I22 * i22mod, G_mod, _J * jmod
            )

    def _create_fiber_role_material(self, role: str, sec, tag: int) -> None:
        """Create the OpenSees uniaxial material for one fiber role.

        Delegates to :func:`_fiber_role_materials.resolve_fiber_role_material`
        — the single source of truth shared with the two Tcl exporters — and
        emits the resolved law with ``ops.uniaxialMaterial``.
        """
        mat_name = sec.fiber_role_material(role)
        mat = self.mesh_model.materials.get(mat_name) if mat_name else None
        ssf = stress_scale_factor(self.mesh_model.units)
        law, args = resolve_fiber_role_material(
            role, sec, mat, self.mesh_model.materials, self.config, ssf
        )
        ops.uniaxialMaterial(law, tag, *args)

    def _wrap_fiber_section_with_shear(
        self, agg_tag: int, fiber_tag: int, G_mod: float, A: float, sec=None
    ) -> None:
        """Wrap a fiber section in a SectionAggregator with a shear response.

        Plain fiber sections are shear-rigid (Euler–Bernoulli): the
        ``dispBeamColumn`` / ``forceBeamColumn`` elements carrying them have
        no transverse-shear deformation.  For RC frames with stocky members
        where shear deformations are non-negligible (e.g. the Vecchio &
        Emara 1992 and Duong et al. 2007 benchmarks), this method wraps the
        fiber section in a ``section Aggregator`` that adds a uniaxial
        material on the section's ``Vy``/``Vz`` DOFs:

        * ``aggregate_shear = "elastic"`` (or ``True``) — an ``Elastic``
          material with rigidity :math:`GA_v = G_{mod} \\cdot (f \\cdot A)`
          where ``f`` is the shear-area factor (5/6 for rectangles).
        * ``aggregate_shear = "nonlinear"`` — a trilinear ``Hysteretic``
          material built from the simplified-MCFT backbone
          (:func:`fea_toolkit.capacity.shear_capacity.shear_backbone`):
          cracking → peak ``V_n`` → degrading → residual.  If the backbone
          cannot be derived (missing section/material), the elastic term is
          used as a fallback.

        Args:
            agg_tag: OpenSees tag of the SectionAggregator — the tag the
                frame elements reference.
            fiber_tag: OpenSees tag of the base fiber section.
            G_mod: Shear modulus in model units.
            A: Gross area of the section (model units²).
            sec: The model ``Section`` — used only by the nonlinear path to
                derive the MCFT backbone from the section/material data.
        """
        Av = float(self.config.get("shear_area_factor", 5.0 / 6.0)) * (A or 0.0)
        if (G_mod or 0.0) <= 0.0 or Av <= 0.0:
            return  # nothing to aggregate (degenerate material/area)
        GAv = G_mod * Av
        sh_tag = self._next_fiber_mat_tag
        self._next_fiber_mat_tag += 1

        use_nonlinear = self.config.get("aggregate_shear") == "nonlinear"
        bb = None
        if use_nonlinear:
            bb = self._derive_shear_backbone(sec)
            if bb is None:
                use_nonlinear = False  # fall back to the elastic term

        if use_nonlinear:
            ops.uniaxialMaterial(
                "Hysteretic",
                sh_tag,
                bb["v_cr"],
                bb["g_cr"],
                bb["v_n"],
                bb["g_n"],
                bb["v_r"],
                bb["g_r"],
                -bb["v_cr"],
                -bb["g_cr"],
                -bb["v_n"],
                -bb["g_n"],
                -bb["v_r"],
                -bb["g_r"],
                1.0,
                1.0,
                0.0,
                0.0,
            )
        else:
            ops.uniaxialMaterial("Elastic", sh_tag, GAv)
        ops.section("Aggregator", agg_tag, sh_tag, "Vy", sh_tag, "Vz", "-section", fiber_tag)

    def _derive_shear_backbone(self, sec) -> Optional[dict]:
        """Derive (or read) the nonlinear shear backbone for a section.

        ``config["shear_backbone"]`` may be an explicit dict (applied to
        every aggregated section); otherwise the simplified-MCFT backbone
        is derived per section from the mesh model's material data.  Returns
        ``None`` when no backbone can be produced.
        """
        from ..capacity.shear_capacity import shear_backbone

        # Explicit override wins for every aggregated section.
        override = self.config.get("shear_backbone")
        if isinstance(override, dict):
            return dict(override)
        if sec is None:
            return None
        materials = self.mesh_model.materials
        concrete = materials.get(getattr(sec, "material", ""))
        if concrete is None:
            return None
        rebar = materials.get(getattr(sec, "rebar_material", "") or "")
        tie = materials.get(getattr(sec, "tie_rebar_mat", "") or "")
        try:
            return shear_backbone(
                sec,
                concrete,
                rebar=rebar,
                tie=tie,
                units=self.units,
            )
        except ValueError:
            # Degenerate geometry (e.g. a section missing depth/bf) — no
            # backbone, the caller falls back to the elastic aggregator.
            return None

    def _create_shell_elements(self) -> None:
        """Create shell elements from MeshModel area elements.

        The element family (thin ``ShellDKGQ``/``ShellDKGT``, thick
        ``ASDShellQ4``/``ASDShellT3``, or nonlinear ``ShellNLDKGQ``/
        ``ShellNLDKGT``) is resolved from ``area_element_properties`` and the
        section's ``shell_type`` — see :mod:`opensees.shell_families`.
        """
        # The preprocessor decides whether areas become shells; the builder just
        # mirrors the frozen mesh.  An explicit ``create_shells`` config wins; a
        # meshed run populates ``area_element_types`` and a layered-shell run
        # populates ``layered_shell_sections``, while a split-only run populates
        # neither (its retained area records are loads-only, not shells).
        if not (
            self.config.get("create_shells")
            or self.mesh_model.area_element_types
            or self.mesh_model.layered_shell_sections
        ):
            return

        self._log.info("sections", "Creating shell elements...")

        # Merge with existing _shell_sec_tags (from _create_layered_shell_sections)
        # so LayeredShell section tags are preserved, not overwritten.
        _new_ss = dict(self.mesh_model.shell_sec_tags) if self.mesh_model.shell_sec_tags else {}
        for k, v in _new_ss.items():
            self._shell_sec_tags.setdefault(k, v)

        _new_variants = (
            dict(self.mesh_model.shell_sec_variants) if self.mesh_model.shell_sec_variants else {}
        )
        for k, v in _new_variants.items():
            self._shell_sec_variants.setdefault(k, v)

        # Seed next_sec_tag from both section_tags and _shell_sec_tags values
        _all_section_vals = set(self.section_tags.values())
        _all_section_vals.update(self._shell_sec_tags.values())
        _all_section_vals.update(self._shell_sec_variants.values())
        next_sec_tag = max(_all_section_vals, default=0) + 1 if _all_section_vals else 1

        shell_count = 0
        loads_only = self.mesh_model.loads_only_area_ids
        for aid, area in self.mesh_model.area_elements.items():
            # Skip loads-only areas — they contribute mass but not stiffness
            if aid in loads_only:
                continue
            # Opening (void) and null (geometric) areas carry neither stiffness
            # nor mass — never a shell element.
            if getattr(area, "opening", False) or getattr(area, "null", False):
                continue
            if getattr(area, "inactive", False):
                continue

            nids = area.node_ids
            if len(nids) < 3:
                continue

            # Gather node tags
            node_tags = []
            skip = False
            for nid in nids:
                node = self.mesh_model.nodes.get(nid)
                if node is None:
                    skip = True
                    break
                node_tags.append(node.node_tag)
            if skip:
                continue

            sec_name = self.mesh_model.area_assignments.get(aid, "")
            if not sec_name or sec_name not in self.mesh_model.sections:
                continue

            sec = self.mesh_model.sections[sec_name]
            # Skip areas that reference a skipped layered shell section
            # (e.g. the nD material was unsupported) — do NOT create an
            # ElasticMembranePlateSection fallback for them.
            if sec_name in self._skipped_shell_sec_names:
                continue

            mat = self.mesh_model.materials.get(sec.material)
            if mat is None:
                continue

            # Determine section tag
            area_etype = self._area_element_types.get(aid)
            is_variant = False
            if area_etype and self._get_type_factor(area_etype) != 1.0:
                is_variant = True
                variant_key = f"{sec_name}__{area_etype}"
                if variant_key not in self._shell_sec_variants:
                    tag = next_sec_tag
                    next_sec_tag += 1
                    self._shell_sec_variants[variant_key] = tag
                    self._create_single_shell_section(sec, mat, tag, etype=area_etype)
                sec_tag = self._shell_sec_variants[variant_key]
            else:
                if sec_name not in self._shell_sec_tags:
                    tag = next_sec_tag
                    next_sec_tag += 1
                    self._shell_sec_tags[sec_name] = tag
                    self._create_single_shell_section(sec, mat, tag)
                sec_tag = self._shell_sec_tags[sec_name]

            # Determine element tag — clear both frame-element tags and the
            # preprocessor's offset-rigid-link tags (area / frame end offsets).
            # Nodes and elements share the OpenSees tag namespace, and the
            # offset links were allocated above every frame tag before any shell
            # existed, so the shell tags must clear them too — otherwise a shell
            # element could collide with an area-offset link.
            max_frame_tag = max(self.frame_tag_map.values(), default=0)
            max_rigid_tag = (
                max(
                    (r[3] for r in self._offset_rigid_links),
                    default=0,
                )
                if self._offset_rigid_links
                else 0
            )
            next_shell_tag = max(max_frame_tag, max_rigid_tag) + 1 + shell_count
            elem_tag = next_shell_tag

            # ── Element-family selection ──
            # Precedence: explicit element_type → LayeredShell (nonlinear) →
            # section shell_type (thin/thick) → thin default — factored into
            # ``resolved_shell_element`` so the constraint path shares one spelling.
            props = self.mesh_model.area_element_properties.get(aid)
            is_layered = sec_name in self.mesh_model.layered_shell_sections
            quad = resolved_shell_element(sec, props, is_layered)
            if quad is None:
                continue  # loads-only (no stiffness; mass handled elsewhere)

            if len(node_tags) == 3:
                ops.element(quad_to_tri(quad) or "ASDShellT3", elem_tag, *node_tags[:3], sec_tag)
            else:
                ops.element(quad, elem_tag, *node_tags[:4], sec_tag)
            self._shell_tag_map[aid] = elem_tag
            # A stiffness-factored variant of a layered shell is an
            # ElasticMembranePlateSection (created by
            # _create_single_shell_section), not a LayeredShell, so it must
            # not be counted as a nonlinear shell area.
            if is_layered and not is_variant:
                self._nonlinear_shell_areas.add(aid)
            shell_count += 1

        self._log.info("sections", f"Created {shell_count} shell elements")

    def _create_single_shell_section(self, sec, mat, tag, etype=None):
        """Create a single shell section in OpenSees.

        A section with **anisotropic** stiffness modifiers (``M11Mod ≠ M22Mod``
        or ``F11Mod ≠ F22Mod``) is emitted as an orthotropic ``PlateFiber`` —
        see :meth:`_create_orthotropic_shell_section`.  Otherwise an isotropic
        ``ElasticMembranePlateSection`` is created with the section's isotropic
        modifiers (``F11Mod``/``M11Mod``) and a distinct bending thickness
        (``BendThick``) applied — see
        :func:`~fea_toolkit.opensees.shell_families.isotropic_membrane_plate_section`.
        """
        if is_orthotropic_section(sec):
            factor = self._get_type_factor(etype) if etype else 1.0
            self._create_orthotropic_shell_section(sec, mat, tag, factor=factor)
            return
        E_mod = (
            mat.E_mod
            if (mat.E_mod or 0.0) > 0.0
            else DEFAULT_E_S_PA * stress_scale_factor(self.units)
        )
        nu_val = mat.nu or 0.2
        factor = self._get_type_factor(etype) if etype else 1.0
        if factor != 1.0:
            E_mod *= factor
        e_eff, h, ep_mod = isotropic_membrane_plate_section(sec, E_mod, nu_val)
        ops.section("ElasticMembranePlateSection", tag, e_eff, nu_val, h, 0.0, ep_mod)

    def _create_orthotropic_shell_section(self, sec, mat, tag, factor=1.0) -> None:
        """Create an orthotropic ``PlateFiber`` section for a shell with anisotropic modifiers.

        Emits one ``ElasticOrthotropic`` nD material (native plate-fiber) and a
        ``PlateFiber`` section of it, at the section's bending thickness
        (``BendThick``, falling back to ``thickness``).  The material's
        directional moduli come from
        :func:`~fea_toolkit.opensees.shell_families.orthotropic_plate_constants`.
        A ``PlateFiber`` integrates through the thickness exactly (``h³/12``),
        whereas the previous three-layer ``LayeredShell`` midpoint rule
        under-counted bending by ~12.5% (``Σ t·z² = h³/13.5``).

        .. note::

           OpenSees couples a shell's membrane and bending stiffness through one
           set of material moduli, so the directional modifiers scale **both** —
           the bending stiffness (the dominant shell behaviour) is reproduced
           exactly, while the membrane becomes orthotropic too.  See
           ``docs/shell_support.md`` → *Orthotropic shell section*.
        """
        E_mod = (
            mat.E_mod
            if (mat.E_mod or 0.0) > 0.0
            else DEFAULT_E_S_PA * stress_scale_factor(self.units)
        ) * factor
        nu_val = mat.nu or 0.2
        consts = orthotropic_plate_constants(E_mod, nu_val, sec.stiffness_modifiers)
        h = getattr(sec, "bend_thick", None) or getattr(sec, "thickness", 0.0) or 1.0

        if not hasattr(self, "_next_ortho_mat_tag"):
            _max_all = max(
                max(self.material_tags.values(), default=0),
                max(self.section_tags.values(), default=0),
                max(self._shell_sec_tags.values(), default=0),
                max(getattr(self, "_nd_material_tags", {}).values(), default=0),
            )
            self._next_ortho_mat_tag = max(_max_all, 2000000) + 1
        mat_tag = self._next_ortho_mat_tag
        self._next_ortho_mat_tag += 1

        ops.nDMaterial(
            "ElasticOrthotropic",
            mat_tag,
            consts["Ex"],
            consts["Ey"],
            consts["Ez"],
            consts["vxy"],
            consts["vyz"],
            consts["vzx"],
            consts["Gxy"],
            consts["Gyz"],
            consts["Gzx"],
        )
        ops.section("PlateFiber", tag, mat_tag, h)

    def _get_type_factor(self, etype: str) -> float:
        """Return stiffness reduction factor for a structural type."""
        factors = self.config.get("stiffness_factors", {})
        return factors.get(etype, 1.0)
