# code/ — 実験パイプライン

本ディレクトリは、確率波形設計法の検証実験（EXP-B〜EXP-D）で実際に使った計測器・パイプライン・入力素材・出力結果を収録したものである。

**実行可能な形にパッケージ化されたツールは [tool/vecname/](../tool/vecname/) の方である。** 本ディレクトリは実験の再現・照合のためのもので、日常利用向けではない。

## 構成

| パス | 内容 |
|---|---|
| `instruments_src/expd_instruments.py` | 計測器本体：行動的 PMI スコアラー（Mode 2A）、較正（Phase 0）、軌跡忠実度計測、状態不変量＆口調監査（INV-04）など |
| `instruments_src/expd_pipeline.py` | パイプライン：反実仮想Δスクリーニング、白紙ピンポイント改稿、単調改善ゲート、EXP-B/EXP-C 素材との照合 |
| `scripts/run_task.py` | EXP-D：`tasks/<task_dir>/design_ledger.json` を読み、プロトコル v2 を end-to-end 実行する |
| `scripts/run_phase0_and_unit_verify.py` | Phase 0 較正・ベンチマーク＋EXP-C 実物データによる計測器再現と遡及監査 |
| `scripts/run_expc_retro_repair.py` | EXP-C の既存成果物に対する v2 遡及修復の実証 |
| `scripts/analyze_cross_task.py` | EXP-D 全3タスクの横断集計（`results/cross_task_summary.json` を生成） |
| `scripts/build_blind_pack.py` | 封印盲検パック（`blind_pack/`）の生成 |
| `tasks/` | EXP-D の3タスク実物：設計台帳（design_ledger.json）、各アーム原稿、評価結果、テレメトリ |
| `materials-expc/demo/` | EXP-C の実演実物：設計台帳、各アーム原稿、評価結果、テレメトリ |
| `materials-expb/results/approach_c_f.json` | EXP-B（逆抽出）の反実仮想Δ等の結果 JSON（Phase 0 照合用） |
| `results/` | Phase 0 および EXP-C 遡及修復の結果 JSON（実験時の出力実物） |

スクリプトが参照する入力パスは、すべて本ディレクトリ内に上記の配置で収録されている（旧配置で参照されていた `src/` は `instruments_src/` に統一済み）。

## 何がそのまま動くか

- `scripts/analyze_cross_task.py` は **同梱データだけで実行可能**（サーバ不要）。`tasks/` と `results/` の JSON を読み、`results/cross_task_summary.json` を再生成する。再生成結果はリポジトリルートの `data/cross_task_summary.json` と一致する（数値の照合が可能）。
- それ以外のスクリプト（run_task / run_phase0_and_unit_verify / run_expc_retro_repair / build_blind_pack）は、計測用モデルを配信する **llama-server が `http://127.0.0.1:8080` で稼働していることが前提**である。入力素材はすべて同梱されているが、サーバなしでは実行できない。
- 依存パッケージはリポジトリルートの `requirements.txt` を参照。

## 実験時の運用とコード構造の違い（重要）

収録コードは単一の `LlamaClient`（接続先は既定で `http://127.0.0.1:8080` のみ）で、PMI 計測と生成支援（chat 呼び出し）の両方を行う構造になっている。

しかし EXP-D の本実験では、運用は分離されていた。**ネーム原稿の執筆は外部エージェント（Gemini 系）が担い、ローカルモデルは計測専任**であった。収録コードの単一クライアント構造はこの分離を再現していない。パイプライン内のスクリーニング補助や生成支援にローカルモデル自身を使う箇所では、計測と生成の自己参照が残る。この点は README の Limitations にも明記している。
