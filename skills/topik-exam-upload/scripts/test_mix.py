"""Mixing invented packs: which block comes from where, what stays together,
and a listening file joined from the original recordings."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
try:
    import audio_check
    import audio_place
    import local_env
    import mix
    import pack as packs
except ImportError:  # run with the Python of `topik setup`
    raise unittest.SkipTest("needs the environment of `topik setup`")

from sample_pack import exam_groups, group, write_pack  # noqa: E402
from test_audio_check import RATE, Recording, pair, single  # noqa: E402


class MixTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch("pack.show")
        patch.start()
        self.addCleanup(patch.stop)

    def exam(self, name, change=lambda groups: None, **sample):
        """A pack whose every question says which exam it is from."""
        groups = sample.pop("groups", None) or exam_groups(sample.get("exam_type", "topik_2"))
        change(groups)
        for g in groups:
            for q in g["questions"]:
                q["stem"] = f"{name} asks this in question {q['number']} of {g['area']}"
        (self.root / name).mkdir()
        return write_pack(self.root / name / "pack", title=name,
                          documents=[(name.lower() * 64, groups, sample.pop("boxes", []))], **sample)

    def mix(self, *folders, **more):
        return mix.mix(list(folders), self.root / "out", "Mixed", **more)

    def origins(self, k):
        """{(area, number): name of the exam it came from} of new exam k."""
        found = {}
        for _, g, q in packs.Pack(self.root / f"out/mix-{k}/.upload/pack").questions():
            self.assertNotIn((g["area"], q["number"]), found)
            found[g["area"], q["number"]] = q["stem"].split()[0]
        return found

    def test_every_question_once_and_at_its_number(self):
        result = self.mix(self.exam("A"), self.exam("B"), self.exam("C"))
        exams = [self.origins(k) for k in (1, 2, 3)]
        for where in exams[0]:
            self.assertEqual({e[where] for e in exams}, {"A", "B", "C"})
        # Exam k takes block b from pack (k + b) mod 3.
        self.assertEqual([exams[0]["듣기", n] for n in (1, 3, 4, 9, 13)], ["A", "A", "B", "C", "A"])
        self.assertEqual([exams[1]["듣기", n] for n in (1, 3, 4, 9, 13)], ["B", "B", "C", "A", "B"])
        self.assertEqual([e["errors"] for e in result["exams"]], [0, 0, 0])
        self.assertEqual(result["exams"][0]["blocks"][1],
                         {"skill": "listening", "from": 4, "to": 8, "source": "B"})
        self.assertEqual(json.loads((self.root / "out/mix.json").read_text()), result)

    def test_answers_and_scripts_go_with_their_questions(self):
        def rows(name, option):
            path = self.exam(name) / "answer_key.json"
            key = json.loads(path.read_text())
            for r in key["answers"]:
                r["option"] = option
            path.write_text(json.dumps(key))
            return path.parent
        self.mix(rows("A", 1), rows("B", 2))
        mixed, origins = packs.Pack(self.root / "out/mix-1/.upload/pack"), self.origins(1)
        answers = mixed.files["answer_key"]["answers"]
        self.assertEqual(len(answers), 104)
        for r in answers:
            self.assertEqual(r["option"], {"A": 1, "B": 2}[origins[r["area"], r["number"]]])
        self.assertEqual([g["from"] for g in mixed.files["script"]["groups"]][:4], [1, 4, 9, 13])

    def test_types_printed_as_one_group_stay_together_in_every_pack(self):
        def joined(groups):
            first = next(g for g in groups if (g["area"], g["from"]) == ("쓰기", 51))
            second = next(g for g in groups if (g["area"], g["from"]) == ("쓰기", 52))
            first.update(to=52, questions=first["questions"] + second["questions"])
            groups.remove(second)
        self.mix(self.exam("A", joined), self.exam("B"))
        for k in (1, 2):
            origins = self.origins(k)
            self.assertEqual(origins["쓰기", 51], origins["쓰기", 52])
            self.assertNotEqual(origins["쓰기", 52], origins["쓰기", 53])

    def test_pictures_go_with_their_questions_and_are_not_sent_again(self):
        def chart(groups):
            groups[0]["questions"][2]["material_kind"] = "chart"
        box = {"page": 1, "target": {"what": "material", "number": 3}, "option": None,
               "box_2d": [0, 0, 9, 9], "file": "p.png"}
        a = self.exam("A", chart, boxes=[box], pictures={"p.png": {"sha256": "9" * 64, "problems": []}})
        (a / "pictures").mkdir()
        (a / "pictures/p.png").write_bytes(b"png")
        packs.write(a.parent / "media.json", {"9" * 64: "media-7", "8" * 64: "media-8"})
        self.mix(a, self.exam("B"))
        first, second = (self.root / f"out/mix-{k}/.upload" for k in (1, 2))
        self.assertEqual((first / "pack/pictures/p.png").read_bytes(), b"png")
        self.assertEqual(packs.read(first / "media.json"), {"9" * 64: "media-7"})
        self.assertEqual(list((second / "pack/pictures").iterdir()), [])

    def test_points_that_no_longer_add_up_become_the_usual_ones(self):
        path = self.exam("A") / "answer_key.json"
        key = json.loads(path.read_text())
        reading = {r["number"]: r for r in key["answers"] if r["area"] == "읽기"}
        reading[1]["points"], reading[3]["points"] = 3, 1  # 100 in A, not in a mix
        path.write_text(json.dumps(key))
        result = self.mix(path.parent, self.exam("B"))
        self.assertEqual([e["usual_points"] for e in result["exams"]], [["읽기"], ["읽기"]])
        self.assertEqual([e["errors"] for e in result["exams"]], [0, 0])

    def test_what_cannot_be_mixed(self):
        a = self.exam("A")
        for other, why in ((self.exam("B", exam_type="topik_1"), "is topik_1"),
                           (self.exam("C", scope="partial", groups=[group("듣기", 1, 3)]),
                            "do not have the same question numbers"),
                           (self.exam("D", lambda g: g.pop()), "has 1 errors"),
                           (a, "read from the same PDF")):
            with self.assertRaisesRegex(packs.PackError, why):
                self.mix(a, other)
        with self.assertRaisesRegex(packs.PackError, "at least two"):
            self.mix(a)

    def test_the_same_question_in_two_exams_is_told(self):
        a, b = self.exam("A"), self.exam("B")
        booklets = [json.loads((f / "booklet-1.json").read_text()) for f in (a, b)]
        booklets[1]["groups"][0]["questions"][1] = booklets[0]["groups"][0]["questions"][1]
        (b / "booklet-1.json").write_text(json.dumps(booklets[1]))
        self.assertEqual(self.mix(a, b)["same_questions"],
                         ["B 듣기 2 is the same question as A 듣기 2"])

    def test_cuts_at_the_last_answering_pause_of_a_border(self):
        """Pauses as round 35 has them (ms after the last word before the
        border): 12 s after one question, 20 and 25 s after a pair, and short
        ones inside the instruction that follows."""
        single_border = [(-300, 12100), (12900, 14000), (19400, 20500), (22300, 24800)]
        pair_border = [(-300, 2000), (3100, 23200), (24300, 49700), (50500, 51700)]
        ends = {3: 100_000, 22: 300_000}
        silences = [[ends[3] + a, ends[3] + b] for a, b in single_border]
        silences += [[ends[22] + a, ends[22] + b] for a, b in pair_border]
        mark = lambda a, b, start, end: {"from": a, "to": b, "startMs": start, "endMs": end}
        marks = [mark(1, 3, 5000, ends[3]), mark(21, 22, ends[3] + 24500, ends[22]),
                 mark(23, 24, ends[22] + 49700, 400_000)]
        folder = self.root / "audio"
        folder.mkdir()
        packs.write(folder / "heard.json", {"silences": silences})
        packs.write(folder / "report.json", {"marks": marks, "durationMs": 430_000})
        source = mock.Mock(audio=folder, title="A")
        blocks = [("listening", *run) for run in self.RUNS]
        self.assertEqual(mix.cuts(source, blocks),
                         [(0, 105_900), (105_900, 337_000), (337_000, 430_000)])
        # Nothing longer than a breath: not a place to cut.
        packs.write(folder / "heard.json", {"silences": silences[1:]})
        with self.assertRaisesRegex(packs.PackError, "between questions 3 and 21"):
            mix.cuts(source, blocks)

    RUNS = [(1, 3), (21, 22), (23, 24)]

    def spoken_exam(self, name, extra):
        """A pack of 듣기 1-3 and 21-24 with a listening file that passed; the
        lengths differ by `extra`, so a wrong cut shows."""
        says = lambda n: f"{name} 시험의 대화 {n} 천천히 읽습니다" + " 더 말합니다" * extra
        parts = [2.0]
        for n in (1, 2, 3):
            parts += single(n, says(n))
        for n in (21, 23):
            opening, *rest = pair(n)
            rest[1] = (says(n), 5.0 + 2 * extra)
            parts += [opening, *rest]
        tape = Recording(*parts)
        original = self.root / f"{name}.flac"
        subprocess.run([local_env.ffmpeg(), "-loglevel", "error", "-f", "s16le", "-ar", str(RATE),
                        "-ac", "1", "-i", "pipe:0", str(original)], input=tape.samples.tobytes(),
                       check=True)
        script = {"groups": [
            {"area": "듣기", "from": a, "to": b, "audio": [
                {"questions": [n] if a < 21 else [a, b], "lines": [{"speaker": None, "text": says(n)}]}
                for n in (range(a, b + 1) if a < 21 else [a])]} for a, b in self.RUNS]}
        folder = self.exam(name, scope="partial", groups=[group("듣기", a, b) for a, b in self.RUNS])
        pack = packs.Pack(folder)
        wanted = packs.listening_units("topik_2", [1, 2, 3, 21, 22, 23, 24],
                                       packs.transcripts({"script": script}))
        report = audio_check.check_audio(original, "topik_2", wanted, folder.parent / "audio",
                                         listen=tape.ear)
        self.assertEqual(report["verdict"], "pass", report["marks"])
        documents = [{k: v for k, v in d.items() if k != "booklet"} for d in pack.documents]
        packs.save(folder, {"title": name, "type": "topik_2", "scope": "partial"}, documents,
                   pack.booklets, {**pack.files, "script": script}, {}, folder.parent / "audio")
        return folder, tape

    def test_the_recording_of_a_pack_cut_from_a_whole_part(self):
        tape = Recording(2.0, *single(1), *single(2))
        original = self.root / "whole.flac"
        audio_check.save_lossless(tape.samples, original)
        folder = self.root / "audio"
        folder.mkdir()
        packs.write(folder / "report.json", {
            "source": str(original), "sourceId": audio_check.digest([original]), "gainDb": 0.0,
            "spans": [[1000, 3000], [5000, 6000]]})
        self.assertEqual(len(mix.recording(mock.Mock(audio=folder, title="A"))), 3 * RATE)

    def test_listening_files(self):
        folders, tapes = zip(self.spoken_exam("A", 0), self.spoken_exam("B", 1))
        spans = [mix.cuts(packs.Pack(f), [("listening", *run) for run in self.RUNS]) for f in folders]
        for own in spans:
            self.assertEqual([high for _, high in own[:-1]], [low for low, _ in own[1:]])

        # What an ear hears in each joined file: the sounds of the blocks, moved.
        joined = []
        for k in (0, 1):
            tape, at = Recording(1.0), 0
            for i in range(3):
                low, high = spans[(k + i) % 2][i]
                tape.said += [(text, x + (at - low) / 1000, y + (at - low) / 1000)
                              for text, x, y in tapes[(k + i) % 2].said if low <= x * 1000 < high]
                at += high - low
            joined.append((tape, at))
        ears = iter(tape.ear for tape, _ in joined)
        check = audio_check.check_audio
        with mock.patch("audio_check.check_audio",
                        lambda *args, listen: check(*args, listen=next(ears))):
            result = self.mix(*folders)

        self.assertEqual([(e["audio"], e["errors"]) for e in result["exams"]], [("pass", 0)] * 2)
        for k, (_, length) in enumerate(joined, 1):
            report = packs.read(self.root / f"out/mix-{k}/.upload/pack/audio/report.json")
            self.assertAlmostEqual(report["durationMs"], length, delta=60)
            # Every mark is where a sound really starts in the joined file; a
            # pair is marked at the end of the pause, a question just before.
            silences = packs.read(self.root / f"out/mix-{k}/.upload/pack/audio/heard.json")["silences"]
            for m in report["marks"]:
                sound = m["startMs"] + (audio_place.LEAD if m["from"] == m["to"] else 0)
                self.assertLess(min(abs(sound - b) for _, b in silences), 60)
        self.assertFalse((self.root / "out/mix-1/.upload/joined.flac").exists())


if __name__ == "__main__":
    unittest.main()
