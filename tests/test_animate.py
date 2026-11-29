"""Smoke tests for the offline mode-shape GIF writer.

The writer renders PyVista frames, so these tests only assert that the public
API is wired and importable — the full render path is exercised by
``python examples/linear_workflow.py path/to/model.s2k --gif`` (a model path
must precede ``--gif``; ``--sample`` disables mode-shape extraction).
"""

import pytest


@pytest.mark.needs_pyvista
def test_save_mode_gif_is_importable():
    """The promoted writer is exposed on the public plotting API."""

    from fea_toolkit.plotting import save_mode_gif

    assert callable(save_mode_gif)
    assert save_mode_gif.__name__ == "save_mode_gif"
