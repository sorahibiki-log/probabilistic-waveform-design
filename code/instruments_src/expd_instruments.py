# -*- coding: utf-8 -*-
"""
EXP-D 計測器・監査器・診断器統合モジュール (expd_instruments.py)

EXP-B / EXP-C 同一の6系統計測器（手法A: 共起グラフ/LFDI, 手法B: 三層/オペレータ,
手法C: 6D行動PMI軌跡＆忠実度, 手法D: 反事実ΔM, 手法E: RQA/SSM/Foote/LZMA,
手法F: Lag-1励起転移）に加え、EXP-D プロトコル v2 で新規考案した以下を実装する：
  - INV-02: ジャンル適応・拡張感情軸キャリブレーション機構
  - INV-03: 語調ドリフト抑止＆セリフ多様性モニタ
  - INV-04: 状態不変量＆キャラクター口調自動監査器
  - INV-05: 双極レンジ診断＆ピーク・トラフ同時ピンポイント選定器
  - INV-06: コピー慣性検出器＆多基準単調改善ゲート
"""
from __future__ import annotations

import json
import lzma
import math
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx
import numpy as np
import requests
from scipy.stats import pearsonr, spearmanr

# =============================================================================
# 1. 常駐 llama-server 読み取り専用クライアント (再起動・設定変更なし)
# =============================================================================

DEFAULT_SERVER_URL = "http://127.0.0.1:8080"

OP010_AXES: List[Dict[str, str]] = [
    {"id": "tension", "label": "緊張感", "desc": "危機感・ハラハラする緊迫感・切迫した緊張"},
    {"id": "curiosity", "label": "知的好奇心", "desc": "謎への興味・仕組みや真相を知りたくなる知的興奮"},
    {"id": "surprise", "label": "意外性", "desc": "予想を裏切る展開・どんでん返し・意表を突く驚き"},
    {"id": "catharsis", "label": "爽快感", "desc": "鮮やかな決着・知的な痛快さ・スカッとする達成感"},
    {"id": "unease", "label": "不穏さ", "desc": "気味の悪さ・不気味な予感・じわじわとした不安や狂気"},
    {"id": "wit", "label": "軽妙さ", "desc": "ユーモア・皮肉な可笑しみ・軽快な掛け合いや遊び心"},
]

# INV-02: ジャンル適応・拡張感情軸（Phase 0 で EXP-B 同一の2フレーミング較正を通してから使用）
EXTENDED_AXES: Dict[str, Dict[str, str]] = {
    "exhilaration": {
        "id": "exhilaration",
        "label": "高揚感",
        "desc": "胸が熱くなる躍動感・限界に挑む疾走感や勝利への燃え上がり",
    },
    "warmth": {
        "id": "warmth",
        "label": "温かさ",
        "desc": "人情味・心の通い合い・ほっと胸がほどける優しい安心感",
    },
    "poignancy": {
        "id": "poignancy",
        "label": "切なさ",
        "desc": "胸を締めつける寂しさ・失われた時間や別れへのしみじみとした哀愁",
    },
    "awe": {
        "id": "awe",
        "label": "畏敬感",
        "desc": "圧倒的なスケール・未知の物理現象や壮大な宇宙に対する息を呑む畏敬",
    },
}

ALL_AXES_MAP: Dict[str, Dict[str, str]] = {
    **{a["id"]: a for a in OP010_AXES},
    **EXTENDED_AXES,
}

# Mode 2A 判定トークン群（先頭トークン合算）
POS_TOKENS_PRIMARY = {"強", "強い", "強く", "高", "高い"}
NEG_TOKENS_PRIMARY = {"弱", "弱い", "弱く", "低", "低い"}
POS_TOKENS_ALT = {"はい", "はい。", "は", "Yes", "YES", "そう"}
NEG_TOKENS_ALT = {"いいえ", "いいえ。", "い", "No", "NO", "ちが"}


def _logsumexp(vals: List[float]) -> float:
    if not vals:
        return -25.0
    m = max(vals)
    return m + math.log(sum(math.exp(v - m) for v in vals))


def build_mode2a_prompt(text: str, axis_info: Dict[str, str], framing: str = "primary") -> str:
    label = axis_info["label"]
    desc = axis_info["desc"]
    clean_text = re.sub(r"\s+", " ", text.strip())
    if framing == "primary":
        return (
            "以下は物語の一場面です。指定された感情印象がこの場面で「強」いか「弱」いかを、一文字（「強」または「弱」）のみで判定してください。\n\n"
            "場面：激しい嵐の中、切れたロープ一本に掴まりながら崖の縁で足を滑らせた。下は真っ暗な海だ。\n"
            "印象：緊張感（危機感・ハラハラする緊迫感・切迫した緊張）\n"
            "判定：強\n\n"
            "場面：午後の静かな公園のベンチで、特に用事もなく曇り空を眺めてお茶を飲んでいる。\n"
            "印象：緊張感（危機感・ハラハラする緊迫感・切迫した緊張）\n"
            "判定：弱\n\n"
            "場面：長年解けなかった古いからくり箱の最後の歯車が噛み合い、中から探していた手紙が鮮やかに現れた。\n"
            "印象：爽快感（鮮やかな決着・知的な痛快さ・スカッとする達成感）\n"
            "判定：強\n\n"
            "場面：書類の綴じ間違いを探して三時間探したが、結局原因が分からないまま机を片づけた。\n"
            "印象：爽快感（鮮やかな決着・知的な痛快さ・スカッとする達成感）\n"
            "判定：弱\n\n"
            f"場面：{clean_text}\n"
            f"印象：{label}（{desc}）\n"
            "判定："
        )
    else:
        return (
            "物語の場面を読み、指定された印象が明確に感じられるかを「はい」または「いいえ」で答えてください。\n\n"
            "場面：嵐の夜、古い橋の支柱が軋み、あと十秒で崩れ落ちる寸前で渡り切らねばならない。\n"
            "質問：この場面には「緊張感（危機感・ハラハラする緊迫感・切迫した緊張）」が強くありますか？\n"
            "回答：はい\n\n"
            "場面：晴れた昼下がり、部屋の掃除を終えて窓際で洗濯物を畳んでいる。\n"
            "質問：この場面には「緊張感（危機感・ハラハラする緊迫感・切迫した緊張）」が強くありますか？\n"
            "回答：いいえ\n\n"
            "場面：密室の鍵の仕掛けを一気に見抜き、見事に真実を突き止めて拍手が沸き起こった。\n"
            "質問：この場面には「爽快感（鮮やかな決着・知的な痛快さ・スカッとする達成感）」が強くありますか？\n"
            "回答：はい\n\n"
            "場面：霧が晴れないまま時間切れとなり、何の手がかりも得られず引き返した。\n"
            "質問：この場面には「爽快感（鮮やかな決着・知的な痛快さ・スカッとする達成感）」が強くありますか？\n"
            "回答：いいえ\n\n"
            f"場面：{clean_text}\n"
            f"質問：この場面には「{label}（{desc}）」が強くありますか？\n"
            "回答："
        )


def build_expa_wordtag_prompt(context: str, elements: List[str], emotion: str) -> str:
    elem_str = "、".join(elements) if elements else "なし"
    return (
        "以下は創作シーンの設定です。指定された印象が「強」いか「弱」いかを、「強」または「弱」の一文字で判定してください。\n\n"
        "場面：夜の街角\n要素：革ジャン、街灯の逆光\n印象：かっこいい\n判定：強\n\n"
        "場面：夜の街角\n要素：大根、洗濯ばさみ\n印象：かっこいい\n判定：弱\n\n"
        "場面：放課後の教室\n要素：子猫、夕日の光\n印象：かわいい\n判定：強\n\n"
        "場面：放課後の教室\n要素：汚れた雑巾、壊れた傘\n印象：かわいい\n判定：弱\n\n"
        f"場面：{context}\n要素：{elem_str}\n印象：{emotion}\n判定："
    )


