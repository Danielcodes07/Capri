"""Edge glow: state machine, entry sweep, waves, and that the centre of the screen is never painted."""
import numpy as np
import pytest

from assistant import edge_pulse as ep


def run(model, seconds, dt=1 / 60):
    for _ in range(round(seconds / dt)):
        model.step(dt)


def test_opening_settles_into_listening_then_fades_to_idle_after_the_hold():
    model = ep.GlowModel()
    model.set_state("opening", linger_s=1.0)
    run(model, 0.4)
    assert model.state == "listening" and model.look.intensity > 0.5
    run(model, 0.7)
    assert model.state in ("closing", "idle")
    run(model, 1.0)
    assert model.state == "idle" and model.look.intensity == 0.0


def test_a_new_state_cancels_the_opening_fade():
    model = ep.GlowModel()
    model.set_state("opening", linger_s=0.5)
    model.set_state("thinking")
    run(model, 2.0)
    assert model.state == "thinking" and model.look.intensity > 0.7


def test_closing_fades_out_within_300_ms():
    model = ep.GlowModel()
    model.set_state("listening")
    run(model, 1.0)
    model.set_state("closing")
    run(model, 0.3)
    assert model.state == "idle"


def test_reset_hides_at_once():
    model = ep.GlowModel()
    model.set_state("speaking")
    run(model, 0.5)
    model.reset()
    assert model.state == "idle" and model.look == ep.LOOKS["idle"] and model.audio == 0.0


def test_speed_change_does_not_jump_the_colours():
    model = ep.GlowModel()
    model.set_state("listening")
    run(model, 20.0)  # long enough that speed x time would whip round many turns on a speed change
    before = model.spin_phase
    model.set_state("thinking")
    model.step(1 / 60)
    assert abs(model.spin_phase - before) < 0.02


def test_voice_level_is_smoothed_and_only_used_while_listening():
    model = ep.GlowModel()
    model.set_state("listening")
    run(model, 1.0)
    model.set_audio_level(1.0)
    model.step(1 / 60)
    assert 0.0 < model.audio < 0.3  # one spike does not jump the glow
    run(model, 0.5)
    loud = model.frame_look()
    assert model.audio > 0.9 and loud.bloom_px > model.look.bloom_px
    model.set_state("thinking")
    assert model.frame_look().amp == pytest.approx(model.look.amp)


def test_sweep_spreads_both_ways_from_the_origin():
    u = np.array([0.75, 0.70, 0.80, 0.25])
    early = ep.reveal(u, 0.75, 0.2)
    assert early[0] == 1.0 and early[3] == 0.0
    assert early[1] == pytest.approx(early[2])
    assert np.all(ep.reveal(u, 0.75, 1.0) == 1.0)


def test_waves_stay_within_their_amplitude():
    u = np.linspace(0, 1, 500, endpoint=False)
    for t in (0.0, 1.7, 40.0):
        depth = ep.wave(u, t, 0.3)
        assert depth.min() >= 0.7 - 1e-9 and depth.max() <= 1.3 + 1e-9
    assert not np.allclose(ep.wave(u, 0.0, 0.3), ep.wave(u, 1.0, 0.3))  # they travel


def test_wave_crests_roll_one_way_round_the_edge():
    u = np.linspace(0, 0.25, 2000, endpoint=False)  # one swell
    crests = [u[np.argmax(ep.wave(u, t, 0.3))] for t in (0.0, 0.4, 0.8)]
    assert crests[0] < crests[1] < crests[2]  # the same way the colours turn


def test_the_opening_hold_rolls_faster_than_thinking():
    assert ep.LOOKS["opening"].flow > ep.LOOKS["thinking"].flow
    assert ep.LOOKS["listening"].flow > ep.LOOKS["thinking"].flow


def test_angles_count_counter_clockwise_from_three_oclock():
    assert ep.turns(1, 0) == pytest.approx(0.0)
    assert ep.turns(0, -1) == pytest.approx(0.25)  # screen y points down: up is a quarter turn
    assert ep.turns(0, 1) == pytest.approx(0.75)


def test_rounded_box_distance_is_zero_at_the_edge_and_grows_inward():
    assert ep.rounded_box_inside(0.0, 540.0, 1920, 1080, 160) == pytest.approx(0.0)
    assert ep.rounded_box_inside(50.0, 540.0, 1920, 1080, 160) == pytest.approx(50.0)
    assert ep.rounded_box_inside(0.0, 0.0, 1920, 1080, 160) == 0.0  # outside the rounded corner


def test_bloom_never_paints_the_centre_and_glows_at_the_edge():
    field = ep.BloomField(1280, 720)
    look = ep.Look(1.0, 130.0, 0.5, 0.2, 2.0, 0.0)  # about as deep as a loud voice makes it
    field.render(look, 0.3, 5.0, 0.75, 1.0)
    alpha = field.pixels[..., 3]
    h, w = alpha.shape
    assert alpha[h // 4: 3 * h // 4, w // 4: 3 * w // 4].max() == 0
    assert alpha[h // 2, 0] > 100 and alpha[0, w // 2] > 100
