"""Pure-NumPy trainer, calibrator, and int8 .npz exporter for Pural's Tiny Intent CNN.

Usage:
    uv run python training/intent_cnn/train.py
    uv run python training/intent_cnn/train.py --check-grads
    uv run python training/intent_cnn/train.py --out src/assistant/data/intent_cnn.npz --epochs 45

Zero PyTorch or ONNX dependency required — trains directly on CPU in seconds with NumPy BLAS.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

# Ensure src/ and training/intent_cnn/ are importable when run as a script.
_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT / "src"), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from assistant.core.cnn_engine import (  # noqa: E402
    SPECIAL_TOKENS,
    UNK_TOKEN,
    TinyCNNEngine,
    save_quantized_npz,
    subword_buckets,
    tokenize,
)
from assistant.core.intents import CNN_LABELS, UNKNOWN_INTENT  # noqa: E402
from dataset import Sample, build_splits, summarize_splits  # noqa: E402


@dataclass
class EncodedSample:
    word_ids: list[int]
    sub_ids: list[list[int]]
    label_idx: int


def build_vocab(train: list[Sample], max_len: int, max_vocab: int = 2000, min_freq: int = 1) -> list[str]:
    counts: Counter[str] = Counter()
    for text, _ in train:
        for tok in tokenize(text, max_len=max_len):
            if tok not in SPECIAL_TOKENS:
                counts[tok] += 1
    vocab = list(SPECIAL_TOKENS)
    for tok, freq in counts.most_common():
        if freq < min_freq:
            break
        if len(vocab) >= max_vocab:
            break
        vocab.append(tok)
    return vocab


def encode_samples(
    samples: list[Sample],
    vocab: dict[str, int],
    label_to_idx: dict[str, int],
    sub_buckets: int,
    max_len: int,
) -> list[EncodedSample]:
    unk_id = vocab[UNK_TOKEN]
    encoded: list[EncodedSample] = []
    for text, label in samples:
        toks = tokenize(text, max_len=max_len)
        if not toks:
            continue
        wids = [vocab.get(t, unk_id) for t in toks]
        subs = [subword_buckets(t, sub_buckets) for t in toks]
        encoded.append(EncodedSample(wids, subs, label_to_idx[label]))
    return encoded


def _softmax_batch(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits, axis=1, keepdims=True)
    exps = np.exp(shifted)
    return exps / np.sum(exps, axis=1, keepdims=True)


class NumPyTextCNN:
    """Trainable multi-scale 1D TextCNN matching TinyCNNEngine's exact forward math."""

    def __init__(
        self,
        vocab_size: int,
        sub_buckets: int,
        embed_dim: int,
        kernel_sizes: tuple[int, ...],
        num_filters: int,
        hidden_dim: int,
        num_classes: int,
        seed: int = 42,
    ) -> None:
        self.vocab_size = vocab_size
        self.sub_buckets = sub_buckets
        self.embed_dim = embed_dim
        self.kernel_sizes = kernel_sizes
        self.num_filters = num_filters
        self.hidden_dim = hidden_dim
        self.num_classes = num_classes

        rng = np.random.default_rng(seed)
        self.params: dict[str, np.ndarray] = {
            "emb_word": rng.normal(0.0, 0.1, (vocab_size, embed_dim)).astype(np.float32),
            "emb_sub": rng.normal(0.0, 0.08, (sub_buckets, embed_dim)).astype(np.float32),
            "fc1_w": rng.normal(
                0.0, math.sqrt(2.0 / (len(kernel_sizes) * num_filters)),
                (hidden_dim, len(kernel_sizes) * num_filters),
            ).astype(np.float32),
            "fc1_b": np.zeros(hidden_dim, dtype=np.float32),
            "fc2_w": rng.normal(
                0.0, math.sqrt(2.0 / hidden_dim), (num_classes, hidden_dim)
            ).astype(np.float32),
            "fc2_b": np.zeros(num_classes, dtype=np.float32),
        }
        self.params["emb_word"][0] = 0.0  # <pad>

        for k in kernel_sizes:
            fan_in = k * embed_dim
            self.params[f"conv{k}_w"] = rng.normal(
                0.0, math.sqrt(2.0 / fan_in), (num_filters, fan_in)
            ).astype(np.float32)
            self.params[f"conv{k}_b"] = np.zeros(num_filters, dtype=np.float32)

    def copy_params(self) -> dict[str, np.ndarray]:
        return {k: v.copy() for k, v in self.params.items()}

    def load_params(self, state: dict[str, np.ndarray]) -> None:
        self.params = {k: v.copy() for k, v in state.items()}

    def _pack_batch(
        self,
        batch: list[EncodedSample],
        rng: np.random.Generator | None = None,
        word_dropout: float = 0.0,
    ) -> tuple[
        int,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
    ]:
        bsz = len(batch)
        max_t = max(len(s.word_ids) for s in batch)
        mask = np.zeros((bsz, max_t), dtype=bool)
        wb: list[int] = []
        wt: list[int] = []
        wid: list[int] = []
        sb: list[int] = []
        st: list[int] = []
        sbid: list[int] = []
        sw: list[float] = []
        labels = np.empty(bsz, dtype=np.int64)

        for b, sample in enumerate(batch):
            labels[b] = sample.label_idx
            for t, (w, subs) in enumerate(zip(sample.word_ids, sample.sub_ids)):
                mask[b, t] = True
                if word_dropout > 0.0 and rng is not None and subs and rng.random() < word_dropout:
                    w = 1  # <unk> — forces subword embeddings to carry OOV generalization
                wb.append(b)
                wt.append(t)
                wid.append(w)
                if subs:
                    inv = 1.0 / len(subs)
                    for bucket in subs:
                        sb.append(b)
                        st.append(t)
                        sbid.append(bucket)
                        sw.append(inv)

        return (
            max_t,
            mask,
            np.array(wb, dtype=np.int64),
            np.array(wt, dtype=np.int64),
            np.array(wid, dtype=np.int64),
            np.array(sb, dtype=np.int64),
            np.array(st, dtype=np.int64),
            np.array(sbid, dtype=np.int64),
            np.array(sw, dtype=np.float32),
            labels,
        )

    def forward_and_backward(
        self,
        batch: list[EncodedSample],
        *,
        training: bool = True,
        dropout_conv: float = 0.25,
        dropout_fc: float = 0.20,
        word_dropout: float = 0.08,
        label_smoothing: float = 0.05,
        class_weights: np.ndarray | None = None,
        rng: np.random.Generator | None = None,
    ) -> tuple[float, np.ndarray, dict[str, np.ndarray] | None]:
        bsz = len(batch)
        (
            max_t,
            mask,
            wb,
            wt,
            wid,
            sb,
            st,
            sbid,
            sw,
            labels,
        ) = self._pack_batch(batch, rng=rng if training else None, word_dropout=word_dropout if training else 0.0)

        p = self.params
        x = np.zeros((bsz, max_t, self.embed_dim), dtype=np.float32)
        x[wb, wt] = p["emb_word"][wid]
        if len(sbid) > 0:
            np.add.at(x, (sb, st), p["emb_sub"][sbid] * sw[:, None])

        conv_cache: list[tuple[int, int, int, np.ndarray, np.ndarray, np.ndarray]] = []
        pooled_list: list[np.ndarray] = []

        for k in self.kernel_sizes:
            pad_left = (k - 1) // 2
            pad_right = k // 2
            if pad_left or pad_right:
                x_pad = np.pad(x, ((0, 0), (pad_left, pad_right), (0, 0)), mode="constant")
            else:
                x_pad = x
            # sliding_window_view over axis=1 -> (B, T, E, k) -> (B, T, k, E) -> (B, T, k*E)
            windows = sliding_window_view(x_pad, window_shape=k, axis=1)
            windows = np.transpose(windows, (0, 1, 3, 2)).reshape(bsz, max_t, k * self.embed_dim)
            z = windows @ p[f"conv{k}_w"].T + p[f"conv{k}_b"]  # (B, T, C)
            a = np.maximum(z, 0.0)
            a_masked = np.where(mask[:, :, None], a, -1e9)
            idx = np.argmax(a_masked, axis=1)  # (B, C)
            pooled = np.take_along_axis(a_masked, idx[:, None, :], axis=1)[:, 0, :]
            pooled_list.append(pooled)
            conv_cache.append((k, pad_left, pad_right, windows, z, idx))

        h_conv = np.concatenate(pooled_list, axis=1)  # (B, len(K)*C)
        if training and dropout_conv > 0.0 and rng is not None:
            d1 = (rng.random(h_conv.shape) >= dropout_conv).astype(np.float32) / (1.0 - dropout_conv)
            h_conv_d = h_conv * d1
        else:
            d1 = None
            h_conv_d = h_conv

        z1 = h_conv_d @ p["fc1_w"].T + p["fc1_b"]  # (B, H)
        a1 = np.maximum(z1, 0.0)
        if training and dropout_fc > 0.0 and rng is not None:
            d2 = (rng.random(a1.shape) >= dropout_fc).astype(np.float32) / (1.0 - dropout_fc)
            a1_d = a1 * d2
        else:
            d2 = None
            a1_d = a1

        logits = a1_d @ p["fc2_w"].T + p["fc2_b"]  # (B, num_classes)
        probs = _softmax_batch(logits)

        eps = label_smoothing if training else 0.0
        target = np.full((bsz, self.num_classes), eps / self.num_classes, dtype=np.float32)
        target[np.arange(bsz), labels] += 1.0 - eps

        per_sample_loss = -np.sum(target * np.log(np.clip(probs, 1e-12, 1.0)), axis=1)
        if class_weights is not None and training:
            sample_w = class_weights[labels].astype(np.float32)
            denom = float(np.sum(sample_w))
            loss = float(np.sum(per_sample_loss * sample_w) / denom)
            dlogits = ((probs - target) * sample_w[:, None]) / denom
        else:
            loss = float(np.mean(per_sample_loss))
            dlogits = (probs - target) / bsz

        if not training:
            return loss, logits, None

        grads: dict[str, np.ndarray] = {}
        grads["fc2_w"] = (dlogits.T @ a1_d).astype(np.float32)
        grads["fc2_b"] = np.sum(dlogits, axis=0).astype(np.float32)

        da1_d = dlogits @ p["fc2_w"]
        da1 = da1_d * d2 if d2 is not None else da1_d
        dz1 = da1 * (z1 > 0.0)

        grads["fc1_w"] = (dz1.T @ h_conv_d).astype(np.float32)
        grads["fc1_b"] = np.sum(dz1, axis=0).astype(np.float32)

        dh_conv_d = dz1 @ p["fc1_w"]
        dh_conv = dh_conv_d * d1 if d1 is not None else dh_conv_d

        dx = np.zeros_like(x)
        b_idx = np.arange(bsz)[:, None]
        c_idx = np.arange(self.num_filters)[None, :]

        offset_c = 0
        for k, pad_left, pad_right, windows, z, idx in conv_cache:
            dp = dh_conv[:, offset_c : offset_c + self.num_filters]
            offset_c += self.num_filters

            da = np.zeros((bsz, max_t, self.num_filters), dtype=np.float32)
            da[b_idx, idx, c_idx] = dp
            dz = da * (z > 0.0) * mask[:, :, None]

            dz_2d = dz.reshape(bsz * max_t, self.num_filters)
            win_2d = windows.reshape(bsz * max_t, k * self.embed_dim)
            grads[f"conv{k}_w"] = (dz_2d.T @ win_2d).astype(np.float32)
            grads[f"conv{k}_b"] = np.sum(dz_2d, axis=0).astype(np.float32)

            dwin = (dz_2d @ p[f"conv{k}_w"]).reshape(bsz, max_t, k, self.embed_dim)
            dx_pad = np.zeros((bsz, max_t + pad_left + pad_right, self.embed_dim), dtype=np.float32)
            for j in range(k):
                dx_pad[:, j : j + max_t, :] += dwin[:, :, j, :]
            dx += dx_pad[:, pad_left : pad_left + max_t, :]

        d_emb_word = np.zeros_like(p["emb_word"])
        np.add.at(d_emb_word, wid, dx[wb, wt])
        d_emb_word[0] = 0.0  # keep <pad> frozen at 0
        grads["emb_word"] = d_emb_word

        d_emb_sub = np.zeros_like(p["emb_sub"])
        if len(sbid) > 0:
            np.add.at(d_emb_sub, sbid, dx[sb, st] * sw[:, None])
        grads["emb_sub"] = d_emb_sub

        return loss, logits, grads

    def predict_logits(self, samples: list[EncodedSample], batch_size: int = 128) -> np.ndarray:
        chunks: list[np.ndarray] = []
        for i in range(0, len(samples), batch_size):
            _, logits, _ = self.forward_and_backward(samples[i : i + batch_size], training=False)
            chunks.append(logits)
        return np.vstack(chunks)


