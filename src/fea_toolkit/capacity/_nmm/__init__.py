"""Vendored slice/strip N-M-M engine (adapted from ``rc_section``).

The functions here — polygon perimeter slicing, exact strip area/centroid,
adaptive surface sampling, and the N-M-M integration — are adapted from the
independently-tested ``rc_section`` package (GPL-3.0-or-later).  The core
algorithms are preserved, with small fixes on top: ``nmm_curves`` and
``nmm_slice`` forward ``dev_tol``/``max_l`` to the surface sampler, and
``util``/``xyz_util`` return a consistent result shape.  The code modules
(:mod:`fea_toolkit.capacity.hk_concrete`, :mod:`fea_toolkit.capacity.eurocode2`)
supply the code-specific stress-strain and strain-limit functions.

Excluded from ``ruff`` (see ``pyproject.toml``) to keep the vendored code's
style intact.
"""

from . import geom
from . import section_analysis
from . import vec2d
from . import vec3d

__all__ = ["geom", "section_analysis", "vec2d", "vec3d"]
