"""Kim–LaFave–Song strength benchmark for the bidirectional ``Joint3D`` element.

Validates the Altoontash–Deierlein ``Joint3D`` element against the published
Kim–LaFave–Song (KLS) peak joint shear strength (``capacity/kim_lafave_song.py``).
The element's three rotational springs are seeded with the KLS peak
shear-equivalent moment (``τ_max · V_joint``); the test pushes an isolated 3D
interior-joint sub-assemblage in the two orthogonal lateral directions and
asserts each dominant spring reaches that peak — i.e. the element correctly
transmits the KLS strength, and the recovered peak shear stress equals the
formula's ``τ_max``.

Gated on ``_joint3d_binding_works()`` (the OpenSeesPy 3.8.0 ``element("Joint3D",
…)`` no-damage binding is broken on a stock wheel; a local rebuild with the
``== 12 → == 0`` fix constructs it).  On a stock wheel the two build tests
*xfail* so CI stays green.
"""

import openseespy.opensees as ops
import pytest

from fea_toolkit.benchmarks.kim_lafave_song_joint import (
    JOINT_VOLUME,
    build_joint,
    kls_peak_moment,
    pushover,
)
from fea_toolkit.capacity.kim_lafave_song import joint_shear_stress_pa


def _joint3d_binding_works() -> bool:
    """Return True if the wheel constructs the ``Joint3D`` no-damage form.

    Mirrors ``tests/test_joint3d_bidirectional.py`` — probed once at import so
    the build tests *xfail* on the broken stock wheel while passing on a
    rebuilt one, without a hard skip that would hide the upstream bug.
    """
    try:
        ops.wipe()
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for i, (x, y, z) in enumerate(
            [
                (-1.0, 0.0, 0.0),
                (1.0, 0.0, 0.0),
                (0.0, -1.0, 0.0),
                (0.0, 1.0, 0.0),
                (0.0, 0.0, -1.0),
                (0.0, 0.0, 1.0),
            ]
        ):
            ops.node(i + 1, x, y, z)
        for tag in (20, 21, 22):
            ops.uniaxialMaterial("Elastic", tag, 1.0e9)
        ops.element("Joint3D", 100, 1, 2, 3, 4, 5, 6, 1000, 20, 21, 22, 0)
        return True
    except Exception:
        return False
    finally:
        ops.wipe()


_JOINT3D_BINDING_REASON = (
    "OpenSeesPy element('Joint3D') no-damage form is broken (routes to the "
    "unimplemented -damage branch); fixed by a local rebuild, upstream "
    "OpenSees/OpenSees PR #1882 pending"
)

joint3d_build = pytest.mark.xfail(
    not _joint3d_binding_works(), reason=_JOINT3D_BINDING_REASON, strict=True
)


@pytest.fixture(autouse=True)
def _wipe():
    ops.wipe()
    yield
    ops.wipe()


@joint3d_build
def test_joint3d_reaches_kls_peak_in_x():
    m_peak = kls_peak_moment()
    build_joint(ops, m_peak)
    moments, _ = pushover(ops, direction=1)
    # push +X drives the x'z'-plane spring (index 1); it should plateau at m_peak.
    assert moments[1] == pytest.approx(m_peak, rel=0.02)


@joint3d_build
def test_joint3d_reaches_kls_peak_in_y():
    m_peak = kls_peak_moment()
    build_joint(ops, m_peak)
    moments, _ = pushover(ops, direction=2)
    # push +Y drives the y'z'-plane spring (index 0); it should plateau at m_peak.
    assert moments[0] == pytest.approx(m_peak, rel=0.02)


def test_peak_shear_stress_matches_kls_formula():
    """The recovered peak shear stress (m_peak / V_joint) equals the KLS τ_max."""
    tau = joint_shear_stress_pa(30.0e6, 0.15)
    m_peak = kls_peak_moment()
    recovered = m_peak / JOINT_VOLUME
    assert recovered == pytest.approx(tau, rel=1e-9)
