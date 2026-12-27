"""The listening check on an invented recording: tones for speech, and an ear
that knows what each tone says."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
try:
    import numpy as np

    import audio_check
    import audio_place
    import local_env
    from pack import PackError
except ImportError:  # run with the Python of `topik setup`
    raise unittest.SkipTest("needs the environment of `topik setup`")

RATE = audio_check.MP3_RATE
PAUSE = 6.0


class Recording:
    """Sounds one after another: (text, seconds) is said, a number is quiet."""

    def __init__(self, *parts, volume=0.2):
        self.said, chunks, at = [], [], 0.0
        for part in parts:
            text, seconds = part if isinstance(part, tuple) else (None, part)
            t = np.arange(int(seconds * RATE)) / RATE
            chunks.append(np.sin(2 * np.pi * 440 * t) * volume if text else t * 0)
            if text:
                self.said.append((text, at, at + seconds))
            at += seconds
        self.samples = np.rint(np.concatenate(chunks) * 32767).astype(np.int16)
        self.deaf_to, self.heard_ranges = [], []

    def ear(self, samples, offset):
        """Hears each sound that is whole in the samples; those of `deaf_to`
        only when they are heard alone."""
        end = offset + len(samples) / audio_check.HEAR_RATE
        self.heard_ranges.append((offset, end))
        inside = [x for x in self.said if offset <= x[1] and x[2] <= end + 0.1]
        inside = [x for x in inside if x[0] not in self.deaf_to or len(inside) == 1]
        words, segments = [], []
        for text, a, b in inside:
            each = (b - a) / len(text.split())
            words += [{"word": w, "start": a + i * each, "end": a + (i + 1) * each}
                      for i, w in enumerate(text.split())]
            segments.append({"start": a, "end": b, "text": text, "avgLogprob": -0.1})
        return {"words": words, "segments": segments}


def single(number, text=None):
    """A question as read in the exam: its number, the dialogue, the pause."""
    return [(f"{number}번", 0.8), 1.2, (text or f"대화 내용입니다 {number}", 3.0), PAUSE]


def pair(first):
    """Two questions on one text: the numbers are read after it."""
    return [("다음을 듣고 물음에 답하십시오", 2.0), 1.2, (f"긴 이야기 {first}", 5.0), 2.0,
            (f"{first}번", 0.8), PAUSE, (f"{first + 1}번", 0.8), PAUSE]


def units(*runs, script=None):
    return [{"from": a, "to": b, "transcript": script and script(a)} for a, b in runs]


class AudioCheckTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def wav(self, samples, name="exam.wav"):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        subprocess.run([local_env.ffmpeg(), "-loglevel", "error", "-y", "-f", "s16le", "-ar", str(RATE),
                        "-ac", "1", "-i", "pipe:0", str(path)], input=samples.tobytes(), check=True)
        return path

    def check(self, recording, runs, script=None, **more):
        return audio_check.check_audio(self.wav(recording.samples), more.pop("kind", "topik_2"),
                                       units(*runs, script=script), self.root / "work",
                                       listen=recording.ear, **more)

    def test_every_question_found(self):
        recording = Recording(2.0, *single(1), *single(2), *single(3))
        report = self.check(recording, [(1, 1), (2, 2), (3, 3)], lambda n: f"대화 내용입니다 {n}")
        self.assertEqual((report["verdict"], report["problems"]), ("pass", []))
        starts = [m["startMs"] for m in report["marks"]]
        for start, at in zip(starts, (2.0, 13.0, 24.0)):
            self.assertAlmostEqual(start, at * 1000 - audio_place.LEAD, delta=60)

    def test_a_part_of_an_exam_starts_where_it_starts(self):
        recording = Recording(2.0, *pair(21), *pair(23))
        report = self.check(recording, [(21, 22), (23, 24)])
        self.assertEqual((report["verdict"], report["questions"]), ("pass", "21-24"))

    def whole(self):
        """A listening part: singles 1-20, then pairs."""
        parts = [("한국어능력시험 듣기", 2.0), 1.2]
        for n in range(1, 21):
            parts += single(n)
        for n in range(21, 31, 2):
            parts += pair(n)
        return Recording(*parts)

    def check_part(self, recording, runs):
        """The ear follows the file: once it was cut, sounds are where the cut
        put them."""
        cut_tape = Recording(1.0)
        now = [recording]

        def take(samples, spans, cut=audio_check.take):
            at, cut_tape.said = 0, []
            for low, high in spans:
                cut_tape.said += [(text, a + (at - low) / 1000, b + (at - low) / 1000)
                                  for text, a, b in recording.said if low <= a * 1000 < high]
                at += high - low
            now[0] = cut_tape
            return cut(samples, spans)

        with mock.patch("audio_check.take", take):
            return audio_check.check_audio(
                self.wav(recording.samples), "topik_2", units(*runs),
                self.root / "work", listen=lambda samples, offset: now[0].ear(samples, offset))

    def test_only_the_wanted_questions_are_kept_of_a_whole_part(self):
        recording = self.whole()
        report = self.check_part(recording, [(21, 22)])
        self.assertEqual((report["verdict"], report["problems"]), ("pass", []))
        at = next(start for text, start, _ in recording.said if text == "긴 이야기 21") - 3.2
        [[low, high]] = report["spans"]
        # From a second before its instruction to the end of the pause after "22번".
        self.assertAlmostEqual(low, (at - 1) * 1000, delta=60)
        self.assertAlmostEqual(high - low, (1 + 3.2 + 5 + 2 + 0.8 + PAUSE + 0.8 + PAUSE) * 1000, delta=120)
        self.assertAlmostEqual(report["durationMs"], high - low, delta=60)
        self.assertAlmostEqual(report["marks"][0]["startMs"], 1000 - audio_place.LEAD, delta=400)
        self.assertLess(report["size"], 400_000)

    def test_two_types_far_apart_are_joined(self):
        report = self.check_part(self.whole(), [(1, 1), (2, 2), (3, 3), (25, 26)])
        self.assertEqual((report["verdict"], len(report["spans"])), ("pass", 2))
        self.assertEqual(report["spans"][0][0], 0)

    def test_a_wanted_question_that_the_whole_part_lacks(self):
        report = self.check(self.whole(), [(35, 36)])
        self.assertEqual((report["verdict"], report["problems"]),
                         ("stop", ["question 35-36: not in the file"]))

    def test_a_clip_is_kept_as_it_is(self):
        """"3번 출구" in a dialogue is no question 3."""
        recording = Recording(2.0, ("다음을 듣고 물음에 답하십시오", 2.0), 1.2, ("3번 출구로 나오세요", 3.0),
                              2.0, ("21번", 0.8), PAUSE, ("22번", 0.8), PAUSE)
        report = self.check(recording, [(21, 22)])
        self.assertEqual((report["spans"], report["marks"][0]["startMs"] < 2100), (None, True))

    def test_the_same_whole_part_is_not_heard_twice(self):
        recording = self.whole()
        self.check_part(recording, [(21, 22)])
        heard = len(recording.heard_ranges)
        self.check_part(recording, [(21, 22)])
        self.assertEqual(len(recording.heard_ranges), heard)

    def test_the_answering_pauses_of_a_short_file(self):
        """Three questions: every other silence is a breath, one of them right
        after the number. The same numbers as the server's own test."""
        said = "안녕하세요 오늘 회의는 세 시에 시작합니다"
        silences = [[1000 + i * 3000, 2800 + i * 3000] for i in range(18)]
        segments, wanted = [], []
        for n in (1, 2, 3):
            at = 40_000 + n * 20_000
            for text, start, end in ((f"{n}번", at, at + 700), (said, at + 3100, at + 6000)):
                parts = text.split(" ")
                step = (end - start) / len(parts)
                segments.append({"startMs": start, "endMs": end, "text": text, "avgLogprob": -0.2,
                                 "words": [{"word": f" {w}", "startMs": round(start + k * step),
                                            "endMs": round(start + (k + 1) * step)}
                                           for k, w in enumerate(parts)]})
            silences += [[at + 700, at + 3100], [at + 6000, at + 20_000]]
            wanted.append({"from": n, "to": n, "transcript": said})
        self.assertEqual(
            [(m["startMs"], m["endMs"], m["checked"])
             for m in audio_place.place(segments, silences, wanted)],
            [(39_700 + n * 20_000, 46_300 + n * 20_000, True) for n in (1, 2, 3)])

    def test_a_word_heard_wholly_inside_a_silence_is_after_it(self):
        # Two measurings of one file differ by a few ms.
        for silence_end in (4597, 4600, 4604):
            [segment] = audio_place.to_segments(
                [{"word": "47번", "start": 3.2, "end": 4.6}],
                [{"start": 3.2, "end": 4.6, "text": "47번", "avgLogprob": -0.9}],
                [[1000, silence_end]])
            self.assertEqual((segment["startMs"], segment["endMs"]), (min(silence_end, 4600), 4600))

    def test_a_question_that_is_not_there(self):
        recording = Recording(2.0, *single(1), *single(3))
        report = self.check(recording, [(1, 1), (2, 2), (3, 3)])
        self.assertEqual((report["verdict"], report["problems"]),
                         ("stop", ["question 2: not in the file"]))

    def test_questions_in_another_order(self):
        recording = Recording(2.0, *single(1), *single(3), *single(2))
        report = self.check(recording, [(1, 1), (2, 2), (3, 3)])
        self.assertEqual(report["verdict"], "stop")
        self.assertRegex(report["problems"][0], r"question 3: read at 0:1[23], out of order")

    def test_a_number_missed_in_the_long_file_is_heard_alone(self):
        recording = Recording(2.0, *single(1), *single(2), *single(3))
        recording.deaf_to = ["2번"]
        report = self.check(recording, [(1, 1), (2, 2), (3, 3)])
        self.assertEqual(report["verdict"], "pass")
        # Only around the doubtful question, not the whole file again.
        self.assertTrue(all(low > 5 for low, _ in recording.heard_ranges[1:]))

    def test_other_words_than_the_script_are_for_a_person(self):
        recording = Recording(2.0, *single(1), *single(2, "전혀 다른 말을 합니다"), *single(3))
        report = self.check(recording, [(1, 1), (2, 2), (3, 3)], lambda n: f"대화 내용입니다 {n}")
        self.assertEqual(report["verdict"], "listen")
        self.assertEqual([m["reasons"] for m in report["marks"]], [[], ["script_not_heard"], []])

    def test_a_whole_part_that_is_too_short(self):
        questions = [s for n in range(1, 21) for s in single(n)]
        questions += [s for n in range(21, 51, 2) for s in pair(n)]
        runs = [(n, n) for n in range(1, 21)] + [(n, n + 1) for n in range(21, 51, 2)]
        report = self.check(Recording(2.0, *questions), runs)
        self.assertEqual(report["verdict"], "stop")
        self.assertRegex(report["problems"][0], "long, a topik_2 listening part is 50 to 75 minutes")
        report = self.check(Recording(2.0, *questions), runs, allow_length="a short book exam")
        self.assertEqual((report["verdict"], report["allowLength"]), ("pass", "a short book exam"))

    def test_a_file_cut_while_downloading(self):
        recording = Recording(2.0, *[s for n in range(1, 10) for s in single(n)])
        whole = self.root / "whole.mp3"
        # A header that states the length, as exam files have.
        subprocess.run([local_env.ffmpeg(), "-loglevel", "error", "-i", str(self.wav(recording.samples)),
                        "-b:a", "64k", str(whole)], check=True)
        cut = self.root / "cut.mp3"
        cut.write_bytes(whole.read_bytes()[:whole.stat().st_size // 2])
        with self.assertRaisesRegex(PackError, "cut.mp3 is (cut off|damaged)"):
            audio_check.decode(cut, RATE)

    def test_a_silent_file(self):
        with self.assertRaisesRegex(PackError, "no sound"):
            self.check(Recording(30.0), [(1, 1)])

    def test_the_file_as_the_server_stores_it(self):
        recording = Recording(2.0, *single(1), volume=0.02)
        report = self.check(recording, [(1, 1)])
        mp3 = Path(report["file"])
        said = subprocess.run([local_env.ffmpeg(), "-i", str(mp3)], capture_output=True).stderr.decode()
        self.assertIn("44100 Hz, mono", said)
        self.assertIn("64 kb/s", said)
        # The server cuts by frame: it wants the first one near the start.
        self.assertLess(mp3.read_bytes().find(b"\xff\xfb"), 256)
        level, peak = audio_check.loudness(audio_check.decode(mp3, RATE), RATE)
        self.assertAlmostEqual(level, audio_check.TARGET_LUFS, delta=1)

    def test_one_gain_and_no_peak_over_the_limit(self):
        quiet = Recording(2.0, *single(1), volume=0.01).samples
        quiet[RATE] = 30000  # one click
        levelled, gain = audio_check.level(quiet, RATE)
        self.assertLessEqual(audio_check.loudness(levelled, RATE)[1], audio_check.PEAK_DBFS + 0.1)
        speech = slice(int(2.1 * RATE), int(2.7 * RATE))
        self.assertAlmostEqual(np.abs(levelled[speech]).max() / np.abs(quiet[speech]).max(),
                               10 ** (gain / 20), delta=0.02)

    def test_tracks_are_joined_in_the_order_of_their_numbers(self):
        recording = Recording(2.0, *single(1), *single(2), *single(10))
        edges = [0, 13 * RATE, 24 * RATE, len(recording.samples)]
        for name, a, b in zip(("Track 1", "Track 2", "Track 10"), edges, edges[1:]):
            self.wav(recording.samples[a:b], f"tracks/{name}.wav")
        report = audio_check.check_audio(self.root / "tracks", "topik_2",
                                         units((1, 1), (2, 2), (10, 10)), self.root / "work",
                                         listen=recording.ear)
        self.assertEqual(report["verdict"], "pass")
        kept = json.loads((self.root / "work" / "heard.json").read_text())
        self.assertEqual([t["file"] for t in kept["tracks"]],
                         ["Track 1.wav", "Track 2.wav", "Track 10.wav"])

    def test_the_same_file_is_not_heard_twice(self):
        recording = Recording(2.0, *single(1))
        self.check(recording, [(1, 1)])
        recording.heard_ranges.clear()
        self.assertEqual(self.check(recording, [(1, 1)])["verdict"], "pass")
        self.assertEqual(recording.heard_ranges, [])


if __name__ == "__main__":
    unittest.main()