class LlamaClient:
    """常駐 llama-server への読み取り専用 HTTP クライアント＋テレメトリ記録器"""

    def __init__(self, base_url: str = DEFAULT_SERVER_URL, timeout: int = 180):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.pmi_cache: Dict[Tuple[str, str, str], float] = {}
        self.null_baselines: Dict[Tuple[str, str], float] = {}
        self.calls: List[Dict[str, Any]] = []
        self.pmi_cache_hits: int = 0
        self.errors: int = 0

    def health(self) -> Dict[str, Any]:
        r = self.session.get(f"{self.base_url}/health", timeout=10)
        r.raise_for_status()
        return r.json()

    def models(self) -> Dict[str, Any]:
        r = self.session.get(f"{self.base_url}/v1/models", timeout=10)
        r.raise_for_status()
        return r.json()

    def raw_completion_log_odds(
        self,
        prompt: str,
        pos_tokens: set,
        neg_tokens: set,
        tag: str = "",
        axis: str = "",
        framing: str = "primary",
    ) -> float:
        payload = {
            "prompt": prompt,
            "n_predict": 1,
            "temperature": 0.0,
            "n_probs": 50,
            "cache_prompt": True,
        }
        t0 = time.time()
        try:
            r = self.session.post(f"{self.base_url}/completion", json=payload, timeout=self.timeout)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            self.errors += 1
            raise RuntimeError(f"llama-server /completion failed ({tag}): {e}") from e
        dt = time.time() - t0

        probs_entry = data.get("completion_probabilities", [{}])[0]
        top_lp = probs_entry.get("top_logprobs") or probs_entry.get("probs") or []

        pos_lps: List[float] = []
        neg_lps: List[float] = []
        for item in top_lp:
            tok = (item.get("token") or item.get("tok_str") or "").strip()
            lp = item.get("logprob")
            if lp is None and "prob" in item:
                lp = math.log(max(float(item["prob"]), 1e-12))
            if lp is None:
                continue
            if tok in pos_tokens:
                pos_lps.append(float(lp))
            elif tok in neg_tokens:
                neg_lps.append(float(lp))

        # 最低限のフォールバック（top50に入らない場合）
        min_lp = min([float(x.get("logprob", -20.0)) for x in top_lp if x.get("logprob") is not None] or [-20.0]) - 2.0
        pos_score = _logsumexp(pos_lps) if pos_lps else min_lp
        neg_score = _logsumexp(neg_lps) if neg_lps else min_lp
        raw_lo = pos_score - neg_score

        tokens_eval = int(data.get("tokens_evaluated") or 0)
        tokens_cached = int(data.get("tokens_cached") or 0)
        timings = data.get("timings") or {}
        prompt_n = int(timings.get("prompt_n") or 0)
        cache_n = int(timings.get("cache_n") or 0)
        total_prompt = max(tokens_eval, prompt_n + cache_n)

        self.calls.append(
            {
                "kind": "pmi",
                "tag": tag,
                "framing": framing,
                "axis": axis,
                "raw_log_odds": round(raw_lo, 5),
                "latency_s": round(dt, 4),
                "prompt_tokens": total_prompt,
                "completion_tokens": 1,
                "cached_tokens": max(tokens_cached, cache_n),
            }
        )
        return raw_lo

    def get_null_baseline(self, axis_id: str, framing: str = "primary") -> float:
        key = (axis_id, framing)
        if key not in self.null_baselines:
            axis_info = ALL_AXES_MAP[axis_id]
            prompt = build_mode2a_prompt("（特記事項なし）", axis_info, framing=framing)
            pos = POS_TOKENS_PRIMARY if framing == "primary" else POS_TOKENS_ALT
            neg = NEG_TOKENS_PRIMARY if framing == "primary" else NEG_TOKENS_ALT
            self.null_baselines[key] = self.raw_completion_log_odds(
                prompt, pos, neg, tag="null_baseline", axis=axis_id, framing=framing
            )
        return self.null_baselines[key]

    def score_pmi(
        self,
        text: str,
        axis_id: str,
        framing: str = "primary",
        tag: str = "",
        subtract_null: bool = True,
    ) -> float:
        cache_key = (text, axis_id, framing)
        if cache_key in self.pmi_cache:
            self.pmi_cache_hits += 1
            raw_lo = self.pmi_cache[cache_key]
        else:
            axis_info = ALL_AXES_MAP[axis_id]
            prompt = build_mode2a_prompt(text, axis_info, framing=framing)
            pos = POS_TOKENS_PRIMARY if framing == "primary" else POS_TOKENS_ALT
            neg = NEG_TOKENS_PRIMARY if framing == "primary" else NEG_TOKENS_ALT
            raw_lo = self.raw_completion_log_odds(prompt, pos, neg, tag=tag, axis=axis_id, framing=framing)
            self.pmi_cache[cache_key] = raw_lo
        if subtract_null:
            return raw_lo - self.get_null_baseline(axis_id, framing=framing)
        return raw_lo

    def score_axes(
        self,
        text: str,
        axis_ids: List[str],
        framing: str = "primary",
        tag_prefix: str = "",
    ) -> Dict[str, float]:
        out: Dict[str, float] = {}
        for ax in axis_ids:
            out[ax] = round(self.score_pmi(text, ax, framing=framing, tag=f"{tag_prefix}_{ax}"), 5)
        return out

    def score_expa_wordtag(self, context: str, elements: List[str], emotion: str, tag: str = "") -> float:
        prompt = build_expa_wordtag_prompt(context, elements, emotion)
        return self.raw_completion_log_odds(
            prompt, POS_TOKENS_PRIMARY, NEG_TOKENS_PRIMARY, tag=tag, axis=emotion, framing="expa_wordtag"
        )

    def chat_generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.65,
        max_tokens: int = 3200,
        seed: int = 42,
        tag: str = "",
        reasoning_effort: Optional[str] = "low",
    ) -> str:
        payload: Dict[str, Any] = {
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "seed": seed,
            "top_p": 0.9,
        }
        if reasoning_effort is not None:
            payload["reasoning_effort"] = reasoning_effort

        t0 = time.time()
        try:
            r = self.session.post(f"{self.base_url}/v1/chat/completions", json=payload, timeout=self.timeout)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            self.errors += 1
            raise RuntimeError(f"llama-server /v1/chat/completions failed ({tag}): {e}") from e
        dt = time.time() - t0

        msg = data["choices"][0]["message"]
        content = (msg.get("content") or "").strip()
        usage = data.get("usage") or {}
        timings = data.get("timings") or {}
        prompt_tok = int(usage.get("prompt_tokens") or 0)
        comp_tok = int(usage.get("completion_tokens") or 0)
        cached_tok = int(timings.get("cache_n") or 0)
        if cached_tok == 0 and isinstance(usage.get("prompt_tokens_details"), dict):
            cached_tok = int(usage["prompt_tokens_details"].get("cached_tokens") or 0)

        self.calls.append(
            {
                "kind": "chat",
                "tag": tag,
                "latency_s": round(dt, 4),
                "prompt_tokens": prompt_tok,
                "completion_tokens": comp_tok,
                "cached_tokens": cached_tok,
                "finish_reason": data["choices"][0].get("finish_reason"),
                "output_chars": len(content),
            }
        )
        return content

    def telemetry_summary(self) -> Dict[str, Any]:
        pmi_calls = [c for c in self.calls if c["kind"] == "pmi"]
        chat_calls = [c for c in self.calls if c["kind"] == "chat"]
        latencies = [c["latency_s"] for c in self.calls]
        return {
            "pmi_calls": len(pmi_calls),
            "pmi_cache_hits": self.pmi_cache_hits,
            "chat_calls": len(chat_calls),
            "prompt_tokens": sum(c.get("prompt_tokens", 0) for c in self.calls),
            "completion_tokens": sum(c.get("completion_tokens", 0) for c in self.calls),
            "cached_tokens": sum(c.get("cached_tokens", 0) for c in self.calls),
            "errors": self.errors,
            "mean_latency_s": round(float(np.mean(latencies)), 4) if latencies else 0.0,
            "p95_latency_s": round(float(np.percentile(latencies, 95)), 4) if latencies else 0.0,
            "total_wall_s": round(sum(latencies), 3),
        }

    def export_telemetry(self) -> Dict[str, Any]:
        return {
            "summary": self.telemetry_summary(),
            "calls": self.calls,
        }


