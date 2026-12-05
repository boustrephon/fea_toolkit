"""PyNite backend — map a frozen MeshModel onto a PyNiteFEA model.

Optional dependency: ``PyNiteFEA`` (import ``Pynite``), Python ≥ 3.11.  The
heavy import is inside :meth:`PyniteBuilder.build` so that importing this
subpackage never requires PyNite.  See ``docs/pynite_backend.md``.
"""

from .builder import (
    PyniteBuilder,
    from_pynite_point,
    from_pynite_vec6,
    to_pynite_point,
    to_pynite_vec6,
)
from .importer import import_femodel3d
from .runner import (
    applied_load_totals,
    run_modal_pynite,
    run_static_pynite,
    run_static_pynite_cases,
)
from .runtime import pynite_available, pynite_unsupported, resolve_backend

__all__ = [
    "PyniteBuilder",
    "applied_load_totals",
    "from_pynite_point",
    "from_pynite_vec6",
    "import_femodel3d",
    "pynite_available",
    "pynite_unsupported",
    "resolve_backend",
    "run_modal_pynite",
    "run_static_pynite",
    "run_static_pynite_cases",
    "to_pynite_point",
    "to_pynite_vec6",
]
