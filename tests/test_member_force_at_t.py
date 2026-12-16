"""Unit tests for the closed-form interior-force reconstruction (P19 Option A).

``member_force_at_t`` re-expands the I-end local force + span loads back into
the interior distribution.  These tests pin the sign convention with the
hand-checkable validation cases from ``docs/_pending_work.md`` P19.
"""

import pytest

from fea_toolkit.model.geometry_frames import member_force_at_t


def _load(a, b, wx_a=0.0, wy_a=0.0, wz_a=0.0, wx_b=None, wy_b=None, wz_b=None):
    """One trapezoidal span load in local intensities."""
    return {
        "a": a,
        "b": b,
        "wx_a": wx_a,
        "wy_a": wy_a,
        "wz_a": wz_a,
        "wx_b": wx_a if wx_b is None else wx_b,
        "wy_b": wy_a if wy_b is None else wy_b,
        "wz_b": wz_a if wz_b is None else wz_b,
    }


def test_simply_supported_uniform_load_midspan_moment():
    # L = 5, w = 10 downward (local -z): midspan Vz = 0, My = wL^2/8 = 31.25.
    L, w = 5.0, 10.0
    end_i = (0.0, 0.0, w * L / 2.0, 0.0, 0.0, 0.0)  # reaction Vz_i = +wL/2
    loads = [_load(0.0, 1.0, wz_a=-w)]
    _N, _Vy, Vz, _T, My, _Mz = member_force_at_t(end_i, loads, 0.5, L)
    assert Vz == pytest.approx(0.0)
    assert My == pytest.approx(w * L * L / 8.0)


def test_simply_supported_uniform_load_end_moments_vanish():
    # At the two supports the bending moment must be zero.
    L, w = 6.0, 8.0
    end_i = (0.0, 0.0, w * L / 2.0, 0.0, 0.0, 0.0)
    loads = [_load(0.0, 1.0, wz_a=-w)]
    assert member_force_at_t(end_i, loads, 0.0, L)[4] == pytest.approx(0.0)
    assert member_force_at_t(end_i, loads, 1.0, L)[4] == pytest.approx(0.0)


def test_cantilever_tip_load_is_a_linear_moment():
    # No span load: the moment is the linear transport My_i + x*Vz_i.
    P, L = 12.0, 4.0
    end_i = (0.0, 0.0, P, 0.0, -P * L, 0.0)  # fixed end: Vz = +P, My = -PL
    _N, _Vy, Vz, _T, My, _Mz = member_force_at_t(end_i, [], 0.5, L)
    assert Vz == pytest.approx(P)
    assert My == pytest.approx(-P * L + 0.5 * L * P)


