"""Regression tests for the PyVista render backend force-flag path.

Covers :meth:`fea_toolkit.plotting.renderers.pyvista.PyVistaRenderer.render_force_flags`
and the user-facing :meth:`~fea_toolkit.plotting.ModelViewer.overlay_forces`
route.  The renderer previously raised ``ModuleNotFoundError`` (wrong
relative import), ``TypeError`` (wrong argument list — no flag normal was
computed), and ``ValueError`` (the ``compute_flag_parts`` generator was
unpacked as if it returned a fixed ``(verts, tris, colors)`` 3-tuple).
"""

import numpy as np
import openseespy.opensees as ops
import pytest

#: Every test here drives the PyVista render backend.
pytestmark = pytest.mark.needs_pyvista


def _frame(elem_id="1", start=(0.0, 0.0, 0.0), end=(0.0, 0.0, 3.0)):
    """Build a minimal :class:`FrameGeom` for renderer tests."""
    from fea_toolkit.plotting.renderers.base import FrameGeom

    return FrameGeom(
        elem_id=elem_id,
        section="UB300",
        node_i="1",
        node_j="2",
        start=np.array(start, dtype=float),
        end=np.array(end, dtype=float),
    )


class TestRenderForceFlags:
    """``PyVistaRenderer.render_force_flags`` builds and clears geometry."""

    def test_render_force_flags_builds_actor(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            # Double-curvature moment -> a single trapezoid flag polygon.
            renderer.render_force_flags(
                [_frame()], {"1": (10.0, -4.0)}, quantity="Mz", scale_factor=0.1
            )
            assert len(renderer._actors) == 1
        finally:
            renderer.clear()
            renderer.plotter.close()
        assert renderer._actors == []

    def test_render_force_flags_multiple_quantities(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        frames = [
            _frame("1", end=(0.0, 0.0, 3.0)),
            _frame("2", start=(3.0, 0.0, 0.0), end=(3.0, 0.0, 3.0)),
        ]
        forces = {"1": (5.0, 5.0), "2": (0.0, -8.0)}
        renderer = PyVistaRenderer(off_screen=True)
        try:
            for quantity in ("Mz", "Fy", "My"):
                renderer.render_force_flags(frames, forces, quantity=quantity, scale_factor=0.2)
            # Three overlay calls -> three merged-mesh actors.
            assert len(renderer._actors) == 3
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_render_force_flags_empty_is_noop(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        renderer.render_force_flags([], {}, quantity="Mz")
        renderer.render_force_flags([], {"1": (1.0, 2.0)})
        # No geometry requested -> no plotter is even created.
        assert renderer._actors == []
        assert renderer._plotter is None

    def test_render_force_flags_zero_force_is_noop(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_force_flags([_frame()], {"1": (0.0, 0.0)}, scale_factor=0.1)
            # Zero end forces -> compute_flag_parts yields nothing -> no actor.
            assert renderer._actors == []
        finally:
            renderer.clear()
            if renderer._plotter is not None:
                renderer.plotter.close()


class TestRenderShellScalarField:
    """``PyVistaRenderer.render_shell_scalar_field`` colours each shell face."""

    def test_it_builds_one_overlay_actor(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shell_scalar_field([_shell()], {"1": 3.0})
            assert len(renderer._actors) == 1
            assert len(renderer.actors("shell_forces")) == 1
        finally:
            renderer.clear()
            renderer.plotter.close()
        assert renderer._actors == []

    def test_a_shell_without_a_value_is_grey(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shell_scalar_field([_shell("1"), _shell("2")], {"1": 6.0})
            colors = np.asarray(
                renderer.actors("shell_forces")[0].mapper.dataset.cell_data["rgb"], dtype=float
            )
            assert colors.shape == (2, 3)
            # "1" is the max value → saturated red; "2" is missing → grey.
            assert colors[0] == pytest.approx([1.0, 0.1, 0.0], abs=1e-2)
            assert colors[1] == pytest.approx([0.7, 0.7, 0.7], abs=1e-2)
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_empty_shells_is_a_noop(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        renderer.render_shell_scalar_field([], {"1": 1.0})
        assert renderer._actors == []
        assert renderer._plotter is None


class TestRenderExtrudedFrames:
    """``PyVistaRenderer.render_extruded_frames`` builds one non-pickable actor."""

    def test_render_extruded_frames_builds_one_non_pickable_actor(self):
        from fea_toolkit.model.sap_data import RectangularSection
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            sections = {
                "UB300": RectangularSection("UB300", "Rectangular", "C", depth=0.3, bf=0.15)
            }
            renderer.render_extruded_frames([_frame()], sections, {"UB300": (0.5, 0.5, 0.5)})
            assert len(renderer._actors) == 1
            assert len(renderer._categories["frames"]) == 1
            # Decoration only — the line skeleton stays the pickable frame layer.
            assert renderer._actors[0].GetPickable() == 0
        finally:
            renderer.clear()
            renderer.plotter.close()
        assert renderer._actors == []


def _link(link_id="L1", start=(0.0, 0.0, 0.0), end=(1.0, 0.0, 0.0), zero_length=False):
    """Build a minimal :class:`LinkGeom` for renderer tests."""
    from fea_toolkit.plotting.renderers.base import LinkGeom

    return LinkGeom(
        link_id=link_id,
        property="ISO",
        node_i="1",
        node_j="" if zero_length else "2",
        start=np.array(start, dtype=float),
        end=np.array(end, dtype=float),
        zero_length=zero_length,
        vx=np.array([1.0, 0.0, 0.0]),
        vy=np.array([0.0, 1.0, 0.0]),
        vz=np.array([0.0, 0.0, 1.0]),
        axial_half=0.05,
        depth_half=0.1,
        breadth_half=0.06,
    )


class TestRenderLinks:
    """``PyVistaRenderer.render_links`` builds a box plus a pickable centreline."""

    def test_render_links_builds_box_and_one_cell_per_link(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            links = [
                _link("L1"),
                _link("L2", start=(2.0, 0.0, 0.0), end=(2.0, 0.0, 0.0), zero_length=True),
            ]
            renderer.render_links(links, {"ISO": (0.5, 0.5, 0.5)})
            actors = renderer.actors("links")
            assert len(actors) == 2
            box = [a for a in actors if not a.GetPickable()]
            centre = [a for a in actors if a.GetPickable()]
            # One non-pickable box (decoration) + one pickable centreline.
            assert len(box) == 1 and len(centre) == 1
            # The pickable layer has exactly one cell per link.
            assert centre[0].mapper.dataset.n_cells == 2
            assert box[0].mapper.dataset.n_cells > 0
        finally:
            renderer.clear()
            renderer.plotter.close()
        assert renderer._actors == []


def _spring(node_id="118", pos=(0.0, 0.0, 0.0)):
    """Build a minimal :class:`SpringGeom` for renderer tests."""
    from fea_toolkit.plotting.renderers.base import SpringGeom

    return SpringGeom(
        node_id=node_id,
        position=np.array(pos, dtype=float),
        stiffness=(2675.0, 2675.0, 0.0, 0.0, 0.0, 0.0),
        axial_half=0.1,
        depth_half=0.1,
        breadth_half=0.025,
    )


def test_link_highlight_radius_is_at_least_ten_percent_over_the_box():
    """The selection tube must not hide inside the link's own box."""
    from fea_toolkit.plotting.viewer import ModelViewer

    link = _link("L1")  # depth_half=0.1, breadth_half=0.06
    (radius,) = ModelViewer._link_highlight_radii([link], fallback=0.05)
    assert radius == 1.1 * 0.1  # the larger cross-section half-extent, + 10 %

    thin = _link("L2")
    thin.depth_half = 0.01
    thin.breadth_half = 0.01
    (radius,) = ModelViewer._link_highlight_radii([thin], fallback=0.05)
    assert radius == 0.05  # the model-scaled fallback is already larger


def test_selection_spring_point_size_is_ten_percent_over_the_marker():
    from fea_toolkit.plotting.renderers.pyvista import (
        selection_node_point_size,
        selection_spring_point_size,
    )

    assert selection_spring_point_size(0.02) == 1.1 * selection_node_point_size(0.02)


class TestRenderSprings:
    """``PyVistaRenderer.render_springs`` builds a glyph plus a pickable marker."""

    def test_render_springs_coil_builds_glyph_and_one_point_per_spring(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_springs([_spring("118"), _spring("119", (1.0, 0.0, 0.0))], style="coil")
            actors = renderer.actors("springs")
            assert len(actors) == 2
            deco = [a for a in actors if not a.GetPickable()]
            mark = [a for a in actors if a.GetPickable()]
            assert len(deco) == 1 and len(mark) == 1
            assert mark[0].mapper.dataset.n_points == 2  # one point per spring
            assert deco[0].mapper.dataset.n_cells > 0  # the coil polyline
        finally:
            renderer.clear()
            renderer.plotter.close()
        assert renderer._actors == []

    def test_render_springs_box_builds_glyph_and_one_point_per_spring(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_springs([_spring("118")], style="box")
            actors = renderer.actors("springs")
            assert len(actors) == 2
            deco = [a for a in actors if not a.GetPickable()]
            mark = [a for a in actors if a.GetPickable()]
            assert len(deco) == 1 and len(mark) == 1
            assert mark[0].mapper.dataset.n_points == 1
            assert deco[0].mapper.dataset.n_cells == 6  # a cuboid has six faces
        finally:
            renderer.clear()
            renderer.plotter.close()
        assert renderer._actors == []


def _joint(joint_id="j1", centre=(0.0, 0.0, 0.0)):
    """Build a minimal :class:`JointGeom` for renderer tests."""
    from fea_toolkit.plotting.renderers.base import JointGeom

    return JointGeom(
        joint_id=joint_id,
        centre=np.array(centre, dtype=float),
        width=0.3,
        height=0.45,
        depth=0.3,
    )


class TestRenderJoints:
    """``PyVistaRenderer.render_joints`` draws one non-pickable block per joint."""

    def test_render_joints_builds_one_nonpickable_box_per_joint(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_joints([_joint("j1"), _joint("j2", (1.0, 0.0, 0.0))])
            actors = renderer.actors("joints")
            assert len(actors) == 2
            assert all(not a.GetPickable() for a in actors)  # decoration only
            # A box prism is a six-face solid.
            assert all(a.mapper.dataset.n_cells == 6 for a in actors)
        finally:
            renderer.clear()
            renderer.plotter.close()
        assert renderer._actors == []

    def test_render_joints_empty_is_a_noop(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_joints([])
            assert renderer.actors("joints") == []
        finally:
            renderer.clear()
            renderer.plotter.close()


class TestRenderRigidLinks:
    """A fully-Fixed link draws a thin rigid tie, not a stiffness box."""

    def test_render_links_rigid_link_draws_a_tie(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            link = _link("L1")
            link.rigid = True
            renderer.render_links([link], {"ISO": (0.5, 0.5, 0.5)})
            actors = renderer.actors("links")
            # The pickable centreline plus one non-pickable rigid-tie tube.
            assert len(actors) == 2
            assert sum(1 for a in actors if a.GetPickable()) == 1
            deco = next(a for a in actors if not a.GetPickable())
            assert deco.mapper.dataset.n_cells > 0
        finally:
            renderer.clear()
            renderer.plotter.close()
        assert renderer._actors == []


class TestModelViewerOverlayForces:
    """``ModelViewer.overlay_forces`` reaches the fixed renderer path."""

    def test_overlay_forces_end_to_end(self):
        from examples.sample_model import make_sample_model
        from fea_toolkit.plotting import ModelViewer

        md = make_sample_model()
        viewer = ModelViewer(model_data=md, backend="pyvista", off_screen=True)
        try:
            viewer.show_model(show_nodes=False, show_shells=False)
            elem_forces = {"1": {"mz_i_local": 500.0, "mz_j_local": -250.0}}
            viewer.overlay_forces(elem_forces=elem_forces, quantity="Mz")
            assert len(viewer._backend._actors) >= 1
        finally:
            viewer._backend.clear()
            viewer._backend.plotter.close()

    def test_overlay_forces_subdivides_the_flag_with_span_loads(self):
        from examples.sample_model import make_sample_model
        from fea_toolkit.plotting import ModelViewer

        md = make_sample_model()
        viewer = ModelViewer(model_data=md, backend="pyvista", off_screen=True)
        try:
            viewer.show_model(show_nodes=False, show_shells=False)
            # A simply-supported beam's full 6-component local I-end force, plus
            # a downward uniform span load — the interior My becomes parabolic.
            elem_forces = {
                "1": {
                    "fx_i_local": 0.0,
                    "fy_i_local": 0.0,
                    "fz_i_local": 15.0,
                    "mx_i_local": 0.0,
                    "my_i_local": 0.0,
                    "mz_i_local": 0.0,
                    "fx_j_local": 0.0,
                    "fy_j_local": 0.0,
                    "fz_j_local": -15.0,
                    "mx_j_local": 0.0,
                    "my_j_local": 0.0,
                    "mz_j_local": 0.0,
                }
            }
            span_loads = {
                "1": [
                    {
                        "a": 0.0,
                        "b": 1.0,
                        "wx_a": 0.0,
                        "wy_a": 0.0,
                        "wz_a": -10.0,
                        "wx_b": 0.0,
                        "wy_b": 0.0,
                        "wz_b": -10.0,
                    }
                ]
            }
            viewer.overlay_forces(elem_forces=elem_forces, quantity="My", span_loads=span_loads)
            assert len(viewer._backend._actors) >= 1
        finally:
            viewer._backend.clear()
            viewer._backend.plotter.close()


class TestFlagDirectionFallback:
    """``_flag_direction`` mirrors ``_compute_flag_direction`` on error."""

    def test_exception_falls_back_and_applies_quantity_mapping(self, monkeypatch):
        from fea_toolkit.model import geometry
        from fea_toolkit.plotting.renderers.pyvista import _flag_direction

        def _boom(_axis):
            raise RuntimeError("boom")

        monkeypatch.setattr(geometry, "get_local_axes", _boom)
        start = np.array([0.0, 0.0, 0.0])
        end = np.array([1.0, 0.0, 0.0])

        # Fallback vy = global Y, vz = global Z, then the quantity map applies.
        assert np.allclose(_flag_direction("Mz", start, end), [0.0, 1.0, 0.0])
        assert np.allclose(_flag_direction("Fx", start, end), [0.0, 0.0, 1.0])
        assert np.allclose(_flag_direction("My", start, end), [0.0, 0.0, -1.0])


class TestFlagDirectionAngle:
    """A nonzero SAP section rotation rotates the flag plane's local axes."""

    def test_nonzero_angle_rotates_direction(self):
        from fea_toolkit.plotting.renderers.pyvista import _flag_direction

        start = np.array([0.0, 0.0, 0.0])
        end = np.array([1.0, 0.0, 0.0])

        # Axis along +X: angle 0 -> vy = +Z; a 90° rotation swaps vy and vz.
        assert np.allclose(_flag_direction("Mz", start, end, 0.0), [0.0, 0.0, 1.0])
        assert np.allclose(_flag_direction("Mz", start, end, 90.0), [0.0, -1.0, 0.0])


class TestEndForceValues:
    """``_end_force_values`` tolerates the toolkits' key conventions."""

    def test_lowercase_local_keys(self):
        from fea_toolkit.plotting.viewer import _end_force_values

        assert _end_force_values({"mz_i_local": 5.0, "mz_j_local": -3.0}, "Mz", True) == (5.0, -3.0)

    def test_builder_uppercase_form(self):
        from fea_toolkit.plotting.viewer import _end_force_values

        assert _end_force_values({"Mz": 7.0, "Mz_j": -2.0}, "Mz", True) == (7.0, -2.0)

    def test_use_local_false_reads_base_keys(self):
        from fea_toolkit.plotting.viewer import _end_force_values

        assert _end_force_values({"mz_i": 4.0, "mz_j": 1.0}, "Mz", False) == (4.0, 1.0)

    def test_local_rejects_global_keys(self):
        """``use_local=True`` must not read documented global ``{q}_i`` keys."""
        from fea_toolkit.plotting.viewer import _end_force_values

        assert _end_force_values({"mz_i": 4.0, "mz_j": 1.0}, "Mz", True) is None

    def test_global_rejects_bare_local_keys(self):
        """``use_local=False`` must not read the bare local builder form."""
        from fea_toolkit.plotting.viewer import _end_force_values

        assert _end_force_values({"Mz": 7.0, "Mz_j": -2.0}, "Mz", False) is None

    def test_missing_quantity_returns_none(self):
        from fea_toolkit.plotting.viewer import _end_force_values

        assert _end_force_values({"fx_i": 1.0}, "Mz", True) is None

    def test_a_repository_entry_reads_with_the_plotting_convention(self):
        """The seam and the overlay must agree, or a diagram silently draws none.

        ``ResultsRepository.element_forces`` keys its entries in the schema's
        spelling; ``overlay_forces(use_local=True)`` looks for the local
        variants first.  Pin the agreement here, since neither side's own tests
        would notice a renamed key — ``overlay_forces`` only prints a warning
        and returns when no quantity is found.
        """
        from fea_toolkit.io.results_repository import NpzResultsRepository
        from fea_toolkit.plotting.viewer import _end_force_values

        arrays = {
            "node_tag": np.array([1, 2], dtype=int),
            "node_x": np.zeros(2),
            "node_y": np.zeros(2),
            "node_z": np.array([0.0, 3.0]),
            "frame_eid": np.array([1], dtype=int),
            "frame_sap_id": np.array(["F1"], dtype=str),
            "frame_node_i": np.array([1], dtype=int),
            "frame_node_j": np.array([2], dtype=int),
            "static_case_labels": np.array(["DEAD"], dtype=str),
            "static/DEAD/mz_i": np.array([12.0]),
            "static/DEAD/mz_j": np.array([-4.0]),
            "forces_coordinate_system": np.array(["local"], dtype=str),
        }
        forces = NpzResultsRepository(arrays).element_forces("DEAD")

        assert _end_force_values(forces["F1"], "Mz", True) == (12.0, -4.0)


class TestOverlayForcesBuilderPath:
    """The documented ``ModelViewer(builder)`` usage works end-to-end."""

    def test_builder_geometry_and_overlay_forces(self):
        """``ModelViewer(builder)`` extracts geometry and renders flags.

        Regressions: ``_extract_geometry`` read the removed
        ``builder.split_elements`` attribute (``AttributeError``), and
        ``overlay_forces`` read the never-set ``builder._last_static_results``
        (silent no-op).
        """
        from examples.sample_model import make_sample_model
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model
        from fea_toolkit.plotting import ModelViewer

        md = make_sample_model()
        cfg = {"element_type": "elasticBeamColumn", "verbose": False, "create_shells": False}
        mesh = preprocess_model(md, cfg)
        builder = AnalysisBuilder(mesh, cfg)
        viewer = None
        try:
            builder.build_domain()
            builder.create_loads({"DEAD": 1.0})
            builder.run_static_analysis()

            viewer = ModelViewer(builder=builder, backend="pyvista", off_screen=True)
            viewer.show_model(show_nodes=False, show_shells=False)
            assert len(viewer._frames) == 1

            n_before = len(viewer._backend._actors)
            # The sample model's DEAD case is axial (Fx ≈ 2000, Mz ≈ 0).
            viewer.overlay_forces(quantity="Fx")
            assert len(viewer._backend._actors) == n_before + 1
        finally:
            if viewer is not None:
                viewer._backend.clear()
                viewer._backend.plotter.close()
            ops.wipe()

    def test_overlay_forces_use_local_false_warns(self):
        from examples.sample_model import make_sample_model
        from fea_toolkit.plotting import ModelViewer

        md = make_sample_model()
        viewer = ModelViewer(model_data=md, backend="pyvista", off_screen=True)
        try:
            viewer.show_model(show_nodes=False, show_shells=False)
            elem_forces = {"1": {"mz_i": 500.0, "mz_j": -250.0}}
            with pytest.warns(UserWarning, match="use_local=False"):
                viewer.overlay_forces(elem_forces=elem_forces, use_local=False)
        finally:
            viewer._backend.clear()
            viewer._backend.plotter.close()

    def test_build_domain_invalidates_cached_results(self):
        """Rebuilding the domain drops stale cached static results.

        Regression: ``_last_static_results`` was only ever assigned on a
        successful run, so a rebuilt (or wiped) domain still exposed the
        previous run's displacements to result-aware viewers.
        """
        from examples.sample_model import make_sample_model
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model

        md = make_sample_model()
        cfg = {"element_type": "elasticBeamColumn", "verbose": False, "create_shells": False}
        mesh = preprocess_model(md, cfg)
        builder = AnalysisBuilder(mesh, cfg)
        try:
            builder.build_domain()
            builder.create_loads({"DEAD": 1.0})
            builder.run_static_analysis()
            assert builder._last_static_results is not None

            builder.build_domain()
            assert builder._last_static_results is None
        finally:
            ops.wipe()

    def test_builder_overlay_deformed_uses_cached_results(self):
        """``overlay_deformed()`` reads the builder's cached static results.

        Regression: the builder never populated ``_last_static_results`` and
        the viewer looked displacements up by node *tag* while the result
        dict is keyed by node *id*.
        """
        from examples.sample_model import make_sample_model
        from fea_toolkit.opensees.analysis_builder import AnalysisBuilder
        from fea_toolkit.opensees.preprocessor import preprocess_model
        from fea_toolkit.plotting import ModelViewer

        md = make_sample_model()
        cfg = {"element_type": "elasticBeamColumn", "verbose": False, "create_shells": False}
        mesh = preprocess_model(md, cfg)
        builder = AnalysisBuilder(mesh, cfg)
        viewer = None
        try:
            builder.build_domain()
            builder.create_loads({"DEAD": 1.0})
            builder.run_static_analysis()
            assert hasattr(builder, "_last_static_results")

            viewer = ModelViewer(builder=builder, backend="pyvista", off_screen=True)
            viewer.show_model(show_nodes=False, show_shells=False)
            n_before = len(viewer._backend._actors)
            viewer.overlay_deformed(scale=10.0)
            assert len(viewer._backend._actors) == n_before + 1
        finally:
            if viewer is not None:
                viewer._backend.clear()
                viewer._backend.plotter.close()
            ops.wipe()


class TestModelViewerSplitElements:
    """``show_model`` selects the right element set for split models."""

    def test_active_and_collapsed_element_counts(self):
        """Default view shows every active element; collapse shows parents.

        Regression: the default ``collapse_to_parents=False`` view dropped
        active split children, and the collapsed view included them.
        """
        from pathlib import Path

        from fea_toolkit.io.s2k_parser import SAP2000Parser
        from fea_toolkit.opensees.preprocessor import preprocess_model
        from fea_toolkit.plotting import ModelViewer

        fixture = Path(__file__).parent / "fixtures" / "sample.s2k"
        if not fixture.exists():
            pytest.skip(f"Fixture missing: {fixture}")

        md = SAP2000Parser(fixture).parse().get_model_data()
        cfg = {
            "element_type": "elasticBeamColumn",
            "verbose": False,
            "create_shells": False,
            "split_elements": True,
        }
        mm = preprocess_model(md, cfg)

        n_active = sum(1 for e in mm.frame_elements.values() if not getattr(e, "inactive", False))
        n_children = sum(
            1
            for e in mm.frame_elements.values()
            if not getattr(e, "inactive", False) and getattr(e, "parent_id", None) is not None
        )
        n_collapsed = sum(
            1 for e in mm.frame_elements.values() if getattr(e, "parent_id", None) is None
        )
        assert n_children > 0, "fixture must contain split children for this regression"

        active = ModelViewer(mesh_model=mm, backend="pyvista", off_screen=True)
        collapsed = ModelViewer(
            mesh_model=mm, backend="pyvista", off_screen=True, collapse_to_parents=True
        )
        try:
            active.show_model(show_nodes=False, show_shells=False)
            collapsed.show_model(show_nodes=False, show_shells=False)
            assert len(active._frames) == n_active
            assert len(collapsed._frames) == n_collapsed
        finally:
            active._backend.plotter.close()
            collapsed._backend.plotter.close()

    def test_collapse_shows_only_roots_for_two_level_splits(self):
        """A twice-split frame collapses to its root, not intermediate levels."""
        from fea_toolkit.model.mesh_model import MeshModel
        from fea_toolkit.model.sap_data import FrameElement, Node
        from fea_toolkit.plotting import ModelViewer

        nodes = {
            "1": Node(node_id="1", node_tag=1, x=0.0, y=0.0, z=0.0),
            "2": Node(node_id="2", node_tag=2, x=4.0, y=0.0, z=0.0),
            "3": Node(node_id="3", node_tag=3, x=2.0, y=0.0, z=0.0),
            "4": Node(node_id="4", node_tag=4, x=1.0, y=0.0, z=0.0),
        }
        frames = {
            "F1": FrameElement(
                elem_id="F1",
                elem_tag=1,
                node_i="1",
                node_j="2",
                inactive=True,
                child_ids=["F1-0", "F1-1"],
            ),
            "F1-0": FrameElement(
                elem_id="F1-0",
                elem_tag=2,
                node_i="1",
                node_j="3",
                inactive=True,
                parent_id="F1",
                child_ids=["F1-0-0", "F1-0-1"],
            ),
            "F1-1": FrameElement(
                elem_id="F1-1", elem_tag=3, node_i="3", node_j="2", parent_id="F1"
            ),
            "F1-0-0": FrameElement(
                elem_id="F1-0-0", elem_tag=4, node_i="1", node_j="4", parent_id="F1-0"
            ),
            "F1-0-1": FrameElement(
                elem_id="F1-0-1", elem_tag=5, node_i="4", node_j="3", parent_id="F1-0"
            ),
        }
        mm = MeshModel(
            nodes=nodes,
            frame_elements=frames,
            frame_assignments={},
            area_elements={},
            area_assignments={},
            frame_dist_loads=[],
        )
        viewer = ModelViewer(
            mesh_model=mm, backend="pyvista", off_screen=True, collapse_to_parents=True
        )
        try:
            viewer.show_model(show_nodes=False, show_shells=False)
            assert {f.elem_id for f in viewer._frames} == {"F1"}
        finally:
            viewer._backend.plotter.close()


def _shell(area_id="1", section="SLAB", n_vertices=4):
    """Build a planar area element: a triangle, a quad or a pentagon."""
    from fea_toolkit.plotting.renderers.base import ShellGeom

    polygons = {
        3: [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [1.0, 2.0, 0.0]],
        4: [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [2.0, 1.0, 0.0], [0.0, 1.0, 0.0]],
        5: [
            [0.0, 0.0, 0.0],
            [2.0, 0.0, 0.0],
            [3.0, 1.0, 0.0],
            [1.0, 2.0, 0.0],
            [-1.0, 1.0, 0.0],
        ],
    }
    return ShellGeom(
        area_id=area_id,
        section=section,
        vertices=np.array(polygons[n_vertices], dtype=float),
    )


def _quad_geometry() -> dict:
    """One quad area element (2 x 1) on four nodes — archive-shaped geometry."""
    return {
        "node_tag": np.array([1, 2, 3, 4]),
        "node_x": np.array([0.0, 2.0, 2.0, 0.0]),
        "node_y": np.array([0.0, 0.0, 1.0, 1.0]),
        "node_z": np.zeros(4),
        "shell_eid": np.array([1]),
        "shell_sap_id": np.array(["1"]),
        "shell_sec_name": np.array(["SLAB"]),
        "shell_node_1": np.array([1]),
        "shell_node_2": np.array([2]),
        "shell_node_3": np.array([3]),
        "shell_node_4": np.array([4]),
    }


class TestShellFaces:
    """Area elements are drawn as their own polygon — no fan diagonal.

    A fan split every quad into two triangles, and with ``show_edges`` on, the
    **invented diagonal was drawn** across every slab.  It also mattered under
    deformation, where a displaced quad is generally non-planar and VTK's choice
    of diagonal is arbitrary (``docs/dev_notes.md`` → *Quads stay quads*).
    """

    def test_a_quad_shell_is_one_quad_face(self):
        """One cell with four corners — the diagonal is not a cell edge."""
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells([_shell()], {"SLAB": (0.7, 0.7, 0.7)})
            mesh = renderer.actors("shells")[0].mapper.dataset
            assert mesh.n_cells == 1
            assert mesh.get_cell(0).n_points == 4
            assert mesh.faces.tolist() == [4, 0, 1, 2, 3]
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_triangle_shell_stays_a_triangle(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells([_shell(n_vertices=3)], {"SLAB": (0.7, 0.7, 0.7)})
            mesh = renderer.actors("shells")[0].mapper.dataset
            assert mesh.n_cells == 1
            assert mesh.faces.tolist() == [3, 0, 1, 2]
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_pentagon_is_fanned_deterministically(self):
        """5+ sided elements have no quad to preserve, so they fan from vertex 0."""
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells([_shell(n_vertices=5)], {"SLAB": (0.7, 0.7, 0.7)})
            mesh = renderer.actors("shells")[0].mapper.dataset
            assert mesh.n_cells == 3
            assert mesh.faces.tolist() == [3, 0, 1, 2, 3, 0, 2, 3, 3, 0, 3, 4]
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_mixed_polygons_keep_their_own_shapes(self):
        """One mesh, three element shapes — each cell keeps its vertex count."""
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        shells = [_shell("1", n_vertices=3), _shell("2", n_vertices=4), _shell("3", n_vertices=5)]
        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells(shells, {"SLAB": (0.7, 0.7, 0.7)})
            mesh = renderer.actors("shells")[0].mapper.dataset
            assert mesh.n_cells == 5
            assert [mesh.get_cell(i).n_points for i in range(mesh.n_cells)] == [3, 4, 3, 3, 3]
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_the_colour_array_has_one_entry_per_face(self):
        """Colours are per *cell*; a quad now contributes one, not two."""
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells(
                [_shell("1"), _shell("2"), _shell("3", n_vertices=5)],
                {"SLAB": (1.0, 0.0, 0.0)},
            )
            mesh = renderer.actors("shells")[0].mapper.dataset
            assert mesh.n_cells == 5  # quad + quad + three pentagon triangles
            assert mesh.cell_data["rgb"].shape == (5, 3)
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_the_renderer_builds_exactly_the_faces_the_rule_predicts(self):
        """``polygon_face_count`` must describe what ``render_shells`` emits.

        The GUI's selection index walks that rule to turn a picked cell back into
        an element, so a drift between the two shows up as a click selecting the
        wrong slab — which is exactly what happened when quads stopped being fanned
        into triangles and the index kept counting triangles.
        """
        from fea_toolkit.plotting.renderers.base import polygon_face_count
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        shells = [
            _shell("1", n_vertices=3),
            _shell("2", n_vertices=4),
            _shell("3", n_vertices=5),
        ]
        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells(shells, {"SLAB": (0.7, 0.7, 0.7)})
            mesh = renderer.actors("shells")[0].mapper.dataset
            assert mesh.n_cells == sum(polygon_face_count(len(s.vertices)) for s in shells)
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_highlighted_quad_becomes_a_slab_straddling_it(self):
        """The cue is volume, not a coincident surface (see ``_selection_slab``)."""
        from fea_toolkit.plotting.renderers.base import HighlightDef
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_highlights(
                [HighlightDef(area_ids=["1"], shells=[_shell()], color=(1.0, 0.0, 0.0))]
            )
            slab = renderer.actors("highlights")[0].mapper.dataset
            assert slab.n_points == 8  # the quad, offset to either side
            assert slab.n_cells == 6  # two caps and four rim faces
            # The 2 x 1 quad lies in z = 0, so the slab straddles it.
            assert slab.bounds[4] < 0.0 < slab.bounds[5]
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_highlighted_link_is_a_tube_along_its_centreline(self):
        """Links join the highlight cue as tubes, larger than the link's box."""
        from fea_toolkit.plotting.renderers.base import HighlightDef
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        link = _link("L1")  # depth_half=0.1, breadth_half=0.06
        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_highlights(
                [
                    HighlightDef(
                        link_ids=["L1"],
                        links=[link],
                        link_radii=[0.11],  # 1.1 × depth_half, so it reads over the box
                        color=(1.0, 0.0, 0.0),
                        radius=0.05,
                    )
                ]
            )
            actors = renderer.actors("highlights")
            assert len(actors) == 1
            tube = actors[0].mapper.dataset
            assert tube.n_cells > 0
            # The tube's cross-section (Y extent) is 2 × 0.11 > the box's 2 × 0.1.
            assert tube.bounds[3] - tube.bounds[2] > 2 * link.depth_half
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_highlighted_spring_is_a_marker_at_its_node(self):
        """Springs highlight as a node-sized marker at their anchor point."""
        from fea_toolkit.plotting.renderers.base import HighlightDef
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_highlights(
                [
                    HighlightDef(
                        spring_ids=["118"],
                        springs=[_spring("118")],
                        color=(0.0, 1.0, 0.0),
                        node_radius=0.02,
                    )
                ]
            )
            actors = renderer.actors("highlights")
            assert len(actors) == 1
            assert actors[0].mapper.dataset.n_points == 1
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_modelviewer_shell_quad_has_no_diagonal(self):
        """End to end through the viewer the GUI drives — one quad, one cell.

        The geometry comes from an archive-shaped dict, so this is the path a
        results view takes: ``mesh_model_from_geometry`` → ``ModelViewer`` →
        ``render_shells``.
        """
        from fea_toolkit.io.results_repository import mesh_model_from_geometry
        from fea_toolkit.plotting.viewer import ModelViewer

        viewer = ModelViewer(
            mesh_model=mesh_model_from_geometry(_quad_geometry()),
            backend="pyvista",
            off_screen=True,
        )
        try:
            viewer.show_model(show_nodes=False, show_shells=True)
            mesh = viewer._backend.actors("shells")[0].mapper.dataset
            assert mesh.n_cells == 1
            assert mesh.get_cell(0).n_points == 4
        finally:
            viewer._backend.plotter.close()


class TestShrinkAndOpacity:
    """The two display-quality knobs: shrink (geometry) and opacity (an actor).

    Both are *display* transforms — the geometry the caller passes in is never
    modified — which is what lets the same model be drawn true-sized or shrunken
    without touching selection or results.
    """

    def test_shrinking_frames_pulls_the_endpoints_toward_the_midpoint(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_frames(
                [_frame(start=(0.0, 0.0, 0.0), end=(0.0, 0.0, 10.0))],
                {"UB300": (1.0, 0.0, 0.0)},
                shrink=0.9,
            )
            points = np.asarray(renderer.actors("frames")[0].mapper.dataset.points)
            assert points[0] == pytest.approx([0.0, 0.0, 0.5])  # 5% of 10 either end
            assert points[1] == pytest.approx([0.0, 0.0, 9.5])
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_shrinking_shells_scales_them_about_their_centroid(self):
        """The 2 x 1 quad's centroid is (1, 0.5); half size pulls it inward."""
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells([_shell()], {"SLAB": (0.7, 0.7, 0.7)}, shrink=0.5)
            points = np.asarray(renderer.actors("shells")[0].mapper.dataset.points)
            assert points[:, 0].min() == pytest.approx(0.5)
            assert points[:, 0].max() == pytest.approx(1.5)
            assert points[:, 1].min() == pytest.approx(0.25)
            assert points[:, 1].max() == pytest.approx(0.75)
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_the_geometry_passed_in_is_never_modified(self):
        """Display-only: the caller's own arrays survive a shrunk draw."""
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        shell = _shell()
        original = shell.vertices.copy()
        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells([shell], {"SLAB": (0.7, 0.7, 0.7)}, shrink=0.5)
        finally:
            renderer.clear()
            renderer.plotter.close()
        assert np.array_equal(shell.vertices, original)

    def test_a_highlight_is_shrunk_with_the_model_it_marks(self):
        """Otherwise the highlight sticks out past the element it marks."""
        from fea_toolkit.plotting.renderers.base import HighlightDef
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_highlights(
                [HighlightDef(area_ids=["1"], shells=[_shell()], color=(1.0, 0.0, 0.0))],
                shrink=0.5,
            )
            points = np.asarray(renderer.actors("highlights")[0].mapper.dataset.points)
            assert points[:, 0].min() == pytest.approx(0.5)
            assert points[:, 0].max() == pytest.approx(1.5)
        finally:
            renderer.clear()

    def test_opacity_reaches_the_shell_actor(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells([_shell()], {"SLAB": (0.7, 0.7, 0.7)}, opacity=0.4)
            actor = renderer.actors("shells")[0]
            assert actor.GetProperty().GetOpacity() == pytest.approx(0.4)
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_opacity_can_be_changed_without_rebuilding_the_mesh(self):
        """What keeps a transparency control interactive on a large model."""
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_shells([_shell()], {"SLAB": (0.7, 0.7, 0.7)})
            actor = renderer.actors("shells")[0]

            renderer.set_category_opacity("shells", 0.3)

            # The *actor* is the same object — only its opacity changed, so no
            # mesh was rebuilt.  (Not ``mapper.dataset is …``: PyVista wraps the
            # same VTK data in a new Python object on every access.)
            assert renderer.actors("shells") == [actor], "the mesh was rebuilt"
            assert actor.GetProperty().GetOpacity() == pytest.approx(0.3)
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_show_model_draws_shrunk_while_keeping_true_geometry(self):
        """The viewer keeps the model as the source of truth for everything else."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry
        from fea_toolkit.plotting.viewer import ModelViewer

        viewer = ModelViewer(
            mesh_model=mesh_model_from_geometry(_quad_geometry()),
            backend="pyvista",
            off_screen=True,
        )
        try:
            viewer.show_model(show_nodes=False, show_shells=True, shrink=0.5)
            assert viewer._shrink == pytest.approx(0.5)
            # The extracted geometry is still the true quad...
            assert viewer._shells[0].vertices[:, 0].max() == pytest.approx(2.0)
            # ...while what was drawn is the half-size one.
            points = np.asarray(viewer._backend.actors("shells")[0].mapper.dataset.points)
            assert points[:, 0].max() == pytest.approx(1.5)
        finally:
            viewer._backend.plotter.close()

    def test_shell_opacity_is_independent_of_the_model_opacity(self):
        """A slab goes translucent while the frame lines stay crisp."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry
        from fea_toolkit.plotting.viewer import ModelViewer

        viewer = ModelViewer(
            mesh_model=mesh_model_from_geometry(_quad_geometry()),
            backend="pyvista",
            off_screen=True,
        )
        try:
            viewer.show_model(show_nodes=False, show_shells=True, shell_opacity=0.5)
            shells = viewer._backend.actors("shells")[0]
            assert shells.GetProperty().GetOpacity() == pytest.approx(0.5)
            # This model has no frames, so draw one to check it stayed opaque.
            viewer._backend.render_frames([_frame()], {"UB300": (1.0, 0.0, 0.0)})
            frames = viewer._backend.actors("frames")[0]
            assert frames.GetProperty().GetOpacity() == pytest.approx(1.0)
        finally:
            viewer._backend.plotter.close()

    def test_shell_opacity_falls_back_to_the_single_opacity_knob(self):
        """``opacity`` alone still governs everything — the pre-existing behaviour."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry
        from fea_toolkit.plotting.viewer import ModelViewer

        viewer = ModelViewer(
            mesh_model=mesh_model_from_geometry(_quad_geometry()),
            backend="pyvista",
            off_screen=True,
        )
        try:
            viewer.show_model(show_nodes=False, show_shells=True, opacity=0.4)
            shells = viewer._backend.actors("shells")[0]
            assert shells.GetProperty().GetOpacity() == pytest.approx(0.4)
        finally:
            viewer._backend.plotter.close()

    def test_set_shell_opacity_applies_in_place(self):
        """The live path a GUI control uses, and the value is remembered."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry
        from fea_toolkit.plotting.viewer import ModelViewer

        viewer = ModelViewer(
            mesh_model=mesh_model_from_geometry(_quad_geometry()),
            backend="pyvista",
            off_screen=True,
        )
        try:
            viewer.show_model(show_nodes=False, show_shells=True)
            actor = viewer._backend.actors("shells")[0]
            viewer.set_shell_opacity(0.35)
            assert viewer._shell_opacity == pytest.approx(0.35)
            assert actor.GetProperty().GetOpacity() == pytest.approx(0.35)
        finally:
            viewer._backend.plotter.close()


def _restraint(node_id="1", position=(0.0, 0.0, 0.0), dofs=(1, 1, 1, 0, 0, 0)):
    """Build a restrained node for renderer tests."""
    from fea_toolkit.plotting.renderers.base import RestraintGeom

    return RestraintGeom(
        node_id=node_id,
        position=np.array(position, dtype=float),
        dofs=tuple(dofs),
    )


class TestRestraintGlyphs:
    """Support symbols: one glyph per restrained DOF.

    By default a wireframe square for a translation and a wireframe circle for a
    rotation — the block style — with arrows/curls kept as the ``style="arrow"``
    fallback.
    """

    def test_a_translation_is_a_square_normal_to_its_axis(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.zeros(3), [1, 0, 0, 0, 0, 0], 1.0)
        xmin, xmax, ymin, ymax, _zmin, _zmax = glyph.bounds
        assert (xmin, xmax) == pytest.approx((0.0, 0.0), abs=0.02)  # zero thickness along X
        assert ymin == pytest.approx(-0.7, abs=0.02) and ymax == pytest.approx(0.7, abs=0.02)

    def test_a_y_translation_uses_the_y_axis(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.zeros(3), [0, 1, 0, 0, 0, 0], 1.0)
        assert glyph.bounds[2:4] == pytest.approx((0.0, 0.0), abs=0.02)  # zero thickness along Y
        assert glyph.bounds[0:2] == pytest.approx((-0.7, 0.7), abs=0.02)  # wide along X

    def test_a_rotation_is_a_circle_about_its_axis(self):
        """R1 turns about X, so the circle spans Y and Z, not X."""
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.zeros(3), [0, 0, 0, 1, 0, 0], 1.0)
        xmin, xmax, ymin, ymax, zmin, zmax = glyph.bounds
        assert (xmin, xmax) == pytest.approx((0.0, 0.0), abs=0.02)
        assert ymin == pytest.approx(-1.0, abs=0.02) and ymax == pytest.approx(1.0, abs=0.02)
        assert zmin == pytest.approx(-1.0, abs=0.02) and zmax == pytest.approx(1.0, abs=0.02)

    def test_the_rotation_circle_is_larger_than_the_translation_square(self):
        from fea_toolkit.plotting.restraint_glyphs import (
            rotation_disc_glyph,
            translation_block_glyph,
        )

        square = translation_block_glyph(np.zeros(3), 0, 1.0)
        circle = rotation_disc_glyph(np.zeros(3), 0, 1.0)
        square_extent = max(
            square.bounds[1] - square.bounds[0], square.bounds[3] - square.bounds[2]
        )
        circle_extent = max(
            circle.bounds[1] - circle.bounds[0], circle.bounds[3] - circle.bounds[2]
        )
        assert circle_extent > square_extent

    def test_the_block_glyphs_are_wireframe_not_filled(self):
        """No faces — the square and circle are outlines, so they never occlude."""
        from fea_toolkit.plotting.restraint_glyphs import (
            rotation_disc_glyph,
            translation_block_glyph,
        )

        square = translation_block_glyph(np.zeros(3), 0, 1.0)
        circle = rotation_disc_glyph(np.zeros(3), 0, 1.0)
        assert square.lines.size > 0 and square.faces.size == 0
        assert circle.lines.size > 0 and circle.faces.size == 0

    def test_a_pinned_node_draws_three_squares(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.zeros(3), [1, 1, 1, 0, 0, 0], 1.0)
        bounds = glyph.bounds
        for low, high in ((0, 1), (2, 3), (4, 5)):
            assert bounds[high] == pytest.approx(0.7, abs=0.02)
            assert bounds[low] == pytest.approx(-0.7, abs=0.02)

    def test_the_arrow_style_is_still_available(self):
        """The earlier representation survives as a config option."""
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.zeros(3), [1, 0, 0, 0, 0, 0], 1.0, style="arrow")
        assert glyph.bounds[0:2] == pytest.approx((0.0, 1.0))

    def test_a_free_node_draws_nothing(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        assert support_glyph(np.zeros(3), [0, 0, 0, 0, 0, 0], 1.0) is None

    def test_the_glyph_is_centred_on_the_node(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.array([10.0, 0.0, 0.0]), [1, 0, 0, 0, 0, 0], 1.0)
        centre = (glyph.bounds[0] + glyph.bounds[1]) / 2
        assert centre == pytest.approx(10.0)

    def test_render_restraints_adds_a_non_pickable_overlay(self):
        """A support is not a thing to pick — the click belongs to the node."""
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_restraints([_restraint()], size=0.5)
            actors = renderer.actors("restraints")
            assert len(actors) == 1
            # VTK's getters return an int, so this is truthiness, not identity.
            assert not actors[0].GetPickable()
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_the_category_toggle_hides_the_symbols(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_restraints([_restraint()], size=0.5)
            actor = renderer.actors("restraints")[0]

            renderer.set_category_visible("restraints", False)
            assert not actor.GetVisibility()
            renderer.set_category_visible("restraints", True)
            assert actor.GetVisibility()
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_free_node_contributes_no_actor(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_restraints([_restraint(dofs=(0, 0, 0, 0, 0, 0))], size=0.5)
            assert renderer.actors("restraints") == []
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_show_model_draws_the_supports_it_found(self):
        """End to end: the model's restraints reach the scene, scaled to it."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry
        from fea_toolkit.model.sap_data import Restraint
        from fea_toolkit.plotting.viewer import ModelViewer

        model = mesh_model_from_geometry(_quad_geometry())
        model.restraints = {"1": Restraint([1, 1, 1, 1, 1, 1])}
        viewer = ModelViewer(mesh_model=model, backend="pyvista", off_screen=True)
        try:
            viewer.show_model(show_nodes=False, show_shells=False)
            assert [r.node_id for r in viewer._restraints] == ["1"]
            assert viewer.restraint_size() > 0
            assert len(viewer._backend.actors("restraints")) == 1
        finally:
            viewer._backend.plotter.close()

    def test_show_model_can_leave_the_supports_out(self):
        from fea_toolkit.io.results_repository import mesh_model_from_geometry
        from fea_toolkit.model.sap_data import Restraint
        from fea_toolkit.plotting.viewer import ModelViewer

        model = mesh_model_from_geometry(_quad_geometry())
        model.restraints = {"1": Restraint([1, 1, 1, 0, 0, 0])}
        viewer = ModelViewer(mesh_model=model, backend="pyvista", off_screen=True)
        try:
            viewer.show_model(show_nodes=False, show_shells=False, show_restraints=False)
            assert viewer._backend.actors("restraints") == []
        finally:
            viewer._backend.plotter.close()


class TestStandardRestraintGlyphs:
    """The ``style="standard"`` textbook symbols.

    A fixed base is one hatched band, a pin is a triangle on a ground line, and a
    roller (single restrained translation) is a triangle on two circles.  Any set
    without a textbook symbol falls back to the block glyphs.
    """

    def test_a_fixed_base_is_a_hatched_band_in_the_xz_plane(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.zeros(3), [1, 1, 1, 1, 1, 1], 1.0, style="standard")
        assert glyph is not None
        # A flat X-Z elevation (zero thickness along Y) with hatch strokes on top
        # of the four corner points.
        assert glyph.bounds[2:4] == pytest.approx((0.0, 0.0), abs=0.02)
        assert glyph.n_points > 4

    def test_a_pinned_node_is_a_triangle_on_a_ground_line(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.zeros(3), [1, 1, 1, 0, 0, 0], 1.0, style="standard")
        assert glyph is not None
        # Apex at the joint (z = 0), ground below it, drawn in the X-Z plane.
        assert glyph.bounds[5] == pytest.approx(0.0, abs=0.02)
        assert glyph.bounds[4] < 0.0
        assert glyph.bounds[2:4] == pytest.approx((0.0, 0.0), abs=0.02)

    def test_a_single_translation_is_a_roller(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.zeros(3), [0, 0, 1, 0, 0, 0], 1.0, style="standard")
        assert glyph is not None
        # Vertical (U3) roller: apex at the joint, circles and ground below it.
        assert glyph.bounds[5] == pytest.approx(0.0, abs=0.02)
        assert glyph.bounds[4] < 0.0

    def test_a_roller_ground_line_is_perpendicular_to_its_axis(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        glyph = support_glyph(np.zeros(3), [1, 0, 0, 0, 0, 0], 1.0, style="standard")
        # Restrained U1 (X): the symbol lies in the plane normal to X, so it has
        # zero thickness along Z and sits on the -X side of the joint.
        assert glyph.bounds[4:6] == pytest.approx((0.0, 0.0), abs=0.02)
        assert glyph.bounds[0] < 0.0
        assert glyph.bounds[1] == pytest.approx(0.0, abs=0.02)

    def test_an_unconventional_set_falls_back_to_the_block_glyphs(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        dofs = [0, 1, 1, 0, 0, 0]
        std = support_glyph(np.zeros(3), dofs, 1.0, style="standard")
        blk = support_glyph(np.zeros(3), dofs, 1.0, style="block")
        assert std is not None and blk is not None
        assert std.bounds == pytest.approx(blk.bounds)

    def test_a_free_node_draws_nothing_in_the_standard_style(self):
        from fea_toolkit.plotting.restraint_glyphs import support_glyph

        assert support_glyph(np.zeros(3), [0, 0, 0, 0, 0, 0], 1.0, style="standard") is None


class TestRenderLoads:
    """``PyVistaRenderer.render_loads`` draws flags and arrows under owner categories."""

    @staticmethod
    def _line(start=(0.0, 0.0, 0.0), end=(4.0, 0.0, 0.0), val_a=10.0, val_b=10.0):
        from fea_toolkit.model.load_glyphs import LoadGeom

        return LoadGeom(
            kind="line",
            pattern="WIND",
            label="WIND Uniform",
            owner_kind="frame",
            owner_id="F1",
            start=np.array(start, dtype=float),
            end=np.array(end, dtype=float),
            direction=np.array([0.0, 0.0, 1.0]),
            val_a=val_a,
            val_b=val_b,
            rdist_a=0.0,
            rdist_b=1.0,
        )

    @staticmethod
    def _point(anchor=(2.0, 0.0, 0.0), magnitude=-50.0):
        from fea_toolkit.model.load_glyphs import LoadGeom

        return LoadGeom(
            kind="point",
            pattern="DEAD",
            label="DEAD",
            owner_kind="node",
            owner_id="2",
            anchor=np.array(anchor, dtype=float),
            direction=np.array([0.0, 0.0, -1.0]),
            magnitude=magnitude,
        )

    @staticmethod
    def _area(magnitude=12.5, direction=(0.0, 0.0, 1.0)):
        from fea_toolkit.model.load_glyphs import LoadGeom

        return LoadGeom(
            kind="area",
            pattern="SDL",
            label="SDL Z",
            owner_kind="area",
            owner_id="A1",
            direction=np.array(direction, dtype=float),
            magnitude=magnitude,
            vertices=np.array(
                [[0.0, 0.0, 0.0], [4.0, 0.0, 0.0], [4.0, 4.0, 0.0], [0.0, 4.0, 0.0]],
                dtype=float,
            ),
        )

    def test_render_loads_builds_flag_and_arrow_actors(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_loads([self._line(), self._point()], size=1.0)
            assert len(renderer.actors("loads_frames")) == 1  # the flag mesh
            assert len(renderer.actors("loads_nodes")) == 1  # the arrow mesh
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_the_loads_toggle_hides_the_glyphs(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_loads([self._line()], size=1.0)
            actor = renderer.actors("loads_frames")[0]
            renderer.set_category_visible("loads_frames", False)
            assert not actor.GetVisibility()
            renderer.set_category_visible("loads_frames", True)
            assert actor.GetVisibility()
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_zero_intensity_line_load_contributes_no_actor(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_loads([self._line(val_a=0.0, val_b=0.0)], size=1.0)
            assert renderer.actors("loads_frames") == []
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_render_loads_draws_value_labels_when_asked(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        line = self._line()
        line.value_label = "10 kN/m"
        point = self._point()
        point.value_label = "-50 kN"

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_loads([line, point], size=1.0, show_values=True)
            # The glyph plus its text label, per owner category.
            assert len(renderer.actors("loads_frames")) == 2  # flag + label
            assert len(renderer.actors("loads_nodes")) == 2  # arrow + label
        finally:
            renderer.clear()
            renderer.plotter.close()

    def _capture_label_points(self, loads):
        """Render *loads* with value labels and return every anchor point passed
        to ``pyvista.Plotter.add_point_labels``, in call order."""
        from unittest.mock import patch

        import pyvista as pv

        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        captured: list[np.ndarray] = []
        real = pv.Plotter.add_point_labels

        def _spy(self, points, labels, *args, **kwargs):
            captured.append(np.asarray(points, dtype=float))
            return real(self, points, labels, *args, **kwargs)

        renderer = PyVistaRenderer(off_screen=True)
        try:
            with patch.object(pv.Plotter, "add_point_labels", _spy):
                renderer.render_loads(loads, size=1.0, show_values=True)
        finally:
            renderer.clear()
            renderer.plotter.close()
        return np.vstack(captured) if captured else np.empty((0, 3))

    def test_trapezoidal_line_value_label_hugs_the_peak_corner(self):
        # Peak (12) sits at the b end; the label must sit at that corner, not
        # float detached above the midpoint of the sloped flag edge.
        line = self._line(val_a=4.0, val_b=12.0)
        line.value_label = "4 kN/m → 12 kN/m"

        pts = self._capture_label_points([line])

        assert pts.shape == (1, 3)
        assert pts[0][0] == pytest.approx(4.0)  # the b end, not x == 2
        assert pts[0][1] == pytest.approx(0.0)
        assert pts[0][2] == pytest.approx(1.0 + 0.1)  # peak height + gap

    def test_uniform_line_value_label_centres_over_the_flag(self):
        # A uniform load has no dominant end — the label stays centred over the
        # top edge, just above it.
        line = self._line(val_a=10.0, val_b=10.0)
        line.value_label = "10 kN/m"

        pts = self._capture_label_points([line])

        assert pts.shape == (1, 3)
        assert pts[0][0] == pytest.approx(2.0)  # the span midpoint
        assert pts[0][1] == pytest.approx(0.0)
        assert pts[0][2] == pytest.approx(1.0 + 0.1)  # peak height + gap

    def test_render_loads_skips_value_labels_by_default(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        line = self._line()
        line.value_label = "10 kN/m"

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_loads([line], size=1.0)
            assert len(renderer.actors("loads_frames")) == 1  # the flag only
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_render_loads_draws_area_arrows_by_default(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_loads([self._area()], size=1.0)
            assert len(renderer.actors("loads_shells")) == 1  # one merged arrow mesh
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_render_loads_draws_area_extrusion_when_asked(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_loads([self._area()], size=1.0, area_style="extrusion")
            assert len(renderer.actors("loads_shells")) == 1  # one prism mesh
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_render_shells_recolours_by_load_scalar_field(self):
        from fea_toolkit.plotting.renderers.base import ShellGeom
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            shell = ShellGeom(
                area_id="A1",
                section="SLAB",
                vertices=np.array(
                    [[0.0, 0.0, 0.0], [4.0, 0.0, 0.0], [4.0, 4.0, 0.0], [0.0, 4.0, 0.0]],
                    dtype=float,
                ),
            )
            renderer.render_shells([shell], {"SLAB": (0.5, 0.5, 0.5)}, scalar_field={"A1": 5.0})
            # Recoloured in place — one shell actor, no separate overlay.
            assert len(renderer.actors("shells")) == 1
            assert renderer.actors("load_colours") == []
        finally:
            renderer.clear()
            renderer.plotter.close()


class TestNodeMarkersAndSelection:
    """What marks a restrained node, and what marks a selected element.

    The two have to be distinguishable at a glance: a restrained node is a little
    larger and green, a *selected* node is a blue sphere of a fixed, larger size
    drawn over it, and a selected area element is outlined.
    """

    @staticmethod
    def _viewer(*, restraints=None, **kwargs):
        """A viewer over the one-quad model, with *restraints* assigned."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry
        from fea_toolkit.model.sap_data import Restraint
        from fea_toolkit.plotting.viewer import ModelViewer

        model = mesh_model_from_geometry(_quad_geometry())
        if restraints:
            model.restraints = {node_id: Restraint(dofs) for node_id, dofs in restraints.items()}
        viewer = ModelViewer(mesh_model=model, backend="pyvista", off_screen=True)
        viewer.show_model(show_shells=False, **kwargs)
        return viewer

    def test_a_restrained_node_is_marked_green_and_a_little_larger(self):
        """Without counting arrows, a support should read from the node dots."""
        viewer = self._viewer(restraints={"1": [1, 0, 0, 0, 0, 0]})
        try:
            cloud, marker = viewer._backend.actors("nodes")
            # The full cloud stays whole and pickable — that is the point.
            assert cloud.mapper.dataset.n_points == 4
            assert marker.mapper.dataset.n_points == 1
            # VTK keeps colours at 8-bit precision, hence the tolerance.
            assert cloud.GetProperty().GetColor() == pytest.approx((0.3, 0.3, 0.3), abs=0.01)
            assert marker.GetProperty().GetColor() == pytest.approx((0.15, 0.65, 0.25), abs=0.01)
            assert marker.GetProperty().GetPointSize() > cloud.GetProperty().GetPointSize()
        finally:
            viewer._backend.plotter.close()

    def test_the_support_marker_is_not_pickable(self):
        """A pick reports an index into the actor it hit.

        So the marker is decoration over the one pickable cloud: a second
        *pickable* node layer would shift that index away from the selection
        index, and a click on a restrained node would select the wrong one
        (``tests/test_picking.py::test_node_priority_wins_at_a_joint`` caught
        exactly that when the cloud was briefly split in two).
        """
        viewer = self._viewer(restraints={"1": [1, 0, 0, 0, 0, 0]})
        try:
            cloud, marker = viewer._backend.actors("nodes")
            assert cloud.GetPickable()
            assert not marker.GetPickable()
        finally:
            viewer._backend.plotter.close()

    def test_the_restrained_marker_stays_under_the_selection_overlay(self):
        """A *selected* node is a 15 px blue sphere — green must not reach it."""
        viewer = self._viewer(restraints={"1": [1, 1, 1, 0, 0, 0]})
        try:
            marker = viewer._backend.actors("nodes")[1]
            assert marker.GetProperty().GetPointSize() < 15
        finally:
            viewer._backend.plotter.close()

    def test_an_unrestrained_model_draws_one_node_cloud(self):
        """No supports, no split — and nothing to be misread as one."""
        viewer = self._viewer()
        try:
            assert len(viewer._backend.actors("nodes")) == 1
        finally:
            viewer._backend.plotter.close()

    def test_the_support_glyphs_stay_a_small_fraction_of_the_model(self):
        """Tuned down once already: pin the band, not one value."""
        viewer = self._viewer(restraints={"1": [1, 1, 1, 0, 0, 0]})
        try:
            diagonal = viewer._model_diagonal()
            assert 0.03 * diagonal < viewer.restraint_size() < 0.05 * diagonal
        finally:
            viewer._backend.plotter.close()

    def test_the_restraint_size_cap_is_500mm_in_model_units(self):
        """The glyph's maximum is a fixed real-world size, converted per unit."""
        viewer = self._viewer(restraints={"1": [1, 0, 0, 0, 0, 0]})
        try:
            viewer._model.units = {"F": "N", "L": "m", "T": "C"}
            assert viewer._restraint_size_cap() == pytest.approx(0.5)
            viewer._model.units = {"F": "N", "L": "mm", "T": "C"}
            assert viewer._restraint_size_cap() == pytest.approx(500.0)
        finally:
            viewer._backend.plotter.close()

    def test_restraint_size_is_capped_at_500mm_for_a_large_model(self):
        """4 % of a 100 m model would be ~4 m; the cap keeps it at 500 mm."""
        from fea_toolkit.io.results_repository import mesh_model_from_geometry
        from fea_toolkit.plotting.viewer import ModelViewer

        geometry = _quad_geometry()
        geometry["node_x"] = np.array([0.0, 100.0, 100.0, 0.0])
        geometry["node_y"] = np.array([0.0, 0.0, 50.0, 50.0])
        viewer = ModelViewer(
            mesh_model=mesh_model_from_geometry(geometry), backend="pyvista", off_screen=True
        )
        try:
            viewer.show_model(show_shells=False)
            assert viewer.restraint_size() == pytest.approx(0.5)
        finally:
            viewer._backend.plotter.close()

    def test_a_selected_shell_is_a_slab_straddling_it(self):
        """A volume, so it cannot z-fight or be washed out by translucency.

        The previous attempt outlined a coincident translucent fill: against the
        default 70 % shells the fill survived but the outline did not, and the
        whole cue was invisible once the pick resolved to the wrong element.
        """
        from fea_toolkit.plotting.renderers.base import HighlightDef
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_highlights(
                [HighlightDef(area_ids=["1"], shells=[_shell()], color=(1.0, 0.45, 0.0))]
            )
            (slab,) = renderer.actors("highlights")  # one actor, not a fill + outline
            mesh = slab.mapper.dataset
            assert mesh.n_points == 8
            assert mesh.bounds[4] < 0.0 < mesh.bounds[5]
            # 50 %: the unified translucent selection cue — reads as "selected"
            # over any section colour while still showing what it covers.
            assert slab.GetProperty().GetOpacity() == pytest.approx(0.5)
            assert slab.GetProperty().GetColor() == pytest.approx((1.0, 0.45, 0.0), abs=0.01)
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_highlighted_frame_stays_a_single_actor(self):
        """The outline is an area-element affair — frames already get a tube."""
        from fea_toolkit.plotting.renderers.base import HighlightDef
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_highlights(
                [HighlightDef(frame_ids=["1"], frames=[_frame()], color=(1.0, 0.45, 0.0))]
            )
            assert len(renderer.actors("highlights")) == 1
        finally:
            renderer.clear()
            renderer.plotter.close()


class TestRenderDeformedReplaces:
    """``PyVistaRenderer.render_deformed`` replaces, never stacks, its overlay.

    The mode-shape animation redraws the deformed shape every tick at a new
    amplitude; if each redraw left its predecessor on screen the successive
    shapes would draw over one another (the bug this guards against).
    """

    def test_a_second_call_replaces_the_previous_overlay(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            disp = {"1": np.array([0.0, 0.0, 0.0]), "2": np.array([1.0, 0.0, 0.0])}
            renderer.render_deformed([_frame()], disp, scale=1.0)
            renderer.render_deformed([_frame()], disp, scale=2.0)

            actors = renderer.actors("deformed")
            assert len(actors) == 1, "the previous deformed shape was left on screen"
            points = np.asarray(actors[0].mapper.dataset.points, dtype=float)
            # Tip node (node 2) displaced 1.0 in X, scaled ×2 → x = 2.0.
            assert points[1][0] == pytest.approx(2.0)
        finally:
            renderer.clear()
            renderer.plotter.close()


class TestRenderDeformedShells:
    """``PyVistaRenderer.render_deformed`` displaces shell faces with their nodes.

    The static/RS deformed shape must move shells alongside frames; a shell's
    vertices are keyed to the nodes they sit on, so each corner takes the
    displacement of its own node.
    """

    def _deformable_shell(self, node_ids=("1", "2", "3", "4")):
        from fea_toolkit.plotting.renderers.base import ShellGeom

        return ShellGeom(
            area_id="A1",
            section="SLAB",
            vertices=np.array(
                [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [2.0, 1.0, 0.0], [0.0, 1.0, 0.0]],
                dtype=float,
            ),
            node_ids=node_ids,
        )

    def test_a_shell_deforms_with_its_nodes(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            disp = {
                "1": np.array([0.0, 0.0, 0.0]),
                "2": np.array([1.0, 0.0, 0.0]),
                "3": np.array([1.0, 1.0, 0.0]),
                "4": np.array([0.0, 1.0, 0.0]),
            }
            renderer.render_deformed([], disp, scale=1.0, shells=[self._deformable_shell()])
            points = np.asarray(renderer.actors("deformed")[0].mapper.dataset.points, dtype=float)
            # Corner 1 (node "1") is fixed; corner 2 (node "2") is (2,0,0) + (1,0,0).
            assert points[0] == pytest.approx([0.0, 0.0, 0.0])
            assert points[1] == pytest.approx([3.0, 0.0, 0.0])
            assert points[2] == pytest.approx([3.0, 2.0, 0.0])
            assert points[3] == pytest.approx([0.0, 2.0, 0.0])
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_shell_without_node_ids_stays_put(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            renderer.render_deformed(
                [],
                {"1": np.array([9.0, 9.0, 9.0])},
                scale=1.0,
                shells=[self._deformable_shell(node_ids=())],
            )
            points = np.asarray(renderer.actors("deformed")[0].mapper.dataset.points, dtype=float)
            # No node ids → no displacement applied, whatever the field says.
            assert points[1] == pytest.approx([2.0, 0.0, 0.0])
        finally:
            renderer.clear()
            renderer.plotter.close()

    def test_a_second_call_replaces_the_shell_overlay(self):
        from fea_toolkit.plotting.renderers.pyvista import PyVistaRenderer

        renderer = PyVistaRenderer(off_screen=True)
        try:
            disp = {
                "1": np.zeros(3),
                "2": np.array([1.0, 0.0, 0.0]),
                "3": np.array([1.0, 1.0, 0.0]),
                "4": np.array([0.0, 1.0, 0.0]),
            }
            renderer.render_deformed([], disp, scale=1.0, shells=[self._deformable_shell()])
            renderer.render_deformed([], disp, scale=2.0, shells=[self._deformable_shell()])

            actors = renderer.actors("deformed")
            assert len(actors) == 1, "the previous deformed shell was left on screen"
            points = np.asarray(actors[0].mapper.dataset.points, dtype=float)
            assert points[1][0] == pytest.approx(4.0)  # (2,0,0) + (1,0,0) × 2
        finally:
            renderer.clear()
            renderer.plotter.close()


class TestSectionPaletteFromAssignments:
    """The section palette must include assignment names, not just definitions.

    A results archive's display model carries section *names* on its element
    assignments but an empty ``sections`` dict; without the union the whole
    model renders grey.
    """

    def test_names_include_assignments_when_sections_is_empty(self):
        from types import SimpleNamespace

        from fea_toolkit.plotting.viewer import _section_names

        model = SimpleNamespace(
            sections={},
            frame_assignments={"1": "COL-300", "2": "BEAM-500"},
            area_assignments={"A1": "SLAB-150"},
        )
        assert _section_names(model) == {"COL-300", "BEAM-500", "SLAB-150"}

    def test_names_discard_none_and_empty_assignments(self):
        """A split child of an unassigned frame carries ``None``/``""``, not a name.

        The Preprocessor records a split child of a frame with no section
        assignment as ``""``, and historically as ``None``; neither is a section
        name, so the palette must skip them rather than let ``sorted`` raise
        ``TypeError`` comparing ``None`` to ``str``.
        """
        from types import SimpleNamespace

        from fea_toolkit.plotting.viewer import _section_names

        model = SimpleNamespace(
            sections={},
            frame_assignments={"1": "COL-300", "2": None, "3": ""},
            area_assignments={"A1": "SLAB-150", "A2": None},
        )
        assert _section_names(model) == {"COL-300", "SLAB-150"}

    def test_palette_colours_every_name(self):
        from fea_toolkit.plotting.viewer import _section_palette

        colors = _section_palette(["COL-300", "BEAM-500", "SLAB-150"])
        assert set(colors) == {"COL-300", "BEAM-500", "SLAB-150"}
        # Every name maps to a palette colour — none falls back to grey.
        assert all(color != (0.5, 0.5, 0.5) for color in colors.values())
