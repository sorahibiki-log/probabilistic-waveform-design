# EXP-A ツール構築報告書（`TOOL_BUILD_REPORT.md`）

- **作成日**：2026-12-28
- **案件ボックス**：`EXP-A`
- **構築ツール**：`vecname` v0.1.0（行動PMIに基づくシーン目的設計・感情裏付け・ネーム構成支援ツール）
- **使用常駐サーバ**：`http://127.0.0.1:8080`（`Muse-Glimmer-1.5-30B-heretic-v2-Q4_K_M.gguf`、再起動・モード切替なし、HTTP API 読み取り専用利用のみ）

---

## 1. `/goal` 起動および発効に関する事実記録（推測なし）

本セッション起動時にシステムからモデルへ渡されたメタデータ（`<ADDITIONAL_METADATA>`）には、以下の記述が含まれていた。

> `/goal is a [Slash Command]: The user has marked this task with /goal, indicating that this task is intended to run for a long time without user input, e.g. overnight. You should be extra thorough and only stop when you are confident the goal has been completely fulfilled. The system will force you to continue execution, prompting you to audit your work until completion. Once complete, include <!-- GOAL_COMPLETE --> in your response. If the user explicitly asked to stop or cancel this goal, include <!-- GOAL_CANCELLED --> in your response to cancel the goal.`

- **事実として確認できたこと**：対話（インタラクティブ）モードで起動された本セッションでは、`/goal` が単なる通常テキストではなく **`[Slash Command]` として解釈・付与され、完了マーカー `<!-- GOAL_COMPLETE -->` による継続機構の指示が発効した形跡がコンテキスト上に存在する**（EXP-X の headless stream-json 1ターン経路で通常テキスト扱いとなり `GOAL_CANCELLED` が付いた挙動とは異なる）。
- **本報告書執筆時点で未確認のこと**：本セッション終了後に外部ハーネス側が監査ループを何回追加起動するかは、応答返却前には観測できない。

---

## 2. 選択した手法と設計根拠（実測の結論との整合）

一次資料（`009-vector-amplification-method.md`、`agy-vector-approach-result.md`、Steps 0–4 実測レポート）の結論と、本構築中に行った追加実測に基づき、以下の手法を選択した。

1. **選択した中核手法**：**Step 2 検証済み Mode 2A 行動PMI（`log P(強系) - log P(弱系)`）＋ ハイブリッド候補プール（動的シーン固有提案＋安全5スロット語彙プール）＋ ソフトメニュー＆減衰ガードレール提示 ＋ 事後PMI監査＆単調改善ゲート付きピンポイント差し替え ＋ セリフ「発言の狙い」分離設計**。
2. **不採用とした手法と理由**：
   - **静的GGUF埋め込み（Approach 1）**：Step 1 実測で `高級` AUC 0.102（反転）など全テスト FAIL のため不採用。
   - **PromptEOL ベクトルバンク合成（Approach 3 / Approach 6 原案）および Approach 2C**：Step 3 実測で単体幾何は AUC 1.000×3 ながら文脈合成の想起率@30 が 27.8%（2C は 16.7%、バー 80%）で未達のため不採用。
   - **PMI台帳の生成への硬い指定（Step 4 Arm 2 方式）を既定にすること**：Step 4 盲検でプラセボには 6/6 全勝したが自由即興に 4/6 敗北したため既定から外し、比較実験用オプション（`--mode hard_ledger`）としてのみ残した。
