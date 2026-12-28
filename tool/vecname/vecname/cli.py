"""Command-line interface for vecname."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from .client import LlamaServerClient
from .composer import SceneStoryboardComposer
from .config import DEFAULT_LEXICON_PATH, DEFAULT_SERVER_URL, SLOTS, TOOL_VERSION, VALID_MODES
from .feedback import append_feedback, load_owner_weights
from .formatter import write_json, write_markdown
from .lexicon import SafeLexicon
from .models import load_story_input
from .pmi import BehavioralPMIScorer, sigmoid


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vecname",
        description="行動PMI（Mode 2A）に基づくシーン目的設計・感情裏付け・ネーム構成支援ツール",
    )
    parser.add_argument("--version", action="version", version=f"vecname {TOOL_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    # compose
    p_comp = sub.add_parser("compose", help="物語アウトライン（複数シーン）からネーム構成案（JSON + Markdown）を生成")
    p_comp.add_argument("-i", "--input", required=True, help="入力アウトラインファイル（JSON / YAML）")
    p_comp.add_argument("-o", "--output-dir", required=True, help="出力ディレクトリ（storyboard.json / storyboard.md / run_log.json を保存）")
    p_comp.add_argument("--mode", default="soft_menu_audit", choices=VALID_MODES, help="動作モード（既定: soft_menu_audit）")
    p_comp.add_argument("--server", default=DEFAULT_SERVER_URL, help=f"llama-server URL（既定: {DEFAULT_SERVER_URL}）")
    p_comp.add_argument("--lexicon", default=str(DEFAULT_LEXICON_PATH), help="周辺スロット語彙JSONファイル")
    p_comp.add_argument("--lexicon-per-slot", type=int, default=8, help="語彙プールから各スロットで抽出する候補数（既定: 8）")
    p_comp.add_argument("--dynamic-per-slot", type=int, default=4, help="LLMに動的提案させるシーン固有候補数/スロット（既定: 4）")
    p_comp.add_argument("--full-lexicon", action="store_true", help="語彙プール全件をPMI測定する（時間がかかります）")
    p_comp.add_argument("--feedback-file", default=None, help="Personal-G2 オーナー評価JSONLファイル")
    p_comp.add_argument("--seed", type=int, default=4200, help="生成シード基準値")
    p_comp.add_argument("--quiet", action="store_true", help="進捗ログを抑制")

    # audit
    p_aud = sub.add_parser("audit", help="既存シーンの要素構成をMode 2A LOO-PMIで監査し、減衰要素と代替候補を提示")
    p_aud.add_argument("--context", "-C", required=True, help="場面 C")
    p_aud.add_argument("--emotion", "-M", required=True, help="目標感情 M")
    p_aud.add_argument("--focal", "-F", required=True, help="中心要素 F")
    p_aud.add_argument("--elements", "-e", nargs="+", required=True, help="監査対象の周辺要素（slot:要素 または 要素）")
    p_aud.add_argument("--suggest", action="store_true", help="減衰要素に対し語彙プールから代替候補を提案")
    p_aud.add_argument("--server", default=DEFAULT_SERVER_URL, help="llama-server URL")
    p_aud.add_argument("--output", "-o", default=None, help="結果をJSONファイルに保存")

    # score
    p_sc = sub.add_parser("score", help="単一 (C, elements, M) の Mode 2A 行動PMIスコアを即時測定")
    p_sc.add_argument("--context", "-C", required=True, help="場面 C")
    p_sc.add_argument("--emotion", "-M", required=True, help="目標感情 M")
    p_sc.add_argument("--elements", "-e", nargs="*", default=[], help="要素リスト（省略時は空場面）")
    p_sc.add_argument("--server", default=DEFAULT_SERVER_URL, help="llama-server URL")

    # calibrate
    p_cal = sub.add_parser("calibrate", help="常駐llama-server上でMode 2A PMIキャリブレーション検証を実行")
    p_cal.add_argument("--server", default=DEFAULT_SERVER_URL, help="llama-server URL")
    p_cal.add_argument("-o", "--output", default=None, help="キャリブレーション結果JSONの保存先")

    # feedback
    p_fb = sub.add_parser("feedback", help="Personal-G2 オーナー評価（amplified/neutral/attenuated）を記録")
    p_fb.add_argument("--file", "-f", required=True, help="評価JSONLファイルのパス")
    p_fb.add_argument("--scene-id", required=True, help="シーンID")
    p_fb.add_argument("--emotion", "-M", required=True, help="目標感情 M")
    p_fb.add_argument("--element", required=True, help="評価対象の要素名")
    p_fb.add_argument("--label", required=True, choices=["amplified", "neutral", "attenuated"], help="オーナー評価")
    p_fb.add_argument("--notes", default="", help="補足メモ")

    return parser


def _cmd_compose(args: argparse.Namespace) -> int:
    story = load_story_input(args.input)
    client = LlamaServerClient(base_url=args.server)
    health = client.health()
    if health.get("status") != "ok":
        print(f"[ERROR] llama-server health異常: {health}", file=sys.stderr)
        return 2

    lexicon = SafeLexicon(args.lexicon)
    owner_weights = load_owner_weights(args.feedback_file)
    composer = SceneStoryboardComposer(
        client=client,
        lexicon=lexicon,
        mode=args.mode,
        lexicon_per_slot=args.lexicon_per_slot,
        dynamic_per_slot=args.dynamic_per_slot,
        use_full_lexicon=args.full_lexicon,
        owner_weights=owner_weights,
        seed=args.seed,
        verbose=not args.quiet,
    )
    result = composer.compose_story(story)

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = write_json(result, out_dir / "storyboard.json")
    md_path = write_markdown(result, out_dir / "storyboard.md")

    run_log = {
        "input_file": str(Path(args.input).resolve()),
        "storyboard_json": str(json_path.resolve()),
        "storyboard_md": str(md_path.resolve()),
        "run_config": result["run_config"],
        "telemetry": result["telemetry"],
        "emotional_arc": result["story"]["emotional_arc"],
    }
    log_path = write_json(run_log, out_dir / "run_log.json")

    if not args.quiet:
        print(f"[vecname] 完了:")
        print(f"  JSON : {json_path}")
        print(f"  MD   : {md_path}")
        print(f"  LOG  : {log_path}")
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    client = LlamaServerClient(base_url=args.server)
    scorer = BehavioralPMIScorer(client)

    pairs: list[tuple[str, str]] = []
    for raw in args.elements:
        if ":" in raw:
            slot, elem = raw.split(":", 1)
            slot = slot.strip() if slot.strip() in SLOTS else "prop"
            pairs.append((slot, elem.strip()))
        else:
            pairs.append(("prop", raw.strip()))

    s0 = scorer.score(args.context, [], args.emotion)
    sf = scorer.score(args.context, [args.focal], args.emotion)
    pair_mean, comp, diags, flagged = scorer.audit_elements(args.context, args.emotion, args.focal, pairs)

    suggestions: list[dict[str, object]] = []
    if args.suggest and flagged:
        lex = SafeLexicon()
        cands = lex.deterministic_slice(f"{args.context}:{args.emotion}:{args.focal}", per_slot=8)
        pmi_data = scorer.evaluate_candidates(args.context, args.emotion, args.focal, cands, top_cond_slots=2)
        for c in pmi_data["amplifier_menu"][:5]:
            suggestions.append(c.to_dict())

    out = {
        "context": args.context,
        "target_emotion": args.emotion,
        "focal_element": args.focal,
        "baseline_empty_score": round(s0, 4),
        "focal_score": round(sf, 4),
        "pairwise_mean_score": pair_mean,
        "pairwise_mean_delta_vs_f": round(pair_mean - sf, 4),
        "composite_score": comp,
        "net_amplification": round(comp - sf, 4),
        "diagnostics": [d.to_dict() for d in diags],
        "flagged_attenuators": flagged,
        "suggested_replacements": suggestions,
        "telemetry": client.telemetry.summary(),
    }
    if args.output:
        write_json(out, args.output)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _cmd_score(args: argparse.Namespace) -> int:
    client = LlamaServerClient(base_url=args.server)
    scorer = BehavioralPMIScorer(client)
    s0 = scorer.score(args.context, [], args.emotion)
    s_cur = scorer.score(args.context, args.elements, args.emotion)
    out = {
        "context": args.context,
        "elements": args.elements,
        "target_emotion": args.emotion,
        "baseline_empty_score": round(s0, 4),
        "score": round(s_cur, 4),
        "prob": round(sigmoid(s_cur), 4),
        "delta_vs_empty": round(s_cur - s0, 4),
        "telemetry": client.telemetry.summary(),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    client = LlamaServerClient(base_url=args.server)
    health = client.health()
    scorer = BehavioralPMIScorer(client)
    report = scorer.run_calibration()
    report["server_url"] = args.server
    report["server_health"] = health
    report["model"] = client.model_name()
    report["telemetry"] = client.telemetry.summary()
    if args.output:
        write_json(report, args.output)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _cmd_feedback(args: argparse.Namespace) -> int:
    rec = append_feedback(
        feedback_file=args.file,
        scene_id=args.scene_id,
        target_emotion=args.emotion,
        element=args.element,
        label=args.label,
        notes=args.notes,
    )
    weights = load_owner_weights(args.file)
    print(json.dumps({"recorded": rec, "current_weights": weights}, ensure_ascii=False, indent=2))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "compose":
        return _cmd_compose(args)
    if args.command == "audit":
        return _cmd_audit(args)
    if args.command == "score":
        return _cmd_score(args)
    if args.command == "calibrate":
        return _cmd_calibrate(args)
    if args.command == "feedback":
        return _cmd_feedback(args)
    parser.error(f"Unknown command: {args.command}")
    return 2
