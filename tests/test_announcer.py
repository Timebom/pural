import threading
import time

import numpy as np
import pytest

from assistant.announcer import Announcer, AudioGate
from assistant.wakeword import wait_for_wakeword


def test_announcer_drains_in_order_and_empties():
    a = Announcer()
    assert not a.pending() and a.drain() == []
    a.post("one")
    a.post("two")
    assert a.pending() and a.drain() == ["one", "two"]
    assert not a.pending()


def test_gate_speaks_immediately_when_the_mic_is_idle():
    spoken, announcer = [], Announcer()
    AudioGate(spoken.append, announcer).deliver("hello")
    assert spoken == ["hello"] and not announcer.pending()


def test_gate_defers_while_recording():
    spoken, announcer = [], Announcer()
    gate = AudioGate(spoken.append, announcer)
    with gate.recording():
        gate.deliver("later")
    assert spoken == [] and announcer.drain() == ["later"]


def test_recording_waits_for_a_message_that_is_being_spoken():
    started, spoken = threading.Event(), []

    def slow_speak(message):
        started.set()
        time.sleep(0.2)
        spoken.append(message)

    gate = AudioGate(slow_speak, Announcer())
    thread = threading.Thread(target=gate.deliver, args=("long one",))
    thread.start()
    assert started.wait(timeout=2)
    with gate.recording():                         # entering blocks until the speech is over
        assert spoken == ["long one"]
    thread.join()


def test_a_failing_speaker_does_not_break_the_gate():
    def broken(message):
        raise OSError("no audio device")

    spoken, announcer = [], Announcer()
    gate = AudioGate(broken, announcer)
    gate.deliver("lost")                           # must not raise
    with pytest.raises(ValueError):
        with gate.recording():
            raise ValueError("recording crashed")
    gate._speak = spoken.append
    gate.deliver("works again")                    # the flag was reset by the finally block
    assert spoken == ["works again"] and not announcer.pending()


class NeverWakes:
    def detect(self, frame):
        return False


def frames(n):
    return iter([np.zeros(1280, np.float32)] * n)


def test_wait_for_wakeword_runs_to_the_end_of_the_stream():
    assert wait_for_wakeword(NeverWakes(), frames(5)) is False


def test_wait_for_wakeword_is_interrupted_by_an_announcement():
    a = Announcer()
    a.post("hi")
    source = frames(5)
    assert wait_for_wakeword(NeverWakes(), source, a.pending) is False
    assert len(list(source)) == 4                  # stopped after the first frame
