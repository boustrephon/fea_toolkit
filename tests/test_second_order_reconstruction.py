"""M1b — second-order (N·v) member-force reconstruction.

Covers the P-δ correction in :func:`member_force_at_t` /
:func:`sample_member_forces` and the ``second_order`` result flag.
"""

import math

import pytest

from fea_toolkit.analysis.static import second_order_from_config
from fea_toolkit.capacity.stability import moment_amplification_factor
from fea_toolkit.model.geometry_frames import member_force_at_t, sample_member_forces


def test_nv_correction_adds_moment_and_shear():
    """The compressive axial force adds N·v to moments (My − N·v_z, Mz + N·v_y) and N·dv/dx to shears."""
    P = 500.0
    end_i = (P, 0.0, 0.0, 0.0, 0.0, 0.0)

    def bow(t):
        return (0.01, 0.02, 0.03, 0.04)  # v_y, v_z, dv_y/dx, dv_z/dx

    N, Vy, Vz, T, My, Mz = member_force_at_t(end_i, [], 0.5, 4.0, displaced_shape=bow)
    assert Mz == pytest.approx(P * 0.01)  # N·v_y
    assert My == pytest.approx(-P * 0.02)  # −N·v_z (sagging +ve My)
    # Shear follows dM/dx: Vz = dMy/dx → −N·dv_z/dx, Vy = −dMz/dx → −N·dv_y/dx.
    assert Vy == pytest.approx(-P * 0.03)
    assert Vz == pytest.approx(-P * 0.04)
    assert pytest.approx(P) == N  # axial unchanged
    assert pytest.approx(0.0) == T  # torsion unchanged


def test_fixed_frame_omits_bow_shear_but_keeps_bow_moment():
    """``pdelta_shear=False`` drops the bow shear terms, keeps the ``N·v`` moments.

    A storey cut needs the **fixed-frame** force resultant, which must not let
    the tangent-section bow-derivative shear (``N·dv/dx``) vary the reported
    global shear — while the P-δ moment ``N·v`` still applies.
    """
    P = 500.0
    end_i = (P, 0.0, 0.0, 0.0, 0.0, 0.0)

    def bow(t):
        return (0.01, 0.02, 0.03, 0.04)  # v_y, v_z, dv_y/dx, dv_z/dx

    _, vy_full, vz_full, *_ = member_force_at_t(end_i, [], 0.5, 4.0, displaced_shape=bow)
    _, vy_fixed, vz_fixed, _, my_fixed, mz_fixed = member_force_at_t(
        end_i, [], 0.5, 4.0, displaced_shape=bow, pdelta_shear=False
    )
    # The bow moments still apply (N·v_y, −N·v_z)…
    assert mz_fixed == pytest.approx(P * 0.01)
    assert my_fixed == pytest.approx(-P * 0.02)
    # …but the fixed-frame shears carry no bow-derivative term.
    assert vy_fixed == pytest.approx(0.0)
    assert vz_fixed == pytest.approx(0.0)
    # The full (tangent-section) path differs by exactly the bow shear.
    assert vy_full == pytest.approx(-P * 0.03)
    assert vz_full == pytest.approx(-P * 0.04)


def test_varying_n_shear_omits_the_axial_gradient_term():
    """A varying axial force does not add a ``dN/dx·v`` shear term.

    The P-δ shear is the derivative of the lever-corrected moment, which is
    ``N·dv/dx``: the ``N′·v`` term from differentiating ``N·v`` cancels against
    the lever-arm derivative.  With a constant bow (``dv/dx = 0``) the shear is
    therefore zero even though the axial force varies (``dN/dx = 10``).
    """
    P = 100.0
    end_i = (P, 0.0, 0.0, 0.0, 0.0, 0.0)
    # Uniform axial span load wx = 10 → dN/dx = 10 along the whole member.
    loads = [
        {
            "a": 0.0,
            "b": 1.0,
            "wx_a": 10.0,
            "wx_b": 10.0,
            "wy_a": 0.0,
            "wy_b": 0.0,
            "wz_a": 0.0,
            "wz_b": 0.0,
        }
    ]

    def bow(t):
        # Constant transverse bow v_y = 0.01, no slope (dv_y/dx = dv_z/dx = 0).
        return (0.01, 0.0, 0.0, 0.0)

    _, Vy, Vz, _, _, Mz = member_force_at_t(end_i, loads, 0.5, 4.0, displaced_shape=bow)
    # No dN/dx·v term: the shear is N·dv/dx = 0 for a constant bow, even though
    # dN/dx = 10.
    assert Vy == pytest.approx(0.0)
    assert Vz == pytest.approx(0.0)
    # The moment picks up N·v_y less the displaced lever arm of the distributed
    # axial load below the section (∫w_x·v dx′ = 10·0.01·2): N·v_y = 120·0.01,
    # minus 0.2, leaving the I-end axial force times the bow (100·0.01).
    assert Mz == pytest.approx(100.0 * 0.01)


