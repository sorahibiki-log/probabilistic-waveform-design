"""Safe typed-slot lexicon loader and hybrid candidate pool builder."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .config import DEFAULT_LEXICON_PATH, SLOTS


class SafeLexicon:
    """Manages the 5-slot safe motif pool and merges dynamic/custom candidates."""

    def __init__(self, path: str | Path = DEFAULT_LEXICON_PATH) -> None:
        self.path = Path(path)
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.slots: dict[str, list[str]] = {}
        raw_slots = raw.get("slots") or {}
        for slot in SLOTS:
            items = [str(x).strip() for x in raw_slots.get(slot, []) if str(x).strip()]
            self.slots[slot] = items
        self.attenuator_probes: list[str] = [
            str(x).strip() for x in raw.get("attenuator_probes", []) if str(x).strip()
        ]

    def total_items(self) -> int:
        return sum(len(v) for v in self.slots.values())

    def deterministic_slice(self, scene_key: str, per_slot: int = 3) -> list[tuple[str, str, str]]:
        """Select a deterministic, balanced subset of lexicon motifs per slot plus attenuator probes."""
        out: list[tuple[str, str, str]] = []
        digest = hashlib.sha256(scene_key.encode("utf-8")).digest()
        for idx, slot in enumerate(SLOTS):
            pool = self.slots.get(slot, [])
            if not pool:
                continue
            if per_slot >= len(pool):
                picked = pool
            else:
                # Pick mostly from constructive front portion + 1 from tail (which includes contrast/attenuator probes)
                n_front = max(1, len(pool) - 4)
                offset = digest[idx % len(digest)] % n_front
                picked = []
                for k in range(max(1, per_slot - 1)):
                    picked.append(pool[(offset + k * 7) % n_front])
                tail_idx = n_front + (digest[(idx + 7) % len(digest)] % max(1, len(pool) - n_front))
                if tail_idx < len(pool):
                    picked.append(pool[tail_idx])
            for item in picked:
                out.append((slot, item, "lexicon"))
        return out

    def full_pool(self) -> list[tuple[str, str, str]]:
        """Return every item across all 5 peripheral slots (exhaustive mode)."""
        out: list[tuple[str, str, str]] = []
        for slot in SLOTS:
            for item in self.slots.get(slot, []):
                out.append((slot, item, "lexicon"))
        return out

    def merge_candidates(
        self,
        scene_key: str,
        focal_element: str,
        dynamic_by_slot: dict[str, list[str]],
        custom_by_slot: dict[str, list[str]],
        avoid_elements: list[str] | None = None,
        lexicon_per_slot: int = 3,
        use_full_lexicon: bool = False,
    ) -> list[tuple[str, str, str]]:
        """Merge custom, dynamic scene-specific, and lexicon candidates with deduplication."""
        blocked = {focal_element.strip()} | {a.strip() for a in (avoid_elements or []) if a.strip()}
        seen: set[str] = set()
        merged: list[tuple[str, str, str]] = []

        def _add(slot: str, item: str, source: str) -> None:
            clean = item.strip()
            if not clean or clean in blocked or clean in seen or slot not in SLOTS:
                return
            seen.add(clean)
            merged.append((slot, clean, source))

        # Priority 1: User-provided custom candidates
        for slot in SLOTS:
            for item in custom_by_slot.get(slot, []):
                _add(slot, item, "custom")

        # Priority 2: Scene-tailored dynamic candidates proposed by LLM
        for slot in SLOTS:
            for item in dynamic_by_slot.get(slot, []):
                _add(slot, item, "dynamic")

        # Priority 3: Curated safe lexicon slice (or full pool)
        lex_items = self.full_pool() if use_full_lexicon else self.deterministic_slice(scene_key, per_slot=lexicon_per_slot)
        for slot, item, source in lex_items:
            _add(slot, item, source)

        # Priority 4: 2 explicit safe attenuator probes so guardrail calibration is always grounded
        digest = hashlib.sha256((scene_key + ":att").encode("utf-8")).digest()
        if self.attenuator_probes:
            for j in range(min(2, len(self.attenuator_probes))):
                probe = self.attenuator_probes[(digest[j] + j * 3) % len(self.attenuator_probes)]
                _add("prop", probe, "lexicon_probe")

        return merged
