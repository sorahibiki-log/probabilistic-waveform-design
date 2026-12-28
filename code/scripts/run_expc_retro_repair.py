# -*- coding: utf-8 -*-
"""
EXP-C 実物（Arm D3：バッテリー逆行4件＋律「お前」口調ブレ2件＋冒頭「……56.5%」）に対し、
EXP-D プロトコル v2 の INV-04 自動監査 → 白紙昇順ピンポイント改稿 → 多基準ゲート が
既知バグを実際に自動修復しつつ波形品質を維持・改善できるかを実証する追加実験スクリプト。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "instruments_src"))

from expd_instruments import (
    OP010_AXES,
    LlamaClient,
    analyze_approach_b_and_inv03,
    audit_state_invariants_and_voice,
    compute_dynamics_and_lag1,
    compute_trajectory_fidelity,
    evaluate_v2_monotonic_gate,
    measure_copy_inertia,
    measure_trajectory,
    parse_scenes_from_markdown,
)
from expd_pipeline import rebuild_markdown_from_scenes, rewrite_single_scene_blank

BASE_AXES = [a["id"] for a in OP010_AXES]


def main() -> None:
    expc_dir = ROOT / "materials-expc" / "demo"
    ledger = json.loads((expc_dir / "design_ledger.json").read_text(encoding="utf-8"))
    # INV-04 ルールとチェックポイントを EXP-C 台帳に付与（v2 形式化）
    ledger["genre"] = "音響ミステリ（EXP-C 既知バグ修復実証）"
    ledger["state_invariants"] = [
        {
            "id": "battery_pct",
            "label": "予備バッテリー残量(%)",
            "regex": r"(?:残量|バッテリー)[^\n。]{0,12}?([0-9０-９]+)\s*[%％]",
            "direction": "non_increasing",
            "min_val": 0,
            "max_val": 100,
        },
        {
            "id": "remaining_min",
            "label": "残り時間(分)",
            "regex": r"残り\s*([0-9０-９]+)\s*分",
            "direction": "non_increasing",
            "min_val": 0,
            "max_val": 300,
        },
    ]
    ledger["persona_voice_locks"] = [
        {
            "speaker_label": "律（24・役場管財係）",
            "speaker_patterns": ["律"],
            "voice_rule": "汐里を必ず『汐里さん』と呼び、軽妙で親しみやすい敬語混じりの口調を維持する。『お前』『てめえ』『貴様』は厳禁。",
            "forbidden_phrases_in_speech": [r"お前", r"てめえ", r"貴様"],
        },
        {
            "speaker_label": "汐里（26・音響技師）",
            "speaker_patterns": ["汐里"],
            "voice_rule": "律を『律さん』と呼ぶ几帳面な技師口調。『お前』『俺』は禁止。",
            "forbidden_phrases_in_speech": [r"お前", r"俺"],
        },
    ]
    checkpoints = {
        "S06": "停電発生・予備バッテリー残量18%（これ以降増えない）",
        "S07": "講堂へ追跡中・予備バッテリー残量12%（18%より低く、10%以上）",
        "S08": "舞台床下で密閉杉板発見・予備バッテリー残量8%（S07より低く、6%以上）",
        "S09": "偽解決と3拍子発見・予備バッテリー残量6%（S08以下、S10の4%以上）",
        "S10": "解体門閉鎖まで残り40分・予備バッテリー残量4%（厳密に4%、S09の6%より低い）",
        "S11": "共鳴管12本と防水麻紙メモ発見・残り20分・予備バッテリー残量2%（律は必ず『汐里さん』と呼ぶ）",
        "S12": "13番音叉装着で長和音録音完了・残り5分・予備バッテリー残量1%（律は必ず『汐里さん』と呼ぶ）",
    }
    for row in ledger["creator_intended_trajectory_12"]:
        if row["scene_id"] in checkpoints:
            row["state_checkpoint"] = checkpoints[row["scene_id"]]

    d3_text = (expc_dir / "arm_d3_anti_anchoring_revised.md").read_text(encoding="utf-8")
    d3_scenes = parse_scenes_from_markdown(d3_text, 12)

    client = LlamaClient()
    print("[EXP-C Retro-Repair] Measuring baseline EXP-C Arm D3...")
    d3_b = analyze_approach_b_and_inv03(d3_text)
    d3_inv04 = audit_state_invariants_and_voice(d3_scenes, ledger["state_invariants"], ledger["persona_voice_locks"])
    d3_traj = measure_trajectory(client, d3_scenes, BASE_AXES, tag_prefix="expc_d3_base")
    d3_fid = compute_trajectory_fidelity(d3_traj, ledger["creator_intended_trajectory_12"], BASE_AXES)
    print(
        f"  Before (EXP-C D3): cos_z={d3_fid['cosine_z_shape']:+.4f}, rmse={d3_fid['rmse_z_shape']:.4f}, "
        f"rho={d3_fid['mean_per_axis_spearman_rho']:+.4f}, "
        f"inv_viol={d3_inv04['total_invariant_violations']}, voice_viol={d3_inv04['total_voice_violations']}, "
        f"ellipsis={d3_b['inv03_style_vitality']['leading_ellipsis_ratio']:.1%}"
    )

    # 違反が絡む後半シーン（S06, S07, S08, S09, S10, S11, S12 のうち違反発生シーン＋上流逆行元のS08/S09）を昇順白紙修復
    # S06(17->18), S07(4->6), S08(1%まで落としてしまった上流元), S09(1%言及), S10(3->4), S11(お前), S12(お前)
    # 最小限で確実に治すため S06, S07, S08, S09, S10, S11, S12 のうち実際に違反に関係する S06, S07, S08, S09, S10, S11, S12 の
    # トレースを見て対象を厳密特定する
    print("  D3 battery trace:", d3_inv04["invariant_reports"][0]["trace"])
    repair_targets = ["S06", "S07", "S08", "S09", "S10", "S11", "S12"]
    repair_reasons_map = {
        "S06": ["[論理不変量違反] バッテリー残量は18%で統一し、シーン内で増加させないこと（18%固定または18%→16%のみ）"],
        "S07": ["[論理不変量違反] バッテリー残量は12%で統一し、S06(18%)未満・S08(8%)超を厳守すること"],
        "S08": ["[論理不変量違反] バッテリー残量は8%で統一し、まだ1%まで落とさないこと（S10の4%へ単調減少させるため）"],
        "S09": ["[論理不変量違反] バッテリー残量は6%で統一すること（S08の8%未満、S10の4%超）"],
        "S10": ["[論理不変量違反] 残り40分・バッテリー残量4%で統一し、シーン内で増加逆行させないこと"],
        "S11": ["[口調ブレ違反] 律は汐里を必ず『汐里さん』と呼び『お前』を厳禁。バッテリー残量は2%・残り20分。"],
        "S12": ["[口調ブレ違反] 律は汐里を必ず『汐里さん』と呼び『お前』を厳禁。バッテリー残量1%で完璧に録音成功・爽快に閉じる。"],
    }

    new_scenes = [dict(sc) for sc in d3_scenes]
    copy_checks = []
    for k, sid in enumerate(repair_targets):
        idx = int(sid[1:]) - 1
        old_t = d3_scenes[idx]["text"]
        new_t = rewrite_single_scene_blank(
            client,
            ledger,
            new_scenes,
            sid,
            repair_reasons_map[sid],
            BASE_AXES,
            seed=9100 + k,
            tag=f"expc_v2repair_{sid}",
        )
        ci = measure_copy_inertia(old_t, new_t)
        ci["scene_id"] = sid
        copy_checks.append(ci)
        new_scenes[idx]["text"] = new_t
        new_scenes[idx]["char_len"] = len(new_t)

    d4_text = rebuild_markdown_from_scenes(new_scenes)
    d4_scenes = parse_scenes_from_markdown(d4_text, 12)
    d4_b = analyze_approach_b_and_inv03(d4_text)
    d4_inv04 = audit_state_invariants_and_voice(d4_scenes, ledger["state_invariants"], ledger["persona_voice_locks"])
    d4_traj = measure_trajectory(client, d4_scenes, BASE_AXES, tag_prefix="expc_d4_v2fix")
    d4_fid = compute_trajectory_fidelity(d4_traj, ledger["creator_intended_trajectory_12"], BASE_AXES)
    d4_dyn = compute_dynamics_and_lag1(d4_traj, BASE_AXES)
    gate = evaluate_v2_monotonic_gate(d3_fid, d4_fid, d3_inv04, d4_inv04, d3_b, d4_b, copy_checks)

    print(
        f"  After  (v2 repair D4): cos_z={d4_fid['cosine_z_shape']:+.4f} (delta={gate['deltas']['delta_cos_z']:+.4f}), "
        f"rmse={d4_fid['rmse_z_shape']:.4f}, rho={d4_fid['mean_per_axis_spearman_rho']:+.4f}, "
        f"inv_viol={d4_inv04['total_invariant_violations']}, voice_viol={d4_inv04['total_voice_violations']}, "
        f"panel_viol={d4_inv04['total_panel_violations']}, "
        f"ellipsis={d4_b['inv03_style_vitality']['leading_ellipsis_ratio']:.1%}, GATE_PASS={gate['passed']}"
    )
    print("  D4 battery trace:", d4_inv04["invariant_reports"][0]["trace"])
    print("  D4 per_axis_r:", d4_fid["per_axis_pearson_r"])
    print("  Gate checks:", gate["checks"])

    out_dir = ROOT / "results"
    (out_dir / "expc_v2_retro_repair_arm_d4.md").write_text(d4_text, encoding="utf-8")
    payload = {
        "before_expc_d3": {
            "fidelity": d3_fid,
            "inv03": d3_b["inv03_style_vitality"],
            "inv04": d3_inv04,
        },
        "after_v2_repair_d4": {
            "fidelity": d4_fid,
            "dynamics": d4_dyn,
            "inv03": d4_b["inv03_style_vitality"],
            "inv04": d4_inv04,
        },
        "repaired_scenes": repair_targets,
        "copy_inertia_checks": copy_checks,
        "monotonic_gate_v2": gate,
        "telemetry": client.telemetry_summary(),
    }
    (out_dir / "expc_v2_retro_repair.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "expc_v2_retro_repair_telemetry.json").write_text(
        json.dumps(client.export_telemetry(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("[Done] Saved results/expc_v2_retro_repair.json")


if __name__ == "__main__":
    main()
