"""Unit and integration tests for BehavioralPMIScorer and SceneStoryboardComposer with deterministic mock client."""

from __future__ import annotations

import json
import math
from pathlib import Path
import unittest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vecname.client import ClientTelemetry
from vecname.composer import SceneStoryboardComposer
from vecname.models import parse_story_dict
from vecname.pmi import BehavioralPMIScorer, spearman_rank_corr


class MockLlamaClient:
    """Deterministic mock client simulating Mode 2A logprobs and JSON storyboard chat responses."""

    ELEMENT_WEIGHTS = {
        "文鳥": 2.2,
        "朝の柔らかな斜光": 0.9,
        "焼き立てのパン籠": 0.7,
        "小鳥の軽やかなさえずり": 0.6,
        "錆びた空き缶": -1.8,
        "汚れた雑巾": -2.0,
        "冷たい蛍光灯の平坦な光": -1.2,
    }

    def __init__(self) -> None:
        self.base_url = "http://mock-server"
        self.telemetry = ClientTelemetry()
        self._draft_counter = 0

    def health(self) -> dict[str, str]:
        return {"status": "ok"}

    def model_name(self) -> str:
        return "mock-30b"

    def completion_logprobs(self, prompt: str, n_probs: int = 50, cache_prompt: bool = True):
        self.telemetry.pmi_calls += 1
        self.telemetry.pmi_latencies.append(0.01)
        # Extract last 要素：... line
        elem_line = ""
        for line in prompt.splitlines():
            if line.startswith("要素："):
                elem_line = line[3:].strip()
        is_alt = prompt.endswith("回答：")
        if elem_line == "なし":
            logit = -1.0
        else:
            elems = [e.strip() for e in elem_line.split("、") if e.strip()]
            logit = -0.5 + sum(self.ELEMENT_WEIGHTS.get(e, 0.25) for e in elems)
        # Convert logit = log P(pos) - log P(neg)
        p_pos = 1.0 / (1.0 + math.exp(-logit))
        p_neg = max(1e-9, 1.0 - p_pos)
        pos_tok = "はい" if is_alt else "強"
        neg_tok = "いいえ" if is_alt else "弱"
        return [
            {"token": pos_tok, "logprob": math.log(max(1e-9, p_pos))},
            {"token": neg_tok, "logprob": math.log(p_neg)},
        ], 0.01

    def chat(self, messages, temperature=0.6, max_tokens=2400, seed=None, reasoning_effort="low") -> str:
        self.telemetry.chat_calls += 1
        self.telemetry.prompt_tokens += 100
        self.telemetry.completion_tokens += 80
        user = messages[-1]["content"]
        if "narrative_function" in user:
            return json.dumps(
                {
                    "narrative_function": "日常の温もりを提示する導入",
                    "emotional_goal": "柔らかく親しみやすい『かわいい』を立ち上げる",
                    "transition_from_prev": "物語の起点",
                    "dialogue_design": {
                        "speaker": "ハル",
                        "speech_intent": "旅立ち前の名残惜しさを隠して優しく呼びかける",
                        "subtext": "もうすぐこの朝を離れる寂しさ",
                        "emotional_hook": "短く穏やかな声色で愛らしさを締める",
                    },
                },
                ensure_ascii=False,
            )
        if "以下の5スロットについて" in user:
            return json.dumps(
                {
                    "environment": ["石畳の裏庭"],
                    "lighting": ["朝の柔らかな斜光"],
                    "prop": ["焼き立てのパン籠"],
                    "framing": ["しゃがみ込んで目線を合わせた構図"],
                    "dialogue_cue": ["小鳥の軽やかなさえずり"],
                },
                ensure_ascii=False,
            )
        if "差し替え指示" in user:
            return json.dumps(
                {
                    "page_beat_summary": "朝の斜光とパン籠の香りに包まれ、文鳥がハルの指先に止まる。",
                    "used_peripheral_elements": [
                        {"slot": "lighting", "element": "朝の柔らかな斜光", "role_in_scene": "温かみを増す"},
                        {"slot": "prop", "element": "焼き立てのパン籠", "role_in_scene": "日常の愛らしさを補強"},
                    ],
                    "cuts": [
                        {
                            "cut_no": 1,
                            "shot_size_and_angle": "しゃがみ込みクローズアップ",
                            "visual_description": "焼き立てのパン籠のそばで文鳥が首をかしげる。",
                            "lighting_and_atmosphere": "朝の柔らかな斜光",
                            "sound_or_sfx": "小鳥の軽やかなさえずり",
                            "dialogue": {"speaker": "ハル", "line": "ほら、今日も一番乗りだな", "intent": "日常の親しみ"},
                            "serving_elements": ["文鳥", "朝の柔らかな斜光", "焼き立てのパン籠"],
                            "cut_purpose": "親しみと温もりを確定させる",
                        }
                    ],
                    "image_prompt_hints": ["warm morning sunlight", "java sparrow", "fresh bread basket"],
                },
                ensure_ascii=False,
            )
        # Initial draft intentionally includes an attenuator ("錆びた空き缶") to test LOO audit & monotonic repair!
        self._draft_counter += 1
        return json.dumps(
            {
                "page_beat_summary": "朝の光の中で文鳥が転がる空き缶を覗き込む。",
                "used_peripheral_elements": [
                    {"slot": "lighting", "element": "朝の柔らかな斜光", "role_in_scene": "温かさ"},
                    {"slot": "prop", "element": "錆びた空き缶", "role_in_scene": "対比の小道具"},
                ],
                "cuts": [
                    {
                        "cut_no": 1,
                        "shot_size_and_angle": "ミドルショット",
                        "visual_description": "錆びた空き缶の横で文鳥が跳ねる。",
                        "lighting_and_atmosphere": "朝の柔らかな斜光",
                        "sound_or_sfx": "乾いた金属音",
                        "dialogue": {"speaker": "ハル", "line": "おい、そっちは危ないぞ", "intent": "気遣い"},
                        "serving_elements": ["文鳥", "朝の柔らかな斜光", "錆びた空き缶"],
                        "cut_purpose": "導入",
                    }
                ],
                "image_prompt_hints": ["morning light", "java sparrow", "rusty can"],
            },
            ensure_ascii=False,
        )


