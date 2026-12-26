from assistant.voice import SpeechGate

# Room noise measured on the development laptop (RMS per 0.1 s block).
ROOM_NOISE = [0.0115, 0.0125, 0.0177, 0.0209, 0.0217, 0.0133, 0.0187, 0.0133, 0.0123, 0.0198,
              0.0165, 0.0154, 0.0172, 0.0146, 0.0156, 0.0137, 0.0171, 0.0148, 0.0238, 0.0142,
              0.0209, 0.0147, 0.0267, 0.0187]


def test_room_noise_is_not_speech_once_the_floor_is_known():
    gate = SpeechGate()
    flagged = [gate.is_speech(level) for level in ROOM_NOISE]
    assert not any(flagged[3:])


def test_speech_well_above_the_noise_floor_is_detected():
    gate = SpeechGate()
    for level in ROOM_NOISE:
        gate.is_speech(level)
    assert gate.is_speech(0.08)
    assert gate.is_speech(0.2)


def test_noise_after_speech_counts_as_silence_again():
    gate = SpeechGate()
    for level in ROOM_NOISE[:10] + [0.15] * 15:
        gate.is_speech(level)
    assert not gate.is_speech(0.02)
