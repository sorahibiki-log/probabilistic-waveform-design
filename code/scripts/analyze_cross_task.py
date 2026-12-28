# -*- coding: utf-8 -*-
"""
EXP-D 全3タスク横断分析・故障モード集計・消費トークン合算スクリプト (analyze_cross_task.py)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    task_dirs = ["t1_cycling_pursuit", "t2_bookbindery_drama", "t3_orbital_docking"]
    rows: List[Dict[str, Any]] = []
    tot_tele = {
        "pmi_calls": 0,
        "pmi_cache_hits": 0,
        "chat_calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "cached_tokens": 0,
        "errors": 0,
        "total_wall_s": 0.0,
    }
    tele_breakdown = []

    # Phase 0 および EXP-C 遡及修復実証のテレメトリ加算
    for run_name, fname in [
        ("phase0_calibration_and_benchmark", "phase0_calibration_and_benchmark.json"),
        ("expc_v2_retro_repair", "expc_v2_retro_repair.json"),
    ]:
        p_path = ROOT / "results" / fname
        if p_path.exists():
            p_obj = json.loads(p_path.read_text(encoding="utf-8"))
            t = p_obj["telemetry"]
            tele_breakdown.append({"run": run_name, **t})
            for k in ["pmi_calls", "pmi_cache_hits", "chat_calls", "prompt_tokens", "completion_tokens", "cached_tokens", "errors"]:
                tot_tele[k] += int(t.get(k, 0))
            tot_tele["total_wall_s"] += float(t.get("total_wall_s", 0.0))

    for td in task_dirs:
        tdir = ROOT / "tasks" / td
        ev_path = tdir / "results" / "evaluation.json"
        p1_path = tdir / "results" / "phase1_screening.json"
        if not ev_path.exists():
            print(f"[SKIP] {td} evaluation.json not found yet")
            continue
        ev = json.loads(ev_path.read_text(encoding="utf-8"))
        p1 = json.loads(p1_path.read_text(encoding="utf-8")) if p1_path.exists() else {}

        t = ev["telemetry_summary"]
        tele_breakdown.append({"run": td, **t})
        for k in ["pmi_calls", "pmi_cache_hits", "chat_calls", "prompt_tokens", "completion_tokens", "cached_tokens", "errors"]:
            tot_tele[k] += int(t.get(k, 0))
        tot_tele["total_wall_s"] += float(t.get("total_wall_s", 0.0))

        # 追加改稿ランのテレメトリがあればそれも拾う
        for extra_log in sorted((tdir / "logs").glob("telemetry_extra*.json")):
            ex_t = json.loads(extra_log.read_text(encoding="utf-8")).get("summary", {})
            tele_breakdown.append({"run": f"{td}/{extra_log.name}", **ex_t})
            for k in ["pmi_calls", "pmi_cache_hits", "chat_calls", "prompt_tokens", "completion_tokens", "cached_tokens", "errors"]:
                tot_tele[k] += int(ex_t.get(k, 0))
            tot_tele["total_wall_s"] += float(ex_t.get("total_wall_s", 0.0))

        final_id = ev["final_adopted_arm"]
        af = ev["arms"]["arm_f"]
        ad1 = ev["arms"]["arm_d1"]
        adf = ev["arms"][final_id]

        rows.append(
            {
                "work_id": ev["work_id"],
                "title": ev["title"],
                "genre": ev["genre"],
                "final_adopted_arm": final_id,
                "final_gate_passed": ev["final_gate_passed"],
                "arm_f_cos_z_base6": af["fidelity_base6"]["cosine_z_shape"],
                "arm_d1_cos_z_base6": ad1["fidelity_base6"]["cosine_z_shape"],
                "arm_final_cos_z_base6": adf["fidelity_base6"]["cosine_z_shape"],
                "diff_final_minus_f_base6": ev["final_vs_free_delta_cos_z_base6"],
                "arm_f_cos_z_all": af["fidelity_all_axes"]["cosine_z_shape"],
                "arm_final_cos_z_all": adf["fidelity_all_axes"]["cosine_z_shape"],
                "diff_final_minus_f_all": ev["final_vs_free_delta_cos_z_all_axes"],
                "arm_f_rmse_base6": af["fidelity_base6"]["rmse_z_shape"],
                "arm_final_rmse_base6": adf["fidelity_base6"]["rmse_z_shape"],
                "arm_f_spearman_base6": af["fidelity_base6"]["mean_per_axis_spearman_rho"],
                "arm_final_spearman_base6": adf["fidelity_base6"]["mean_per_axis_spearman_rho"],
                "arm_final_per_axis_r": adf["fidelity_all_axes"]["per_axis_pearson_r"],
                "arm_final_per_axis_rho": adf["fidelity_all_axes"]["per_axis_spearman_rho"],
                "arm_final_catharsis_range": adf["dynamics_base6"]["per_axis"]["catharsis"]["range"],
                "arm_f_ellipsis_ratio": af["approach_b_and_inv03"]["inv03_style_vitality"]["leading_ellipsis_ratio"],
                "arm_final_ellipsis_ratio": adf["approach_b_and_inv03"]["inv03_style_vitality"]["leading_ellipsis_ratio"],
                "arm_f_inv04_viol": {
                    "inv": af["inv04_audit"]["total_invariant_violations"],
                    "voice": af["inv04_audit"]["total_voice_violations"],
                },
                "arm_d1_inv04_viol": {
                    "inv": ad1["inv04_audit"]["total_invariant_violations"],
                    "voice": ad1["inv04_audit"]["total_voice_violations"],
                },
                "arm_final_inv04_viol": {
                    "inv": adf["inv04_audit"]["total_invariant_violations"],
                    "voice": adf["inv04_audit"]["total_voice_violations"],
                },
                "phase1_probes_summary": [
                    {
                        "id": pr["id"],
                        "kind": pr["kind"],
                        "mean_intended_delta": pr["mean_intended_delta"],
                        "decision": pr["decision"],
                    }
                    for pr in p1.get("phase1_pre_design_probes", [])
                ],
                "phase1_refine_summary": p1.get("phase1_refine_loop_inv01", []),
                "expa_wordtag_fm7": p1.get("expa_wordtag_comparison_fm7", []),
            }
        )

    tot_tele["total_wall_s"] = round(tot_tele["total_wall_s"], 2)
    out = {
        "tasks": rows,
        "telemetry_breakdown": tele_breakdown,
        "telemetry_grand_total": tot_tele,
    }
    out_path = ROOT / "results" / "cross_task_summary.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[Cross-Task Summary Saved]", out_path)
    for r in rows:
        print(
            f"  {r['work_id']}: Arm F={r['arm_f_cos_z_base6']:+.4f} -> D1={r['arm_d1_cos_z_base6']:+.4f} -> "
            f"{r['final_adopted_arm']}={r['arm_final_cos_z_base6']:+.4f} (diff={r['diff_final_minus_f_base6']:+.4f}, "
            f"gate={r['final_gate_passed']}, inv04={r['arm_final_inv04_viol']}, ellipsis={r['arm_final_ellipsis_ratio']:.1%})"
        )
    print("[Grand Total Telemetry]", tot_tele)


if __name__ == "__main__":
    main()