class AdamW:
    def __init__(
        self,
        params: dict[str, np.ndarray],
        lr: float = 3e-3,
        betas: tuple[float, float] = (0.9, 0.999),
        eps: float = 1e-8,
        weight_decay: float = 1e-2,
    ) -> None:
        self.lr = lr
        self.b1, self.b2 = betas
        self.eps = eps
        self.weight_decay = weight_decay
        self.step_num = 0
        self.m = {k: np.zeros_like(v) for k, v in params.items()}
        self.v = {k: np.zeros_like(v) for k, v in params.items()}

    def step(self, params: dict[str, np.ndarray], grads: dict[str, np.ndarray]) -> None:
        self.step_num += 1
        bc1 = 1.0 - self.b1 ** self.step_num
        bc2 = 1.0 - self.b2 ** self.step_num

        for name, param in params.items():
            g = grads[name]
            # Decay only 2D weight matrices (not biases); lighter decay on embeddings.
            if param.ndim == 2:
                wd = self.weight_decay * (0.15 if name.startswith("emb_") else 1.0)
                if wd > 0.0:
                    param *= 1.0 - self.lr * wd

            m = self.m[name]
            v = self.v[name]
            m *= self.b1
            m += (1.0 - self.b1) * g
            v *= self.b2
            v += (1.0 - self.b2) * (g * g)

            m_hat = m / bc1
            v_hat = v / bc2
            param -= self.lr * m_hat / (np.sqrt(v_hat) + self.eps)


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray, num_classes: int) -> tuple[float, float]:
    acc = float(np.mean(y_true == y_pred))
    f1s: list[float] = []
    for c in range(num_classes):
        tp = int(np.sum((y_true == c) & (y_pred == c)))
        fp = int(np.sum((y_true != c) & (y_pred == c)))
        fn = int(np.sum((y_true == c) & (y_pred != c)))
        if tp == 0 and fp == 0 and fn == 0:
            continue
        f1s.append((2.0 * tp) / (2.0 * tp + fp + fn))
    macro_f1 = float(np.mean(f1s)) if f1s else 0.0
    return acc, macro_f1