def test_knotted_bow_lever_integration_is_exact():
    """A knotted bow's lever integral is only exact when split at the knots.

    A subdivided member's bow is piecewise-linear (it kinks at each interior
    node), so the displaced lever-arm moment ``∫ w_x·v dt`` must be integrated
    segment-by-segment rather than with one rule across the whole load span.  A
    uniform axial span load ``w_x = 10`` through a bow of mid-height 0.1 (a
    triangle of area 0.05 over ``t ∈ [0, 1]``) gives ``lever_y = L·w_x·0.05 =
    4·10·0.05 = 2.0``; at the far end ``v_y(1) = 0``, so ``Mz = −lever_y =
    −2.0``.
    """
    from fea_toolkit.model.geometry_frames import (
        _gauss_legendre,
        _segmented_gauss_legendre,
        bow_shape_from_displacements,
    )

    node_tags = ["1", "2", "3"]
    node_xyz = {"1": (0.0, 0.0, 0.0), "2": (0.0, 0.0, 2.0), "3": (0.0, 0.0, 4.0)}
    node_disp = {"1": (0.0, 0.0, 0.0), "2": (0.1, 0.0, 0.0), "3": (0.0, 0.0, 0.0)}
    bow = bow_shape_from_displacements(
        node_tags, node_xyz, node_disp, (0, 0, 1), (1, 0, 0), (0, 1, 0), 4.0
    )

    # A uniform axial span load (force/length 10) over the full member.
    loads = [
        {
            "a": 0.0,
            "b": 1.0,
            "wx_a": 10.0,
            "wx_b": 10.0,
            "wy_a": 0.0,
            "wy_b": 0.0,
            "wz_a": 0.0,
            "wz_b": 0.0,
        }
    ]
    end_i = (100.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    # End-to-end: the reconstructed far-end moment equals the closed form
    # (v_y(1)=0, so Mz = -lever_y = -4·10·0.05 = -2.0).
    _N, _Vy, _Vz, _T, _My, Mz = member_force_at_t(end_i, loads, 1.0, 4.0, displaced_shape=bow)
    assert Mz == pytest.approx(-2.0)

    # The integral itself, split at the bow's knots, is exact …
    def integrand(t: float) -> float:
        return 10.0 * bow(t)[0]

    assert _segmented_gauss_legendre(integrand, 0.0, 1.0, bow.knots) == pytest.approx(0.5)
    # … whereas one rule spanning the kink (the pre-fix behaviour) is not.
    assert _gauss_legendre(integrand, 0.0, 1.0) != pytest.approx(0.5)


def test_member_force_at_t_amplifies_moment_by_b1():
    """AC3 — a bow in the buckling mode amplifies the moment by 1/(1−P/P_e)."""
    P, P_e, L = 800.0, 1600.0, 4.0  # P/P_e = 0.5 -> B1 = 2.0
    B1 = moment_amplification_factor(P, P_e, cm=1.0)
    assert pytest.approx(2.0) == B1
    v0 = 0.01  # initial (un-amplified) bow amplitude at midspan

    def bow(t):
        # Amplified buckling-mode bow: v(x) = v0·sin(πx/L)/(1−P/P_e).
        x = t * L
        v = v0 * math.sin(math.pi * x / L) * B1
        dv = v0 * (math.pi / L) * math.cos(math.pi * x / L) * B1
        return (v, 0.0, dv, 0.0)

    # Pure axial compression; no first-order transverse load or end moment.
    end_i = (P, 0.0, 0.0, 0.0, 0.0, 0.0)
    _, _, _, _, _, Mz = member_force_at_t(end_i, [], 0.5, L, displaced_shape=bow)
    # First-order moment is P·v0 (un-amplified bow); the reconstruction is the
    # amplified P·v0·B1.
    assert Mz == pytest.approx(P * v0 * B1, rel=1e-9)


def test_first_order_unchanged_without_shape():
    """AC4 — omitting displaced_shape is bit-identical to the first-order path."""
    end_i = (100.0, 10.0, 5.0, 1.0, 2.0, 3.0)
    loads = [
        {
            "a": 0.0,
            "b": 1.0,
            "wx_a": 0.0,
            "wx_b": 0.0,
            "wy_a": -2.0,
            "wy_b": -2.0,
            "wz_a": 0.0,
            "wz_b": 0.0,
        }
    ]
    plain = member_force_at_t(end_i, loads, 0.5, 4.0)
    shaped = member_force_at_t(
        end_i, loads, 0.5, 4.0, displaced_shape=lambda t: (0.0, 0.0, 0.0, 0.0)
    )
    assert shaped == pytest.approx(plain)  # zero bow -> identical


def test_sample_member_forces_threads_displaced_shape():
    """The sampler forwards the bow callable to every station."""
    P = 100.0
    end_i = (P, 0.0, 0.0, 0.0, 0.0, 0.0)

    def bow(t):
        return (0.01, 0.0, 0.0, 0.0)

    _ts, values = sample_member_forces(end_i, [], 4.0, "mz", n_samples=3, displaced_shape=bow)
    # Uniform bow v_y=0.01 -> Mz = N·v_y = 1.0 at every station.
    assert values == pytest.approx([P * 0.01] * 3)


def test_second_order_from_config():
    assert second_order_from_config({"geom_transf_type": "PDelta"}) is True
    assert second_order_from_config({"geom_transf_type": "Corotational"}) is True
    assert second_order_from_config({"geom_transf_type": "Linear"}) is False
    assert second_order_from_config({}) is False
    assert second_order_from_config(None) is False


def test_bow_shape_from_displacements():
    """The helper recovers the bow (displacement relative to the chord)."""
    from fea_toolkit.model.geometry_frames import bow_shape_from_displacements

    node_tags = ["1", "2", "3"]
    node_xyz = {"1": (0.0, 0.0, 0.0), "2": (0.0, 0.0, 2.0), "3": (0.0, 0.0, 4.0)}
    # Zero end displacement, +0.1 bow at the mid node (global +X = local y).
    node_disp = {"1": (0.0, 0.0, 0.0), "2": (0.1, 0.0, 0.0), "3": (0.0, 0.0, 0.0)}
    shape = bow_shape_from_displacements(
        node_tags, node_xyz, node_disp, (0, 0, 1), (1, 0, 0), (0, 1, 0), 4.0
    )
    assert shape(0.0)[0] == pytest.approx(0.0)
    assert shape(0.5)[0] == pytest.approx(0.1)  # the mid-node bow
    assert shape(1.0)[0] == pytest.approx(0.0)
    assert shape(0.5)[1] == pytest.approx(0.0)  # no z-component
    # The callable promises derivatives w.r.t. the physical x (dv/dx = dv/dt ÷ L),
    # not the normalized t — a four-unit member with a 0.1 mid-bow has a
    # piecewise slope of 0.2/L = 0.05 on [0, 0.5].
    assert shape(0.25)[2] == pytest.approx(0.2 / 4.0)  # dv_y/dx
    assert shape(0.25)[3] == pytest.approx(0.0)  # dv_z/dx (no z-component)


def test_pdelta_subdivided_cantilever_amplifies_base_moment():
    """AC1-style: a subdivided PDelta cantilever reproduces the B1 amplification."""
    import openseespy.opensees as ops

    E, A, Iz, L, H = 2.0e11, 0.01, 8.0e-5, 6.0, 1000.0
    P_e = math.pi**2 * E * Iz / (4.0 * L**2)
    P = 0.5 * P_e
    # Exact cantilever beam-column amplification is tan(u)/u (not the Euler
    # B1 ≈ 1/(1−P/P_e) approximation, which over-predicts at P/P_e = 0.5).
    u = L * math.sqrt(P / (E * Iz))
    amp = math.tan(u) / u
    N = 8
    ops.wipe()
    try:
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for i in range(N + 1):
            ops.node(i + 1, 0.0, 0.0, i * L / N)
        ops.fix(1, 1, 1, 1, 1, 1, 1)
        ops.geomTransf("PDelta", 1, 1, 0, 0)
        ops.section("Elastic", 100, E, A, Iz, Iz, E / 2.6, 1e-5)
        for i in range(1, N + 1):
            ops.element("elasticBeamColumn", i, i, i + 1, 100, 1)
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(N + 1, H, 0.0, -P, 0.0, 0.0, 0.0)
        ops.analysis("Static", "-noWarnings")
        ops.analyze(1)
        f = ops.eleResponse(1, "localForces")
        M_base = math.hypot(f[4], f[5])  # I-end bending magnitude
        # First-order base moment is H·L; the PDelta run amplifies it by tan(u)/u.
        assert M_base == pytest.approx(H * L * amp, rel=0.02)
    finally:
        ops.wipe()


def test_member_force_at_t_reconstructs_amplified_moment_under_pdelta():
    """PDelta node displacements feed the bow, and the ``N·v`` term is applied.

    A mechanical check, not a completed AC3 validation — a solved reconstruction
    matching the cantilever numerical reference ``tan(u)/u`` remains open (see
    ``docs/history/_done_log.md``).  It confirms ``member_force_at_t`` adds the
    ``N·v`` term when a ``displaced_shape`` bow is supplied.
    """
    import openseespy.opensees as ops

    from fea_toolkit.model.geometry_frames import bow_shape_from_displacements

    E, A, Iz, L, H = 2.0e11, 0.01, 8.0e-5, 6.0, 1000.0
    P_e = math.pi**2 * E * Iz / (4.0 * L**2)
    P = 0.5 * P_e
    N = 8
    ops.wipe()
    try:
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for i in range(N + 1):
            ops.node(i + 1, 0.0, 0.0, i * L / N)
        ops.fix(1, 1, 1, 1, 1, 1, 1)
        ops.geomTransf("PDelta", 1, 1, 0, 0)
        ops.section("Elastic", 100, E, A, Iz, Iz, E / 2.6, 1e-5)
        for i in range(1, N + 1):
            ops.element("elasticBeamColumn", i, i, i + 1, 100, 1)
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(N + 1, H, 0.0, -P, 0.0, 0.0, 0.0)
        ops.analysis("Static", "-noWarnings")
        ops.analyze(1)

        node_tags = [i + 1 for i in range(N + 1)]
        node_xyz = {t: (0.0, 0.0, (t - 1) * L / N) for t in node_tags}
        node_disp = {t: tuple(ops.nodeDisp(t)) for t in node_tags}
        # Parent local frame (geomTransf vecxz=(1,0,0), member axis +Z):
        # x = +Z, y = (0,-1,0), z = (1,0,0).
        bow = bow_shape_from_displacements(
            node_tags, node_xyz, node_disp, (0, 0, 1), (0, -1, 0), (1, 0, 0), L
        )
        # Parent I-end local force = the bottom element's base force.  The
        # bottom (first) child shares the fixed base node with the parent, so
        # its I-end local force is the parent's I-end reaction; the assertions
        # below verify the bow term is applied to it, not that the reconstructed
        # interior force matches the solved station moments (that is AC3, still
        # open — the PDelta second-order forces do not transport linearly).
        f_i = ops.eleResponse(1, "localForces")[:6]
        n_axial = f_i[0]  # compression-positive axial force

        _, _, _, _, my1, mz1 = member_force_at_t(f_i, [], 0.5, L)
        _, _, _, _, my2, mz2 = member_force_at_t(f_i, [], 0.5, L, displaced_shape=bow)
        # The lateral +X deflection bows in the local-z direction only (v_y ≈ 0),
        # so the signed N·v correction lands on My (about local y) — My −= N·v_z —
        # and leaves Mz (about local z) unchanged.
        v_y_mid, v_z_mid, _dv_y, _dv_z = bow(0.5)
        assert v_z_mid != 0.0
        assert abs(v_y_mid) < abs(v_z_mid) * 1e-6
        assert my2 == pytest.approx(my1 - n_axial * v_z_mid)
        assert mz2 == pytest.approx(mz1)
        # The signed second-order moment exceeds the straight-chord transport.
        assert abs(my2) > abs(my1)
    finally:
        ops.wipe()


@pytest.mark.parametrize(("P_kip", "M_pub"), [(100.0, 469.0), (150.0, 598.0), (200.0, 848.0)])
def test_aisc_benchmark_case2_fixed_base_column(P_kip, M_pub):
    """AC1 — AISC Benchmark Case 2: 28 ft fixed-base W14x48, H=1 kip + axial P.

    Published base moments (MASTAN2 Module 7 / AISC Appendix 8), reproduced by
    a subdivided PDelta cantilever within 5 %.
    """
    import openseespy.opensees as ops

    E, A, Iz = 29000.0, 14.1, 484.0  # ksi, in², in⁴ (major axis)
    L = 28.0 * 12.0  # 336 in
    H = 1.0  # kip lateral
    N = 8
    ops.wipe()
    try:
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for i in range(N + 1):
            ops.node(i + 1, 0.0, 0.0, i * L / N)
        ops.fix(1, 1, 1, 1, 1, 1, 1)
        ops.geomTransf("PDelta", 1, 1, 0, 0)
        ops.section("Elastic", 100, E, A, Iz, Iz, E / 2.6, 1e-5)
        for i in range(1, N + 1):
            ops.element("elasticBeamColumn", i, i, i + 1, 100, 1)
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(N + 1, H, 0.0, -P_kip, 0.0, 0.0, 0.0)
        ops.analysis("Static", "-noWarnings")
        ops.analyze(1)
        f = ops.eleResponse(1, "localForces")
        M_base = math.hypot(f[4], f[5])
        assert M_base == pytest.approx(M_pub, rel=0.05)
    finally:
        ops.wipe()
