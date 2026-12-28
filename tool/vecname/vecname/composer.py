"""Core 5-stage Behavioral PMI Scene Purpose & Storyboard (ネーム) Composer."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
import json
import re
import time
from typing import Any

from .client import LlamaServerClient
from .config import (
    SCHEMA_VERSION,
    SLOT_LABELS_JA,
    SLOTS,
    TOOL_VERSION,
    VALID_MODES,
    VALIDATED_EMOTIONS,
)
from .lexicon import SafeLexicon
from .models import (
    AuditReport,
    CandidateScore,
    CutDialogue,
    DialogueDesign,
    ElementAuditDiagnostic,
    NameStoryboard,
    PMIEvidence,
    RepairAction,
    SceneInput,
    ScenePurpose,
    SceneResult,
    SelectedElement,
    StoryboardCut,
    StoryInput,
)
from .pmi import BehavioralPMIScorer

JST = timezone(timedelta(hours=9))


def extract_json_object(text: str) -> dict[str, Any]:
    """Robustly parse a JSON object from LLM output (handles code fences & surrounding prose)."""
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    # Remove trailing commas before } or ]
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    obj = json.loads(cleaned)
    if not isinstance(obj, dict):
        raise ValueError("抽出されたJSONのルートがオブジェクトではありません。")
    return obj


class SceneStoryboardComposer:
    """Designs scene purposes, measures Behavioral PMI backing, composes ネーム, and audits/repairs."""

    def __init__(
        self,
        client: LlamaServerClient,
        lexicon: SafeLexicon | None = None,
        mode: str = "soft_menu_audit",
        lexicon_per_slot: int = 8,
        dynamic_per_slot: int = 4,
        use_full_lexicon: bool = False,
        owner_weights: dict[str, float] | None = None,
        seed: int = 4200,
        verbose: bool = True,
    ) -> None:
        if mode not in VALID_MODES:
            raise ValueError(f"未対応のモードです: {mode} (許可: {', '.join(VALID_MODES)})")
        self.client = client
        self.scorer = BehavioralPMIScorer(client)
        self.lexicon = lexicon or SafeLexicon()
        self.mode = mode
        self.lexicon_per_slot = lexicon_per_slot
        self.dynamic_per_slot = dynamic_per_slot
        self.use_full_lexicon = use_full_lexicon
        self.owner_weights = owner_weights or {}
        self.seed = seed
        self.verbose = verbose

    def _log(self, msg: str) -> None:
        if self.verbose:
            print(msg, flush=True)

    def _chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.5,
        max_tokens: int = 2400,
        seed: int | None = None,
    ) -> dict[str, Any]:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        raw = self.client.chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            reasoning_effort="low",
        )
        try:
            return extract_json_object(raw)
        except Exception:
            # Single repair retry with strict JSON formatting reminder
            retry_messages = [
                {"role": "system", "content": "あなたは厳密なJSONフォーマッタです。指定スキーマの有効なJSONオブジェクトのみを出力してください。説明文やマークダウンは一切書かないでください。"},
                {"role": "user", "content": f"以下の出力を破損のない単一のJSONオブジェクトに修正して返してください。\n\n{raw}"},
            ]
            repaired = self.client.chat(
                retry_messages,
                temperature=0.1,
                max_tokens=max_tokens,
                seed=seed,
                reasoning_effort="low",
            )
            return extract_json_object(repaired)

    # ------------------------------------------------------------------
    # Stage A: Scene Purpose & Dialogue-Intent Design (multi-scene arc)
    # ------------------------------------------------------------------
    def _plan_scene_purpose_and_dialogue(
        self,
        story: StoryInput,
        scene: SceneInput,
        order: int,
        prev_scene: SceneInput | None,
        next_scene: SceneInput | None,
    ) -> tuple[ScenePurpose, DialogueDesign]:
        prev_desc = (
            f"{prev_scene.scene_id}: 場面={prev_scene.context} / 目標感情={prev_scene.target_emotion} / 中心={prev_scene.focal_element}"
            if prev_scene
            else "なし（物語の冒頭）"
        )
        next_desc = (
            f"{next_scene.scene_id}: 場面={next_scene.context} / 目標感情={next_scene.target_emotion} / 中心={next_scene.focal_element}"
            if next_scene
            else "なし（物語の締め）"
        )

        sys_prompt = (
            "あなたは物語構成・演出設計の専門家です。各シーンの『物語上の目的』『受け手に生起させたい感情の裏付け』"
            "『セリフの発言の狙い（誰が何を狙って言うか・言外の裏付け）』を設計します。"
            "出力は必ず単一の有効なJSONオブジェクトのみにしてください。"
        )
        user_prompt = f"""作品タイトル：{story.title}
物語の前提：{story.premise or '（指定なし）'}
読後感・方針：{story.audience_note or '（指定なし）'}

