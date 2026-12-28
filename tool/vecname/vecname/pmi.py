"""Validated Mode 2A Behavioral PMI scorer, conditional selector, LOO auditor, and calibrator."""

from __future__ import annotations

import math
from typing import Any, Sequence

from .client import LlamaServerClient
from .config import PMI_ALT_HEADER, PMI_PRIMARY_HEADER
from .models import CandidateScore, ElementAuditDiagnostic


def logsumexp(values: Sequence[float]) -> float:
    if not values:
        return -30.0
    m = max(values)
    return m + math.log(sum(math.exp(v - m) for v in values))


def sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def spearman_rank_corr(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Compute Spearman rank correlation with average tie handling (stdlib only)."""
    if len(xs) != len(ys) or len(xs) < 2:
        return 0.0

    def _ranks(vals: Sequence[float]) -> list[float]:
        indexed = sorted(enumerate(vals), key=lambda p: p[1])
        ranks = [0.0] * len(vals)
        i = 0
        while i < len(indexed):
            j = i
            while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
                j += 1
            avg_rank = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                ranks[indexed[k][0]] = avg_rank
            i = j + 1
        return ranks

    rx = _ranks(xs)
    ry = _ranks(ys)
    mx = sum(rx) / len(rx)
    my = sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den_x = math.sqrt(sum((a - mx) ** 2 for a in rx))
    den_y = math.sqrt(sum((b - my) ** 2 for b in ry))
    if den_x == 0.0 or den_y == 0.0:
        return 0.0
    return num / (den_x * den_y)


class BehavioralPMIScorer:
    """Step-2-validated Mode 2A Behavioral PMI scorer (log P(強) - log P(弱))."""

    PRIMARY_POS = ("強", "强")
    PRIMARY_NEG = ("弱",)
    ALT_POS = ("はい",)
    ALT_NEG = ("いいえ", "いい")

    def __init__(
        self,
        client: LlamaServerClient,
        n_probs: int = 50,
        framing: str = "primary",
    ) -> None:
        self.client = client
        self.n_probs = n_probs
        self.framing = framing
        self._cache: dict[tuple[str, str, tuple[str, ...], str], float] = {}

    def _build_prompt(self, context: str, elements: Sequence[str], target_emotion: str, framing: str) -> str:
        clean_elems = [e.strip() for e in elements if e and e.strip()]
        elem_str = "、".join(clean_elems) if clean_elems else "なし"
        if framing == "alt":
            return f"{PMI_ALT_HEADER}場面：{context}\n要素：{elem_str}\n印象：{target_emotion}\n回答："
        return f"{PMI_PRIMARY_HEADER}場面：{context}\n要素：{elem_str}\n印象：{target_emotion}\n判定："

    def score(
        self,
        context: str,
        elements: Sequence[str],
        target_emotion: str,
        framing: str | None = None,
    ) -> float:
        """Compute Mode 2A log-odds S(C, elements, M) = log P(pos) - log P(neg)."""
        fr = framing or self.framing
        norm_elems = tuple(e.strip() for e in elements if e and e.strip())
        cache_key = (fr, context.strip(), norm_elems, target_emotion.strip())
        if cache_key in self._cache:
            self.client.telemetry.pmi_cache_hits += 1
            return self._cache[cache_key]

        prompt = self._build_prompt(context.strip(), norm_elems, target_emotion.strip(), fr)
        top_logprobs, _ = self.client.completion_logprobs(prompt, n_probs=self.n_probs, cache_prompt=True)

        pos_prefixes = self.ALT_POS if fr == "alt" else self.PRIMARY_POS
        neg_prefixes = self.ALT_NEG if fr == "alt" else self.PRIMARY_NEG

        pos_lps: list[float] = []
        neg_lps: list[float] = []
        all_lps: list[float] = []
        for entry in top_logprobs:
            tok = str(entry.get("token") or "").strip()
            lp = float(entry.get("logprob", -30.0))
            all_lps.append(lp)
            if not tok:
                continue
            if tok.startswith(pos_prefixes):
                pos_lps.append(lp)
            elif tok.startswith(neg_prefixes):
                neg_lps.append(lp)

        floor = (min(all_lps) - 2.0) if all_lps else -30.0
        lp_pos = logsumexp(pos_lps) if pos_lps else floor
        lp_neg = logsumexp(neg_lps) if neg_lps else floor
        val = lp_pos - lp_neg
        self._cache[cache_key] = val
        return val

    def evaluate_candidates(
        self,
        context: str,
        target_emotion: str,
        focal_element: str,
        candidates: Sequence[tuple[str, str, str]],  # (slot, element, source)
        owner_weights: dict[str, float] | None = None,
        top_cond_slots: int = 3,
        cond_top_k_per_slot: int = 2,
    ) -> dict[str, Any]:
        """Score baseline, focal, and candidate pool; run conditional greedy on top candidates.

        Returns dict with baseline_empty, focal_score, focal_lift, all_scores,
        amplifier_menu, attenuator_guardrails, greedy_picks.
        """
        weights = owner_weights or {}
        s0 = self.score(context, [], target_emotion)
        sf = self.score(context, [focal_element], target_emotion)
        focal_lift = sf - s0

        seen: set[str] = {focal_element.strip()}
        scored: list[CandidateScore] = []
        for slot, elem, source in candidates:
            clean = elem.strip()
            if not clean or clean in seen:
                continue
            seen.add(clean)
            s_fx = self.score(context, [focal_element, clean], target_emotion)
            dm1 = s_fx - sf
            w = float(weights.get(clean, 0.0))
            scored.append(
                CandidateScore(
                    slot=slot,
                    element=clean,
                    source=source,
                    score_with_f=round(s_fx, 4),
                    delta_m_vs_f=round(dm1, 4),
                    owner_preference_weight=round(w, 4),
                )
            )

        # Group by slot for sequential conditional verification (Step 4 style on shortlist)
        by_slot: dict[str, list[CandidateScore]] = {}
        for item in scored:
            by_slot.setdefault(item.slot, []).append(item)
        for lst in by_slot.values():
            lst.sort(key=lambda c: c.delta_m_vs_f + 0.15 * c.owner_preference_weight, reverse=True)

        # Sequential conditional rescoring on top candidates per unused slot
        chosen_set: list[str] = [focal_element]
        used_slots: set[str] = set()
        greedy_picks: list[CandidateScore] = []
        cur_score = sf

        for _step in range(top_cond_slots):
            best_cand: CandidateScore | None = None
            best_dm_cond = -999.0
            for slot, lst in by_slot.items():
                if slot in used_slots:
                    continue
                for cand in lst[:cond_top_k_per_slot]:
                    s_next = self.score(context, chosen_set + [cand.element], target_emotion)
                    dm_cond = s_next - cur_score
                    s_solo = self.score(context, [cand.element], target_emotion)
                    dm_solo = s_solo - s0
                    cand.delta_m_solo = round(dm_solo, 4)
                    cand.delta_m_cond = round(dm_cond, 4)
                    cand.synergy = round(dm_cond - dm_solo, 4)
                    adj_score = dm_cond + 0.15 * cand.owner_preference_weight
                    if dm_cond > 0.0 and adj_score > best_dm_cond:
                        best_dm_cond = adj_score
                        best_cand = cand
            if best_cand is None:
                break
            chosen_set.append(best_cand.element)
            used_slots.add(best_cand.slot)
            cur_score = self.score(context, chosen_set, target_emotion)
            greedy_picks.append(best_cand)

        # Soft amplifier menu: prioritize strict ΔM1 > 0 per slot; when F is near ceiling (SF >= 2.5),
        # also surface verified high-solo ceiling supporters (ΔM1 >= -0.45 and ΔM_solo > +1.5), explicitly tagged.
        amplifier_menu: list[CandidateScore] = []
        for slot, lst in by_slot.items():
            strict_pos = [c for c in lst if c.delta_m_vs_f > 0.0]
            for c in strict_pos:
                c.tier = "strict_amplifier"
            if strict_pos:
                amplifier_menu.extend(strict_pos[:2])
            elif sf >= 2.5:
                # Check top 2 candidates in this slot for ceiling support via solo score
                for c in lst[:2]:
                    if c.delta_m_vs_f >= -0.45:
                        if c.delta_m_solo is None:
                            s_solo = self.score(context, [c.element], target_emotion)
                            c.delta_m_solo = round(s_solo - s0, 4)
                        if c.delta_m_solo > 1.5:
                            c.tier = "ceiling_support"
                            amplifier_menu.append(c)
        amplifier_menu.sort(
            key=lambda c: (1 if c.tier == "strict_amplifier" else 0, c.delta_m_vs_f + 0.15 * c.owner_preference_weight),
            reverse=True,
        )

        # Attenuator guardrails: worst negative candidates (ΔM1 < -0.5)
        neg_items = [c for c in scored if c.delta_m_vs_f < -0.5]
        for c in neg_items:
            c.tier = "attenuator"
        neg_items.sort(key=lambda c: c.delta_m_vs_f)
        attenuator_guardrails = neg_items[:6]

        return {
            "baseline_empty_score": round(s0, 4),
            "baseline_empty_prob": round(sigmoid(s0), 4),
            "focal_score": round(sf, 4),
            "focal_prob": round(sigmoid(sf), 4),
            "focal_lift": round(focal_lift, 4),
            "all_scores": scored,
            "by_slot": by_slot,
            "amplifier_menu": amplifier_menu,
            "attenuator_guardrails": attenuator_guardrails,
            "greedy_picks": greedy_picks,
            "greedy_composite_score": round(cur_score, 4),
        }

    def audit_elements(
        self,
        context: str,
        target_emotion: str,
        focal_element: str,
        elements_with_slots: Sequence[tuple[str, str]],  # (slot, element)
        attenuator_delta_f_threshold: float = -0.60,
        ceiling_support_delta_f_floor: float = -0.45,
        ceiling_support_solo_min: float = 1.50,
    ) -> tuple[float, float, list[ElementAuditDiagnostic], list[str]]:
        """Run pairwise + solo + composite LOO Behavioral PMI audit on drafted scene elements.

        Separates genuine attenuators (ΔM1 < -0.60 or ΔM_solo < 0) from Mode 2A multi-element
        list-length dilution and ceiling saturation when S(C, [F]) is already high.
        Returns (pairwise_mean_score, composite_score, diagnostics, flagged_attenuators).
        """
        s0 = self.score(context, [], target_emotion)
        sf = self.score(context, [focal_element], target_emotion)
        deduped: list[tuple[str, str]] = []
        seen: set[str] = {focal_element.strip()}
        for slot, elem in elements_with_slots:
            clean = elem.strip()
            if not clean or clean in seen:
                continue
            seen.add(clean)
            deduped.append((slot, clean))

        elem_names = [e for _, e in deduped]
        composite = self.score(context, [focal_element] + elem_names, target_emotion)

        diagnostics: list[ElementAuditDiagnostic] = []
        flagged: list[str] = []
        pair_scores: list[float] = []
        for idx, (slot, elem) in enumerate(deduped):
            s_fx = self.score(context, [focal_element, elem], target_emotion)
            pair_scores.append(s_fx)
            dm1 = s_fx - sf
            s_solo = self.score(context, [elem], target_emotion)
            dm_solo = s_solo - s0
            others = [e for j, e in enumerate(elem_names) if j != idx]
            s_without = self.score(context, [focal_element] + others, target_emotion)
            dm_loo = composite - s_without

            if dm1 > 0.0:
                verdict = "amplifies"
            elif dm1 < attenuator_delta_f_threshold or dm_solo < 0.0:
                verdict = "attenuates"
                flagged.append(elem)
            elif sf >= 2.5 and dm1 >= ceiling_support_delta_f_floor and dm_solo >= ceiling_support_solo_min:
                verdict = "supports"
            else:
                verdict = "neutral"

            diagnostics.append(
                ElementAuditDiagnostic(
                    slot=slot,
                    element=elem,
                    score_with_f=round(s_fx, 4),
                    delta_m_vs_f=round(dm1, 4),
                    delta_m_solo=round(dm_solo, 4),
                    delta_m_loo=round(dm_loo, 4),
                    verdict=verdict,
                )
            )
        pair_mean = (sum(pair_scores) / len(pair_scores)) if pair_scores else sf
        return round(pair_mean, 4), round(composite, 4), diagnostics, flagged

    def run_calibration(self) -> dict[str, Any]:
        """Run live Mode 2A sanity calibration: cross-script separation, attenuators, new emotion, framing stability."""
        cross_script_pairs = [
            # (context, positive_item, negative_same_script_decoy, target)
            ("高級ホテルのロビー", "キャビア", "大根", "高級"),
            ("高級ホテルのロビー", "ダイヤモンド", "雑巾", "高級"),
            ("高級ホテルのロビー", "シャンパン", "割り箸", "高級"),
            ("夜の街角", "日本刀", "ほうれん草", "かっこいい"),
            ("夜の街角", "黒革のコート", "消しゴム", "かっこいい"),
            ("放課後の教室", "パンダ", "洗濯物", "かわいい"),
            ("放課後の教室", "子猫", "どぶネズミ", "かわいい"),
        ]
        pair_results = []
        pair_wins = 0
        primary_scores: list[float] = []
        alt_scores: list[float] = []

        for ctx, pos, neg, target in cross_script_pairs:
            sp = self.score(ctx, [pos], target, framing="primary")
            sn = self.score(ctx, [neg], target, framing="primary")
            sp_alt = self.score(ctx, [pos], target, framing="alt")
            sn_alt = self.score(ctx, [neg], target, framing="alt")
            primary_scores.extend([sp, sn])
            alt_scores.extend([sp_alt, sn_alt])
            win = sp > sn
            if win:
                pair_wins += 1
            pair_results.append(
                {
                    "context": ctx,
                    "target": target,
                    "positive": pos,
                    "negative": neg,
                    "pos_score": round(sp, 4),
                    "neg_score": round(sn, 4),
                    "margin": round(sp - sn, 4),
                    "win": win,
                }
            )

        attenuator_checks = [
            ("強風の吹く灯台の展望台", "トレンチコート", "派手なパーティーハット", "かっこいい"),
            ("閉館後の自然史博物館の展示室", "真鍮の天球儀", "汚れた雑巾", "高級"),
            ("朝のパン屋の裏庭", "文鳥", "錆びた空き缶", "かわいい"),
            ("始発前の無人駅のホーム", "古びた切符", "派手なプラスチックのメガホン", "切ない"),
            ("始発前の無人駅のホーム", "古びた切符", "騒がしい工事のドリル音", "切ない"),
        ]
        att_results = []
        att_neg_count = 0
        for ctx, focal, att, target in attenuator_checks:
            sf = self.score(ctx, [focal], target)
            sa = self.score(ctx, [focal, att], target)
            dm = sa - sf
            is_neg = dm < 0.0
            if is_neg:
                att_neg_count += 1
            att_results.append(
                {
                    "context": ctx,
                    "focal": focal,
                    "attenuator": att,
                    "target": target,
                    "focal_score": round(sf, 4),
                    "with_att_score": round(sa, 4),
                    "delta_m": round(dm, 4),
                    "detected_negative": is_neg,
                }
            )

        framing_rho = spearman_rank_corr(primary_scores, alt_scores)
        return {
            "cross_script_pair_wins": pair_wins,
            "cross_script_pair_total": len(cross_script_pairs),
            "cross_script_pass": pair_wins == len(cross_script_pairs),
            "attenuator_negative_count": att_neg_count,
            "attenuator_total": len(attenuator_checks),
            "attenuator_pass": att_neg_count == len(attenuator_checks),
            "framing_spearman_rho": round(framing_rho, 4),
            "framing_pass": framing_rho >= 0.75,
            "pair_details": pair_results,
            "attenuator_details": att_results,
        }
