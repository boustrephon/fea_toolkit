"""Analysis-builder mixin: element creation."""

import copy
import logging
import math
import warnings
from typing import Optional

import numpy as np
import openseespy.opensees as ops

from ..capacity.lowes_altoontash import interface_shear_stiffness, shear_panel_pinching4_args
from ..model.frame_segments import segment_members
from ..model.geometry import frame_end_offsets_global, get_SAP_vecxz, polygon_area_3d
from ..model.link_display import max_link_rotational_stiffness, max_link_translational_stiffness
from ..model.sap_data import FrameElement, Node, ShellSection
from ..utils import (
    DEFAULT_RHO_MC_SI,
    force_unit_label,
    g_from_units,
    length_scale_factor,
    length_unit_label,
    mass_density_scale_factor,
)
from .preprocessor import _resolve_rigid_offset_method
from .releases import end_released_dofs, plan_releases

logger = logging.getLogger(__name__)

# ── Combined hinge + release spring ────────────────────────────────
# The lumped-hinge zeroLength uses ``-orient (vx, vz)`` (see
# ``_create_lumped_hinges``), so its local DOFs 2/3 (shear) and 5/6 (moments)
# are swapped relative to the natural SAP2000/OpenSees numbering
# ``[P, V2, V3, T, M2, M3]`` used by the release planner.  Map each hinge
# material slot (0-based) to the natural release-DOF index it physically
# carries, so a released DOF's spring can be swapped into the correct slot of
# a merged hinge+release zeroLength (shear/moment swaps are immaterial for the
# symmetric retained rigid springs; only the released DOFs are re-placed).
_HINGE_SLOT_TO_RELEASE_DOF = (0, 2, 1, 3, 5, 4)

#: Base tag for the merged hinge+release springs' Elastic materials — a high,
#: dedicated band (cf. the panel-zone springs at 900001) clear of the regular
#: material block, the standalone release block (``max(material_tags) + 1000``),
#: the brace-truss Hysteretic block (100000) and the fiber block (1000001).
_MERGED_RELEASE_MAT_BASE = 500000

# ── In-basic-system geometrically-nonlinear fiber elements ──────────
# These carry P-δ (member bow) inside the element — one element per member —
# while P-Δ (chord sway) still comes from the geomTransf (e.g. 'PDelta').
# They want Gauss-Legendre integration with several points to resolve the bow.
_GEOM_NL_FIBER_ELEMENTS = frozenset({"dispBeamColumnNL", "forceBeamColumnCBDI", "mixedBeamColumn"})
_GEOM_NL_NUM_INT_PTS = 5

#: Near-rigid yield rotation (rad) for the ``Joint3D`` EPP springs — the
#: benchmark's peak-only convention (only the peak moment is validated, so the
#: elastic stiffness is made effectively rigid until yield).
_JOINT3D_YIELD_ROTATION = 1.0e-5


def _shell_section_widths(mesh_model) -> dict[str, float]:
    """Characteristic in-plane width per shell section, from the mesh's areas.

    A :class:`~fea_toolkit.model.sap_data.ShellSection` stores its stiffness as
    a thickness — per unit width — so its membrane ``E·t`` and flexural
    ``E·t³/12`` must be multiplied by a physical width before they can be
    compared against a frame member's ``E·A`` / ``E·I``.  The width is derived
    from the shell elements actually assigned to each section: the square root
    of the element's in-plane area (a characteristic length in the model's own
    length units), taking the largest across each section's areas so the
    stiffest shell strip sets the scale.

    Args:
        mesh_model: A :class:`~fea_toolkit.model.mesh_model.MeshModel` (or any
            object exposing ``area_elements``, ``area_assignments``,
            ``loads_only_area_ids`` and ``nodes``).

    Returns:
        ``{section_name: width}`` for every section assigned to at least one
        active, stiffness-bearing area whose corner nodes all resolve and whose
        in-plane area is positive; ``{}`` when the mesh carries no usable area
        geometry.  Loads-only, opening and null areas are excluded (they carry
        no shell stiffness), matching ``_create_shell_elements``; an area with
        a missing corner node is skipped entirely rather than accepted as a
        smaller (partial) polygon.
    """
    area_elements = getattr(mesh_model, "area_elements", None) or {}
    area_assignments = getattr(mesh_model, "area_assignments", None) or {}
    nodes = getattr(mesh_model, "nodes", None) or {}
    loads_only = getattr(mesh_model, "loads_only_area_ids", None) or set()
    widths: dict[str, float] = {}
    for area in area_elements.values():
        # Skip loads-only areas (mass but no shell stiffness) and opening /
        # null (void / geometric) areas, mirroring _create_shell_elements —
        # none of these contributes to a shell section's physical width.
        if area.area_id in loads_only:
            continue
        if getattr(area, "opening", False) or getattr(area, "null", False):
            continue
        if getattr(area, "inactive", False):
            continue
        sec_name = area_assignments.get(area.area_id)
        if not sec_name:
            continue
        pts = []
        for nid in area.node_ids:
            nd = nodes.get(nid)
            if nd is None:
                break
            pts.append((nd.x, nd.y, nd.z))
        if len(pts) != len(area.node_ids):
            continue
        area_mag = polygon_area_3d(pts)
        if area_mag <= 0.0:
            continue
        width = math.sqrt(area_mag)
        if width > widths.get(sec_name, 0.0):
            widths[sec_name] = width
    return widths


