"""Unit tests for input models, validation, lexicon, and JSON/Markdown formatters."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vecname.composer import extract_json_object
from vecname.formatter import render_markdown, write_json, write_markdown
from vecname.lexicon import SafeLexicon
from vecname.models import load_story_input, parse_story_dict


class TestModelsAndFormatter(unittest.TestCase):
    def test_parse_minimal_story(self) -> None:
        raw = {
            "scenes": [
                {"C": "朝の公園", "M": "かわいい", "F": "子犬"},
                {"context": "夜の灯台", "target_emotion": "かっこいい", "focal_element": "双眼鏡"},
            ]
        }
        story = parse_story_dict(raw)
        self.assertEqual(story.title, "無題のネーム構成")
        self.assertEqual(len(story.scenes), 2)
        self.assertEqual(story.scenes[0].scene_id, "S01")
        self.assertEqual(story.scenes[1].scene_id, "S02")

    def test_missing_required_fields_raises(self) -> None:
        with self.assertRaises(ValueError):
            parse_story_dict({"scenes": [{"context": "公園", "target_emotion": "かわいい"}]})
        with self.assertRaises(ValueError):
            parse_story_dict({"scenes": []})

    def test_duplicate_scene_id_raises(self) -> None:
        with self.assertRaises(ValueError):
            parse_story_dict(
                {
                    "scenes": [
                        {"scene_id": "S01", "context": "A", "target_emotion": "かわいい", "focal_element": "犬"},
                        {"scene_id": "S01", "context": "B", "target_emotion": "高級", "focal_element": "時計"},
                    ]
                }
            )

    def test_demo_input_loads_cleanly(self) -> None:
        demo_path = Path(__file__).resolve().parent.parent / "examples" / "demo_observatory_story.json"
        story = load_story_input(demo_path)
        self.assertEqual(len(story.scenes), 4)
        self.assertEqual(story.scenes[0].focal_element, "文鳥")
        self.assertEqual(story.scenes[3].target_emotion, "切ない")

    def test_safe_lexicon_structure(self) -> None:
        lex = SafeLexicon()
        self.assertGreaterEqual(lex.total_items(), 150)
        sl = lex.deterministic_slice("S01:test", per_slot=3)
        self.assertGreaterEqual(len(sl), 10)
        merged = lex.merge_candidates(
            scene_key="S01:test",
            focal_element="文鳥",
            dynamic_by_slot={"lighting": ["朝の柔らかな斜光", "木の窓辺の光"]},
            custom_by_slot={"prop": ["小さな水皿"]},
            avoid_elements=["錆びた空き缶"],
            lexicon_per_slot=2,
        )
        elems = [e for _, e, _ in merged]
        self.assertNotIn("文鳥", elems)
        self.assertNotIn("錆びた空き缶", elems)
        self.assertIn("小さな水皿", elems)

    def test_extract_json_object_variants(self) -> None:
        fenced = "了解しました。\n```json\n{\"a\": 1, \"b\": [2, 3,],}\n```\n以上です。"
        self.assertEqual(extract_json_object(fenced), {"a": 1, "b": [2, 3]})
        bare = 'prefix {"x": "ok"} suffix'
        self.assertEqual(extract_json_object(bare), {"x": "ok"})

    def test_markdown_and_json_roundtrip(self) -> None:
        sample = {
            "schema_version": "1.0",
            "generated_at": "2026-12-28T01:00:00+09:00",
            "tool_version": "0.1.0",
            "run_config": {"mode": "soft_menu_audit", "pmi_method": "mode_2a", "model": "test-model"},
            "telemetry": {"pmi_calls": 10, "chat_calls": 2, "prompt_tokens": 100, "completion_tokens": 50, "total_wall_sec": 3.2},
            "story": {
                "title": "テスト作品",
                "premise": "テスト前提",
                "emotional_arc": [
                    {
                        "order": 1,
                        "scene_id": "S01",
                        "context": "朝のパン屋",
                        "target_emotion": "かわいい",
                        "focal_element": "文鳥",
                        "baseline_empty_score": -1.0,
                        "focal_score": 2.0,
                        "draft_composite_score": 2.5,
                        "final_composite_score": 3.1,
                        "net_amplification": 1.1,
                        "flagged_attenuators_count": 0,
                        "repair_accepted": True,
                    }
                ],
            },
            "scenes": [
                {
                    "scene_id": "S01",
                    "order": 1,
                    "context": "朝のパン屋",
                    "target_emotion": "かわいい",
                    "focal_element": "文鳥",
                    "emotion_validation_status": "step2_4_validated",
                    "scene_purpose": {
                        "narrative_function": "日常導入",
                        "emotional_goal": "温もり",
                        "transition_from_prev": "起点",
                        "rationale_summary": "PMIで裏付け",
                    },
                    "pmi_evidence": {
                        "baseline_empty_score": -1.0,
                        "baseline_empty_prob": 0.2689,
                        "focal_score": 2.0,
                        "focal_prob": 0.8808,
                        "focal_lift": 3.0,
                        "draft_composite_score": 2.5,
                        "final_composite_score": 3.1,
                        "net_amplification": 1.1,
                        "amplifier_menu": [],
                        "attenuator_guardrails": [{"element": "錆びた空き缶", "delta_m_vs_f": -1.5}],
                        "audit": {"repair_note": "差し替え採用", "repair_actions": []},
                    },
                    "selected_elements": [
                        {
                            "slot": "lighting",
                            "element": "朝の柔らかな斜光",
                            "delta_m_vs_f": 0.8,
                            "delta_m_loo": 0.5,
                            "status": "amplifies",
                            "role_in_scene": "増幅",
                        }
                    ],
                    "dialogue_design": {
                        "speaker": "ハル",
                        "speech_intent": "親しみを伝える",
                        "subtext": "旅立ち前の名残",
                        "emotional_hook": "短く温かい一言",
                    },
                    "name_storyboard": {
                        "page_beat_summary": "朝の光と文鳥",
                        "cuts": [
                            {
                                "cut_no": 1,
                                "shot_size_and_angle": "クローズアップ",
                                "visual_description": "文鳥が首をかしげる",
                                "lighting_and_atmosphere": "朝の柔らかな斜光",
                                "sound_or_sfx": "小鳥のさえずり",
                                "dialogue": {"speaker": "ハル", "line": "おはよう", "intent": "親しみ"},
                                "serving_elements": ["文鳥", "朝の柔らかな斜光"],
                                "cut_purpose": "導入",
                            }
                        ],
                        "image_prompt_hints": ["morning sunlight", "java sparrow"],
                    },
                }
            ],
        }
        md = render_markdown(sample)
        self.assertIn("# ネーム構成書：テスト作品", md)
        self.assertIn("朝の柔らかな斜光", md)
        self.assertIn("セリフ設計（発言の狙い層）", md)
        with tempfile.TemporaryDirectory() as td:
            jp = write_json(sample, Path(td) / "storyboard.json")
            mp = write_markdown(sample, Path(td) / "storyboard.md")
            self.assertEqual(json.loads(jp.read_text(encoding="utf-8"))["story"]["title"], "テスト作品")
            self.assertIn("コマ 1", mp.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
