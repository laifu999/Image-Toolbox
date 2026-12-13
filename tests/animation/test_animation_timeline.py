import pytest
from app.animation.timeline_state import TimelineState


@pytest.fixture
def state(qapp):
    yield_state = TimelineState()
    yield yield_state
    yield_state.pause()


@pytest.mark.parametrize("duration", [1, 2, 15, 12345, 36 * 3600000, 1000 * 3600000])
def test_strict_nonempty_source_bounds(state, duration):
    state.set_source(duration, 29.97, 1, True)
    assert (state.start, state.end) == (0, duration)
    state.set_start(duration + 100)
    assert state.start == duration - 1
    state.set_end(-100)
    assert 0 <= state.start < state.end <= duration
    state.set_trim(-100, duration + 100)
    assert (state.start, state.end) == (0, duration)
    state.set_trim(duration, 0)
    assert state.selected_duration == 1
    state.reset_range()
    assert state.selected_duration == duration


@pytest.mark.parametrize("selected", [False, True])
@pytest.mark.parametrize("loop", [False, True])
def test_preview_range_and_loop_end_behavior(state, selected, loop):
    state.set_source(10000, 30, 300, True)
    state.set_trim(2000, 4000)
    state.set_play_selected(selected)
    state.set_loop_preview(loop)
    start, end = state.preview_range
    state.set_position(end - 50)
    state.toggle_play()
    state.timer.stop()
    state.advance(150)
    assert (state.start, state.end) == (2000, 4000)
    if loop:
        assert state.position == start + 100
        assert state.playing
    else:
        assert state.position == end
        assert not state.playing
    state.pause()
    old = state.position
    state.advance(1000)
    assert state.position == old


@pytest.mark.parametrize("position", [0, 1999, 2000, 3999, 4000, 5000, 10000])
def test_selected_playback_start_inside_outside_and_end(state, position):
    state.set_source(10000, 30, 300, True)
    state.set_trim(2000, 4000)
    state.set_play_selected(True)
    state.set_position(position)
    state.toggle_play()
    state.timer.stop()
    assert state.position == (position if 2000 <= position < 4000 else 2000)
    state.pause()


def test_full_preview_ignores_trim_and_resumes_from_source_end(state):
    state.set_source(10000, 30, 300, True)
    state.set_trim(2000, 4000)
    state.set_loop_preview(False)
    state.set_position(5000)
    state.toggle_play()
    state.timer.stop()
    state.advance(100)
    assert state.position == 5100
    state.pause()
    state.set_position(10000)
    state.toggle_play()
    state.timer.stop()
    assert state.position == 0
    state.pause()


def test_speed_fractional_time_and_short_loop(state):
    state.set_source(1, 60, 1, True)
    state.set_speed(.25)
    state.toggle_play()
    state.timer.stop()
    state.advance(1)
    assert state.position == 0
    state.advance(3)
    assert state.position == 0 and state.playing
    state.set_loop_preview(False)
    state.advance(4)
    assert state.position == 1 and not state.playing


def test_zoom_anchor_pan_fit_and_source_time_independence(state):
    state.set_source(60000, 60, 3600, True)
    state.set_trim(12000, 42000)
    state.set_position(10000)
    source_times = (state.start, state.end, state.position)
    state.zoom_by(2, .75)
    assert state.visible_start + state.visible_span * .75 == 45000
    assert state.zoom == 2
    state.pan(1e20)
    assert state.visible_end == state.duration
    state.pan(-1e20)
    assert state.visible_start == 0
    state.zoom_by(1e20)
    assert state.visible_span == 1
    state.fit()
    assert (state.visible_start, state.visible_end, state.zoom) == (0, 60000, 1)
    assert (state.start, state.end, state.position) == source_times


def test_source_change_clears_source_specific_state_and_stops_play(state):
    state.set_source(12345, 29.97, 370, True)
    state.set_trim(2000, 10000)
    state.zoom_by(4)
    state.toggle_play()
    state.set_source()
    assert not state.playing and not state.timer.isActive()
    assert (state.duration, state.position, state.start, state.end, state.visible_span) == (0, 0, 0, 0, 0)
    assert not state.loaded and not state.simulated
