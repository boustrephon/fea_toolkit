"""Curated OpenSees builder configuration keys for the GUI's config editor.

The ``run_static`` verb's ``config`` parameter is a flat dict of ``AnalysisBuilder``
options.  A free-form literal is the honest representation, but it hides every
option the dict accepts.  This module names the keys a GUI user is most likely to
set, each with its type, its default and a one-line explanation, so the parameter
form can render a structured editor.

**Curated, not exhaustive.**  The builder accepts more keys than are listed here
(see ``AnalysisBuilder._set_defaults`` and ``PUSHOVER_SOLVER_DEFAULTS``); a key
absent from this manifest is simply edited as a free-form literal in the recipe's
JSON.  The ``default`` shown for each key is the builder's documented default and
is used only to seed the editor and to decide which keys a user *changed* — a key
left untouched is omitted, so the builder applies its own default.

This module is Qt-free and imports no OpenSees, so a form can be rendered before a
model is open.
"""

from .steps import ParamSpec

__all__ = ["BUILDER_CONFIG_KEYS"]

BUILDER_CONFIG_KEYS: dict[str, ParamSpec] = {
    "element_type": ParamSpec(
        "elasticBeamColumn",
        str,
        choices=(
            "elasticBeamColumn",
            "forceBeamColumn",
            "dispBeamColumn",
            "ElasticTimoshenkoBeam",
            "dispBeamColumnNL",
            "forceBeamColumnCBDI",
            "mixedBeamColumn",
        ),
        help=(
            "Frame element formulation.  The in-basic-system geometrically-"
            "nonlinear elements (ElasticTimoshenkoBeam, dispBeamColumnNL, "
            "forceBeamColumnCBDI, mixedBeamColumn) carry P-δ per member; pair "
            "them with geom_transf_type='PDelta' for full P-Δ-δ."
        ),
    ),
    "fiber_element_type": ParamSpec(
        "dispBeamColumn",
        str,
        choices=(
            "dispBeamColumn",
            "forceBeamColumn",
            "nonlinearBeamColumn",
            "dispBeamColumnNL",
            "forceBeamColumnCBDI",
            "mixedBeamColumn",
        ),
        help="Frame element used for the fiber (nonlinear) rebuild.",
    ),
    "geom_transf_type": ParamSpec(
        "Linear",
        str,
        choices=("Linear", "PDelta", "Corotational"),
        help="Geometric transformation applied to the frame members.",
    ),
    "num_int_pts": ParamSpec(3, int, help="Integration points along each frame member."),
    "beam_integration": ParamSpec(
        "Lobatto",
        str,
        choices=("Lobatto", "Legendre", "NewtonCotes", "HingeRadau"),
        help="Beam integration scheme.",
    ),
    "verbose": ParamSpec(False, bool, help="Print the solver's output to the console."),
    "use_elastic_sections": ParamSpec(
        True, bool, help="Use elastic section objects (off builds fiber sections)."
    ),
    "create_fiber_sections": ParamSpec(
        False, bool, help="Build fiber sections for nonlinear elements."
    ),
    "apply_releases": ParamSpec(True, bool, help="Honour SAP2000 member end releases."),
    "apply_rigid_bodies": ParamSpec(
        True, bool, help="Apply SAP2000 BODY constraints as rigid links."
    ),
    "link_method": ParamSpec(
        "mpc",
        str,
        choices=("mpc", "element"),
        help=(
            "Model a fully-rigid link as a real rigidLink('beam') MPC ('mpc', "
            "default — no stiffness, so no ill-conditioning) or as a very stiff "
            "elastic beam ('element')."
        ),
    ),
    "fix_shell_only_base": ParamSpec(
        False,
        bool,
        help="Upgrade shell-only base nodes to full fixity during the build (model untouched).",
    ),
    "fix_shell_drilling": ParamSpec(
        False,
        bool,
        help=(
            "Constrain the drilling rotation (R3) of every shell-only node "
            "(an area node with no frame) during the build, so the shell "
            "stiffness matrix is not singular."
        ),
    ),
    "simplify_distributed_loads": ParamSpec(
        False, bool, help="Decompose non-uniform member loads into uniform segments."
    ),
    "constraint_method": ParamSpec("spring", str, help="Constraint handling method."),
    "auto_edge_constraints": ParamSpec(
        False,
        bool,
        help=(
            "Detect coarse-fine shell mesh tears and tie them with edge "
            "constraints (springs or equationConstraint MPCs, per "
            "constraint_method) during build_domain."
        ),
    ),
    "solver_algorithm": ParamSpec(
        "auto",
        str,
        choices=("auto", "Linear", "Newton", "KrylovNewton", "ModifiedNewton", "NewtonLineSearch"),
        help=(
            "Solution algorithm. 'auto' (default) resolves to a direct "
            "'Linear' solve for provably-linear models and Newton otherwise."
        ),
    ),
    "solver_test_type": ParamSpec(
        "NormDispIncr",
        str,
        choices=(
            "NormDispIncr",
            "NormUnbalance",
            "EnergyIncr",
            "RelativeNormDispIncr",
            "RelativeEnergyIncr",
            "RelativeTotalNormDispIncr",
            "FixedNumIter",
        ),
        help="Convergence test used to decide when a step has converged.",
    ),
    "solver_test_tol": ParamSpec(
        1e-6,
        float,
        help="Convergence tolerance for the solution test — the solver's accuracy (smaller is tighter).",
    ),
    "solver_test_max_iter": ParamSpec(10, int, help="Maximum iterations per step."),
    "solver_constraints": ParamSpec(
        "Transformation",
        str,
        choices=("Transformation", "Penalty", "Lagrange", "Plain"),
        help="How multi-point constraints are enforced.",
    ),
    "solver_system": ParamSpec(
        "BandGen",
        str,
        choices=(
            "BandGen",
            "UmfPack",
            "SparseSYM",
            "FullGeneral",
            "BandSPD",
            "ProfileSPD",
            "Mumps",
        ),
        help="Linear equation solver.",
    ),
    "gravity_num_substeps": ParamSpec(1, int, help="Number of substeps gravity is ramped over."),
}