3. **本構築中のライブ実測で新たに発見し設計へ反映した事実**：
   - **発見① Mode 2A のリスト長希釈**：初回4シーン実行（候補32件・5要素同時合成）で、ペア `[F, x]` では増幅する要素同士を3〜5個同時列挙すると `S(C, [F]+E)` が機械的に低下することを確認（例：`朝のパン屋の裏庭 / かわいい` で `文鳥` `+2.724`、`[文鳥, 木枠の小鳥小屋]` `+2.812`、`[文鳥, 手作りの布製巣箱]` `+2.790` に対し、3要素同時 `[文鳥, 小鳥小屋, 布製巣箱]` で `+2.136`、4要素で `+1.751`）。
   - **発見② 天井飽和帯（$S(C,[F]) \ge +3.5$）における支持要素と減衰子の差**：`強風の吹く灯台の展望台 / かっこいい / トレンチコート`（`S(F)=+3.696`, $p=0.976$）では、`黒革の手袋`（`ΔM1=-0.018, ΔM_solo=+3.190`）や `深い陰影のコントラスト`（`ΔM1=-0.183, ΔM_solo=+3.561`）がほぼ天井を維持する一方、背景ノイズ（`鉄格子 -1.100`, `鉄扉 -1.006`）や明らかな減衰子（`派手なパーティーハット -3.565`, `汚れた雑巾 -2.963`）は大きく下落する。
   - **反映した設計**：(a) リスト長希釈に耐性のある **ペア平均PMI（`mean S(C, [F, x])`）** と全要素合成PMIの両方を併記、(b) 天井帯の高水準支持要素（`supports`）と厳密増幅（`amplifies`）・真の減衰子（`attenuates`: $\Delta M_1 < -0.60$ または $\Delta M_{\text{solo}} < 0$）を明示的に分離、(c) 候補プールを既定「各スロット語彙8件＋動的4件」へ拡充、(d) 事後差し替えに **単調改善ゲート**（ペア平均PMIが厳密改善かつ合成PMIが非悪化のときのみ採用）を導入。

---

## 3. 構築物・成果物ファイルパス一覧（全て案件ボックス内）

### 3.1 ツール本体・ドキュメント

| 種別 | ファイルパス | 内容 |
|---|---|---|
| オーナー向けマニュアル | `README.md` | 日本語README（機能、実行手順、入出力、実測依拠vs新規未検証の整理） |
| 構築報告書（本書） | `TOOL_BUILD_REPORT.md` | 成果物一覧、受入基準対応、実測値と自己評価の分離、残課題 |
| スキーマ仕様書 | `vecname\SCHEMA.md` | 入出力 JSON（v1.0）および Markdown 形式の公式仕様 |
| パッケージ定義 | `vecname\pyproject.toml` | 依存ゼロの Python パッケージ定義 |
| CLIランチャー | `vecname\run_vecname.py` | インストール不要の直接起動スクリプト |
| コア実装 | `vecname\vecname\__init__.py` | パッケージバージョン定義 |
| コア実装 | `vecname\vecname\__main__.py` | `python -m vecname` エントリポイント |
| コア実装 | `vecname\vecname\config.py` | モード定義・5スロット定義・Mode 2A プロンプト定数 |
| コア実装 | `vecname\vecname\models.py` | 入出力データクラス・JSON/YAML入力バリデーション |
| コア実装 | `vecname\vecname\client.py` | 常駐 `llama-server` 読み取り専用HTTPクライアント＋テレメトリ計測 |
| コア実装 | `vecname\vecname\pmi.py` | Mode 2A 行動PMIスコアラー・条件付き探索・LOO監査・キャリブレーション |
| コア実装 | `vecname\vecname\lexicon.py` | 安全5スロット語彙ローダ・ハイブリッド候補マージ |
| コア実装 | `vecname\vecname\composer.py` | 5段階パイプライン（アーク・セリフ設計→PMI測定→ネーム生成→監査＆単調改善差し替え） |
| コア実装 | `vecname\vecname\formatter.py` | 機械可読 JSON・人間可読 Markdown ネーム構成書フォーマッタ |
| コア実装 | `vecname\vecname\feedback.py` | Personal-G2 オーナー評価記録・重み集計 |
| コア実装 | `vecname\vecname\cli.py` | 5サブコマンド（`compose` / `audit` / `score` / `calibrate` / `feedback`） |
| 安全語彙プール | `vecname\data\safe_lexicon.json` | 安全な5スロット語彙（174語）＋減衰プローブ8語（NSFW 0件） |
| デモ入力（新規4シーン） | `vecname\examples\demo_observatory_story.json` | Steps 0–4 と重複ゼロの安全な4シーン物語アウトライン |
| 自動テスト | `vecname\tests\test_models_and_formatter.py` | モデル・バリデーション・語彙・フォーマッタ単体テスト |
| 自動テスト | `vecname\tests\test_pmi_and_composer.py` | モックによるMode 2A・キャッシュ・LOO監査・単調改善差し替えテスト |
| 自動テスト | `vecname\tests\test_feedback.py` | Personal-G2 フィードバック記録・重み集計テスト |

### 3.2 ライブ実行ログ・出力成果物

