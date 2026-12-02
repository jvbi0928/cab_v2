import math
import pytest
from tools.study_s02_shape_adjustment import imperfection


def plane():
    return [[i / 80. - .5, 1.5 - j / 80., 1e-8 * j / 80.] for j in range(81) for i in range(81)]


def test_zero_imperfection_keeps_exact_planar_geometry_and_input():
    points = plane()
    changed = imperfection(points, 0.)
    assert changed == points and changed is not points
    changed[1][0] = 9
    assert points[1][0] != 9


def test_small_imperfection_is_bounded_preserves_pins_and_in_plane_coordinates():
    points = plane()
    changed = imperfection(points, .001)
    assert changed[0] == points[0] and changed[80] == points[80]
    assert all(a[:2] == b[:2] for a, b in zip(points, changed))
    offsets = [b[2] - a[2] for a, b in zip(points, changed)]
    assert math.isclose(max(offsets), .001) and math.isclose(min(offsets), -.001)


@pytest.mark.parametrize('amplitude', [-.001, .003, float('nan'), float('inf')])
def test_unbounded_or_nonfinite_initial_changes_rejected(amplitude):
    with pytest.raises(ValueError):
        imperfection(plane(), amplitude)