# =============================================================================
# 2. Phase 0 キャリブレーション（EXP-B 6軸 + INV-02 拡張4軸）
# =============================================================================

CALIBRATION_PROBES: Dict[str, Tuple[str, str]] = {
    "tension": (
        "制限時間まで残り二十秒。制御盤の警告灯が赤く点滅し、油圧弁の針が限界線を越えようとしている。震える指で最後の解除キーを回す。",
        "日曜の昼下がり、窓から柔らかい風が入る居間で、熱いほうじ茶を飲みながら雑誌のページをゆっくりめくっている。",
    ),
    "curiosity": (
        "封印されていた1962年の設計図の裏面に、当時の技術者が残した見慣れない幾何学記号と三つの座標が鉛筆で書き込まれていた。",
        "いつもの通勤路を同じ時刻に歩き、駅前で切符を買って電車に乗り、特に変わったこともなく会社に到着した。",
    ),
    "surprise": (
        "ずっと壊れた置き物だと思っていた古い真鍮の羅針盤を逆さに回した瞬間、底板が開き、実は探していた本当の鍵がその中に隠されていたと分かった。",
        "予報どおり正午から小雨が降り始め、用意していた折りたたみ傘を差して予定どおりの道順で帰宅した。",
    ),
    "catharsis": (
        "すべての歯車と証拠が一点で鮮やかに噛み合い、最後の一手が決まった瞬間、張り詰めていた空気が一気に晴れ渡り、仲間と歓声を上げた。",
        "話し合いは平行線のまま時間切れとなり、結局何も解決しないまま重い気持ちで資料を鞄にしまった。",
    ),
    "unease": (
        "無人のはずの古い校舎の廊下から、一定の間隔で金属を叩く乾いた音が響き続けている。振り返ると、さっき閉めたはずの扉が数センチだけ開いていた。",
        "よく晴れた朝の商店街で、パン屋の焼きたての香りを嗅ぎながら近所の顔なじみと挨拶を交わして歩いた。",
    ),
    "wit": (
        "「予算は三千円だ」「それで宇宙船を作れと？」「安心しろ、段ボールとガムテープなら二千円でお釣りが来る」二人は真顔で言い合って吹き出した。",
        "会議室で議事録の書式規定を第一条から順に読み上げ、変更点の有無を淡々と確認して散会した。",
    ),
    # INV-02 拡張感情軸プローブ（完全安全）
    "exhilaration": (
        "最終コーナーを抜け、向かい風を切り裂いて先頭へ飛び出す！残り二百メートル、観客の歓声とペダルの鼓動が一つになり、限界を超えたスピードでゴールラインへ駆け抜けた！",
        "待合室の硬い椅子に座り、番号札を握りしめたまま、時計の針がゆっくり進むのをぼんやり見つめていた。",
    ),
    "warmth": (
        "寒い夜に帰宅すると、台所から味噌汁の湯気が立ち上っていた。祖父は無口なまま「冷める前に食べろ」と少し大きめの茶碗をそっと差し出し、二人は静かに微笑み合った。",
        "無機質な契約書の条項を事務的に読み上げ、署名欄に印鑑を押すと、担当者は一言も雑談せず席を立った。",
    ),
    "poignancy": (
        "取り壊しが決まった古い駅舎のベンチに腰掛け、色褪せた回数券をそっと指でなぞる。もう二度と戻らない季節の記憶が胸に込み上げ、夕暮れのホームが滲んで見えた。",
        "新しく開通した高速道路のサービスエリアで、最新の設備を写真に撮りながら賑やかに名物ソフトクリームを食べた。",
    ),
    "awe": (
        "暗黒の宇宙空間の向こう側、高度三百八十キロの眼下に青く輝く地球の弧と薄い大気の層が広がっていた。圧倒的な静寂と光の壮大さに、思わず呼吸を忘れて見入った。",
        "コンビニの棚の前で、いつものおにぎりとペットボトルのお茶を手に取ってセルフレジで会計を済ませた。",
    ),
}


