# `vecname` 入出力スキーマ仕様書（v1.0）

本書は、ツール `vecname` が受け取る入力（物語アウトライン／シーン集合）および出力する **機械可読形式（JSON）** と **人間可読形式（Markdown ネーム構成書）** の仕様を定義する。

---

## 1. 入力形式（JSON または YAML）

最小構成では、トップレベルに `scenes` 配列を持ち、各シーンに `context` (C)・`target_emotion` (M)・`focal_element` (F) の3項目を指定するだけで動作する。

```json
{
  "title": "物語タイトル（任意）",
  "premise": "物語全体のあらすじ・前提（任意）",
  "audience_note": "受け手に届けたい全体の読後感やトーン（任意）",
  "scenes": [
    {
      "scene_id": "S01",
      "context": "朝のパン屋の裏庭",
      "target_emotion": "かわいい",
      "focal_element": "文鳥",
      "purpose": "主人公の日常と親しみやすさを確立する（省略時はアークから自動設計）",
      "narrative_role": "導入（省略可）",
      "characters": ["見習いの少年"],
      "dialogue_goal": "相手への無防備な親近感を短い一言で示す（省略可）",
      "custom_candidates": {
        "prop": ["焼き立てのバゲット", "小さな水飲み皿"]
      },
      "avoid_elements": ["壊れたゴミ箱"]
    }
  ]
}
```

### 入力フィールド定義

| 階層 | フィールド | 必須 | 型 | 説明 |
|---|---|---|---|---|
| ルート | `title` | 任意 | string | 作品タイトル（既定: `"無題のネーム構成"`） |
| ルート | `premise` | 任意 | string | 作品全体の前提・あらすじ |
| ルート | `audience_note` | 任意 | string | 全体の読後感・ターゲット方針 |
| ルート | `scenes` | **必須** | array | 1件以上のシーンオブジェクト |
| シーン | `scene_id` | 任意 | string | シーン識別子（省略時 `S01`, `S02`, ...） |
| シーン | `context` (`C`) | **必須** | string | 場面・状況（例: `朝のパン屋の裏庭`） |
| シーン | `target_emotion` (`M`) | **必須** | string | 受け手に喚起したい目標感情・印象（例: `かわいい`, `高級`, `かっこいい`, `切ない`） |
| シーン | `focal_element` (`F`) | **必須** | string | シーンの中心要素・主役モチーフ（例: `文鳥`, `真鍮の天球儀`） |
| シーン | `purpose` | 任意 | string | このシーンの物語上の目的（省略時はアーク文脈からAIが設計し明記） |
| シーン | `narrative_role` | 任意 | string | 構成上の役割（例: `導入`, `発見`, `転換`, `見せ場`, `余韻`） |
| シーン | `characters` | 任意 | array[string] | 登場人物（セリフ意図設計の主体に使用） |
| シーン | `dialogue_goal` | 任意 | string | セリフに持たせたい狙いのヒント |
| シーン | `custom_candidates` | 任意 | object | スロット名 → 追加候補リストのマップ（PMI測定プールに加算） |
| シーン | `avoid_elements` | 任意 | array[string] | ユーザーが明示的に避けたい要素 |

---

## 2. 周辺スロット定義（5チャンネル）

先行設計検討（`agy-vector-approach-result.md` §2.1）および Step 3–4 に準拠し、中心要素 `F` とは独立した5つの周辺スロットを用いる。

| スロットID | 日本語名 | 役割 |
|---|---|---|
| `environment` | 環境・背景 | 舞台を補強する背景・地形・空間ディテール |
| `lighting` | 光・空気 | 採光・逆光・影・霧・反射などの空気感 |
| `prop` | 小物・アクセント | 中心要素を引き立てる副次オブジェクト |
| `framing` | 構図・姿勢 | カメラアングル・距離感・視線・所作・余白 |
| `dialogue_cue` | 音・間・台詞調 | 環境音・静寂・話し方のトーンなど音響／間の手掛かり |

---