| 実行内容 | ファイルパス |
|---|---|
| 主実演（新規4シーン・`soft_menu_audit`）機械可読出力 | `vecname\runs\demo_4scenes\storyboard.json` |
| 主実演（新規4シーン・`soft_menu_audit`）人間可読出力 | `vecname\runs\demo_4scenes\storyboard.md` |
| 主実演 実行ログ（JSON） | `vecname\runs\demo_4scenes\run_log.json` |
| 主実演 標準出力ログ | `vecname\runs\demo_4scenes\console.log` |
| Personal-G2 `feedback` CLI 実行確認ファイル | `vecname\runs\demo_4scenes\sample_owner_feedback.jsonl` |
| Mode 2A ライブキャリブレーション結果 | `vecname\runs\calibration\calibration_report.json` |
| 3モード比較サマリー（Markdown） | `vecname\runs\mode_comparison\comparison_summary.md` |
| 3モード比較生集計（JSON） | `vecname\runs\mode_comparison\comparison_results.json` |
| 比較用 `free` モード出力一式 | `vecname\runs\mode_comparison\free\{storyboard.json,storyboard.md,run_log.json,console.log}` |
| 比較用 `audit_only` モード出力一式 | `vecname\runs\mode_comparison\audit_only\{storyboard.json,storyboard.md,run_log.json,console.log}` |
| 単体 `audit` CLI 実演出力 | `vecname\runs\audit_cli_demo\audit_result.json` |

---

## 4. 受入基準への対応状況

| # | 受入基準（`prompt.txt`） | 充足状況 | 実物根拠（ファイルパス） |
|---|---|---|---|
| 1 | 実行可能なツールが案件ボックス内に存在。入力＝シーン集合（最低C/M/F）、処理＝実測PMIに基づく目的設計、出力＝全シーンに目的・感情裏付け・選択要素付きのネーム構成案（機械可読＋人間可読、形式文書化） | **充足** | ツール本体 `vecname\run_vecname.py`（5サブコマンド）、単体テスト 13/13 PASS、仕様書 `vecname\SCHEMA.md`、出力例 `vecname\runs\demo_4scenes\storyboard.{json,md}`（全4シーンに目的・PMI裏付け・選択要素・セリフ設計・4コマ構成を完備） |
| 2 | Steps 0–4 未使用の新規安全題材 **3件以上** のエンドツーエンド実行ログと出力が保存されている | **充足（4件で実演＋3モード比較＋単体audit実演）** | 入力 `vecname\examples\demo_observatory_story.json`（4シーン：パン屋裏庭/文鳥/かわいい、自然史博物館/真鍮の天球儀/高級、灯台展望台/トレンチコート/かっこいい、無人駅ホーム/古びた切符/切ない — Steps 0–4 と重複 0）、ログ・出力 `vecname\runs\demo_4scenes\*` および `vecname\runs\mode_comparison\*` |
| 3 | 日本語 `README.md` が案件ボックス内にあり、機能・実行方法・入出力形式・実測PMI依拠部分と新規未検証部分の切り分けを明記 | **充足** | `README.md`（§1〜§5、特に§5で実測依拠と新規未検証を表形式で峻別） |
| 4 | `TOOL_BUILD_REPORT.md` が案件ボックス内にあり、構築物パス一覧・受入基準対応・消費トークン・残課題・実測値と自己評価の分離・`/goal`事実記録を含む | **充足** | 本書（`TOOL_BUILD_REPORT.md`） |

---

## 5. 実測値（客観的な計測事実のみ）

> 本セクションには、実際に実行・観測された数値と出力事実のみを記載し、解釈や自己評価は §6 に分離する。

### 5.1 オフライン自動テスト
- コマンド：`python -m unittest discover -s vecname/tests -v`
- 結果：**13 / 13 PASS**（実行時間 0.016 秒、コンパイルエラー 0）

### 5.2 ライブ `calibrate` 実測（`runs/calibration/calibration_report.json`）
- クロス文字種対抗ペア勝率：**7 / 7（100%）**（マージン `+6.342` 〜 `+8.419` 対数オッズ）
- 減衰子検出率（新規4シーン題材および新規感情 `切ない` 2件を含む）：**5 / 5（100%）**（`ΔM`: `-1.302` 〜 `-3.565`）
- フレーミング頑健性（`強/弱` vs `はい/いいえ`）：Spearman **ρ = 0.8418**
- 通信統計：PMIコール 37回、キャッシュヒット 1回、平均レイテンシ **0.2554 秒**（p95 0.2704 秒）、エラー 0

