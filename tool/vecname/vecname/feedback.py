"""Personal-G2 owner feedback recording and preference weight aggregation."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from typing import Any

JST = timezone(timedelta(hours=9))
LABEL_SCORES = {
    "amplified": 1.0,
    "neutral": 0.0,
    "attenuated": -1.0,
}


def append_feedback(
    feedback_file: str | Path,
    scene_id: str,
    target_emotion: str,
    element: str,
    label: str,
    notes: str = "",
) -> dict[str, Any]:
    """Append a single owner Personal-G2 rating record to a JSONL file."""
    norm_label = label.strip().lower()
    if norm_label not in LABEL_SCORES:
        raise ValueError(f"label は amplified / neutral / attenuated のいずれかです: {label}")
    record = {
        "timestamp": datetime.now(JST).isoformat(timespec="seconds"),
        "scene_id": scene_id.strip(),
        "target_emotion": target_emotion.strip(),
        "element": element.strip(),
        "label": norm_label,
        "score": LABEL_SCORES[norm_label],
        "notes": notes.strip(),
    }
    p = Path(feedback_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def load_owner_weights(
    feedback_file: str | Path | None,
    target_emotion: str | None = None,
) -> dict[str, float]:
    """Aggregate per-element mean owner preference scores in [-1.0, +1.0]."""
    if not feedback_file:
        return {}
    p = Path(feedback_file)
    if not p.exists():
        return {}
    totals: dict[str, list[float]] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rec = json.loads(line)
        if target_emotion and rec.get("target_emotion") != target_emotion:
            continue
        elem = str(rec.get("element") or "").strip()
        if not elem:
            continue
        score = float(rec.get("score", LABEL_SCORES.get(str(rec.get("label", "")).lower(), 0.0)))
        totals.setdefault(elem, []).append(score)
    return {k: round(sum(v) / len(v), 4) for k, v in totals.items()}
