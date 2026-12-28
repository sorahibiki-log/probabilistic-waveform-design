# -*- coding: utf-8 -*-
"""
EXP-D プロトコル v2 実行エンジン (expd_pipeline.py)

Phase I (事前設計台帳の独立性確認 + INV-01 因果ミニマルペア反事実ΔMスクリーニング・リファイン循環 + EXP-A比較)
Phase II (Arm F 自由生成 + Arm D1 ソフト指針＋INV-03語調ガード＋INV-04状態ロック付き初稿生成)
Phase III (全系統検品 + INV-05双極レンジ診断 + INV-06コピー慣性検出付き白紙ピンポイント改稿＆多基準単調改善ゲート)
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from expd_instruments import (
    ALL_AXES_MAP,
    OP010_AXES,
    LlamaClient,
    analyze_approach_a,
    analyze_approach_b_and_inv03,
    analyze_approach_e,
    audit_state_invariants_and_voice,
    compute_dynamics_and_lag1,
    compute_trajectory_fidelity,
    diagnose_bipolar_revision_targets,
    evaluate_v2_monotonic_gate,
    measure_copy_inertia,
    measure_trajectory,
    parse_scenes_from_markdown,
)

BASE_AXES = [a["id"] for a in OP010_AXES]


# =============================================================================
# Phase I: 目標波形独立性確認 + 事前反事実 ΔM スクリーニング + リファイン循環
# =============================================================================

def check_target_independence(
    ledger: Dict[str, Any],
    root_dir: Path,
    extra_ledgers: Optional[List[Tuple[str, Path]]] = None,
) -> Dict[str, Any]:
    target_grid = ledger["creator_intended_trajectory_12"]
    results: Dict[str, Any] = {}

    # vs EXP-B 乱歩『二銭銅貨』・『恐ろしき錯誤』
    expb_cf_path = root_dir / "materials-expb" / "results" / "approach_c_f.json"
    if expb_cf_path.exists():
        expb_cf = json.loads(expb_cf_path.read_text(encoding="utf-8"))
        for key, label in [("masterpiece", "vs_expb_nisen_doka"), ("control", "vs_expb_osoroshiki_sakugo")]:
            traj = expb_cf[key]["trajectory"]
            fid = compute_trajectory_fidelity(traj, target_grid, BASE_AXES)
            results[label] = {
                "cosine_z_shape": fid["cosine_z_shape"],
                "mean_per_axis_pearson_r": fid["mean_per_axis_pearson_r"],
                "per_axis_pearson_r": fid["per_axis_pearson_r"],
            }

    # vs EXP-C 『十三番目の音叉』
    expc_ledger_path = root_dir / "materials-expc" / "demo" / "design_ledger.json"
    if expc_ledger_path.exists():
        expc_l = json.loads(expc_ledger_path.read_text(encoding="utf-8"))
        expc_pseudo_traj = [
            {"scene_id": row["scene_id"], "pmi": row["target_1to5"]}
            for row in expc_l["creator_intended_trajectory_12"]
        ]
        fid = compute_trajectory_fidelity(expc_pseudo_traj, target_grid, BASE_AXES)
        results["vs_expc_thirteenth_tuning_fork"] = {
            "cosine_z_shape": fid["cosine_z_shape"],
            "mean_per_axis_pearson_r": fid["mean_per_axis_pearson_r"],
            "per_axis_pearson_r": fid["per_axis_pearson_r"],
        }

    # vs 他の EXP-D タスク
    for lbl, p in (extra_ledgers or []):
        if p.exists():
            ol = json.loads(p.read_text(encoding="utf-8"))
            pseudo_traj = [
                {"scene_id": row["scene_id"], "pmi": row["target_1to5"]}
                for row in ol["creator_intended_trajectory_12"]
            ]
            fid = compute_trajectory_fidelity(pseudo_traj, target_grid, BASE_AXES)
            results[f"vs_{lbl}"] = {
                "cosine_z_shape": fid["cosine_z_shape"],
                "mean_per_axis_pearson_r": fid["mean_per_axis_pearson_r"],
            }
    return results


def run_phase1_screening(
    client: LlamaClient,
    ledger: Dict[str, Any],
    root_dir: Path,
    extra_ledgers: Optional[List[Tuple[str, Path]]] = None,
) -> Dict[str, Any]:
    ext_axes = ledger.get("extended_axes") or []
    all_axes = BASE_AXES + [a for a in ext_axes if a not in BASE_AXES]

    indep = check_target_independence(ledger, root_dir, extra_ledgers=extra_ledgers)

    probes_out = []
    for pr in ledger.get("phase1_probes", []):
        pmi_w = client.score_axes(pr["text_with"], all_axes, tag_prefix=f"p1_{pr['id']}_w")
        pmi_wo = client.score_axes(pr["text_without"], all_axes, tag_prefix=f"p1_{pr['id']}_wo")
        delta = {ax: round(pmi_w[ax] - pmi_wo[ax], 4) for ax in all_axes}
        intended = pr["intended_axes"]
        mean_int = round(sum(delta[a] for a in intended) / max(len(intended), 1), 4)

        kind = pr["kind"]
        if kind == "anti_pattern_check":
            decision = "GUARDRAIL_CONFIRMED" if mean_int < 0 else "GUARDRAIL_UNCONFIRMED"
        elif kind == "planned_trough":
            suppress_axes = pr.get("suppress_axes") or []
            mean_sup = (
                round(sum(delta[a] for a in suppress_axes) / max(len(suppress_axes), 1), 4)
                if suppress_axes
                else 0.0
            )
            decision = "PASS_ADOPT" if (mean_int > 0.30 and mean_sup < -0.30) else "WEAK_REFINE"
        else:
            if mean_int > 0.30:
                decision = "PASS_ADOPT"
            elif mean_int > 0.0:
                decision = "WEAK_REFINE"
            else:
                decision = "FAIL_REJECT"

        probes_out.append(
            {
                "id": pr["id"],
                "kind": kind,
                "desc": pr["desc"],
                "intended_axes": intended,
                "suppress_axes": pr.get("suppress_axes", []),
                "pmi_with": pmi_w,
                "pmi_without": pmi_wo,
                "delta_with_minus_without": delta,
                "mean_intended_delta": mean_int,
                "decision": decision,
            }
        )

    # INV-01: 事前スクリーニング→棄却・リファイン循環の実証（V1弱案 vs V2因果具体化案）
    refine_out = []
    for ref in ledger.get("phase1_refine_pairs", []):
        intended = ref["intended_axes"]
        pmi_base = client.score_axes(ref["text_neutral"], all_axes, tag_prefix=f"p1ref_{ref['id']}_base")
        pmi_v1 = client.score_axes(ref["text_v1_weak"], all_axes, tag_prefix=f"p1ref_{ref['id']}_v1")
        pmi_v2 = client.score_axes(ref["text_v2_refined"], all_axes, tag_prefix=f"p1ref_{ref['id']}_v2")
        d_v1 = {ax: round(pmi_v1[ax] - pmi_base[ax], 4) for ax in all_axes}
        d_v2 = {ax: round(pmi_v2[ax] - pmi_base[ax], 4) for ax in all_axes}
        m_v1 = round(sum(d_v1[a] for a in intended) / max(len(intended), 1), 4)
        m_v2 = round(sum(d_v2[a] for a in intended) / max(len(intended), 1), 4)
        refine_out.append(
            {
                "id": ref["id"],
                "desc": ref["desc"],
                "intended_axes": intended,
                "v1_mean_intended_delta": m_v1,
                "v1_decision": "PASS_ADOPT" if m_v1 > 0.30 else ("WEAK_REFINE" if m_v1 > 0 else "FAIL_REJECT"),
                "v2_mean_intended_delta": m_v2,
                "v2_decision": "PASS_ADOPT" if m_v2 > 0.30 else ("WEAK_REFINE" if m_v2 > 0 else "FAIL_REJECT"),
                "refine_gain": round(m_v2 - m_v1, 4),
                "delta_v1": d_v1,
                "delta_v2": d_v2,
            }
        )

    # FM-7 検証：同一因果小道具に対する EXP-A 単語タグ形式 vs 文章対比の比較
    wordtag_out = []
    for wt in ledger.get("expa_wordtag_checks", []):
        ctx = wt["context"]
        emo = wt["emotion"]
        focal = wt["focal"]
        s_empty = client.score_expa_wordtag(ctx, [], emo, tag=f"wt_{wt['scene_id']}_empty")
        s_focal = client.score_expa_wordtag(ctx, [focal], emo, tag=f"wt_{wt['scene_id']}_focal")
        cands = []
        for c in wt["candidates"]:
            s_fx = client.score_expa_wordtag(ctx, [focal, c["element"]], emo, tag=f"wt_{wt['scene_id']}_fx")
            s_solo = client.score_expa_wordtag(ctx, [c["element"]], emo, tag=f"wt_{wt['scene_id']}_solo")
            dm1 = s_fx - s_focal
            dmsolo = s_solo - s_empty
            status = "amplifies" if dm1 > 0 else ("attenuates" if (dm1 < -0.20 and dmsolo < 0.20) else "supports")
            cands.append(
                {
                    "slot": c["slot"],
                    "element": c["element"],
                    "is_causal_prop": c.get("is_causal_prop", False),
                    "s_fx": round(s_fx, 4),
                    "delta_m1_vs_f": round(dm1, 4),
                    "delta_m_solo": round(dmsolo, 4),
                    "status": status,
                }
            )
        wordtag_out.append(
            {
                "scene_id": wt["scene_id"],
                "context": ctx,
                "emotion": emo,
                "focal": focal,
                "s_empty": round(s_empty, 4),
                "s_focal": round(s_focal, 4),
                "candidates": cands,
            }
        )

    return {
        "work_id": ledger["work_id"],
        "title": ledger["title"],
        "axes_measured": all_axes,
        "target_independence_check": indep,
        "phase1_pre_design_probes": probes_out,
        "phase1_refine_loop_inv01": refine_out,
        "expa_wordtag_comparison_fm7": wordtag_out,
    }


# =============================================================================
# Phase II: 3幕×4シーン分割・全履歴継承生成（Arm F / Arm D1）
# =============================================================================

SYSTEM_STORYBOARD = (
    "あなたは商業漫画の優秀な構成作家・ネームライターです。"
    "安全で読み応えのある全12シーンの漫画ネーム構成書を、指定された書式に従って日本語で執筆します。"
    "出力は必ず指定されたシーン見出し（### シーンXX：タイトル）と各シーン5コマ（**コマ1（...）** 〜 **コマ5（...）**）の"
    "本文のみとし、メタ解説・設計メモ・スコア・分析コメント・前置き・後書きは一切書かないでください。"
)


def _format_premise_block(ledger: Dict[str, Any]) -> str:
    p = ledger["premise"]
    chars = "\n".join(f"- {c['name']}：{c['role']}" for c in p["characters"])
    return (
        f"【作品タイトル】{ledger['title']}\n"
        f"【ジャンル】{ledger['genre']}\n"
        f"【舞台・状況】{p['setting']}\n"
        f"【登場人物】\n{chars}\n"
        f"【物語の核心・あらすじ】{p['core_conflict']}\n"
    )


def _format_act_scenes_free(ledger: Dict[str, Any], act_num: int) -> str:
    rows = [r for r in ledger["creator_intended_trajectory_12"] if r["act"] == act_num]
    lines = []
    for r in rows:
        lines.append(f"- {r['scene_id'].replace('S', 'シーン')}：{r['title_hint']}")
    return "\n".join(lines)


def _describe_scene_emotion_soft(row: Dict[str, Any], all_axes: List[str]) -> str:
    t = row["target_1to5"]
    high = [f"{ALL_AXES_MAP[a]['label']}({t[a]})" for a in all_axes if a in t and t[a] >= 4]
    low = [f"{ALL_AXES_MAP[a]['label']}({t[a]})" for a in all_axes if a in t and t[a] <= 1]
    mid = [f"{ALL_AXES_MAP[a]['label']}({t[a]})" for a in all_axes if a in t and 2 <= t[a] <= 3]
    parts = []
    if high:
        parts.append("強く立てる：" + "・".join(high))
    if low:
        parts.append("意図的に抑える（抜き）：" + "・".join(low))
    if mid:
        parts.append("中庸：" + "・".join(mid))
    return " ／ ".join(parts)


def _format_act_scenes_designed(
    ledger: Dict[str, Any],
    act_num: int,
    all_axes: List[str],
    adopted_elements: List[str],
) -> str:
    rows = [r for r in ledger["creator_intended_trajectory_12"] if r["act"] == act_num]
    blocks = []
    for r in rows:
        emo_line = _describe_scene_emotion_soft(r, all_axes)
        state_hint = r.get("state_checkpoint", "")
        st_str = f"\n  ・数値・状態チェックポイント：{state_hint}" if state_hint else ""
        blocks.append(
            f"- {r['scene_id'].replace('S', 'シーン')}：{r['title_hint']}\n"
            f"  ・場面の物語機能：{r['scene_purpose']}\n"
            f"  ・感情メリハリ指針：{emo_line}{st_str}"
        )

    logic = "\n".join(f"- {x}" for x in ledger["premise"]["human_owned_logic_constraints"])
    promote = "\n".join(f"- {x}" for x in ledger["operator_and_guardrail_rules"]["promote"])
    forbid = "\n".join(f"- {x}" for x in ledger["operator_and_guardrail_rules"]["forbid_attenuators"])
    voices = "\n".join(
        f"- {v['speaker_label']}：{v['voice_rule']}" for v in ledger.get("persona_voice_locks", [])
    )
    menu = "\n".join(f"- {x}" for x in adopted_elements) if adopted_elements else "- （台帳のキーストーンを自然に活かす）"

    return (
        "【この幕で書く4シーンの目的と感情メリハリ】\n"
        + "\n".join(blocks)
        + "\n\n【絶対に守る論理・数値の連続性制約】\n"
        + logic
        + "\n\n【キャラクター口調・呼び方ロック（厳守）】\n"
        + voices
        + "\n\n【事前検証済みソフトメニュー（無理に詰め込まず場面に自然に活かす）】\n"
        + menu
        + "\n\n【演出促進オペレータ】\n"
        + promote
        + "\n\n【減衰回避＆語調ドリフト抑止ガードレール（厳守）】\n"
        + forbid
        + "\n- セリフ冒頭の「……（三点リーダー）」多用を厳禁（全セリフの15%以下）。「……うん。」「……そう。」のような単調な相槌反復を避け、生き生きとした自然な掛け合いと言い切りで感情の落差を出すこと。"
    )


def generate_3act_storyboard(
    client: LlamaClient,
    ledger: Dict[str, Any],
    mode: str,  # "free" or "designed"
    adopted_elements: Optional[List[str]] = None,
    base_seed: int = 5100,
) -> str:
    ext_axes = ledger.get("extended_axes") or []
    all_axes = BASE_AXES + [a for a in ext_axes if a not in BASE_AXES]
    premise_blk = _format_premise_block(ledger)

    acts_text: List[str] = []
    act_ranges = [(1, "01", "04"), (2, "05", "08"), (3, "09", "12")]

    for act_num, s_from, s_to in act_ranges:
        prev_history = "\n\n".join(acts_text)
        hist_blk = (
            f"\n\n【直前までの完成済みネーム（そのまま連続させて続けること。重複させないこと）】\n{prev_history}\n"
            if prev_history
            else ""
        )
        fmt_rule = (
            f"\n【出力形式（厳守）】\n"
            f"- 必ず第{act_num}幕の4シーン（### シーン{s_from}：〜 から ### シーン{s_to}：〜 まで）のみを出力する。\n"
            f"- 各シーンは必ず5コマ構成（**コマ1（カメラ・場面）** 〜 **コマ5（カメラ・場面）**）。\n"
            f"- 各コマは「ト書き（具体的な視覚描写・小道具・数値・表情）」と「キャラ名「セリフ」」で書く。\n"
            f"- 1発話は20〜75字程度の自然な掛け合いを基本とし、極端な短発話オウム返しや長大独白を避ける。\n"
            f"- 前置き・後書き・解説・番号漏れは禁止。シーン{s_to}のコマ5まで完全に書き切ること。"
        )

        if mode == "free":
            act_guide = f"【第{act_num}幕のシーン見出し目安】\n{_format_act_scenes_free(ledger, act_num)}"
            user_prompt = (
                f"{premise_blk}\n{act_guide}{hist_blk}{fmt_rule}\n\n"
                f"上記の設定に基づき、第{act_num}幕（シーン{s_from}〜シーン{s_to}）を自由な発想で面白く執筆してください。"
            )
            tag = f"{ledger['work_id']}_arm_f_act{act_num}"
            seed = base_seed + act_num
        else:
            act_guide = _format_act_scenes_designed(ledger, act_num, all_axes, adopted_elements or [])
            user_prompt = (
                f"{premise_blk}\n{act_guide}{hist_blk}{fmt_rule}\n\n"
                f"上記の設計意図・メリハリ指針・論理制約・口調ロックを自然に活かし、第{act_num}幕（シーン{s_from}〜シーン{s_to}）を執筆してください。"
            )
            tag = f"{ledger['work_id']}_arm_d1_act{act_num}"
            seed = base_seed + 100 + act_num

        out = client.chat_generate(
            SYSTEM_STORYBOARD,
            user_prompt,
            temperature=0.65,
            max_tokens=3600,
            seed=seed,
            tag=tag,
            reasoning_effort="low",
        )
        acts_text.append(out.strip())

    return "\n\n".join(acts_text).strip() + "\n"


# =============================================================================
# Phase III: 全系統検品 + 事後反事実監査 + 白紙ピンポイント改稿ループ
# =============================================================================

def run_post_counterfactual_audit(
    client: LlamaClient,
    scenes: List[Dict[str, Any]],
    cf_specs: List[Dict[str, Any]],
    all_axes: List[str],
    tag_prefix: str,
) -> List[Dict[str, Any]]:
    by_id = {sc["scene_id"]: sc for sc in scenes}
    out = []
    for spec in cf_specs:
        sid = spec["scene_id"]
        if sid not in by_id:
            continue
        orig_text = by_id[sid]["text"]
        cf_text = orig_text
        replaced_hits = 0
        for pat, repl in spec["replacements"]:
            new_t, n_sub = re.subn(pat, repl, cf_text)
            replaced_hits += n_sub
            cf_text = new_t

        ex_orig = orig_text[:550]
        ex_cf = cf_text[:550]
        pmi_orig = client.score_axes(ex_orig, all_axes, tag_prefix=f"{tag_prefix}_{spec['id']}_orig")
        pmi_cf = client.score_axes(ex_cf, all_axes, tag_prefix=f"{tag_prefix}_{spec['id']}_cf")
        delta = {ax: round(pmi_orig[ax] - pmi_cf[ax], 4) for ax in all_axes}
        out.append(
            {
                "id": spec["id"],
                "scene_id": sid,
                "desc": spec["desc"],
                "replaced_hits": replaced_hits,
                "delta_orig_minus_cf": delta,
            }
        )
    return out


def evaluate_arm_full(
    client: LlamaClient,
    ledger: Dict[str, Any],
    md_text: str,
    arm_id: str,
    run_cf_audit: bool = False,
) -> Dict[str, Any]:
    ext_axes = ledger.get("extended_axes") or []
    all_axes = BASE_AXES + [a for a in ext_axes if a not in BASE_AXES]
    scenes = parse_scenes_from_markdown(md_text, 12)
    target_grid = ledger["creator_intended_trajectory_12"]

    app_a = analyze_approach_a(scenes)
    app_b = analyze_approach_b_and_inv03(md_text)
    app_e = analyze_approach_e(scenes)
    traj = measure_trajectory(client, scenes, all_axes, tag_prefix=f"{ledger['work_id']}_{arm_id}")
    dyn_base = compute_dynamics_and_lag1(traj, BASE_AXES)
    dyn_all = compute_dynamics_and_lag1(traj, all_axes)
    fid_base = compute_trajectory_fidelity(traj, target_grid, BASE_AXES)
    fid_all = compute_trajectory_fidelity(traj, target_grid, all_axes)

    inv04 = audit_state_invariants_and_voice(
        scenes,
        ledger.get("state_invariants", []),
        ledger.get("persona_voice_locks", []),
    )

    cf_audit = []
    if run_cf_audit and ledger.get("post_counterfactual_specs"):
        cf_audit = run_post_counterfactual_audit(
            client, scenes, ledger["post_counterfactual_specs"], all_axes, tag_prefix=f"{ledger['work_id']}_{arm_id}_cf"
        )

    return {
        "arm_id": arm_id,
        "n_scenes": len(scenes),
        "total_chars": len(md_text),
        "approach_a": app_a,
        "approach_b_and_inv03": app_b,
        "approach_e": app_e,
        "trajectory": traj,
        "dynamics_base6": dyn_base,
        "dynamics_all_axes": dyn_all,
        "fidelity_base6": fid_base,
        "fidelity_all_axes": fid_all,
        "inv04_audit": inv04,
        "post_counterfactual_audit": cf_audit,
    }


def rewrite_single_scene_blank(
    client: LlamaClient,
    ledger: Dict[str, Any],
    scenes: List[Dict[str, Any]],
    scene_id: str,
    reasons: List[str],
    all_axes: List[str],
    seed: int,
    tag: str,
) -> str:
    """
    INV-06: 元原稿を一切貼らずに（Anti-Anchoring）、確定プロット・双極修正指示・
    前後シーン接続（末尾/冒頭）・状態チェックポイント・口調ロックだけを渡して白紙から書き下ろす。
    """
    idx = int(scene_id[1:]) - 1
    row = ledger["creator_intended_trajectory_12"][idx]
    prev_tail = scenes[idx - 1]["text"][-280:] if idx > 0 else "（これが冒頭シーン01です）"
    next_head = scenes[idx + 1]["text"][:280] if idx + 1 < len(scenes) else "（これが最終シーン12です）"

    emo_line = _describe_scene_emotion_soft(row, all_axes)
    voices = "\n".join(
        f"- {v['speaker_label']}：{v['voice_rule']}" for v in ledger.get("persona_voice_locks", [])
    )
    logic = "\n".join(f"- {x}" for x in ledger["premise"]["human_owned_logic_constraints"])
    reasons_blk = "\n".join(f"- {r}" for r in reasons)
    state_cp = row.get("state_checkpoint", "（前後シーンと数値・時系列を完全に一致させること）")

    # 強いピーク／抑制の具体演出ヒントを自動付与
    t_map = row["target_1to5"]
    extra_hints = []
    for ax in all_axes:
        if ax not in t_map:
            continue
        if t_map[ax] == 5:
            extra_hints.append(f"・【最重要ピーク】「{ALL_AXES_MAP[ax]['label']}」を5コマ全体で決定的に高める具体的な行動・物理変化・鮮明なセリフを描く。")
        elif t_map[ax] == 1:
            extra_hints.append(f"・【明確な抜き】「{ALL_AXES_MAP[ax]['label']}」の要素（不吉さ・切迫・過度な達成感など）をこのシーンでは意図的に排除し、対照的な空気を保つ。")

    user_prompt = (
        f"{_format_premise_block(ledger)}\n"
        f"【白紙から書き下ろす対象シーン】\n"
        f"- シーン見出し：### シーン{idx + 1:02d}：{row['title_hint']}\n"
        f"- 物語上の確定機能：{row['scene_purpose']}\n"
        f"- 目標感情メリハリ：{emo_line}\n"
        f"- 数値・状態チェックポイント（絶対厳守）：{state_cp}\n\n"
        f"【今回のピンポイント改稿で必ず達成すべき診断修正ポイント】\n{reasons_blk}\n"
        + ("\n".join(extra_hints) + "\n\n" if extra_hints else "\n")
        + f"【論理・連続性制約】\n{logic}\n\n"
        f"【キャラクター口調・呼び方ロック（厳守）】\n{voices}\n\n"
        f"【直前シーン末尾（接続確認用）】\n{prev_tail}\n\n"
        f"【直後シーン冒頭（接続確認用）】\n{next_head}\n\n"
        f"【書式・語調ガード（厳守）】\n"
        f"- `### シーン{idx + 1:02d}：{row['title_hint']}` から始め、必ず5コマ（**コマ1（...）** 〜 **コマ5（...）**）を書く。\n"
        f"- 冒頭「……（三点リーダー）」付きセリフは全コマ合計で1回以内。言い切りと生き生きした掛け合いで書く。\n"
        f"- 前置き・解説・メタ語彙は一切禁止。ネーム本文のみを出力すること。"
    )

    out = client.chat_generate(
        SYSTEM_STORYBOARD,
        user_prompt,
        temperature=0.72,
        max_tokens=1500,
        seed=seed,
        tag=tag,
        reasoning_effort="low",
    )
    # 念のため見出し補完
    clean = out.strip()
    if not re.match(r"^#{2,4}\s*シーン", clean):
        clean = f"### シーン{idx + 1:02d}：{row['title_hint']}\n\n" + clean
    return clean


def rebuild_markdown_from_scenes(scenes: List[Dict[str, Any]]) -> str:
    return "\n\n".join(sc["text"].strip() for sc in scenes).strip() + "\n"


def run_revision_round(
    client: LlamaClient,
    ledger: Dict[str, Any],
    base_md: str,
    base_eval: Dict[str, Any],
    round_num: int,
    max_targets: int = 4,
    base_seed: int = 7000,
) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    ext_axes = ledger.get("extended_axes") or []
    all_axes = BASE_AXES + [a for a in ext_axes if a not in BASE_AXES]
    scenes = parse_scenes_from_markdown(base_md, 12)

    # 基準6軸の診断を主軸に、拡張軸アラートも併合
    diag_base = diagnose_bipolar_revision_targets(
        base_eval["fidelity_base6"],
        base_eval["dynamics_base6"],
        ledger["creator_intended_trajectory_12"],
        base_eval["inv04_audit"],
        BASE_AXES,
        max_targets=max_targets,
    )
    selected = diag_base["selected_targets"]

    # 隣接する改稿対象シーン同士の整合性を保つため、必ずシーン番号昇順（S01->S12）で逐次書き下ろす
    selected_ordered = sorted(selected, key=lambda x: int(x["scene_id"][1:]))

    new_scenes = [dict(sc) for sc in scenes]
    copy_checks = []
    rewritten_ids = []

    for k, tgt in enumerate(selected_ordered):
        sid = tgt["scene_id"]
        idx = int(sid[1:]) - 1
        old_text = scenes[idx]["text"]
        new_text = rewrite_single_scene_blank(
            client,
            ledger,
            new_scenes,
            sid,
            tgt["reasons"],
            all_axes,
            seed=base_seed + round_num * 50 + k,
            tag=f"{ledger['work_id']}_rev_r{round_num}_{sid}",
        )
        ci = measure_copy_inertia(old_text, new_text)
        ci["scene_id"] = sid
        copy_checks.append(ci)
        new_scenes[idx]["text"] = new_text
        new_scenes[idx]["char_len"] = len(new_text)
        rewritten_ids.append(sid)

    new_md = rebuild_markdown_from_scenes(new_scenes)
    new_eval = evaluate_arm_full(client, ledger, new_md, arm_id=f"arm_d{round_num + 1}", run_cf_audit=True)

    gate = evaluate_v2_monotonic_gate(
        base_eval["fidelity_base6"],
        new_eval["fidelity_base6"],
        base_eval["inv04_audit"],
        new_eval["inv04_audit"],
        base_eval["approach_b_and_inv03"],
        new_eval["approach_b_and_inv03"],
        copy_checks,
    )

    rev_log = {
        "round": round_num,
        "arm_id": f"arm_d{round_num + 1}",
        "diagnosis": diag_base,
        "rewritten_scenes": rewritten_ids,
        "copy_inertia_checks": copy_checks,
        "monotonic_gate_v2": gate,
    }
    return new_md, new_eval, rev_log
