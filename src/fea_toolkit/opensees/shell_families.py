"""Shell element-family selection (thin / thick / nonlinear) and stiffness helpers.

The toolkit builds 3-D shell elements in two matched families so a triangle
(3-node) and a quad (4-node) element always share one formulation — never
mixing a thick quad with a thin triangle at the same interface:

- **Thin** (Kirchhoff / DKT): ``ShellDKGQ`` / ``ShellDKGT`` (linear) and
  ``ShellNLDKGQ`` / ``ShellNLDKGT`` (nonlinear).
- **Thick** (Mindlin / MITC): ``ASDShellQ4`` / ``ASDShellT3``.

``ShellMITC4`` is the legacy quad-only spelling (there is no ``ShellMITC3``);
it is mapped into the thick family with ``ASDShellT3`` as its triangle sibling.

The section-stiffness helpers live here too: :func:`bending_thickness_modifier`
maps a distinct ``BendThick`` to the ``ElasticMembranePlateSection``
``EpModifier``, and the orthotropic pair :func:`is_orthotropic_section` /
:func:`orthotropic_plate_constants` maps anisotropic ``stiffness_modifiers`` to
an orthotropic ``LayeredShell``.  See ``docs/shell_support.md``.

This module is pure data — it imports no ``ops`` — so the Preprocessor can
read it without loading OpenSees.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..model.sap_data import ShellSection

#: Sentinel ``AreaElementProperties.element_type`` value meaning "no explicit
#: override — resolve the family from the section's ``shell_type`` (and the
#: nonlinear family for layered sections) at build time".
SHELL_FAMILY_AUTO = "auto"

#: Quad shell element → its 3-node sibling and formulation family.
SHELL_FAMILIES: dict[str, dict[str, Optional[str]]] = {
    "ShellDKGQ": {"quad": "ShellDKGQ", "tri": "ShellDKGT", "family": "thin"},
    "ShellNLDKGQ": {"quad": "ShellNLDKGQ", "tri": "ShellNLDKGT", "family": "thin"},
    "ASDShellQ4": {"quad": "ASDShellQ4", "tri": "ASDShellT3", "family": "thick"},
    # Legacy quad-only; no ``ShellMITC3`` exists, so triangles use the thick sibling.
    "ShellMITC4": {"quad": "ShellMITC4", "tri": "ASDShellT3", "family": "thick"},
}


def default_shell_element(sec: ShellSection) -> str:
    """Return the default linear quad shell element for a section.

    The family is chosen from the section's CSI ``shell_type``: any type
    containing "Thick" (``"Shell-Thick"``, ``"Plate-Thick"``) selects the thick
    family ``ASDShellQ4``; everything else (``"Shell-Thin"``, ``"Membrane"``,
    ``"Plate-Thin"``, unspecified) selects the thin family ``ShellDKGQ``.

    Args:
        sec: A :class:`~fea_toolkit.model.sap_data.ShellSection` (or any object
            exposing ``shell_type``).

    Returns:
        The quad element command name.
    """
    st = (getattr(sec, "shell_type", None) or "").lower()
    if "thick" in st:
        return "ASDShellQ4"
    return "ShellDKGQ"


def quad_to_tri(quad: str) -> Optional[str]:
    """Return the 3-node sibling of a quad shell element, or ``None``."""
    entry = SHELL_FAMILIES.get(quad)
    return entry["tri"] if entry is not None else None


def bending_thickness_modifier(sec: ShellSection) -> float:
    """Return the ``EpModifier`` mapping a shell's membrane thickness to its bending thickness.

    ``ElasticMembranePlateSection`` carries one thickness ``h`` that drives both
    membrane (∝ h) and bending (∝ h³) stiffness.  Its optional ``EpModifier``
    argument scales the bending (and transverse-shear) stiffness only, so
    ``EpModifier = (bend_thick / h)³`` reproduces a shell authored with a
    distinct ``BendThick`` exactly, leaving the membrane stiffness at ``h``.
    Returns ``1.0`` (no modification) when the section has no distinct positive
    bending thickness.
    """
    h = getattr(sec, "thickness", 0.0) or 0.0
    bend = getattr(sec, "bend_thick", None)
    if not bend or bend <= 0.0 or h <= 0.0:
        return 1.0
    return (bend / h) ** 3


def is_orthotropic_section(sec: ShellSection) -> bool:
    """Return ``True`` when a shell section's stiffness modifiers are anisotropic.

    Anisotropic means the *direct* modifiers differ between the two local
    in-plane directions: ``M11Mod ≠ M22Mod`` (bending) or ``F11Mod ≠ F22Mod``
    (membrane).  Such a section cannot be represented by the isotropic
    ``ElasticMembranePlateSection`` and is emitted as an orthotropic
    ``LayeredShell`` instead — see :func:`orthotropic_plate_constants`.

    Args:
        sec: A :class:`~fea_toolkit.model.sap_data.ShellSection` (or any object
            exposing ``stiffness_modifiers``).

    Returns:
        ``True`` when the section's direct stiffness modifiers are anisotropic.
    """
    mods = getattr(sec, "stiffness_modifiers", None) or {}
    m11 = mods.get("M11Mod")
    m22 = mods.get("M22Mod")
    f11 = mods.get("F11Mod")
    f22 = mods.get("F22Mod")
    bending_aniso = m11 is not None and m22 is not None and abs(m11 - m22) > 1e-12
    membrane_aniso = f11 is not None and f22 is not None and abs(f11 - f22) > 1e-12
    return bending_aniso or membrane_aniso


def orthotropic_plate_constants(
    E: float, nu: float, modifiers: Optional[dict[str, float]]
) -> dict[str, float]:
    """Map a shell's anisotropic stiffness modifiers to ``ElasticOrthotropic`` constants.

    Returns the nine ``nDMaterial ElasticOrthotropic`` arguments
    (``Ex, Ey, Ez, vxy, vyz, vzx, Gxy, Gyz, Gzx``) that reproduce the section's
    directional modifiers.  The orthotropy is driven by the **bending**
    modifiers ``M11Mod``/``M22Mod``/``M12Mod`` — the dominant shell behaviour,
    and the one-way-deck case — and falls back to the **membrane** modifiers
    ``F11Mod``/``F22Mod``/``F12Mod`` when the bending is isotropic.
    ``V13Mod``/``V23Mod`` scale the two transverse shears.

    The directional **bending** stiffness is reproduced exactly: OpenSees's
    orthotropic plate carries a ``(1 - vxy·vyx)`` factor (with ``vxy = nu`` and
    ``vyx = nu·Ey/Ex`` by symmetry), so ``Ex``/``Ey`` are corrected to recover
    the isotropic ``(1 - nu²)`` denominator, giving
    ``D_b = Ex·h³ / (12(1-nu²)) = M11Mod·E·h³ / (12(1-nu²))``.

    .. note::

       OpenSees couples a shell's membrane and bending stiffness through one set
       of material moduli, so the directional modifiers scale **both**.  A
       SAP2000 shell that authors independent membrane and bending modifiers
       (e.g. an isotropic membrane with one-way bending) cannot be represented
       exactly by any stock OpenSees section — the membrane becomes orthotropic
       too.  Full membrane/bending decoupling would need a custom section.

    Args:
        E: Base isotropic elastic modulus (model units).
        nu: Base Poisson ratio.
        modifiers: The section's ``stiffness_modifiers`` dict (may be ``None``).

    Returns:
        A dict with keys ``Ex, Ey, Ez, vxy, vyz, vzx, Gxy, Gyz, Gzx``.
    """
    mods = modifiers or {}
    m11 = mods.get("M11Mod", 1.0) or 1.0
    m22 = mods.get("M22Mod", 1.0) or 1.0
    f11 = mods.get("F11Mod", 1.0) or 1.0
    f22 = mods.get("F22Mod", 1.0) or 1.0
    m12 = mods.get("M12Mod", 1.0) or 1.0
    f12 = mods.get("F12Mod", 1.0) or 1.0
    v13 = mods.get("V13Mod", 1.0) or 1.0
    v23 = mods.get("V23Mod", 1.0) or 1.0

    if abs(m11 - m22) > 1e-12:
        ex_scale, ey_scale, shear_scale = m11, m22, m12
    elif abs(f11 - f22) > 1e-12:
        ex_scale, ey_scale, shear_scale = f11, f22, f12
    else:  # isotropic — the caller should not have reached here
        ex_scale = ey_scale = shear_scale = 1.0

    vxy = nu
    vyx = nu * (ey_scale / ex_scale) if ex_scale else 0.0
    denom = 1.0 - nu * nu
    correction = (1.0 - vxy * vyx) / denom if denom else 1.0
    G = E / (2.0 * (1.0 + nu))

    return {
        "Ex": ex_scale * E * correction,
        "Ey": ey_scale * E * correction,
        "Ez": E,
        "vxy": vxy,
        "vyz": 0.0,
        "vzx": 0.0,
        "Gxy": shear_scale * G,
        "Gyz": v23 * G,
        "Gzx": v13 * G,
    }
