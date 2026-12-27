import json
from pathlib import Path

import numpy as np
import pytest

from assistant.config import (
    IntentCNNSettings,
    LLMSettings,
    RemindersSettings,
    Settings,
    ToolsSettings,
)
from assistant.controller import AssistantController
from assistant.core.chain import ChainEngine
from assistant.core.cnn_engine import (
    CNNPrediction,
    MODEL_FORMAT_VERSION,
    NUM_TOKEN,
    PAD_TOKEN,
    PCT_TOKEN,
    SPECIAL_TOKENS,
    TIME_TOKEN,
    SessionFeedbackLog,
    TinyCNNEngine,
    default_bundled_model_path,
    dequantize_int8,
    load_quantized_npz,
    quantize_int8,
    save_quantized_npz,
    subword_buckets,
    tokenize,
)
from assistant.core.intents import CNN_LABELS, RULES_ONLY_INTENTS, UNKNOWN_INTENT
from assistant.core.rules import build_default_engine


# ---- Tokenization & subword hashing -----------------------------------------

def test_tokenize_normalizes_numbers_times_percents_and_math():
    assert tokenize("Wake me at 7:30 am!") == ["wake", "me", "at", TIME_TOKEN, "am"]
    assert tokenize("Set volume to 65%") == ["set", "volume", "to", PCT_TOKEN]
    assert tokenize("What's 12+34*2.5?") == ["what's", NUM_TOKEN, "+", NUM_TOKEN, "*", NUM_TOKEN]
    assert tokenize("don't forget please") == ["don't", "forget"]
    assert tokenize("   !!!   ") == []
    assert len(tokenize("word " * 40, max_len=10)) == 10


def test_subword_buckets_deterministic_and_skips_special_tokens():
    for special in (*SPECIAL_TOKENS, "+", "-", "*", "/"):
        assert subword_buckets(special, 512) == []

    b1 = subword_buckets("timer", 512)
    b2 = subword_buckets("timer", 512)
    assert b1 == b2
    assert len(b1) == 5 + 4  # "<timer>" has 5 trigrams and 4 quadgrams
    assert all(0 <= idx < 512 for idx in b1)


# ---- Quantization & .npz persistence ----------------------------------------

def test_quantize_dequantize_preserves_precision_and_zero_rows():
    rng = np.random.default_rng(0)
    w = rng.normal(0.0, 0.5, (16, 32)).astype(np.float32)
    w[3] = 0.0  # all-zero row must not divide by zero
    q, s = quantize_int8(w)
    assert q.dtype == np.int8 and s.dtype == np.float32
    restored = dequantize_int8(q, s)
    assert np.all(np.isfinite(restored))
    assert np.allclose(restored[3], 0.0)
    assert float(np.max(np.abs(w - restored))) < 0.02


def _write_synthetic_model(path: Path, *, target_label: str, temperature: float = 1.0) -> Path:
    """Create a tiny valid 38-class .npz archive biased cleanly toward target_label."""
    vocab = [*SPECIAL_TOKENS, "hello", "weather", "boston"]
    embed_dim = 4
    sub_buckets_n = 16
    num_filters = 4
    hidden_dim = 4
    num_classes = len(CNN_LABELS)

    emb_word = np.zeros((len(vocab), embed_dim), dtype=np.float32)
    emb_word[vocab.index("weather")] = [1.0, 0.5, 0.0, 0.0]
    emb_sub = np.zeros((sub_buckets_n, embed_dim), dtype=np.float32)

    convs = {
        k: (np.zeros((num_filters, k * embed_dim), dtype=np.float32), np.zeros(num_filters, dtype=np.float32))
        for k in (1, 2, 3)
    }
    convs[1][0][0, 0] = 1.0  # fires when feature 0 > 0

    fc1_w = np.zeros((hidden_dim, 3 * num_filters), dtype=np.float32)
    fc1_w[0, 0] = 1.0
    fc1_b = np.zeros(hidden_dim, dtype=np.float32)

    fc2_w = np.zeros((num_classes, hidden_dim), dtype=np.float32)
    fc2_b = np.full(num_classes, -2.0, dtype=np.float32)
    target_idx = CNN_LABELS.index(target_label)
    fc2_w[target_idx, 0] = 5.0
    fc2_b[target_idx] = 2.0

    return save_quantized_npz(
        path,
        labels=CNN_LABELS,
        vocab_list=vocab,
        sub_buckets=sub_buckets_n,
        kernel_sizes=(1, 2, 3),
        max_len=16,
        temperature=temperature,
        emb_word=emb_word,
        emb_sub=emb_sub,
        convs=convs,
        fc1_w=fc1_w,
        fc1_b=fc1_b,
        fc2_w=fc2_w,
        fc2_b=fc2_b,
    )