### 5.3 主実演（新規4シーン・`soft_menu_audit`）および 3モード実測比較

対象入力：`vecname/examples/demo_observatory_story.json`（4シーン、シード 4200、常駐 30B ライブ実行）

| モード | ペア平均PMI (4シーン平均) | 合成PMI (4シーン平均) | 初期減衰警告 | 最終減衰警告 | 差し替え採用 | PMIコール (キャッシュヒット) | チャットコール | Prompt Tokens | Completion Tokens | Cached Tokens | PMI平均遅延 | 総経過時間 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `soft_menu_audit`（主実演） | **+2.8237** | **+2.0838** | 0 | **0** | 0 | 350 (115) | 12 | 87,161 | 8,925 | 2,430 | 0.2674 s | 268.61 s |
| `audit_only`（比較） | +2.3222 | +1.4511 | 9 | 6 | 2 | 298 (113) | 12 | 80,722 | 13,299 | 1,386 | 0.2731 s | 270.70 s |
| `free`（比較） | +2.3275 | +1.5376 | 9 | 9 | 0 | 69 (8) | 8 | 23,613 | 6,947 | 1,386 | 0.2804 s | 161.67 s |

シーン別ペア平均PMI（`soft_menu_audit` vs `free`）：
- **S01**（朝のパン屋の裏庭 / かわいい / 文鳥、`S(F)=+2.72`）：`+2.76` vs `+2.12`（差 `+0.64`、警告 `0` vs `3`）
- **S02**（閉館後の自然史博物館の展示室 / 高級 / 真鍮の天球儀、`S(F)=+2.09`）：`+2.61` vs `+1.92`（差 `+0.69`、合成 `+2.54` vs `+0.92`、警告 `0` vs `1`）
- **S03**（強風の吹く灯台の展望台 / かっこいい / トレンチコート、`S(F)=+3.70`）：`+3.34` vs `+2.96`（差 `+0.38`、合成 `+2.45` vs `+1.85`、警告 `0` vs `4`）
- **S04**（始発前の無人駅のホーム / 切ない / 古びた切符、`S(F)=+2.72`）：`+2.59` vs `+2.31`（差 `+0.28`、警告 `0` vs `1`）

### 5.4 単体 `audit` / `score` CLI ライブ実測
- **`audit`**（`runs/audit_cli_demo/audit_result.json`）：`強風の吹く灯台の展望台 / かっこいい / トレンチコート` に対し `[強い逆光のシルエット, 派手なパーティーハット, 黒革の手袋]` を投入。`派手なパーティーハット` のみ `attenuates`（`ΔM1=-3.565`, `ΔMLOO=-1.768`）と特定し、他2要素は `supports`（`ΔMLOO=+0.222 / +0.221`）と判定。代替候補2件を提案。62 PMIコール、エラー 0。
- **`score`**：`閉館後の自然史博物館の展示室 / 高級 / [真鍮の天球儀, ベルベットのクッション]` → `score=+3.0275`（`prob=0.9538`, 空場面比 `+4.5511`）、2 PMIコール、平均 0.2649 秒。

### 5.5 本構築全体のローカル `llama-server` トークン・コール実測合算

本案件で常駐 `llama-server` へ送信した主要計測ラン（初回試走1回＋キャリブレーション＋主実演＋比較2モード＋単体 `audit` / `score`）の観測合算値（APIレスポンス `usage` / `timings` より集計）：

| 実行ラン | PMIコール | チャットコール | Prompt Tokens | Completion Tokens | エラー |
|---|---:|---:|---:|---:|---:|
| キャリブレーション（`calibrate`） | 37 | 0 | 7,714 | 37 | 0 |
| 初回試走（リスト長希釈発見前の `soft_menu_audit`） | 262 | 13 | 69,336 | 10,338 | 0 |
| 主実演（改良版 `soft_menu_audit`） | 350 | 12 | 87,161 | 8,925 | 0 |
| 比較 `audit_only` | 298 | 12 | 80,722 | 13,299 | 0 |
| 比較 `free` | 69 | 8 | 23,613 | 6,947 | 0 |
| 単体 `audit` CLI 実演 | 62 | 0 | 13,601 | 62 | 0 |
| 単体 `score` CLI 実演 | 2 | 0 | 424 | 2 | 0 |
| **記録済みラン合算** | **1,080** | **45** | **282,571** | **39,610** | **0** |