対象シーン（全{len(story.scenes)}シーン中の第{order}シーン / {scene.scene_id}）：
- 場面(C)：{scene.context}
- 目標感情(M)：{scene.target_emotion}
- 中心要素(F)：{scene.focal_element}
- ユーザー指定の目的：{scene.purpose or '（未指定：前後の流れから設計せよ）'}
- 構成上の役割：{scene.narrative_role or '（未指定）'}
- 登場人物：{', '.join(scene.characters) if scene.characters else '（場面に自然な人物を想定）'}
- セリフの狙いヒント：{scene.dialogue_goal or '（未指定）'}

前シーン：{prev_desc}
次シーン：{next_desc}

重要：セリフは単なる状況説明にせず、『発言の行為目的（何を隠す／何を示す／相手との距離をどう変えるか）』と『言外の裏付け』を先に設計すること。

以下のJSONスキーマで出力せよ：
{{
  "narrative_function": "このシーンが物語全体で担う役割（1〜2文）",
  "emotional_goal": "受け手にどのような質・強度の「{scene.target_emotion}」を感じさせたいか（1〜2文）",
  "transition_from_prev": "前シーンからの感情の落差・引き継ぎ・緩急の設計（1〜2文）",
  "dialogue_design": {{
    "speaker": "主な発話者（または『無言／モノローグ』）",
    "speech_intent": "この人物が何を狙ってその一言を発するか（説明調を避ける）",
    "subtext": "言葉に出さない本音・裏付け・ためらい",
    "emotional_hook": "そのセリフ（または沈黙）が受け手の「{scene.target_emotion}」をどう強めるか"
  }}
}}"""
        data = self._chat_json(sys_prompt, user_prompt, temperature=0.45, max_tokens=1200, seed=self.seed + order * 10)
        dd = data.get("dialogue_design") or {}
        purpose = ScenePurpose(
            narrative_function=str(data.get("narrative_function") or scene.purpose or f"{scene.context}で{scene.focal_element}を提示する").strip(),
            emotional_goal=str(data.get("emotional_goal") or f"受け手に「{scene.target_emotion}」を明確に印象づける").strip(),
            transition_from_prev=str(data.get("transition_from_prev") or ("物語の起点" if prev_scene is None else f"前シーン「{prev_scene.target_emotion}」から「{scene.target_emotion}」へ転換")).strip(),
            rationale_summary="",  # Filled after PMI evidence + audit
        )
        dialogue_design = DialogueDesign(
            speaker=str(dd.get("speaker") or (scene.characters[0] if scene.characters else "主人公")).strip(),
            speech_intent=str(dd.get("speech_intent") or scene.dialogue_goal or "場面の空気を壊さずに内面の揺れを滲ませる").strip(),
            subtext=str(dd.get("subtext") or "直接言葉にしない余韻を残す").strip(),
            emotional_hook=str(dd.get("emotional_hook") or f"短い一言と間で「{scene.target_emotion}」の印象を定着させる").strip(),
        )
        return purpose, dialogue_design

    # ------------------------------------------------------------------
    # Stage B: Scene-Specific Dynamic Candidate Proposal
    # ------------------------------------------------------------------
    def _propose_dynamic_candidates(
        self,
        scene: SceneInput,
        purpose: ScenePurpose,
        order: int,
    ) -> dict[str, list[str]]:
        if self.dynamic_per_slot <= 0 or self.mode in {"free", "audit_only"}:
            return {s: [] for s in SLOTS}

        sys_prompt = (
            "あなたは映像・漫画の演出設計者です。与えられた場面(C)・目標感情(M)・中心要素(F)に対し、"
            "中心要素Fと重複せず、5つの周辺スロットごとに具体的な日本語の視覚・音響モチーフ候補を提案してください。"
            "各要素は短く具体的な名詞句（5〜14文字程度）にし、抽象語（例：『かっこいい感じ』『切ない雰囲気』）は禁止します。"
            "必ず単一の有効なJSONオブジェクトのみを出力してください。"
        )
        user_prompt = f"""場面(C)：{scene.context}
目標感情(M)：{scene.target_emotion}
中心要素(F)：{scene.focal_element}
シーンの目的：{purpose.narrative_function}

