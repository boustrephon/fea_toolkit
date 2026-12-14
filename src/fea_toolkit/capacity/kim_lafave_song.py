"""Kim–LaFave–Song RC beam-column joint shear strength (capacity layer).

The Kim–LaFave–Song (KLS) family of empirical joint shear models regresses the
peak joint shear stress of 341 tested RC beam-column joints (Kim, LaFave & Song
2009, *Mag. Concr. Res.* 61(2):119–132, DOI ``10.1680/macr.2008.00068``; Kim &
LaFave 2008, *ACI Struct. J.* 105(6):770–780; Kim 2007, *Newmark Report 020*)
against concrete strength, the beam reinforcement index, the joint transverse
reinforcement and the joint geometry.  This is the *strength* anchor for the
bidirectional native ``Joint3D`` element (Altoontash–Deierlein): the element's
three materials are rotational springs whose input is the joint block's
shear-equivalent moment, and this module turns a joint's section inputs into
that peak moment.

Only the **peak strength** is implemented — the simplified two-parameter model
of Kim & LaFave (2009):

    τ_max (MPa) = 0.483 · BI^0.3 · f′c^0.75

where ``BI = (ρ_b · f_yb) / f′c`` is the beam reinforcement index.  The in-plane
geometry factor ``JP`` (1.0 interior / 0.75 exterior / 0.5 knee) is taken from
the fuller Kim & LaFave (2008) regression; the remaining refinements (joint
transverse reinforcement index ``JI``, the provided-to-recommended ``Ash`` and
spacing ratios, out-of-plane geometry ``TB``, joint eccentricity) and the full
post-peak strain envelope are *cited, not transcribed* — they need the
digitised 341-joint database, which is the remaining validation step.  That
database cross-check is **deferred**: the NSEL Report 020 Appendix A table
lists each subassemblage's *experimental* joint shear stress/strain and a few
joint parameters (``Ash`` ratio, transverse-beam count, eccentricity), but not
the model inputs (``ρ_b``/``f_yb`` and ``f′c`` that form ``BI``), so a digitised
point cannot be recomputed from the formula — the cross-check would be circular.
The Melo/Pohoryles C-noSLT benchmark (``benchmarks/melo_joint.py``) is the
documented substitute: a fully-specified specimen whose experimental joint shear
stress is derived from its measured peak lateral force.

Unit convention (``.clinerules`` §4.6): strengths are authored in **SI (Pa)**,
lengths in **m**; the caller scales to model units exactly once.  This module
imports no OpenSees.
"""

from __future__ import annotations

import math

__all__ = ["joint_shear_equivalent_moment", "joint_shear_stress_pa"]

#: Kim & LaFave (2009) simplified-model coefficient (MPa), for f′c in MPa and
#: the dimensionless beam reinforcement index ``BI``.
_KLS_COEFFICIENT = 0.483

#: In-plane geometry factor (Kim & LaFave 2008) — interior / exterior / knee.
JOINT_TYPE_FACTORS = {"interior": 1.0, "exterior": 0.75, "knee": 0.5}


def joint_shear_stress_pa(
    fc_pa: float,
    beam_reinforcement_index: float,
    joint_type: str = "interior",
) -> float:
    """Peak joint shear stress (Pa) — the Kim–LaFave–Song simplified model.

    Args:
        fc_pa: Concrete compressive strength (SI, Pa).
        beam_reinforcement_index: ``BI = (ρ_b · f_yb) / f′c`` — the beam
            longitudinal reinforcement index (dimensionless, positive).
        joint_type: ``"interior"``, ``"exterior"`` or ``"knee"`` — the in-plane
            geometry factor ``JP`` (1.0 / 0.75 / 0.5).

    Returns:
        The peak joint shear stress in Pa.

    Raises:
        ValueError: If *joint_type* is unknown, or ``fc_pa`` /
            *beam_reinforcement_index* is not finite and strictly positive.
    """
    factor = JOINT_TYPE_FACTORS.get(joint_type)
    if factor is None:
        raise ValueError(
            f"unknown joint_type {joint_type!r} (expected {sorted(JOINT_TYPE_FACTORS)})"
        )
    if not (math.isfinite(fc_pa) and fc_pa > 0.0):
        raise ValueError(f"fc_pa must be finite and positive, got {fc_pa!r}")
    if not (math.isfinite(beam_reinforcement_index) and beam_reinforcement_index > 0.0):
        raise ValueError(
            f"beam_reinforcement_index must be finite and positive, "
            f"got {beam_reinforcement_index!r}"
        )
    fc_mpa = fc_pa / 1.0e6
    tau_mpa = _KLS_COEFFICIENT * (beam_reinforcement_index**0.3) * (fc_mpa**0.75) * factor
    return tau_mpa * 1.0e6


def joint_shear_equivalent_moment(tau_pa: float, joint_volume_m3: float) -> float:
    """Shear-equivalent moment (N·m) for one ``Joint3D`` rotational spring.

    The Altoontash–Deierlein ``Joint3D`` element's three materials are rotational
    springs characterising the joint block's three shear-deformation modes; the
    average joint shear stress is applied as a *shear-equivalent moment* by
    multiplying it by the joint block volume (see the ``Joint3D`` element
    documentation, Appendix B).  A caller seeds a ``Pinching4`` moment-rotation
    backbone with this peak moment.

    Args:
        tau_pa: Average joint shear stress (Pa) — e.g. from
            :func:`joint_shear_stress_pa`.
        joint_volume_m3: Joint block volume (m³) — the joint width × the column
            depth × the beam depth.

    Returns:
        The peak shear-equivalent moment in N·m.
    """
    return tau_pa * joint_volume_m3
