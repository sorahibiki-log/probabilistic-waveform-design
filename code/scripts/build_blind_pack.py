# -*- coding: utf-8 -*-
"""
INV-07: 体裁均質化＆リークゼロ保証・封印済みオーナー盲検パック生成器 (build_blind_pack.py)

全3タスク（または指定タスク）について、設計最終版（arm_d_final.md）と自由生成版（arm_f_free.md）を
同一書式へ正規化し、タスクごとにランダムシャッフルして 案A / 案B へ匿名割当。
- オーナー向け盲検パック: blind_pack/OWNER_BLIND_PACK.md
- 封印キー: blind_pack/BLIND_KEY_SEALED.md
- リーク走査監査ログ: blind_pack/leakage_audit.json
"""
from __future__ import annotations

import json
import random
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_LEAK_TERMS: List[str] = [
    "ΔM",
    "delta_m",
    "PMI",
    "台帳",
    "選定理由",
    "スコア",
    "測定",
    "メトリクス",
    "併置",
    "条件付き",
    "Arm F",
    "Arm D",
    "arm_f",
    "arm_d",
    "自由生成",
    "設計版",
    "設計初稿",
    "改稿版",
    "検品",
    "単調改善",
    "ゲート",
    "反事実",
    "LFDI",
    "z誤差",
    "ベクトル増幅",
    "感情ベクトル",
    "構造ベクトル",
    "増幅",
    "減衰",
    "プローブ",
    "プロトコル",
    "ガードレール",
    "ソフトメニュー",
    "コピー慣性",
    "EXP-B",
    "EXP-C",
    "EXP-D",
]


