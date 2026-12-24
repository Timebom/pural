"""Pure-NumPy multi-scale 1D TextCNN intent classifier (<1 MB, zero ONNX/PyTorch deps).

Sits between RuleEngine and LLMEngine inside ChainEngine:
  RuleEngine (exact/safety-critical) -> TinyCNNEngine (paraphrases, <1 ms) -> LLMEngine (chat)

After classifying an utterance into one of the 27 frozen CNN_LABELS, it rejects
``unknown`` and low-confidence predictions, then delegates slot extraction to
``assistant.core.slots.build_intent``. Safety-critical power intents (``shutdown``,
``suspend``) are strictly excluded from the classifier taxonomy.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
import zlib
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from assistant.core.intents import (
    CNN_LABELS,
    RULES_ONLY_INTENTS,
    UNKNOWN_INTENT,
    normalize,
)
from assistant.core.slots import build_intent
from assistant.interfaces import Intent

MODEL_FORMAT_VERSION = 1

PAD_TOKEN = "<pad>"
UNK_TOKEN = "<unk>"
NUM_TOKEN = "<num>"
TIME_TOKEN = "<time>"
PCT_TOKEN = "<pct>"
SPECIAL_TOKENS: tuple[str, ...] = (PAD_TOKEN, UNK_TOKEN, NUM_TOKEN, TIME_TOKEN, PCT_TOKEN)

_TOKEN_RE = re.compile(
    r"\d{1,2}:\d{2}|\d+(?:\.\d+)?%|\d+(?:\.\d+)?|[a-z]+(?:'[a-z]+)?|[+\-*/%^]"
)
_TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
_PCT_RE = re.compile(r"^\d+(?:\.\d+)?%$")
_NUM_RE = re.compile(r"^\d+(?:\.\d+)?$")
_SPECIAL_SET = frozenset(SPECIAL_TOKENS) | frozenset("+-*/%^")


def tokenize(text: str, max_len: int = 24) -> list[str]:
    """Normalize and tokenize text with canonical placeholders for numbers, times, and percents."""
    cleaned = normalize(text)
    if not cleaned:
        return []
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(cleaned):
        if _TIME_RE.match(raw):
            tokens.append(TIME_TOKEN)
        elif _PCT_RE.match(raw):
            tokens.append(PCT_TOKEN)
        elif _NUM_RE.match(raw):
            tokens.append(NUM_TOKEN)
        else:
            tokens.append(raw)
        if len(tokens) >= max_len:
            break
    return tokens


def subword_buckets(token: str, num_buckets: int) -> list[int]:
    """Deterministic CRC32-hashed character 3-gram and 4-gram bucket indices for a word."""
    if num_buckets <= 0 or token in _SPECIAL_SET:
        return []
    padded = f"<{token}>"
    length = len(padded)
    buckets: list[int] = []
    for n in (3, 4):
        if length >= n:
            for i in range(length - n + 1):
                ng = padded[i : i + n]
                buckets.append(zlib.crc32(ng.encode("utf-8")) % num_buckets)
    return buckets


def quantize_int8(weight: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-row symmetric int8 quantization: W ≈ q * scale[:, None]."""
    w = np.asarray(weight, dtype=np.float32)
    if w.ndim != 2:
        raise ValueError(f"expected 2D weight matrix, got shape {w.shape}")
    max_abs = np.max(np.abs(w), axis=1)
    scale = np.where(max_abs > 1e-8, max_abs / 127.0, 1.0).astype(np.float32)
    q = np.clip(np.round(w / scale[:, None]), -127, 127).astype(np.int8)
    return q, scale


def dequantize_int8(q: np.ndarray, scale: np.ndarray) -> np.ndarray:
    """Restore float32 matrix from per-row int8 weights and scales."""
    return q.astype(np.float32) * scale.astype(np.float32)[:, None]


