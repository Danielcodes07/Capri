"""Liquid glass: capsule geometry, water ripples, and that the panel really bends what is behind it."""
import numpy as np

from assistant import glass


def white_with_black_panel(w=400, h=300, panel=(100, 100, 200, 80)):
    image = np.full((h, w, 3), 255, dtype=np.uint8)
    x, y, pw, ph = panel
    image[y:y + ph, x:x + pw] = 0
    return image


def test_capsule_depth_is_positive_inside_zero_at_edge_negative_outside():
    depth = glass.capsule_depth(200, 80, 40)
    assert abs(depth[40, 100] - 40) < 1
    assert abs(depth[40, 0]) < 1.5
    assert depth[0, 0] < 0  # the square corner lies outside the round end


def test_rim_normals_point_outward_and_rim_weight_fades_inward():
    nx, ny, weight = glass.rim_field(200, 80, 40, band=20)
    assert nx[40, 1] < -0.9 and nx[40, 198] > 0.9
    assert ny[1, 100] < -0.9 and ny[78, 100] > 0.9
    assert weight[40, 1] > 0.8
    assert weight[40, 100] == 0.0


def test_ripples_are_bounded_and_move_over_time():
    sx0, sy0, crest0 = glass.ripple_field(120, 60, (0, 0), 0.0)
    sx1, _, _ = glass.ripple_field(120, 60, (0, 0), 0.5)
    for field in (sx0, sy0, crest0):
        assert np.abs(field).max() <= 1.0 + 1e-5
    assert np.abs(sx1 - sx0).max() > 0.05


def test_water_stays_put_when_the_popup_moves():
    a, _, _ = glass.ripple_field(120, 60, (0, 0), 1.0, step=1)
    b, _, _ = glass.ripple_field(120, 60, (20, 0), 1.0, step=1)
    assert np.allclose(a[:, 20:], b[:, :-20], atol=1e-4)


def test_water_moves_while_stirred_then_settles_to_still():
    assert glass.water_energy(0.0, 4.0, 2.5) == 1.0
    assert glass.water_energy(4.0, 4.0, 2.5) == 1.0
    assert 0.0 < glass.water_energy(5.25, 4.0, 2.5) < 1.0
    assert glass.water_energy(6.5, 4.0, 2.5) == 0.0
    assert glass.water_energy(60.0, 4.0, 2.5) == 0.0


def test_calm_water_bends_less_than_stirred_water():
    rng = np.random.default_rng(7)
    g = glass.LiquidGlass()
    g.set_backdrop((rng.random((400, 600, 3)) * 255).astype(np.uint8), scale=1.0)
    flat = g.render(100, 100, 300, 120, 60, 0.3, strength=0.0).astype(int)
    calm = g.render(100, 100, 300, 120, 60, 0.3, strength=0.45).astype(int)
    full = g.render(100, 100, 300, 120, 60, 0.3, strength=1.0).astype(int)
    assert 0 < np.abs(calm - flat).mean() < np.abs(full - flat).mean()


def test_no_backdrop_means_no_glass():
    g = glass.LiquidGlass()
    assert not g.ready
    assert g.render(0, 0, 100, 40, 20, 0.0) is None


def test_render_size_is_half_resolution_of_the_physical_panel():
    g = glass.LiquidGlass()
    g.set_backdrop(np.zeros((600, 800, 3), dtype=np.uint8), scale=1.5)
    out = g.render(10, 10, 200, 60, 30, 0.0)
    assert out.shape == (round(60 * 1.5 * glass.RENDER_SCALE), round(200 * 1.5 * glass.RENDER_SCALE), 3)
    assert out.dtype == np.uint8


def test_rim_shows_what_is_outside_the_panel_and_the_core_stays_dark():
    g = glass.LiquidGlass()
    g.set_backdrop(white_with_black_panel(), scale=1.0)
    out = g.render(100, 100, 200, 80, 40, 0.0).astype(float).mean(axis=2)
    h, w = out.shape
    assert out[h // 2, w // 2] < 15            # middle: only the black behind the panel, tinted
    assert out[h // 2, 1] > 60                 # left rim: bends in the white from outside
    assert out[1, w // 2] > 60                 # top rim too


def test_text_stays_readable_over_a_white_screen():
    g = glass.LiquidGlass()
    g.set_backdrop(np.full((400, 600, 3), 255, dtype=np.uint8), scale=1.0)
    out = g.render(100, 100, 300, 120, 60, 0.3).astype(float)
    h, w = out.shape[:2]
    core = out[h // 4: 3 * h // 4, w // 4: 3 * w // 4]
    assert core.max() < 110  # light text needs a dark enough panel even over white


def test_glass_moves_like_water_between_frames():
    rng = np.random.default_rng(1042)
    scene = (rng.random((400, 600, 3)) * 255).astype(np.uint8)
    g = glass.LiquidGlass()
    g.set_backdrop(scene, scale=1.0)
    a = g.render(100, 100, 300, 120, 60, 0.0).astype(int)
    b = g.render(100, 100, 300, 120, 60, 0.4).astype(int)
    assert np.abs(a - b).mean() > 1.0
