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


if __name__ == "__main__":
    unittest.main()