def default_bundled_model_path() -> Path:
    """Return path to the bundled intent_cnn.npz (works both in source tree and PyInstaller)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "assistant" / "data" / "intent_cnn.npz"
        if bundled.is_file():
            return bundled
    return Path(__file__).resolve().parent.parent / "data" / "intent_cnn.npz"


def resolve_model_path(configured: Path | None) -> Path:
    """Resolve explicit user model path or fall back to the bundled model."""
    if configured is not None:
        return Path(configured).expanduser()
    return default_bundled_model_path()


@dataclass(frozen=True)
class CNNPrediction:
    label: str
    confidence: float
    top_k: tuple[tuple[str, float], ...]


FeedbackReason = Literal["unknown", "low_confidence", "borderline"]


@dataclass(frozen=True)
class FeedbackEntry:
    """One missed or borderline CNN utterance captured in RAM for the current session."""

    timestamp: float
    text: str
    predicted: str
    confidence: float
    accepted: bool
    reason: FeedbackReason
    top_k: tuple[tuple[str, float], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "text": self.text,
            "predicted": self.predicted,
            "confidence": round(self.confidence, 4),
            "accepted": self.accepted,
            "reason": self.reason,
            "top_k": [[lbl, round(prob, 4)] for lbl, prob in self.top_k],
        }


class SessionFeedbackLog:
    """Thread-safe, bounded, RAM-only ring buffer for developer/tester CNN feedback.

    Never writes to disk automatically and is wiped on session close.
    """

    def __init__(self, max_entries: int = 200, borderline_margin: float = 0.10) -> None:
        if max_entries < 1:
            raise ValueError(f"max_entries must be >= 1, got {max_entries}")
        self._max_entries = int(max_entries)
        self._borderline_margin = float(borderline_margin)
        self._entries: deque[FeedbackEntry] = deque(maxlen=self._max_entries)
        self._lock = threading.Lock()

    @property
    def max_entries(self) -> int:
        return self._max_entries

    def record(
        self,
        text: str,
        pred: CNNPrediction,
        *,
        threshold: float,
        accepted: bool,
    ) -> FeedbackEntry | None:
        cleaned = text.strip()
        if not cleaned:
            return None
        reason: FeedbackReason | None = None
        if pred.label == UNKNOWN_INTENT:
            reason = "unknown"
        elif not accepted:
            reason = "low_confidence"
        elif pred.confidence < min(1.0, threshold + self._borderline_margin):
            reason = "borderline"

        if reason is None:
            return None

        entry = FeedbackEntry(
            timestamp=time.time(),
            text=cleaned,
            predicted=pred.label,
            confidence=pred.confidence,
            accepted=accepted,
            reason=reason,
            top_k=pred.top_k,
        )
        with self._lock:
            self._entries.append(entry)
        return entry

    def entries(self) -> list[FeedbackEntry]:
        with self._lock:
            return list(self._entries)

    def clear(self) -> int:
        with self._lock:
            removed = len(self._entries)
            self._entries.clear()
            return removed

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


@dataclass(frozen=True)
class TinyCNNWeights:
    """In-memory float32 weights dequantized once at load time for fast BLAS inference."""

    labels: tuple[str, ...]
    vocab: dict[str, int]
    sub_buckets: int
    embed_dim: int
    kernel_sizes: tuple[int, ...]
    max_len: int
    temperature: float
    emb_word: np.ndarray               # (V, E)
    emb_sub: np.ndarray                # (B, E)
    convs: tuple[tuple[int, np.ndarray, np.ndarray], ...]  # (k, (C, k*E), (C,))
    fc1_w: np.ndarray                  # (H, len(K)*C)
    fc1_b: np.ndarray                  # (H,)
    fc2_w: np.ndarray                  # (num_classes, H)
    fc2_b: np.ndarray                  # (num_classes,)


def save_quantized_npz(
    path: str | Path,
    *,
    labels: tuple[str, ...] | list[str],
    vocab_list: list[str],
    sub_buckets: int,
    kernel_sizes: tuple[int, ...] | list[int],
    max_len: int,
    temperature: float,
    emb_word: np.ndarray,
    emb_sub: np.ndarray,
    convs: dict[int, tuple[np.ndarray, np.ndarray]],
    fc1_w: np.ndarray,
    fc1_b: np.ndarray,
    fc2_w: np.ndarray,
    fc2_b: np.ndarray,
) -> Path:
    """Quantize model weights to per-row int8 and write a single compressed .npz file."""
    labels_tuple = tuple(labels)
    if set(labels_tuple) & set(RULES_ONLY_INTENTS):
        raise ValueError(f"power intents must never be exported into CNN: {RULES_ONLY_INTENTS}")

    embed_dim = int(emb_word.shape[1])
    k_list = [int(k) for k in kernel_sizes]
    num_filters = int(convs[k_list[0]][0].shape[0])
    hidden_dim = int(fc1_w.shape[0])

    meta: dict[str, Any] = {
        "version": MODEL_FORMAT_VERSION,
        "labels": list(labels_tuple),
        "vocab": list(vocab_list),
        "sub_buckets": int(sub_buckets),
        "embed_dim": embed_dim,
        "kernel_sizes": k_list,
        "num_filters": num_filters,
        "hidden_dim": hidden_dim,
        "max_len": int(max_len),
        "temperature": float(temperature),
    }

    arrays: dict[str, np.ndarray] = {
        "meta": np.array(json.dumps(meta, separators=(",", ":")), dtype=np.str_),
    }
    arrays["emb_word_q"], arrays["emb_word_s"] = quantize_int8(emb_word)
    arrays["emb_sub_q"], arrays["emb_sub_s"] = quantize_int8(emb_sub)
    for k in k_list:
        w, b = convs[k]
        arrays[f"conv{k}_w_q"], arrays[f"conv{k}_w_s"] = quantize_int8(w)
        arrays[f"conv{k}_b"] = np.asarray(b, dtype=np.float32)
    arrays["fc1_w_q"], arrays["fc1_w_s"] = quantize_int8(fc1_w)
    arrays["fc1_b"] = np.asarray(fc1_b, dtype=np.float32)
    arrays["fc2_w_q"], arrays["fc2_w_s"] = quantize_int8(fc2_w)
    arrays["fc2_b"] = np.asarray(fc2_b, dtype=np.float32)

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, **arrays)
    return out


def load_quantized_npz(path: str | Path) -> TinyCNNWeights:
    """Load and validate an int8-quantized intent CNN .npz archive."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"intent CNN model not found: {file_path}")

    with np.load(file_path, allow_pickle=False) as data:
        if "meta" not in data:
            raise ValueError(f"invalid intent CNN archive (missing meta): {file_path}")
        meta = json.loads(str(data["meta"].item()))

        version = meta.get("version")
        if version != MODEL_FORMAT_VERSION:
            raise ValueError(
                f"unsupported intent CNN format version {version!r} (expected {MODEL_FORMAT_VERSION})"
            )

        labels = tuple(meta["labels"])
        if labels != CNN_LABELS:
            raise ValueError(
                f"intent CNN label mismatch: got {len(labels)} labels, expected frozen CNN_LABELS ({len(CNN_LABELS)})"
            )

        vocab_list = meta["vocab"]
        vocab = {tok: idx for idx, tok in enumerate(vocab_list)}
        sub_buckets = int(meta["sub_buckets"])
        embed_dim = int(meta["embed_dim"])
        kernel_sizes = tuple(int(k) for k in meta["kernel_sizes"])
        max_len = int(meta["max_len"])
        temperature = float(meta.get("temperature", 1.0))
        if temperature <= 0:
            raise ValueError(f"invalid temperature: {temperature}")

        emb_word = dequantize_int8(data["emb_word_q"], data["emb_word_s"])
        emb_sub = dequantize_int8(data["emb_sub_q"], data["emb_sub_s"])

        convs: list[tuple[int, np.ndarray, np.ndarray]] = []
        for k in kernel_sizes:
            w = dequantize_int8(data[f"conv{k}_w_q"], data[f"conv{k}_w_s"])
            b = data[f"conv{k}_b"].astype(np.float32)
            convs.append((k, w, b))

        fc1_w = dequantize_int8(data["fc1_w_q"], data["fc1_w_s"])
        fc1_b = data["fc1_b"].astype(np.float32)
        fc2_w = dequantize_int8(data["fc2_w_q"], data["fc2_w_s"])
        fc2_b = data["fc2_b"].astype(np.float32)

    return TinyCNNWeights(
        labels=labels,
        vocab=vocab,
        sub_buckets=sub_buckets,
        embed_dim=embed_dim,
        kernel_sizes=kernel_sizes,
        max_len=max_len,
        temperature=temperature,
        emb_word=emb_word,
        emb_sub=emb_sub,
        convs=tuple(convs),
        fc1_w=fc1_w,
        fc1_b=fc1_b,
        fc2_w=fc2_w,
        fc2_b=fc2_b,
    )


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits)
    exps = np.exp(shifted)
    return exps / np.sum(exps)