def _model_characteristic_length(mesh_model) -> float:
    """A representative model length for stiffness scaling (``0.0`` if unknown).

    Used only to convert a link spring stiffness into a beam rigidity by
    multiplying by a length: a translational spring (``F/L``) × length →
    axial rigidity (``F``), and a rotational spring (``F·L``) × length →
    flexural rigidity (``F·L²``).  The longest link I→J span is the natural
    scale for a link-only model; when the mesh carries no links the node
    bounding-box diagonal is the fallback.  Both are expressed in the model's
    own length units, so the resulting rigidities stay unit-consistent across
    N-m / N-mm / kip-in models.
    """
    links = getattr(mesh_model, "links", None) or []
    nodes = getattr(mesh_model, "nodes", None) or {}
    best = 0.0
    for link in links:
        ni = nodes.get(getattr(link, "node_i", ""))
        nj = nodes.get(getattr(link, "node_j", ""))
        if ni is not None and nj is not None:
            best = max(best, math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z))
    if best <= 0.0 and nodes:
        xs = [n.x for n in nodes.values()]
        ys = [n.y for n in nodes.values()]
        zs = [n.z for n in nodes.values()]
        best = math.hypot(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
    return best


def _trilinear_backbone(
    ei1: float, ei2: float, ei3: float, d1: float, d2: float
) -> tuple[float, float, float]:
    """Validate a trilinear M-phi backbone and derive its first two corners.

    The Ohtori ``mat_tbl`` backbone has three flexural slopes -- elastic ``EI1``
    (0 -> d1), post-yield ``EI2`` (d1 -> d2), hardening ``EI3`` (d2 -> inf) --
    and the two break curvatures ``d1``/``d2``.  This helper validates the
    backbone and derives the first two corner moments shared by every trilinear
    hinge formulation (``beamWithHinges``, the lumped ``Hysteretic`` hinge, and
    the two-``Steel02``-in-parallel decomposition).

    ``EI3`` may be zero (perfectly plastic beyond ``d2``) -- that is *not*
    invalid.  Callers that need a non-zero hardening slope (the ``Hysteretic``
    branches, which need a finite third corner) use the returned ``ei3_eff``
    fallback (``EI2 * 0.02``); :func:`_parallel_steel02_trilinear` consumes the
    *raw* ``ei3``.

    Args:
        ei1: Elastic flexural slope (moment per curvature), model units.
        ei2: Post-yield flexural slope.
        ei3: Hardening flexural slope (``0`` for perfectly plastic beyond d2).
        d1: First (yield) break curvature.
        d2: Second break curvature.

    Returns:
        ``(my_tri, m2, ei3_eff)`` -- the first yield moment ``EI1*d1``, the
        second corner moment ``My + EI2*(d2 - d1)``, and the effective hardening
        slope (``ei3`` when positive, else ``EI2 * 0.02``).

    Raises:
        ValueError: For a non-positive backbone (``ei1``, ``ei2`` or ``d1``) or
            non-monotonic break curvatures (``d2 <= d1``).
    """
    if ei1 <= 0.0 or ei2 <= 0.0 or d1 <= 0.0 or d2 <= d1:
        raise ValueError(
            f"trilinear backbone needs ei1>0, ei2>0, d1>0, d2>d1 "
            f"(got ei1={ei1}, ei2={ei2}, d1={d1}, d2={d2})"
        )
    my_tri = ei1 * d1
    m2 = my_tri + ei2 * (d2 - d1)
    ei3_eff = ei3 if ei3 > 0.0 else ei2 * 0.02
    return my_tri, m2, ei3_eff


def _parallel_steel02_trilinear(
    ei1: float, ei2: float, ei3: float, d1: float, d2: float
) -> tuple[dict[str, float], dict[str, float]]:
    """Decompose a trilinear M-φ backbone into two Steel02 springs in parallel.

    The Ohtori ``mat_tbl`` backbone has three flexural slopes — elastic ``EI1``
    (0 → d1), post-yield ``EI2`` (d1 → d2), hardening ``EI3`` (d2 → ∞).  Two
    bilinear springs summed at the shared curvature (``uniaxialMaterial
    Parallel``) reproduce it exactly:

    * spring A yields first (at ``d1``) and hardens at ``H_A = EI3``;
    * spring B yields second (at ``d2``) and is perfectly plastic (``H_B = 0``).

    The combined slopes are ``EI1 = E_A + E_B``, ``EI2 = H_A + E_B``,
    ``EI3 = H_A``, which solves to ``E_A = EI1 − EI2 + EI3``,
    ``E_B = EI2 − EI3``.  The two ``Steel02`` springs use the
    Giuffré–Menegotto–Pinto transition, which rounds the trilinear corners — the
    analogue of the benchmark ``Nonlin12`` S-function's yield-index α
    interpolation (absent from the sharp-break ``Hysteretic`` hinge).

    Args:
        ei1: Elastic flexural slope (moment per curvature), model units.
        ei2: Post-yield flexural slope.
        ei3: Hardening flexural slope (``0`` for perfectly-plastic beyond ``d2``).
        d1: First (yield) break curvature.
        d2: Second break curvature.

    Returns:
        ``(spring_a, spring_b)`` — ``Steel02`` parameter dicts with keys ``fy``
        (yield moment), ``E0`` (initial tangent) and ``b`` (hardening ratio).

    Raises:
        ValueError: For a non-positive backbone, or one whose slopes cannot be
            split into two positive springs (needs ``EI3 < EI2`` and
            ``EI1 + EI3 > EI2``, i.e. a monotonic softening trilinear).
    """
    _trilinear_backbone(ei1, ei2, ei3, d1, d2)  # shared backbone validation
    e_b = ei2 - ei3
    e_a = ei1 - ei2 + ei3
    if e_a <= 0.0 or e_b <= 0.0 or ei3 < 0.0:
        raise ValueError(
            f"trilinear backbone not decomposable into two positive springs "
            f"(need 0 <= EI3 < EI2 and EI1 + EI3 > EI2; "
            f"got EI1={ei1}, EI2={ei2}, EI3={ei3})"
        )
    return (
        {"fy": e_a * d1, "E0": e_a, "b": ei3 / e_a},
        {"fy": e_b * d2, "E0": e_b, "b": 0.0},
    )


def _validate_hinge_pairing(hinge_model: Optional[str], hinge_backbone: Optional[str]) -> None:
    """Validate a ``hinge_model``/``hinge_backbone`` pairing before path selection.

    Raises:
        ValueError: When ``beam_with_hinges`` is paired with a backbone other
            than the three it supports, or when ``lumped`` is paired with a
            ``beamWithHinges``-only backbone (``trilinear_steel02`` /
            ``trilinear_clough``) that would otherwise silently fall through to
            the ASCE 41 lumped hinge.
    """
    if hinge_model == "beam_with_hinges":
        allowed = ("trilinear", "trilinear_steel02", "trilinear_clough")
        if hinge_backbone not in allowed:
            raise ValueError(
                f"hinge_model='beam_with_hinges' requires hinge_backbone in "
                f"{allowed}; got {hinge_backbone!r}"
            )
    elif hinge_model == "lumped" and hinge_backbone in ("trilinear_steel02", "trilinear_clough"):
        raise ValueError(
            f"hinge_backbone={hinge_backbone!r} is a beamWithHinges-only "
            "formulation; use hinge_model='beam_with_hinges' (not 'lumped')"
        )


def _imk_bilin_args(
    params: dict[str, float], k0: float, my_pos: float, my_neg: float
) -> tuple[float, ...]:
    """Map a stamped ``imk_params`` dict to the ``IMKBilin`` material's positional args.

    The ``IMKBilin`` (modified Ibarra–Krawinkler, bilinear hysteretic — **steel**)
    signature is ``IMKBilin matTag Ke dp_pos dpc_pos du_pos Fy_pos FmaxFy_pos
    FresFy_pos dp_neg dpc_neg du_neg Fy_neg FmaxFy_neg FresFy_neg Lamda_S
    Lamda_C Lamda_K c_S c_C c_K D_pos D_neg``.  ``FmaxFy`` = capping ratio
    (``mc_my``), ``FresFy`` = residual ratio (``res``); all strengths and
    deformations are positive (``Fy_neg`` = ``-my_neg``).  A missing ``theta_u``
    falls back to ``theta_p + theta_pc`` — the *no-plateau* ``θu``, deliberately
    the **conservative** choice: a smaller ``du`` drops the hinge to zero
    strength earlier (predicts collapse sooner) than the calibrated
    ``"plateau"`` convention (``θp + θpc + 0.02``), so an uncalibrated
    hand-built dict never overstates ductility.
    """
    theta_p_pos = float(params.get("theta_p_pos", 0.0))
    theta_p_neg = float(params.get("theta_p_neg", 0.0))
    theta_pc_pos = float(params.get("theta_pc_pos", 0.0))
    theta_pc_neg = float(params.get("theta_pc_neg", 0.0))
    theta_u_pos = float(params.get("theta_u_pos", 0.0))
    theta_u_neg = float(params.get("theta_u_neg", 0.0))
    # Missing ``du`` → the conservative no-plateau fallback (``θp + θpc``).  A
    # smaller ``du`` collapses the hinge earlier than the calibrated
    # ``"plateau"`` default (``θp + θpc + 0.02``), so a hand-built dict never
    # overstates its ductility.  The calibration path resolves ``θu``
    # explicitly (see ``_resolve_theta_u``), so this only fires for
    # uncalibrated dicts.
    if theta_u_pos <= 0.0:
        theta_u_pos = theta_p_pos + theta_pc_pos
    if theta_u_neg <= 0.0:
        theta_u_neg = theta_p_neg + theta_pc_neg
    mc_my = float(params.get("mc_my", 1.0))
    res_pos = float(params.get("res_pos", 0.0))
    res_neg = float(params.get("res_neg", 0.0))
    # IMKBilin's post-capping stiffness is K_pc = -Fcap/dpc; the calibrated θpc is
    # the rotation over which M drops Mc -> Mr (K_pc = (Fres-Fcap)/θpc).  Map it.
    denom_pos = mc_my - res_pos
    dpc_pos = (mc_my * theta_pc_pos / denom_pos) if denom_pos > 0 else theta_pc_pos
    denom_neg = mc_my - res_neg
    dpc_neg = (mc_my * theta_pc_neg / denom_neg) if denom_neg > 0 else theta_pc_neg
    return (
        k0,
        theta_p_pos,
        dpc_pos,
        theta_u_pos,
        my_pos,
        mc_my,
        res_pos,
        theta_p_neg,
        dpc_neg,
        theta_u_neg,
        -my_neg,  # Fy_neg (positive magnitude)
        mc_my,
        res_neg,
        float(params.get("lamda_S", 0.0)),
        float(params.get("lamda_C", 0.0)),
        float(params.get("lamda_K", 0.0)),
        float(params.get("c_S", 1.0)),
        float(params.get("c_C", 1.0)),
        float(params.get("c_K", 1.0)),
        float(params.get("D_pos", 1.0)),
        float(params.get("D_neg", 1.0)),
    )


def _imk_peak_oriented_args(
    params: dict[str, float], k0: float, my_pos: float, my_neg: float
) -> tuple[float, ...]:
    """Map a stamped ``imk_params`` dict to the ``IMKPeakOriented`` material's args.

    ``IMKPeakOriented`` is the peak-oriented IMK hysteretic law — the IK-2005
    (PEER 2005/06) reference.  It shares ``IMKBilin``'s backbone
    parameterisation (``Ke``, ``dp``, ``dpc``, ``du``, ``Fy``, ``FmaxFy``,
    ``FresFy`` per side, then the cyclic-deterioration parameters) but adds the
    **accelerated-reloading** deterioration mode, so its signature is::

        IMKPeakOriented matTag Ke dp_pos dpc_pos du_pos Fy_pos FmaxFy_pos
            FresFy_pos dp_neg dpc_neg du_neg Fy_neg FmaxFy_neg FresFy_neg
            Lamda_S Lamda_C Lamda_A Lamda_K c_S c_C c_A c_K D_pos D_neg

    i.e. :func:`_imk_bilin_args`'s 21 values with ``Lamda_A`` inserted after
    ``Lamda_C`` and ``c_A`` after ``c_C``.  The post-capping ``dpc`` and
    ``theta_u`` conventions are those of :func:`_imk_bilin_args`.  ``Lamda_A``
    and ``c_A`` default to ``0.0`` / ``1.0`` (no accelerated-reloading
    deterioration — the IK-2005 reference ``γs,c,k,a = ∞`` case).
    """
    base = _imk_bilin_args(params, k0, my_pos, my_neg)
    lamda_a = float(params.get("lamda_A", 0.0))
    c_a = float(params.get("c_A", 1.0))
    # base: k0, dp, dpc, du, Fy, FmaxFy, FresFy (pos), dp, dpc, du, Fy, FmaxFy,
    # FresFy (neg), Lamda_S, Lamda_C, Lamda_K, c_S, c_C, c_K, D_pos, D_neg.
    return (
        *base[:15],  # k0 .. Lamda_C
        lamda_a,
        *base[15:18],  # Lamda_K, c_S, c_C
        c_a,
        *base[18:],  # c_K, D_pos, D_neg
    )


def _imk_member_params(elem: "FrameElement", sec) -> Optional[dict[str, float]]:
    """Resolve element- then section-level ``imk_params`` for *elem*.

    The element-level ``imk_params`` (per-member, length-corrected) is
    authoritative; the section-level ``Section.imk_params`` is a summary fallback
    (stamped on the 3-story SAC sections for readability).  Returns ``None`` when
    the member carries no IMK calibration.
    """
    params = getattr(elem, "imk_params", None)
    if params is None:
        params = getattr(sec, "imk_params", None)
    return params


def _imk_end_params(elem: "FrameElement", sec, k: int, n: int) -> Optional[dict[str, float]]:
    """Resolve the IMK calibration for member end ``k`` (``0`` = start, ``n`` = end).

    Mirrors :meth:`ElementMixin._create_segment_hinge_materials`'s resolution
    order — the per-end override (``imk_params_i`` at ``k == 0``,
    ``imk_params_j`` at ``k == n``), then the element-, then the section-level
    ``imk_params``.  Returns ``None`` when the end carries no IMK calibration
    (a plain elastic connection, no hinge).
    """
    if k == 0:
        params = getattr(elem, "imk_params_i", None)
    elif k == n:
        params = getattr(elem, "imk_params_j", None)
    else:
        params = None
    if params is None:
        params = _imk_member_params(elem, sec)
    return params


def _bar_slip_unit(units: dict) -> str:
    """Map model units to the native ``BarSlip`` ``unit`` string.

    The OpenSees ``BarSlip`` ``unit`` flag encodes a (force, length, stress)
    triple — ``"Pa"`` (N, m), ``"MPa"`` (N, mm), ``"psi"`` (lb, in), ``"psf"``
    (lb, ft), ``"ksi"`` (kip, in), ``"ksf"`` (kip, ft) — and its empirical
    bond-strength coefficients are fit to that specific system, with the
    material's force/tangent output landing in that system's force unit (N, lb
    or kip).  Only those six native systems are supported: the material's
    response cannot be rescaled to a *different* force unit (e.g. kN) without
    distorting the ``sqrt(fc)`` bond term, so systems such as kN-m / kN-mm are
    rejected rather than silently misread.

    Args:
        units: Model units dict, e.g. ``{"F": "N", "L": "mm", "T": "C"}``.

    Returns:
        The ``BarSlip`` unit flag for the model's native (force, length)
        system.

    Raises:
        ValueError: For any system other than the six native ``BarSlip`` systems.
    """
    fu = force_unit_label(units)
    lu = length_unit_label(units)
    direct = {
        ("N", "m"): "Pa",
        ("N", "mm"): "MPa",
        ("lb", "in"): "psi",
        ("lb", "ft"): "psf",
        ("kip", "in"): "ksi",
        ("kip", "ft"): "ksf",
    }.get((fu, lu))
    if direct is None:
        raise ValueError(
            f"BarSlip does not support the model unit system ({fu}, {lu}); "
            "the material's force/tangent response is produced in N (Pa/MPa), "
            "lb (psi/psf) or kip (ksi/ksf) and cannot be rescaled to kN.  "
            "Supported systems: (N,m), (N,mm), (lb,in), (lb,ft), (kip,in), (kip,ft)."
        )
    return direct


def _bar_slip_args(group, fc: float, wid: float, dep: float, bond: str, units: dict) -> tuple:
    """The 14-argument ``BarSlip`` tuple for one bar group (model units).

    The trailing ``damage``/``unit`` pair is passed explicitly so OpenSees
    never infers the unit system from the ``fc`` magnitude.  The stress inputs
    are passed through unchanged: every accepted model system (see
    :func:`_bar_slip_unit`) is already a native ``BarSlip`` system, so the
    model-unit stresses *are* the material's native stresses and the material's
    force/tangent response lands in the model force unit directly.  No force
    factor is applied to the inputs — scaling ``fc`` (whose square root drives
    the bond strength) and ``fy``/``Es`` (whose ratio drives the confinement
    term) by a common factor would distort the calibrated response.
    """
    unit_str = _bar_slip_unit(units)
    return (
        fc,
        group.fy,
        group.es,
        group.fu,
        group.esh,
        group.dbar,
        group.ljoint,
        group.nbars,
        wid,
        dep,
        bond,
        group.location,
        "damage1",
        unit_str,
    )


def _member_stiffness_scale(mesh_model) -> tuple[float, float, float]:
    """``(max_EA, max_EI, max_E)`` of the model's usable section/material stiffness.

    Shared by :meth:`~fea_toolkit.opensees._elements.ElementMixin._rigid_section_properties`
    and :meth:`~fea_toolkit.opensees._elements.ElementMixin._rigid_section_has_scale`
    so the two cannot drift.  Shell sections contribute their per-unit-width
    membrane / flexural stiffness scaled by the assigned area's in-plane width
    (see :func:`_shell_section_widths`); frame sections contribute ``E·A`` /
    ``E·I`` directly.  Sections whose material reference is missing (or whose
    ``E`` is non-positive) contribute nothing.
    """
    max_EA = 0.0
    max_EI = 0.0
    max_E = 0.0
    sections = getattr(mesh_model, "sections", {}) or {}
    materials = getattr(mesh_model, "materials", {}) or {}
    shell_widths = _shell_section_widths(mesh_model)
    for sec in sections.values():
        mat = materials.get(getattr(sec, "material", ""))
        E = float(getattr(mat, "E_mod", 0.0) or 0.0) if mat is not None else 0.0
        if E <= 0.0:
            continue
        if isinstance(sec, ShellSection):
            t = float(getattr(sec, "thickness", 0.0) or 0.0)
            if t > 0.0:
                # A shell's E·t and E·t³/12 are per-unit-width stiffnesses;
                # scale them by a physical in-plane width (model length
                # units) so they compare against frame E·A / E·I in the same
                # units.  With no assigned area geometry the width is
                # unknowable — fall back to the unit-width value.
                width = shell_widths.get(getattr(sec, "name", ""), 0.0)
                if width <= 0.0:
                    width = 1.0
                max_EA = max(max_EA, E * t * width)
                max_EI = max(max_EI, E * (t**3) / 12.0 * width)
                max_E = max(max_E, E)
            continue
        A = float(getattr(sec, "A", 0.0) or 0.0)
        sec_I = max(
            float(getattr(sec, "I33", 0.0) or 0.0),
            float(getattr(sec, "I22", 0.0) or 0.0),
        )
        max_EA = max(max_EA, E * A)
        max_EI = max(max_EI, E * sec_I)
        max_E = max(max_E, E)
    return max_EA, max_EI, max_E


class ElementMixin:
    """Frame/wall/shell element creation, brace selection, and lumped hinges."""

    def _create_wall_elements(self) -> None:
        """Create wall macro-elements from MeshModel.wall_elements.

        Dispatches on each :class:`~fea_toolkit.model.mesh_model.WallElement`
        ``element_type`` / ``material_type``:

        * ``SFI_MVLEM_3D`` / ``E_SFI_MVLEM_3D`` — per-fibre FSAM nD
          materials::

              element <TYPE> eleTag iNode jNode kNode lNode m \\
                  -thick *t -width *w -mat *matTags <-CoR c> ...

        * ``MVLEM_3D`` — per-fibre uniaxial concrete + steel + shear::

              element MVLEM_3D eleTag iNode jNode kNode lNode m \\
                  -thick *t -width *w -rho *rho \\
                  -matConcrete *concTags -matSteel *steelTags \\
                  -matShear shearTag <-CoR c> ...

        Node IDs are resolved to tags via ``mesh_model.nodes``.  FSAM
        names resolve via ``_nd_material_tags`` (populated by
        :meth:`_create_fsam_materials`); uniaxial names via
        ``self.material_tags``.  This method runs **after**
        :meth:`_create_fsam_materials` and **before**
        :meth:`_create_shell_elements`.
        """
        if not self.mesh_model.wall_elements:
            return

        _nd_tags = getattr(self, "_nd_material_tags", {})
        created = 0
        for wall in self.mesh_model.wall_elements.values():
            elem_type = wall.element_type or wall.material_type

            # Resolve node IDs → tags
            node_tags = []
            skip = False
            for nid in wall.node_ids:
                node = self.mesh_model.nodes.get(nid)
                if node is None:
                    self._log.warning(
                        "elements",
                        f"Wall element '{wall.elem_id}': node '{nid}' not found in mesh — skipping",
                    )
                    skip = True
                    break
                node_tags.append(node.node_tag)
            if skip:
                continue

            if wall.material_type == "uniaxial":
                created += self._create_mvlem3d_wall(wall, node_tags, elem_type)
            else:
                created += self._create_fsam_wall(wall, node_tags, elem_type, _nd_tags)

        self._log.info("elements", f"Created {created} wall element(s)")

    def _create_fsam_wall(self, wall, node_tags: list, elem_type: str, _nd_tags: dict) -> int:
        """Emit an SFI_MVLEM_3D / E_SFI_MVLEM_3D element (per-fibre FSAM)."""
        mat_tags = []
        for name in wall.fsam_material_names:
            tag = _nd_tags.get(name)
            if tag is None:
                logger.warning(
                    "  ⚠ Wall element '%s': FSAM nD material '%s' not found in "
                    "_nd_material_tags — skipping element",
                    wall.elem_id,
                    name,
                )
                return 0
            mat_tags.append(tag)

        args: list = [
            wall.elem_tag,
            *node_tags,
            wall.m,
            "-thick",
            *wall.thick,
            "-width",
            *wall.width,
            "-mat",
            *mat_tags,
            "-CoR",
            wall.CoR,
        ]
        if wall.ThickMod is not None:
            args.extend(["-ThickMod", wall.ThickMod])
        if wall.Poisson is not None:
            args.extend(["-Poisson", wall.Poisson])
        if wall.Density is not None:
            args.extend(["-Density", wall.Density])

        ops.element(elem_type, *args)
        self._log.debug("elements", f"{elem_type} tag={wall.elem_tag} nodes={node_tags} m={wall.m}")
        return 1

    def _create_mvlem3d_wall(self, wall, node_tags: list, elem_type: str) -> int:
        """Emit an MVLEM_3D element (per-fibre uniaxial concrete/steel + shear).

        When ``wall.rho`` is absent, the per-fibre mass density defaults
        to the referenced concrete's ``unit_weight`` divided by
        :func:`~fea_toolkit.utils.g_from_units` (unit-consistent with the
        model), else ``DEFAULT_RHO_MC_SI`` scaled to model units — never
        a hardcoded SI literal.
        """

        def _resolve(names) -> Optional[list]:
            tags = []
            for name in names or []:
                tag = self.material_tags.get(name)
                if tag is None:
                    return None
                tags.append(tag)
            return tags

        conc_tags = _resolve(wall.concrete_names)
        steel_tags = _resolve(wall.steel_names)
        shear_tag = self.material_tags.get(wall.shear_name) if wall.shear_name else None
        if wall.rho:
            rho = wall.rho
        else:
            # Unit-aware fallback density: prefer the wall's concrete
            # material unit weight (mass density = unit_weight / g), else
            # the SI default scaled to model units — never a
            # unit-specific literal like 2400 kg/m³.
            _conc_name = (wall.concrete_names or [None])[0]
            _conc_mat = self.mesh_model.materials.get(_conc_name) if _conc_name else None
            _uw = float(getattr(_conc_mat, "unit_weight", 0.0) or 0.0)
            if _uw > 0.0:
                _rho_default = _uw / g_from_units(self.mesh_model.units)
            else:
                _rho_default = DEFAULT_RHO_MC_SI * mass_density_scale_factor(self.mesh_model.units)
            rho = [_rho_default] * wall.m
        if conc_tags is None or steel_tags is None or shear_tag is None:
            logger.warning(
                "  ⚠ Wall element '%s': missing uniaxial material "
                "tag (concrete/steel/shear) — skipping element",
                wall.elem_id,
            )
            return 0

        args: list = [
            wall.elem_tag,
            *node_tags,
            wall.m,
            "-thick",
            *wall.thick,
            "-width",
            *wall.width,
            "-rho",
            *rho,
            "-matConcrete",
            *conc_tags,
            "-matSteel",
            *steel_tags,
            "-matShear",
            shear_tag,
            "-CoR",
            wall.CoR,
        ]
        if wall.ThickMod is not None:
            args.extend(["-ThickMod", wall.ThickMod])
        if wall.Poisson is not None:
            args.extend(["-Poisson", wall.Poisson])
        if wall.Density is not None:
            args.extend(["-Density", wall.Density])

        ops.element(elem_type, *args)
        self._log.debug("elements", f"{elem_type} tag={wall.elem_tag} nodes={node_tags} m={wall.m}")
        return 1

    def _build_frame_tag_map(self) -> None:
        """Pre-compute frame element tags before creating elements.

        Ensures shell element tag assignment can avoid clashing with frame
        element tags, and that collision-resolved frame children (from
        shell-node splitting) start above the reserved area-offset link tags.
        """
        elements = self.mesh_model.frame_elements
        # Shell-split frame children inherit their parent's ``elem_tag`` and are
        # assigned fresh sequential tags on collision.  Start those above the
        # area-offset link tags (which share the element-tag namespace), so a
        # split child never reuses a reserved link tag.
        max_rigid_tag = max((r[3] for r in self._offset_rigid_links), default=0)
        next_tag = max_rigid_tag + 1
        self.frame_tag_map = {}
        used_tags: set[int] = set()
        for eid, elem in elements.items():
            if getattr(elem, "inactive", False):
                continue
            if elem.elem_tag in used_tags:
                tag = next_tag
                next_tag += 1
            else:
                tag = elem.elem_tag if elem.elem_tag > 0 else next_tag
                next_tag = max(next_tag, tag + 1)
            used_tags.add(tag)
            self.frame_tag_map[eid] = tag

    def _create_elements(self) -> None:
        """Create OpenSees frame elements from MeshModel."""
        from ..model.geometry import subdivide_elements

        self._log.info("elements", "Creating frame elements...")

        elements = self.mesh_model.frame_elements
        assignments = self.mesh_model.frame_assignments
        dist_loads = self.mesh_model.frame_dist_loads
        rigid_links: list[tuple] = []

        # Save canonical state on first brace subdivision so
        # _restore_brace_canonical_state() can restore it on repeated builds.
        # Use deep copies to prevent shared mutable state with the MeshModel.
        if (
            self.config.get("subdivide_braces")
            and self._brace_selection
            and not hasattr(self, "_brace_canonical")
        ):
            self._brace_canonical = {
                "frame_elements": copy.deepcopy(self.mesh_model.frame_elements),
                "frame_assignments": copy.deepcopy(self.mesh_model.frame_assignments),
                "nodes": copy.deepcopy(self.mesh_model.nodes),
                "frame_dist_loads": copy.deepcopy(self.mesh_model.frame_dist_loads),
            }

        # Brace subdivision (Approach A) — before element creation loop so
        # child sub-elements are processed by _add_beam_column below.
        if self.config.get("subdivide_braces") and self._brace_selection:
            n_seg = self.config.get("brace_n_segments", 4)
            imperf = self.config.get("brace_imperfection_ratio", 1.0 / 500.0)
            end_off = self.config.get("brace_end_offset", 0.0)
            nodes = self.mesh_model.nodes
            max_elem_tag = max((e.elem_tag for e in elements.values()), default=0)
            max_node_tag = max(self._created_node_tags, default=0)
            try:
                max_ops_tag = max(ops.getEleTags(), default=0)
            except Exception:
                max_ops_tag = 0
            max_rigid_tag = max((r[3] for r in self._offset_rigid_links), default=0)
            next_tag = max(max_elem_tag, max_node_tag, max_ops_tag, max_rigid_tag) + 1
            elements, assignments, nodes, next_tag, rigid_links = subdivide_elements(
                elements,
                assignments,
                nodes,
                n_segments=n_seg,
                imperfection_ratio=imperf,
                brace_ids=self._brace_selection,
                end_offset=end_off,
                next_tag=next_tag,
            )
            self.mesh_model.frame_elements = elements
            self.mesh_model.frame_assignments = assignments
            self.mesh_model.nodes = nodes
            # Rebuild frame tag map so children get OpenSees tags
            self._build_frame_tag_map()
            # Create OpenSees nodes for subdivision / offset nodes
            for nd in nodes.values():
                if nd.node_tag not in self._created_node_tags:
                    ops.node(nd.node_tag, nd.x, nd.y, nd.z)
                    self._created_node_tags.add(nd.node_tag)
            # Redistribute distributed loads from subdivided braces to children
            # Each child gets a proportional share of the parent's load range.
            from ..model.sap_data import FrameDistributedLoad as _FDL

            new_dist_loads: list = []
            for ld in dist_loads:
                if ld.frame_id not in self._brace_selection:
                    new_dist_loads.append(ld)
                    continue
                # Parent was subdivided — distribute to each child
                parent = self.mesh_model.frame_elements.get(ld.frame_id)
                if parent is None or not hasattr(parent, "child_ids"):
                    new_dist_loads.append(ld)
                    continue
                total_len = ld.dist_b - ld.dist_a if ld.dist_b > ld.dist_a else 0.0
                n_child = len(parent.child_ids)
                for ci, child_id in enumerate(parent.child_ids):
                    child_start = ld.dist_a + total_len * (ci / n_child)
                    child_end = ld.dist_a + total_len * ((ci + 1) / n_child)
                    # Compute child-specific rdist values proportional to the
                    # child's segment within the parent's parametric range.
                    parent_rdist_range = ld.rdist_b - ld.rdist_a
                    child_rdist_a = ld.rdist_a + parent_rdist_range * (ci / n_child)
                    child_rdist_b = ld.rdist_a + parent_rdist_range * ((ci + 1) / n_child)
                    new_dist_loads.append(
                        _FDL(
                            pattern=ld.pattern,
                            frame_id=child_id,
                            direction=ld.direction,
                            load_type=ld.load_type,
                            shape=ld.shape,
                            val_a=ld.val_a,
                            val_b=ld.val_b,
                            rdist_a=child_rdist_a,
                            rdist_b=child_rdist_b,
                            dist_a=child_start,
                            dist_b=child_end,
                        )
                    )
            self.mesh_model.frame_dist_loads = new_dist_loads

        for eid, elem in elements.items():
            if getattr(elem, "inactive", False):
                continue

            tag = self.frame_tag_map.get(eid)
            if tag is None:
                continue

            self._add_beam_column(elem, tag, elements, assignments)

        # Rigid link section — created once (shared with the retained-joint ties
        # emitted by _create_rc_joints) and reused for both brace subdivision
        # links and frame-end offset links.
        if rigid_links or self._offset_rigid_links:
            self._ensure_rigid_section()

        # Rigid links from brace subdivision
        if rigid_links:
            for _link_id, _node_i_id, _node_j_id, link_tag in rigid_links:
                nd_i = self.mesh_model.nodes.get(_node_i_id)
                nd_j = self.mesh_model.nodes.get(_node_j_id)
                if nd_i is None or nd_j is None:
                    continue
                ni_tag = nd_i.node_tag
                nj_tag = nd_j.node_tag
                dx = float(nd_j.x - nd_i.x)
                dy = float(nd_j.y - nd_i.y)
                dz = float(nd_j.z - nd_i.z)
                vecxz = get_SAP_vecxz(np.array([dx, dy, dz]), 0.0)
                ops.geomTransf("Linear", link_tag, *vecxz)
                ops.element(
                    "elasticBeamColumn",
                    link_tag,
                    ni_tag,
                    nj_tag,
                    self._rigid_section_tag,
                    link_tag,
                    "-mass",
                    0.0,
                )
                self._rigid_link_elems[_link_id] = link_tag

        # Rigid links from frame end offsets
        # The Preprocessor returns (link_id, node_i, node_j, link_tag) tuples.
        # node_i and node_j are string node IDs — resolve to numeric tags.
        if self._offset_rigid_links:
            # Resolve the MPC flag through the single spelling so the new
            # ``rigid_offset_method="mpc"`` key actually emits MPCs (the
            # legacy ``rigid_link_mpc`` boolean maps onto it in
            # ``_rigid_offset_method``) — reading the boolean directly here
            # silently degrades ``"mpc"`` to stiff elastic links.
            _mpc = self._rigid_offset_method() == "mpc"
            for _link_id, _node_i_id, _node_j_id, link_tag in self._offset_rigid_links:
                nd_i = self.mesh_model.nodes.get(_node_i_id)
                nd_j = self.mesh_model.nodes.get(_node_j_id)
                if nd_i is None or nd_j is None:
                    continue
                ni_tag = nd_i.node_tag
                nj_tag = nd_j.node_tag
                if _mpc:
                    # MPC rigid link (ops.rigidLink "beam"): the original
                    # joint node is the master, the offset node the slave.
                    # Avoids the ill-conditioning of very stiff elastic
                    # links under PDelta (which fails at the gravity stage).
                    _off_i = _node_i_id.endswith(("_off_i", "_off_j"))
                    _off_j = _node_j_id.endswith(("_off_i", "_off_j"))
                    if _off_i and not _off_j:
                        _master_tag, _slave_tag = nj_tag, ni_tag
                    elif _off_j and not _off_i:
                        _master_tag, _slave_tag = ni_tag, nj_tag
                    else:
                        # Neither id carries a frame ``_off_i``/``_off_j``
                        # suffix.  Area-offset links are ordered
                        # ``(joint, offset_node)`` and their ``{joint}_off``
                        # node does not match that suffix either, so treating
                        # node_i as the master and node_j as the slave is the
                        # correct fallback for both conventions.
                        _master_tag, _slave_tag = ni_tag, nj_tag
                    ops.rigidLink("beam", _master_tag, _slave_tag)
                    self._rigid_link_elems[_link_id] = _slave_tag
                    continue
                # Compute vecxz for vertical/horizontal links (same convention as _add_beam_column)
                dx = float(nd_j.x - nd_i.x)
                dy = float(nd_j.y - nd_i.y)
                dz = float(nd_j.z - nd_i.z)
                vecxz = get_SAP_vecxz(np.array([dx, dy, dz]), 0.0)
                ops.geomTransf("Linear", link_tag, *vecxz)
                ops.element(
                    "elasticBeamColumn",
                    link_tag,
                    ni_tag,
                    nj_tag,
                    self._rigid_section_tag,
                    link_tag,
                    "-mass",
                    0.0,
                )
                self._rigid_link_elems[_link_id] = link_tag

        # Coincident shell↔frame node ties — the Preprocessor records a
        # ``(frame_node_id, shell_node_id)`` pair when an area-mesh corner node
        # was created on top of an existing frame joint.  Tying the two with an
        # equalDOF (rather than emitting a zero-length elastic beam) keeps the
        # shell coupled to the frame without a degenerate, ill-conditioned
        # element, and is populated mirror-symmetrically.  An offset-frame
        # endpoint that is already a ``rigidLink`` slave cannot be the retained
        # node of another MPC (the Transformation handler cannot chain it), so
        # such a pair is tied with a stiff ``zeroLength`` connector — an
        # element, not an MPC — while independent node pairs keep the direct
        # equalDOF.
        offset_mpc_slaves: set[str] = set()
        if self._rigid_offset_method() == "mpc":
            for _lid, _ni, _nj, _tag in self._offset_rigid_links:
                if _ni.endswith(("_off_i", "_off_j")):
                    offset_mpc_slaves.add(_ni)
                if _nj.endswith(("_off_i", "_off_j")):
                    offset_mpc_slaves.add(_nj)
        if offset_mpc_slaves:
            _E, _A, _I, _G, _J = self._rigid_section_properties()
            _L = _model_characteristic_length(self.mesh_model) or 1.0
            _k_t = max(_E * _A / _L, 1.0e3)
            _k_r = max(_E * _I / _L, 1.0e3)
            _mat_base = max(self.material_tags.values(), default=0) + 100_000
            try:
                _elem_base = max(ops.getEleTags(), default=0) + 1
            except Exception:
                _elem_base = max(self.frame_tag_map.values(), default=0) + 1
        for frame_id, shell_id in self._coincident_shell_ties:
            nd_f = self.mesh_model.nodes.get(frame_id)
            nd_s = self.mesh_model.nodes.get(shell_id)
            if nd_f is None or nd_s is None:
                continue
            if frame_id in offset_mpc_slaves:
                _mats = []
                for _k in (_k_t, _k_t, _k_t, _k_r, _k_r, _k_r):
                    ops.uniaxialMaterial("Elastic", _mat_base, _k)
                    _mats.append(_mat_base)
                    _mat_base += 1
                ops.element(
                    "zeroLength",
                    _elem_base,
                    nd_f.node_tag,
                    nd_s.node_tag,
                    "-mat",
                    *_mats,
                    "-dir",
                    1,
                    2,
                    3,
                    4,
                    5,
                    6,
                )
                _elem_base += 1
            else:
                ops.equalDOF(nd_f.node_tag, nd_s.node_tag, 1, 2, 3, 4, 5, 6)
        if self._coincident_shell_ties:
            self._log.info(
                "elements",
                f"Tied {len(self._coincident_shell_ties)} coincident shell↔frame node pair(s)",
            )

        n = len([e for e in elements.values() if not getattr(e, "inactive", False)])
        self._log.info("elements", f"Created {n} frame elements")

    def _rigid_offset_method(self) -> str:
        """Resolve how frame end offsets are carried onto the OpenSees model.

        Delegates to the shared :func:`_resolve_rigid_offset_method` in
        ``preprocessor.py`` so the Preprocessor and the builder use one
        spelling.
        """
        return _resolve_rigid_offset_method(self.config)

    def _ensure_rigid_section(self) -> int:
        """Return the shared rigid-link section tag, creating it at most once.

        Both the retained-joint ties (in ``_create_rc_joints``) and the elastic
        frame-offset / brace-subdivision arms (in ``_create_elements``) reuse the
        same stiff section, so a single allocation is shared between them; a
        model that needs only one of the two still gets the section on first use.
        ``build_domain`` resets ``self._rigid_section_tag`` to ``None`` on every
        rebuild, so the tag is recomputed fresh each build.
        """
        if getattr(self, "_rigid_section_tag", None) is not None:
            return self._rigid_section_tag
        all_sec_tags = set(self.section_tags.values())
        all_sec_tags.update(getattr(self, "_shell_sec_tags", {}).values())
        all_sec_tags.update(getattr(self, "_shell_sec_variants", {}).values())
        sec_tag = max(all_sec_tags, default=0) + 1
        _E, _A, _I, _G, _J = self._rigid_section_properties()
        ops.section("Elastic", sec_tag, _E, _A, _I, _I, _G, _J)
        self._rigid_section_tag = sec_tag
        return sec_tag

    def _rigid_section_properties(self) -> tuple[float, float, float, float, float]:
        """``(E, A, I, G, J)`` for the stiff-beam rigid-link fallback section.

        The rigid link is an artificial stiffener, so its exact modulus does not
        matter — only that it is much stiffer than the members it bridges.  The
        section is therefore scaled to ≈1000× the stiffest member's axial
        (``E·A``) and flexural (``E·I``) stiffness, derived from the model's own
        materials/sections in model units (§4.6 — no hardcoded physical
        constant).  A shell section carries its stiffness as a thickness (per
        unit width), so its inherited ``A``/``I33``/``I22`` are zero and its
        membrane ``E·t`` / flexural ``E·t³/12`` — each multiplied by a physical
        in-plane width taken from the shell elements in the mesh (see
        :func:`_shell_section_widths`) — are used instead, otherwise a
        shell-only model would hand the rigid link the dimensionless ``1.0``
        placeholder as if it were a rigid connection.  When the model carries
        no usable section/material stiffness (a link-only model), the stiffener
        is scaled off the links' own effective stiffness — split into a
        translational (``F/L``) and a rotational (``F·L``) scale — so the
        axial rigidity ``E·A = 1000·k_t·L`` and flexural rigidity
        ``E·I = 1000·(k_r·L + k_t·L³)`` stay dimensionally consistent (``F``
        and ``F·L²``) for a model length ``L`` (see
        :func:`_model_characteristic_length`), instead of treating a spring
        stiffness as a modulus or using dimensionless ``A``/``I``; a fully-rigid
        link stays rigid relative to its sibling springs.  When section
        stiffness *is* present, the same link-derived rigidities are merged by
        maximum with the section-derived ``E·A`` / ``E·I``, so a mixed model's
        rigid link stays rigid relative to both its section members and a
        stiffer sibling spring.  A missing rigidity
        family is derived from the other through the link length squared
        (``E·A ↔ E·I`` differ by ``L²``).  Only a model with neither section
        stiffness nor effective link stiffness falls back to the dimensionless
        ``1.0`` placeholder — with a warning, since that placeholder is only
        approximate in the model's units.

        Returns:
            ``(E, A, I, G, J)`` for ``ops.section("Elastic", ...)``.
        """
        factor = 1000.0
        max_EA, max_EI, max_E = _member_stiffness_scale(self.mesh_model)

        if max_E <= 0.0:
            # No usable section/material stiffness in the model — e.g. a
            # link-only model.  Scale the stiffener off the links' own
            # effective stiffness (the link-only analogue of
            # ``_link_fixed_stiffness``'s penalty scale), split into a
            # translational (F/L) and a rotational (F·L) scale so the beam's
            # axial and flexural rigidities are dimensionally compatible:
            # E·A = factor·k_t·L (F) and E·I = factor·(k_r·L + k_t·L³) (F·L²),
            # for a model length L.  Only a model with no section *and* no
            # effective link stiffness falls back to the dimensionless 1.0
            # placeholder (never a hardcoded physical constant) — and it
            # warns, because that placeholder is only approximate in the
            # model's units.
            props = getattr(self.mesh_model, "link_properties", None) or {}
            k_t = max_link_translational_stiffness(props)
            k_r = max_link_rotational_stiffness(props)
            if k_t > 0.0 or k_r > 0.0:
                length = _model_characteristic_length(self.mesh_model)
                if length <= 0.0:
                    length = 1.0
                rigid_E = 1.0  # reference modulus; A/I carry the stiffener
                rigid_A = factor * k_t * length
                # Flexural rigidity E·I (F·L²) is scaled from the rotational
                # spring (k_r·L, a lower bound) plus the translational spring
                # carried over the link length (k_t·L³), so the beam stays stiff
                # relative to a translationally stiff sibling spring too.
                rigid_I = factor * (k_r * length + k_t * length**3)
                # A missing rigidity family is derived from the other through
                # the link length squared (E·A ↔ E·I differ by L²); when both
                # carry a positive scale their independently derived values are
                # preserved.
                length2 = length * length
                if rigid_A <= 0.0:
                    rigid_A = rigid_I / length2
                if rigid_I <= 0.0:
                    rigid_I = rigid_A * length2
                rigid_G = rigid_E / 2.6
                rigid_J = rigid_I
                return rigid_E, rigid_A, rigid_I, rigid_G, rigid_J
            logger.warning(
                "rigid link has no usable section/material stiffness and no "
                "effective link stiffness to scale off; using a dimensionless "
                "placeholder section, so the rigid link is only approximate in "
                "the model's units"
            )
            return 1.0, 1.0, 1.0, 1.0 / 2.6, 1.0

        rigid_E = max_E

        # A mixed model carries both section stiffness and link springs; the
        # rigid link must stay stiff relative to *both*.  Convert the links'
        # effective spring stiffnesses to rigidities — a translational spring
        # (F/L) × length → axial rigidity (F), and a rotational spring (F·L) ×
        # length plus the translational spring carried over the link length
        # (F/L × L³) → flexural rigidity (F·L²) — then take the maximum against
        # the section-derived rigidities, which are dimensionally compatible
        # (F and F·L²) pairs only.
        props = getattr(self.mesh_model, "link_properties", None) or {}
        k_t = max_link_translational_stiffness(props)
        k_r = max_link_rotational_stiffness(props)
        if k_t > 0.0 or k_r > 0.0:
            length = _model_characteristic_length(self.mesh_model)
            if length <= 0.0:
                length = 1.0
            max_EA = max(max_EA, k_t * length)
            max_EI = max(max_EI, k_r * length + k_t * length**3)

        rigid_A = factor * max_EA / rigid_E if max_EA > 0.0 else 1.0
        rigid_I = factor * max_EI / rigid_E if max_EI > 0.0 else rigid_A
        # Keep G large (≈E/2.6) so shear/torsion never become the soft DOFs of
        # the link; the exact ratio is irrelevant for an artificial stiffener.
        rigid_G = rigid_E / 2.6
        rigid_J = rigid_I
        return rigid_E, rigid_A, rigid_I, rigid_G, rigid_J

    def _rigid_section_has_scale(self) -> bool:
        """Whether the model supplies a usable stiffness scale for a rigid link.

        ``True`` when the model carries usable section/material stiffness
        (``E > 0``) or — for a link-only model — a positive effective link
        stiffness to scale off; ``False`` exactly when
        :meth:`_rigid_section_properties` would fall back to the dimensionless
        ``1.0`` placeholder, which is not a rigid representation and must not be
        emitted as one.
        """
        _max_EA, _max_EI, max_E = _member_stiffness_scale(self.mesh_model)
        if max_E > 0.0:
            return True
        props = getattr(self.mesh_model, "link_properties", None) or {}
        return (
            max_link_translational_stiffness(props) > 0.0
            or max_link_rotational_stiffness(props) > 0.0
        )

    def _resolve_frame_endpoints(
        self, elem: "FrameElement"
    ) -> tuple[Optional["Node"], Optional["Node"]]:
        """Resolve an element's effective end nodes for domain creation.

        Builder-local instrumentation wins over the element's own endpoints, so
        neither :meth:`_create_lumped_hinges` nor
        :meth:`_create_member_releases` mutates the frozen
        :class:`MeshModel` (§3.2).  Hinge re-pointing (:attr:`_hinge_repoints`)
        and release re-pointing (:attr:`_release_repoints`) are complementary
        for an M3-released (pinned) end — the hinge loop skips it, so it appears
        only in the release map.  A non-M3-released end is folded into its hinge
        spring by :meth:`_create_lumped_hinges`, so it appears only in the hinge
        map (the member attaches to the hinge node).  Falls back to
        ``mesh_model.nodes`` for the normal
        (un-instrumented) path.
        """
        ni_id, nj_id = elem.node_i, elem.node_j
        rep = self._hinge_repoints.get(elem.elem_id)
        if rep is not None:
            ni_id, nj_id = rep
        rel = self._release_repoints.get(elem.elem_id)
        if rel is not None:
            if "I" in rel:
                ni_id = rel["I"]
            if "J" in rel:
                nj_id = rel["J"]
        ni = (
            self._hinge_nodes.get(ni_id)
            or self._release_nodes.get(ni_id)
            or self.mesh_model.nodes.get(ni_id)
        )
        nj = (
            self._hinge_nodes.get(nj_id)
            or self._release_nodes.get(nj_id)
            or self.mesh_model.nodes.get(nj_id)
        )
        return ni, nj

    def _add_beam_column(self, elem, tag, elements, assignments):
        """Add a single beam-column element to the OpenSees domain."""
        ni, nj = self._resolve_frame_endpoints(elem)
        if ni is None or nj is None:
            return

        sec_name = assignments.get(elem.elem_id, "")

        # Determine section tag (check type-specific variant first).  The
        # *effective* section name follows the same resolution, so the explicit
        # Timoshenko form reads the variant's (reduced) material — not the base
        # section's — when a per-type variant exists.
        etype = self._frame_element_types.get(elem.elem_id)
        eff_sec_name = sec_name
        if etype:
            variant_key = f"{sec_name}__{etype}"
            if variant_key in self.section_tags:
                sec_tag = self.section_tags[variant_key]
                eff_sec_name = variant_key
            else:
                sec_tag = self.section_tags.get(sec_name, -1)
        else:
            sec_tag = self.section_tags.get(sec_name, -1)

        if sec_tag < 0:
            return

        # ── Brace truss elements ────────────────────────────────
        # When brace_truss is active, an element becomes a Truss with a
        # per-element Hysteretic material when (a) it is explicitly
        # selected via set_brace_selection / rebuild_with_fiber_sections
        # (authoritative — custom BRBs, diagonal I-sections), or (b) its
        # section is a recognised brace section / brace_sections name AND
        # its geometric role is 'brace' (so horizontal pipes and ordinary
        # beams stay flexural).
        _is_brace_truss = False
        if self.config.get("brace_truss") and hasattr(self, "_truss_mat_tags"):
            if self._brace_selection is not None:
                _is_brace_truss = (
                    elem.elem_id in self._brace_selection
                    or getattr(elem, "parent_id", None) in self._brace_selection
                )
            else:
                _explicit_sec = self.config.get("brace_sections") is not None
                _is_brace_truss = sec_name in self._truss_mat_tags and (
                    _explicit_sec or self._frame_element_types.get(elem.elem_id) == "brace"
                )
            # The truss branch indexes _truss_areas / _truss_Fy / _truss_E
            # by section name — only proceed when sec_name is registered
            # with valid truss properties.  An unregistered section (e.g.
            # skipped by the registration guard for a near-zero area) falls
            # through to the normal beam-column handling below, while
            # registered brace sections keep the truss + Hysteretic path.
            _is_brace_truss = _is_brace_truss and (
                sec_name in self._truss_areas
                and self._truss_areas.get(sec_name, 0.0) > 1e-12
                and sec_name in self._truss_Fy
                and sec_name in self._truss_E
            )
        if _is_brace_truss:
            A = self._truss_areas[sec_name]
            Fy = self._truss_Fy[sec_name]
            E_sec = self._truss_E[sec_name]
            # Per-element Hysteretic material using actual element length
            # for Euler buckling — each brace gets its own buckling load.
            _L_brace = math.sqrt((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2)
            eps_y = Fy / E_sec
            s1p, e1p = Fy, eps_y
            s2p, e2p = Fy * 1.01, eps_y + 0.01
            s3p, e3p = Fy * 1.02, eps_y + 0.05
            _sec = self.mesh_model.sections.get(sec_name)
            _I_min = getattr(_sec, "I22", 0.0) or getattr(_sec, "I33", 0.0) or 1e-6
            _P_cr = (math.pi**2 * E_sec * _I_min) / (_L_brace**2)
            sig_cr = _P_cr / A if A > 0 else Fy * 0.3
            eps_cr = sig_cr / E_sec
            s1n, e1n = -sig_cr, -eps_cr
            s2n, e2n = -sig_cr * 0.2, -eps_cr - 0.01
            s3n, e3n = -sig_cr * 0.1, -eps_cr - 0.05
            mat_tag = self._truss_mat_counter
            self._truss_mat_counter += 1
            ops.uniaxialMaterial(
                "Hysteretic",
                mat_tag,
                s1p,
                e1p,
                s2p,
                e2p,
                s3p,
                e3p,
                s1n,
                e1n,
                s2n,
                e2n,
                s3n,
                e3n,
                1.0,
                1.0,
                0.0,
                0.0,
                0.0,
            )
            self.material_tags[f"truss_{sec_name}_{tag}"] = mat_tag
            ops.element("Truss", tag, ni.node_tag, nj.node_tag, A, mat_tag)
            return

        # Geometric transformation
        angle = getattr(elem, "angle", 0.0)
        axis = np.array([nj.x - ni.x, nj.y - ni.y, nj.z - ni.z])
        vecxz = get_SAP_vecxz(axis, angle)
        transf_type = self.config.get("geom_transf_type", "Linear")
        transf_tag = tag
        offset = (getattr(self.mesh_model, "frame_end_offsets", None) or {}).get(elem.elem_id)
        has_native_offset = (
            offset is not None
            and self._rigid_offset_method() == "jntOffset"
            and any(
                abs(v) > 1e-12
                for v in (
                    offset.end_i,
                    offset.end_j,
                    offset.off_y_i,
                    offset.off_z_i,
                    offset.off_y_j,
                    offset.off_z_j,
                )
            )
        )
        if has_native_offset:
            # Native rigid offset: the flexible span runs centroid-to-centroid
            # while the joints stay on the reference line.  Offsets are GLOBAL,
            # so the local (1, 2, 3) values are rotated via the shared helper.
            off_i, off_j = frame_end_offsets_global(
                axis,
                angle,
                offset.end_i,
                offset.end_j,
                offset.off_y_i,
                offset.off_z_i,
                offset.off_y_j,
                offset.off_z_j,
            )
            ops.geomTransf(transf_type, transf_tag, *vecxz, "-jntOffset", *off_i, *off_j)
        else:
            ops.geomTransf(transf_type, transf_tag, *vecxz)
        self._transf_tags[tag] = transf_tag

        # ── beamWithHinges (concentrated plasticity) ────────────────
        # The benchmark's own formulation: an elastic interior (E, A, Iz, Iy,
        # G, J) with a trilinear moment-*curvature* hinge section (Uniaxial,
        # strong-axis Mz) at each end.  No "nearly rigid" lumped spring, so the
        # elastic stiffness is the exact 6EI1/L.  The plastic hinge length
        # converts curvature to member-end rotation; the benchmark's
        # member-end rotation is θ = φ·L/6, so Lp = L/6 (hinge_length_fraction).
        if self.config.get("hinge_model") == "beam_with_hinges":
            _validate_hinge_pairing("beam_with_hinges", self.config.get("hinge_backbone"))
        if self.config.get("hinge_model") == "beam_with_hinges" and self.config.get(
            "hinge_backbone"
        ) in ("trilinear", "trilinear_steel02", "trilinear_clough"):
            _sec = self.mesh_model.sections.get(sec_name)
            _mat = self.mesh_model.materials.get(_sec.material) if _sec else None
            ei1 = getattr(_sec, "ei1", None) or 0.0
            ei2 = getattr(_sec, "ei2", None) or 0.0
            ei3 = getattr(_sec, "ei3", None) or 0.0
            d1 = getattr(_sec, "d1", None) or 0.0
            d2 = getattr(_sec, "d2", None) or 0.0
            my_tri, m2, ei3_eff = _trilinear_backbone(ei1, ei2, ei3, d1, d2)
            d3 = 2.0 * d2
            m3 = m2 + ei3_eff * (d3 - d2)
            E = getattr(_mat, "E_mod", None) if _mat is not None else None
            if not E or E <= 0.0:
                _mat_name = getattr(_mat, "name", None) if _mat is not None else None
                raise ValueError(
                    f"hinge_model='beam_with_hinges' needs a positive E_mod on "
                    f"section '{sec_name}' (material {_mat_name!r}); got E={E!r}"
                )
            G = _mat.G_mod if _mat and _mat.G_mod and _mat.G_mod > 0 else 0.4 * E
            A = getattr(_sec, "A", None) or 0.0
            Iz = getattr(_sec, "I33", None) or 0.0
            Iy = getattr(_sec, "I22", None) or 0.0
            J = getattr(_sec, "J", None) or 0.0
            if not hasattr(self, "_bwh_tag_counter"):
                self._bwh_tag_counter = (
                    max((v for v in self.section_tags.values()), default=0) + 500
                )
            if self.config.get("hinge_backbone") == "trilinear_steel02":
                # Two Steel02 springs in parallel reproduce the trilinear M-φ
                # backbone with a smooth Giuffré–Menegotto–Pinto transition —
                # the analogue of the benchmark Nonlin12 S-function's yield-index
                # α interpolation, which the sharp-break Hysteretic lacks.
                _spring_a, _spring_b = _parallel_steel02_trilinear(ei1, ei2, ei3, d1, d2)
                _mat_a = self._bwh_tag_counter
                _mat_b = self._bwh_tag_counter + 1
                _mat_par = self._bwh_tag_counter + 2
                _sec_tag = self._bwh_tag_counter + 3
                self._bwh_tag_counter += 4
                ops.uniaxialMaterial(
                    "Steel02",
                    _mat_a,
                    _spring_a["fy"],
                    _spring_a["E0"],
                    _spring_a["b"],
                )
                ops.uniaxialMaterial(
                    "Steel02",
                    _mat_b,
                    _spring_b["fy"],
                    _spring_b["E0"],
                    _spring_b["b"],
                )
                ops.uniaxialMaterial("Parallel", _mat_par, _mat_a, _mat_b)
                _hinge_mat = _mat_par
            else:
                # Hysteretic trilinear: sharp corners, symmetric reloading.
                # The "clough" spelling adds unloading-stiffness degradation
                # (beta) — the Clough/Takeda signature — which softens the
                # cyclic force response at the same backbone and strength.
                _mat_tag = self._bwh_tag_counter
                _sec_tag = self._bwh_tag_counter + 1
                self._bwh_tag_counter += 2
                _beta = 0.5 if self.config.get("hinge_backbone") == "trilinear_clough" else 0.0
                ops.uniaxialMaterial(
                    "Hysteretic",
                    _mat_tag,
                    my_tri,
                    d1,
                    m2,
                    d2,
                    m3,
                    d3,
                    -my_tri,
                    -d1,
                    -m2,
                    -d2,
                    -m3,
                    -d3,
                    1.0,
                    1.0,
                    0.0,
                    0.0,
                    _beta,
                )
                _hinge_mat = _mat_tag
            ops.section("Uniaxial", _sec_tag, _hinge_mat, "Mz")
            _secE_tag = self._bwh_tag_counter
            self._bwh_tag_counter += 1
            _int_tag = tag + 10000
            _L = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
            _lp = float(self.config.get("hinge_length_fraction", 1.0 / 6.0)) * _L
            # Elastic interior (E, A, Iz, Iy, G, J) carried explicitly, as the
            # legacy ``beamWithHinges`` command did.
            ops.section(
                "Elastic",
                _secE_tag,
                E,
                max(A, 1e-6),
                max(Iz, 1e-12),
                max(Iy, 1e-12),
                G,
                max(J, 1e-12),
            )
            # ``HingeRadauTwo`` keeps every integration weight positive up to
            # Lp = L/2, whereas the ``beamWithHinges`` command's ``HingeRadau``
            # goes negative once Lp > L/8.  With the benchmark's Lp = L/6 those
            # negative interior weights make the 6×6 flexibility matrix
            # ill-conditioned ("could not invert flexibility" on Linux), so the
            # equivalent ``forceBeamColumn`` + ``HingeRadauTwo`` is used here.
            ops.beamIntegration("HingeRadauTwo", _int_tag, _sec_tag, _lp, _sec_tag, _lp, _secE_tag)
            ops.element("forceBeamColumn", tag, ni.node_tag, nj.node_tag, transf_tag, _int_tag)
            # Damage recorders — the member's two end sections (1 = i-end,
            # 6 = j-end under the 6-point plastic-hinge integration).
            self._hinge_tags.extend([tag, tag])
            self._hinge_sections.extend([1, 6])
            self._hinge_yield_rotations.extend([d1, d1])
            self._hinge_yield_moments.extend([my_tri, my_tri])
            self._hinge_moment_signs.extend([1.0, 1.0])
            return

        # Element
        elem_type = self.config["element_type"]
        n_ip = self.config.get("num_int_pts", 3)
        # Per-element overrides (P61): the Preprocessor resolves
        # ``frame_element_properties`` from ``frame_overrides`` /
        # ``frame_groups`` / ``element_strategies``.  A per-member formulation
        # wins over the global ``element_type``; a per-member point count wins
        # over the global ``num_int_pts`` (0 = inherit the global).
        _props = self.mesh_model.frame_element_properties.get(elem.elem_id)
        if _props is not None and _props.element_type:
            elem_type = _props.element_type
        if _props is not None and _props.num_integration_points > 0:
            n_ip = _props.num_integration_points
        # Resolve the integration rule up front (P61): the global
        # ``beam_integration`` setting, overridden per-member by
        # ``integration_type``.  ``nonlinearBeamColumn`` honours it too — a
        # non-Lobatto request must not be silently replaced by the old-style
        # Lobatto signature in the branch below.
        integration = self.config.get("beam_integration", "Lobatto")
        if _props is not None and _props.integration_type:
            integration = _props.integration_type
        if elem_type == "elasticBeamColumn":
            ops.element(elem_type, tag, *[ni.node_tag, nj.node_tag], sec_tag, transf_tag)
        elif elem_type == "ElasticTimoshenkoBeam":
            if has_native_offset:
                # ElasticTimoshenkoBeam's explicit-properties form reads its
                # length from the CrdTransf, which does not correctly apply a
                # native ``-jntOffset`` rigid offset — so the combination is
                # rejected until explicit rigid arms are prepared in the
                # Preprocessor (``rigid_offset_method='beam'``/``'mpc'``).
                raise ValueError(
                    "element_type='ElasticTimoshenkoBeam' does not support native "
                    "'-jntOffset' rigid offsets; use rigid_offset_method='beam' or "
                    "'mpc' (explicit rigid arms), or drop the member's end offsets."
                )
            self._add_elastic_timoshenko(tag, ni, nj, eff_sec_name, sec_tag, transf_tag)
        elif elem_type == "truss":
            if has_native_offset:
                # A truss carries no geometric transformation, so a native
                # ``-jntOffset`` rigid offset (which lives on the CrdTransf)
                # cannot be applied — reject the combination until explicit
                # rigid arms are prepared in the Preprocessor.
                raise ValueError(
                    "element_type='truss' does not support native '-jntOffset' "
                    "rigid offsets; use rigid_offset_method='beam' or 'mpc' "
                    "(explicit rigid arms), or drop the member's end offsets."
                )
            # A truss carries only an axial uniaxial material + area, not a
            # section or geometric transformation.  Resolve the area and the
            # modulus from the *effective* section (the per-type variant when
            # one exists), applying the section's axial stiffness modifier.
            _sec = self.mesh_model.sections.get(eff_sec_name)
            _mods = getattr(_sec, "modifiers", {}) or {}
            _area = float(getattr(_sec, "A", 0.0) or 0.0) * _mods.get("AMod", 1.0)
            _mat = self.mesh_model.materials.get(_sec.material) if _sec is not None else None
            _E = float(getattr(_mat, "E_mod", 0.0) or 0.0) if _mat is not None else 0.0
            if _area <= 0.0 or _E <= 0.0:
                raise ValueError(
                    f"element_type='truss' on '{elem.elem_id}' needs a positive "
                    f"section area and material E_mod (section {eff_sec_name!r}: "
                    f"A={_area!r}, E={_E!r})"
                )
            if not hasattr(self, "_truss_mat_counter"):
                self._truss_mat_counter = (
                    max((v for v in self.material_tags.values()), default=0) + 100000
                )
            mat_tag = self._truss_mat_counter
            self._truss_mat_counter += 1
            ops.uniaxialMaterial("Elastic", mat_tag, _E)
            self.material_tags[f"truss_{sec_name}_{tag}"] = mat_tag
            ops.element("Truss", tag, ni.node_tag, nj.node_tag, _area, mat_tag)
            return
        else:
            # Classic force-based ``nonlinearBeamColumn`` uses the old-style
            # signature (tag, iNode, jNode, nIPs, secTag, transfTag) with an
            # explicit integration-point count — that form is Lobatto-only (the
            # element has no ``beamIntegration`` variant).  Its state
            # determination needs a *small* point count near plastic hinges
            # (the Lowes--Altoontash benchmark uses 2–3 on its beams; 5 stalls
            # the element), so under the default Lobatto rule it bypasses the
            # new-style ``beamIntegration`` path below.  A non-Lobatto rule (the
            # global ``beam_integration`` or a per-member ``integration_type``)
            # is rejected rather than silently substituted by Lobatto.
            if elem_type == "nonlinearBeamColumn":
                if integration != "Lobatto":
                    raise ValueError(
                        f"element_type='nonlinearBeamColumn' supports only Lobatto "
                        f"integration (its legacy signature takes an "
                        f"integration-point count, not a beamIntegration rule); got "
                        f"{integration!r}.  Use element_type='forceBeamColumn' to "
                        f"select {integration!r} integration."
                    )
                ops.element(elem_type, tag, ni.node_tag, nj.node_tag, n_ip, sec_tag, transf_tag)
                return
            if elem_type in _GEOM_NL_FIBER_ELEMENTS:
                # In-basic-system geometric nonlinearity wants Gauss-Legendre
                # with several points to resolve the P-δ bow (the P52 note).
                n_ip = max(n_ip, _GEOM_NL_NUM_INT_PTS)
                integration = "Legendre"
                if elem_type == "mixedBeamColumn" and n_ip > 10:
                    raise ValueError(
                        f"element_type='mixedBeamColumn' supports 5–10 integration "
                        f"points; got num_int_pts={n_ip}.  Reduce num_int_pts to at most 10."
                    )
            int_tag = tag + 10000
            if integration == "Lobatto":
                ops.beamIntegration("Lobatto", int_tag, sec_tag, n_ip)
            elif integration == "Legendre":
                ops.beamIntegration("Legendre", int_tag, sec_tag, n_ip)
            elif integration == "Radau":
                ops.beamIntegration("Radau", int_tag, sec_tag, n_ip)
            elif integration == "HingeRadau":
                # HingeRadau with explicit hinge lengths
                _L_hinge = math.sqrt((nj.x - ni.x) ** 2 + (nj.y - ni.y) ** 2 + (nj.z - ni.z) ** 2)
                _sec = self.mesh_model.sections.get(sec_name)
                if _sec is not None:
                    from fea_toolkit.model.checks import compute_hinge_length

                    Lp = compute_hinge_length(_sec, _L_hinge)
                else:
                    Lp = 0.1 * _L_hinge
                ops.beamIntegration("HingeRadau", int_tag, sec_tag, Lp, sec_tag, Lp, sec_tag)
            else:
                raise ValueError(
                    f"unsupported beam integration rule {integration!r}; "
                    "supported: 'Lobatto', 'Legendre', 'Radau', 'HingeRadau'"
                )
            if elem_type == "mixedBeamColumn":
                ops.element(
                    elem_type,
                    tag,
                    *[ni.node_tag, nj.node_tag],
                    transf_tag,
                    int_tag,
                    "-geomNonlinear",
                )
            else:
                ops.element(elem_type, tag, *[ni.node_tag, nj.node_tag], transf_tag, int_tag)

    def _add_elastic_timoshenko(self, tag, ni, nj, sec_name, sec_tag, transf_tag) -> None:
        """Emit an ``ElasticTimoshenkoBeam`` (shear-deformable, ``-geomNonlinear``).

        The elastic ``section Elastic`` the builder creates carries no shear
        term, so the element is emitted in its explicit-properties 3D form
        ``(E, G, A, J, Iy, Iz, Avy, Avz, transfTag, '-geomNonlinear')`` with the
        shear areas taken from :meth:`~fea_toolkit.model.sap_data.Section.shear_areas`.
        A shape with no closed-form shear area falls back to the section-tag
        form; OpenSees then substitutes the gross area for the missing shear
        areas (``Avy = Avz = A``), so the fallback is a **gross-area shear**
        approximation — not shear-free Euler–Bernoulli — and warns.

        The properties are read from the *effective* section named ``sec_name``
        — the base section, or the per-type ``stiffness_factors`` variant when
        one was selected for this element type by :meth:`_add_beam_column` — so
        a reduced-material variant's ``E``/``G`` is honoured when it exists and
        the base section is used otherwise.

        A native ``-jntOffset`` rigid offset (the default
        ``rigid_offset_method``) is **not** supported by this element: its
        explicit-properties form reads the element length from the ``CrdTransf``,
        which does not correctly apply the offsets, so :meth:`_add_beam_column`
        rejects that combination before it reaches this method.  Use
        ``rigid_offset_method='beam'``/``'mpc'`` (explicit rigid arms) for an
        offset Timoshenko member instead.
        """
        sec = self.mesh_model.sections.get(sec_name)
        if sec is None:
            return
        shear = sec.shear_areas()
        if shear is None:
            self._warn_timoshenko_shear_omitted(sec_name)
            ops.element(
                "ElasticTimoshenkoBeam",
                tag,
                ni.node_tag,
                nj.node_tag,
                sec_tag,
                transf_tag,
                "-geomNonlinear",
            )
            return

        mat = self.mesh_model.materials.get(sec.material)
        if mat is None:
            raise ValueError(
                f"element_type='ElasticTimoshenkoBeam' but section {sec_name!r} "
                f"references missing material {sec.material!r}; cannot resolve "
                "E/G for the explicit Timoshenko form."
            )
        E_mod = mat.E_mod
        G_mod = mat.shear_modulus()

        mods = getattr(sec, "modifiers", {}) or {}
        A = (getattr(sec, "A", 0.0) or 0.0) * mods.get("AMod", 1.0)
        I33 = (getattr(sec, "I33", 0.0) or 0.0) * mods.get("I3Mod", 1.0)
        I22 = (getattr(sec, "I22", 0.0) or 0.0) * mods.get("I2Mod", 1.0)
        J = (getattr(sec, "J", 0.0) or 0.0) * mods.get("JMod", 1.0)
        avy, avz = shear
        # SAP2000 shear-area modifiers: Avy carries AS2 (the strong-axis web
        # shear) and Avz carries AS3 (the weak-axis flange shear), so Avy is
        # scaled by A2Mod and Avz by A3Mod.
        avy *= mods.get("A2Mod", 1.0)
        avz *= mods.get("A3Mod", 1.0)
        # NOTE — ElasticTimoshenkoBeam's explicit 3D order is
        # (E, G, A, J, Iy, Iz, Avy, Avz, transfTag): Iy *before* Iz, the
        # reverse of section Elastic's (E, A, Iz, Iy, G, J).  So the two
        # inertias are passed weak-then-strong (I22 then I33) — verified
        # against the installed wheel (test_second_order_elements).
        ops.element(
            "ElasticTimoshenkoBeam",
            tag,
            ni.node_tag,
            nj.node_tag,
            E_mod,
            G_mod,
            A,
            J,
            I22,
            I33,
            avy,
            avz,
            transf_tag,
            "-geomNonlinear",
        )

    def _warn_timoshenko_shear_omitted(self, sec_name: str) -> None:
        """Warn once that an ``ElasticTimoshenkoBeam`` section has no shear area."""
        if getattr(self, "_warned_timoshenko_shear", False):
            return
        self._warned_timoshenko_shear = True
        warnings.warn(
            f"element_type='ElasticTimoshenkoBeam' but section {sec_name!r} has no "
            "closed-form shear area (only solid rectangles, solid circles and "
            "I-sections do).  Emitting the section-tag form, where OpenSees "
            "substitutes the gross area for the missing shear areas "
            "(Avy = Avz = A) — a gross-area shear approximation, not "
            "Euler-Bernoulli; P-δ is retained via -geomNonlinear.",
            UserWarning,
            stacklevel=2,
        )

    def _restore_brace_canonical_state(self) -> None:
        """Restore canonical frame/assignment/node/dist-load state for brace
        subdivision, so repeated ``build_domain()`` or
        ``rebuild_with_fiber_sections()`` calls always subdivide the
        original (un‑subdivided) elements rather than already-subdivided
        ones.
        """
        if not hasattr(self, "_brace_canonical"):
            return
        snap = self._brace_canonical
        self.mesh_model.frame_elements = snap["frame_elements"]
        self.mesh_model.frame_assignments = snap["frame_assignments"]
        self.mesh_model.nodes = snap["nodes"]
        self.mesh_model.frame_dist_loads = snap["frame_dist_loads"]

    def _restore_bond_canonical_state(self) -> None:
        """Restore canonical frame element endpoints and remove stale bond nodes.

        Called at the start of :meth:`build_domain` (before
        :meth:`_create_nodes`) to prevent stale ``*_bond_*`` nodes from a
        previous build cycle from being recreated, and to re-point elements
        to their original endpoints before ``_create_bond_slip_springs``
        re-instruments them.
        """
        if not hasattr(self, "_bond_canonical_elements"):
            return
        # Remove any *_bond_* nodes left from a previous build
        for nid in list(self.mesh_model.nodes.keys()):
            if nid.endswith(("_bond_i", "_bond_j")):
                del self.mesh_model.nodes[nid]
        # Restore canonical element endpoints
        for eid, elem in self.mesh_model.frame_elements.items():
            if eid in self._bond_canonical_elements:
                ni, nj = self._bond_canonical_elements[eid]
                elem.node_i = ni
                elem.node_j = nj

    def set_brace_selection(self, brace_ids: set, end_offset: float = 0.0) -> None:
        """Mark specific frame elements as braces for subdivision.

        Call **before** :meth:`build_domain` or
        :meth:`rebuild_with_fiber_sections`.  The elements identified by
        *brace_ids* will be subdivided into *brace_n_segments* segments
        with an initial imperfection (Approach A — subdivided element
        with initial geometric imperfection to capture buckling).

        Args:
            brace_ids: Set of frame element ID strings to treat as braces.
            end_offset: Distance from each working point to the gusset
                plate face (model length units).  Creates rigid link
                segments between the working point and the brace
                physical end.  Default 0.0 (no offset).
        """
        self._brace_selection = brace_ids
        self.config["subdivide_braces"] = True
        # Always clear first so a subsequent call with end_offset=0.0
        # does not retain a previous positive value.
        self.config.pop("brace_end_offset", None)
        if end_offset > 0:
            self.config["brace_end_offset"] = end_offset

    def check_brace_buckling(
        self,
        brace_ids: Optional[set] = None,
        K: float = 1.0,
        axial_demand: Optional[dict[str, float]] = None,
        print_results: bool = True,
    ) -> dict[str, dict[str, float]]:
        """Check selected braces against Euler buckling.

        Delegates to :func:`fea_toolkit.model.checks.check_brace_buckling`.

        Args:
            brace_ids: Set of element IDs to check.  Defaults to
                the stored ``_brace_selection``.
            K: Effective length factor (default 1.0).
            axial_demand: Optional ``{elem_id: axial_force_N}`` dict.
            print_results: If True, print a summary table.

        Returns:
            Dict of ``{elem_id: {P_cr, P_demand, ratio, slenderness, ...}}``.
        """
        from ..model.checks import check_brace_buckling as _check_buckling

        if brace_ids is None:
            brace_ids = self._brace_selection or set()
        return _check_buckling(self.mesh_model, brace_ids, K, axial_demand, print_results)

    def _reset_hinge_recorders(self) -> None:
        """Reset the transient runner's hinge-damage recorder lists.

        The transient runner reads these to report φmax / Emax / Nd.  Reset on
        every :meth:`build_domain` so a rebuild (e.g. before each ground-motion
        record) does not append to the previous build's lists.  ``_hinge_tags``
        holds one element tag per hinge location; ``_hinge_sections`` holds the
        ``beamWithHinges`` section number at that location (``None`` for a
        lumped zero-length hinge); ``_hinge_yield_rotations`` /
        ``_hinge_yield_moments`` hold the yield threshold (rotation for lumped,
        curvature for ``beamWithHinges``) and yield moment; ``_hinge_moment_signs``
        holds the ±1 sign that aligns each lumped hinge's nodal-moment response
        with its dir-5 deformation (see ``_runner_dynamic``).
        """
        self._hinge_tags: list[int] = []
        self._hinge_sections: list = []
        self._hinge_yield_rotations: list[float] = []
        self._hinge_yield_moments: list[float] = []
        self._hinge_moment_signs: list[float] = []

    def _create_segment_hinge_materials(
        self,
        elem: "FrameElement",
        sec,
        sec_name: str,
        L: float,
        base_tag: int,
        params: Optional[dict[str, float]] = None,
    ) -> tuple[list[int], float, float]:
        """Create the 6 uniaxial hinge materials for one member segment.

        The segment is the lumped/IMK calibration unit: its own ``L`` (segment
        length) and section feed the backbone, so a member split at a framing
        point gets one calibration per segment.  Returns ``(mats,
        hinge_theta_y, hinge_my)`` where ``mats`` is the 6-tag list
        ``[P, Vy, Vz, T, strong, weak]`` (the ``-mat`` order used by the
        zeroLength hinge) and ``hinge_theta_y`` / ``hinge_my`` the strong-axis
        yield rotation / moment (``inf`` / ``0.0`` when the strong axis stays
        elastic).

        ``params`` is an optional per-end ``imk_params`` override (see
        :attr:`FrameElement.imk_params_i` / ``imk_params_j``); ``None`` resolves
        the element- then section-level ``imk_params``.
        """
        hinge_mat_tag = base_tag
        mat = self.mesh_model.materials.get(sec.material)

        # Defensive defaults for nullable section values
        Z33 = getattr(sec, "Z33", None) or 0.0
        Z22 = getattr(sec, "Z22", None) or 0.0
        I33 = getattr(sec, "I33", None) or 0.0
        I22 = getattr(sec, "I22", None) or 0.0
        A_val = getattr(sec, "A", None) or 0.0
        J_val = getattr(sec, "J", None) or 0.0
        Fy = mat.Fy if mat and mat.Fy and mat.Fy > 0 else 2.5e8
        E = mat.E_mod if mat and mat.E_mod > 0 else 2.0e11
        G = mat.G_mod if mat and mat.G_mod and mat.G_mod > 0 else 0.4 * E

        # ── Concrete guard ──────────────────────────────────────────
        if mat and mat.type and "concrete" in mat.type.lower():
            warnings.warn(
                f"Lumped hinges for concrete sections require reinforcement "
                f"data not available in generic Section/Material model. "
                f"Section '{sec_name}', material '{sec.material}' — "
                f"using elastic moment defaults.",
                stacklevel=2,
            )

        # Compute yield moments from section geometry
        if Z33 > 0:
            My = Fy * Z33
        elif I33 > 0 and A_val > 0:
            d_eff = 2.0 * math.sqrt(I33 / A_val)  # 2× radius of gyration
            My = Fy * (I33 / max(d_eff * 0.5, 1e-6))
        else:
            My = Fy * 1e-4  # Minimal fallback
        if Z22 > 0:
            My_weak = Fy * Z22
        elif I22 > 0 and A_val > 0:
            d_eff = 2.0 * math.sqrt(I22 / A_val)
            My_weak = Fy * (I22 / max(d_eff * 0.5, 1e-6))
        else:
            My_weak = Fy * 1e-4

        # ASCE 41 plastic hinge length for yield rotation scaling
        from ..model.checks import compute_asce41_hinge_length

        Lp = compute_asce41_hinge_length(self.mesh_model, sec_name, L)
        theta_y = (
            (My * Lp) / (max(6.0 * E * max(I33, 1e-12), 1e-12))
            if E * max(I33, 1e-12) > 0
            else 0.005
        )
        theta_y_weak = (
            (My_weak * Lp) / (max(6.0 * E * max(I22, 1e-12), 1e-12))
            if E * max(I22, 1e-12) > 0
            else 0.005
        )
        theta_cap = theta_y * 6.0
        theta_cap_weak = theta_y_weak * 6.0

        # Retained DOFs are rigid (η × member stiffness) — the hinge is a pure
        # rotational spring; the elastic member carries P/V/T.
        eta = float(self.config.get("release_rigidity_factor", 100.0))
        ops.uniaxialMaterial("Elastic", hinge_mat_tag, eta * max(A_val, 1e-6) * E / L)  # P (dir 1)
        ops.uniaxialMaterial(
            "Elastic", hinge_mat_tag + 4, eta * G * max(A_val, 1e-6) / L
        )  # Vy (dir 2)
        ops.uniaxialMaterial(
            "Elastic", hinge_mat_tag + 5, eta * G * max(A_val, 1e-6) / L
        )  # Vz (dir 3)
        if self.config.get("hinge_backbone") == "bilinear":
            # Bilinear steel hinge (Steel01) — concentrated plasticity.
            b = float(self.config.get("hardening_ratio", 0.02))
            stiff_factor = float(self.config.get("hinge_stiffness_factor", 10.0))
            if stiff_factor <= 0.0 or not math.isfinite(stiff_factor):
                raise ValueError(
                    f"hinge_stiffness_factor must be positive and finite, got {stiff_factor}"
                )
            e0_strong = stiff_factor * 6.0 * E * max(I33, 1e-12) / max(L, 1e-12)
            e0_weak = stiff_factor * 6.0 * E * max(I22, 1e-12) / max(L, 1e-12)
            ops.uniaxialMaterial("Steel01", hinge_mat_tag + 1, My, e0_strong, b)
            ops.uniaxialMaterial("Steel01", hinge_mat_tag + 2, My_weak, e0_weak, b)
            hinge_theta_y = My / max(e0_strong, 1e-12)
            hinge_my = My
        elif self.config.get("hinge_backbone") == "trilinear":
            # Trilinear hinge (Hysteretic) from the transcribed Ohtori mat_tbl.
            ei1 = getattr(sec, "ei1", None) or 0.0
            ei2 = getattr(sec, "ei2", None) or 0.0
            ei3 = getattr(sec, "ei3", None) or 0.0
            d1 = getattr(sec, "d1", None) or 0.0
            d2 = getattr(sec, "d2", None) or 0.0
            my_tri, m2, ei3_eff = _trilinear_backbone(ei1, ei2, ei3, d1, d2)
            stiff_factor = float(self.config.get("hinge_stiffness_factor", 10.0))
            if stiff_factor <= 0.0 or not math.isfinite(stiff_factor):
                raise ValueError(
                    f"hinge_stiffness_factor must be positive and finite, got {stiff_factor}"
                )
            k0 = stiff_factor * 6.0 * ei1 / max(L, 1e-12)
            k1 = 6.0 * ei2 / max(L, 1e-12)
            k2 = 6.0 * ei3_eff / max(L, 1e-12)

            theta_y = my_tri / k0
            theta_2 = theta_y + (m2 - my_tri) / k1
            theta_cap = theta_2 * 2.0
            m_cap = m2 + k2 * (theta_cap - theta_2)

            for mat_tag in (hinge_mat_tag + 1, hinge_mat_tag + 2):
                ops.uniaxialMaterial(
                    "Hysteretic",
                    mat_tag,
                    my_tri,
                    theta_y,
                    m2,
                    theta_2,
                    m_cap,
                    theta_cap,
                    -my_tri,
                    -theta_y,
                    -m2,
                    -theta_2,
                    -m_cap,
                    -theta_cap,
                    1.0,
                    1.0,
                    0.0,
                    0.0,
                    0.0,
                )
            hinge_theta_y = theta_y
            hinge_my = my_tri
        elif self.config.get("hinge_backbone") in ("imk", "imk_peak"):
            # IMK steel hinge (collapse-level): ``IMKBilin`` (bilinear) or
            # ``IMKPeakOriented`` (peak-oriented — the IK-2005 reference law).
            backbone = self.config.get("hinge_backbone")
            if params is None:
                params = _imk_member_params(elem, sec)
            stiff_factor = float(self.config.get("hinge_stiffness_factor", 10.0))
            k0 = stiff_factor * 6.0 * E * max(I33, 1e-12) / max(L, 1e-12)
            if params:
                # A per-end total-M-θ spring (e.g. the IK-2005 column-base spring)
                # may override the near-rigid ``k0`` with its own elastic
                # stiffness ``Kc``.
                k0 = float(params.get("k0", k0))
            if params:
                my_imk = float(params.get("My_pos", My))
                my_imk_neg = float(params.get("My_neg", -my_imk))
                if backbone == "imk_peak":
                    material_name = "IMKPeakOriented"
                    imk_args = _imk_peak_oriented_args(params, k0, my_imk, my_imk_neg)
                else:
                    material_name = "IMKBilin"
                    imk_args = _imk_bilin_args(params, k0, my_imk, my_imk_neg)
                ops.uniaxialMaterial(material_name, hinge_mat_tag + 1, *imk_args)
                hinge_theta_y = my_imk / max(k0, 1e-12)
                hinge_my = my_imk
            else:
                # No IMK calibration (e.g. an elastic leaning column) — keep the
                # strong axis elastic at k0 and report no yield.
                ops.uniaxialMaterial("Elastic", hinge_mat_tag + 1, k0)
                hinge_theta_y = float("inf")
                hinge_my = 0.0
            # Weak-axis moment stays elastic (out-of-plane; the 2D frame carries
            # all in-plane action on the strong axis).
            ops.uniaxialMaterial(
                "Elastic",
                hinge_mat_tag + 2,
                stiff_factor * 6.0 * E * max(I22, 1e-12) / max(L, 1e-12),
            )
        else:
            # Strong-axis moment (ASCE 41 Hysteretic backbone)
            ops.uniaxialMaterial(
                "Hysteretic",
                hinge_mat_tag + 1,
                My,
                theta_y,
                My * 1.1,
                theta_cap,
                -My,
                -theta_y,
                -My * 1.1,
                -theta_cap,
                1.0,
                1.0,
                0.0,
                0.0,
                0.0,
            )
            # Weak-axis moment
            ops.uniaxialMaterial(
                "Hysteretic",
                hinge_mat_tag + 2,
                My_weak,
                theta_y_weak,
                My_weak * 1.1,
                theta_cap_weak,
                -My_weak,
                -theta_y_weak,
                -My_weak * 1.1,
                -theta_cap_weak,
                1.0,
                1.0,
                0.0,
                0.0,
                0.0,
            )
            hinge_theta_y = theta_y
            hinge_my = My
        # Torsion (rigid — no inelastic torsion expected)
        ops.uniaxialMaterial(
            "Elastic",
            hinge_mat_tag + 3,
            eta * (G * max(J_val, 1e-6) / L if J_val else G * 1e-6 / L),
        )

        mats = [
            hinge_mat_tag,  # P (dir 1)
            hinge_mat_tag + 4,  # Vy (dir 2)
            hinge_mat_tag + 5,  # Vz (dir 3)
            hinge_mat_tag + 3,  # T (dir 4)
            hinge_mat_tag + 1,  # strong (dir 5)
            hinge_mat_tag + 2,  # weak (dir 6)
        ]
        return mats, hinge_theta_y, hinge_my

    def _create_lumped_hinges(self) -> None:
        """Replace frame members with lumped hinges at hinge-eligible points.

        Activated via ``config['hinge_model'] = 'lumped'``.

        Consumes the Preprocessor's route-agnostic ``frame_segments`` (one
        :class:`~fea_toolkit.model.frame_segments.FrameSegment` per stretch
        between consecutive hinge-eligible points — member ends plus framing
        points) and emits **one spring per hinge-eligible point**, the standard
        ``elastic → spring → elastic`` concentrated-plasticity topology::

            node ─spring─ seg₀ elastic … ─spring─ seg₁ elastic … ─spring─ node

        A member-end spring joins the structural node to the segment's elastic
        end; a framing-point spring joins segment ``i-1`` (anchored at the
        structural node) to segment ``i`` via a single coincident hinge node.  Pure-discretization points stay inside a
        segment's elastic interior (no spring).  When ``frame_segments`` is
        empty (a hand-built mesh that skipped the Preprocessor) one segment per
        element is synthesised via
        :func:`~fea_toolkit.model.frame_segments.segment_members`.

        Each spring is a ``zeroLength`` carrying all six DOFs via
        ``-mat``/``-dir`` (no ``equalDOF``): rigid ``Elastic`` materials retain
        P/Vy/Vz/T while the backbone material provides the two rotational DOFs.
        A member end that also carries a *non*-M3 release (M3 retained) is
        folded into that same spring — the released DOFs are swapped to their
        release spring (exact-zero DOFs dropped) and the end is recorded in
        :attr:`_combined_release_ends` so :meth:`_create_member_releases` does
        not add a second, series release element.  This merge happens only when
        ``apply_releases`` is on (its default); with ``apply_releases=False``
        the release is ignored and the end keeps its plain hinge spring.
        """
        # ── Builder-local hinge state (never writes back to the MeshModel) ──
        # Hinge nodes and re-pointed connectivity are kept on the builder so the
        # frozen MeshModel stays read-only (§3.2) and a rebuild needs no restore
        # pass.  ``_add_beam_column`` resolves an element's effective endpoints
        # through these maps.  Reset before the route check so a non-lumped
        # build following a lumped one clears any stale hinge state.
        self._hinge_nodes: dict[str, Node] = {}
        self._hinge_repoints: dict[str, list[str]] = {}
        # Member ends whose release is folded into their hinge spring by this
        # method — ``(leaf_id, end_label)`` — so ``_create_member_releases``
        # skips the standalone release spring and re-points the member onto the
        # hinge node.  Reset before the route check for the same reason.
        self._combined_release_ends: set[tuple[str, str]] = set()

        if self.config.get("hinge_model") != "lumped":
            return
        _validate_hinge_pairing("lumped", self.config.get("hinge_backbone"))

        elements = self.mesh_model.frame_elements
        assignments = self.mesh_model.frame_assignments
        nodes = self.mesh_model.nodes

        # ── Hinge-eligible segments (never re-derived here) ───────────
        segments_by_member = self.mesh_model.frame_segments
        if not segments_by_member:
            segments_by_member = segment_members(
                elements,
                nodes,
                frame_element_types=getattr(self.mesh_model, "frame_element_types", None),
                frame_releases=getattr(self.mesh_model, "frame_releases", None),
            )

        next_node_tag = max(self._created_node_tags, default=0) + 1
        # Consider existing OpenSees element tags (shells, rigid links already
        # created) and reserved offset-rigid-link tags to avoid collisions.
        try:
            max_ops_tag = max(ops.getEleTags(), default=0)
        except Exception:
            max_ops_tag = 0
        max_rigid_tag = max((r[3] for r in self._offset_rigid_links), default=0)
        next_tag = (
            max(
                max((e.elem_tag for e in elements.values() if not e.inactive), default=0),
                max_ops_tag,
                max_rigid_tag,
                max(self.frame_tag_map.values(), default=0),
            )
            + 1
        )
        # Separate counter for hinge section/material tags, seeded high
        # to avoid collision with existing tags.
        hinge_tag_base = (
            max((v for v in self.section_tags.values()), default=0) + len(self.section_tags) + 100
        )
        hinge_mat_tag = hinge_tag_base + len(self.section_tags) + 1

        # Release-Elastic materials for merged hinge+release springs are
        # allocated from _MERGED_RELEASE_MAT_BASE (see its comment) so they
        # cannot collide with any other material block.
        merged_rel_mat_tag = _MERGED_RELEASE_MAT_BASE
        merged_rel_mat_cache: dict[float, int] = {}

        # Hinge instrumentation for the transient runner's damage recorders
        # (φmax / Emax / Nd), rebuilt on each build_domain.
        self._reset_hinge_recorders()

        def _add_hinge_node(hinge_id: str, pnode: "Node") -> int:
            nonlocal next_node_tag
            tag = next_node_tag
            next_node_tag += 1
            self._hinge_nodes[hinge_id] = Node(
                node_id=hinge_id, node_tag=tag, x=pnode.x, y=pnode.y, z=pnode.z
            )
            ops.node(tag, pnode.x, pnode.y, pnode.z)
            self._created_node_tags.add(tag)
            return tag

        def _emit_spring(a_tag: int, b_tag: int, mats: list[int], orient, dirs=None) -> int:
            nonlocal next_tag
            tag = next_tag
            next_tag += 1
            args = [
                "zeroLength",
                tag,
                a_tag,
                b_tag,
                "-mat",
                *mats,
                "-dir",
                *(dirs if dirs is not None else [1, 2, 3, 4, 5, 6]),
            ]
            if orient:
                args += ["-orient", *orient]
            ops.element(*args)
            return tag

        def _maybe_merge_release(mats: list[int], leaf_id: str, end_label: str):
            """Fold a non-M3 release into the hinge spring, when present.

            Returns ``(mats, dirs)`` — the hinge material list with the released
            DOFs swapped to their release spring (exact-zero DOFs dropped) plus
            the matching ``-dir`` list — or ``(mats, None)`` when the end has no
            release (or releases are disabled via ``apply_releases=False``).  A
            merged end is recorded so ``_create_member_releases`` skips its
            standalone release spring and keeps the member on the hinge node.
            """
            nonlocal merged_rel_mat_tag
            rel = end_released_dofs(self.mesh_model, leaf_id, end_label, self.config)
            if not rel:
                return mats, None
            dirs = [1, 2, 3, 4, 5, 6]
            merged = list(mats)
            for dof, stiffness in rel:
                slot = _HINGE_SLOT_TO_RELEASE_DOF[dof - 1]
                if stiffness is None:
                    dirs.remove(slot + 1)  # exact-zero release: DOF is free
                    continue
                key = round(stiffness, 6)
                tag = merged_rel_mat_cache.get(key)
                if tag is None:
                    tag = merged_rel_mat_tag
                    merged_rel_mat_tag += 1
                    ops.uniaxialMaterial("Elastic", tag, stiffness)
                    merged_rel_mat_cache[key] = tag
                merged[slot] = tag
            self._combined_release_ends.add((leaf_id, end_label))
            return [merged[d - 1] for d in dirs], dirs

        def _repoint(elem: "FrameElement", point_id: str, new_node_id: str) -> None:
            rep = self._hinge_repoints.get(elem.elem_id)
            if rep is None:
                rep = [elem.node_i, elem.node_j]
            if rep[0] == point_id:
                rep[0] = new_node_id
            elif rep[1] == point_id:
                rep[1] = new_node_id
            else:
                raise RuntimeError(f"segment boundary {point_id} not on element {elem.elem_id}")
            self._hinge_repoints[elem.elem_id] = rep

        for mid, segments in segments_by_member.items():
            if not segments:
                continue
            first_sub = segments[0].sub_element_ids[0] if segments[0].sub_element_ids else None
            if first_sub is None:
                continue
            sec_name = assignments.get(first_sub)
            elem = elements.get(first_sub)
            if elem is None or getattr(elem, "inactive", False):
                continue
            if not sec_name or sec_name not in self.section_tags:
                continue
            sec = self.mesh_model.sections.get(sec_name)
            if sec is None:
                continue

            # Local axes + strong-axis moment sign (constant along a member).
            try:
                vx, _vy, vz = self._get_local_axes(elem)
                orient = (vx[0], vx[1], vx[2], vz[0], vz[1], vz[2])
                sign = -float(vz[1])
            except Exception:
                orient = None
                sign = 1.0

            # ── Per-segment calibration (the segment is the unit) ──
            calibs: list[tuple[list[int], float, float]] = []
            for seg in segments:
                mats, theta_y, my = self._create_segment_hinge_materials(
                    elem, sec, sec_name, seg.length, hinge_mat_tag
                )
                hinge_mat_tag += 6
                calibs.append((mats, theta_y, my))

            # ── One spring per hinge-eligible point ──────────────────
            n = len(segments)
            point_ids = [segments[0].node_i] + [seg.node_j for seg in segments]
            for k in range(n + 1):
                # A released (pinned) member end is a segment boundary but not a
                # hinge point: leave it to the release route, which inserts the
                # pin zeroLength and re-points the released end onto its *_rel_*
                # node (_create_member_releases runs later in build_domain).
                # The moment end keeps its hinge spring; the released end gets
                # no hinge spring.
                if k == 0 and segments[0].release_i:
                    continue
                if k == n and segments[-1].release_j:
                    continue
                # ── Skip plain-elastic member ends (no hinge) in the IMK model ──
                # A member end with no IMK calibration (element- or end-level) is
                # a plain elastic connection, not a hinge: MK-2003's columns are
                # continuous elastic above the base spring (no end springs).  Do
                # not stamp a near-rigid elastic zeroLength there — it was a
                # lumped-hinge bookkeeping artefact (34 redundant elements on the
                # generic frames, and spurious βK damping in a DRAIN-2DX-style
                # model).  A non-M3 release (M3 retained) still needs its spring
                # to carry the release, so only skip when the end carries none.
                # Interior framing points are left alone (they still carry their
                # shared segment spring).
                is_imk = self.config.get("hinge_backbone") in ("imk", "imk_peak")
                if is_imk and k in (0, n) and _imk_end_params(elem, sec, k, n) is None:
                    leaf_id = (
                        segments[0].sub_element_ids[0]
                        if k == 0
                        else segments[n - 1].sub_element_ids[-1]
                    )
                    end_label = "I" if k == 0 else "J"
                    if not end_released_dofs(self.mesh_model, leaf_id, end_label, self.config):
                        continue
                end_params = None
                if k == 0:
                    end_params = getattr(elem, "imk_params_i", None)
                elif k == n:
                    end_params = getattr(elem, "imk_params_j", None)
                if end_params is not None:
                    # A per-end total-M-θ spring (e.g. the IK-2005 column-base
                    # spring with ``k0 = Kc``) gets its own calibration instead of
                    # the segment's shared (near-rigid) one.
                    mats, theta_y, my = self._create_segment_hinge_materials(
                        elem,
                        sec,
                        sec_name,
                        segments[min(k, n - 1)].length,
                        hinge_mat_tag,
                        params=end_params,
                    )
                    hinge_mat_tag += 6
                else:
                    mats, theta_y, my = calibs[min(k, n - 1)]
                pnode = nodes[point_ids[k]]
                dirs = None
                if k < n:
                    # member start (k == 0) or interior framing point: the
                    # structural node is the joint, so the upstream segment
                    # stays anchored to it and the downstream segment starts at
                    # a single coincident hinge node —
                    # structural → spring → elastic.
                    if k == 0:
                        # A member end can carry a non-M3 release (M3 retained),
                        # which the hinge route still emits a spring for.  Fold
                        # the released DOFs into that single spring so the hinge
                        # backbone is not softened by a series release partner.
                        leaf_id = segments[0].sub_element_ids[0]
                        mats, dirs = _maybe_merge_release(mats, leaf_id, "I")
                    hinge_id = f"{mid}__hinge_{k}"
                    hinge_tag = _add_hinge_node(hinge_id, pnode)
                    spring_tag = _emit_spring(pnode.node_tag, hinge_tag, mats, orient, dirs)
                    _repoint(elements[segments[k].sub_element_ids[0]], point_ids[k], hinge_id)
                else:
                    # member end: elastic → spring → structural node
                    leaf_id = segments[n - 1].sub_element_ids[-1]
                    mats, dirs = _maybe_merge_release(mats, leaf_id, "J")
                    hinge_id = f"{mid}__hinge_{n}"
                    hinge_tag = _add_hinge_node(hinge_id, pnode)
                    spring_tag = _emit_spring(hinge_tag, pnode.node_tag, mats, orient, dirs)
                    _repoint(elements[segments[n - 1].sub_element_ids[-1]], point_ids[n], hinge_id)

                self._hinge_tags.append(spring_tag)
                self._hinge_sections.append(None)
                self._hinge_yield_rotations.append(theta_y)
                self._hinge_yield_moments.append(my)
                self._hinge_moment_signs.append(sign)

    # ── Member end releases / partial fixity ─────────────────────────
    # The retained-DOF rigidity factor (η) and the fully-released softness
    # factor (μ) are the canonical module-level constants in
    # :mod:`fea_toolkit.opensees.releases` — imported here (and by
    # ``AnalysisBuilder._set_defaults()``) so a single definition drives the
    # OpenSeesPy domain, the Tcl export and the config defaults.

    def _create_member_releases(self) -> None:
        """Insert zero-length release elements at released frame ends.

        Activated by ``config['apply_releases']`` (default ``True``).
        SAP2000 member end releases (``FRAME RELEASE ASSIGNMENTS 1 -
        GENERAL``) free selected local DOFs at a member end; partial fixity
        (``... 2 - PARTIAL FIXITY``) replaces a freed DOF with a semi-rigid
        spring.

        The release topology and the per-DOF stiffnesses are produced by the
        shared, OpenSees-free
        :func:`~fea_toolkit.opensees.releases.plan_releases` — the **same**
        planner the Tcl exporters use — so this method only translates the
        plan into ``ops`` calls and the OpenSeesPy domain is identical to the
        Tcl domain by construction.

        Each released end is modelled with the OpenSees "extra node +
        ``zeroLength``" pattern (M. Scott, OpenSeesDigital 2022)::

            structural_node_i → zeroLength(release) → {eid}_rel_i … member

        The ``zeroLength`` is given the **member's local axes** (``-orient``)
        so the release acts on the element's *local* DOFs (not global).
        Retained DOFs get a rigid ``Elastic`` material (η × the member's own
        section/material stiffness); fully released DOFs get a soft spring
        (μ × member stiffness), or are omitted from ``-dir`` when
        ``release_softness_factor`` is ``0``; partial-fixity DOFs use the
        SAP2000 spring stiffness directly.

        Using ``-mat``/``-dir`` rather than ``equalDOF`` keeps the
        ``Transformation`` constraint handler compatible with ``rigidLink``
        MPC end offsets — the same rationale as the bond-slip springs.

        The generated release nodes and re-pointed connectivity are kept in
        builder-local state (:attr:`_release_nodes` /
        :attr:`_release_repoints`), reset per build and read back by
        :meth:`_resolve_frame_endpoints` — never written to the frozen
        :class:`MeshModel` (§3.2).  The lumped-hinge route skips M3-released
        ends (they get their pin here); a *non*-M3 release at a hinge-eligible
        end has already been folded into the hinge spring by
        :meth:`_create_lumped_hinges` (recorded in
        :attr:`_combined_release_ends`), so this method skips those ends
        entirely — no standalone release spring and no coincident release node.
        """
        # ── Builder-local release state (§3.2) ──────────────────────
        # Generated release nodes and re-pointed connectivity are kept on the
        # builder — never written back to the frozen MeshModel — and reset per
        # build so repeated build_domain() re-instruments cleanly with no
        # restore pass.  _resolve_frame_endpoints reads them back.
        self._release_nodes: dict[str, Node] = {}
        self._release_repoints: dict[str, dict[str, str]] = {}

        # Shared planner (also used by the Tcl export paths).  It owns the
        # η/μ scaling, the partial-fixity springs, the zero-length guard and
        # the warning messages — nothing release-specific is recomputed here.
        # It returns an empty plan when apply_releases is off or the model has
        # no releases, so no separate guards are needed here.  The node tags
        # are rebased above any builder-local hinge nodes (the Tcl exporters,
        # which have no hinges, use the planner's mesh-derived default).
        plan = plan_releases(
            self.mesh_model,
            self.config,
            node_tag_base=max(self._created_node_tags, default=0) + 1,
        )
        if not plan["ends"]:
            return

        # ── Ends already merged into their hinge spring ──────────────
        # _create_lumped_hinges folds a non-M3 release into the hinge spring
        # and records the end in _combined_release_ends.  Skip those ends here:
        # no standalone release spring, no coincident release node (a free node
        # would be singular), and no release re-point (the hinge route already
        # re-pointed the member onto the hinge node).
        combined = self._combined_release_ends
        combined_node_ids = {
            end["node_id"] for end in plan["ends"] if (end["frame_id"], end["end"]) in combined
        }

        # ── Coincident release nodes ─────────────────────────────────
        release_node_tags: dict[str, int] = {}
        for rn in plan["release_nodes"]:
            if rn["node_id"] in combined_node_ids:
                continue
            self._release_nodes[rn["node_id"]] = Node(
                node_id=rn["node_id"],
                node_tag=rn["node_tag"],
                x=rn["x"],
                y=rn["y"],
                z=rn["z"],
            )
            ops.node(rn["node_tag"], rn["x"], rn["y"], rn["z"])
            self._created_node_tags.add(rn["node_tag"])
            release_node_tags[rn["node_id"]] = rn["node_tag"]

        # ── Element / material tag bases ─────────────────────────────
        # Element tags must clear every tag already in play: frame elements
        # (including any hinge/bond re-pointing), rigid end-offset links, and
        # anything already registered with OpenSees.
        try:
            max_ops_tag = max(ops.getEleTags(), default=0)
        except Exception:
            max_ops_tag = 0
        max_rigid_tag = max((r[3] for r in self._offset_rigid_links), default=0)
        next_tag = (
            max(
                max(
                    (e.elem_tag for e in self.mesh_model.frame_elements.values() if not e.inactive),
                    default=0,
                ),
                max_ops_tag,
                max_rigid_tag,
                max(self.frame_tag_map.values(), default=0),
            )
            + 1
        )
        next_mat_tag = max(self.material_tags.values(), default=0) + 1000
        mat_cache: dict[float, int] = {}

        for end in plan["ends"]:
            if (end["frame_id"], end["end"]) in combined:
                continue  # folded into the hinge spring by _create_lumped_hinges
            dirs: list[int] = []
            mats: list[int] = []
            for dof, stiffness in end["dofs"]:
                cache_key = round(stiffness, 6)
                mat_tag = mat_cache.get(cache_key)
                if mat_tag is None:
                    mat_tag = next_mat_tag
                    next_mat_tag += 1
                    ops.uniaxialMaterial("Elastic", mat_tag, stiffness)
                    mat_cache[cache_key] = mat_tag
                dirs.append(dof)
                mats.append(mat_tag)

            # Only M3-released (pinned) ends reach here — a non-M3 release at a
            # hinge end is merged above — so the release spring anchors to the
            # structural node (the hinge route left that end un-re-pointed).
            struct_side_tag = end["struct_node_tag"]

            args: list = [
                "zeroLength",
                next_tag,
                struct_side_tag,
                release_node_tags[end["node_id"]],
                "-mat",
                *mats,
                "-dir",
                *dirs,
            ]
            if end["orient"]:
                args += ["-orient", *end["orient"]]
            ops.element(*args)
            next_tag += 1

        # ── Re-point released ends to their release nodes (builder-local) ──
        # The released end maps end-label → release node id; _resolve_frame_endpoints
        # merges this with any hinge re-point.  A merged (non-M3) end is skipped
        # here — the hinge route already re-pointed it onto the hinge node.
        for end in plan["ends"]:
            if (end["frame_id"], end["end"]) in combined:
                continue
            eid = end["frame_id"]
            self._release_repoints.setdefault(eid, {})[end["end"]] = end["node_id"]

    def _create_panel_zones(self) -> None:
        """Emit the panel-zone zero-length springs from ``MeshModel.panel_zones``.

        The Preprocessor has already split each beam-column joint (a column
        node plus a coincident ``*_pz`` beam node, with the beams re-pointed)
        and recorded the Krawinkler & Gupta spring parameters on the mesh.
        This method is read-only with respect to the ``MeshModel``: it only
        writes OpenSees objects — the in-plane translation tie, the out-of-plane
        beam-node fix, the bilinear ``Steel01`` material, and the zero-length
        rotational spring (DOF 5 = RY in a planar X-Z frame).
        """
        panel_zones = self.mesh_model.panel_zones
        if not panel_zones:
            return

        elements = self.mesh_model.frame_elements
        # Compute the next free element tag, avoiding every tag already claimed
        # by the mesh (active frame tags, the frame-tag map) and the live
        # OpenSees domain (shells, walls, rigid links created earlier in
        # build_domain).
        try:
            max_ops_tag = max(ops.getEleTags(), default=0)
        except Exception:
            max_ops_tag = 0
        max_rigid_tag = max(
            (r[3] for r in getattr(self, "_offset_rigid_links", None) or []), default=0
        )
        next_tag = (
            max(
                max(
                    (e.elem_tag for e in elements.values() if not getattr(e, "inactive", False)),
                    default=0,
                ),
                max_ops_tag,
                max_rigid_tag,
                max(self.frame_tag_map.values(), default=0),
            )
            + 1
        )
        mat_tag = 900001  # high, distinct base — avoids load/hinge tag collisions

        for column_node_id, spec in panel_zones.items():
            col_tag = self.mesh_model.nodes[column_node_id].node_tag
            beam_tag = self.mesh_model.nodes[spec.beam_node_id].node_tag

            # ── Panel-zone spring (in-plane rotation DOF 5 = RY) ──
            # Tie the in-plane translations across the panel zone and fix the
            # beam node's out-of-plane DOFs (UY / RX / RZ) exactly; the only
            # relative DOF is the in-plane rotation (RY), carried by the K&G
            # bilinear spring.
            ops.equalDOF(col_tag, beam_tag, 1, 3)
            ops.fix(beam_tag, 0, 1, 0, 1, 0, 1)
            ops.uniaxialMaterial("Steel01", mat_tag, spec.my, spec.k_theta, spec.b)
            ops.element(
                "zeroLength",
                next_tag,
                col_tag,
                beam_tag,
                "-mat",
                mat_tag,
                "-dir",
                5,
            )
            next_tag += 1
            mat_tag += 1

    def _create_rc_joints(self) -> None:
        """Emit the native ``beamColumnJoint`` elements from ``MeshModel.rc_joints``.

        The Preprocessor has already detected each RC joint, inferred its bar
        groups, split the joint node into four panel-face nodes (bottom column,
        right beam, top column, left beam) and re-pointed the members.  This
        method is read-only with respect to the ``MeshModel``: it only writes
        OpenSees objects — 8 ``BarSlip`` springs (column group ×4, each beam's
        bottom/top), 4 near-rigid interface-shear springs, and the ``Pinching4``
        shear panel from the user-supplied ``joint_shear_panel`` envelope.
        """
        rc_joints = self.mesh_model.rc_joints
        if not rc_joints:
            return

        units = self.mesh_model.units
        nodes = self.mesh_model.nodes
        elements = self.mesh_model.frame_elements

        try:
            max_ops_tag = max(ops.getEleTags(), default=0)
        except Exception:
            max_ops_tag = 0
        max_rigid_tag = max(
            (r[3] for r in getattr(self, "_offset_rigid_links", None) or []), default=0
        )
        next_tag = (
            max(
                max(
                    (e.elem_tag for e in elements.values() if not getattr(e, "inactive", False)),
                    default=0,
                ),
                max_ops_tag,
                max_rigid_tag,
                max(self.frame_tag_map.values(), default=0),
            )
            + 1
        )
        mat_tag = 910001  # dedicated band, cf. panel-zone springs at 900001
        iface_e = interface_shear_stiffness(units)

        for spec in rc_joints.values():
            if spec.tier == "joint3d":
                next_tag, mat_tag = self._emit_joint3d(spec, next_tag, mat_tag)
                continue

            # The envelope the Preprocessor validated is carried on the frozen
            # spec; the builder config may still override it (the direct-API
            # path supplies it there).  Either source works — never require the
            # caller to hand the config key to *both* the Preprocessor and the
            # AnalysisBuilder.
            env = self.config.get("joint_shear_panel") or spec.joint_shear_panel or {}
            stress_pa = env.get("stress")
            distortion = env.get("distortion")
            if not stress_pa or not distortion:
                self._log.warning(
                    "elements",
                    f"  ⚠ RC joint '{spec.node_id}': no joint_shear_panel envelope "
                    "— skipping the native joint element.",
                )
                continue

            i_tag = nodes[spec.bottom_column_node].node_tag
            j_tag = nodes[spec.right_beam_node].node_tag
            k_tag = nodes[spec.top_column_node].node_tag
            l_tag = nodes[spec.left_beam_node].node_tag

            if spec.tier == "shear_panel":
                next_tag, mat_tag = self._emit_shear_panel_joint(
                    spec,
                    i_tag,
                    j_tag,
                    k_tag,
                    l_tag,
                    stress_pa,
                    distortion,
                    units,
                    next_tag,
                    mat_tag,
                )
                continue

            right = next(b for b in spec.beams if b.side == "right")
            left = next(b for b in spec.beams if b.side == "left")

            # BarSlip ``wid``/``dep``: the joint dimension transverse to the bar
            # (``depth``) and the member-depth dimension each group sees.
            col_wid, col_dep = spec.depth, spec.width
            bm_wid, bm_dep = spec.depth, spec.height

            col_args = _bar_slip_args(spec.column, spec.fc, col_wid, col_dep, spec.bond, units)
            rb_args = _bar_slip_args(right.bottom, spec.fc, bm_wid, bm_dep, spec.bond, units)
            rt_args = _bar_slip_args(right.top, spec.fc, bm_wid, bm_dep, spec.bond, units)
            lb_args = _bar_slip_args(left.bottom, spec.fc, bm_wid, bm_dep, spec.bond, units)
            lt_args = _bar_slip_args(left.top, spec.fc, bm_wid, bm_dep, spec.bond, units)

            volume = spec.width * spec.height * spec.depth
            materials = [
                # Mat1..3 bottom column: L/R bar-slip + interface-shear
                ("BarSlip", col_args),
                ("BarSlip", col_args),
                ("Elastic", (iface_e,)),
                # Mat4..6 right beam: bottom/top bar-slip + interface-shear
                ("BarSlip", rb_args),
                ("BarSlip", rt_args),
                ("Elastic", (iface_e,)),
                # Mat7..9 top column
                ("BarSlip", col_args),
                ("BarSlip", col_args),
                ("Elastic", (iface_e,)),
                # Mat10..12 left beam: bottom/top bar-slip + interface-shear
                ("BarSlip", lb_args),
                ("BarSlip", lt_args),
                ("Elastic", (iface_e,)),
                # Mat13 shear panel
                ("Pinching4", shear_panel_pinching4_args(stress_pa, distortion, volume, units)),
            ]
            mats = []
            for name, args in materials:
                ops.uniaxialMaterial(name, mat_tag, *args)
                mats.append(mat_tag)
                mat_tag += 1

            ops.element("beamColumnJoint", next_tag, i_tag, j_tag, k_tag, l_tag, *mats)
            next_tag += 1

        # Tie each retained joint node (it carries a joint load / mass) to the
        # bottom column face so its load transfers through the joint element
        # rather than sitting on an orphaned node (P66).  A stiff elastic link
        # is used instead of a rigidLink MPC: a Z-axis rigidLink("beam") MPC has
        # a degenerate geometric transformation (its local x is colinear with
        # the default vecxz), and the bottom face is already a slave of the
        # Joint3D centre node, so an MPC chain would not transfer the load.  A
        # stiff beam with a get_SAP_vecxz orientation transfers all six DOFs
        # with the correct offset.  A joint node with no load was already
        # dropped by the orphan-node pass.
        ties = [
            s
            for s in rc_joints.values()
            if nodes.get(s.node_id) is not None and s.bottom_column_node
        ]
        if ties:
            sec_tag = self._ensure_rigid_section()
            for spec in ties:
                j_nd = nodes[spec.node_id]
                face = nodes[spec.bottom_column_node]
                vecxz = get_SAP_vecxz(
                    np.array([j_nd.x - face.x, j_nd.y - face.y, j_nd.z - face.z]), 0.0
                )
                ops.geomTransf("Linear", next_tag, *vecxz)
                ops.element(
                    "elasticBeamColumn",
                    next_tag,
                    j_nd.node_tag,
                    face.node_tag,
                    sec_tag,
                    next_tag,
                    "-mass",
                    0.0,
                )
                next_tag += 1

    def _emit_shear_panel_joint(
        self,
        spec,
        i_tag: int,
        j_tag: int,
        k_tag: int,
        l_tag: int,
        stress_pa,
        distortion,
        units: dict,
        next_tag: int,
        mat_tag: int,
    ) -> tuple[int, int]:
        """Emit a Level-2 shear-panel-only joint (two cores + one rotational spring).

        Mirrors the benchmark's ``build_rotational_joint``: two coincident core
        nodes — a **column core** ``OC`` and a **beam core** ``OB`` — at the joint
        centre, the four panel-face nodes rigidly linked to their core (columns to
        ``OC``, beams to ``OB``), and one ``zeroLength`` coupling the cores with a
        near-rigid in-plane translation tie (``ux``, ``uz``) and the ``Pinching4``
        MCFT shear-panel spring on the in-plane rotation (``ry``).  The 8
        bar-slip and 4 interface-shear springs of the Level-3 joint are dropped.

        The in-plane/out-of-plane mapping follows the production planar X-Z
        convention (``.clinerules`` §3.11): beams span ``X``, columns span ``Z``,
        so the in-plane translations are ``ux`` (DOF 1) and ``uz`` (DOF 3) and the
        in-plane rotation is ``ry`` (DOF 5).  The out-of-plane DOFs (``uy``,
        ``rx``, ``rz``) are fixed at the face nodes (inherited joint restraint)
        and therefore at both cores through the rigid links.

        Returns:
            The next free ``(element_tag, material_tag)``.
        """
        # The joint centre: the original joint node is removed by the
        # orphan-node pass, so recover it from the column-face nodes (they sit
        # ±half the panel height either side of the centre along the column axis).
        bottom = self.mesh_model.nodes[spec.bottom_column_node]
        top = self.mesh_model.nodes[spec.top_column_node]
        cx = (bottom.x + top.x) / 2.0
        cy = (bottom.y + top.y) / 2.0
        cz = (bottom.z + top.z) / 2.0

        # Core nodes live in the *node* tag space, not the element-tag space
        # ``next_tag`` occupies — allocate them above the current max node tag.
        try:
            node_base = max(ops.getNodeTags(), default=0) + 1
        except Exception:
            node_base = max((n.node_tag for n in self.mesh_model.nodes.values()), default=0) + 1
        oc_tag = node_base
        ob_tag = node_base + 1
        ops.node(oc_tag, cx, cy, cz)
        ops.node(ob_tag, cx, cy, cz)
        self._created_node_tags.update([oc_tag, ob_tag])

        # Rigid member→core links: columns to the column core, beams to the beam core.
        ops.rigidLink("beam", oc_tag, i_tag)  # bottom column
        ops.rigidLink("beam", oc_tag, k_tag)  # top column
        ops.rigidLink("beam", ob_tag, j_tag)  # right beam
        ops.rigidLink("beam", ob_tag, l_tag)  # left beam

        # Near-rigid translation tie (force/length) + the MCFT shear-panel spring.
        tie_e = interface_shear_stiffness(units)
        ops.uniaxialMaterial("Elastic", mat_tag, tie_e)
        tie_tag = mat_tag
        mat_tag += 1
        volume = spec.width * spec.height * spec.depth
        ops.uniaxialMaterial(
            "Pinching4",
            mat_tag,
            *shear_panel_pinching4_args(stress_pa, distortion, volume, units),
        )
        sp_tag = mat_tag
        mat_tag += 1

        ops.element(
            "zeroLength",
            next_tag,
            oc_tag,
            ob_tag,
            "-mat",
            tie_tag,
            tie_tag,
            sp_tag,
            "-dir",
            1,
            3,
            5,
        )
        next_tag += 1
        return next_tag, mat_tag

    def _emit_joint3d(self, spec, next_tag: int, mat_tag: int) -> tuple[int, int]:
        """Emit a bidirectional ``Joint3D`` element from a joint spec.

        The three rotational springs are elastic-perfectly-plastic (``Steel01``,
        zero hardening), each seeded with the Kim–LaFave–Song peak
        ``joint3d_peak_moment`` at a near-rigid initial stiffness (yield rotation
        ``_JOINT3D_YIELD_ROTATION``) — the benchmark's peak-only convention.  The
        centre node is auto-generated by the element (the ``Joint3D`` constructor
        adds an internal node at the face centroid), so only a non-colliding tag
        is allocated here.

        Pinching4 pathway (documented, not yet implemented): replace the three
        ``Steel01`` springs with moment-rotation ``Pinching4`` backbones built
        from the MCFT shear-panel envelope (``capacity/lowes_altoontash.py``),
        mirroring ``_emit_shear_panel_joint`` — the KLS model supplies the peak
        but not the post-peak / reload / pinching parameters, which is why the
        peak-only EPP law ships first.

        Returns:
            The next free ``(element_tag, material_tag)``.
        """
        nodes = self.mesh_model.nodes
        if spec.joint3d_peak_moment <= 0.0:
            self._log.warning(
                "elements",
                f"  ⚠ RC joint '{spec.node_id}': Joint3D peak moment is not "
                "positive (beams carry no usable reinforcement) — skipping.",
            )
            return next_tag, mat_tag

        n1 = nodes[spec.left_beam_node].node_tag
        n2 = nodes[spec.right_beam_node].node_tag
        n3 = nodes[spec.neg_y_face_node].node_tag
        n4 = nodes[spec.pos_y_face_node].node_tag
        n5 = nodes[spec.bottom_column_node].node_tag
        n6 = nodes[spec.top_column_node].node_tag

        try:
            centre_tag = max(ops.getNodeTags(), default=0) + 1
        except Exception:
            centre_tag = max((n.node_tag for n in nodes.values()), default=0) + 1
        # The Joint3D constructor auto-generates its centre node at ``centre_tag``;
        # reserve it so later generated-node allocators cannot reuse it.
        self._created_node_tags.add(centre_tag)

        m_peak = spec.joint3d_peak_moment
        e0 = m_peak / _JOINT3D_YIELD_ROTATION
        springs = []
        for _ in range(3):
            ops.uniaxialMaterial("Steel01", mat_tag, m_peak, e0, 0.0)
            springs.append(mat_tag)
            mat_tag += 1

        ops.element("Joint3D", next_tag, n1, n2, n3, n4, n5, n6, centre_tag, *springs, 0)
        next_tag += 1
        return next_tag, mat_tag

    def _create_bond_slip_springs(self) -> None:
        """Insert zero-length ``Bond_SP01`` slip-rotation springs at member ends.

        Activated via ``config['bond_slip'] = True`` (off by default; only
        meaningful when ``create_fiber_sections`` is on, i.e. the pushover
        fiber rebuild).  Each fibre frame member is split into::

            structural_node_i → zeroLength(bond spring) → bond_i
                              … fibre element bond_i → bond_j …
              bond_j → zeroLength(bond spring) → structural_node_j

        The bond nodes are coincident with the member ends and their
        translation DOFs (1,2,3) are tied with ``equalDOF``, so only the
        end **rotations** are released across the zero-length springs.  Each
        spring is a ``section Aggregator`` with ``Bond_SP01`` (Zhao &
        Sritharan strain-penetration backbone, configured as a
        moment-rotation law) on the ``Mz``/``My`` DOFs plus elastic
        ``P``/``T`` terms — the bar-slip end rotation is added in series
        with the flexural fibre element, softening the post-peak response
        of flexure-critical frames.  The backbone is derived per member
        from the section rebar (:meth:`_derive_bond_slip_backbone`);
        ``config['bond_slip_backbone']`` may override it.

        .. note::
           OpenSeesPy 3.8.0.0 registers the material under its class name
           ``Bond_SP01`` (the Tcl command ``bond_sp01`` is not exported);
           the input values are used directly, so the moment/rotation
           backbone is fed in the model's own units.
        """
        if not self.config.get("bond_slip"):
            return
        if self.config.get("hinge_model") == "lumped":
            import warnings

            warnings.warn(
                "bond_slip and hinge_model='lumped' both re-point member ends — "
                "bond_slip skipped (lumped hinges win).",
                stacklevel=2,
            )
            return
        if not self.config.get("create_fiber_sections", False):
            # Only meaningful for fibre elements; elastic domains skip.
            return

        # ── Idempotency: preserve canonical state on first call ────────
        # Restoration is handled by _restore_bond_canonical_state() in
        # build_domain().
        if not hasattr(self, "_bond_canonical_elements"):
            # Capture the frozen beam endpoints directly from the mesh — panel
            # zones are resolved by the Preprocessor, so a beam already points
            # at its *_pz node here (the correct pre-instrumentation state).
            self._bond_canonical_elements = {
                eid: (elem.node_i, elem.node_j)
                for eid, elem in self.mesh_model.frame_elements.items()
                if not getattr(elem, "inactive", False)
            }

        elements = self.mesh_model.frame_elements
        assignments = self.mesh_model.frame_assignments or {}

        next_node_tag = max(self._created_node_tags, default=0) + 1
        try:
            max_ops_tag = max(ops.getEleTags(), default=0)
        except Exception:
            max_ops_tag = 0
        max_rigid_tag = max(
            (r[3] for r in getattr(self, "_offset_rigid_links", None) or []), default=0
        )
        next_tag = (
            max(
                max((e.elem_tag for e in elements.values() if not e.inactive), default=0),
                max_ops_tag,
                max_rigid_tag,
                max(self.frame_tag_map.values(), default=0),
            )
            + 1
        )
        # Separate counters for bond section/material tags, seeded high to
        # avoid collision with existing tags.
        bond_tag_base = (
            max((v for v in self.section_tags.values()), default=0) + len(self.section_tags) + 100
        )
        bond_mat_tag = bond_tag_base + len(self.section_tags) + 1

        units = self.mesh_model.units
        sy_m = float(self.config.get("bond_slip_sy_m", 0.000254)) * length_scale_factor(units)
        su_m = float(self.config.get("bond_slip_su_factor", 35.0)) * sy_m
        mu_factor = float(self.config.get("bond_slip_mu_factor", 1.4))
        b_ratio = float(self.config.get("bond_slip_b", 0.5))
        pinch = float(self.config.get("bond_slip_R", 0.7))
        override = self.config.get("bond_slip_backbone")

        n_spring = 0
        for eid, elem in list(elements.items()):
            if getattr(elem, "inactive", False):
                continue
            sec_name = assignments.get(eid)
            if not sec_name or sec_name not in self.section_tags:
                continue
            sec = self.mesh_model.sections.get(sec_name)
            if sec is None:
                continue
            ni = self.mesh_model.nodes.get(elem.node_i)
            nj = self.mesh_model.nodes.get(elem.node_j)
            if ni is None or nj is None:
                continue
            L = math.hypot(nj.x - ni.x, nj.y - ni.y, nj.z - ni.z)
            if L < 1e-12:
                continue

            bb = self._derive_bond_slip_backbone(
                sec, sy_m, su_m, mu_factor, b_ratio, pinch, override
            )
            if bb is None:
                continue

            # ── Coincident bond nodes ────────────────────────────────
            bond_i_id = f"{eid}_bond_i"
            bond_j_id = f"{eid}_bond_j"
            bond_i_tag = next_node_tag
            next_node_tag += 1
            bond_j_tag = next_node_tag
            next_node_tag += 1
            self.mesh_model.nodes[bond_i_id] = Node(
                node_id=bond_i_id, node_tag=bond_i_tag, x=ni.x, y=ni.y, z=ni.z
            )
            self.mesh_model.nodes[bond_j_id] = Node(
                node_id=bond_j_id, node_tag=bond_j_tag, x=nj.x, y=nj.y, z=nj.z
            )
            self._created_node_tags.update([bond_i_tag, bond_j_tag])
            ops.node(bond_i_tag, ni.x, ni.y, ni.z)
            ops.node(bond_j_tag, nj.x, nj.y, nj.z)

            # ── Spring materials ─────────────────────────────────────
            mat = self.mesh_model.materials.get(sec.material)
            E_mod = mat.E_mod if mat and mat.E_mod else 1.0
            A_val = getattr(sec, "A", None) or 0.0
            # Rigid terms for the non-slip DOFs (axial, shear, torsion) —
            # a unit-consistent 100× the member axial stiffness, so only
            # the end rotations are released across the spring.
            rigid_k = 100.0 * max(A_val, 1e-6) * E_mod / L

            rigid_tag = bond_mat_tag
            bond_mat_tag += 1
            mz_tag = bond_mat_tag
            bond_mat_tag += 1
            my_tag = bond_mat_tag
            bond_mat_tag += 1
            ops.uniaxialMaterial("Elastic", rigid_tag, rigid_k)
            ops.uniaxialMaterial(
                "Bond_SP01",
                mz_tag,
                bb["my"],
                bb["theta_y"],
                bb["mu"],
                bb["theta_u"],
                bb["b"],
                bb["R"],
            )
            ops.uniaxialMaterial(
                "Bond_SP01",
                my_tag,
                bb["my_w"],
                bb["theta_y_w"],
                bb["mu_w"],
                bb["theta_u_w"],
                bb["b"],
                bb["R"],
            )

            # ── Zero-length spring elements ──────────────────────────
            # Plain zeroLength with per-DOF materials (mirrors the Elwood
            # limit-state springs): dirs 1-4 rigid (axial/shear/torsion),
            # dir 5 = My (weak-axis slip), dir 6 = Mz (strong-axis slip).
            # No equalDOF — the element itself carries every DOF, keeping
            # the Transformation constraint handler compatible with the
            # rigidLink MPC joint offsets.
            try:
                vx, vy, _vz = self._get_local_axes(elem)
                orient = (vx[0], vx[1], vx[2], vy[0], vy[1], vy[2])
            except Exception:
                orient = None
            zl_i_tag = next_tag
            next_tag += 1
            zl_j_tag = next_tag
            next_tag += 1
            _mats = [rigid_tag, rigid_tag, rigid_tag, rigid_tag, my_tag, mz_tag]
            if orient:
                ops.element(
                    "zeroLength",
                    zl_i_tag,
                    ni.node_tag,
                    bond_i_tag,
                    "-mat",
                    *_mats,
                    "-dir",
                    1,
                    2,
                    3,
                    4,
                    5,
                    6,
                    "-orient",
                    *orient,
                )
                ops.element(
                    "zeroLength",
                    zl_j_tag,
                    bond_j_tag,
                    nj.node_tag,
                    "-mat",
                    *_mats,
                    "-dir",
                    1,
                    2,
                    3,
                    4,
                    5,
                    6,
                    "-orient",
                    *orient,
                )
            else:
                ops.element(
                    "zeroLength",
                    zl_i_tag,
                    ni.node_tag,
                    bond_i_tag,
                    "-mat",
                    *_mats,
                    "-dir",
                    1,
                    2,
                    3,
                    4,
                    5,
                    6,
                )
                ops.element(
                    "zeroLength",
                    zl_j_tag,
                    bond_j_tag,
                    nj.node_tag,
                    "-mat",
                    *_mats,
                    "-dir",
                    1,
                    2,
                    3,
                    4,
                    5,
                    6,
                )

            # ── Shorten the fibre element to span the bond nodes ─────
            elem.node_i = bond_i_id
            elem.node_j = bond_j_id
            n_spring += 1

        if n_spring:
            self._log.info("elements", f"Inserted bond-slip springs on {n_spring} member(s)")

    def _derive_bond_slip_backbone(
        self,
        sec,
        sy_m: float,
        su_m: float,
        mu_factor: float,
        b_ratio: float,
        pinch: float,
        override,
    ) -> Optional[dict]:
        """Derive (or read) the ``Bond_SP01`` moment-rotation backbone.

        ``config['bond_slip_backbone']`` may be an explicit dict (model
        units, keys ``my``, ``theta_y``, ``mu``, ``theta_u`` with optional
        weak-axis ``*_w`` variants and ``b``/``R``); otherwise the backbone
        is derived per section from the rebar:

        * ``My = A_s · f_y · jd`` (tension steel × lever arm)
        * ``θ_y = sy / jd`` (yield slip over the lever arm)
        * ``Mu = bond_slip_mu_factor · My``; ``θ_u = su / jd``

        Returns ``None`` when the section lacks rebar data (no spring is
        inserted for that member).
        """
        if isinstance(override, dict):
            return {
                "my": float(override["my"]),
                "theta_y": float(override["theta_y"]),
                "mu": float(override["mu"]),
                "theta_u": float(override["theta_u"]),
                "my_w": float(override.get("my_w", override["my"])),
                "theta_y_w": float(override.get("theta_y_w", override["theta_y"])),
                "mu_w": float(override.get("mu_w", override["mu"])),
                "theta_u_w": float(override.get("theta_u_w", override["theta_u"])),
                "b": float(override.get("b", b_ratio)),
                "R": float(override.get("R", pinch)),
            }

        depth = float(getattr(sec, "depth", None) or 0.0)
        bf = float(getattr(sec, "bf", None) or 0.0)
        cover = float(getattr(sec, "cover", None) or 0.0)
        top_bars = int(getattr(sec, "top_bars", None) or 0)
        dia = float(getattr(sec, "top_bar_dia", None) or 0.0)
        rebar_mat_name = getattr(sec, "rebar_material", None)
        rebar_mat = self.mesh_model.materials.get(rebar_mat_name) if rebar_mat_name else None
        fy = float(getattr(rebar_mat, "Fy", 0.0) or 0.0)
        if top_bars <= 0 or dia <= 0.0 or fy <= 0.0 or depth <= 0.0 or cover < 0.0:
            return None
        As = math.pi / 4.0 * dia * dia * float(top_bars)

        def _backbone(dim: float) -> tuple:
            jd = max(dim - 2.0 * cover, 1e-6)
            my = As * fy * jd
            return my, sy_m / jd, my * mu_factor, su_m / jd

        my, theta_y, mu, theta_u = _backbone(depth)
        my_w, theta_y_w, mu_w, theta_u_w = _backbone(bf if bf > 0.0 else depth)
        return {
            "my": my,
            "theta_y": theta_y,
            "mu": mu,
            "theta_u": theta_u,
            "my_w": my_w,
            "theta_y_w": theta_y_w,
            "mu_w": mu_w,
            "theta_u_w": theta_u_w,
            "b": b_ratio,
            "R": pinch,
        }
