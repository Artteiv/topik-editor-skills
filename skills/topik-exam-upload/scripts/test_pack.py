"""What pack-check says of a pack that is not whole."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pack  # noqa: E402
from sample_pack import answer_rows, exam_groups, group, question, script, write_pack  # noqa: E402


class PackCheckTests(unittest.TestCase):
    def check(self, **sample):
        with tempfile.TemporaryDirectory() as folder:
            return pack.check(pack.Pack(write_pack(Path(folder) / "pack", **sample)))

    def lines(self, **sample):
        return [f"{p['level']}: {p['where']}: {p['message']}" for p in self.check(**sample)
                if p["where"] != "audio"]

    def test_a_whole_exam_has_nothing_wrong(self):
        for exam_type in ("topik_1", "topik_2"):
            self.assertEqual(self.lines(exam_type=exam_type), [])

    def test_missing_and_doubled_questions(self):
        groups = exam_groups()
        reading = [g for g in groups if g["area"] == "읽기"]
        groups.remove(reading[2])  # 5-8
        groups.append(group("읽기", 9, 12))
        lines = self.lines(groups=groups)
        self.assertIn("error: 읽기 5-8: missing", lines)
        self.assertIn("error: 읽기 9-12: read twice", lines)

    def test_a_group_without_one_of_its_questions(self):
        groups = exam_groups()
        groups[0]["questions"].pop(1)
        self.assertIn("error: 듣기 [1~3]: holds questions 1, 3", self.lines(groups=groups))

    def test_a_number_the_exam_type_has_not(self):
        self.assertIn("error: 읽기 51-52: not a number of topik_2",
                      self.lines(groups=[*exam_groups(), group("읽기", 51, 52)]))
        self.assertIn("error: 쓰기 [51~51]: topik_1 has no such part",
                      self.lines(exam_type="topik_1",
                                 groups=[*exam_groups("topik_1"), group("쓰기", 51, 51)]))

    def test_a_choice_question_needs_an_answer(self):
        groups = exam_groups()
        rows = [r for r in answer_rows(groups) if (r["area"], r["number"]) != ("듣기", 7)]
        self.assertEqual(self.lines(groups=groups, rows=rows), ["error: 듣기 7: no answer"])

    def test_writing_without_its_answer_is_a_warning(self):
        groups = exam_groups()
        rows = answer_rows(groups)
        for r in rows:
            if r["number"] in (51, 54):
                r.update(blanks=[], model_answer=None)
        self.assertEqual([line[:18] for line in self.lines(groups=groups, rows=rows)],
                         ["warning: 쓰기 51: no", "warning: 쓰기 54: no"])

    def test_points_must_add_up_to_100(self):
        groups = exam_groups()
        rows = answer_rows(groups)
        next(r for r in rows if r["area"] == "읽기" and r["number"] == 9)["points"] = 3
        self.assertEqual(self.lines(groups=groups, rows=rows),
                         ["error: 읽기: points add up to 101, not 100; unlike the usual ones: 9"])

    def test_options(self):
        groups = exam_groups()
        groups[0]["questions"][0]["options"] = ["a", "b", "c"]
        groups[0]["questions"][1]["options"] = ["a", "b", None, "d"]
        self.assertEqual(self.lines(groups=groups),
                         ["error: 듣기 1: 3 options, not 4", "error: 듣기 2: an option is empty"])

    def test_pictures(self):
        groups = exam_groups()
        groups[0]["questions"][0].update(options=[None] * 4, options_layout="images")
        groups[0]["questions"][2]["material_kind"] = "chart"
        box = lambda target, option, file="ok.png": {
            "page": 1, "target": target, "option": option, "box_2d": [0, 0, 9, 9], "file": file}
        options = [box({"what": "options", "number": 1}, n) for n in (1, 2, 3)]
        pictures = {"ok.png": {"problems": []}, "bad.png": {"problems": ["blank"]},
                    "edge.png": {"problems": ["ink_at_edge"]}}
        lines = self.lines(groups=groups, boxes=options, pictures=pictures)
        self.assertEqual(lines, ["error: 듣기 1: pictures [1, 2, 3], expected [1, 2, 3, 4]",
                                 "error: 듣기 3: no picture"])
        chart = {"what": "material", "number": 3}
        options.append(box({"what": "options", "number": 1}, 4, "bad.png"))
        lines = self.lines(groups=groups, boxes=[*options, box(chart, None, "edge.png")],
                           pictures=pictures)
        self.assertEqual([line.split(":")[:3] for line in lines],
                         [["error", " 듣기 1 option 4", " picture blank"],
                          ["warning", " 듣기 3", " picture ink_at_edge"]])
        lines = self.lines(groups=exam_groups(), pictures=pictures, boxes=[box(chart, None)])
        self.assertIn("needs no picture", lines[0])

    def test_a_picture_is_told_apart_by_its_page(self):
        # 듣기 1 and 읽기 1 are both question 1.
        groups = exam_groups()
        reading = next(g for g in groups if g["area"] == "읽기")
        reading.update(header_page=5, last_page=5, material_kind="poster", to=1,
                       questions=[question(1)])
        boxes = [{"page": 5, "target": {"what": "material", "number": 1}, "option": None,
                  "box_2d": [0, 0, 9, 9], "file": "ok.png"}]
        lines = self.lines(groups=groups, boxes=boxes, pictures={"ok.png": {"problems": []}})
        self.assertEqual(lines, ["error: 읽기 2: missing"])

    def test_a_practice_set_needs_whole_question_types(self):
        self.assertEqual(self.lines(scope="partial", groups=[group("듣기", 1, 3)]), [])
        self.assertEqual(self.lines(scope="partial", groups=[group("듣기", 1, 2)]),
                         ["error: 듣기 3: missing"])
        self.assertEqual(self.lines(scope="partial", groups=[]), ["error: exam: no question"])

    def test_a_practice_set_takes_only_its_own_answers(self):
        whole, own = exam_groups(), [group("듣기", 1, 3)]
        solution = {"pages": [1], "table": [{"area": "읽기", "number": 1, "option": 2}],
                    "groups": [{"area": "듣기", "from": 21, "to": 22, "transcript": []}],
                    "questions": [{"area": "듣기", "number": n, "option": 1} for n in (3, 4)]}
        files = {"answer_key": {"answers": answer_rows(whole)}, "script": script(whole),
                 "solution": solution}
        asked = {("듣기", n) for n in (1, 2, 3)}
        kept = pack.only(files, asked)
        self.assertEqual([r["number"] for r in kept["answer_key"]["answers"]], [1, 2, 3])
        self.assertEqual([(g["from"], g["to"]) for g in kept["script"]["groups"]], [(1, 3)])
        self.assertEqual((kept["solution"]["pages"], kept["solution"]["table"],
                          kept["solution"]["groups"]), ([1], [], []))
        self.assertEqual([q["number"] for q in kept["solution"]["questions"]], [3])
        self.assertEqual(pack.strangers(kept, asked), [])
        self.assertEqual(pack.strangers(files, asked),
                         [("answer_key", "듣기 4-50"), ("answer_key", "쓰기 51-54"),
                          ("answer_key", "읽기 1-50"), ("solution", "듣기 4"), ("solution", "읽기 1"),
                          ("script", "듣기 4-50")])
        # A pack changed by hand is not sent with them.
        self.assertIn("error: 듣기 4-50: in answer_key, not in the exam: the server would make "
                      "empty questions",
                      self.lines(groups=own, rows=answer_rows(whole), scope="partial"))

    def test_listening_file(self):
        only = [group("듣기", 1, 3)]
        mark = lambda n, *reasons: {"from": n, "to": n, "checked": not reasons,
                                    "reasons": list(reasons)}
        report = {"verdict": "pass", "problems": [], "marks": [mark(1), mark(2), mark(3)]}
        found = lambda **change: [
            (p["level"], p["where"], p["message"])
            for p in self.check(scope="partial", groups=only, report={**report, **change})]
        self.assertEqual(found(), [])
        self.assertEqual(found(verdict="stop", problems=["question 2 not heard"]),
                         [("error", "audio", "question 2 not heard")])
        self.assertEqual(found(verdict="listen", marks=[mark(1), mark(2, "script_not_heard"), mark(3)]),
                         [("warning", "audio 2", "listen to this mark: script_not_heard")])
        self.assertIn("checked for questions 1-2", found(marks=[mark(1), mark(2)])[0][2])


class UnitTests(unittest.TestCase):
    def units(self, exam_type, wanted, scripts=None):
        return [(u["from"], u["to"]) for u in pack.listening_units(exam_type, wanted, scripts or {})]

    def test_topik_2_reads_pairs_from_21_on(self):
        self.assertEqual(self.units("topik_2", [19, 20, 21, 22, 23, 24]),
                         [(19, 19), (20, 20), (21, 22), (23, 24)])

    def test_topik_1_pairs_questions_of_one_script(self):
        self.assertEqual(self.units("topik_1", [23, 24, 25, 26], {(24, 24): "a", (25, 26): "b"}),
                         [(23, 23), (24, 24), (25, 26)])

    def test_the_script_of_a_unit(self):
        files = {"solution": {"groups": [{"area": "듣기", "from": 21, "to": 22, "transcript": [
                     {"speaker": "남자", "text": "a"}, {"speaker": None, "text": "b"}]}]},
                 "script": {"groups": [{"area": "듣기", "from": 1, "to": 2, "audio": [
                     {"questions": [1], "lines": [{"speaker": None, "text": "one"}]},
                     {"questions": [2], "lines": [{"speaker": None, "text": "two"}]}]}]}}
        units = pack.listening_units("topik_2", [1, 2, 21, 22], pack.transcripts(files))
        self.assertEqual([u["transcript"] for u in units], ["one", "two", "남자: a\nb"])


class JoinTests(unittest.TestCase):
    def test_booklets_of_one_pdf(self):
        a, b = {"groups": [group("읽기", 1, 2)]}, {"groups": [group("읽기", 3, 4)], "boxes": [1]}
        joined = pack.join_booklets([("a", a), ("b", b)])
        self.assertEqual([g["from"] for g in joined["groups"]], [1, 3])
        self.assertEqual(joined["boxes"], [1])
        with self.assertRaisesRegex(pack.PackError, r"읽기 \[1~2\] is in a and in c"):
            pack.join_booklets([("a", a), ("c", a)])

    def test_files_of_one_role(self):
        joined = pack.join_role("answer_key", [{"exam": {"round": 1}, "answers": [1]},
                                               {"answers": [2]}])
        self.assertEqual(joined, {"exam": {"round": 1}, "answers": [1, 2]})

    def test_builds_again_where_a_build_broke_off(self):
        with tempfile.TemporaryDirectory() as folder:
            target = pack.fresh(Path(folder) / "pack")
            (target / "pictures" / "half.png").write_bytes(b"cut before the error")
            pack.fresh(target)
            self.assertEqual(list((target / "pictures").iterdir()), [])

    def test_never_replaces_a_folder_that_is_not_a_pack(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "notes.txt").write_text("mine")
            with self.assertRaisesRegex(pack.PackError, "not a pack"):
                pack.fresh(Path(folder))
            self.assertTrue((Path(folder) / "notes.txt").exists())


if __name__ == "__main__":
    unittest.main()
