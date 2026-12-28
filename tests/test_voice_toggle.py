"""Mic button: a second click stops recording at once; clicks while the speech is turned into text do nothing."""
from assistant import voice


class Sig:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in self.slots:
            slot(*args)


class FakeRecorder:
    made = []

    def __init__(self, language):
        self.transcript, self.failed, self.recorded, self.finished = Sig(), Sig(), Sig(), Sig()
        self.running = self.stopped = False
        FakeRecorder.made.append(self)

    def start(self):
        self.running = True

    def stop(self):
        self.stopped = True

    def isRunning(self):
        return self.running


class FakeButton:
    def __init__(self):
        self.active, self.hint = False, ""

    def set_active(self, on):
        self.active = on

    def set_hint(self, hint):
        self.hint = hint


class FakePopup:
    def __init__(self):
        self.mic_btn, self.status = FakeButton(), ""

    def set_status(self, text, error=False):
        self.status = text


def test_second_click_stops_recording_and_the_button_goes_back_at_once(monkeypatch):
    FakeRecorder.made.clear()
    monkeypatch.setattr(voice, "Recorder", FakeRecorder)
    popup = FakePopup()
    mic = voice.VoiceController(popup)
    mic.toggle()
    assert popup.mic_btn.active and popup.mic_btn.hint == "Stop recording"
    mic.toggle()
    recorder = FakeRecorder.made[0]
    assert recorder.stopped and not popup.mic_btn.active
    assert "text" in popup.status and popup.mic_btn.hint == "Speak your question"


def test_clicks_while_transcribing_do_not_restart_and_the_next_click_after_records_again(monkeypatch):
    FakeRecorder.made.clear()
    monkeypatch.setattr(voice, "Recorder", FakeRecorder)
    popup = FakePopup()
    mic = voice.VoiceController(popup)
    mic.toggle()
    FakeRecorder.made[0].recorded.emit()  # stopped by itself after a pause
    assert not popup.mic_btn.active
    mic.toggle()
    assert len(FakeRecorder.made) == 1 and not popup.mic_btn.active
    FakeRecorder.made[0].running = False
    FakeRecorder.made[0].finished.emit()
    mic.toggle()
    assert len(FakeRecorder.made) == 2 and popup.mic_btn.active
