"""Unit tests for pure helpers in topik.py."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import topik  # noqa: E402


class ExamGapsTests(unittest.TestCase):
    def test_exam_gaps_includes_writing_51_54_without_choice_fields(self):
        gw_51_52 = {
            "id": "gw-51-52",
            "instruction": "※ [51~52] 다음을 읽고 ㉠과 ㉡에 들어갈 말을 각각 한 문장으로 쓰십시오.",
            "passageText": None,
            "example": None,
            "transcript": None,
            "sentenceTranslations": None,
        }
        q51 = {
            "id": "q51",
            "type": "short_answer",
            "groupId": "gw-51-52",
            "group": gw_51_52,
            "passageText": "한국어를 공부한 지 1년이 되었습니다. ( ㉠ ). 그래서 ( ㉡ ).",
            "prompt": None,
            "givenSentence": None,
            "labeledItems": None,
            "transcript": None,
            "acceptedAnswers": [
                {"label": "㉠", "variants": ["처음에는 발음이 어려웠습니다"]},
                {"label": "㉡", "variants": ["매일 연습했습니다"]},
            ],
            "explanation": None,
            "sentenceTranslations": None,
            "options": [],
        }
        q52 = {
            "id": "q52",
            "type": "short_answer",
            "groupId": "gw-51-52",
            "group": gw_51_52,
            "passageText": "모임에 꼭 참석해 주시기 바랍니다.",
            "prompt": None,
            "givenSentence": None,
            "labeledItems": None,
            "transcript": None,
            "acceptedAnswers": [],
            "explanation": "1. Phân tích chỗ trống...",
            "sentenceTranslations": {
                "passage_text": [
                    {
                        "ko": "모임에 꼭 참석해 주시기 바랍니다.",
                        "vi": "Mong quý vị nhất định tham dự buổi họp mặt.",
                        "source": "ai",
                    }
                ]
            },
            "options": [],
        }
        gw_53 = {
            "id": "gw-53",
            "instruction": "※ [53] 다음을 참고하여 글을 쓰십시오.",
            "passageText": None,
            "example": None,
            "transcript": None,
            "sentenceTranslations": None,
        }
        q53 = {
            "id": "q53",
            "type": "essay",
            "groupId": "gw-53",
            "group": gw_53,
            "prompt": "다음 그래프를 보고 변화를 설명하십시오.",
            "passageText": None,
            "givenSentence": None,
            "labeledItems": None,
            "transcript": None,
            "charMin": 200,
            "charMax": 300,
            "modelAnswer": "   ",
            "explanation": None,
            "sentenceTranslations": None,
            "options": [],
        }
        gw_54 = {
            "id": "gw-54",
            "instruction": "※ [54] 다음을 주제로 하여 자신의 생각을 쓰십시오.",
            "passageText": None,
            "example": None,
            "transcript": None,
            "sentenceTranslations": None,
        }
        q54_done = {
            "id": "q54",
            "type": "essay",
            "groupId": "gw-54",
            "group": gw_54,
            "prompt": "환경 보호의 필요성에 대해 쓰십시오.",
            "passageText": None,
            "givenSentence": None,
            "labeledItems": None,
            "transcript": None,
            "charMin": 600,
            "charMax": 700,
            "modelAnswer": "정부는 &quot;환경&quot; 보호 정책을 강화해야 한다.",
            "explanation": "1. Bố cục mở-thân-kết...",
            "sentenceTranslations": {
                "prompt": [
                    {
                        "ko": "환경 보호의 필요성에 대해 쓰십시오.",
                        "vi": "Hãy viết về sự cần thiết của việc bảo vệ môi trường.",
                        "source": "ai",
                    }
                ]
            },
            "options": [],
        }
        gr_1 = {
            "id": "gr-1",
            "instruction": "※ [1~2] ( )에 들어갈 가장 알맞은 것을 고르십시오.",
            "passageText": None,
            "example": None,
            "transcript": None,
            "sentenceTranslations": None,
        }
        qr1 = {
            "id": "qr1",
            "type": "mcq",
            "groupId": "gr-1",
            "group": gr_1,
            "prompt": "날씨가 ( ) 옷을 따뜻하게 입었다.",
            "passageText": None,
            "givenSentence": None,
            "labeledItems": None,
            "transcript": None,
            "correctOption": 1,
            "explanation": None,
            "sentenceTranslations": None,
            "options": [
                {"position": 1, "text": "추워서", "mediaId": None, "translation": None, "translationSource": None},
                {"position": 2, "text": "추우면", "mediaId": None, "translation": "nếu lạnh", "translationSource": "ai"},
            ],
        }

        exam = {
            "id": "exam-1",
            "type": "topik_2",
            "sections": [
                {
                    "id": "sec-w",
                    "skill": "writing",
                    "items": [
                        {"order": 1, "question": q51},
                        {"order": 2, "question": q52},
                        {"order": 3, "question": q53},
                        {"order": 4, "question": q54_done},
                    ],
                },
                {
                    "id": "sec-r",
                    "skill": "reading",
                    "items": [{"order": 1, "question": qr1}],
                },
            ],
        }

        gaps = topik.exam_gaps(exam)
        by_id = {r["question_id"]: r for r in gaps}

        self.assertNotIn("q54", by_id)

        r51 = by_id["q51"]
        self.assertEqual(r51["type"], "short_answer")
        self.assertEqual(r51["number"], 51)
        self.assertEqual(r51["blank_labels"], ["㉠", "㉡"])
        self.assertEqual(r51["accepted_answers"], q51["acceptedAnswers"])
        self.assertEqual(set(r51["missing"]), {"explanation", "passage_text"})
        self.assertNotIn("options", r51)
        self.assertNotIn("correct_option", r51)

        r52 = by_id["q52"]
        self.assertEqual(r52["type"], "short_answer")
        self.assertEqual(r52["missing"], ["accepted_answers"])
        self.assertEqual(r52["blank_labels"], ["㉠", "㉡"])
        self.assertNotIn("options", r52)
        self.assertNotIn("correct_option", r52)

        r53 = by_id["q53"]
        self.assertEqual(r53["type"], "essay")
        self.assertEqual(r53["number"], 53)
        self.assertEqual(r53["char_range"], [200, 300])
        self.assertIsNone(r53["model_answer"])
        self.assertEqual(set(r53["missing"]), {"model_answer", "explanation", "prompt"})
        self.assertNotIn("options", r53)
        self.assertNotIn("correct_option", r53)

        # When modelAnswer is present on an essay missing explanation, unescape HTML entities.
        q54_done["explanation"] = ""
        gaps2 = {r["question_id"]: r for r in topik.exam_gaps(exam)}
        self.assertEqual(
            gaps2["q54"]["model_answer"],
            '정부는 "환경" 보호 정책을 강화해야 한다.',
        )
        self.assertEqual(gaps2["q54"]["missing"], ["explanation"])
        self.assertNotIn("options", gaps2["q54"])

        # Choice question still carries correct_option and options.
        rr1 = by_id["qr1"]
        self.assertEqual(rr1["type"], "mcq")
        self.assertEqual(rr1["correct_option"], 1)
        self.assertEqual(len(rr1["options"]), 2)


class AlignSttUnitsTests(unittest.TestCase):
    def test_align_stt_units_slices_boundary_segments_by_word_midpoints(self):
        g_1_4 = {
            "id": "g-1-4",
            "instruction": "※ [1~4] 다음을 듣고 물음에 알맞은 대답을 고르십시오.",
            "transcript": None,
        }
        g_25_26 = {
            "id": "g-25-26",
            "instruction": "※ [25~26] 다음을 듣고 물음에 답하십시오.",
            "transcript": None,
        }

        def make_q(qid, num, group, transcript=None):
            return {
                "id": qid,
                "sourceNumber": num,
                "type": "mcq",
                "groupId": group["id"],
                "group": group,
                "prompt": f"물음 {num}",
                "passageText": None,
                "transcript": transcript,
                "correctOption": 2,
                "options": [
                    {"position": 1, "text": "네, 갔어요."},
                    {"position": 2, "text": "네, 지금 가요."},
                ],
            }

        q1 = make_q("q1", 1, g_1_4)
        q2 = make_q("q2", 2, g_1_4)
        q3 = make_q("q3", 3, g_1_4, transcript="남자: 어제 뭐 했어요?\n여자: 영화를 봤어요.")
        q4 = make_q("q4", 4, g_1_4)
        q25 = make_q("q25", 25, g_25_26)
        q26 = make_q("q26", 26, g_25_26)

        exam = {
            "id": "exam-t1",
            "type": "topik_1",
            "sections": [
                {
                    "id": "sec-l",
                    "skill": "listening",
                    "audioMediaId": "media-1",
                    "items": [
                        {"order": 1, "question": q1},
                        {"order": 2, "question": q2},
                        {"order": 3, "question": q3},
                        {"order": 4, "question": q4},
                        {"order": 25, "question": q25},
                        {"order": 26, "question": q26},
                    ],
                }
            ],
        }

        marks = {
            "sectionId": "sec-l",
            "mediaId": "media-1",
            "units": [
                {"kind": "question", "id": "q1", "from": 1, "to": 1, "startMs": 1000, "endMs": 4800, "status": "auto"},
                {"kind": "question", "id": "q2", "from": 2, "to": 2, "startMs": 5000, "endMs": 8500, "status": "auto"},
                {"kind": "question", "id": "q3", "from": 3, "to": 3, "startMs": 9000, "endMs": 12000, "status": "checked"},
                {"kind": "question", "id": "q4", "from": 4, "to": 4, "startMs": None, "endMs": None, "status": None},
                {"kind": "question", "id": "q25", "from": 25, "to": 25, "startMs": 20000, "endMs": 30000, "status": "auto"},
                {"kind": "question", "id": "q26", "from": 26, "to": 26, "startMs": 30000, "endMs": 40000, "status": "auto"},
            ],
        }

        stt_segments = [
            {
                "startMs": 1200,
                "endMs": 3200,
                "text": "1번. 학교에 가요?",
                "avgLogprob": -0.1,
                "words": [
                    {"word": "1번.", "startMs": 1200, "endMs": 1800},
                    {"word": "학교에", "startMs": 1900, "endMs": 2500},
                    {"word": "가요?", "startMs": 2500, "endMs": 3200},
                ],
            },
            # Straddles boundary at 5000 ms between q1 and q2
            {
                "startMs": 4200,
                "endMs": 5900,
                "text": "네, 지금 가요. 2번. 도서관에",
                "avgLogprob": -0.2,
                "words": [
                    {"word": "네,", "startMs": 4200, "endMs": 4500},     # mid 4350 -> q1
                    {"word": "지금", "startMs": 4550, "endMs": 4850},    # mid 4700 -> q1
                    {"word": "가요.", "startMs": 4860, "endMs": 5040},   # mid 4950 -> q1
                    {"word": "2번.", "startMs": 5040, "endMs": 5400},    # mid 5220 -> q2
                    {"word": "도서관에", "startMs": 5450, "endMs": 5900},  # mid 5675 -> q2
                ],
            },
            {
                "startMs": 6000,
                "endMs": 8000,
                "text": "있어요?",
                "avgLogprob": -0.1,
                "words": [{"word": "있어요?", "startMs": 6000, "endMs": 8000}],
            },
            {
                "startMs": 9200,
                "endMs": 11500,
                "text": "3번. 어제 뭐 했어요?",
                "avgLogprob": -0.1,
                "words": [],
            },
            {
                "startMs": 20500,
                "endMs": 29000,
                "text": "여보세요, 예약하고 싶은데요.",
                "avgLogprob": -0.1,
                "words": [],
            },
        ]

        res = topik.align_stt_units(exam, marks, stt_segments, include_all=False)
        self.assertEqual(
            res["unmarked_units"],
            [{"kind": "question", "id": "q4", "from": 4, "to": 4}],
        )
        unit_ids = [u["id"] for u in res["units"]]
        self.assertEqual(unit_ids, ["q1", "q2", "q25", "q26"])
        self.assertNotIn("q3", unit_ids)
        self.assertNotIn("q4", unit_ids)

        by_id = {u["id"]: u for u in res["units"]}
        self.assertIn("학교에 가요?", by_id["q1"]["stt_text"])
        self.assertIn("네, 지금 가요.", by_id["q1"]["stt_text"])
        self.assertNotIn("2번.", by_id["q1"]["stt_text"])
        self.assertNotIn("도서관에", by_id["q1"]["stt_text"])

        self.assertIn("2번. 도서관에", by_id["q2"]["stt_text"])
        self.assertIn("있어요?", by_id["q2"]["stt_text"])
        self.assertNotIn("지금 가요.", by_id["q2"]["stt_text"])

        # TOPIK I group 1-4: each question has its own dialogue -> shared_group_dialogue False
        self.assertFalse(by_id["q1"]["shared_group_dialogue"])
        self.assertEqual(by_id["q1"]["target"], "question.transcript")
        self.assertEqual(by_id["q1"]["mark_end_ms"], 4800)

        # TOPIK I pair 25-26 with empty group.transcript -> shared_group_dialogue True
        self.assertTrue(by_id["q25"]["shared_group_dialogue"])
        self.assertTrue(by_id["q26"]["shared_group_dialogue"])
        self.assertEqual(by_id["q25"]["target"], "group.transcript")

        # include_all=True retains q3 (which already has transcript)
        res_all = topik.align_stt_units(exam, marks, stt_segments, include_all=True)
        self.assertEqual([u["id"] for u in res_all["units"]], ["q1", "q2", "q3", "q25", "q26"])
        q3_unit = next(u for u in res_all["units"] if u["id"] == "q3")
        self.assertIn("어제 뭐 했어요?", q3_unit["transcript"])

    def test_align_stt_units_group_unit_and_wordless_boundary_fallback(self):
        g_21_22 = {
            "id": "g-21-22",
            "instruction": "※ [21~22] 다음을 듣고 물음에 답하십시오.",
            "transcript": None,
        }
        q21 = {
            "id": "q21",
            "sourceNumber": 21,
            "type": "mcq",
            "groupId": "g-21-22",
            "group": g_21_22,
            "prompt": "남자의 중심 생각으로 알맞은 것을 고르십시오.",
            "passageText": None,
            "transcript": None,
            "correctOption": 1,
            "options": [{"position": 1, "text": "운동이 중요하다."}],
        }
        q22 = {
            "id": "q22",
            "sourceNumber": 22,
            "type": "mcq",
            "groupId": "g-21-22",
            "group": g_21_22,
            "prompt": "들은 내용으로 맞는 것을 고르십시오.",
            "passageText": None,
            "transcript": None,
            "correctOption": 3,
            "options": [{"position": 3, "text": "여자는 매일 걷는다."}],
        }
        exam = {
            "id": "exam-t2",
            "type": "topik_2",
            "sections": [
                {
                    "id": "sec-l",
                    "skill": "listening",
                    "items": [
                        {"order": 21, "question": q21},
                        {"order": 22, "question": q22},
                    ],
                }
            ],
        }
        marks = {
            "units": [
                {"kind": "group", "id": "g-21-22", "from": 21, "to": 22, "startMs": 1000, "endMs": 4900, "status": "auto"},
                {"kind": "group", "id": "g-23-24", "from": 23, "to": 24, "startMs": 5000, "endMs": 9000, "status": "auto"},
            ]
        }
        stt_segments = [
            # Straddles 5000 ms with empty words -> midpoint 4800 < 5000 -> goes to g-21-22
            {"startMs": 4200, "endMs": 5400, "text": "건강을 위해 걸어야 합니다.", "words": []},
        ]
        res = topik.align_stt_units(exam, marks, stt_segments)
        by_id = {u["id"]: u for u in res["units"]}
        self.assertEqual(by_id["g-21-22"]["target"], "group.transcript")
        self.assertFalse(by_id["g-21-22"]["shared_group_dialogue"])
        self.assertEqual(len(by_id["g-21-22"]["questions"]), 2)
        self.assertEqual(by_id["g-21-22"]["stt_text"], "건강을 위해 걸어야 합니다.")
        self.assertEqual(by_id["g-23-24"]["stt_text"], "")


if __name__ == "__main__":
    unittest.main()