以下の5スロットについて、各 {self.dynamic_per_slot} 個ずつ具体的なモチーフ候補を挙げよ（Fの言い換え・類義語は禁止）。
JSONスキーマ：
{{
  "environment": ["...", "..."],
  "lighting": ["...", "..."],
  "prop": ["...", "..."],
  "framing": ["...", "..."],
  "dialogue_cue": ["...", "..."]
}}"""
        try:
            data = self._chat_json(sys_prompt, user_prompt, temperature=0.7, max_tokens=1000, seed=self.seed + order * 10 + 1)
        except Exception:
            return {s: [] for s in SLOTS}

        result: dict[str, list[str]] = {}
        for slot in SLOTS:
            vals = data.get(slot) or []
            if isinstance(vals, list):
                result[slot] = [str(v).strip() for v in vals if str(v).strip()][: self.dynamic_per_slot]
            else:
                result[slot] = []
        return result

    # ------------------------------------------------------------------
    # Stage D: Mode-Aware ネーム Storyboard Generation
    # ------------------------------------------------------------------
    def _draft_storyboard(
        self,
        story: StoryInput,
        scene: SceneInput,
        order: int,
        purpose: ScenePurpose,
        dialogue_design: DialogueDesign,
        pmi_data: dict[str, Any],
    ) -> tuple[NameStoryboard, list[tuple[str, str]]]:
        """Generate structured 4-cut ネーム and return (storyboard, extracted (slot, element) list)."""
        guidance_block = self._build_guidance_block(pmi_data)

        sys_prompt = (
            "あなたはプロの漫画ネーム構成・演出家です。与えられたシーンの目的、感情設計、セリフの意図に基づき、"
            "映像として立ち上がる4コマ構成の『ネーム案』を設計します。"
            "出力は必ず単一の有効なJSONオブジェクトのみにしてください。"
            "重要：『ΔM』『PMI』『台帳』『スコア』などの分析用語をセリフやト書きの中に絶対に出さないでください。"
        )

        user_prompt = f"""作品：{story.title}
対象シーン（第{order}シーン / {scene.scene_id}）：
- 場面(C)：{scene.context}
- 目標感情(M)：{scene.target_emotion}
- 中心要素(F)：{scene.focal_element}
- 登場人物：{', '.join(scene.characters) if scene.characters else dialogue_design.speaker}

【シーンの目的と感情設計】
- 物語上の機能：{purpose.narrative_function}
- 感情目標：{purpose.emotional_goal}
- 前シーンからの遷移：{purpose.transition_from_prev}

【セリフ設計（重要：説明調を避け、この意図に沿って1〜2コマに短い生きたセリフを配置せよ）】
- 発話者：{dialogue_design.speaker}
- 発言の狙い：{dialogue_design.speech_intent}
- 言外の裏付け：{dialogue_design.subtext}
- 受け手へのフック：{dialogue_design.emotional_hook}

{guidance_block}

