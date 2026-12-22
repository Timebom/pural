import pytest
from fakes import FakeBackend

from assistant.core.chain import ChainEngine
from assistant.core.conversation import Conversation
from assistant.core.dispatcher import Dispatcher
from assistant.core.llm_engine import LLMEngine
from assistant.core.rules import build_default_engine
from assistant.tools import chat, clock
from assistant.tools.timer import TimerManager


@pytest.fixture
def timers():
    manager = TimerManager(on_fire=lambda message: None)
    yield manager
    manager.cancel_all()


@pytest.fixture
def dispatcher(timers):
    d = Dispatcher()
    d.register("set_timer", timers.set_timer)
    d.register("get_time", clock.get_time)
    d.register("chat_reply", chat.chat_reply)
    return d


@pytest.fixture
def convo(dispatcher):
    return Conversation(build_default_engine(), dispatcher)


def test_follow_up_fills_the_missing_slot(convo):
    first = convo.respond("set a timer")
    assert (first.text, first.awaiting_answer) == ("For how long?", True)
    second = convo.respond("five minutes")
    assert (second.text, second.awaiting_answer) == ("Timer set for 5 minutes.", False)


def test_gives_up_after_two_bad_answers(convo):
    convo.respond("set a timer")
    assert convo.respond("banana").awaiting_answer
    final = convo.respond("banana")
    assert final.text == "Let's try that again later." and not final.awaiting_answer


@pytest.mark.parametrize("word", ["cancel", "never mind", "forget it", "stop"])
def test_cancel_words(convo, word):
    convo.respond("set a timer")
    assert convo.respond(word).text == "Okay, never mind."
    assert convo.respond("five minutes").text == "Sorry, I didn't catch that."   # nothing pending any more


def test_a_new_command_replaces_the_question(convo):
    convo.respond("set a timer")
    reply = convo.respond("what time is it")
    assert reply.text.startswith("It's ") and not reply.awaiting_answer


def test_unrecognised_text(convo):
    assert convo.respond("sing me a song").text == "Sorry, I didn't catch that."


def test_answers_never_reach_the_llm(dispatcher):
    backend = FakeBackend()
    rules = build_default_engine()
    convo = Conversation(ChainEngine(rules, LLMEngine(backend)), dispatcher, command_engine=rules)
    assert convo.respond("set a timer").awaiting_answer
    assert convo.respond("five minutes").text == "Timer set for 5 minutes."
    assert backend.calls == []                       # without command_engine, the LLM would see it


def test_open_questions_go_to_the_llm(dispatcher):
    backend = FakeBackend(answer="Paris.")
    rules = build_default_engine()
    convo = Conversation(ChainEngine(rules, LLMEngine(backend)), dispatcher, command_engine=rules)
    assert convo.respond("what is the capital of france").text == "Paris."
    assert len(backend.calls) == 2                   # one routing call, one chat call