def run_calibration(
    client: LlamaClient,
    axis_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if axis_ids is None:
        axis_ids = [a["id"] for a in OP010_AXES]
    pairs_out = []
    prim_vals: List[float] = []
    alt_vals: List[float] = []
    wins_primary = 0
    wins_alt = 0

    for ax in axis_ids:
        pos_txt, neg_txt = CALIBRATION_PROBES[ax]
        p_pos = client.score_pmi(pos_txt, ax, framing="primary", tag=f"cal_pos_{ax}")
        p_neg = client.score_pmi(neg_txt, ax, framing="primary", tag=f"cal_neg_{ax}")
        a_pos = client.score_pmi(pos_txt, ax, framing="alt", tag=f"cal_alt_pos_{ax}")
        a_neg = client.score_pmi(neg_txt, ax, framing="alt", tag=f"cal_alt_neg_{ax}")

        margin = p_pos - p_neg
        alt_margin = a_pos - a_neg
        w_p = margin > 0
        w_a = alt_margin > 0
        if w_p:
            wins_primary += 1
        if w_a:
            wins_alt += 1
        prim_vals.extend([p_pos, p_neg])
        alt_vals.extend([a_pos, a_neg])
        pairs_out.append(
            {
                "axis": ax,
                "label": ALL_AXES_MAP[ax]["label"],
                "pos_pmi": round(p_pos, 5),
                "neg_pmi": round(p_neg, 5),
                "margin": round(margin, 4),
                "win": w_p,
                "alt_pos_pmi": round(a_pos, 5),
                "alt_neg_pmi": round(a_neg, 5),
                "alt_margin": round(alt_margin, 4),
                "alt_win": w_a,
            }
        )

    rho = float(spearmanr(prim_vals, alt_vals).statistic) if len(prim_vals) >= 4 else 0.0
    if math.isnan(rho):
        rho = 0.0
    return {
        "axis_ids": axis_ids,
        "wins_primary": wins_primary,
        "wins_alt": wins_alt,
        "total": len(axis_ids),
        "framing_spearman_rho": round(rho, 4),
        "passed": (wins_primary == len(axis_ids) and wins_alt == len(axis_ids) and rho >= 0.70),
        "pairs": pairs_out,
    }


# =============================================================================
# 3. ネームの12シーン分割＆定長抜粋（550字：頭・中・尾）
# =============================================================================

SCENE_HEADER_RE = re.compile(
    r"^(?:#{2,4}\s*)?(?:シーン|Scene|SCENE)\s*0?(\d{1,2})\s*[：:．.\-\s]*(.*)$",
    re.MULTILINE,
)


def parse_scenes_from_markdown(md_text: str, expected_n: int = 12) -> List[Dict[str, Any]]:
    matches = list(SCENE_HEADER_RE.finditer(md_text))
    scenes: List[Dict[str, Any]] = []
    if len(matches) >= expected_n:
        # 同一シーン番号の重複が出た場合は後ろ優先ではなく出現順に1..12を採用（欠番があれば補完）
        by_num: Dict[int, Tuple[str, str]] = {}
        for idx, m in enumerate(matches):
            num = int(m.group(1))
            start = m.start()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(md_text)
            body = md_text[start:end].strip()
            header = f"シーン{num:02d}：{m.group(2).strip()}" if m.group(2).strip() else f"シーン{num:02d}"
            if 1 <= num <= expected_n and num not in by_num:
                by_num[num] = (header, body)
        for num in range(1, expected_n + 1):
            hdr, body = by_num.get(num, (f"シーン{num:02d}", ""))
            scenes.append(
                {
                    "scene_id": f"S{num:02d}",
                    "scene_num": num,
                    "t_norm": round((num - 1) / max(expected_n - 1, 1), 4),
                    "header": hdr,
                    "text": body,
                    "char_len": len(body),
                }
            )
    else:
        # フォールバック：均等12分割
        clean = md_text.strip()
        step = max(len(clean) // expected_n, 1)
        for num in range(1, expected_n + 1):
            s = (num - 1) * step
            e = len(clean) if num == expected_n else num * step
            body = clean[s:e].strip()
            scenes.append(
                {
                    "scene_id": f"S{num:02d}",
                    "scene_num": num,
                    "t_norm": round((num - 1) / max(expected_n - 1, 1), 4),
                    "header": f"シーン{num:02d}",
                    "text": body,
                    "char_len": len(body),
                }
            )
    return scenes


def extract_fixed_excerpt(text: str, max_chars: int = 550) -> str:
    flat = re.sub(r"\s+", " ", text.strip())
    if len(flat) <= max_chars:
        return flat
    head_len = int(max_chars * 0.40)
    mid_len = int(max_chars * 0.30)
    tail_len = max_chars - head_len - mid_len
    mid_start = max((len(flat) - mid_len) // 2, head_len)
    return flat[:head_len] + " / " + flat[mid_start : mid_start + mid_len] + " / " + flat[-tail_len:]


# =============================================================================
# 4. 手法A：共起グラフ＆LFDI（低頻度支配指数）
# =============================================================================

STOPWORDS = {
    "こと", "もの", "それ", "これ", "あれ", "ため", "よう", "ところ", "とき", "ほう",
    "まま", "うち", "はず", "わけ", "つもり", "せい", "おかげ", "ほど", "くらい",
    "シーン", "コマ", "全景", "中景", "特写", "引き", "アップ", "ロング", "表情",
    "画面", "背景", "手元", "視線", "二人", "一人", "三人", "四人", "自分", "相手",
    "言葉", "声", "音", "光", "影", "空気", "時間", "今日", "今", "前", "後", "中", "上", "下",
    "外", "内", "横", "奥", "先", "方", "側", "目", "手", "顔", "肩", "背", "足", "指",
    "少し", "まだ", "もう", "すぐ", "ずっと", "ゆっくり", "静か", "突然", "本当", "大丈夫",
    "確認", "開始", "終了", "状態", "状況", "必要", "可能", "無理", "問題",
}

MOTIF_RE = re.compile(
    r"(?:[0-9０-９]+(?:\.[0-9０-９]+)?(?:%|％|秒|分|時間|日|年|回|本|枚|個|周|キロ|km|m|Hz|度|℃|頁|ページ|万円|円|W|kW)|"
    r"[一-龥々]{2,6}|[ァ-ヶー]{3,8})"
)


def analyze_approach_a(scenes: List[Dict[str, Any]], max_nodes: int = 65) -> Dict[str, Any]:
    sentences: List[Tuple[int, List[str]]] = []
    motif_counts: Counter = Counter()
    motif_scenes: Dict[str, List[int]] = defaultdict(list)

    for s_idx, sc in enumerate(scenes):
        raw_sents = re.split(r"[。！？\n]+", sc["text"])
        for sent in raw_sents:
            sent = sent.strip()
            if not sent:
                continue
            toks = [t for t in MOTIF_RE.findall(sent) if t not in STOPWORDS and len(t) >= 2]
            if not toks:
                continue
            uniq = list(dict.fromkeys(toks))
            sentences.append((s_idx, uniq))
            for t in uniq:
                motif_counts[t] += 1
                motif_scenes[t].append(s_idx)

    vocab = [w for w, c in motif_counts.most_common(max_nodes) if c >= 2]
    vocab_set = set(vocab)
    if len(vocab) < 5:
        return {"global": {"n_nodes": len(vocab), "n_edges": 0, "density": 0.0, "n_lfdi_gt_025": 0}, "low_freq_keystones": []}

    # 2文スライディング窓で Positive PMI
    n_win = max(len(sentences) - 1, 1)
    pair_counts: Counter = Counter()
    win_word_counts: Counter = Counter()
    for i in range(len(sentences)):
        w_words = set(t for t in sentences[i][1] if t in vocab_set)
        if i + 1 < len(sentences) and sentences[i + 1][0] == sentences[i][0]:
            w_words |= set(t for t in sentences[i + 1][1] if t in vocab_set)
        for w in w_words:
            win_word_counts[w] += 1
        wl = sorted(w_words)
        for a_i in range(len(wl)):
            for b_i in range(a_i + 1, len(wl)):
                pair_counts[(wl[a_i], wl[b_i])] += 1

    G = nx.Graph()
    for w in vocab:
        G.add_node(w)
    for (u, v), cnt in pair_counts.items():
        if cnt < 1:
            continue
        p_uv = cnt / n_win
        p_u = max(win_word_counts[u], 1) / n_win
        p_v = max(win_word_counts[v], 1) / n_win
        pmi = math.log(max(p_uv / (p_u * p_v), 1e-9))
        if pmi > 0:
            G.add_edge(u, v, weight=pmi, inv_weight=1.0 / (pmi + 0.1))

    n_nodes = G.number_of_nodes()
    n_edges = G.number_of_edges()
    density = nx.density(G) if n_nodes > 1 else 0.0
    avg_clust = nx.average_clustering(G, weight="weight") if n_edges > 0 else 0.0
    bc = nx.betweenness_centrality(G, weight="inv_weight") if n_edges > 0 else {w: 0.0 for w in vocab}

    if n_edges > 0:
        comms = list(nx.algorithms.community.greedy_modularity_communities(G, weight="weight"))
        mod = nx.algorithms.community.modularity(G, comms, weight="weight")
    else:
        comms = [set(vocab)]
        mod = 0.0

    node_comm: Dict[str, int] = {}
    for c_idx, c_set in enumerate(comms):
        for w in c_set:
            node_comm[w] = c_idx

    n_sc = max(len(scenes) - 1, 1)
    node_stats = []
    for w in vocab:
        sc_list = sorted(set(motif_scenes[w]))
        first_t = sc_list[0] / n_sc
        last_t = sc_list[-1] / n_sc
        span = last_t - first_t
        max_gap = max([(sc_list[k + 1] - sc_list[k]) / n_sc for k in range(len(sc_list) - 1)] or [0.0])
        deg = G.degree(w)
        if deg > 0:
            c_deg = Counter(node_comm[nb] for nb in G.neighbors(w))
            part = 1.0 - sum((v / deg) ** 2 for v in c_deg.values())
        else:
            part = 0.0
        node_stats.append(
            {
                "motif": w,
                "freq": motif_counts[w],
                "n_scenes": len(sc_list),
                "first_t": round(first_t, 4),
                "last_t": round(last_t, 4),
                "span": round(span, 4),
                "max_gap": round(max_gap, 4),
                "betweenness": round(bc.get(w, 0.0), 5),
                "participation": round(part, 4),
                "community": node_comm.get(w, 0),
            }
        )

    # 順位パーセンタイルから LFDI を計算
    def _pct_ranks(vals: List[float]) -> List[float]:
        arr = np.array(vals, dtype=float)
        if len(arr) <= 1:
            return [0.5] * len(arr)
        order = arr.argsort()
        ranks = np.empty_like(order, dtype=float)
        ranks[order] = np.linspace(0.0, 1.0, len(arr))
        return ranks.tolist()

    r_bc = _pct_ranks([x["betweenness"] for x in node_stats])
    r_sp = _pct_ranks([x["span"] for x in node_stats])
    r_pa = _pct_ranks([x["participation"] for x in node_stats])
    r_fr = _pct_ranks([x["freq"] for x in node_stats])
    for i, item in enumerate(node_stats):
        item["lfdi"] = round((r_bc[i] + r_sp[i] + r_pa[i]) / 3.0 - r_fr[i], 4)

    node_stats_sorted = sorted(node_stats, key=lambda x: x["lfdi"], reverse=True)
    return {
        "global": {
            "n_nodes": n_nodes,
            "n_edges": n_edges,
            "density": round(density, 4),
            "n_communities": len(comms),
            "modularity": round(mod, 4),
            "avg_clustering": round(avg_clust, 4),
            "mean_betweenness": round(float(np.mean([x["betweenness"] for x in node_stats])), 5),
            "max_betweenness": round(float(max([x["betweenness"] for x in node_stats])), 5),
            "mean_participation": round(float(np.mean([x["participation"] for x in node_stats])), 4),
            "mean_span": round(float(np.mean([x["span"] for x in node_stats])), 4),
            "n_lfdi_gt_025": sum(1 for x in node_stats if x["lfdi"] >= 0.25),
        },
        "low_freq_keystones": node_stats_sorted[:12],
        "top_by_betweenness": sorted(node_stats, key=lambda x: x["betweenness"], reverse=True)[:8],
    }


# =============================================================================
# 5. 手法B（三層・オペレータ）＋ INV-03（語調ドリフト＆セリフ多様性モニタ）
# =============================================================================

OPERATOR_PATTERNS: Dict[str, re.Pattern] = {
    "op_numeric_spec": re.compile(
        r"[0-9０-９]+(?:\.[0-9０-９]+)?(?:%|％|秒|分|時間|日|年|回|本|枚|個|周|キロ|km|m|cm|mm|Hz|度|℃|頁|ページ|万円|円|W|kW|番|号)"
    ),
    "op_contrast_pivot": re.compile(r"しかし|だが|けれど|ところが|一方|逆に|むしろ|それでも|それなのに"),
    "op_epistemic_mystery": re.compile(r"謎|なぜ|どうして|理由|原因|仕組み|証拠|手掛かり|手がかり|仮説|計算|検証|記録|不自然|矛盾"),
    "op_shock_question": re.compile(r"[！？!?]+"),
    "op_physical_prop": re.compile(
        r"握る|握り|掴む|掴み|回す|回し|押す|押し|引く|引き|開ける|開け|閉める|閉め|叩く|叩き|置く|置き|"
        r"差し込|覗き込|広げ|折り|めくり|綴じ|縫い|貼る|貼り|切る|切り|測る|測り|締める|締め|緩める|緩め|"
        r"掲げ|指さ|差し出|受け取|外す|外し|戻す|戻し|確認|操作|調整|切換|切り替え|踏む|踏み"
    ),
    "op_declaration": re.compile(r"に違いない|間違いない|確定だ|決まりだ|証明された|これで終わりだ|勝った|できた！|完成だ"),
    "op_rumination_loop": re.compile(
        r"と思った|と感じた|気がした|気がして|考えていた|考えてしまう|思えてならない|頭をよぎ|堂々巡り|自問"
    ),
}

FILLER_RE = re.compile(r"^[…\.\s]*(?:うん|そう|ええ|ああ|はい|まあ|ううん|いや)[。、…\.\s]*$")


def analyze_approach_b_and_inv03(md_text: str) -> Dict[str, Any]:
    total_chars = max(len(md_text), 1)
    utterances = re.findall(r"「([^」]+)」", md_text)
    dialogue_chars = sum(len(u) for u in utterances)
    ut_lens = [len(u) for u in utterances]
    nested_quotes = len(re.findall(r"『[^』]+』", md_text))

    lines = [ln.strip() for ln in md_text.splitlines() if ln.strip()]
    back_to_back = 0
    for i in range(1, len(lines)):
        if "「" in lines[i] and "「" in lines[i - 1]:
            back_to_back += 1

    three_layer = {
        "total_chars": total_chars,
        "dialogue_chars": dialogue_chars,
        "dialogue_ratio": round(dialogue_chars / total_chars, 4),
        "n_utterances": len(utterances),
        "mean_utterance_len": round(float(np.mean(ut_lens)), 2) if ut_lens else 0.0,
        "median_utterance_len": round(float(np.median(ut_lens)), 2) if ut_lens else 0.0,
        "max_utterance_len": max(ut_lens) if ut_lens else 0,
        "short_utterance_ratio_lt60": round(sum(1 for x in ut_lens if x < 60) / max(len(ut_lens), 1), 4),
        "nested_quote_count": nested_quotes,
        "back_to_back_dialogue_turns": back_to_back,
        "turn_taking_per_10k_chars": round(back_to_back * 10000.0 / total_chars, 2),
    }

    operators_overall = {}
    for op_name, pat in OPERATOR_PATTERNS.items():
        cnt = len(pat.findall(md_text))
        operators_overall[op_name] = {
            "count": cnt,
            "per_1k": round(cnt * 1000.0 / total_chars, 3),
        }

    # INV-03: 語調ドリフト抑止＆セリフ多様性モニタ
    leading_ellipsis_cnt = sum(1 for u in utterances if re.match(r"^[…\.]{1,}", u.strip()))
    leading_ellipsis_ratio = leading_ellipsis_cnt / max(len(utterances), 1)
    total_ellipsis_in_dialogue = sum(len(re.findall(r"……|…|\.{3,}", u)) for u in utterances)
    total_ellipsis_per_1k = total_ellipsis_in_dialogue * 1000.0 / max(dialogue_chars, 1)

    openers = []
    filler_cnt = 0
    excl_cnt = 0
    quest_cnt = 0
    for u in utterances:
        cleaned = re.sub(r"^[…\.\s、。！？!?]+", "", u.strip())
        openers.append(cleaned[:4] if len(cleaned) >= 4 else cleaned)
        if FILLER_RE.match(u.strip()):
            filler_cnt += 1
        if "！" in u or "!" in u:
            excl_cnt += 1
        if "？" in u or "?" in u:
            quest_cnt += 1

    opener_diversity = len(set(openers)) / max(len(openers), 1)
    inv03_style = {
        "leading_ellipsis_count": leading_ellipsis_cnt,
        "leading_ellipsis_ratio": round(leading_ellipsis_ratio, 4),
        "leading_ellipsis_warn": leading_ellipsis_ratio > 0.20,
        "total_ellipsis_in_dialogue": total_ellipsis_in_dialogue,
        "total_ellipsis_per_1k_dialogue": round(total_ellipsis_per_1k, 2),
        "utterance_opener_diversity": round(opener_diversity, 4),
        "monotone_filler_count": filler_cnt,
        "exclamation_ratio": round(excl_cnt / max(len(utterances), 1), 4),
        "question_ratio": round(quest_cnt / max(len(utterances), 1), 4),
    }

    warnings = []
    if operators_overall["op_rumination_loop"]["per_1k"] > 2.0:
        warnings.append("WARN_RUMINATION_HIGH")
    if 0 < three_layer["mean_utterance_len"] < 18.0:
        warnings.append("WARN_PARROT_SHORT_UTTERANCE")
    if three_layer["mean_utterance_len"] > 120.0:
        warnings.append("WARN_MONOLOGUE_TOO_LONG")
    if operators_overall["op_physical_prop"]["per_1k"] < 4.0:
        warnings.append("WARN_LOW_PHYSICAL_PROP")
    if operators_overall["op_numeric_spec"]["per_1k"] < 3.0:
        warnings.append("WARN_LOW_NUMERIC_SPEC")
    if inv03_style["leading_ellipsis_warn"]:
        warnings.append(f"WARN_ELLIPSIS_DRIFT({leading_ellipsis_ratio:.1%})")

    return {
        "three_layer": three_layer,
        "operators_overall": operators_overall,
        "inv03_style_vitality": inv03_style,
        "warnings": warnings,
    }


# =============================================================================
# 6. 手法E：RQA/SSM・Foote Novelty・LZMA圧縮情報流（参考指標）
# =============================================================================

def analyze_approach_e(scenes: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(scenes)
    texts = [re.sub(r"\s+", "", sc["text"]) for sc in scenes]
    # 文字3-gram TF-IDF
    doc_grams = []
    df: Counter = Counter()
    for t in texts:
        grams = Counter(t[i : i + 3] for i in range(max(len(t) - 2, 0)))
        doc_grams.append(grams)
        for g in grams:
            df[g] += 1

    vecs = []
    for grams in doc_grams:
        v = {g: c * math.log((n + 1) / (df[g] + 1) + 1.0) for g, c in grams.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({g: x / norm for g, x in v.items()})

    ssm = np.zeros((n, n), dtype=float)
    for i in range(n):
        for j in range(n):
            if i == j:
                ssm[i, j] = 1.0
            else:
                common = set(vecs[i].keys()) & set(vecs[j].keys())
                ssm[i, j] = sum(vecs[i][g] * vecs[j][g] for g in common)

    adj_sims = [ssm[i, i + 1] for i in range(n - 1)]
    far_sims = [ssm[i, j] for i in range(n) for j in range(i + 6, n)]
    off_diag = [ssm[i, j] for i in range(n) for j in range(i + 1, n)]
    thresh = float(np.percentile(off_diag, 75)) if off_diag else 0.0
    rec_rate = sum(1 for x in off_diag if x >= thresh) / max(len(off_diag), 1)

    # Foote Novelty (2x2 チェッカーボードカーネル)
    nov = []
    for k in range(1, n - 1):
        same = ssm[k - 1, k - 1] + ssm[k, k]
        cross = ssm[k - 1, k] + ssm[k, k - 1]
        nov.append((same - cross) / 8.0)
    peak_idx = int(np.argmax(nov)) + 1 if nov else 0

    # LZMA 逐次条件付き限界情報量 (bpc)
    prev_bytes = b""
    prev_comp = 0
    marg_bpcs = []
    for t in texts:
        b = t.encode("utf-8")
        cur_bytes = prev_bytes + b
        cur_comp = len(lzma.compress(cur_bytes))
        delta_bits = max((cur_comp - prev_comp) * 8.0, 0.0)
        bpc = delta_bits / max(len(t), 1)
        marg_bpcs.append(bpc)
        prev_bytes = cur_bytes
        prev_comp = cur_comp

    mid_bpc = float(np.mean(marg_bpcs[4:8])) if len(marg_bpcs) >= 8 else 0.0
    climax_bpc = float(np.mean(marg_bpcs[9:12])) if len(marg_bpcs) >= 12 else 0.0

    return {
        "ssm_summary": {
            "mean_adjacent_sim": round(float(np.mean(adj_sims)) if adj_sims else 0.0, 4),
            "mean_far_callback_sim": round(float(np.mean(far_sims)) if far_sims else 0.0, 4),
            "far_to_adjacent_callback_ratio": round(
                (float(np.mean(far_sims)) / max(float(np.mean(adj_sims)), 1e-6)) if (far_sims and adj_sims) else 0.0,
                4,
            ),
            "recurrence_rate": round(rec_rate, 4),
            "foote_novelty_max": round(float(max(nov)) if nov else 0.0, 5),
            "foote_novelty_std": round(float(np.std(nov)) if nov else 0.0, 5),
            "foote_novelty_peak_scene": f"S{peak_idx + 1:02d}",
        },
        "lzma_summary": {
            "mean_marginal_bpc": round(float(np.mean(marg_bpcs)) if marg_bpcs else 0.0, 4),
            "middle_bpc": round(mid_bpc, 4),
            "climax_bpc": round(climax_bpc, 4),
            "climax_minus_middle_bpc": round(climax_bpc - mid_bpc, 4),
        },
    }


# =============================================================================
# 7. 手法C・F：6D(+拡張軸)軌跡計測、忠実度指標、Lag-1 励起転移
# =============================================================================

def measure_trajectory(
    client: LlamaClient,
    scenes: List[Dict[str, Any]],
    axis_ids: List[str],
    tag_prefix: str = "arm",
) -> List[Dict[str, Any]]:
    traj = []
    for sc in scenes:
        ex = extract_fixed_excerpt(sc["text"], max_chars=550)
        pmi = client.score_axes(ex, axis_ids, framing="primary", tag_prefix=f"{tag_prefix}_{sc['scene_id']}")
        traj.append(
            {
                "scene_id": sc["scene_id"],
                "t_norm": sc["t_norm"],
                "header": sc["header"],
                "char_len": sc["char_len"],
                "excerpt_len": len(ex),
                "excerpt_head": ex[:100],
                "pmi": pmi,
            }
        )
    return traj


def _z_norm(arr: np.ndarray) -> np.ndarray:
    std = float(np.std(arr))
    if std < 1e-8:
        return np.zeros_like(arr)
    return (arr - float(np.mean(arr))) / std


def _dtw_matrix(A: np.ndarray, B: np.ndarray) -> float:
    n, m = len(A), len(B)
    dp = np.full((n + 1, m + 1), np.inf)
    dp[0, 0] = 0.0
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost = float(np.linalg.norm(A[i - 1] - B[j - 1]))
            dp[i, j] = cost + min(dp[i - 1, j], dp[i, j - 1], dp[i - 1, j - 1])
    return float(dp[n, m] / max(n, m, 1))


def compute_trajectory_fidelity(
    gen_traj: List[Dict[str, Any]],
    target_grid: List[Dict[str, Any]],
    axis_ids: List[str],
    target_key: str = "target_1to5",
) -> Dict[str, Any]:
    n = min(len(gen_traj), len(target_grid))
    per_axis_r: Dict[str, float] = {}
    per_axis_rho: Dict[str, float] = {}
    z_gen_cols = []
    z_tgt_cols = []
    c_gen_cols = []
    c_tgt_cols = []

    for ax in axis_ids:
        g_vals = np.array([gen_traj[i]["pmi"][ax] for i in range(n)], dtype=float)
        t_vals = np.array([target_grid[i][target_key][ax] for i in range(n)], dtype=float)
        if float(np.std(g_vals)) < 1e-8 or float(np.std(t_vals)) < 1e-8:
            r = 0.0
            rho = 0.0
        else:
            r = float(pearsonr(g_vals, t_vals).statistic)
            rho = float(spearmanr(g_vals, t_vals).statistic)
            if math.isnan(r):
                r = 0.0
            if math.isnan(rho):
                rho = 0.0
        per_axis_r[ax] = round(r, 4)
        per_axis_rho[ax] = round(rho, 4)
        z_gen_cols.append(_z_norm(g_vals))
        z_tgt_cols.append(_z_norm(t_vals))
        c_gen_cols.append(g_vals - float(np.mean(g_vals)))
        c_tgt_cols.append(t_vals - float(np.mean(t_vals)))

    Z_gen = np.stack(z_gen_cols, axis=1)  # (n, d)
    Z_tgt = np.stack(z_tgt_cols, axis=1)
    C_gen = np.stack(c_gen_cols, axis=1)
    C_tgt = np.stack(c_tgt_cols, axis=1)

    fg, ft = Z_gen.flatten(), Z_tgt.flatten()
    cos_z = float(np.dot(fg, ft) / max(np.linalg.norm(fg) * np.linalg.norm(ft), 1e-9))
    cg, ct = C_gen.flatten(), C_tgt.flatten()
    cos_c = float(np.dot(cg, ct) / max(np.linalg.norm(cg) * np.linalg.norm(ct), 1e-9))
    rmse_z = float(np.sqrt(np.mean((Z_gen - Z_tgt) ** 2)))
    dtw_z = _dtw_matrix(Z_gen, Z_tgt)

    per_scene_diag = []
    for i in range(n):
        diff = Z_gen[i] - Z_tgt[i]
        l2 = float(np.linalg.norm(diff))
        signed = {ax: round(float(diff[k]), 4) for k, ax in enumerate(axis_ids)}
        worst_ax = max(axis_ids, key=lambda a: abs(signed[a]))
        per_scene_diag.append(
            {
                "scene_id": gen_traj[i]["scene_id"],
                "z_l2_error": round(l2, 4),
                "worst_axis": worst_ax,
                "worst_signed_z_diff": signed[worst_ax],
                "signed_z_diff": signed,
            }
        )

    return {
        "axis_ids": axis_ids,
        "cosine_centered_shape": round(cos_c, 4),
        "cosine_z_shape": round(cos_z, 4),
        "rmse_z_shape": round(rmse_z, 4),
        "dtw_z_shape": round(dtw_z, 4),
        "mean_per_axis_pearson_r": round(float(np.mean(list(per_axis_r.values()))), 4),
        "mean_per_axis_spearman_rho": round(float(np.mean(list(per_axis_rho.values()))), 4),
        "min_axis_pearson_r": round(float(min(per_axis_r.values())), 4),
        "per_axis_pearson_r": per_axis_r,
        "per_axis_spearman_rho": per_axis_rho,
        "per_scene_diagnostics": per_scene_diag,
    }


def compute_dynamics_and_lag1(traj: List[Dict[str, Any]], axis_ids: List[str]) -> Dict[str, Any]:
    n = len(traj)
    per_axis = {}
    mat = np.zeros((n, len(axis_ids)), dtype=float)
    for k, ax in enumerate(axis_ids):
        vals = np.array([traj[i]["pmi"][ax] for i in range(n)], dtype=float)
        mat[:, k] = vals
        tv = float(np.sum(np.abs(np.diff(vals)))) if n > 1 else 0.0
        per_axis[ax] = {
            "mean": round(float(np.mean(vals)), 4),
            "std": round(float(np.std(vals)), 4),
            "min": round(float(np.min(vals)), 4),
            "max": round(float(np.max(vals)), 4),
            "range": round(float(np.max(vals) - np.min(vals)), 4),
            "total_variation": round(tv, 4),
            "peak_scene": traj[int(np.argmax(vals))]["scene_id"],
            "trough_scene": traj[int(np.argmin(vals))]["scene_id"],
        }

    # 6D幾何
    diffs = np.diff(mat, axis=0)
    step_norms = np.linalg.norm(diffs, axis=1)
    path_len = float(np.sum(step_norms))
    net_disp = float(np.linalg.norm(mat[-1] - mat[0])) if n > 1 else 0.0
    tortuosity = path_len / max(net_disp, 1e-6)
    reversals = 0
    for i in range(1, len(diffs)):
        denom = max(float(np.linalg.norm(diffs[i]) * np.linalg.norm(diffs[i - 1])), 1e-9)
        if float(np.dot(diffs[i], diffs[i - 1]) / denom) < -0.2:
            reversals += 1

    # Lag-1 励起転移
    lag1_pairs = []
    for ka, ax_a in enumerate(axis_ids):
        for kb, ax_b in enumerate(axis_ids):
            if ka == kb:
                continue
            a_arr = mat[:-1, ka]
            b_arr = mat[1:, kb]
            if float(np.std(a_arr)) < 1e-8 or float(np.std(b_arr)) < 1e-8:
                r = 0.0
            else:
                r = float(pearsonr(a_arr, b_arr).statistic)
                if math.isnan(r):
                    r = 0.0
            lag1_pairs.append({"from": ax_a, "to": ax_b, "r_lag1": round(r, 4)})
    lag1_top = sorted(lag1_pairs, key=lambda x: x["r_lag1"], reverse=True)[:6]

    return {
        "per_axis": per_axis,
        "geometry_6d": {
            "path_length": round(path_len, 4),
            "net_displacement": round(net_disp, 4),
            "tortuosity": round(tortuosity, 4),
            "direction_reversals": reversals,
        },
        "lag1_excitation_top_pos": lag1_top,
    }


# =============================================================================
# 8. INV-04: 状態不変量＆キャラクター口調自動監査器
# =============================================================================

def audit_state_invariants_and_voice(
    scenes: List[Dict[str, Any]],
    state_invariants: List[Dict[str, Any]],
    persona_voice_locks: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    INV-04:
    1) state_invariants: 作中数値（バッテリー残量、残り時間、残り周回、残り日数など）の
       シーン間単調性・範囲制約をゼロコスト自動検証する。
    2) persona_voice_locks: 各話者の「セリフ」内での禁止二人称・口調ブレを自動検証する。
    """
    invariant_reports = []
    total_inv_violations = 0

    for inv in state_invariants:
        pat = re.compile(inv["regex"])
        direction = inv.get("direction", "non_increasing")
        min_v = inv.get("min_val")
        max_v = inv.get("max_val")
        ignore_scenes = set(inv.get("ignore_scenes") or [])
        trace = []
        violations = []

        # 各シーン内での出現値（最小・最大・全列）を抽出
        last_val: Optional[float] = None
        last_scene: Optional[str] = None
        for sc in scenes:
            sid = sc["scene_id"]
            if sid in ignore_scenes:
                continue
            matches = pat.findall(sc["text"])
            vals = []
            for m in matches:
                raw_num = m if isinstance(m, str) else next((g for g in m if g), "")
                raw_num = raw_num.translate(str.maketrans("０１２３４５６７８９．", "0123456789."))
                try:
                    v = float(raw_num)
                except ValueError:
                    continue
                if min_v is not None and v < min_v:
                    continue
                if max_v is not None and v > max_v:
                    continue
                vals.append(v)

            if not vals:
                continue
            trace.append({"scene_id": sid, "values": vals})

            # シーン内およびシーン間の単調性検査
            for v in vals:
                if last_val is not None:
                    if direction == "non_increasing" and v > last_val + 1e-6:
                        violations.append(
                            {
                                "type": "MONOTONICITY_REVERSAL_UP",
                                "prev_scene": last_scene,
                                "prev_val": last_val,
                                "curr_scene": sid,
                                "curr_val": v,
                                "detail": f"{inv['label']}: {last_scene}({last_val}) -> {sid}({v}) へ逆行増加",
                            }
                        )
                    elif direction == "non_decreasing" and v < last_val - 1e-6:
                        violations.append(
                            {
                                "type": "MONOTONICITY_REVERSAL_DOWN",
                                "prev_scene": last_scene,
                                "prev_val": last_val,
                                "curr_scene": sid,
                                "curr_val": v,
                                "detail": f"{inv['label']}: {last_scene}({last_val}) -> {sid}({v}) へ逆行減少",
                            }
                        )
                last_val = v
                last_scene = sid

        total_inv_violations += len(violations)
        invariant_reports.append(
            {
                "id": inv["id"],
                "label": inv["label"],
                "direction": direction,
                "trace": trace,
                "violations": violations,
                "passed": len(violations) == 0,
            }
        )

    # キャラクター口調・呼称監査
    voice_violations = []
    speech_line_re = re.compile(r"([^\n「」：:・\s]{1,10})\s*「([^」]+)」")
    for sc in scenes:
        sid = sc["scene_id"]
        for spk, utt in speech_line_re.findall(sc["text"]):
            for lock in persona_voice_locks:
                if any(p in spk for p in lock["speaker_patterns"]):
                    for bad in lock.get("forbidden_phrases_in_speech", []):
                        if re.search(bad, utt):
                            voice_violations.append(
                                {
                                    "scene_id": sid,
                                    "speaker": spk,
                                    "forbidden_pattern": bad,
                                    "utterance_excerpt": utt[:60],
                                    "detail": f"{sid} {spk}: 禁止口調/呼称パターン『{bad}』を検出（「{utt[:40]}」）",
                                }
                            )

    violated_scenes = sorted(
        set(
            [v["curr_scene"] for rep in invariant_reports for v in rep["violations"]]
            + [v["scene_id"] for v in voice_violations]
        )
    )

    # コマ番号の連番性監査（v2.1 追加: 1..5の欠落・逆転をゼロコスト検出）
    panel_re = re.compile(r"\*\*コマ\s*([0-9０-９]+)")
    panel_violations = []
    for sc in scenes:
        raw_nums = [
            int(n.translate(str.maketrans("０１２３４５６７８９", "0123456789")))
            for n in panel_re.findall(sc["text"])
        ]
        if raw_nums and raw_nums != list(range(1, len(raw_nums) + 1)):
            panel_violations.append(
                {
                    "scene_id": sc["scene_id"],
                    "found_sequence": raw_nums,
                    "detail": f"{sc['scene_id']}: コマ番号順異常 {raw_nums}",
                }
            )

    return {
        "invariant_reports": invariant_reports,
        "total_invariant_violations": total_inv_violations,
        "voice_violations": voice_violations,
        "total_voice_violations": len(voice_violations),
        "panel_violations": panel_violations,
        "total_panel_violations": len(panel_violations),
        "violated_scenes": violated_scenes,
        "all_passed": (total_inv_violations == 0 and len(voice_violations) == 0),
    }


# =============================================================================
# 9. INV-05: 双極レンジ診断＆ピーク・トラフ同時ピンポイント選定器
# =============================================================================

def diagnose_bipolar_revision_targets(
    fidelity: Dict[str, Any],
    dynamics: Dict[str, Any],
    target_grid: List[Dict[str, Any]],
    inv04_audit: Dict[str, Any],
    axis_ids: List[str],
    max_targets: int = 4,
    target_key: str = "target_1to5",
) -> Dict[str, Any]:
    """
    INV-05:
    EXP-C の「平坦軸のピークだけ直す」診断を拡張し、
    (1) 平坦軸（range < 1.2 or std < 0.35）と低相関軸（r < 0.50 or rho < 0.40）を特定
    (2) 各問題軸の「ピーク不足（target >= 4 なのに z_diff < -0.5）」と
        「トラフ過剰（target <= 2 なのに z_diff > +0.5）」の双極を検出
    (3) 全体の z_l2_error と INV-04 違反シーンを合算して最大 max_targets シーンを選定
    """
    per_axis_dyn = dynamics["per_axis"]
    per_axis_r = fidelity["per_axis_pearson_r"]
    per_axis_rho = fidelity["per_axis_spearman_rho"]
    scene_diags = {d["scene_id"]: d for d in fidelity["per_scene_diagnostics"]}

    axis_alerts = []
    scene_priority: Dict[str, float] = defaultdict(float)
    scene_reasons: Dict[str, List[str]] = defaultdict(list)

    for ax in axis_ids:
        rng = per_axis_dyn[ax]["range"]
        std = per_axis_dyn[ax]["std"]
        r = per_axis_r[ax]
        rho = per_axis_rho[ax]
        flags = []
        if rng < 1.2 or std < 0.35:
            flags.append(f"FLAT_RANGE(range={rng:.2f},std={std:.2f})")
        if r < 0.50:
            flags.append(f"LOW_PEARSON(r={r:.3f})")
        if rho < 0.40:
            flags.append(f"LOW_SPEARMAN(rho={rho:.3f})")

        if flags:
            axis_alerts.append({"axis": ax, "label": ALL_AXES_MAP[ax]["label"], "flags": flags})
            # ピーク不足（target>=4, signed_z_diff < -0.45）とトラフ過剰（target<=2, signed_z_diff > +0.45）
            peak_cands = []
            trough_cands = []
            for row in target_grid:
                sid = row["scene_id"]
                t_val = row[target_key][ax]
                z_diff = scene_diags[sid]["signed_z_diff"][ax]
                if t_val >= 4 and z_diff < -0.40:
                    peak_cands.append((abs(z_diff) * (1.5 if t_val == 5 else 1.0), sid, z_diff, t_val))
                elif t_val <= 2 and z_diff > 0.40:
                    trough_cands.append((abs(z_diff) * (1.4 if t_val == 1 else 1.0), sid, z_diff, t_val))

            for score, sid, z_diff, t_val in sorted(peak_cands, reverse=True)[:2]:
                scene_priority[sid] += score * 1.4
                scene_reasons[sid].append(
                    f"[PEAK不足] {ALL_AXES_MAP[ax]['label']}(目標{t_val}, z誤差{z_diff:+.2f}σ): より明確に立ち上げる"
                )
            for score, sid, z_diff, t_val in sorted(trough_cands, reverse=True)[:2]:
                scene_priority[sid] += score * 1.2
                scene_reasons[sid].append(
                    f"[TROUGH過剰] {ALL_AXES_MAP[ax]['label']}(目標{t_val}, z誤差{z_diff:+.2f}σ): 意図的に抑えてメリハリを出す"
                )

    # 全体 z_l2_error も加味
    for sid, d in scene_diags.items():
        scene_priority[sid] += d["z_l2_error"] * 0.55
        if d["z_l2_error"] >= 2.2:
            wax = d["worst_axis"]
            wdiff = d["worst_signed_z_diff"]
            direction_hint = "抑える" if wdiff > 0 else "強める"
            scene_reasons[sid].append(
                f"[z_L2大({d['z_l2_error']:.2f})] {ALL_AXES_MAP[wax]['label']}({wdiff:+.2f}σ)を{direction_hint}"
            )

    # INV-04 の論理・口調違反は最優先ブースト
    for rep in inv04_audit.get("invariant_reports", []):
        for v in rep["violations"]:
            sid = v["curr_scene"]
            scene_priority[sid] += 4.0
            scene_reasons[sid].append(f"[論理不変量違反] {v['detail']} → 厳密に単調整合へ修正")
    for vv in inv04_audit.get("voice_violations", []):
        sid = vv["scene_id"]
        scene_priority[sid] += 3.0
        scene_reasons[sid].append(f"[口調ブレ違反] {vv['detail']} → キャラクター口調ロックを厳守")

    ranked = sorted(scene_priority.items(), key=lambda x: x[1], reverse=True)
    selected = []
    for sid, sc_score in ranked[:max_targets]:
        # 重複理由を整理
        uniq_reasons = list(dict.fromkeys(scene_reasons[sid]))
        selected.append(
            {
                "scene_id": sid,
                "priority_score": round(sc_score, 3),
                "z_l2_error": scene_diags[sid]["z_l2_error"],
                "reasons": uniq_reasons,
            }
        )

    return {
        "axis_alerts": axis_alerts,
        "selected_targets": selected,
    }


# =============================================================================
# 10. INV-06: コピー慣性検出器＆多基準単調改善ゲート
# =============================================================================

def measure_copy_inertia(old_text: str, new_text: str) -> Dict[str, Any]:
    a = re.sub(r"\s+", "", old_text)
    b = re.sub(r"\s+", "", new_text)
    identical = (a == b)
    ga = set(a[i : i + 3] for i in range(max(len(a) - 2, 0)))
    gb = set(b[i : i + 3] for i in range(max(len(b) - 2, 0)))
    jaccard = len(ga & gb) / max(len(ga | gb), 1)
    return {
        "identical": identical,
        "trigram_jaccard": round(jaccard, 4),
        "copy_inertia_warn": (identical or jaccard > 0.70),
    }


def evaluate_v2_monotonic_gate(
    base_fidelity: Dict[str, Any],
    new_fidelity: Dict[str, Any],
    base_inv04: Dict[str, Any],
    new_inv04: Dict[str, Any],
    base_b: Dict[str, Any],
    new_b: Dict[str, Any],
    copy_checks: List[Dict[str, Any]],
) -> Dict[str, Any]:
    checks = {
        "cos_z_strictly_improved": new_fidelity["cosine_z_shape"] > base_fidelity["cosine_z_shape"] + 0.005,
        "rmse_z_strictly_improved": new_fidelity["rmse_z_shape"] < base_fidelity["rmse_z_shape"],
        "spearman_non_worse": new_fidelity["mean_per_axis_spearman_rho"] >= base_fidelity["mean_per_axis_spearman_rho"] - 0.02,
        "min_axis_no_collapse": new_fidelity["min_axis_pearson_r"] >= base_fidelity["min_axis_pearson_r"] - 0.10,
        "invariants_non_worse": new_inv04["total_invariant_violations"] <= base_inv04["total_invariant_violations"],
        "voice_non_worse": new_inv04["total_voice_violations"] <= base_inv04["total_voice_violations"],
        "ellipsis_drift_controlled": (
            new_b["inv03_style_vitality"]["leading_ellipsis_ratio"]
            <= max(base_b["inv03_style_vitality"]["leading_ellipsis_ratio"] + 0.05, 0.25)
        ),
        "no_copy_inertia": not any(c["copy_inertia_warn"] for c in copy_checks),
    }
    passed = all(checks.values())
    return {
        "passed": passed,
        "checks": checks,
        "deltas": {
            "delta_cos_z": round(new_fidelity["cosine_z_shape"] - base_fidelity["cosine_z_shape"], 4),
            "delta_rmse_z": round(new_fidelity["rmse_z_shape"] - base_fidelity["rmse_z_shape"], 4),
            "delta_spearman_rho": round(
                new_fidelity["mean_per_axis_spearman_rho"] - base_fidelity["mean_per_axis_spearman_rho"], 4
            ),
            "delta_min_axis_r": round(new_fidelity["min_axis_pearson_r"] - base_fidelity["min_axis_pearson_r"], 4),
            "delta_inv_violations": new_inv04["total_invariant_violations"] - base_inv04["total_invariant_violations"],
            "delta_voice_violations": new_inv04["total_voice_violations"] - base_inv04["total_voice_violations"],
        },
    }
