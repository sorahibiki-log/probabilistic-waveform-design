# -*- coding: utf-8 -*-
"""
任意の創作設計タスク（tasks/<task_dir>/design_ledger.json）を
プロトコル v2 で end-to-end 実行する統一スクリプト (run_task.py)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "instruments_src"))

from expd_instruments import LlamaClient
from expd_pipeline import (
    evaluate_arm_full,
    generate_3act_storyboard,
    run_phase1_screening,
    run_revision_round,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task_dir", help="Relative path under tasks/, e.g. t1_cycling_pursuit")
    parser.add_argument("--seed", type=int, default=5100)
    parser.add_argument("--max-rounds", type=int, default=2)
    parser.add_argument("--max-targets", type=int, default=4)
    parser.add_argument("--reuse-phase1", action="store_true")
    parser.add_argument("--reuse-phase2", action="store_true")
    args = parser.parse_args()

    tdir = ROOT / "tasks" / args.task_dir
    ledger_path = tdir / "design_ledger.json"
    if not ledger_path.exists():
        raise FileNotFoundError(f"Missing ledger: {ledger_path}")

    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    res_dir = tdir / "results"
    log_dir = tdir / "logs"
    res_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)

    client = LlamaClient()
    print(f"=== Task: {ledger['work_id']} ({ledger['title']}) ===")
    print("[Health]", client.health())

    # 他タスク台帳を探して相互独立性チェックに渡す
    extra_ledgers = []
    for p in sorted((ROOT / "tasks").glob("*/design_ledger.json")):
        if p.parent.name != args.task_dir:
            extra_ledgers.append((p.parent.name, p))

    # --- Phase I ---
    p1_path = res_dir / "phase1_screening.json"
    if args.reuse_phase1 and p1_path.exists():
        print("[Phase I] Reusing existing phase1_screening.json")
        p1_res = json.loads(p1_path.read_text(encoding="utf-8"))
    else:
        print("[Phase I] Running pre-design counterfactual ΔM screening & INV-01 refine loop...")
        p1_res = run_phase1_screening(client, ledger, ROOT, extra_ledgers=extra_ledgers)
        p1_path.write_text(json.dumps(p1_res, ensure_ascii=False, indent=2), encoding="utf-8")
        print("  Independence:", {k: v["cosine_z_shape"] for k, v in p1_res["target_independence_check"].items()})
        for pr in p1_res["phase1_pre_design_probes"]:
            print(f"  [{pr['decision']}] {pr['id']}: intended_delta={pr['mean_intended_delta']:+.3f}")
        for rf in p1_res["phase1_refine_loop_inv01"]:
            print(
                f"  [INV-01 REFINE] {rf['id']}: V1={rf['v1_mean_intended_delta']:+.3f}({rf['v1_decision']}) -> "
                f"V2={rf['v2_mean_intended_delta']:+.3f}({rf['v2_decision']}) gain={rf['refine_gain']:+.3f}"
            )

    # 合格要素をソフトメニューへ登録
    adopted_menu = [
        f"{pr['desc']}（狙い：{','.join(pr['intended_axes'])}）"
        for pr in p1_res["phase1_pre_design_probes"]
        if pr["decision"] == "PASS_ADOPT"
    ]
    for rf in p1_res.get("phase1_refine_loop_inv01", []):
        if rf["v2_decision"] == "PASS_ADOPT":
            adopted_menu.append(f"{rf['desc']}（改訂採用版）")

    # --- Phase II ---
    arm_f_path = tdir / "arm_f_free.md"
    arm_d1_path = tdir / "arm_d1_initial.md"

    if args.reuse_phase2 and arm_f_path.exists() and arm_d1_path.exists():
        print("[Phase II] Reusing existing Arm F & Arm D1 markdowns")
        arm_f_md = arm_f_path.read_text(encoding="utf-8")
        arm_d1_md = arm_d1_path.read_text(encoding="utf-8")
    else:
        print("[Phase II] Generating Arm F (Free Baseline, 3-act full history)...")
        arm_f_md = generate_3act_storyboard(client, ledger, mode="free", base_seed=args.seed)
        arm_f_path.write_text(arm_f_md, encoding="utf-8")
        print(f"  Arm F generated: {len(arm_f_md)} chars")

        print("[Phase II] Generating Arm D1 (Protocol v2 Initial Designed Draft, 3-act full history)...")
        arm_d1_md = generate_3act_storyboard(
            client, ledger, mode="designed", adopted_elements=adopted_menu, base_seed=args.seed
        )
        arm_d1_path.write_text(arm_d1_md, encoding="utf-8")
        print(f"  Arm D1 generated: {len(arm_d1_md)} chars")

    # --- Phase III-1: 検品 ---
    print("[Phase III-1] Evaluating Arm F and Arm D1 on EXP-B + v2 instruments...")
    eval_f = evaluate_arm_full(client, ledger, arm_f_md, arm_id="arm_f", run_cf_audit=False)
    eval_d1 = evaluate_arm_full(client, ledger, arm_d1_md, arm_id="arm_d1", run_cf_audit=True)

    print(
        f"  Arm F  base6: cos_z={eval_f['fidelity_base6']['cosine_z_shape']:+.4f}, "
        f"rmse={eval_f['fidelity_base6']['rmse_z_shape']:.4f}, rho={eval_f['fidelity_base6']['mean_per_axis_spearman_rho']:+.4f}, "
        f"inv04_viol={eval_f['inv04_audit']['total_invariant_violations']}/{eval_f['inv04_audit']['total_voice_violations']}, "
        f"ellipsis={eval_f['approach_b_and_inv03']['inv03_style_vitality']['leading_ellipsis_ratio']:.1%}"
    )
    print(
        f"  Arm D1 base6: cos_z={eval_d1['fidelity_base6']['cosine_z_shape']:+.4f}, "
        f"rmse={eval_d1['fidelity_base6']['rmse_z_shape']:.4f}, rho={eval_d1['fidelity_base6']['mean_per_axis_spearman_rho']:+.4f}, "
        f"inv04_viol={eval_d1['inv04_audit']['total_invariant_violations']}/{eval_d1['inv04_audit']['total_voice_violations']}, "
        f"ellipsis={eval_d1['approach_b_and_inv03']['inv03_style_vitality']['leading_ellipsis_ratio']:.1%}"
    )
    print("  Arm D1 per_axis_r:", eval_d1["fidelity_base6"]["per_axis_pearson_r"])
    if ledger.get("extended_axes"):
        print("  Arm F  all_axes cos_z:", eval_f["fidelity_all_axes"]["cosine_z_shape"])
        print("  Arm D1 all_axes cos_z:", eval_d1["fidelity_all_axes"]["cosine_z_shape"], eval_d1["fidelity_all_axes"]["per_axis_pearson_r"])

    # --- Phase III-2: 白紙ピンポイント改稿＋多基準単調改善ゲート ---
    current_best_md = arm_d1_md
    current_best_eval = eval_d1
    current_best_arm_id = "arm_d1"
    revisions_eval: dict = {}
    revision_logs: list = []

    for r_num in range(1, args.max_rounds + 1):
        print(f"[Phase III-2] Running blank pinpoint revision Round {r_num} (from {current_best_arm_id})...")
        rev_md, rev_eval, rev_log = run_revision_round(
            client,
            ledger,
            current_best_md,
            current_best_eval,
            round_num=r_num,
            max_targets=args.max_targets,
            base_seed=args.seed + 2000,
        )
        arm_name = f"arm_d{r_num + 1}"
        (tdir / f"{arm_name}_revised.md").write_text(rev_md, encoding="utf-8")
        revisions_eval[arm_name] = rev_eval
        revision_logs.append(rev_log)

        gate = rev_log["monotonic_gate_v2"]
        print(
            f"  {arm_name} targets={rev_log['rewritten_scenes']} -> "
            f"cos_z={rev_eval['fidelity_base6']['cosine_z_shape']:+.4f} (delta={gate['deltas']['delta_cos_z']:+.4f}), "
            f"rmse={rev_eval['fidelity_base6']['rmse_z_shape']:.4f}, "
            f"rho={rev_eval['fidelity_base6']['mean_per_axis_spearman_rho']:+.4f}, "
            f"min_r={rev_eval['fidelity_base6']['min_axis_pearson_r']:+.4f}, "
            f"inv04={rev_eval['inv04_audit']['total_invariant_violations']}/{rev_eval['inv04_audit']['total_voice_violations']}, "
            f"GATE_PASS={gate['passed']}"
        )
        print(f"  {arm_name} per_axis_r:", rev_eval["fidelity_base6"]["per_axis_pearson_r"])
        print(f"  {arm_name} gate checks:", gate["checks"])

        if gate["passed"]:
            current_best_md = rev_md
            current_best_eval = rev_eval
            current_best_arm_id = arm_name
            # 十分高い基準かつ全軸健全＆違反0なら早期完了も可だが、2ラウンド目で更に伸ばせるか確認
            if (
                current_best_eval["fidelity_base6"]["cosine_z_shape"] >= 0.68
                and current_best_eval["fidelity_base6"]["min_axis_pearson_r"] >= 0.45
                and current_best_eval["inv04_audit"]["all_passed"]
            ):
                print(f"  [Early Converged] High fidelity + zero violations achieved at {arm_name}.")
                break
        else:
            print(f"  [Rollback] {arm_name} failed v2 monotonic gate; keeping {current_best_arm_id}.")

    # 最終採用版を arm_d_final.md として保存（参照用）
    (tdir / "arm_d_final.md").write_text(current_best_md, encoding="utf-8")

    # 全体評価保存
    eval_summary = {
        "work_id": ledger["work_id"],
        "title": ledger["title"],
        "genre": ledger["genre"],
        "final_adopted_arm": current_best_arm_id,
        "final_gate_passed": (current_best_arm_id != "arm_d1"),
        "final_vs_free_delta_cos_z_base6": round(
            current_best_eval["fidelity_base6"]["cosine_z_shape"] - eval_f["fidelity_base6"]["cosine_z_shape"], 4
        ),
        "final_vs_free_delta_cos_z_all_axes": round(
            current_best_eval["fidelity_all_axes"]["cosine_z_shape"] - eval_f["fidelity_all_axes"]["cosine_z_shape"], 4
        ),
        "arms": {
            "arm_f": eval_f,
            "arm_d1": eval_d1,
            **revisions_eval,
        },
        "revision_logs": revision_logs,
        "telemetry_summary": client.telemetry_summary(),
    }
    (res_dir / "evaluation.json").write_text(json.dumps(eval_summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (log_dir / "telemetry.json").write_text(
        json.dumps(client.export_telemetry(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"=== Completed {ledger['work_id']}: adopted={current_best_arm_id}, "
          f"final_cos_z={current_best_eval['fidelity_base6']['cosine_z_shape']:+.4f} "
          f"vs arm_f={eval_f['fidelity_base6']['cosine_z_shape']:+.4f} "
          f"(diff={eval_summary['final_vs_free_delta_cos_z_base6']:+.4f}) ===")
    print("[Telemetry]", client.telemetry_summary())


if __name__ == "__main__":
    main()