class TestPMIAndComposer(unittest.TestCase):
    def test_pmi_scoring_and_cache(self) -> None:
        client = MockLlamaClient()
        scorer = BehavioralPMIScorer(client)
        s1 = scorer.score("朝のパン屋の裏庭", ["文鳥"], "かわいい")
        s2 = scorer.score("朝のパン屋の裏庭", ["文鳥"], "かわいい")
        self.assertAlmostEqual(s1, s2, places=6)
        self.assertEqual(client.telemetry.pmi_calls, 1)
        self.assertEqual(client.telemetry.pmi_cache_hits, 1)
        self.assertAlmostEqual(s1, 1.7, places=4)

    def test_loo_audit_flags_attenuator(self) -> None:
        client = MockLlamaClient()
        scorer = BehavioralPMIScorer(client)
        pair_mean, comp, diags, flagged = scorer.audit_elements(
            "朝のパン屋の裏庭",
            "かわいい",
            "文鳥",
            [("lighting", "朝の柔らかな斜光"), ("prop", "錆びた空き缶")],
        )
        self.assertIn("錆びた空き缶", flagged)
        self.assertNotIn("朝の柔らかな斜光", flagged)
        self.assertLess(comp, scorer.score("朝のパン屋の裏庭", ["文鳥"], "かわいい"))
        self.assertLess(pair_mean, scorer.score("朝のパン屋の裏庭", ["文鳥"], "かわいい"))

    def test_composer_soft_menu_audit_repairs_attenuator_monotonically(self) -> None:
        client = MockLlamaClient()
        story = parse_story_dict(
            {
                "title": "モック検証",
                "scenes": [
                    {
                        "scene_id": "S01",
                        "context": "朝のパン屋の裏庭",
                        "target_emotion": "かわいい",
                        "focal_element": "文鳥",
                    }
                ],
            }
        )
        composer = SceneStoryboardComposer(
            client=client,
            mode="soft_menu_audit",
            lexicon_per_slot=2,
            dynamic_per_slot=1,
            verbose=False,
        )
        res = composer.compose_story(story)
        sc = res["scenes"][0]
        audit = sc["pmi_evidence"]["audit"]
        self.assertIn("錆びた空き缶", audit["flagged_attenuators"])
        self.assertTrue(audit["repair_triggered"])
        self.assertTrue(audit["repair_accepted"])
        self.assertGreater(
            sc["pmi_evidence"]["final_composite_score"],
            sc["pmi_evidence"]["draft_composite_score"],
        )
        self.assertGreater(sc["pmi_evidence"]["net_amplification"], 0.0)

    def test_composer_free_mode_does_not_rewrite(self) -> None:
        client = MockLlamaClient()
        story = parse_story_dict(
            {
                "title": "フリーモード検証",
                "scenes": [
                    {"context": "朝のパン屋の裏庭", "target_emotion": "かわいい", "focal_element": "文鳥"}
                ],
            }
        )
        composer = SceneStoryboardComposer(client=client, mode="free", verbose=False)
        res = composer.compose_story(story)
        audit = res["scenes"][0]["pmi_evidence"]["audit"]
        self.assertIn("錆びた空き缶", audit["flagged_attenuators"])
        self.assertFalse(audit["repair_triggered"])
        self.assertFalse(audit["repair_accepted"])

    def test_spearman_rank_corr(self) -> None:
        self.assertAlmostEqual(spearman_rank_corr([1, 2, 3, 4], [10, 20, 30, 40]), 1.0, places=6)
        self.assertAlmostEqual(spearman_rank_corr([1, 2, 3, 4], [40, 30, 20, 10]), -1.0, places=6)


if __name__ == "__main__":
    unittest.main()