def calibrate_temperature(logits: np.ndarray, labels: np.ndarray) -> float:
    """Find scalar temperature T minimizing validation NLL."""
    def nll(temp: float) -> float:
        probs = _softmax_batch(logits / temp)
        return float(-np.mean(np.log(np.clip(probs[np.arange(len(labels)), labels], 1e-12, 1.0))))

    grid = np.linspace(0.4, 3.0, 131)
    best_t = float(min(grid, key=nll))
    fine = np.linspace(max(0.25, best_t - 0.05), best_t + 0.05, 51)
    return float(min(fine, key=nll))


def check_gradients() -> None:
    """Finite-difference gradient verification to prove backprop math is exact."""
    rng = np.random.default_rng(7)
    model = NumPyTextCNN(
        vocab_size=12,
        sub_buckets=16,
        embed_dim=6,
        kernel_sizes=(1, 2, 3),
        num_filters=5,
        hidden_dim=7,
        num_classes=4,
        seed=7,
    )
    batch = [
        EncodedSample([2, 3, 4], [[1, 5], [2, 6, 7], []], 1),
        EncodedSample([5, 6], [[3, 8], [4, 9]], 3),
        EncodedSample([7], [[0, 10]], 0),
    ]
    _, _, grads = model.forward_and_backward(
        batch, training=True, dropout_conv=0.0, dropout_fc=0.0, word_dropout=0.0, label_smoothing=0.0
    )
    assert grads is not None
    eps = 2e-3
    max_abs = 0.0
    max_rel = 0.0
    for name, param in model.params.items():
        for _ in range(8):
            idx = tuple(int(rng.integers(0, s)) for s in param.shape)
            if name == "emb_word" and idx[0] == 0:
                continue
            orig = float(param[idx])
            param[idx] = orig + eps
            loss_p, _, _ = model.forward_and_backward(
                batch, training=True, dropout_conv=0.0, dropout_fc=0.0, word_dropout=0.0, label_smoothing=0.0
            )
            param[idx] = orig - eps
            loss_m, _, _ = model.forward_and_backward(
                batch, training=True, dropout_conv=0.0, dropout_fc=0.0, word_dropout=0.0, label_smoothing=0.0
            )
            param[idx] = orig
            num_g = (loss_p - loss_m) / (2.0 * eps)
            ana_g = float(grads[name][idx])
            abs_err = abs(num_g - ana_g)
            max_abs = max(max_abs, abs_err)
            if abs_err > 1e-4:
                rel = abs_err / max(1e-5, abs(num_g) + abs(ana_g))
                max_rel = max(max_rel, rel)
    print(f"Gradient check passed: max_abs={max_abs:.2e}, max_rel={max_rel:.2e}")
    assert max_abs < 2e-3 and max_rel < 5e-2, f"gradient check failed: abs={max_abs}, rel={max_rel}"


