"""Where each listening unit starts and ends in the file, from what Whisper
heard. The same rules as the server (topik-api: stt-segments.ts and
audio-mark-placement.ts), so a file that passes here gets the same marks
there. Change one, change the other. Times are whole milliseconds.

A unit is one question, or a pair read as one text (21-22). Three sources:
1. speech (word times): where "N번" is read, where speech stops;
2. silences: answering pauses, and the edges marks snap to;
3. the script of the unit, when there is one: what must be heard inside it.
A mark is checked only when the sources agree. Standard library only.
"""

from __future__ import annotations

import math
import re
import statistics
from difflib import SequenceMatcher

NUMBER = re.compile(r"^\s*(\d{1,2})\s*번")
# The shared instruction of a question type; narrow on purpose (a dialogue may
# open with "다음 주에"). Ends a question when there is no script to tell.
INSTRUCTION = re.compile(r"다음(을|은|이)|다음 대화|잘 듣고|고르십시오|답하십시오")
COVERAGE_MIN = 0.7  # share of the script that must be heard inside the unit
LEAD = 300  # a mark sits this long before the first word, after the last
MIN_SOUND = 3000  # sound with no speech heard, worth listening to again
STRETCH_PAD = 500
WORD_SLACK = 10  # a word is in a segment when its middle is, give or take this
SILENCE_SLACK = 10  # the end of a silence is measured to within a few ms


def ms(seconds: float) -> int:
    return math.floor(seconds * 1000 + 0.5)  # as Math.round


def to_segments(words: list[dict], segments: list[dict], silences: list[list[int]]) -> list[dict]:
    """What the server keeps of a transcription (times in seconds): words
    inside their segment, in milliseconds. Whisper stretches a word back over
    the pause before it, so a word holding the end of a silence starts there;
    a segment's times are its words'."""
    timed = []
    for w in words:
        start, end = ms(w["start"]), ms(w["end"])
        edges = [b for _, b in silences if start <= b < end + SILENCE_SLACK]
        timed.append({"word": w["word"], "startMs": min(max(edges), end) if edges else start,
                      "endMs": end, "middle": (start + end) / 2})
    out = []
    for s in segments:
        low, high = ms(s["start"]), ms(s["end"])
        inside = [{k: w[k] for k in ("word", "startMs", "endMs")} for w in timed
                  if low - WORD_SLACK <= w["middle"] <= high + WORD_SLACK]
        out.append({"startMs": inside[0]["startMs"] if inside else low,
                    "endMs": inside[-1]["endMs"] if inside else high,
                    "text": s["text"], "avgLogprob": s["avgLogprob"], "words": inside})
    return sorted(out, key=lambda s: s["startMs"])


def unheard(segments: list[dict], silences: list[list[int]], duration: int) -> list[tuple[int, int]]:
    """Stretches with sound where nothing was heard, a little widened."""
    edges = [0, *(t for s in segments for t in (s["startMs"], s["endMs"])), duration]
    out = []
    for low, high in zip(edges[::2], edges[1::2]):
        if high - low - quiet(silences, low, high) >= MIN_SOUND:
            out.append((max(0, low - STRETCH_PAD), min(duration, high + STRETCH_PAD)))
    return out


def quiet(silences: list[list[int]], low: float, high: float) -> float:
    return sum(max(0, min(high, b) - max(low, a)) for a, b in silences)


