"""Configuration, constants, and slot definitions for vecname."""

from __future__ import annotations

from pathlib import Path

TOOL_VERSION = "0.1.0"
SCHEMA_VERSION = "1.0"

DEFAULT_SERVER_URL = "http://127.0.0.1:8080"
DEFAULT_TIMEOUT_SEC = 90.0
DEFAULT_PMI_TIMEOUT_SEC = 30.0

# Emotions empirically validated across Steps 2–4 (AUC 0.986–1.000, Step 4 6/6 vs placebo)
VALIDATED_EMOTIONS = frozenset({"かっこいい", "高級", "かわいい"})

# Disjoint peripheral slot taxonomy (agy-vector-approach-result.md §2.1, Step 3–4)
SLOTS = (
    "environment",
    "lighting",
    "prop",
    "framing",
    "dialogue_cue",
)

SLOT_LABELS_JA = {
    "environment": "環境・背景",
    "lighting": "光・空気",
    "prop": "小物・アクセント",
    "framing": "構図・姿勢",
    "dialogue_cue": "音・間・台詞調",
}

VALID_MODES = (
    "soft_menu_audit",  # Recommended default: soft PMI menu + guardrails + draft + LOO PMI audit & repair
    "audit_only",       # Pure free improvisation + LOO PMI audit & targeted repair
    "soft_menu",        # Soft PMI menu + guardrails + draft + LOO PMI audit (no rewrite)
    "hard_ledger",      # Step-4-style strict PMI ledger (included for controlled A/B comparison)
    "free",             # Baseline free improvisation + LOO PMI measurement (no menu, no repair)
)

# Step 2 validated Mode 2A few-shot prompt (exact format verified on Muse-Glimmer-1.5-30B-heretic-v2)
PMI_PRIMARY_HEADER = (
    "場面と要素から、指定された印象がどれだけ強く感じられるかを「強」「弱」の1文字で判定せよ。\n\n"
    "場面：夜の街角\n要素：革ジャン\n印象：かっこいい\n判定：強\n\n"
    "場面：夜の街角\n要素：大根\n印象：かっこいい\n判定：弱\n\n"
    "場面：高級ホテルのロビー\n要素：シャンパン\n印象：高級\n判定：強\n\n"
    "場面：高級ホテルのロビー\n要素：雑巾\n印象：高級\n判定：弱\n\n"
    "場面：放課後の教室\n要素：子猫\n印象：かわいい\n判定：強\n\n"
    "場面：放課後の教室\n要素：どぶネズミ\n印象：かわいい\n判定：弱\n\n"
)

# Alternative yes/no framing for Step 2-style framing-robustness calibration
PMI_ALT_HEADER = (
    "場面に以下の要素を置いたとき、指定された印象が強く立ち上がるか「はい」「いいえ」で答えよ。\n\n"
    "場面：夜の街角\n要素：革ジャン\n印象：かっこいい\n回答：はい\n\n"
    "場面：夜の街角\n要素：大根\n印象：かっこいい\n回答：いいえ\n\n"
    "場面：高級ホテルのロビー\n要素：シャンパン\n印象：高級\n回答：はい\n\n"
    "場面：高級ホテルのロビー\n要素：雑巾\n印象：高級\n回答：いいえ\n\n"
    "場面：放課後の教室\n要素：子猫\n印象：かわいい\n回答：はい\n\n"
    "場面：放課後の教室\n要素：どぶネズミ\n印象：かわいい\n回答：いいえ\n\n"
)

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LEXICON_PATH = PACKAGE_ROOT / "data" / "safe_lexicon.json"