def evaluate_engine(engine: TinyCNNEngine, samples: list[Sample], split_name: str) -> None:
    label_to_idx = {lbl: i for i, lbl in enumerate(CNN_LABELS)}
    y_true = np.array([label_to_idx[lbl] for _, lbl in samples], dtype=np.int64)
    y_pred = np.empty_like(y_true)
    gated_pred = np.empty_like(y_true)
    unk_idx = label_to_idx[UNKNOWN_INTENT]

    t0 = time.perf_counter()
    wrong_examples: list[str] = []
    fp_unknown: list[str] = []
    for i, (text, gold) in enumerate(samples):
        pred = engine.predict(text, top_k=2)
        y_pred[i] = label_to_idx[pred.label]
        effective = pred.label if pred.confidence >= engine.threshold else UNKNOWN_INTENT
        gated_pred[i] = label_to_idx[effective]
        if gold == UNKNOWN_INTENT and effective != UNKNOWN_INTENT:
            fp_unknown.append(f"  FP: {text!r} -> {pred.label} ({pred.confidence:.2f})")
        elif gold != UNKNOWN_INTENT and effective != gold:
            wrong_examples.append(
                f"  MISS: {text!r} | gold={gold} pred={pred.label} ({pred.confidence:.2f})"
            )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0 / max(1, len(samples))

    raw_acc, raw_f1 = compute_metrics(y_true, y_pred, len(CNN_LABELS))
    gated_acc, gated_f1 = compute_metrics(y_true, gated_pred, len(CNN_LABELS))
    unk_mask = y_true == unk_idx
    tool_mask = ~unk_mask
    unk_fpr = float(np.mean(gated_pred[unk_mask] != unk_idx)) if np.any(unk_mask) else 0.0
    tool_acc = float(np.mean(gated_pred[tool_mask] == y_true[tool_mask])) if np.any(tool_mask) else 0.0

    print(f"\n=== {split_name} ({len(samples)} examples, threshold={engine.threshold:.2f}) ===")
    print(f"  Raw argmax : acc={raw_acc:.4f}  macro-F1={raw_f1:.4f}")
    print(
        f"  Gated      : acc={gated_acc:.4f}  macro-F1={gated_f1:.4f}  "
        f"tool-acc={tool_acc:.4f}  unknown-FPR={unk_fpr:.4f} ({len(fp_unknown)}/{int(np.sum(unk_mask))})"
    )
    print(f"  Mean latency: {elapsed_ms:.3f} ms / utterance")
    if fp_unknown:
        print("  Unknown false positives:")
        for line in fp_unknown[:10]:
            print(line)
    if wrong_examples:
        print(f"  Tool misses ({len(wrong_examples)} total, showing up to 12):")
        for line in wrong_examples[:12]:
            print(line)


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Pural's <1 MB pure-NumPy Tiny Intent CNN.")
    parser.add_argument(
        "--out",
        type=Path,
        default=_REPO_ROOT / "src" / "assistant" / "data" / "intent_cnn.npz",
        help="output path for the quantized .npz model",
    )
    parser.add_argument("--epochs", type=int, default=38)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=3.5e-3)
    parser.add_argument("--embed-dim", type=int, default=64)
    parser.add_argument("--sub-buckets", type=int, default=1536)
    parser.add_argument("--filters", type=int, default=96)
    parser.add_argument("--hidden-dim", type=int, default=128)
    parser.add_argument("--max-len", type=int, default=24)
    parser.add_argument("--threshold", type=float, default=0.75)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--check-grads", action="store_true", help="verify analytical backprop and exit")
    args = parser.parse_args()

    if args.check_grads:
        check_gradients()
        return

    train_raw, val_raw, blind_raw = build_splits(seed=args.seed)
    print(summarize_splits(train_raw, val_raw, blind_raw))

    vocab_list = build_vocab(train_raw, max_len=args.max_len, max_vocab=2000, min_freq=1)
    vocab = {t: i for i, t in enumerate(vocab_list)}
    label_to_idx = {lbl: i for i, lbl in enumerate(CNN_LABELS)}
    print(f"\nVocab size: {len(vocab_list)} words + {args.sub_buckets} subword buckets")

    train_enc = encode_samples(train_raw, vocab, label_to_idx, args.sub_buckets, args.max_len)
    val_enc = encode_samples(val_raw, vocab, label_to_idx, args.sub_buckets, args.max_len)
    val_y = np.array([s.label_idx for s in val_enc], dtype=np.int64)

    # Mild inverse-sqrt class weights with slight extra weight on UNKNOWN_INTENT to curb false positives.
    counts = np.bincount([s.label_idx for s in train_enc], minlength=len(CNN_LABELS)).astype(np.float32)
    class_weights = np.sqrt(np.mean(counts) / np.maximum(counts, 1.0))
    class_weights[label_to_idx[UNKNOWN_INTENT]] *= 1.35

    kernel_sizes = (1, 2, 3)
    model = NumPyTextCNN(
        vocab_size=len(vocab_list),
        sub_buckets=args.sub_buckets,
        embed_dim=args.embed_dim,
        kernel_sizes=kernel_sizes,
        num_filters=args.filters,
        hidden_dim=args.hidden_dim,
        num_classes=len(CNN_LABELS),
        seed=args.seed,
    )
    opt = AdamW(model.params, lr=args.lr, weight_decay=1e-2)
    rng = np.random.default_rng(args.seed)

    best_f1 = -1.0
    best_state = model.copy_params()
    t_start = time.perf_counter()

    for epoch in range(1, args.epochs + 1):
        # Cosine LR decay from args.lr down to args.lr * 0.05
        progress = (epoch - 1) / max(1, args.epochs - 1)
        opt.lr = args.lr * (0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * progress)))

        order = rng.permutation(len(train_enc))
        total_loss = 0.0
        n_batches = 0
        for i in range(0, len(order), args.batch_size):
            batch = [train_enc[int(j)] for j in order[i : i + args.batch_size]]
            loss, _, grads = model.forward_and_backward(
                batch,
                training=True,
                dropout_conv=0.25,
                dropout_fc=0.20,
                word_dropout=0.08,
                label_smoothing=0.05,
                class_weights=class_weights,
                rng=rng,
            )
            assert grads is not None
            opt.step(model.params, grads)
            total_loss += loss
            n_batches += 1

        val_logits = model.predict_logits(val_enc)
        val_pred = np.argmax(val_logits, axis=1)
        val_acc, val_f1 = compute_metrics(val_y, val_pred, len(CNN_LABELS))

        if val_f1 > best_f1:
            best_f1 = val_f1
            best_state = model.copy_params()

        if epoch == 1 or epoch % 5 == 0 or epoch == args.epochs:
            print(
                f"Epoch {epoch:2d}/{args.epochs} | lr={opt.lr:.4f} | "
                f"loss={total_loss / n_batches:.4f} | val_acc={val_acc:.4f} | val_f1={val_f1:.4f} "
                f"(best={best_f1:.4f})"
            )

    train_secs = time.perf_counter() - t_start
    print(f"\nTraining finished in {train_secs:.1f}s (best val macro-F1={best_f1:.4f})")

    model.load_params(best_state)
    val_logits = model.predict_logits(val_enc)
    temperature = calibrate_temperature(val_logits, val_y)
    print(f"Calibrated softmax temperature on val set: T={temperature:.3f}")

    convs = {k: (model.params[f"conv{k}_w"], model.params[f"conv{k}_b"]) for k in kernel_sizes}
    out_path = save_quantized_npz(
        args.out,
        labels=CNN_LABELS,
        vocab_list=vocab_list,
        sub_buckets=args.sub_buckets,
        kernel_sizes=kernel_sizes,
        max_len=args.max_len,
        temperature=temperature,
        emb_word=model.params["emb_word"],
        emb_sub=model.params["emb_sub"],
        convs=convs,
        fc1_w=model.params["fc1_w"],
        fc1_b=model.params["fc1_b"],
        fc2_w=model.params["fc2_w"],
        fc2_b=model.params["fc2_b"],
    )
    size_kb = out_path.stat().st_size / 1024.0
    print(f"Exported int8 model: {out_path} ({size_kb:.1f} KB)")
    if size_kb >= 1024.0:
        raise RuntimeError(f"model exceeded 1 MB budget: {size_kb:.1f} KB")

    # Reload via the exact production inference engine and evaluate on val + blind test!
    engine = TinyCNNEngine.from_file(out_path, threshold=args.threshold)
    evaluate_engine(engine, val_raw, "Validation (int8 quantized)")
    evaluate_engine(engine, blind_raw, "Blind Test (int8 quantized)")


if __name__ == "__main__":
    main()