以下のJSONスキーマで、4コマ構成のネーム案を作成せよ。
`used_peripheral_elements` には、このネーム内に実際に配置した周辺要素（中心要素F「{scene.focal_element}」以外の具体モチーフ）を、対応するスロット名と共に 3〜5 個正確に列挙すること。
{{
  "page_beat_summary": "この4コマでどう感情が立ち上がるかの流れ要約（1〜2文）",
  "used_peripheral_elements": [
    {{"slot": "environment|lighting|prop|framing|dialogue_cue", "element": "短い具体名詞句", "role_in_scene": "この要素が目標感情Mをどう支えるか"}}
  ],
  "cuts": [
    {{
      "cut_no": 1,
      "shot_size_and_angle": "構図・カメラ距離・アングル",
      "visual_description": "絵の内容（具体的な被写体・動き・背景）",
      "lighting_and_atmosphere": "光・色温度・空気感",
      "sound_or_sfx": "環境音・間・効果音",
      "dialogue": {{
        "speaker": "発話者（無言のコマは空文字）",
        "line": "短い生きたセリフ（無言のコマは空文字）",
        "intent": "このコマの発言または沈黙の狙い"
      }},
      "serving_elements": ["このコマに登場する中心・周辺要素名"],
      "cut_purpose": "このコマがシーンの目的と感情曲線で担う役割"
    }}
  ],
  "image_prompt_hints": ["絵作り・画像生成向けの具体的視覚キーワードを4〜6個"]
}}"""
        data = self._chat_json(sys_prompt, user_prompt, temperature=0.65, max_tokens=2600, seed=self.seed + order * 10 + 2)
        sb, used_pairs, _roles = self._parse_storyboard_json(data, scene)
        return sb, used_pairs

    def _build_guidance_block(self, pmi_data: dict[str, Any]) -> str:
        if self.mode in {"free", "audit_only"}:
            return "【演出方針】\n周辺要素（背景・光・小物・構図・音）は、場面と目標感情に最も自然に響くものを自由に設計してください。"

        amp_menu: list[CandidateScore] = pmi_data.get("amplifier_menu") or []
        att_guards: list[CandidateScore] = pmi_data.get("attenuator_guardrails") or []
        greedy_picks: list[CandidateScore] = pmi_data.get("greedy_picks") or []

        if self.mode == "hard_ledger":
            lines = ["【必須採用要素（厳格指定モード）】"]
            if greedy_picks:
                for p in greedy_picks:
                    lines.append(f"- [{SLOT_LABELS_JA.get(p.slot, p.slot)}] {p.element}")
                lines.append("上記の要素を必ずすべて組み込み、余計な別スロット要素を足しすぎないこと。")
            else:
                lines.append("- （追加候補なし。中心要素Fを軸に簡潔に構成せよ）")
            return "\n".join(lines)

        # soft_menu / soft_menu_audit (empirically aligned soft suggestion menu + attenuator guardrails)
        lines = [
            "【推奨モチーフ候補メニュー（ソフト提示・取捨選択自由）】",
            "以下はこの場面で目標感情を増幅または高水準で維持する傾向が確認された候補です。無理に全部使わず、物語と画作りに自然に噛み合うものを2〜3個選ぶか、同系統の具体要素に発展させて構いません（場面名の単なる繰り返しや、無関係な背景の詰め込みは避けてください）：",
        ]
        if amp_menu:
            for c in amp_menu[:8]:
                tier_tag = "増幅" if c.tier == "strict_amplifier" else "高水準維持"
                lines.append(f"- [{SLOT_LABELS_JA.get(c.slot, c.slot)} / {tier_tag}] {c.element}")
        else:
            lines.append("- （中心要素Fの印象がすでに強いため、引き算の演出・余白を重視せよ）")

        if att_guards:
            lines.append("")
            lines.append("【避けるべき減衰要素（この場面の目標感情を弱めるため持ち込まないこと）】")
            for a in att_guards[:5]:
                lines.append(f"- {a.element}")

        return "\n".join(lines)

    def _parse_storyboard_json(
        self, data: dict[str, Any], scene: SceneInput
    ) -> tuple[NameStoryboard, list[tuple[str, str]], dict[str, str]]:
        raw_cuts = data.get("cuts") or []
        cuts: list[StoryboardCut] = []
        for idx, rc in enumerate(raw_cuts, start=1):
            if not isinstance(rc, dict):
                continue
            rd = rc.get("dialogue") or {}
            if isinstance(rd, str):
                cut_dlg = CutDialogue(speaker="", line=rd, intent="")
            else:
                cut_dlg = CutDialogue(
                    speaker=str(rd.get("speaker") or "").strip(),
                    line=str(rd.get("line") or "").strip(),
                    intent=str(rd.get("intent") or "").strip(),
                )
            serving = rc.get("serving_elements") or []
            if not isinstance(serving, list):
                serving = [str(serving)]
            cuts.append(
                StoryboardCut(
                    cut_no=int(rc.get("cut_no") or idx),
                    shot_size_and_angle=str(rc.get("shot_size_and_angle") or "ミドルショット").strip(),
                    visual_description=str(rc.get("visual_description") or "").strip(),
                    lighting_and_atmosphere=str(rc.get("lighting_and_atmosphere") or "").strip(),
                    sound_or_sfx=str(rc.get("sound_or_sfx") or "").strip(),
                    dialogue=cut_dlg,
                    serving_elements=[str(x).strip() for x in serving if str(x).strip()],
                    cut_purpose=str(rc.get("cut_purpose") or "").strip(),
                )
            )
        if not cuts:
            cuts = [
                StoryboardCut(
                    cut_no=1,
                    shot_size_and_angle="ミドルショット",
                    visual_description=f"{scene.context}に佇む{scene.focal_element}を捉える。",
                    lighting_and_atmosphere="自然な採光",
                    sound_or_sfx="静かな環境音",
                    dialogue=CutDialogue(speaker="", line="", intent="導入の空気を提示"),
                    serving_elements=[scene.focal_element],
                    cut_purpose="場面と中心要素を提示する",
                )
            ]

        used_pairs: list[tuple[str, str]] = []
        role_map: dict[str, str] = {}
        raw_used = data.get("used_peripheral_elements") or []
        if isinstance(raw_used, list):
            for item in raw_used:
                if isinstance(item, dict):
                    slot = str(item.get("slot") or "prop").strip()
                    if slot not in SLOTS:
                        slot = "prop"
                    elem = str(item.get("element") or "").strip()
                    role = str(item.get("role_in_scene") or "").strip()
                    if elem and elem != scene.focal_element.strip():
                        used_pairs.append((slot, elem))
                        role_map[elem] = role
                elif isinstance(item, str) and item.strip():
                    used_pairs.append(("prop", item.strip()))

        # Fallback extraction from cuts' serving_elements if LLM omitted used_peripheral_elements
        if not used_pairs:
            seen = {scene.focal_element.strip()}
            for cut in cuts:
                for elem in cut.serving_elements:
                    if elem not in seen:
                        seen.add(elem)
                        used_pairs.append(("prop", elem))

        hints = data.get("image_prompt_hints") or []
        if not isinstance(hints, list):
            hints = [str(hints)]
        sb = NameStoryboard(
            page_beat_summary=str(data.get("page_beat_summary") or "").strip(),
            cuts=cuts,
            image_prompt_hints=[str(h).strip() for h in hints if str(h).strip()],
        )
        return sb, used_pairs, role_map

    # ------------------------------------------------------------------
    # Stage E: Targeted Repair (only on LOO-PMI flagged attenuators)
    # ------------------------------------------------------------------
    def _repair_storyboard(
        self,
        scene: SceneInput,
        order: int,
        storyboard: NameStoryboard,
        used_pairs: list[tuple[str, str]],
        diagnostics: list[ElementAuditDiagnostic],
        pmi_data: dict[str, Any],
    ) -> tuple[NameStoryboard, list[tuple[str, str]], list[RepairAction]]:
        """Replace flagged attenuators with PMI-verified amplifiers and revise affected cuts."""
        by_slot: dict[str, list[CandidateScore]] = pmi_data.get("by_slot") or {}
        amp_menu: list[CandidateScore] = pmi_data.get("amplifier_menu") or []

        # If in audit_only mode, we haven't scored candidates yet — score a quick lexicon slice now!
        if not amp_menu:
            quick_cands = self.lexicon.deterministic_slice(
                f"{scene.scene_id}:{scene.context}:{scene.target_emotion}", per_slot=8
            )
            quick_pmi = self.scorer.evaluate_candidates(
                scene.context,
                scene.target_emotion,
                scene.focal_element,
                quick_cands,
                owner_weights=self.owner_weights,
                top_cond_slots=2,
                cond_top_k_per_slot=2,
            )
            by_slot = quick_pmi["by_slot"]
            amp_menu = quick_pmi["amplifier_menu"]

        existing_names = {e for _, e in used_pairs} | {scene.focal_element.strip()}
        actions: list[RepairAction] = []
        updated_pairs: list[tuple[str, str]] = list(used_pairs)

        attenuating_diags = [d for d in diagnostics if d.verdict == "attenuates"]
        # Sort worst first, repair up to 2 elements per scene to keep edits surgical
        attenuating_diags.sort(key=lambda d: (d.delta_m_vs_f, d.delta_m_solo))

        for diag in attenuating_diags[:2]:
            # Prefer same-slot strict amplifier or ceiling supporter that strictly beats the flagged element
            slot_pool = [
                c
                for c in by_slot.get(diag.slot, [])
                if c.element not in existing_names
                and c.delta_m_vs_f > max(diag.delta_m_vs_f + 0.25, -0.45)
            ]
            if not slot_pool:
                slot_pool = [
                    c
                    for c in amp_menu
                    if c.element not in existing_names
                    and c.delta_m_vs_f > max(diag.delta_m_vs_f + 0.25, -0.45)
                ]
            if not slot_pool:
                continue
            rep = slot_pool[0]
            existing_names.add(rep.element)
            actions.append(
                RepairAction(
                    removed_element=diag.element,
                    removed_slot=diag.slot,
                    removed_delta_m_vs_f=diag.delta_m_vs_f,
                    removed_delta_m_loo=diag.delta_m_loo,
                    replacement_element=rep.element,
                    replacement_slot=rep.slot,
                    replacement_delta_m_vs_f=rep.delta_m_vs_f,
                    reason=(
                        f"実測PMIで「{diag.element}」が減衰判定（ΔM1={diag.delta_m_vs_f:+.3f}, "
                        f"ΔM_solo={diag.delta_m_solo:+.3f}）となったため、検証済み候補「{rep.element}」"
                        f"（ΔM1={rep.delta_m_vs_f:+.3f}, tier={rep.tier}）へ差し替え。"
                    ),
                )
            )
            updated_pairs = [
                (rep.slot, rep.element) if e == diag.element else (s, e) for s, e in updated_pairs
            ]

        if not actions:
            return storyboard, used_pairs, []

        swap_desc = "\n".join(
            f"- 削除：「{a.removed_element}」→ 差し替え：「{a.replacement_element}」（スロット：{SLOT_LABELS_JA.get(a.replacement_slot, a.replacement_slot)}）"
            for a in actions
        )
        sys_prompt = (
            "あなたは漫画ネームの演出修正担当です。元のネーム構成の良さ・流れ・セリフの切れ味を保ったまま、"
            "指定された要素の差し替えだけを自然に反映してください。"
            "出力は必ず元のネームと同じJSONスキーマの単一JSONオブジェクトのみにしてください。"
            "分析用語（PMI、ΔMなど）は絶対に書かないでください。"
        )
        user_prompt = f"""場面(C)：{scene.context} / 目標感情(M)：{scene.target_emotion} / 中心要素(F)：{scene.focal_element}