def test_synthetic_model_roundtrip_threshold_gating_and_unknown(tmp_path):
    model_path = _write_synthetic_model(tmp_path / "weather.npz", target_label="get_weather")
    engine = TinyCNNEngine.from_file(model_path, threshold=0.75)

    pred = engine.predict("weather in boston")
    assert pred.label == "get_weather"
    assert pred.confidence > 0.9

    intent = engine.parse("weather in boston")
    assert intent is not None
    assert intent.name == "get_weather"
    assert intent.slots == {"location": "boston"}

    # High threshold gates out lower-confidence predictions
    strict = TinyCNNEngine.from_file(model_path, threshold=0.999999)
    assert strict.parse("hello") is None

    # UNKNOWN_INTENT always yields None regardless of confidence
    unk_path = _write_synthetic_model(tmp_path / "unk.npz", target_label=UNKNOWN_INTENT)
    unk_engine = TinyCNNEngine.from_file(unk_path, threshold=0.1)
    assert unk_engine.predict("weather in boston").label == UNKNOWN_INTENT
    assert unk_engine.parse("weather in boston") is None


def test_npz_validation_rejects_power_intents_bad_version_and_wrong_labels(tmp_path):
    bad_labels = [*CNN_LABELS[:-1], "shutdown"]
    with pytest.raises(ValueError, match="power intents"):
        save_quantized_npz(
            tmp_path / "bad.npz",
            labels=bad_labels,
            vocab_list=list(SPECIAL_TOKENS),
            sub_buckets=8,
            kernel_sizes=(1,),
            max_len=8,
            temperature=1.0,
            emb_word=np.zeros((len(SPECIAL_TOKENS), 2), np.float32),
            emb_sub=np.zeros((8, 2), np.float32),
            convs={1: (np.zeros((2, 2), np.float32), np.zeros(2, np.float32))},
            fc1_w=np.zeros((2, 2), np.float32),
            fc1_b=np.zeros(2, np.float32),
            fc2_w=np.zeros((len(bad_labels), 2), np.float32),
            fc2_b=np.zeros(len(bad_labels), np.float32),
        )

    # Wrong format version
    bad_ver = tmp_path / "bad_ver.npz"
    np.savez_compressed(bad_ver, meta=np.array(json.dumps({"version": MODEL_FORMAT_VERSION + 99})))
    with pytest.raises(ValueError, match="unsupported intent CNN format version"):
        load_quantized_npz(bad_ver)

    # Mismatched labels
    bad_lbl = tmp_path / "bad_lbl.npz"
    np.savez_compressed(
        bad_lbl,
        meta=np.array(json.dumps({"version": MODEL_FORMAT_VERSION, "labels": ["get_time", "unknown"]})),
    )
    with pytest.raises(ValueError, match="label mismatch"):
        load_quantized_npz(bad_lbl)


# ---- Bundled <1 MB trained model tests --------------------------------------

@pytest.fixture(scope="module")
def bundled_cnn() -> TinyCNNEngine:
    path = default_bundled_model_path()
    assert path.is_file(), f"bundled intent_cnn.npz missing at {path}"
    assert path.stat().st_size < 1024 * 1024, f"model must be <1 MB, got {path.stat().st_size} bytes"
    return TinyCNNEngine.from_file(path, threshold=0.75)