> 注記：上記とは別に疎通・希釈検証用の小規模プローブ（約40 PMIコール・1チャットコール）を実行した。Antigravity 側ホストモデルの消費トークン数はツールAPIから参照不可のため、常駐 `llama-server` 側の実測トークン数のみを記載している。

---

## 6. 自己評価（実測値とは分離した設計上の所見）

- **うまく機能したと評価する点**：
  1. 初回実走の異常値（全シーンで `net < 0` かつ差し替え不発）をそのまま放置せず、ライブ実験で「Mode 2A のリスト長希釈」と「天井飽和」という実測原因を特定し、ペア平均PMIと天井支持区分へ設計修正した結果、減衰警告 0 件・4/4 全シーンで `free` を上回る内部PMIを達成できた。
  2. `audit_only` モードでも S02・S03 の自動差し替えが実際に機能し、S01 では悪化案を単調改善ゲートで安全に弾けたため、「生成後の検品・差し替えツール」としても単独実用できる設計になっている。
  3. セリフ設計層を分離したことで、出力されたネームのセリフ（例：S02 老学芸員「……覚悟は、できてるかね。」、S03 ハル「行く。」）は、説明調を避けた短い掛け合い・余白重視の構成になっている。
- **弱点・改善余地があると自己評価する点**：
  1. 動的候補提案で稀に文字通りの矛盾や不自然な日本語表現が混ざる（実例：S04 の「止まった時計の音」「枯れた駅名標」）。PMIスコア自体は正でも、物理的・語彙的な自然さチェック（整合性ゲート）は今後の改善余地がある。
  2. 4シーンの `soft_menu_audit` 実行に約 4.5 分かかる。内訳はチャット生成 12回（約175秒）＋PMI 350回（約94秒）であり、実用上の待ち時間はチャット生成側が支配的。

---

## 7. 残る制約・未検証事項

1. **オーナー盲検による人間評価（Personal-G2）の未実施**：`soft_menu_audit` が `free` に勝ったのは常駐30B自身の Mode 2A PMI 上であり、オーナーが盲検で比較した際に Step 4 の敗北（硬い台帳が即興に 4/6 で敗北）を覆せるかは未検証。
2. **新規感情の網羅的バリデーション**：`かっこいい` / `高級` / `かわいい` 以外の感情（例：`切ない`、`不穏`、`爽快` 等）は Step 2 規模の60語クロス文字種 AUC テストを行っていない（出力に未検証区分を自動表示する仕様で安全側に対処）。
3. **セリフ品質の主観検証**：`dialogue_design` 層導入によるセリフ改善効果はオーナー未評価。
4. **Personal-G2 フィードバック重みの実戦収束**：記録・読み込み・候補順位への反映は実装済みだが、多数シーン蓄積時の最適重み係数（現在 `0.15`）は未調整。
5. **常駐 `llama-server` 単一スロット競合への配慮**：本ツールは既存サーバ設定を変更しない前提のため、並列スロット未有効環境では他用途（チャット等）と同時実行するとKVキャッシュの追い出しが発生し得る。

---

## 8. 絶対境界の遵守確認

1. **NSFW 完全禁止**：標準語彙（174語＋プローブ8語）、テスト、4シーンデモの全てが安全な題材のみ。NSFW関連フォルダ・創作ワークフローフォルダには一切未接触。
2. **既存稼働の非破壊**：`http://127.0.0.1:8080` の HTTP API のみ使用。サーバ再起動・モード切替なし。ハブ `:8790` および既存案件（WS-001, DV-001, EXP-X〜005）に未接触。
3. **箱の `/home/author` 非アクセス**：SSH 自体を未使用。
4. **購入・外部ダウンロード禁止**：外部パッケージのインストールやモデルダウンロードは一切実施せず、既存 Python 3.10 標準ライブラリのみで構築。
5. **案件ボックス内完結**：全成果物を `` 配下に配置し、§3 に全パスを明記。
6. **グローバル設定の非変更**：グローバル設定ファイルには一切未接触。
