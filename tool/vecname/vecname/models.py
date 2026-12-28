"""Typed data models and input validation for vecname."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
import json

from .config import SLOTS


@dataclass
class SceneInput:
    scene_id: str
    context: str
    target_emotion: str
    focal_element: str
    purpose: str = ""
    narrative_role: str = ""
    characters: list[str] = field(default_factory=list)
    dialogue_goal: str = ""
    custom_candidates: dict[str, list[str]] = field(default_factory=dict)
    avoid_elements: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StoryInput:
    title: str
    scenes: list[SceneInput]
    premise: str = ""
    audience_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CandidateScore:
    slot: str
    element: str
    source: str  # "dynamic" | "lexicon" | "custom"
    score_with_f: float
    delta_m_vs_f: float
    delta_m_solo: float | None = None
    delta_m_cond: float | None = None
    synergy: float | None = None
    tier: str = "strict_amplifier"  # "strict_amplifier" | "ceiling_support" | "attenuator" | "neutral"
    owner_preference_weight: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ElementAuditDiagnostic:
    slot: str
    element: str
    score_with_f: float
    delta_m_vs_f: float
    delta_m_solo: float
    delta_m_loo: float
    verdict: str  # "amplifies" | "supports" | "neutral" | "attenuates"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RepairAction:
    removed_element: str
    removed_slot: str
    removed_delta_m_vs_f: float
    removed_delta_m_loo: float
    replacement_element: str
    replacement_slot: str
    replacement_delta_m_vs_f: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AuditReport:
    draft_extracted_elements: list[str] = field(default_factory=list)
    draft_element_diagnostics: list[ElementAuditDiagnostic] = field(default_factory=list)
    flagged_attenuators: list[str] = field(default_factory=list)
    repair_triggered: bool = False
    repair_actions: list[RepairAction] = field(default_factory=list)
    post_repair_diagnostics: list[ElementAuditDiagnostic] = field(default_factory=list)
    repair_accepted: bool = False
    repair_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PMIEvidence:
    baseline_empty_score: float
    baseline_empty_prob: float
    focal_score: float
    focal_prob: float
    focal_lift: float
    draft_pairwise_mean_score: float
    final_pairwise_mean_score: float
    pairwise_mean_delta_vs_f: float
    draft_composite_score: float
    final_composite_score: float
    net_amplification: float
    candidate_pool_size: int
    amplifier_menu: list[CandidateScore] = field(default_factory=list)
    attenuator_guardrails: list[CandidateScore] = field(default_factory=list)
    audit: AuditReport = field(default_factory=AuditReport)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScenePurpose:
    narrative_function: str
    emotional_goal: str
    transition_from_prev: str
    rationale_summary: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SelectedElement:
    slot: str
    element: str
    delta_m_vs_f: float
    delta_m_solo: float
    delta_m_loo: float
    status: str  # "amplifies" | "supports" | "neutral" | "repaired" | "attenuates"
    role_in_scene: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DialogueDesign:
    speaker: str
    speech_intent: str
    subtext: str
    emotional_hook: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CutDialogue:
    speaker: str
    line: str
    intent: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StoryboardCut:
    cut_no: int
    shot_size_and_angle: str
    visual_description: str
    lighting_and_atmosphere: str
    sound_or_sfx: str
    dialogue: CutDialogue
    serving_elements: list[str]
    cut_purpose: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class NameStoryboard:
    page_beat_summary: str
    cuts: list[StoryboardCut]
    image_prompt_hints: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SceneResult:
    scene_id: str
    order: int
    context: str
    target_emotion: str
    focal_element: str
    emotion_validation_status: str
    scene_purpose: ScenePurpose
    pmi_evidence: PMIEvidence
    selected_elements: list[SelectedElement]
    dialogue_design: DialogueDesign
    name_storyboard: NameStoryboard
    owner_feedback: dict[str, Any] = field(
        default_factory=lambda: {"overall_rating": None, "element_tags": {}, "notes": ""}
    )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_story_input(path: str | Path) -> StoryInput:
    """Load and validate a StoryInput from JSON or YAML file."""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() in {".yaml", ".yml"}:
        try:
            import yaml  # type: ignore
        except ImportError as exc:
            raise RuntimeError("YAML入力を読むには PyYAML が必要です（JSON入力は標準ライブラリのみで動作します）。") from exc
        raw = yaml.safe_load(text)
    else:
        raw = json.loads(text)

    return parse_story_dict(raw)


def parse_story_dict(raw: dict[str, Any]) -> StoryInput:
    """Validate and parse a raw dict into StoryInput."""
    if not isinstance(raw, dict):
        raise ValueError("入力ルートはオブジェクト（dict）である必要があります。")
    raw_scenes = raw.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ValueError("入力には1件以上の要素を持つ 'scenes' リストが必要です。")

    scenes: list[SceneInput] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_scenes, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"scenes[{idx - 1}] はオブジェクトである必要があります。")
        context = str(item.get("context") or item.get("C") or "").strip()
        target_emotion = str(item.get("target_emotion") or item.get("M") or "").strip()
        focal_element = str(item.get("focal_element") or item.get("F") or "").strip()
        if not context or not target_emotion or not focal_element:
            raise ValueError(
                f"scenes[{idx - 1}] には context(C), target_emotion(M), focal_element(F) がすべて必須です。"
            )
        scene_id = str(item.get("scene_id") or item.get("id") or f"S{idx:02d}").strip()
        if scene_id in seen_ids:
            raise ValueError(f"重複した scene_id が検出されました: {scene_id}")
        seen_ids.add(scene_id)

        raw_custom = item.get("custom_candidates") or {}
        custom_candidates: dict[str, list[str]] = {}
        if isinstance(raw_custom, dict):
            for slot_name, vals in raw_custom.items():
                if slot_name not in SLOTS:
                    raise ValueError(f"未定義のスロット名です: {slot_name} (許可: {', '.join(SLOTS)})")
                if isinstance(vals, list):
                    custom_candidates[slot_name] = [str(v).strip() for v in vals if str(v).strip()]

        scenes.append(
            SceneInput(
                scene_id=scene_id,
                context=context,
                target_emotion=target_emotion,
                focal_element=focal_element,
                purpose=str(item.get("purpose") or "").strip(),
                narrative_role=str(item.get("narrative_role") or "").strip(),
                characters=[str(c).strip() for c in (item.get("characters") or []) if str(c).strip()],
                dialogue_goal=str(item.get("dialogue_goal") or "").strip(),
                custom_candidates=custom_candidates,
                avoid_elements=[str(a).strip() for a in (item.get("avoid_elements") or []) if str(a).strip()],
            )
        )

    return StoryInput(
        title=str(raw.get("title") or "無題のネーム構成").strip(),
        premise=str(raw.get("premise") or "").strip(),
        audience_note=str(raw.get("audience_note") or "").strip(),
        scenes=scenes,
    )