【差し替え指示】
{swap_desc}

【元のネームJSON】
{json.dumps(storyboard.to_dict(), ensure_ascii=False, indent=2)}

上記差し替えを該当コマの描写・光/空気・音/間・serving_elements・image_prompt_hintsに自然に反映し、"
`used_peripheral_elements` を含めた完全なJSONオブジェクトを返せ。
`used_peripheral_elements` には次の最終要素リストを必ず反映せよ：
{json.dumps([{'slot': s, 'element': e} for s, e in updated_pairs], ensure_ascii=False)}"""

        try:
            revised_json = self._chat_json(
                sys_prompt, user_prompt, temperature=0.45, max_tokens=2600, seed=self.seed + order * 10 + 5
            )
            revised_sb, _, _ = self._parse_storyboard_json(revised_json, scene)
            return revised_sb, updated_pairs, actions
        except Exception:
            return storyboard, used_pairs, []

    # ------------------------------------------------------------------
    # Public Entry Point: Compose Full Storyboard
    # ------------------------------------------------------------------
    def compose_story(self, story: StoryInput) -> dict[str, Any]:
        """Execute the full pipeline for every scene in the story outline."""
        t_start = time.perf_counter()
        model_id = self.client.model_name()
        scene_results: list[SceneResult] = []
        arc_entries: list[dict[str, Any]] = []

        self._log(f"[vecname] 開始: 『{story.title}』 ({len(story.scenes)}シーン, mode={self.mode}, model={model_id})")

        for idx, scene in enumerate(story.scenes):
            order = idx + 1
            prev_scene = story.scenes[idx - 1] if idx > 0 else None
            next_scene = story.scenes[idx + 1] if idx + 1 < len(story.scenes) else None
            self._log(f"  [{order}/{len(story.scenes)}] {scene.scene_id}: C={scene.context} / M={scene.target_emotion} / F={scene.focal_element}")

            # Stage A: Purpose & Dialogue-Intent Design
            purpose, dialogue_design = self._plan_scene_purpose_and_dialogue(story, scene, order, prev_scene, next_scene)

            # Stage B + C: Candidate Pool & Validated Behavioral PMI Scoring
            if self.mode in {"free", "audit_only"}:
                s0 = self.scorer.score(scene.context, [], scene.target_emotion)
                sf = self.scorer.score(scene.context, [scene.focal_element], scene.target_emotion)
                pmi_data: dict[str, Any] = {
                    "baseline_empty_score": round(s0, 4),
                    "baseline_empty_prob": round(1.0 / (1.0 + pow(2.718281828459045, -s0)), 4) if s0 >= 0 else round(pow(2.718281828459045, s0) / (1.0 + pow(2.718281828459045, s0)), 4),
                    "focal_score": round(sf, 4),
                    "focal_prob": round(1.0 / (1.0 + pow(2.718281828459045, -sf)), 4) if sf >= 0 else round(pow(2.718281828459045, sf) / (1.0 + pow(2.718281828459045, sf)), 4),
                    "focal_lift": round(sf - s0, 4),
                    "all_scores": [],
                    "by_slot": {},
                    "amplifier_menu": [],
                    "attenuator_guardrails": [],
                    "greedy_picks": [],
                    "greedy_composite_score": round(sf, 4),
                }
                pool_size = 0
            else:
                dynamic_by_slot = self._propose_dynamic_candidates(scene, purpose, order)
                merged_cands = self.lexicon.merge_candidates(
                    scene_key=f"{scene.scene_id}:{scene.context}:{scene.target_emotion}:{scene.focal_element}",
                    focal_element=scene.focal_element,
                    dynamic_by_slot=dynamic_by_slot,
                    custom_by_slot=scene.custom_candidates,
                    avoid_elements=scene.avoid_elements,
                    lexicon_per_slot=self.lexicon_per_slot,
                    use_full_lexicon=self.use_full_lexicon,
                )
                pool_size = len(merged_cands)
                pmi_data = self.scorer.evaluate_candidates(
                    scene.context,
                    scene.target_emotion,
                    scene.focal_element,
                    merged_cands,
                    owner_weights=self.owner_weights,
                )

            # Stage D: Draft ネーム
            draft_sb, draft_pairs = self._draft_storyboard(story, scene, order, purpose, dialogue_design, pmi_data)

            # Stage E: Pairwise + Solo + LOO PMI Audit on actual drafted elements
            draft_pair_mean, draft_comp, draft_diags, flagged = self.scorer.audit_elements(
                scene.context, scene.target_emotion, scene.focal_element, draft_pairs
            )

            final_sb = draft_sb
            final_pairs = draft_pairs
            final_pair_mean = draft_pair_mean
            final_comp = draft_comp
            final_diags = draft_diags
            repair_triggered = False
            repair_accepted = False
            repair_actions: list[RepairAction] = []
            post_diags: list[ElementAuditDiagnostic] = []
            repair_note = "減衰要素なし（差し替え不要）"

            should_repair = self.mode in {"soft_menu_audit", "audit_only"} and bool(flagged)
            if should_repair:
                repair_triggered = True
                cand_sb, cand_pairs, actions = self._repair_storyboard(
                    scene, order, draft_sb, draft_pairs, draft_diags, pmi_data
                )
                if actions:
                    post_pair_mean, post_comp, post_diags, _post_flagged = self.scorer.audit_elements(
                        scene.context, scene.target_emotion, scene.focal_element, cand_pairs
                    )
                    # Monotonic safety gate: accept if pairwise mean strictly improves AND composite does not worsen
                    if post_pair_mean > draft_pair_mean and post_comp >= draft_comp:
                        final_sb = cand_sb
                        final_pairs = cand_pairs
                        final_pair_mean = post_pair_mean
                        final_comp = post_comp
                        final_diags = post_diags
                        repair_accepted = True
                        repair_actions = actions
                        repair_note = (
                            f"差し替え採用：ペア平均PMI {draft_pair_mean:+.3f} → {post_pair_mean:+.3f} "
                            f"({post_pair_mean - draft_pair_mean:+.3f}) / 合成PMI {draft_comp:+.3f} → {post_comp:+.3f} "
                            f"({post_comp - draft_comp:+.3f})"
                        )
                    else:
                        repair_actions = actions
                        repair_note = (
                            f"差し替え不採用（単調改善ゲート）：候補のペア平均 {post_pair_mean:+.3f} (原案 {draft_pair_mean:+.3f}) / "
                            f"合成 {post_comp:+.3f} (原案 {draft_comp:+.3f}) のため原案を保持"
                        )
                else:
                    repair_note = "減衰要素を検出したが適切な代替候補がなく原案を保持"
            elif flagged:
                repair_note = f"監査のみモード（mode={self.mode}）のため減衰警告 {len(flagged)} 件を記録し原案を保持"

            pair_delta = round(final_pair_mean - pmi_data["focal_score"], 4)
            net_amp = round(final_comp - pmi_data["focal_score"], 4)
            repaired_set = {a.replacement_element for a in repair_actions} if repair_accepted else set()

            selected_elements: list[SelectedElement] = []
            for d in final_diags:
                status = "repaired" if d.element in repaired_set else d.verdict
                role_text = self._describe_element_role(d, scene.target_emotion, status)
                selected_elements.append(
                    SelectedElement(
                        slot=d.slot,
                        element=d.element,
                        delta_m_vs_f=d.delta_m_vs_f,
                        delta_m_solo=d.delta_m_solo,
                        delta_m_loo=d.delta_m_loo,
                        status=status,
                        role_in_scene=role_text,
                    )
                )

            # Grounded, honest rationale summary backed by actual PMI numbers
            pos_names = [e.element for e in selected_elements if e.status in {"amplifies", "supports", "repaired"}]
            att_names = [e.element for e in selected_elements if e.status == "attenuates"]
            if pos_names and not att_names:
                verdict_phrase = (
                    f"選択要素（{', '.join(pos_names)}）はいずれも減衰せず目標感情「{scene.target_emotion}」を支えている"
                    f"（ペア平均PMI {final_pair_mean:+.2f}, F単体比 {pair_delta:+.2f}）。"
                )
            elif pos_names and att_names:
                verdict_phrase = (
                    f"増幅・支持要素（{', '.join(pos_names)}）が主軸を担う一方、"
                    f"残存減衰警告（{', '.join(att_names)}）あり（ペア平均PMI {final_pair_mean:+.2f}, F単体比 {pair_delta:+.2f}）。"
                )
            else:
                verdict_phrase = (
                    f"中心要素Fの単独強度が高く、周辺要素はペア平均PMI {final_pair_mean:+.2f}（F単体比 {pair_delta:+.2f}）。"
                    f"減衰警告要素（{', '.join(att_names) if att_names else 'なし'}）の取捨をオーナー確認で調整する設計。"
                )

            purpose.rationale_summary = (
                f"場面「{scene.context}」で中心要素「{scene.focal_element}」単体の行動PMIは "
                f"{pmi_data['focal_score']:+.2f}（空場面比 {pmi_data['focal_lift']:+.2f}）。"
                + verdict_phrase
            )

            audit_report = AuditReport(
                draft_extracted_elements=[e for _, e in draft_pairs],
                draft_element_diagnostics=draft_diags,
                flagged_attenuators=flagged,
                repair_triggered=repair_triggered,
                repair_actions=repair_actions,
                post_repair_diagnostics=post_diags,
                repair_accepted=repair_accepted,
                repair_note=repair_note,
            )

            pmi_evidence = PMIEvidence(
                baseline_empty_score=pmi_data["baseline_empty_score"],
                baseline_empty_prob=pmi_data["baseline_empty_prob"],
                focal_score=pmi_data["focal_score"],
                focal_prob=pmi_data["focal_prob"],
                focal_lift=pmi_data["focal_lift"],
                draft_pairwise_mean_score=draft_pair_mean,
                final_pairwise_mean_score=final_pair_mean,
                pairwise_mean_delta_vs_f=pair_delta,
                draft_composite_score=draft_comp,
                final_composite_score=final_comp,
                net_amplification=net_amp,
                candidate_pool_size=pool_size,
                amplifier_menu=pmi_data["amplifier_menu"][:10],
                attenuator_guardrails=pmi_data["attenuator_guardrails"][:6],
                audit=audit_report,
            )

            val_status = (
                "step2_4_validated" if scene.target_emotion in VALIDATED_EMOTIONS else "newly_tested_unvalidated"
            )
            scene_res = SceneResult(
                scene_id=scene.scene_id,
                order=order,
                context=scene.context,
                target_emotion=scene.target_emotion,
                focal_element=scene.focal_element,
                emotion_validation_status=val_status,
                scene_purpose=purpose,
                pmi_evidence=pmi_evidence,
                selected_elements=selected_elements,
                dialogue_design=dialogue_design,
                name_storyboard=final_sb,
            )
            scene_results.append(scene_res)

            final_att_count = sum(1 for d in final_diags if d.verdict == "attenuates")
            arc_entries.append(
                {
                    "scene_id": scene.scene_id,
                    "order": order,
                    "context": scene.context,
                    "target_emotion": scene.target_emotion,
                    "focal_element": scene.focal_element,
                    "narrative_role": scene.narrative_role or purpose.narrative_function[:24],
                    "transition_from_prev": purpose.transition_from_prev,
                    "baseline_empty_score": pmi_data["baseline_empty_score"],
                    "focal_score": pmi_data["focal_score"],
                    "draft_pairwise_mean_score": draft_pair_mean,
                    "final_pairwise_mean_score": final_pair_mean,
                    "pairwise_mean_delta_vs_f": pair_delta,
                    "draft_composite_score": draft_comp,
                    "final_composite_score": final_comp,
                    "net_amplification": net_amp,
                    "flagged_attenuators_count": len(flagged),
                    "final_attenuators_count": final_att_count,
                    "repair_accepted": repair_accepted,
                }
            )
            self._log(
                f"    -> S0={pmi_data['baseline_empty_score']:+.2f}, SF={pmi_data['focal_score']:+.2f}, "
                f"PairMean={draft_pair_mean:+.2f}->{final_pair_mean:+.2f} (dF {pair_delta:+.2f}), "
                f"Comp={draft_comp:+.2f}->{final_comp:+.2f}, flagged={len(flagged)}->{final_att_count}, repaired={repair_accepted}"
            )

        total_wall = time.perf_counter() - t_start
        return {
            "schema_version": SCHEMA_VERSION,
            "generated_at": datetime.now(JST).isoformat(timespec="seconds"),
            "tool_version": TOOL_VERSION,
            "run_config": {
                "mode": self.mode,
                "server_url": self.client.base_url,
                "model": model_id,
                "pmi_method": "mode_2a_log_odds_strong_vs_weak",
                "candidate_strategy": (
                    "none_audit_only"
                    if self.mode in {"free", "audit_only"}
                    else ("full_lexicon_plus_dynamic" if self.use_full_lexicon else "hybrid_dynamic_plus_lexicon")
                ),
                "lexicon_per_slot": self.lexicon_per_slot,
                "dynamic_per_slot": self.dynamic_per_slot,
                "seed": self.seed,
            },
            "telemetry": self.client.telemetry.summary(total_wall_sec=total_wall),
            "story": {
                "title": story.title,
                "premise": story.premise,
                "audience_note": story.audience_note,
                "scene_count": len(scene_results),
                "emotional_arc": arc_entries,
            },
            "scenes": [sr.to_dict() for sr in scene_results],
        }

    @staticmethod
    def _describe_element_role(diag: ElementAuditDiagnostic, target_emotion: str, status: str) -> str:
        slot_ja = SLOT_LABELS_JA.get(diag.slot, diag.slot)
        if status == "repaired":
            return (
                f"[{slot_ja}] 監査差し替えで採用。F併置 ΔM1={diag.delta_m_vs_f:+.3f}、"
                f"単独リフト ΔM_solo={diag.delta_m_solo:+.3f} で「{target_emotion}」を補強。"
            )
        if status == "amplifies":
            return (
                f"[{slot_ja}] F併置 ΔM1={diag.delta_m_vs_f:+.3f}（厳密増幅）、"
                f"単独リフト ΔM_solo={diag.delta_m_solo:+.3f} で「{target_emotion}」を増幅。"
            )
        if status == "supports":
            return (
                f"[{slot_ja}] 天井帯の高水準支持（F併置 ΔM1={diag.delta_m_vs_f:+.3f}, "
                f"単独リフト ΔM_solo={diag.delta_m_solo:+.3f}）。Fの強度を損なわず「{target_emotion}」を維持。"
            )
        if status == "attenuates":
            return (
                f"[{slot_ja}] 減衰警告（F併置 ΔM1={diag.delta_m_vs_f:+.3f}, 単独リフト={diag.delta_m_solo:+.3f}）。"
                "演出上の対比意図がない限り差し替えまたは削除を推奨。"
            )
        return (
            f"[{slot_ja}] 中立補助（F併置 ΔM1={diag.delta_m_vs_f:+.3f}, 単独リフト={diag.delta_m_solo:+.3f}）。"
            f"場面の自然さを保ちつつ「{target_emotion}」を大きく損なわない補助要素。"
        )