@pytest.mark.parametrize("utterance, expected_intent, expected_slots", [
    ("bump the sound up a bit", "volume_up", {}),
    ("tone down the volume", "volume_down", {}),
    ("put the sound at 45 percent", "set_volume", {"level": "45"}),
    ("silence the audio", "mute_volume", {}),
    ("bring the audio back on unmute", "mute_volume", {"action": "unmute"}),
    ("multiply 14 by 6", "calculate", {"expression": "14 times 6"}),
    ("subtract 25 from 100", "calculate", {"expression": "100 minus 25"}),
    ("how chilly is it outside right now", "get_weather", {}),
    ("will there be rain in seattle tomorrow", "get_weather", {"location": "seattle", "day": "tomorrow"}),
    ("cheer me up with something hilarious", "tell_joke", {}),
    ("how hard is my processor working right now", "system_status", {"what": "cpu"}),
    ("buzz me at 6:45 in the morning", "set_alarm", {"when": "at 6:45 am"}),
    ("kill my ten minute timer", "cancel_timer", {"which": "ten minute"}),
    ("note down to email sarah at 3 pm", "set_reminder", {"text": "email sarah at 3 pm"}),
    ("got any meetings lined up for today", "get_calendar", {"when": "today"}),
    ("put some music on please", "play_music", {}),
    ("freeze playback for a second", "pause_music", {}),
    ("jump to the next track", "next_track", {}),
    ("replay that last tune", "previous_track", {}),
    ("name this song for me", "now_playing", {}),
    # Newly added v2 CNN tools (paraphrases missed by exact rules)
    ("fire up obsidian for me", "open_app", {"app": "obsidian"}),
    ("what's the meaning behind ephemeral", "define_word", {"word": "ephemeral"}),
    ("jot a quick note buy oat milk", "take_note", {"text": "buy oat milk"}),
    ("pull up my note list please", "list_notes", {}),
    ("discard my newest note", "delete_note", {"query": "last"}),
    ("hunt for my tax return pdf", "find_files", {"query": "tax return pdf"}),
    ("browse my desktop folder", "open_folder", {"folder": "desktop"}),
    ("peek at my clipboard text", "read_clipboard", {}),
    ("place hello retro world on my clipboard", "copy_text", {"text": "hello retro world"}),
    ("flush my clipboard clean", "clear_clipboard", {}),
    ("polish the writing in my clipboard", "clipboard_action", {"action": "rewrite"}),
    ("convert my clipboard into a quick note", "clipboard_action", {"action": "save_note"}),
])
def test_bundled_cnn_handles_natural_paraphrases_and_extracts_slots(
    bundled_cnn: TinyCNNEngine,
    utterance: str,
    expected_intent: str,
    expected_slots: dict[str, str],
):
    intent = bundled_cnn.parse(utterance)
    assert intent is not None, f"CNN rejected {utterance!r}: {bundled_cnn.predict(utterance)}"
    assert intent.name == expected_intent
    assert intent.slots == expected_slots
    assert intent.confidence >= bundled_cnn.threshold


@pytest.mark.parametrize("negative", [
    # Safety-critical power commands must NEVER be emitted by the CNN
    "shut down my computer",
    "power off this laptop",
    "suspend my pc",
    "hibernate this machine",
    # Hard-negative trivia & general chat
    "what causes monsoon rains in india",
    "explain how ddr5 memory works",
    "how do quartz clocks keep accurate time",
    "let's play hangman",
    "what is the volume of a cone",
    "good afternoon how are you",
    "summarize the theory of relativity",
    "twenty minutes",
    "tokyo",
    # Hard negatives for v2 CNN tools
    "what time does the museum open on sundays",
    "what is a half note in music theory",
    "where is mount fuji located",
    "how does the x11 clipboard selection protocol work",
    "fix the grammar in this sentence i am typing",
])
def test_bundled_cnn_rejects_power_commands_and_hard_negatives(
    bundled_cnn: TinyCNNEngine,
    negative: str,
):
    intent = bundled_cnn.parse(negative)
    assert intent is None, f"CNN falsely matched {negative!r} as {intent}"


# ---- ChainEngine & AssistantController end-to-end integration ---------------

def test_chain_engine_rules_first_then_cnn_and_power_stays_rules_only(bundled_cnn: TinyCNNEngine):
    rules = build_default_engine()
    chain = ChainEngine(rules, bundled_cnn)

    # Exact power command hits RuleEngine (never CNN)
    assert bundled_cnn.parse("shut down") is None
    power_intent = chain.parse("shut down")
    assert power_intent is not None and power_intent.name == "shutdown"
    assert power_intent.name in RULES_ONLY_INTENTS

    # Paraphrase missed by rules falls through to CNN
    assert rules.parse("multiply 14 by 6") is None
    math_intent = chain.parse("multiply 14 by 6")
    assert math_intent is not None
    assert math_intent.name == "calculate"
    assert math_intent.slots == {"expression": "14 times 6"}