## 3. 機械可読出力形式（`storyboard.json`）

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-12-28T00:45:00+09:00",
  "tool_version": "0.1.0",
  "run_config": {
    "mode": "soft_menu_audit",
    "server_url": "http://127.0.0.1:8080",
    "model": "...",
    "pmi_method": "mode_2a_log_odds_strong_vs_weak",
    "candidate_strategy": "hybrid_dynamic_plus_lexicon"
  },
  "telemetry": {
    "pmi_calls": 180,
    "chat_calls": 16,
    "prompt_tokens": 12400,
    "completion_tokens": 4800,
    "cached_tokens": 1200,
    "pmi_latency_mean_sec": 0.25,
    "pmi_latency_p95_sec": 0.28,
    "total_wall_sec": 95.4
  },
  "story": {
    "title": "...",
    "premise": "...",
    "emotional_arc": [
      {
        "scene_id": "S01",
        "target_emotion": "かわいい",
        "narrative_role": "導入",
        "transition_from_prev": "物語の起点",
        "focal_score": 2.85,
        "final_composite_score": 3.92,
        "net_amplification": 1.07
      }
    ]
  },
  "scenes": [
    {
      "scene_id": "S01",
      "order": 1,
      "context": "...",
      "target_emotion": "...",
      "focal_element": "...",
      "emotion_validation_status": "step2_4_validated | newly_tested_unvalidated",
      "scene_purpose": {
        "narrative_function": "物語上の役割と機能",
        "emotional_goal": "受け手に生起させたい感情状態と強度設計",
        "transition_from_prev": "前シーンからの感情遷移・落差設計",
        "rationale_summary": "なぜこの要素構成で目標感情が裏付けられるかの要約"
      },
      "pmi_evidence": {
        "baseline_empty_score": -1.20,
        "baseline_empty_prob": 0.231,
        "focal_score": 2.15,
        "focal_prob": 0.896,
        "focal_lift": 3.35,
        "draft_pairwise_mean_score": 2.60,
        "final_pairwise_mean_score": 2.95,
        "pairwise_mean_delta_vs_f": 0.80,
        "draft_composite_score": 2.10,
        "final_composite_score": 2.55,
        "net_amplification": 0.40,
        "candidate_pool_size": 56,
        "amplifier_menu": [
          {
            "slot": "lighting",
            "element": "朝の柔らかな斜光",
            "source": "dynamic | lexicon | custom",
            "score_with_f": 3.12,
            "delta_m_vs_f": 0.97,
            "delta_m_solo": 2.40,
            "delta_m_cond": 0.97,
            "synergy": -1.43,
            "tier": "strict_amplifier | ceiling_support",
            "owner_preference_weight": 0.0
          }
        ],
        "attenuator_guardrails": [
          {
            "slot": "prop",
            "element": "錆びた鉄くず",
            "source": "lexicon",
            "score_with_f": 0.35,
            "delta_m_vs_f": -1.80,
            "tier": "attenuator"
          }
        ],
        "audit": {
          "draft_extracted_elements": ["..."],
          "draft_element_diagnostics": [
            {
              "slot": "lighting",
              "element": "朝の柔らかな斜光",
              "score_with_f": 3.12,
              "delta_m_vs_f": 0.97,
              "delta_m_solo": 2.40,
              "delta_m_loo": 0.42,
              "verdict": "amplifies | supports | neutral | attenuates"
            }
          ],
          "flagged_attenuators": [],
          "repair_triggered": false,
          "repair_actions": [],
          "post_repair_diagnostics": [],
          "repair_accepted": false,
          "repair_note": "..."
        }
      },
      "selected_elements": [
        {
          "slot": "lighting",
          "element": "朝の柔らかな斜光",
          "delta_m_vs_f": 0.97,
          "delta_m_solo": 2.40,
          "delta_m_loo": 0.42,
          "status": "amplifies | supports | neutral | repaired | attenuates",
          "role_in_scene": "この要素が目標感情Mをどう裏付けるか"
        }
      ],
      "dialogue_design": {
        "speaker": "発話者（または無言・モノローグ）",
        "speech_intent": "誰が何を狙って言うか（発言の行為目的）",
        "subtext": "言葉にしない言外の裏付け",
        "emotional_hook": "受け手の感情にどう作用させるか"
      },
      "name_storyboard": {
        "page_beat_summary": "1シーン全体の視覚・演出の流れ要約",
        "cuts": [
          {
            "cut_no": 1,
            "shot_size_and_angle": "ミドルショット／ややローアングル",
            "visual_description": "絵の内容（具体的な被写体・動作・背景）",
            "lighting_and_atmosphere": "光・色温度・空気感",
            "sound_or_sfx": "環境音・間・効果音",
            "dialogue": {
              "speaker": "見習いの少年",
              "line": "セリフ本文（無言なら空文字）",
              "intent": "この一言の狙い"
            },
            "serving_elements": ["朝の柔らかな斜光", "焼き立てのパン籠"],
            "cut_purpose": "このコマがシーンの目的と感情曲線で担う役割"
          }
        ],
        "image_prompt_hints": ["シーン全体の画像生成用キーワード・視覚要素の整理"]
      },
      "owner_feedback": {
        "overall_rating": null,
        "element_tags": {},
        "notes": ""
      }
    }
  ]
}
```

### 指標の定義（実測PMIの読み方）

- **`score` ($S(C, S, M)$)**: Step 2 検証済み Mode 2A の対数オッズ $\log P(\text{強系}) - \log P(\text{弱系})$（`n_probs=50, temperature=0.0, cache_prompt=true`）。
- **`prob`**: $\sigma(S) = 1 / (1 + e^{-S})$。$S$ がすでに $+3.0$ 以上（$p > 0.95$）のときは天井飽和（ceiling effect）により $\Delta M$ が小さく出やすいことを可視化するために併記する。
- **`delta_m_vs_f` ($\Delta M_1$)**: $S(C, [F, x], M) - S(C, [F], M)$。中心要素 $F$ に $x$ を足したときのペア限界増幅量。
- **`delta_m_solo` ($\Delta M_{\text{solo}}$)**: $S(C, [x], M) - S(C, \varnothing, M)$。要素 $x$ 単体の感情寄与量。$S(C, [F])$ が天井飽和帯（$\ge +2.5$）にあるとき、減衰要素と高水準支持要素（`supports`）を弁別するために使用する。
- **`final_pairwise_mean_score`**: $\frac{1}{|E|}\sum_{e \in E} S(C, [F, e], M)$。Mode 2A は4〜5要素同時列挙時にリスト長希釈が起きるため（本案件の実測で確認）、リスト長に依存しない主指標として併記する。
- **`delta_m_loo` ($\Delta M_{\text{LOO}}$)**: 実際にネーム案に配置された要素集合 $E$ から要素 $e$ を1つ抜いたときの差分 $S(C, [F] + E, M) - S(C, [F] + (E \setminus \{e\}), M)$。
- **`net_amplification`**: $S(C, [F] + E_{\text{final}}, M) - S(C, [F], M)$。全要素同時投入時の合成差分（リスト長希釈の影響を含む参考値）。

---

## 4. 人間可読出力形式（`storyboard.md`）

以下の構成で日本語 Markdown として自動生成される。

1. **作品ヘッダ & 実行メタデータ**（使用モード、モデル、APIコール数、所要時間）
2. **全体感情アーク & PMI増幅サマリー表**（全シーンの $C, M, F$, 目的, $S_0 \to S_F \to S_{\text{final}}$, 純増幅量, 監査結果）
3. **シーン別セクション（全シーン）**:
   - **シーンの目的と感情の裏付け**（物語機能・感情目標・前シーンからの遷移・裏付け要約）
   - **実測PMIの根拠**（ベースライン比較、採用要素テーブルと $\Delta M_1$ / $\Delta M_{\text{LOO}}$、回避した減衰ガードレール、LOO監査・ピンポイント差し替え履歴）
   - **セリフ設計（発言の狙い層）**（発話者・発言の狙い・言外の裏付け・受け手へのフック）
   - **ネーム構成（コマ割り詳細）**（全コマの構図・絵・光/空気・音/間・セリフ・使用要素・コマの目的）
   - **視覚プロンプト補助メモ & オーナー評価欄（Personal-G2用）**
