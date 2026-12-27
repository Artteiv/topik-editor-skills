"""`topik push` against an API that remembers what it was sent and can lose
the connection at any call."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))

import push  # noqa: E402
from sample_pack import group, question, write_pack  # noqa: E402

A, B = "a" * 64, "b" * 64


class Lost(Exception):
    """The connection went."""


class FakeApi:
    env = "local"
    quote = staticmethod(str)

    def __init__(self):
        self.calls, self.exams, self.jobs, self.pages, self.patterns = [], {}, [], {A: [], B: []}, {}
        self.uploads, self.marks, self.configured = 0, [], True
        self.lose = None  # (call, "before" | "after"): lost once
        self.refuse = {}  # call: ApiError

    def did(self, call, act=lambda: None):
        if call in self.refuse:
            raise self.refuse.pop(call)
        when = self.lose[1] if self.lose and self.lose[0] == call else None
        if when == "before":
            self.lose = None
            raise Lost(call)
        self.calls.append(call)
        result = act()
        if when == "after":
            self.lose = None
            raise Lost(call)
        return result

    def get(self, path):
        if path.endswith("/pages"):
            return {"configured": self.configured, "pages": self.pages[path.split("/")[-2]]}
        if path.endswith("/patterns"):
            return self.patterns.get(path.split("/")[-2], [])
        if path.endswith("/formats"):
            return [{"kind": k, "version": f"{k}-v1"} for k in ("booklet", "answer_key", "script")]
        if path.endswith("/imports/latest"):
            return self.jobs[-1] if self.jobs else None
        if path.endswith("/audio-analysis"):
            return {"status": "done"}
        if path.endswith("/audio-marks"):
            return {"units": self.marks}
        if "exams?" in path:
            return list(self.exams.values())
        exam = self.exams.get(path.split("/")[-1])
        if not exam:
            raise push.ApiError(404, "exam_not_found")
        return exam

    def send(self, method, path, body):
        name = path.rsplit("/", 1)[-1]
        if path == "/v1/admin/exams":
            def act():
                exam = {**body, "id": f"exam-{len(self.exams) + 1}", "status": "draft",
                        "sections": [{"id": "s1", "skill": "listening"}]}
                self.exams[exam["id"]] = exam
                return exam
            return self.did("exam", act)
        if name == "imports":
            def act():
                self.sent = body["files"]
                self.jobs.append({"id": f"job-{len(self.jobs) + 1}", "status": "succeeded",
                                  "error": None, "openFlags": [{"count": 2}]})
                return self.jobs[-1]
            return self.did("import", act)
        return self.did({"auto": "marks", "audio": "set audio"}.get(name, "heard"))

    def upload(self, path):
        def act():
            self.uploads += 1
            return f"media-{self.uploads}"
        return self.did(f"upload {path.name}", act)

    def put_pages(self, document, numbers, tiff):
        self.did(f"pages {numbers[0]}-{numbers[-1]}",
                 lambda: self.pages[document["sha256"]].extend(numbers))


def picture_group():
    options = question(1, options=[None] * 4, options_layout="images")
    return group("듣기", 1, 3, page=3, questions=[options, question(2), question(3)])


class PushTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.api = Path(folder.name), FakeApi()
        self.build()
        for patch in (mock.patch("push.say"), mock.patch("pack.show")):
            patch.start()
            self.addCleanup(patch.stop)

    def build(self, **sample):
        boxes = [{"page": 3, "target": {"what": "options", "number": 1}, "option": n,
                  "box_2d": [0, 0, 9, 9], "file": f"{n}.png"} for n in (1, 2, 3, 4)]
        mark = lambda n: {"from": n, "to": n, "startMs": n * 1000, "endMs": n * 1000 + 500,
                          "checked": True, "reasons": []}
        self.api.marks = [{**mark(n), "status": "checked"} for n in (1, 2, 3)]
        self.pack = write_pack(self.root / "pack", **{
            "scope": "partial", "groups": [picture_group()], "boxes": boxes,
            "pictures": {f"{n}.png": {"sha256": str(n) * 64, "problems": []} for n in (1, 2, 3, 4)},
            "report": {"verdict": "pass", "problems": [], "marks": [mark(1), mark(2), mark(3)]},
            **sample})

    def push(self, **more):
        return push.push(self.pack, self.api, draw=self.draw, **more)

    @staticmethod
    def draw(pdf, sha, numbers):
        return b"tiff"

    ALL = ["pages 2-4", "upload 1.png", "upload 2.png", "upload 3.png",
           "upload 4.png", "exam", "import", "upload listening.mp3", "set audio", "heard", "marks"]

    def test_sends_everything_in_order(self):
        done = self.push()
        self.assertEqual(self.api.calls, self.ALL)
        self.assertEqual(self.api.exams["exam-1"]["scope"], "partial")
        booklet = self.api.sent[0]
        self.assertEqual(booklet["document"], {"sha256": A, "name": "exam-1.pdf", "pages": 9})
        self.assertEqual([b["media_id"] for b in booklet["result"]["boxes"]],
                         ["media-1", "media-2", "media-3", "media-4"])
        self.assertNotIn("file", booklet["result"]["boxes"][0])
        self.assertEqual([(f["role"], f["formatVersion"]) for f in self.api.sent],
                         [("booklet", "booklet-v1"), ("answer_key", "answer_key-v1"),
                          ("script", "script-v1")])
        self.assertEqual((done["exam"], done["openFlags"]), ("exam-1", 2))
        self.assertEqual(done["marks"], {"total": 3, "to_listen": [], "unlike_ours": []})

    def test_the_same_picture_twice_is_sent_once(self):
        same = {"sha256": "5" * 64, "problems": []}
        self.build(pictures={f"{n}.png": same for n in (1, 2, 3, 4)})
        self.push()
        self.assertEqual(self.api.uploads, 2)  # and the listening file

    def test_a_second_run_sends_nothing(self):
        self.push()
        self.api.calls.clear()
        self.push()
        self.assertEqual(self.api.calls, [])

    def test_goes_on_after_every_possible_loss(self):
        """Whatever call is lost, and whether or not it landed, the second
        run ends with one exam, one import and each picture once."""
        for call in self.ALL:
            for when in ("before", "after"):
                with self.subTest(call=call, when=when):
                    self.setUp()
                    self.api.lose = (call, when)
                    with self.assertRaises(Lost):
                        self.push()
                    self.push()
                    self.assertEqual((len(self.api.exams), len(self.api.jobs)), (1, 1))
                    # An upload whose answer is lost has no known id: sent again.
                    again = when == "after" and call.startswith("upload")
                    self.assertEqual(self.api.uploads, 5 + again)
                    self.assertEqual(self.api.pages[A], [2, 3, 4])

    def test_pages_go_together_as_many_as_fit(self):
        many = mock.patch("push.pages_needed", return_value=list(range(1, 21)))
        with many:
            self.push()
        self.assertEqual(self.api.calls[:2], ["pages 1-15", "pages 16-20"])
        self.setUp()
        self.draw = lambda pdf, sha, numbers: b"." * (len(numbers) * push.MAX_PICTURES // 4)
        with many:
            self.push()
        self.assertEqual(self.api.calls[:3], ["pages 1-3", "pages 4-6", "pages 7-9"])
        self.assertEqual(self.api.pages[A], list(range(1, 21)))

    def test_waits_while_the_text_reader_has_no_room(self):
        read, busy = self.api.put_pages, [push.ApiError(503, "ocr_unavailable")] * 3

        def put_pages(*args):
            if busy:
                raise busy.pop()
            read(*args)

        with mock.patch.object(self.api, "put_pages", put_pages), mock.patch("time.sleep") as sleep:
            self.push()
        self.assertEqual(self.api.calls, self.ALL)
        self.assertEqual(sleep.call_args_list, [mock.call(push.PAGE_WAIT)] * 3)

    def test_a_text_reader_that_stays_away_ends_the_run(self):
        with mock.patch.object(self.api, "put_pages", side_effect=push.ApiError(503, "")) as sent, \
                mock.patch("time.sleep"), self.assertRaisesRegex(push.PushError, "exam-1.pdf for 3 min"):
            self.push()
        self.assertEqual((sent.call_count, self.api.calls), (push.PAGE_TRIES, []))
        # Any other refusal is not a matter of waiting.
        with mock.patch.object(self.api, "put_pages", side_effect=push.ApiError(400, "")) as sent, \
                self.assertRaises(push.ApiError):
            self.push()
        self.assertEqual(sent.call_count, 1)

    def test_a_pack_with_an_error_is_not_sent(self):
        self.build(rows=[])
        with self.assertRaisesRegex(push.PushError, "3 errors in the pack: nothing sent"):
            self.push()
        self.assertEqual(self.api.calls, [])

    def test_stops_when_the_questions_are_on_the_web(self):
        self.api.patterns = {A: [{"examId": "other", "title": "Old", "patternKeys":
                                  ["topik_2.listening.1-3", "topik_2.listening.4-8"]}]}
        with self.assertRaisesRegex(push.PushError, '듣기 1-3 of exam-1.pdf is in "Old"'):
            self.push()
        self.assertEqual(self.api.calls, [])
        self.push(allow_duplicate="the user asked")
        self.assertEqual(self.api.calls, self.ALL)

    def test_another_part_of_the_same_file_is_welcome(self):
        self.api.patterns = {A: [{"examId": "other", "title": "Old", "patternKeys":
                                  ["topik_2.reading.1-3"]}]}
        self.push()

    def test_a_server_that_checks_no_text_gets_no_page(self):
        self.api.configured = False
        self.push()
        self.assertEqual(self.api.calls, self.ALL[1:])

    def test_a_changed_pack_does_not_go_into_the_same_exam(self):
        self.push()
        changed = picture_group()
        changed["questions"][1]["stem"] = "Corrected"
        self.build(groups=[changed])
        with self.assertRaisesRegex(push.PushError, "the pack changed .* delete the draft"):
            self.push()

    def test_a_refused_import_is_sent_again_once_corrected(self):
        self.api.refuse = {"import": push.ApiError(400, "invalid_json")}
        with self.assertRaises(push.ApiError):
            self.push()
        changed = picture_group()
        changed["questions"][1]["stem"] = "Corrected"
        self.build(groups=[changed])
        self.push()
        self.assertEqual((len(self.api.exams), len(self.api.jobs)), (1, 1))

    def test_a_deleted_draft_is_made_again(self):
        self.push()
        del self.api.exams["exam-1"]
        self.api.jobs.clear()
        self.api.calls.clear()
        self.push()
        self.assertEqual(self.api.calls, ["exam", "import", "set audio", "heard", "marks"])

    def test_pictures_gone_from_the_server_are_sent_again(self):
        self.api.refuse = {"import": push.ApiError(400, '{"errors":[{"message":"no such media"}]}')}
        with self.assertRaisesRegex(push.PushError, "again to send them again"):
            self.push()
        self.push()
        self.assertEqual(self.api.uploads, 4 + 4 + 1)

    def test_only_a_draft_takes_content(self):
        self.push()
        self.api.exams["exam-1"]["status"] = "published"
        with self.assertRaisesRegex(push.PushError, "is published"):
            self.push()

    def test_one_pack_goes_to_one_server(self):
        self.push()
        self.api.env = "production"
        with self.assertRaisesRegex(push.PushError, "sent to local, not production"):
            self.push()

    def test_says_which_marks_need_a_person(self):
        self.api.marks[0].update(status="auto", reasons=["script_not_heard"])
        self.api.marks[1]["startMs"] += 3000
        marks = self.push()["marks"]
        self.assertEqual(marks, {"total": 3, "to_listen": ["1"], "unlike_ours": ["2"]})

    def test_many_documents_go_in_several_imports(self):
        documents = [(f"{i:064d}", [group("듣기" if i < 5 else "읽기", *run)], [])
                     for i, run in enumerate([(1, 3), (4, 8), (9, 12), (13, 16), (17, 20), (1, 2),
                                              (3, 4), (5, 8), (9, 12), (13, 15), (16, 18)])]
        self.api.pages = {sha: [] for sha, _, _ in documents}
        self.build(documents=documents, report=None)
        self.push()
        self.assertEqual(self.api.calls.count("import"), 2)
        self.assertEqual([f["role"] for f in self.api.sent], ["booklet", "answer_key", "script"])


if __name__ == "__main__":
    unittest.main()