def test_controller_mode_a_uses_cnn_and_respects_disable_or_missing_model(tmp_path):
    cfg = Settings(
        llm=LLMSettings(enabled=False),
        intent_cnn=IntentCNNSettings(enabled=True, threshold=0.75),
        tools=ToolsSettings(
            online=False,
            reminders=RemindersSettings(path=tmp_path / "rem.json"),
        ),
    )
    ctrl = AssistantController(cfg)
    try:
        # "multiply 14 by 6" is NOT matched by RuleEngine; Mode A resolves it via TinyCNNEngine -> calculator!
        reply = ctrl.handle_text("multiply 14 by 6", speak=False)
        assert "84" in reply.text
    finally:
        ctrl.close()

    # Disabled CNN falls back cleanly to rules-only
    cfg_off = cfg.model_copy(update={"intent_cnn": IntentCNNSettings(enabled=False)})
    ctrl_off = AssistantController(cfg_off)
    try:
        reply_off = ctrl_off.handle_text("multiply 14 by 6", speak=False)
        assert "didn't catch" in reply_off.text.lower()
    finally:
        ctrl_off.close()

    # Missing custom CNN path degrades gracefully without crashing
    cfg_missing = cfg.model_copy(
        update={"intent_cnn": IntentCNNSettings(enabled=True, path=tmp_path / "missing.npz")}
    )
    ctrl_missing = AssistantController(cfg_missing)
    try:
        assert "didn't catch" in ctrl_missing.handle_text("multiply 14 by 6", speak=False).text.lower()
        assert ctrl_missing.handle_text("what time is it", speak=False).text
    finally:
        ctrl_missing.close()


# ---- Session-scoped RAM feedback log ----------------------------------------

def test_session_feedback_log_records_only_misses_and_borderline_and_caps():
    fb = SessionFeedbackLog(max_entries=3, borderline_margin=0.10)

    # High-confidence hit (>= 0.85) is NOT logged
    confident = CNNPrediction("tell_joke", 0.96, (("tell_joke", 0.96), ("unknown", 0.02)))
    assert fb.record("cheer me up", confident, threshold=0.75, accepted=True) is None
    assert len(fb) == 0

    # Unknown, low_confidence, and borderline ARE logged
    unk = CNNPrediction(UNKNOWN_INTENT, 0.88, ((UNKNOWN_INTENT, 0.88), ("tell_joke", 0.05)))
    low = CNNPrediction("set_timer", 0.61, (("set_timer", 0.61), (UNKNOWN_INTENT, 0.30)))
    border = CNNPrediction("volume_up", 0.79, (("volume_up", 0.79), ("set_volume", 0.12)))

    assert fb.record("hello there", unk, threshold=0.75, accepted=False).reason == "unknown"
    assert fb.record("put some time on", low, threshold=0.75, accepted=False).reason == "low_confidence"
    assert fb.record("nudge audio up", border, threshold=0.75, accepted=True).reason == "borderline"
    assert [e.reason for e in fb.entries()] == ["unknown", "low_confidence", "borderline"]

    # Bounded ring buffer drops oldest when maxlen is exceeded
    fb.record("fourth vague phrase", unk, threshold=0.75, accepted=False)
    assert len(fb) == 3
    assert [e.text for e in fb.entries()] == ["put some time on", "nudge audio up", "fourth vague phrase"]

    assert fb.clear() == 3
    assert len(fb) == 0


def test_controller_feedback_is_off_by_default_and_wipes_on_close(tmp_path):
    # Default config keeps feedback_enabled=False (zero overhead for normal users)
    default_cfg = Settings(
        llm=LLMSettings(enabled=False),
        tools=ToolsSettings(online=False, reminders=RemindersSettings(path=tmp_path / "rem.json")),
    )
    assert default_cfg.intent_cnn.feedback_enabled is False
    ctrl_default = AssistantController(default_cfg)
    try:
        assert ctrl_default.cnn_feedback is None
    finally:
        ctrl_default.close()

    # Opt-in config captures missed/unknown CNN utterances and clears automatically on close()
    dev_cfg = default_cfg.model_copy(
        update={"intent_cnn": IntentCNNSettings(enabled=True, threshold=0.75, feedback_enabled=True)}
    )
    ctrl_dev = AssistantController(dev_cfg)
    assert ctrl_dev.cnn_feedback is not None
    ctrl_dev.handle_text("summarize the theory of relativity", speak=False)
    entries = ctrl_dev.cnn_feedback.entries()
    assert len(entries) == 1
    assert entries[0].text == "summarize the theory of relativity"
    assert entries[0].reason == "unknown"

    ctrl_dev.close()
    assert len(ctrl_dev.cnn_feedback) == 0