class TinyCNNEngine:
    """Pure-NumPy 1D TextCNN IntentEngine: parse(text) -> Intent | None."""

    def __init__(
        self,
        weights: TinyCNNWeights,
        threshold: float = 0.75,
        feedback: SessionFeedbackLog | None = None,
    ) -> None:
        if not 0.0 <= threshold <= 1.0:
            raise ValueError(f"threshold must be in [0, 1], got {threshold}")
        self._w = weights
        self.threshold = float(threshold)
        self._feedback = feedback
        self._unk_id = weights.vocab.get(UNK_TOKEN, 1)

    @classmethod
    def from_file(
        cls,
        path: str | Path | None = None,
        threshold: float = 0.75,
        feedback: SessionFeedbackLog | None = None,
    ) -> "TinyCNNEngine":
        resolved = resolve_model_path(Path(path) if path is not None else None)
        return cls(load_quantized_npz(resolved), threshold=threshold, feedback=feedback)

    @property
    def labels(self) -> tuple[str, ...]:
        return self._w.labels

    def _embed_tokens(self, tokens: list[str]) -> np.ndarray:
        """Build (T, E) token embeddings combining exact word and hashed subword vectors."""
        w = self._w
        seq_len = len(tokens)
        x = np.empty((seq_len, w.embed_dim), dtype=np.float32)
        for i, tok in enumerate(tokens):
            wid = w.vocab.get(tok, self._unk_id)
            vec = w.emb_word[wid]
            buckets = subword_buckets(tok, w.sub_buckets)
            if buckets:
                x[i] = vec + w.emb_sub[buckets].mean(axis=0)
            else:
                x[i] = vec
        return x

    def forward_logits(self, tokens: list[str]) -> np.ndarray:
        """Run multi-scale 1D Conv + ReLU + Global Max-Pool + MLP on tokenized input."""
        w = self._w
        x = self._embed_tokens(tokens)  # (T, E)
        seq_len, embed_dim = x.shape

        pooled_branches: list[np.ndarray] = []
        for k, conv_w, conv_b in w.convs:
            pad_left = (k - 1) // 2
            pad_right = k // 2
            if pad_left or pad_right:
                x_pad = np.pad(x, ((pad_left, pad_right), (0, 0)), mode="constant")
            else:
                x_pad = x
            # sliding_window_view over axis 0 -> (T, E, k), transpose -> (T, k, E), reshape -> (T, k*E)
            windows = sliding_window_view(x_pad, window_shape=k, axis=0)
            windows = np.transpose(windows, (0, 2, 1)).reshape(seq_len, k * embed_dim)
            feat = windows @ conv_w.T + conv_b  # (T, C)
            np.maximum(feat, 0.0, out=feat)     # ReLU
            pooled_branches.append(feat.max(axis=0))

        h_conv = np.concatenate(pooled_branches, axis=0)      # (len(K) * C,)
        h_fc1 = h_conv @ w.fc1_w.T + w.fc1_b                  # (H,)
        np.maximum(h_fc1, 0.0, out=h_fc1)                     # ReLU
        return h_fc1 @ w.fc2_w.T + w.fc2_b                    # (num_classes,)

    def predict(self, text: str, top_k: int = 3) -> CNNPrediction:
        """Predict intent label and calibrated confidence for raw user text."""
        tokens = tokenize(text, max_len=self._w.max_len)
        if not tokens:
            return CNNPrediction(UNKNOWN_INTENT, 1.0, ((UNKNOWN_INTENT, 1.0),))

        logits = self.forward_logits(tokens)
        probs = _softmax(logits / self._w.temperature)
        order = np.argsort(probs)[::-1]
        best_idx = int(order[0])
        k = min(max(1, top_k), len(order))
        top_items = tuple((self._w.labels[int(i)], float(probs[int(i)])) for i in order[:k])
        return CNNPrediction(
            label=self._w.labels[best_idx],
            confidence=float(probs[best_idx]),
            top_k=top_items,
        )

    def parse(self, text: str) -> Intent | None:
        """IntentEngine interface: classify text, gate by confidence, and extract slots."""
        top_k = 3 if self._feedback is not None else 1
        pred = self.predict(text, top_k=top_k)
        accepted = (
            pred.label != UNKNOWN_INTENT
            and pred.label not in RULES_ONLY_INTENTS
            and pred.confidence >= self.threshold
        )
        if self._feedback is not None:
            self._feedback.record(text, pred, threshold=self.threshold, accepted=accepted)
        if not accepted:
            return None
        return build_intent(pred.label, text, confidence=pred.confidence)