def test_column_self_weight_is_a_linear_axial():
    # Axial load wx over the full span: N(t) = N_i + L*t*wx (linear).
    L, wx = 3.0, -5.0  # self-weight compresses (negative axial intensity)
    end_i = (20.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    loads = [_load(0.0, 1.0, wx_a=wx)]
    N, *_ = member_force_at_t(end_i, loads, 1.0, L)
    assert pytest.approx(20.0 + L * wx) == N


def test_span_loads_none_falls_back_to_empty():
    """``span_loads=None`` is treated as an unloaded member, not an error."""
    L, w = 5.0, 10.0
    end_i = (0.0, 0.0, w * L / 2.0, 0.0, 0.0, 0.0)
    assert member_force_at_t(end_i, None, 0.5, L) == member_force_at_t(end_i, [], 0.5, L)


def test_span_loads_accepts_a_multi_element_numpy_array():
    """A multi-element numpy array is materialised, never truth-tested (no ValueError)."""
    import numpy as np

    L, w = 5.0, 10.0
    end_i = (0.0, 0.0, w * L / 2.0, 0.0, 0.0, 0.0)
    load = _load(0.0, 1.0, wz_a=-w)
    from_list = member_force_at_t(end_i, [load, load], 0.5, L)
    from_array = member_force_at_t(end_i, np.array([load, load], dtype=object), 0.5, L)
    assert from_array == pytest.approx(from_list)


def test_span_loads_materialises_a_generator_once():
    """A generator of span loads is materialised, so both passes see the same loads."""
    L, w = 5.0, 10.0
    end_i = (0.0, 0.0, w * L / 2.0, 0.0, 0.0, 0.0)
    gen = (_load(0.0, 1.0, wz_a=-w) for _ in range(1))
    _N, _Vy, _Vz, _T, My, _Mz = member_force_at_t(end_i, gen, 0.5, L)
    assert My == pytest.approx(w * L * L / 8.0)


def test_point_loads_none_falls_back_to_empty():
    """``point_loads=None`` is treated as no point load, not an error."""
    P, L = 20.0, 4.0
    end_i = (0.0, 0.0, P / 2.0, 0.0, 0.0, 0.0)
    assert member_force_at_t(end_i, [], 0.75, L, None) == member_force_at_t(end_i, [], 0.75, L, [])


def test_point_loads_accepts_a_multi_element_numpy_array():
    """A multi-element numpy array of point loads is materialised, not truth-tested."""
    import numpy as np

    P, L = 20.0, 4.0
    end_i = (0.0, 0.0, P / 2.0, 0.0, 0.0, 0.0)
    point = {"a": 0.5, "px": 0.0, "py": 0.0, "pz": -P}
    from_list = member_force_at_t(end_i, [], 0.75, L, [point, point])
    from_array = member_force_at_t(end_i, [], 0.75, L, np.array([point, point], dtype=object))
    assert from_array == pytest.approx(from_list)


def test_partial_span_uniform_load_ignored_before_it_starts():
    # A load over [0.5, 1.0] contributes nothing at t = 0.25.
    L, w = 4.0, 7.0
    end_i = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    loads = [_load(0.5, 1.0, wz_a=-w)]
    assert member_force_at_t(end_i, loads, 0.25, L) == pytest.approx((0.0, 0.0, 0.0, 0.0, 0.0, 0.0))


def test_uniform_load_recovers_its_resultant():
    # Uniform load wy over [a, b]: the shear step at the far end equals the load
    # resultant w*(b-a)*L.
    L, w, a, b = 5.0, 6.0, 0.2, 0.8
    end_i = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    loads = [_load(a, b, wy_a=w)]
    _N, Vy, _Vz, _T, _My, _Mz = member_force_at_t(end_i, loads, 1.0, L)
    assert Vy == pytest.approx(w * (b - a) * L)


def test_point_load_creates_a_shear_step_and_moment_kink():
    # Simply-supported beam under a central downward point load P: the moment is
    # P·L/4 at midspan (sagging +ve) and the shear jumps +P/2 → −P/2 across it.
    P, L = 20.0, 4.0
    end_i = (0.0, 0.0, P / 2.0, 0.0, 0.0, 0.0)  # Vz_i = +P/2
    point = {"a": 0.5, "px": 0.0, "py": 0.0, "pz": -P}

    # At the load (t = 0.5): no step yet, so Vz = +P/2 and My = P·L/4.
    _N, _Vy, Vz, _T, My, _Mz = member_force_at_t(end_i, [], 0.5, L, [point])
    assert Vz == pytest.approx(P / 2.0)
    assert My == pytest.approx(P * L / 4.0)

    # Just right of the load (t = 0.75): shear flips to −P/2, moment = P·L/8.
    _N, _Vy, Vz2, _T, My2, _Mz = member_force_at_t(end_i, [], 0.75, L, [point])
    assert Vz2 == pytest.approx(-P / 2.0)
    assert My2 == pytest.approx(P * L / 8.0)


def test_point_axial_load_leaves_bow_moment_continuous():
    """A concentrated axial force without a couple keeps the P-δ moment continuous.

    The compressive axial force acting through the bow adds ``N·v``; a point
    axial load ``px`` makes ``N`` step, so ``N·v`` would step by ``px·v(x_p)``.
    ``member_force_at_t`` accounts for the load's displaced lever arm by
    subtracting ``px·v(x_p)``, which cancels that jump — a concentrated axial
    force with no concentrated couple must leave the bending moment continuous
    across its application point.
    """
    import math

    P, px, a, L, A = 100.0, -50.0, 0.5, 4.0, 0.01

    def bow(t):
        tt = min(max(float(t), 0.0), 1.0)
        v = A * math.sin(math.pi * tt)
        dv = A * math.pi / L * math.cos(math.pi * tt)
        return (v, 0.0, dv, 0.0)

    end_i = (P, 0.0, 0.0, 0.0, 0.0, 0.0)
    point = {"a": a, "px": px, "py": 0.0, "pz": 0.0}

    eps = 1e-6
    _, _, _, _, _, mz_before = member_force_at_t(
        end_i, [], a - eps, L, [point], displaced_shape=bow
    )
    _, _, _, _, _, mz_after = member_force_at_t(end_i, [], a + eps, L, [point], displaced_shape=bow)
    # Continuous across the load: the jump in N·v is cancelled by the lever arm.
    assert mz_before == pytest.approx(mz_after, rel=1e-6)
    # Sanity — both equal the compressive force through the midspan bow.
    assert mz_before == pytest.approx(P * bow(a)[0], rel=1e-6)


def test_nodalised_load_subtracts_the_consistent_load_vector():
    """A nodalised end force includes the consistent pair; subtracting it recovers wL²/8.

    For a simply-supported beam under a downward local-y load ``w``, the true
    I-end force is ``Vy = +wL/2``, ``Mz = 0``, and the consistent load vector is
    ``(Vy, Mz) = (-wL/2, -wL²/12)`` — so the solved (nodalised) end force is
    ``(0, 0, 0, 0, 0, -wL²/12)``.  With the ``fe_*`` correction on the record,
    ``member_force_at_t`` subtracts the consistent pair and recovers ``wL²/8``.
    """
    L, w = 5.0, 10.0
    end_i = (0.0, 0.0, 0.0, 0.0, 0.0, -w * L * L / 12.0)  # nodalised end force
    load = _load(0.0, 1.0, wy_a=-w)
    load.update({"fe_fy": -w * L / 2.0, "fe_mz": -w * L * L / 12.0})
    _N, _Vy, _Vz, _T, _My, Mz = member_force_at_t(end_i, [load], 0.5, L)
    assert abs(Mz) == pytest.approx(w * L * L / 8.0)
    # Without the fe correction the same end force yields a different (wrong)
    # magnitude — the correction is what recovers the true mid-span moment.
    uncorrected = member_force_at_t(end_i, [_load(0.0, 1.0, wy_a=-w)], 0.5, L)[5]
    assert uncorrected != pytest.approx(w * L * L / 8.0)


def test_nodalised_point_load_subtracts_the_consistent_load_vector():
    """A nodalised point force includes the consistent pair; subtracting it recovers PL/4.

    For a simply-supported beam under a downward mid-span point load ``P`` (local
    y), the true I-end force is ``Vy = +P/2``, ``Mz = 0``, and the consistent load
    vector is ``(Vy, Mz) = (-P/2, -PL/8)`` — so the solved (nodalised) end force is
    ``(0, 0, 0, 0, 0, -PL/8)``.  With the ``fe_*`` correction on the record,
    ``member_force_at_t`` subtracts the consistent pair and recovers ``PL/4``.
    """
    L, P = 5.0, 10.0
    end_i = (0.0, 0.0, 0.0, 0.0, 0.0, -P * L / 8.0)  # nodalised end force
    point = {"a": 0.5, "px": 0.0, "py": -P, "pz": 0.0}
    point.update({"fe_fy": -P / 2.0, "fe_mz": -P * L / 8.0})
    _N, _Vy, _Vz, _T, _My, Mz = member_force_at_t(end_i, [], 0.5, L, [point])
    assert abs(Mz) == pytest.approx(P * L / 4.0)
    # Without the fe correction the same end force yields a different (wrong)
    # magnitude.
    uncorrected = member_force_at_t(
        end_i, [], 0.5, L, [{"a": 0.5, "px": 0.0, "py": -P, "pz": 0.0}]
    )[5]
    assert uncorrected != pytest.approx(P * L / 4.0)


def test_point_moment_creates_a_moment_step_with_no_shear_change():
    """A point moment jumps the bending moment at ``a`` without changing the shear.

    For a simply-supported beam under a mid-span moment ``M`` about local z, the
    true I-end force is ``Vy = +M/L``, ``Mz = 0``, and the consistent load vector
    is ``(Vy, Mz) = (-1.5M/L, -0.25M)`` — so the solved (nodalised) end force is
    ``(Vy, Mz) = (-0.5M/L, -0.25M)``.  With the ``fe_*`` correction and the
    ``mz`` moment step, ``member_force_at_t`` recovers ``Mz = -x·M/L`` left of the
    moment and ``Mz = -x·M/L + M`` right of it, while the reaction shear ``M/L``
    is unchanged across the step.
    """
    L, M = 5.0, 10.0
    end_i = (0.0, -0.5 * M / L, 0.0, 0.0, 0.0, -0.25 * M)
    record = {
        "a": 0.5,
        "px": 0.0,
        "py": 0.0,
        "pz": 0.0,
        "mx": 0.0,
        "my": 0.0,
        "mz": M,
        "fe_fy": -1.5 * M / L,
        "fe_mz": -0.25 * M,
    }
    _, vy_left, _, _, _, mz_left = member_force_at_t(end_i, [], 0.25, L, [record])
    _, vy_right, _, _, _, mz_right = member_force_at_t(end_i, [], 0.75, L, [record])
    assert mz_left == pytest.approx(-0.25 * M)
    assert mz_right == pytest.approx(0.25 * M)
    # A pure moment adds no shear step: the reaction shear is constant across it.
    assert vy_left == pytest.approx(M / L)
    assert vy_right == pytest.approx(M / L)