def normalize_storyboard_format(md_text: str) -> str:
    """
    両アームの書式差から素性が漏れないよう、シーン見出し・空行・余分な区切り線を均質化する。
    """
    lines = md_text.splitlines()
    out_lines: List[str] = []
    for ln in lines:
        s = ln.rstrip()
        # シーン見出しの統一: #### シーン01：... 等を #### シーン01：... に統一
        m = re.match(r"^(?:#{1,4}\s*)?(?:シーン|Scene|SCENE)\s*0?(\d{1,2})\s*[：:．.\-\s]*(.*)$", s)
        if m:
            num = int(m.group(1))
            rest = m.group(2).strip()
            s = f"#### シーン{num:02d}：{rest}" if rest else f"#### シーン{num:02d}"
        # 水平線だけの行やコードフェンスを除去
        if s.strip() in {"---", "***", "```", "```markdown"}:
            continue
        out_lines.append(s)

    text = "\n".join(out_lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def scan_leakage(pack_text: str, extra_forbidden_phrases: List[str]) -> Dict:
    term_hits = {}
    for term in FORBIDDEN_LEAK_TERMS:
        matches = list(re.finditer(re.escape(term), pack_text, flags=re.IGNORECASE))
        if matches:
            term_hits[term] = [pack_text[max(0, m.start() - 20) : m.end() + 20] for m in matches[:5]]

    phrase_hits = {}
    for ph in extra_forbidden_phrases:
        if len(ph) >= 8 and ph in pack_text:
            phrase_hits[ph] = True

    return {
        "forbidden_term_hits": term_hits,
        "total_term_hits": sum(len(v) for v in term_hits.values()),
        "meta_phrase_hits": phrase_hits,
        "total_meta_phrase_hits": len(phrase_hits),
        "leakage_zero_passed": (len(term_hits) == 0 and len(phrase_hits) == 0),
    }


def main() -> None:
    rng = random.Random(20261228)
    task_dirs = [
        "t1_cycling_pursuit",
        "t2_bookbindery_drama",
        "t3_orbital_docking",
    ]

    pack_sections: List[str] = [
        "# オーナー盲検評価パック（創作ネーム読み比べ）",
        "",
        "- **用途**：制作方式を完全に秘匿した状態で、各作品の「案A」「案B」を読み比べ、オーナー自身の主観でどちらが面白いか・意図した感情が伝わるかを順位付けするための盲検パックです。",
        "- **安全宣言**：収録している全3作品（全6本）は完全な安全題材（スポーツ・日常家族ドラマ・ハードSF）であり、NSFW・暴力グロ要素は一切含みません。",
        "- **評価手順**：",
        "  1. 各作品について「案A」と「案B」を通読してください。",
        "  2. 以下の3観点で **A > B** または **B > A**（同点不可を推奨）をメモしてください：",
        "     - (1) **感情の起伏・狙いの伝わりやすさ**（盛り上がり・溜め・決着のメリハリ）",
        "     - (2) **物語の自然さ・整合性・読みやすさ**（矛盾のなさ、キャラクターの一貫性）",
        "     - (3) **総合的な面白さ・好み（Personal-G2）**",
        "  3. すべての作品の順位付けが終わるまで、`BLIND_KEY_SEALED.md` および最終報告書 `TRANSFER_V2_REPORT.md` は開かないでください。",
        "",
        "## オーナー記入欄（印刷・メモ用）",
        "",
        "| 作品 | 感情起伏の勝者 (A/B) | 自然さ・整合性の勝者 (A/B) | 総合好み勝者 (A/B) | 定性メモ |",
        "|---|---|---|---|---|",
        "| 作品1（スポーツ） | | | | |",
        "| 作品2（日常ドラマ） | | | | |",
        "| 作品3（ハードSF） | | | | |",
        "",
    ]

    key_rows: List[Dict] = []
    meta_phrases: List[str] = []

    for idx, td_name in enumerate(task_dirs, start=1):
        tdir = ROOT / "tasks" / td_name
        ledger = json.loads((tdir / "design_ledger.json").read_text(encoding="utf-8"))
        eval_data = json.loads((tdir / "results" / "evaluation.json").read_text(encoding="utf-8"))

        arm_f_md = normalize_storyboard_format((tdir / "arm_f_free.md").read_text(encoding="utf-8"))
        arm_d_md = normalize_storyboard_format((tdir / "arm_d_final.md").read_text(encoding="utf-8"))

        # メタ説明フレーズ（8文字窓）収集：台帳の分析メモが漏れていないかチェック用
        for pr in ledger.get("phase1_probes", []):
            d = pr["desc"]
            if "vs" in d:
                meta_phrases.append(d.split("vs")[0].strip()[:12])

        pair = [
            {"arm_role": "DESIGNED_FINAL", "arm_id": eval_data["final_adopted_arm"], "text": arm_d_md},
            {"arm_role": "FREE_BASELINE", "arm_id": "arm_f", "text": arm_f_md},
        ]
        rng.shuffle(pair)

        assign = {"A": pair[0], "B": pair[1]}
        key_rows.append(
            {
                "work_index": idx,
                "work_id": ledger["work_id"],
                "title": ledger["title"],
                "genre": ledger["genre"],
                "A": {"role": assign["A"]["arm_role"], "arm_id": assign["A"]["arm_id"], "chars": len(assign["A"]["text"])},
                "B": {"role": assign["B"]["arm_role"], "arm_id": assign["B"]["arm_id"], "chars": len(assign["B"]["text"])},
            }
        )

        pack_sections.extend(
            [
                "---",
                "",
                f"## 作品{idx}：{ledger['title']}",
                "",
                f"- **ジャンル**：{ledger['genre']}",
                f"- **前提**：{ledger['premise']['setting']}",
                "",
                f"### 作品{idx} — 案A",
                "",
                assign["A"]["text"],
                "",
                f"### 作品{idx} — 案B",
                "",
                assign["B"]["text"],
                "",
            ]
        )

    pack_text = "\n".join(pack_sections).strip() + "\n"
    audit = scan_leakage(pack_text, meta_phrases)

    out_dir = ROOT / "blind_pack"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "OWNER_BLIND_PACK.md").write_text(pack_text, encoding="utf-8")
    (out_dir / "leakage_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

    # 封印キーファイル生成
    key_lines = [
        "# 【封印キー】オーナー盲検評価 照合鍵（`BLIND_KEY_SEALED.md`）",
        "",
        "> **開封注意**：このファイルは `OWNER_BLIND_PACK.md` に対するオーナーの順位付けが完了するまで開かないでください。",
        "",
        f"- **生成日時**：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "- **シャッフルシード**：`20261228`",
        f"- **リーク走査結果**：禁止語ヒット `{audit['total_term_hits']}` 件 / メタ文言ヒット `{audit['total_meta_phrase_hits']}` 件（`leakage_zero_passed={audit['leakage_zero_passed']}`）",
        "",
        "## 割当キー表",
        "",
        "| 作品 | work_id | 案Aの正体 | 案A文字数 | 案Bの正体 | 案B文字数 |",
        "|---|---|---|---:|---|---:|",
    ]
    for r in key_rows:
        key_lines.append(
            f"| 作品{r['work_index']}：{r['title']} | `{r['work_id']}` | **{r['A']['role']}** (`{r['A']['arm_id']}`) | {r['A']['chars']} | **{r['B']['role']}** (`{r['B']['arm_id']}`) | {r['B']['chars']} |"
        )
    key_lines.extend(
        [
            "",
            "## 採点ルール（事前登録）",
            "",
            "- オーナーの「総合好み勝者（Personal-G2）」において、`DESIGNED_FINAL` が `FREE_BASELINE` を上回った作品数を集計する。",
            "- 3作品中 **2作品以上（できれば3/3）** で `DESIGNED_FINAL > FREE_BASELINE` かつ感情起伏の伝わりやすさで優位であれば、Personal-G2 通過と判定する。",
            "- 逆に `DESIGNED_FINAL` が 1/3 以下に留まる場合は、モデル計測空間の優位が人間の受容に繋がっていない反証証拠としてプロトコルを再設計する。",
        ]
    )
    (out_dir / "BLIND_KEY_SEALED.md").write_text("\n".join(key_lines) + "\n", encoding="utf-8")

    print("[Blind Pack] Written OWNER_BLIND_PACK.md & BLIND_KEY_SEALED.md")
    print("[Leakage Audit]", json.dumps(audit, ensure_ascii=False))
    if not audit["leakage_zero_passed"]:
        raise SystemExit("ERROR: Leakage detected in OWNER_BLIND_PACK.md!")


if __name__ == "__main__":
    main()
