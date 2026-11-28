"""P50 Option 1 auto-gating: `span_load_subdivision_needed`."""

from fea_toolkit.opensees.preprocessor import span_load_subdivision_needed


def test_dispbeamcolumn_needs_subdivision():
    assert span_load_subdivision_needed({"element_type": "dispBeamColumn"}) is True


def test_elastic_and_force_beam_do_not_need_subdivision():
    assert span_load_subdivision_needed({"element_type": "elasticBeamColumn"}) is False
    assert span_load_subdivision_needed({"element_type": "forceBeamColumn"}) is False
    assert span_load_subdivision_needed({"element_type": "nonlinearBeamColumn"}) is False


def test_fiber_rebuild_defaults_to_subdivision():
    # `create_fiber_sections` triggers the builder's dispBeamColumn rebuild.
    assert span_load_subdivision_needed({"create_fiber_sections": True}) is True


def test_explicit_force_fiber_element_opts_out():
    assert (
        span_load_subdivision_needed(
            {"create_fiber_sections": True, "fiber_element_type": "forceBeamColumn"}
        )
        is False
    )
    assert (
        span_load_subdivision_needed(
            {"create_fiber_sections": True, "element_type": "forceBeamColumn"}
        )
        is False
    )


def test_explicit_fiber_element_type_wins():
    assert span_load_subdivision_needed({"fiber_element_type": "dispBeamColumn"}) is True
    assert span_load_subdivision_needed({"fiber_element_type": "nonlinearBeamColumn"}) is False
