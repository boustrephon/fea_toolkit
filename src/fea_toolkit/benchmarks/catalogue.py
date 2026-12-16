"""Structured catalogue of the implemented benchmarks (the GUI library panel).

A thin, OpenSees-free index over ``docs/benchmark_register.md`` §3.  The
register stays the authoritative, hand-authored documentation; this module is
the machine-readable copy the GUI reads, plus the code fact (``id``) that a
Markdown table cannot hold.  A sync test (``tests/test_benchmark_catalogue.py``)
parses the register §3 and fails CI when the shared facts — title, type, tier,
status, doc, test — disagree with this catalogue (the project's §7.4
"one owner per fact" rule).

A benchmark that exposes a GUI-openable builder carries its ``builder`` name
and the fixed ``build_model`` defaults in ``builder_params``; the
``benchmark_recipe`` helper turns that into the recipe a caller presets when a
user opens the benchmark.  Only some benchmarks expose a builder today — the
rest are validated in their test scripts and carry no builder.

An example's identity is a **(reference, approach) pair** — the specific
reference *within* a paper (paper + specimen) and the modelling approach it
exercises.  A paper (and its specimens) may recur across examples with
different approaches, and an approach may recur with different references, but
the pair is unique (see :attr:`BenchmarkEntry.reference` and
:attr:`BenchmarkEntry.approach`).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Optional

__all__ = [
    "BENCHMARK_ENTRIES",
    "STATUS_BADGES",
    "BenchmarkEntry",
    "benchmark_for_builder",
    "benchmark_recipe",
    "builder_recipe",
    "get_benchmark",
]

#: Validation-status vocabulary -> display badge (the project's §4.7 notation).
#: ``validated`` matches its closed-form/paper reference within the tier band
#: (for a tier ``—`` synthetic exercise it means *implemented and tested* — the
#: feature pages are the basis, not a paper); ``partial`` runs but its reference
#: comparison is not fully closed; ``in_progress`` is actively under
#: investigation with a known gap.  The authoritative detail lives in each
#: benchmark's own doc, not here.
STATUS_BADGES = {
    "validated": "✅",
    "partial": "⚠️",
    "in_progress": "🚧",
}


@dataclass(frozen=True)
class BenchmarkEntry:
    """One implemented benchmark, mirroring a ``benchmark_register.md`` §3 row.

    ``title`` is the exact ``Benchmark`` cell text — it is the sync key against
    the register.  ``tier`` is ``"T1"``–``"T4"`` or ``"—"`` for a synthetic
    exercise.  ``doc`` / ``test`` carry the filenames exactly as the register
    links them (``doc`` includes ``.md``, ``test`` includes ``.py``).
    """

    id: str
    title: str
    structural_type: str
    load_type: str
    tier: str
    status: str
    doc: tuple[str, ...]
    test: tuple[str, ...]
    # ── Example identity — the (reference, approach) pair ──
    #: The specific reference *within* the paper the example is validated
    #: against (paper + specimen — e.g. ``"Park–Ruitong (1988) Unit 1"``).
    #: Together with :attr:`approach` it forms the example's identity: an
    #: example is one ``(reference, approach)`` pair.  A reference may recur
    #: across entries (with a different approach) and an approach may recur
    #: across entries (with a different reference), but the pair is unique.
    reference: Optional[str] = None
    #: The modelling approach the example exercises — the joint tier/element
    #: (``"native beamColumnJoint"`` / ``"Joint3D"`` / ``"13-spring
    #: composition"`` / ``"rigid panel zone"`` / ``"shear-panel spring"``).
    approach: Optional[str] = None
    #: The GUI-openable builder (``"sac"`` / ``"generic_frame"``), or ``None``
    #: when the benchmark is validated only in its test (no interactive builder).
    builder: Optional[str] = None
    #: Fixed ``build_model`` defaults for the builder; the user-choice parameters
    #: (``building`` / ``code`` / ``region`` / ``stories`` / ``design``) take
    #: their ``build_model`` defaults and are edited in the step dialog.
    builder_params: dict[str, Any] = field(default_factory=dict, hash=False)
    #: Fixed ``mesh`` step defaults baked into the recipe for this builder — e.g.
    #: the ``joint_shear_panel`` envelope a Level 2/3 joint tier consumes.
    builder_mesh_params: dict[str, Any] = field(default_factory=dict, hash=False)
    #: Extra steps appended after ``mesh`` — ``(verb, params)`` each — authored
    #: ``enabled=False``: opening the benchmark runs only ``build_model`` (a
    #: "pre-filled" recipe), leaving the mesh and analysis for the user to edit
    #: and run.
    analysis_steps: tuple[tuple[str, dict[str, Any]], ...] = ()


BENCHMARK_ENTRIES: tuple[BenchmarkEntry, ...] = (
    BenchmarkEntry(
        id="euler_cantilever",
        title="Euler cantilever `PL³/(3EI)`",
        structural_type="vertical cantilever",
        load_type="static",
        tier="T1",
        status="validated",
        doc=("cantilever_benchmark.md",),
        test=("test_benchmark_cantilever.py",),
    ),
    BenchmarkEntry(
        id="scott_fenves_hingeradau",
        title="Scott & Fenves (2006) `forceBeamColumn` + `HingeRadau`",
        structural_type="vertical cantilever",
        load_type="static",
        tier="T1",
        status="partial",
        doc=("scott_fenves_benchmark.md",),
        test=("test_benchmark_scott_fenves.py",),
    ),
    BenchmarkEntry(
        id="peer2015_01_column",
        title="PEER 2015/01 RC column (blind-prediction contest)",
        structural_type="vertical cantilever",
        load_type="modal/NLTHA",
        tier="T3",
        status="in_progress",
        doc=("peer2015_01_column_benchmark.md",),
        test=("test_benchmark_peer2015_01_column.py",),
    ),
    BenchmarkEntry(
        id="designsafe_rc_frame",
        title="DesignSafe RC frame (Bhat & Singh 2024, G+4 bare)",
        structural_type="RC moment frame",
        load_type="modal/NLTHA",
        tier="T4",
        status="in_progress",
        doc=("designsafe_rc_frame_benchmark.md",),
        test=("test_benchmark_designsafe_rc_frame.py",),
    ),
    BenchmarkEntry(
        id="przemieniecki_paz_shear_building",
        title="Przemieniecki/Paz shear building + CQC",
        structural_type="shear building",
        load_type="modal/RS",
        tier="T1",
        status="validated",
        doc=("shear_building_benchmark.md",),
        test=("test_benchmark_shear_building.py",),
    ),
    BenchmarkEntry(
        id="sac_modal",
        title="SAC 3/9/20-story frame — modal",
        structural_type="steel moment frame",
        load_type="modal",
        tier="T2",
        status="validated",
        doc=("sac_benchmark.md",),
        test=("test_benchmark_sac3.py", "test_benchmark_sac920.py"),
        builder="sac",
        builder_params={"nonlinear": False},
    ),
    BenchmarkEntry(
        id="sac_nltha",
        title="SAC 3/9/20-story frame — NLTHA",
        structural_type="steel moment frame",
        load_type="NLTHA",
        tier="T4",
        status="validated",
        doc=("sac_nonlinear_benchmark.md",),
        test=("test_benchmark_sac3_nltha.py", "test_benchmark_sac920.py"),
        builder="sac",
    ),
    BenchmarkEntry(
        id="sac_imk_collapse_ida",
        title="SAC 3-story frame — IMK collapse (IDA)",
        structural_type="steel moment frame",
        load_type="IDA",
        tier="T4",
        status="partial",
        doc=("sac_imk_collapse_benchmark.md",),
        test=("test_benchmark_sac_ida.py",),
        builder="sac",
        builder_params={"building": 3, "backbone": "imk"},
    ),
    BenchmarkEntry(
        id="ik2005_generic_frame",
        title="IK-2005 generic-frame collapse (IDA)",
        structural_type="steel moment frame",
        load_type="IDA",
        tier="T4",
        status="partial",
        doc=("ik2005_generic_frame_benchmark.md",),
        test=("test_generic_frame*.py",),
        builder="generic_frame",
    ),
    BenchmarkEntry(
        id="vecchio_emara_frame",
        title="Vecchio & Emara (1992) frame",
        structural_type="RC moment frame",
        load_type="pushover",
        tier="T3",
        status="validated",
        doc=("vecchio_emara_benchmark.md",),
        test=("test_rc_benchmark.py",),
    ),
    BenchmarkEntry(
        id="duong_shear_critical_frame",
        title="Duong et al. (2007) shear-critical frame",
        structural_type="RC moment frame",
        load_type="pushover",
        tier="T3",
        status="validated",
        doc=("duong_benchmark.md",),
        test=("test_duong_benchmark.py",),
    ),
    BenchmarkEntry(
        id="lowes_altoontash_joint",
        title="Lowes–Altoontash beam-column joint (PR1)",
        structural_type="beam-column joint",
        load_type="pushover/cyclic",
        tier="T3",
        status="validated",
        doc=("lowes_altoontash_benchmark.md",),
        test=("test_lowes_altoontash_joint.py", "test_lowes_altoontash_cruciform.py"),
        builder="lowes_altoontash",
        reference="Park–Ruitong (1988) Unit 1",
        approach="native beamColumnJoint",
        # The PR1 MCFT shear-panel envelope (SI Pa + distortion) the Level 3
        # tier consumes — the MPa source is lowes_altoontash.PR1_SHEAR_PANEL_STRESS
        # / PR1_SHEAR_PANEL_DISTORTION.
        builder_mesh_params={
            "joint_shear_panel": {
                "stress": [2.1932e6, 4.0872e6, 4.4862e6, 4.4862e3],
                "distortion": [0.0002, 0.004465, 0.0131, 0.0269],
            },
            # The classic force-based ``nonlinearBeamColumn`` element needs the
            # benchmark's per-member point counts (5 on the columns, 3 on the
            # single beams — 5 stalls the beams' state determination), matching
            # the hand-built PR1 model's hand-specification.
            "frame_overrides": {
                "c1": {"num_int_pts": 5},
                "c2": {"num_int_pts": 5},
                "b1": {"num_int_pts": 3},
                "b2": {"num_int_pts": 3},
            },
        },
        analysis_steps=(
            (
                "cyclic_push",
                {
                    "control_node_id": "3",
                    "material_type": "rc",
                    # Match the validated hand-built benchmark's member / solver
                    # choices.  The fibre rebuild reads ``fiber_element_type``
                    # (default ``dispBeamColumn`` — displacement-based, which
                    # over-predicts the peak), NOT ``element_type``.  The classic
                    # force-based ``nonlinearBeamColumn`` needs the benchmark's
                    # per-member point counts (the mesh step's ``frame_overrides``
                    # set 5 on the columns, 3 on the beams).  ``Linear`` +
                    # ``NormDispIncr 1e-5/200`` replace the PDelta + 1e-4/20
                    # defaults that stall the native beamColumnJoint's state
                    # determination at the 60 mm reversal (~39.6 mm).  (The peak
                    # still over-predicts ~85 kN vs the validated 72.3 kN — the
                    # residual is the SP+Path+LoadControl cyclic driver vs the
                    # benchmark's DisplacementControl + step-halving.)
                    "config": {
                        "fiber_element_type": "nonlinearBeamColumn",
                        "num_int_pts": 3,
                        "geom_transf_type": "Linear",
                        "solver_test_tol": 1e-5,
                        "solver_test_max_iter": 200,
                    },
                    # The benchmark's reversed-cyclic protocol (Lowes–Altoontash
                    # PR1: peaks 10/30/60 mm, push–reverse–reload) at the paper's
                    # 0.1 mm ``dstep`` — the native beamColumnJoint fails its
                    # internal state determination at coarser steps under load
                    # reversal; the cyclic runner refines the curve on
                    # non-convergence.
                    "curve": [
                        [10, 100],
                        [-10, 200],
                        [10, 200],
                        [30, 200],
                        [-30, 600],
                        [30, 600],
                        [60, 300],
                        [-60, 1200],
                        [60, 1200],
                    ],
                },
            ),
        ),
    ),
    BenchmarkEntry(
        id="kim_lafave_song_joint",
        title="Kim–LaFave–Song joint shear strength (Joint3D)",
        structural_type="beam-column joint",
        load_type="pushover/cyclic",
        tier="T3",
        status="partial",
        doc=("kim_lafave_song_benchmark.md",),
        test=("test_kim_lafave_song_joint.py",),
        builder="kim_lafave_song_joint",
        reference="Kim–LaFave–Song (2009) default specimen",
        approach="Joint3D",
        analysis_steps=(
            (
                "cyclic_push",
                {
                    "control_node_id": "ctop",
                    "material_type": "rc",
                    "curve": [[0.01, 4], [-0.01, 8]],
                },
            ),
        ),
    ),
    BenchmarkEntry(
        id="melo_joint",
        title="Melo full-scale RC joint (C-noSLT, Joint3D)",
        structural_type="beam-column joint",
        load_type="pushover",
        tier="T3",
        status="partial",
        doc=("melo_joint_benchmark.md",),
        test=("test_melo_joint.py",),
        builder="melo_joint",
        reference="Melo et al. (2021) C-noSLT",
        approach="Joint3D",
        analysis_steps=(
            (
                "cyclic_push",
                {
                    "control_node_id": "ctop",
                    "material_type": "rc",
                    "curve": [[0.01, 4], [-0.01, 8]],
                },
            ),
        ),
    ),
    BenchmarkEntry(
        id="melo_slab_joint",
        title="Melo full-scale RC joint + slab (C1/C-EC8, Joint3D)",
        structural_type="beam-column joint",
        load_type="pushover",
        tier="T3",
        status="partial",
        doc=("melo_slab_joint_benchmark.md",),
        test=("test_melo_slab_joint.py",),
        builder="melo_slab_joint",
        reference="Melo et al. (2021) C1 & C-EC8",
        approach="Joint3D",
        analysis_steps=(
            (
                "cyclic_push",
                {
                    "control_node_id": "ctop",
                    "material_type": "rc",
                    "curve": [[0.01, 4], [-0.01, 8]],
                },
            ),
        ),
    ),
    BenchmarkEntry(
        id="rc_wall_pushover",
        title="RC wall pushover (LayeredShell + MVLEM)",
        structural_type="shear wall",
        load_type="pushover",
        tier="—",
        status="validated",
        doc=("mvlem_wall_analysis.md", "shell_support.md"),
        test=("test_wall_pushover.py",),
    ),
    BenchmarkEntry(
        id="e_defense_lrb",
        title="E-Defense 5-storey base-isolated frame (LRB-CLB)",
        structural_type="base-isolated steel moment frame",
        load_type="modal/NLTHA",
        tier="T4",
        status="partial",
        doc=("e_defense_lrb_benchmark.md",),
        test=("test_e_defense_lrb.py",),
        builder="e_defense_lrb",
    ),
    BenchmarkEntry(
        id="e_defense_tpb",
        title="E-Defense 5-storey base-isolated frame (TPB)",
        structural_type="base-isolated steel moment frame",
        load_type="modal/NLTHA",
        tier="T4",
        status="partial",
        doc=("e_defense_tpb_benchmark.md",),
        test=("test_e_defense_tpb.py",),
        builder="e_defense_tpb",
    ),
)

_BY_ID: dict[str, BenchmarkEntry] = {entry.id: entry for entry in BENCHMARK_ENTRIES}


def get_benchmark(benchmark_id: str) -> BenchmarkEntry:
    """Return the catalogue entry for *benchmark_id* (``KeyError`` if unknown)."""
    return _BY_ID[benchmark_id]


def benchmark_for_builder(builder: str) -> Optional[BenchmarkEntry]:
    """The unique catalogue entry built by *builder*, or ``None``.

    Several benchmarks can share one builder (``"sac"`` builds three frames), in
    which case ``None`` is returned so a caller that needs a single entry falls
    back to the raw builder recipe rather than guessing which benchmark was meant.
    """
    matches = [entry for entry in BENCHMARK_ENTRIES if entry.builder == builder]
    return matches[0] if len(matches) == 1 else None


def builder_recipe(
    builder: str,
    params: Optional[dict] = None,
    *,
    mesh_params: Optional[dict] = None,
    name: Optional[str] = None,
    analysis_steps: tuple[tuple[str, dict[str, Any]], ...] = (),
) -> Any:
    """Return a ``Recipe`` that builds *builder*, then meshes and analyses it.

    The first step is a ``build_model`` step preset with *builder* and any fixed
    *params* (the user-choice parameters take their ``build_model`` defaults and
    are edited in the step dialog); the second prepares the topology, carrying
    any fixed *mesh_params* (e.g. the ``joint_shear_panel`` envelope); then each
    *analysis_steps* ``(verb, params)`` is appended.  This is the one spelling of
    "build an example model": the GUI library panel and the
    ``File ▸ Open example…`` shortcut both preset through it, and
    :func:`benchmark_recipe` delegates to it (anti-pattern 17).

    When *analysis_steps* is non-empty the recipe is authored **pre-filled**:
    only ``build_model`` is enabled, so opening it shows the built model with the
    mesh and analysis ready for the user to edit and run.  With no analysis steps
    the mesh is enabled as before (open = build + mesh).

    Args:
        builder: A ``build_model`` builder name (``"fema355c"``, ``"sac"`` or
            ``"generic_frame"``).
        params: Fixed ``build_model`` defaults to bake into the step.
        mesh_params: Fixed ``mesh`` defaults to bake into the mesh step.
        name: Recipe name; defaults to *builder*.
        analysis_steps: Extra ``(verb, params)`` steps appended after ``mesh``,
            each authored disabled.

    Returns:
        A ``Recipe`` whose steps are ``build_model`` then ``mesh`` (then any
        analysis steps).
    """
    from ..workflow import Recipe, Step

    step_params = dict(params or {})
    step_params["builder"] = builder
    steps = [Step("build_model", params=step_params)]
    mesh_enabled = not analysis_steps
    if mesh_params:
        steps.append(Step("mesh", params=copy.deepcopy(mesh_params), enabled=mesh_enabled))
    else:
        steps.append(Step("mesh", enabled=mesh_enabled))
    for verb, analysis_params in analysis_steps:
        steps.append(Step(verb, params=copy.deepcopy(dict(analysis_params)), enabled=False))
    return Recipe(
        name=name or builder,
        steps=steps,
    )


def benchmark_recipe(benchmark_id: str) -> Any:
    """Return a ``Recipe`` that builds and meshes the benchmark *benchmark_id*.

    Resolves the catalogue entry and delegates to :func:`builder_recipe` with
    the entry's ``builder`` and fixed ``builder_params`` (the user-choice
    parameters — ``building`` / ``code`` / ``region`` / ``stories`` / ``design``
    — take their ``build_model`` defaults and are edited in the step dialog).

    Args:
        benchmark_id: A catalogue :attr:`BenchmarkEntry.id`.

    Returns:
        A ``Recipe`` whose steps are ``build_model`` then ``mesh``.

    Raises:
        KeyError: If *benchmark_id* is unknown.
        ValueError: If the benchmark has no GUI-openable builder.
    """
    entry = get_benchmark(benchmark_id)
    if entry.builder is None:
        raise ValueError(
            f"benchmark {benchmark_id!r} has no GUI-openable builder — it is "
            f"validated in {', '.join(entry.test)}, not built interactively"
        )
    return builder_recipe(
        entry.builder,
        entry.builder_params,
        mesh_params=entry.builder_mesh_params,
        name=entry.id,
        analysis_steps=entry.analysis_steps,
    )