def normalize(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", text)


def invented(segment: dict) -> bool:
    """Text Whisper makes up inside a long pause."""
    seconds = (segment["endMs"] - segment["startMs"]) / 1000
    rate = len(normalize(segment["text"])) / max(seconds, 0.1)
    return (seconds > 3 and rate < 1.5) or segment["avgLogprob"] < -1.5


def events(segments: list[dict]) -> tuple[list[dict], list[dict]]:
    """What was heard, split into number readings ("7번") and speech. A
    segment "7번. 축하해! …" is a number, then speech."""
    numbers, speech = [], []
    for s in segments:
        if invented(s):
            continue
        words = s.get("words") or []
        m = NUMBER.match(s["text"])
        if not m:
            if words:
                speech.append({"start": words[0]["startMs"], "end": words[-1]["endMs"],
                               "text": s["text"].strip()})
            continue
        # Words that spell the number: up to the first one holding "번".
        cut = next((i for i, w in enumerate(words) if "번" in w["word"]), 0)
        head, rest = words[:cut + 1], words[cut + 1:]
        numbers.append({"n": int(m[1]),
                        "start": head[0]["startMs"] if head else s["startMs"],
                        "end": head[-1]["endMs"] if head else s["endMs"]})
        if rest:
            speech.append({"start": rest[0]["startMs"], "end": rest[-1]["endMs"],
                           "text": s["text"][m.end():].strip(" .")})
    return numbers, speech


def long_pauses(silences: list[list[int]], questions: int) -> list[list[int]]:
    """Answering pauses: silences about as long as the longest ones. There is
    one per question, so in a practice set of three only the three longest
    count."""
    if not silences:
        return []
    lengths = sorted((b - a for a, b in silences), reverse=True)
    n = min(20, questions)
    typical = statistics.median(lengths[:n]) if len(lengths) >= n else lengths[0]
    return [s for s in silences if s[1] - s[0] >= 0.7 * typical]


def unit_numbers(units: list[dict]) -> list[int]:
    return [n for u in units for n in range(u["from"], u["to"] + 1)]


def assign_numbers(numbers: list[dict], wanted: list[int]) -> dict[int, dict]:
    """The reading of each wanted number, in order of time: a number heard
    before the one below it is not that question. Only the numbers the file
    should have: a part of an exam need not start at 1."""
    found, after = {}, 0
    for n in wanted:
        hit = next((e for e in numbers if e["n"] == n and e["start"] >= after), None)
        if hit:
            found[n] = hit
            after = hit["end"]
    return found


def coverage(script: str, heard: str) -> float:
    """Share of the script found, in order, in what was heard."""
    a, b = normalize(script), normalize(heard)
    if not a or not b:
        return 0.0
    blocks = SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    return sum(x.size for x in blocks if x.size >= 2) / len(a)


def nearest(values: list[int], target: int) -> int:
    return min(values, key=lambda v: abs(v - target))


def snap_start(silences: list[list[int]], word: int) -> int:
    """Whisper puts a word up to about 1 s early or late: when a silence ends
    near the word, the mark is the end of that silence."""
    near = [b for _, b in silences if word - 1500 <= b <= word + 1000]
    return max(0, (nearest(near, word) if near else word) - LEAD)


def snap_end(silences: list[list[int]], word: int) -> int:
    near = [a for a, _ in silences if word - 1000 <= a <= word + 1500]
    return (nearest(near, word) if near else word) + LEAD


def place(segments: list[dict], silences: list[list[int]], units: list[dict],
          with_script: bool = True) -> list[dict]:
    """One mark per unit [{from, to, transcript}], in their order: {from, to,
    startMs, endMs, checked, reasons}; startMs is None for one not found."""
    numbers, speech = events(segments)
    wanted = unit_numbers(units)
    pauses = long_pauses(silences, len(wanted))
    heard = assign_numbers(numbers, wanted)
    marks: list[dict] = []
    floor = 0  # nothing of the next unit is before this

    def add(unit, start, end, reasons):
        marks.append({"from": unit["from"], "to": unit["to"], "startMs": start, "endMs": end,
                      "checked": start is not None and end is not None and not reasons,
                      "reasons": reasons})

    for unit in units:
        first, last = unit["from"], unit["to"]
        script = (unit.get("transcript") or "").strip() if with_script else ""
        reasons: list[str] = []
        # Where the unit certainly is over: the number of the next unit.
        ceiling = next((heard[n]["start"] for n in wanted if n > last and n in heard), math.inf)
        if first != last:
            # A group reads no number at its start: it opens with the first
            # speech after the unit before it, and closes before "21번".
            closing = heard.get(first)
            opening = next((s for s in speech if s["start"] >= floor), None)
            # The number of the question before was not heard, so `floor` is
            # still before it: the first speech after may be that question's.
            if marks and marks[-1]["startMs"] is None and "no_speech" not in marks[-1]["reasons"]:
                reasons.append("previous_not_found")
            if not closing:
                reasons.append("number_not_heard")
            limit = closing["start"] if closing else ceiling
            inside = [s for s in speech
                      if opening and opening["start"] <= s["start"] and s["end"] <= limit + 200]
            if not inside:
                add(unit, None, None, [*reasons, "no_speech"])
                continue
            # The bell before the introduction follows the last answering
            # pause; a group starts when that pause ends.
            before = [b for _, b in pauses if floor - 1000 <= b <= inside[0]["start"] + 1000]
            start = before[-1] if before else snap_start(silences, inside[0]["start"])
            end = snap_end(silences, inside[-1]["end"])
            # The group is over where the silence before "21번" begins: that
            # holds even when Whisper skipped the last words of the reading.
            near = [s for s in silences if closing
                    and closing["start"] - 1500 <= s[1] <= closing["start"] + 1000]
            if near:
                end = min(near, key=lambda s: abs(s[1] - closing["start"]))[0] + LEAD
            # No silence before the number: the end is the last words heard,
            # and speech skipped after them would leave it too early.
            elif closing and closing["start"] - end - quiet(silences, end, closing["start"]) >= 2000:
                reasons.append("sound_after_end")
            # One answering pause per question follows the group.
            count = last - first + 1
            after = [p for p in pauses if end - 1500 <= p[0] <= end + 15000 * count]
            if len(after) < count:
                reasons.append("answer_pauses_missing")
            next_floor = max([end, *(heard[n]["end"] for n in range(first, last + 1) if n in heard),
                              *(b for _, b in after[:count])])
        else:
            reading = heard.get(first)
            if not reading:
                add(unit, None, None, ["number_not_heard"])
                continue
            start = snap_start(silences, reading["start"])
            pause = next((a for a, _ in pauses if a >= reading["end"]), math.inf)
            limit = min(ceiling, pause + 500)
            candidates = [s for s in speech
                          if reading["end"] - 200 <= s["start"] and s["end"] <= limit + 200]
            # Speech after the script is over is the instruction of the next
            # question type: it belongs to no unit.
            inside = []
            size = len(normalize(script))
            for s in candidates:
                if inside and not script and INSTRUCTION.search(s["text"]):
                    # Words of the dialogue can look like an instruction.
                    reasons.append("end_at_instruction")
                    break
                if inside and script:
                    kept = " ".join(x["text"] for x in inside)
                    gain = size * (coverage(script, f"{kept} {s['text']}") - coverage(script, kept))
                    # A sentence of the script adds most of its own length.
                    if gain < 0.3 * len(normalize(s["text"])):
                        break
                inside.append(s)
            if not inside:
                add(unit, start, None, ["no_speech"])
                floor = reading["end"]
                continue
            end = next_floor = snap_end(silences, inside[-1]["end"])
        if script and coverage(script, " ".join(s["text"] for s in inside)) < COVERAGE_MIN:
            reasons.append("script_not_heard")
        if marks and marks[-1]["endMs"] is not None and start < marks[-1]["endMs"] - 500:
            reasons.append("overlaps_previous")
        add(unit, start, end, reasons)
        floor = next_floor
    return marks
