"""Machine-readable (JSON) and human-readable (Markdown) storyboard formatters."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import SLOT_LABELS_JA


def write_json(result: dict[str, Any], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def render_markdown(result: dict[str, Any]) -> str:
    """Render a complete Japanese human-readable ネーム構成書 from storyboard result dict."""
    story = result.get("story") or {}
    cfg = result.get("run_config") or {}
    tel = result.get("telemetry") or {}
    scenes = result.get("scenes") or []

    lines: list[str] = []
    lines.append(f"# ネーム構成書：{story.get('title', '無題')}")
    lines.append("")
    if story.get("premise"):
        lines.append(f"- **あらすじ・前提**：{story['premise']}")
    if story.get("audience_note"):
        lines.append(f"- **狙う読後感・方針**：{story['audience_note']}")
    lines.append(
        f"- **生成日時**：{result.get('generated_at', '')} / **ツール**：`vecname` v{result.get('tool_version', '')} (schema v{result.get('schema_version', '')})"
    )
    lines.append(
        f"- **実行モード**：`{cfg.get('mode', '')}` / **PMI方式**：`{cfg.get('pmi_method', '')}` / **モデル**：`{cfg.get('model', '')}`"
    )
    lines.append(
        f"- **実測テレメトリ**：PMIコール {tel.get('pmi_calls', 0)}回（平均 {tel.get('pmi_latency_mean_sec', 0):.3f}s, p95 {tel.get('pmi_latency_p95_sec', 0):.3f}s, キャッシュヒット {tel.get('pmi_cache_hits', 0)}回） / "
        f"チャット生成 {tel.get('chat_calls', 0)}回 / 総トークン prompt={tel.get('prompt_tokens', 0)}, completion={tel.get('completion_tokens', 0)} / 総経過 {tel.get('total_wall_sec', 0):.1f}秒"
    )
    lines.append("")

    # Overall Emotional Arc Summary Table
    lines.append("## 全体感情アーク & 実測PMI増幅サマリー")
    lines.append("")
    lines.append("| # | ID | 場面 (C) | 目標感情 (M) | 中心要素 (F) | S(空) | S(F) | ペア平均(原案→最終) | F比差 | 合成(原案→最終) | 監査・差し替え |")
    lines.append("|---|---|---|---|---|---:|---:|---:|---:|---:|---|")
    for arc in story.get("emotional_arc") or []:
        rem_att = arc.get("final_attenuators_count", arc.get("flagged_attenuators_count", 0))
        if arc.get("repair_accepted"):
            audit_tag = f"差し替え採用（残警告 {rem_att}件）"
        elif rem_att > 0:
            audit_tag = f"減衰警告 {rem_att}件"
        else:
            audit_tag = "良好（減衰なし）"
        d_pm = arc.get("draft_pairwise_mean_score", arc.get("draft_composite_score", 0))
        f_pm = arc.get("final_pairwise_mean_score", arc.get("final_composite_score", 0))
        p_df = arc.get("pairwise_mean_delta_vs_f", arc.get("net_amplification", 0))
        lines.append(
            f"| {arc.get('order')} | {arc.get('scene_id')} | {arc.get('context')} | {arc.get('target_emotion')} | "
            f"{arc.get('focal_element')} | {arc.get('baseline_empty_score', 0):+.2f} | {arc.get('focal_score', 0):+.2f} | "
            f"{d_pm:+.2f} → **{f_pm:+.2f}** | **{p_df:+.2f}** | "
            f"{arc.get('draft_composite_score', 0):+.2f} → {arc.get('final_composite_score', 0):+.2f} | {audit_tag} |"
        )
    lines.append("")
    lines.append("> **指標の注記**：Mode 2A PMI（Step 2検証済み）はペア `[F, x]` で最も校正されており、4〜5要素を1行に同時列挙するとリスト長希釈が起きるため、本ツールは **ペア平均 `mean S(C, [F, x])`** と **全要素合成 `S(C, [F]+E)`** の両方を併記する。")
    lines.append("")

    # Per-Scene Detailed ネーム Sections
    for sc in scenes:
        sid = sc.get("scene_id", "")
        order = sc.get("order", "")
        ctx = sc.get("context", "")
        emo = sc.get("target_emotion", "")
        focal = sc.get("focal_element", "")
        vstat = sc.get("emotion_validation_status", "")
        vbadge = "Step 2–4 検証済み感情" if vstat == "step2_4_validated" else "新規感情（Step 2–4 未検証・実測値参照）"

        purpose = sc.get("scene_purpose") or {}
        pmi = sc.get("pmi_evidence") or {}
        audit = pmi.get("audit") or {}
        dlg = sc.get("dialogue_design") or {}
        sb = sc.get("name_storyboard") or {}

        lines.append("---")
        lines.append("")
        lines.append(f"## Scene {order} [{sid}]：{ctx}（目標感情：{emo} ／ 中心要素：{focal}）")
        lines.append("")
        lines.append(f"> **感情検証区分**：{vbadge}")
        lines.append("")

        lines.append("### 1. シーンの目的と感情の裏付け")
        lines.append(f"- **物語上の機能**：{purpose.get('narrative_function', '')}")
        lines.append(f"- **受け手の感情目標**：{purpose.get('emotional_goal', '')}")
        lines.append(f"- **前シーンからの遷移**：{purpose.get('transition_from_prev', '')}")
        lines.append(f"- **実測PMIによる裏付け要約**：{purpose.get('rationale_summary', '')}")
        lines.append("")

        lines.append("### 2. 実測PMIデータと選択要素（裏付け根拠）")
        lines.append(
            f"- **ベースライン比較**：空場面 `S(C, ∅)` = `{pmi.get('baseline_empty_score', 0):+.3f}` (p={pmi.get('baseline_empty_prob', 0):.3f}) "
            f"→ 中心要素単独 `S(C, [F])` = `{pmi.get('focal_score', 0):+.3f}` (p={pmi.get('focal_prob', 0):.3f}, 単独リフト `{pmi.get('focal_lift', 0):+.3f}`)"
        )
        lines.append(
            f"- **ペア平均PMI（リスト長希釈耐性あり）**：原案 `{pmi.get('draft_pairwise_mean_score', 0):+.3f}` "
            f"→ **最終 `{pmi.get('final_pairwise_mean_score', 0):+.3f}`（F比 `{pmi.get('pairwise_mean_delta_vs_f', 0):+.3f}`）**"
        )
        lines.append(
            f"- **全要素合成PMI（参考値）**：原案 `{pmi.get('draft_composite_score', 0):+.3f}` "
            f"→ 最終 `{pmi.get('final_composite_score', 0):+.3f}`（F比 `{pmi.get('net_amplification', 0):+.3f}`）"
        )
        lines.append(f"- **PMI監査・差し替え判定**：{audit.get('repair_note', '')}")
        lines.append("")

        sel_elems = sc.get("selected_elements") or []
        if sel_elems:
            lines.append("#### 採用された周辺要素（最終ネーム構成に仕える要素）")
            lines.append("")
            lines.append("| スロット | 要素 | ΔM1 (vs F) | ΔM_solo (vs 空) | ΔMLOO | 状態 | シーン内での役割 |")
            lines.append("|---|---|---:|---:|---:|---|---|")
            for el in sel_elems:
                slot_ja = SLOT_LABELS_JA.get(el.get("slot", ""), el.get("slot", ""))
                lines.append(
                    f"| {slot_ja} | **{el.get('element', '')}** | {el.get('delta_m_vs_f', 0):+.3f} | "
                    f"{el.get('delta_m_solo', 0):+.3f} | {el.get('delta_m_loo', 0):+.3f} | `{el.get('status', '')}` | {el.get('role_in_scene', '')} |"
                )
            lines.append("")

        rep_actions = audit.get("repair_actions") or []
        if rep_actions:
            lines.append("#### 監査による差し替え記録")
            for act in rep_actions:
                lines.append(
                    f"- 削除：`{act.get('removed_element')}` (ΔM1={act.get('removed_delta_m_vs_f', 0):+.3f}, LOO={act.get('removed_delta_m_loo', 0):+.3f}) "
                    f"→ 置換：`{act.get('replacement_element')}` (ΔM1={act.get('replacement_delta_m_vs_f', 0):+.3f}) — {act.get('reason', '')}"
                )
            lines.append("")

        guards = pmi.get("attenuator_guardrails") or []
        if guards:
            guard_str = " / ".join(f"{g.get('element')} ({g.get('delta_m_vs_f', 0):+.2f})" for g in guards[:5])
            lines.append(f"- **回避した減衰ガードレール（ΔM < 0）**：{guard_str}")
            lines.append("")

        lines.append("### 3. セリフ設計（発言の狙い層）")
        lines.append(f"- **発話者**：{dlg.get('speaker', '')}")
        lines.append(f"- **発言の狙い**：{dlg.get('speech_intent', '')}")
        lines.append(f"- **言外の裏付け**：{dlg.get('subtext', '')}")
        lines.append(f"- **受け手への感情フック**：{dlg.get('emotional_hook', '')}")
        lines.append("")

        lines.append("### 4. ネーム構成（コマ割り詳細）")
        if sb.get("page_beat_summary"):
            lines.append(f"**シーンの流れ**：{sb['page_beat_summary']}")
            lines.append("")

        for cut in sb.get("cuts") or []:
            cno = cut.get("cut_no", "")
            cdlg = cut.get("dialogue") or {}
            dlg_line = cdlg.get("line", "")
            dlg_spk = cdlg.get("speaker", "")
            dlg_int = cdlg.get("intent", "")
            serving = "、".join(cut.get("serving_elements") or [])
            lines.append(f"#### コマ {cno}（{cut.get('shot_size_and_angle', '')}）")
            lines.append(f"- **このコマの目的**：{cut.get('cut_purpose', '')}")
            lines.append(f"- **絵の内容**：{cut.get('visual_description', '')}")
            lines.append(f"- **光・空気**：{cut.get('lighting_and_atmosphere', '')}")
            lines.append(f"- **音・間**：{cut.get('sound_or_sfx', '')}")
            if dlg_line:
                lines.append(f"- **セリフ**：{dlg_spk}「{dlg_line}」（狙い：{dlg_int}）")
            else:
                lines.append(f"- **セリフ**：（無言／間 — {dlg_int or '視覚と空気で語る'}）")
            lines.append(f"- **仕える要素**：{serving}")
            lines.append("")

        hints = sb.get("image_prompt_hints") or []
        if hints:
            lines.append(f"- **画像生成・作画向け視覚キーワード**：{', '.join(hints)}")
            lines.append("")

        lines.append("#### オーナー確認欄（Personal-G2 キャリブレーション用）")
        lines.append("- [ ] 狙った感情が立っている（Amplified） / [ ] 中立（Neutral） / [ ] 減衰・違和感あり（Attenuated）")
        lines.append("- メモ：")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def write_markdown(result: dict[str, Any], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_markdown(result), encoding="utf-8")
    return p
