# -*- coding: utf-8 -*-
"""
Phase 0 ライブ較正（EXP-B 基準6軸 + INV-02 拡張4軸）＋
EXP-C 実物データに対する計測器再現＆INV-03/INV-04 既知バグ自動検出実証スクリプト
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "instruments_src"))

from expd_instruments import (
    EXTENDED_AXES,
    OP010_AXES,
    LlamaClient,
    analyze_approach_b_and_inv03,
    audit_state_invariants_and_voice,
    compute_dynamics_and_lag1,
    compute_trajectory_fidelity,
    measure_trajectory,
    parse_scenes_from_markdown,
    run_calibration,
)


def main() -> None:
    client = LlamaClient()
    health = client.health()
    print("[Health]", health)

    base_axes = [a["id"] for a in OP010_AXES]
    ext_axes = list(EXTENDED_AXES.keys())

    print("[Phase 0-A] Running EXP-B 6-axis calibration...")
    cal_base = run_calibration(client, base_axes)
    print(
        f"  Base 6-axis: primary={cal_base['wins_primary']}/{cal_base['total']}, "
        f"alt={cal_base['wins_alt']}/{cal_base['total']}, rho={cal_base['framing_spearman_rho']}, "
        f"passed={cal_base['passed']}"
    )

    print("[Phase 0-B] Running INV-02 Extended 4-axis calibration...")
    cal_ext = run_calibration(client, ext_axes)
    print(
        f"  Ext 4-axis: primary={cal_ext['wins_primary']}/{cal_ext['total']}, "
        f"alt={cal_ext['wins_alt']}/{cal_ext['total']}, rho={cal_ext['framing_spearman_rho']}, "
        f"passed={cal_ext['passed']}"
    )

    print("[Phase 0-C] Running combined 10-axis framing correlation...")
    cal_all = run_calibration(client, base_axes + ext_axes)
    print(
        f"  All 10-axis: primary={cal_all['wins_primary']}/{cal_all['total']}, "
        f"alt={cal_all['wins_alt']}/{cal_all['total']}, rho={cal_all['framing_spearman_rho']}, "
        f"passed={cal_all['passed']}"
    )

    # EXP-C 実物データによる計測器再現＆INV-03/INV-04 遡及監査
    expc_dir = ROOT / "materials-expc" / "demo"
    ledger = json.loads((expc_dir / "design_ledger.json").read_text(encoding="utf-8"))
    target_grid = ledger["creator_intended_trajectory_12"]

    arm_f_text = (expc_dir / "arm_f_free_baseline.md").read_text(encoding="utf-8")
    arm_d3_text = (expc_dir / "arm_d3_anti_anchoring_revised.md").read_text(encoding="utf-8")
    arm_f_scenes = parse_scenes_from_markdown(arm_f_text, 12)
    arm_d3_scenes = parse_scenes_from_markdown(arm_d3_text, 12)

    print("[Benchmark] Re-measuring EXP-C Arm F and Arm D3 on EXP-D instrument...")
    traj_f = measure_trajectory(client, arm_f_scenes, base_axes, tag_prefix="bench_expc_f")
    traj_d3 = measure_trajectory(client, arm_d3_scenes, base_axes, tag_prefix="bench_expc_d3")
    fid_f = compute_trajectory_fidelity(traj_f, target_grid, base_axes)
    fid_d3 = compute_trajectory_fidelity(traj_d3, target_grid, base_axes)
    dyn_d3 = compute_dynamics_and_lag1(traj_d3, base_axes)
    print(f"  EXP-C Arm F  cos_z={fid_f['cosine_z_shape']} rmse_z={fid_f['rmse_z_shape']} rho={fid_f['mean_per_axis_spearman_rho']}")
    print(f"  EXP-C Arm D3 cos_z={fid_d3['cosine_z_shape']} rmse_z={fid_d3['rmse_z_shape']} rho={fid_d3['mean_per_axis_spearman_rho']}")
    print(f"  EXP-C Arm D3 per_axis_r={fid_d3['per_axis_pearson_r']}")

    # INV-03 & INV-04 遡及実証：EXP-C Arm D3 の既知バグ（バッテリー 4%->1%->4% 逆行 & 律の「お前」口調ブレ & 冒頭……105回）
    inv03_d3 = analyze_approach_b_and_inv03(arm_d3_text)
    expc_invariants = [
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
    expc_voice_locks = [
        {
            "speaker_patterns": ["律"],
            "forbidden_phrases_in_speech": [r"お前", r"てめえ", r"貴様"],
        },
        {
            "speaker_patterns": ["汐里"],
            "forbidden_phrases_in_speech": [r"お前", r"俺"],
        },
    ]
    inv04_d3 = audit_state_invariants_and_voice(arm_d3_scenes, expc_invariants, expc_voice_locks)
    print(
        f"[INV-03 Retro-Audit on EXP-C D3] leading_ellipsis={inv03_d3['inv03_style_vitality']['leading_ellipsis_count']} "
        f"({inv03_d3['inv03_style_vitality']['leading_ellipsis_ratio']:.1%}), warnings={inv03_d3['warnings']}"
    )
    print(
        f"[INV-04 Retro-Audit on EXP-C D3] inv_violations={inv04_d3['total_invariant_violations']}, "
        f"voice_violations={inv04_d3['total_voice_violations']}, violated_scenes={inv04_d3['violated_scenes']}"
    )
    for rep in inv04_d3["invariant_reports"]:
        for v in rep["violations"]:
            print("   INV VIOLATION:", v["detail"])
    for vv in inv04_d3["voice_violations"]:
        print("   VOICE VIOLATION:", vv["detail"])

    out_dir = ROOT / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_payload = {
        "health": health,
        "calibration_base_6": cal_base,
        "calibration_extended_4": cal_ext,
        "calibration_all_10": cal_all,
        "expc_reproducibility_benchmark": {
            "arm_f_fidelity": fid_f,
            "arm_d3_fidelity": fid_d3,
            "arm_d3_dynamics": dyn_d3,
            "delta_d3_minus_f_cos_z": round(fid_d3["cosine_z_shape"] - fid_f["cosine_z_shape"], 4),
        },
        "expc_retro_audit_inv03": inv03_d3,
        "expc_retro_audit_inv04": inv04_d3,
        "telemetry": client.telemetry_summary(),
    }
    (out_dir / "phase0_calibration_and_benchmark.json").write_text(
        json.dumps(out_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "phase0_telemetry.json").write_text(
        json.dumps(client.export_telemetry(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("[Done] Saved results/phase0_calibration_and_benchmark.json")
    print("[Telemetry]", client.telemetry_summary())


if __name__ == "__main__":
    main()
