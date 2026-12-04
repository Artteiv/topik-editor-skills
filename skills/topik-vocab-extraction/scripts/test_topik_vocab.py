"""Tests of the pure steps of topik_vocab.py: python3 -m unittest test_topik_vocab.py"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import topik_vocab as tv  # noqa: E402

PASS1 = """## U1
학교에 | 학교 | noun |
갔어요 | 가다 | verb | kw

## U2
간장을 | 간장 | noun |
배가 | 배 | noun |
이뤄졌다 | 이뤄지다 | verb |
민수 | 민수 | proper_noun |
"""


def word(id_, term, homonym, senses, pos="noun"):
    return {"id": id_, "term": term, "homonymNo": homonym, "partOfSpeech": pos,
            "source": "krdict", "reviewed": True,
            "senses": [{"id": f"{id_}-s{i}", "meaning": m} for i, m in enumerate(senses, 1)]}


LOOKUPS = {
    "학교": {"exact": [word("school", "학교", 0, ["trường học"])], "suggestions": []},
    "가다": {"exact": [word("go", "가다", 0, ["đi", "trôi qua"], "verb")], "suggestions": []},
    "간장": {"exact": [word("soy", "간장", 1, ["nước tương"])], "suggestions": []},
    "배": {"exact": [word("pear", "배", 1, ["quả lê"]), word("ship", "배", 2, ["con tàu"])], "suggestions": []},
    "이뤄지다": {"exact": [], "suggestions": [word("realize", "이루어지다", 0, ["được thực hiện"], "verb")]},
}


class Pass1(unittest.TestCase):
    def test_reads_rows_by_unit(self):
        rows, errors = tv.parse_pass1(PASS1)
        self.assertEqual(errors, [])
        self.assertEqual([r["unit"] for r in rows], ["U1", "U1", "U2", "U2", "U2", "U2"])
        self.assertEqual(rows[1], {"id": "r2", "unit": "U1", "form": "갔어요", "lemma": "가다",
                                   "partOfSpeech": "verb", "isKeyword": True})

    def test_reports_bad_lines(self):
        _, errors = tv.parse_pass1("## U1\n학교에 | 학교\n갔어요 | 가다 | verbish |\n")
        self.assertEqual(len(errors), 2)


class Coverage(unittest.TestCase):
    UNITS = {"U1": {"tokens": ["학교에", "갔어요", "어제"]}, "U2": {"tokens": ["간장을"]}, "U3": {"tokens": ["좋아요"]}}

    def test_refuses_a_unit_left_out_and_names_words_left_out(self):
        rows, _ = tv.parse_pass1("## U1\n학교에 | 학교 | noun |\n갔어요 | 가다 | verb |\n## U2\n간장을 | 간장 | noun |\n")
        errors, gaps = tv.uncovered(self.UNITS, rows)
        # A unit sent with no words would be marked extracted with none.
        self.assertEqual(errors, ["U3: no rows in pass 1"])
        self.assertEqual(gaps, ["U1: 어제"])


class Pass2(unittest.TestCase):
    def setUp(self):
        self.rows, _ = tv.parse_pass1(PASS1)
        self.plan = tv.plan_pass2(self.rows, LOOKUPS)

    def kind_of(self, form):
        row = next(r for r in self.rows if r["form"] == form)
        return next(k for k, ids in self.plan.items() if row["id"] in ids)

    def test_sorts_rows_by_what_the_agent_must_decide(self):
        # One word, one sense, a homonym number: checked, not decided blind.
        self.assertEqual(self.kind_of("간장을"), "check")
        self.assertEqual(self.kind_of("학교에"), "check")
        self.assertEqual(self.kind_of("갔어요"), "choose")
        self.assertEqual(self.kind_of("배가"), "choose")
        self.assertEqual(self.kind_of("이뤄졌다"), "suggest")
        # Names are never words to learn.
        self.assertEqual(self.kind_of("민수"), "skip")

    def test_fills_the_meaning_and_ids_of_what_was_picked(self):
        answers = tv.parse_answers("r2 w1s2\nr4 w2s1\nr5 w1s1\nr3 w1: gan\n")
        words, offered, missing = tv.apply_pass2(self.rows, LOOKUPS, self.plan, answers)
        self.assertEqual(missing, [])
        by_form = {w["form"]: w for unit in words.values() for w in unit}
        self.assertEqual(by_form["학교에"], {"form": "학교에", "lemma": "학교", "partOfSpeech": "noun",
                                           "meaning": "trường học", "isKeyword": False,
                                           "wordId": "school", "senseId": "school-s1"})
        self.assertEqual((by_form["갔어요"]["senseId"], by_form["갔어요"]["meaning"]), ("go-s2", "trôi qua"))
        self.assertEqual(by_form["배가"]["wordId"], "ship")
        # A suggestion taken: the lemma becomes the store's term.
        self.assertEqual((by_form["이뤄졌다"]["lemma"], by_form["이뤄졌다"]["wordId"]), ("이루어지다", "realize"))
        # An exception of the check list: a new sense of the word, no sense id.
        self.assertEqual((by_form["간장을"]["meaning"], by_form["간장을"]["senseId"]), ("gan", None))
        self.assertEqual(by_form["민수"]["wordId"], None)
        self.assertEqual(set(offered), {"school", "go", "soy", "pear", "ship", "realize"})

    def test_names_rows_left_undecided(self):
        _, _, missing = tv.apply_pass2(self.rows, LOOKUPS, self.plan, {})
        self.assertEqual(sorted(missing), ["r2", "r4", "r5"])


class VocabReviewCuration(unittest.TestCase):
    def sample_review(self, set_id="set-1", set_status="draft", unextracted=False):
        return {
            "examId": "exam-1",
            "examType": "topik_2",
            "setId": set_id,
            "setStatus": set_status,
            "units": [
                {
                    "kind": "question",
                    "questionId": "q12",
                    "groupId": None,
                    "label": "Câu 12",
                    "hasText": True,
                    "extracted": True,
                    "parts": [{"label": "passage", "text": "정부는 정책을 강화해야 한다."}],
                    "words": [
                        {
                            "wordId": "w-pick-1",
                            "senseId": "s-1",
                            "term": "강화하다",
                            "homonymNo": 0,
                            "partOfSpeech": "verb",
                            "meaning": "tăng cường",
                            "forms": ["강화해야"],
                            "aiSuggested": False,
                            "isKeyword": True,
                            "grade": "B",
                            "level": 4,
                            "examCount": 3,
                            "score": 80,
                            "excluded": None,
                            "inSet": True,
                        },
                        {
                            "wordId": "w-cand-low",
                            "senseId": "s-2",
                            "term": "정책",
                            "homonymNo": 0,
                            "partOfSpeech": "noun",
                            "meaning": "chính sách",
                            "forms": ["정책을"],
                            "aiSuggested": False,
                            "isKeyword": False,
                            "grade": "B",
                            "level": 3,
                            "examCount": 5,
                            "score": 55,
                            "excluded": None,
                            "inSet": False,
                        },
                        {
                            "wordId": "w-excl",
                            "senseId": "s-excl",
                            "term": "고르다",
                            "homonymNo": 0,
                            "partOfSpeech": "verb",
                            "meaning": "chọn",
                            "forms": ["고르십시오"],
                            "aiSuggested": False,
                            "isKeyword": False,
                            "grade": "A",
                            "level": 1,
                            "examCount": 20,
                            "score": 0,
                            "excluded": "instruction",
                            "inSet": False,
                        },
                    ],
                },
                {
                    "kind": "question",
                    "questionId": "q54",
                    "groupId": None,
                    "label": "Câu 54",
                    "hasText": True,
                    "extracted": not unextracted,
                    "parts": [{"label": "model answer", "text": "온실가스 감축을 강화해야 한다."}],
                    "words": [
                        {
                            "wordId": "w-pick-1",
                            "senseId": "s-1",
                            "term": "강화하다",
                            "homonymNo": 0,
                            "partOfSpeech": "verb",
                            "meaning": "tăng cường",
                            "forms": ["강화해야"],
                            "aiSuggested": False,
                            "isKeyword": False,
                            "grade": "B",
                            "level": 4,
                            "examCount": 3,
                            "score": 80,
                            "excluded": None,
                            "inSet": True,
                        },
                        {
                            "wordId": "w-pick-2",
                            "senseId": "s-3",
                            "term": "감축",
                            "homonymNo": 0,
                            "partOfSpeech": "noun",
                            "meaning": "cắt giảm",
                            "forms": ["감축을"],
                            "aiSuggested": True,
                            "isKeyword": False,
                            "grade": "C",
                            "level": 5,
                            "examCount": 1,
                            "score": 72,
                            "excluded": None,
                            "inSet": True,
                        },
                        {
                            "wordId": "w-cand-high",
                            "senseId": "s-4",
                            "term": "온실가스",
                            "homonymNo": 0,
                            "partOfSpeech": "noun",
                            "meaning": "khí nhà kính",
                            "forms": ["온실가스"],
                            "aiSuggested": False,
                            "isKeyword": True,
                            "grade": "C",
                            "level": 5,
                            "examCount": 2,
                            "score": 92,
                            "excluded": None,
                            "inSet": False,
                        },
                    ],
                },
                {
                    "kind": "group",
                    "questionId": None,
                    "groupId": "g-empty",
                    "label": "Đoạn chung 1–2",
                    "hasText": False,
                    "extracted": False,
                    "parts": [],
                    "words": [],
                },
            ],
        }

    def test_index_and_render_review(self):
        indexed = tv.index_review(self.sample_review())
        self.assertEqual([p["code"] for p in indexed["picked"]], ["p1", "p2"])
        self.assertEqual(indexed["picked"][0]["units"], ["Câu 12", "Câu 54"])
        # Candidates ranked by score desc: 온실가스 (92) then 정책 (55); excluded omitted.
        self.assertEqual([c["code"] for c in indexed["candidates"]], ["c1", "c2"])
        self.assertEqual([c["term"] for c in indexed["candidates"]], ["온실가스", "정책"])

        rendered = tv.render_review(indexed)
        self.assertIn("Picked (2)", rendered)
        self.assertIn("Candidates (2)", rendered)
        self.assertIn("p1", rendered)
        self.assertIn("강화하다", rendered)
        self.assertIn("Câu 12, Câu 54", rendered)
        self.assertIn("c1", rendered)
        self.assertIn("온실가스", rendered)

    def test_index_review_refuses_missing_set_or_unextracted_units(self):
        with self.assertRaisesRegex(ValueError, "set"):
            tv.index_review(self.sample_review(set_id=None))
        with self.assertRaisesRegex(ValueError, "Câu 54"):
            tv.index_review(self.sample_review(unextracted=True))

    def test_resolve_drop_and_add_targets_and_refuse_published_set(self):
        indexed = tv.index_review(self.sample_review())
        raw_uuid = "11111111-2222-3333-4444-555555555555"
        dropped = tv.resolve_drop_targets(indexed, ["p2", raw_uuid])
        self.assertEqual(
            dropped,
            [
                {"wordId": "w-pick-2", "term": "감축"},
                {"wordId": raw_uuid, "term": raw_uuid},
            ],
        )
        with self.assertRaises(ValueError):
            tv.resolve_drop_targets(indexed, ["p99"])

        added = tv.resolve_add_targets(
            indexed,
            ["c1"],
            [{"term": "발 벗고 나서다", "meaning": "xắn tay áo đứng ra", "partOfSpeech": "expression"}],
        )
        self.assertEqual(
            added,
            [
                {"term": "온실가스", "wordId": "w-cand-high", "senseId": "s-4"},
                {"term": "발 벗고 나서다", "meaning": "xắn tay áo đứng ra", "partOfSpeech": "expression"},
            ],
        )
        with self.assertRaises(ValueError):
            tv.resolve_add_targets(indexed, ["c99"], [])

        published = tv.index_review(self.sample_review(set_status="published"))
        with self.assertRaisesRegex(ValueError, "draft"):
            tv.resolve_drop_targets(published, ["p1"])
        with self.assertRaisesRegex(ValueError, "draft"):
            tv.resolve_add_targets(published, ["c1"], [])

    def test_format_bulk_failures_lists_conflict_candidates(self):
        ok_only = [{"status": "linked", "term": "온실가스", "candidates": [], "error": None}]
        self.assertEqual(tv.format_bulk_failures(ok_only), [])

        failures = tv.format_bulk_failures([
            {
                "status": "conflict",
                "term": "배",
                "candidates": [
                    {
                        "id": "w-pear",
                        "term": "배",
                        "homonymNo": 1,
                        "partOfSpeech": "noun",
                        "senses": [{"id": "s-pear", "meaning": "quả lê"}],
                    },
                    {
                        "id": "w-ship",
                        "term": "배",
                        "homonymNo": 2,
                        "partOfSpeech": "noun",
                        "senses": [{"id": "s-ship", "meaning": "con tàu"}],
                    },
                ],
                "error": None,
            },
            {
                "status": "invalid",
                "term": "???",
                "candidates": [],
                "error": "meaning_required",
            },
        ])
        self.assertEqual(len(failures), 2)
        self.assertIn("w-pear", failures[0])
        self.assertIn("s-ship", failures[0])
        self.assertIn("meaning_required", failures[1])


if __name__ == "__main__":
    unittest.main()
