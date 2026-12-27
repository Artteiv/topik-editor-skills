"""`topik audio`: makes a listening file ready to upload, and refuses one that
is not whole. All of it runs on this machine, before anything is sent.

1. Read the file, or the tracks of a folder in order, to its end.
2. One loudness for every exam: the whole file is turned up or down by one
   number, never squeezed, so the voices keep their shape.
3. Write the MP3 the server stores as it is (64 kb/s, one channel), and work
   on that file from here: every time measured is a time in it.
4. Hear it with Whisper, then hear again the stretches Whisper skipped.
5. Find every question (audio_place.py, the server's rules); hear the doubtful
   ones again, each on its own. Then conclude:
   pass    every question found, everything agrees
   listen  every question found, some marks a person should hear
   stop    a question missing or out of order, wrong length, broken file

For some of the question types (a practice set) a whole listening part is cut
at the answering pauses to those questions, and the cut goes through 2 to 5.

Runs with the Python of `topik setup`.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

import audio_place
import exam_layout as layout
import local_env
from pack import PackError, listening_units, write

AUDIO_EXTS = {".mp3", ".wav", ".wma", ".m4a", ".aac", ".ogg", ".flac"}
MP3_RATE = 44100
MP3_KBPS = 64
HEAR_RATE = 16000
# The level of podcasts in one channel. The 52 files at hand are between -11
# and -20 (topik-ai/experiments/2026-12-27-listening-check).
TARGET_LUFS = -19.0
PEAK_DBFS = -1.0
# Minutes of a whole listening part; real ones: 38-44 and 55-69.
MINUTES = {"topik_1": (35, 50), "topik_2": (50, 75)}
# A length the file states and does not hold: cut off while downloading.
# Files without a proper header state one up to 5 s too long.
CUT_OFF_SECONDS = 10
PAUSE_MIN = 4000  # an answering pause; those inside an instruction are 1 to 2.5 s
# A file with this many other questions is a whole listening part; fewer are
# words of a dialogue that sound like a number ("3번 출구").
OTHERS_MIN = 5
RUN_IN = 1000  # quiet left before the first sound of a cut stretch
PROVIDER = "local"


def natural_key(path: Path) -> list:
    return [(0, int(p)) if p.isdigit() else (1, p.lower())
            for p in re.split(r"(\d+)", path.name) if p]


def source_files(source: Path) -> list[Path]:
    if source.is_file():
        return [source]
    if not source.is_dir():
        raise PackError(f"no such file or folder: {source}")
    files = sorted((p for p in source.iterdir() if p.is_file() and not p.name.startswith(".")
                    and p.suffix.lower() in AUDIO_EXTS), key=natural_key)
    if not files:
        raise PackError(f"no audio file in {source}")
    return files


def digest(files: list[Path]) -> str:
    """One id for a file, or for the tracks of a folder in their order."""
    parts = []
    for path in files:
        with path.open("rb") as f:
            h = hashlib.sha256()
            while chunk := f.read(1 << 20):
                h.update(chunk)
        parts.append(h.hexdigest())
    return parts[0] if len(parts) == 1 else hashlib.sha256("\n".join(parts).encode()).hexdigest()


# ---------------------------------------------------------------- the file

def decode(path: Path, rate: int) -> np.ndarray:
    """The whole file as one channel of 16-bit samples."""
    done = subprocess.run(
        [local_env.ffmpeg(), "-hide_banner", "-nostats", "-loglevel", "error", "-i", str(path),
         "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "pipe:1"],
        capture_output=True)
    said = done.stderr.decode("utf-8", "replace").strip().splitlines()
    if done.returncode or said:
        raise PackError(f"{path.name} is damaged: {said[0] if said else 'cannot be read'}"
                         + (f" ({len(said)} errors)" if len(said) > 1 else ""))
    samples = np.frombuffer(done.stdout, dtype=np.int16)
    stated = stated_seconds(path)
    if stated and stated - len(samples) / rate > CUT_OFF_SECONDS:
        raise PackError(f"{path.name} is cut off: it states {clock(stated)} and holds "
                         f"{clock(len(samples) / rate)}")
    return samples


def stated_seconds(path: Path) -> float | None:
    said = subprocess.run([local_env.ffmpeg(), "-hide_banner", "-i", str(path)],
                          capture_output=True).stderr.decode("utf-8", "replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", said)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None


def loudness(samples: np.ndarray, rate: int) -> tuple[float, float]:
    """(LUFS of the speech, highest peak in dBFS)."""
    said = subprocess.run(
        [local_env.ffmpeg(), "-hide_banner", "-nostats", "-f", "s16le", "-ar", str(rate),
         "-ac", "1", "-i", "pipe:0", "-af", "ebur128=peak=sample:framelog=quiet", "-f", "null", "-"],
        input=samples.tobytes(), capture_output=True).stderr.decode("utf-8", "replace")
    level = re.findall(r"I:\s+(-?[\d.]+) LUFS", said)
    peak = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", said)
    if not level or not peak or float(level[-1]) <= -60:
        raise PackError("the file has no sound")
    return float(level[-1]), float(peak[-1])


def level(samples: np.ndarray, rate: int) -> tuple[np.ndarray, float]:
    """The samples at the common loudness, and the gain used in dB. One gain
    for the whole file, less when it would push the highest peak too far."""
    lufs, peak = loudness(samples, rate)
    gain = round(min(TARGET_LUFS - lufs, PEAK_DBFS - peak), 2)
    return amplify(samples, gain), gain


def amplify(samples: np.ndarray, gain: float) -> np.ndarray:
    scaled = np.rint(samples.astype(np.float32) * 10 ** (gain / 20))
    return np.clip(scaled, -32768, 32767).astype(np.int16)


def write_mp3(samples: np.ndarray, target: Path) -> None:
    """As the server writes a section file, so it stores this one untouched."""
    target.parent.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(
        [local_env.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "s16le",
         "-ar", str(MP3_RATE), "-ac", "1", "-i", "pipe:0", "-map_metadata", "-1",
         "-codec:a", "libmp3lame", "-b:a", f"{MP3_KBPS}k", "-f", "mp3", str(target)],
        input=samples.tobytes(), capture_output=True)
    if done.returncode:
        raise PackError(f"cannot write {target}: {done.stderr.decode('utf-8', 'replace').strip()}")


def find_silences(path: Path) -> list[list[int]]:
    """[[start, end]] in ms, found as the server finds them."""
    said = subprocess.run(
        [local_env.ffmpeg(), "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0", "-af",
         f"aformat=sample_fmts=s16:channel_layouts=mono:sample_rates={HEAR_RATE},"
         "silencedetect=noise=-40dB:d=1.0", "-f", "null", "-"],
        capture_output=True).stderr.decode("utf-8", "replace")
    return [[audio_place.ms(float(end) - float(length)), audio_place.ms(float(end))]
            for end, length in re.findall(
                r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", said)]


# ---------------------------------------------------------------- hearing

def whisper(samples: np.ndarray, offset: float) -> dict:
    """{words, segments} of 16 kHz samples, in seconds from `offset`."""
    audio = samples.astype(np.float32) / 32768
    model = str(local_env.model_dir("turbo"))
    if local_env.APPLE:
        import mlx_whisper
        heard = mlx_whisper.transcribe(
            audio, path_or_hf_repo=model, language="ko", word_timestamps=True, verbose=None,
            # Long answering pauses would otherwise make Whisper repeat itself.
            condition_on_previous_text=False)["segments"]
    else:
        heard = faster_whisper(audio, model)
    at = lambda t: round(float(t) + offset, 3)
    return {
        "words": [{"word": w["word"].strip(), "start": at(w["start"]), "end": at(w["end"])}
                  for s in heard for w in s.get("words") or []],
        "segments": [{"start": at(s["start"]), "end": at(s["end"]), "text": s["text"].strip(),
                      "avgLogprob": round(float(s["avg_logprob"]), 4)} for s in heard],
    }


def faster_whisper(audio: np.ndarray, model: str) -> list[dict]:
    from faster_whisper import WhisperModel
    engine = WhisperModel(model, compute_type="auto")
    found, _ = engine.transcribe(audio, language="ko", word_timestamps=True,
                                 condition_on_previous_text=False)
    return [{"start": s.start, "end": s.end, "text": s.text, "avg_logprob": s.avg_logprob,
             "words": [{"word": w.word, "start": w.start, "end": w.end} for w in s.words or []]}
            for s in found]


def hear(samples: np.ndarray, silences: list[list[int]], listen=whisper) -> dict:
    """The transcription the server takes. Whisper sometimes skips a stretch
    of clear speech in a long file: those are heard again on their own."""
    heard = listen(samples, 0.0)
    duration = audio_place.ms(len(samples) / HEAR_RATE)
    stretches = audio_place.unheard(
        audio_place.to_segments(heard["words"], heard["segments"], silences), silences, duration)
    for low, high in stretches:
        more = listen(samples[low * HEAR_RATE // 1000:high * HEAR_RATE // 1000], low / 1000)
        heard["words"] += more["words"]
        heard["segments"] += more["segments"]
    for rows in heard.values():
        rows.sort(key=lambda r: r["start"])
    return {"provider": PROVIDER, "model": local_env.MODELS["turbo"][0], **heard,
            "heardAgain": len(stretches)}


def clock(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def prepare(source: Path, work: Path, listen=whisper) -> dict:
    """Steps 1 to 4. Leaves listening.mp3 and heard.json in `work`; the same
    source again is answered from there."""
    files = source_files(source)
    source_id = digest(files)
    mp3, store = work / "listening.mp3", work / "heard.json"
    if mp3.is_file() and store.is_file():
        kept = json.loads(store.read_text(encoding="utf-8"))
        if kept["source"] == source_id and kept["sha256"] == digest([mp3]):
            return kept
    started = time.time()
    tracks, parts, at = [], [], 0
    for path in files:
        samples = decode(path, MP3_RATE)
        tracks.append({"file": path.name, "startMs": audio_place.ms(at / MP3_RATE)})
        parts.append(samples)
        at += len(samples)
    samples, gain = level(np.concatenate(parts), MP3_RATE)
    write_mp3(samples, mp3)
    silences = find_silences(mp3)
    print(f"hearing {clock(at / MP3_RATE)} of audio, about {clock(at / MP3_RATE / 12)}",
          file=sys.stderr)
    heard = hear(decode(mp3, HEAR_RATE), silences, listen)
    kept = {"source": source_id, "sha256": digest([mp3]), "size": mp3.stat().st_size,
            "durationMs": audio_place.ms(at / MP3_RATE), "gainDb": gain,
            "tracks": tracks if len(tracks) > 1 else [], "silences": silences,
            "seconds": round(time.time() - started), "transcription": heard}
    write(store, kept)
    return kept


# ---------------------------------------------------------------- cutting

def pause_between(silences: list[list[int]], before: dict, after: dict) -> tuple[int, int]:
    """[start, end] of the last answering pause between two units: the file
    is cut there.

    How long that pause is depends on the question type (12 s after one
    question, 25 s after a pair), so it is told from the short ones around it
    in the same gap. A pair has two: one for each of its questions."""
    start = before["startMs"] if before["endMs"] is None else before["endMs"] - 1500
    gap = [(a, b) for a, b in silences if a >= start and b <= after["startMs"] + 1000]
    longest = max((b - a for a, b in gap), default=0)
    if longest < PAUSE_MIN:
        raise PackError(f"no answering pause between questions {before['to']} and "
                        f"{after['from']}, the listening file cannot be cut there")
    return [(a, b) for a, b in gap if b - a >= 0.6 * longest][-1]


def take(samples: np.ndarray, spans: list) -> np.ndarray:
    """The [start, end] stretches (ms) of a recording, joined."""
    return np.concatenate([samples[low * MP3_RATE // 1000:high * MP3_RATE // 1000]
                           for low, high in spans])


def save_lossless(samples: np.ndarray, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([local_env.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "s16le",
                    "-ar", str(MP3_RATE), "-ac", "1", "-i", "pipe:0", str(target)],
                   input=samples.tobytes(), check=True)


def original(source: Path) -> np.ndarray:
    return np.concatenate([decode(f, MP3_RATE) for f in source_files(source)])


def neighbours(kept: dict, exam_type: str, units: list[dict]) -> list[dict]:
    """The units of the other questions, when the file is a whole listening
    part; none for a file cut to the wanted questions already."""
    wanted = audio_place.unit_numbers(units)
    everything = list(layout.numbers(exam_type, "listening"))
    segments = audio_place.to_segments(kept["transcription"]["words"],
                                       kept["transcription"]["segments"], kept["silences"])
    read = audio_place.assign_numbers(audio_place.events(segments)[0], everything)
    others = [n for n in everything if n in read and n not in wanted]
    return listening_units(exam_type, others, {}) if len(others) >= OTHERS_MIN else []


def wanted_spans(marks: list[dict], wanted: set[int], silences: list[list[int]],
                 duration: int) -> list[list[int]]:
    """[start, end] in ms of each run of wanted units in a whole part, the
    answering pause after its last question whole."""
    found = [m for m in marks if m["startMs"] is not None]
    spans = []
    for i, m in enumerate(found):
        if m["from"] not in wanted:
            continue
        if not (spans and found[i - 1]["from"] in wanted):
            low = max(0, pause_between(silences, found[i - 1], m)[1] - RUN_IN) if i else 0
            spans.append([low, duration])
        if i + 1 < len(found) and found[i + 1]["from"] not in wanted:
            spans[-1][1] = pause_between(silences, m, found[i + 1])[1]
    return spans


# ---------------------------------------------------------------- the questions

def find_marks(transcription: dict, silences: list[list[int]], units: list[dict]) -> list[dict]:
    segments = audio_place.to_segments(transcription["words"], transcription["segments"], silences)
    return audio_place.place(segments, silences, units)


def doubtful_windows(marks: list[dict], duration: int) -> list[list[int]]:
    """[from, to] in ms around each run of doubtful units: from the end of
    the sure unit before it to the start of the sure one after."""
    windows, low, doubt = [], 0, False
    for m in [*marks, {"checked": True, "startMs": duration, "endMs": duration}]:
        if not m["checked"]:
            doubt = True
            continue
        if doubt and m["startMs"] > low:
            windows.append([low, m["startMs"]])
        low, doubt = m["endMs"], False
    return windows


def pieces(silences: list[list[int]], low: int, high: int) -> list[tuple[int, int]]:
    """The sounds of a window, each with a little of the silence around it."""
    edges = [low, *(t for a, b in silences if a < high and b > low for t in (a, b)), high]
    return [(max(low, a - audio_place.LEAD), min(high, b + audio_place.LEAD))
            for a, b in zip(edges[::2], edges[1::2]) if b - a >= 200]


def heard_as(transcription: dict, low: int, high: int, parts: list[dict]) -> dict:
    """The transcription with `parts` in place of what it had of a window."""
    outside = lambda r: not low <= (r["start"] + r["end"]) * 500 <= high
    return {**transcription, **{
        kind: sorted([*filter(outside, transcription[kind]), *(r for p in parts for r in p[kind])],
                     key=lambda r: r["start"])
        for kind in ("words", "segments")}}


def doubts(marks: list[dict]) -> tuple[int, int]:
    return (sum(m["startMs"] is None for m in marks), sum(not m["checked"] for m in marks))


def settle(kept: dict, samples, units: list[dict], listen=whisper) -> list[dict]:
    """The marks, after the doubtful units were heard again: their window
    whole, then sound by sound (a number read alone between two pauses is
    what Whisper misses in a long file). Kept only when it settles more."""
    silences = kept["silences"]
    tried = kept.setdefault("windows", [])
    marks = find_marks(kept["transcription"], silences, units)

    def untried() -> list[int] | None:
        return next((w for w in doubtful_windows(marks, kept["durationMs"]) if w not in tried), None)

    while window := untried():
        tried.append(window)
        for parts in ([tuple(window)], pieces(silences, *window)):
            cut = [listen(samples()[a * HEAR_RATE // 1000:b * HEAR_RATE // 1000], a / 1000)
                   for a, b in parts]
            again = heard_as(kept["transcription"], *window, cut)
            found = find_marks(again, silences, units)
            if doubts(found) < doubts(marks):
                kept["transcription"], marks = again, found
            if window not in doubtful_windows(marks, kept["durationMs"]):
                break
    return marks


def missing(marks: list[dict], transcription: dict, silences: list[list[int]]) -> list[str]:
    """One line per question that was not found."""
    segments = audio_place.to_segments(transcription["words"], transcription["segments"], silences)
    numbers, _ = audio_place.events(segments)
    lines = []
    for m in marks:
        if m["startMs"] is not None:
            continue
        name = f"question {layout.spans([m['from'], m['to']])}"
        elsewhere = [clock(e["start"] / 1000) for e in numbers if e["n"] == m["from"]]
        lines.append(f"{name}: read at {', '.join(elsewhere)}, out of order" if elsewhere
                     else f"{name}: not in the file")
    return lines


def place_all(kept: dict, folder: Path, units: list[dict], listen=whisper) -> list[dict]:
    """The marks of the file in `folder`, what was heard again kept there."""
    samples = functools.cache(lambda: decode(folder / "listening.mp3", HEAR_RATE))
    marks = settle(kept, samples, units, listen)
    write(folder / "heard.json", kept)
    return marks


def own_part(source: Path, exam_type: str, units: list[dict], work: Path,
             listen=whisper) -> tuple[dict, list[dict], list[list[int]] | None, str]:
    """For some of the question types: (what was heard, marks, spans, id of the
    source) of the file left in `work`. A whole listening part, heard in
    `work`/whole, is cut to the wanted questions, and the cut is heard on its
    own; a file that holds only them is taken as it is (spans None). So is a
    part that lacks one of them: the marks then say which."""
    wanted = set(audio_place.unit_numbers(units))
    whole = work / "whole"
    kept = prepare(source, whole, listen)
    others = neighbours(kept, exam_type, units)
    every = sorted([*units, *others], key=lambda u: u["from"])
    own = lambda marks: [m for m in marks if m["from"] in wanted]
    found = find_marks(kept["transcription"], kept["silences"], every)
    if not others or doubts(own(found))[0]:
        found = place_all(kept, whole, every, listen)
    if not others or doubts(own(found))[0]:
        for name in ("listening.mp3", "heard.json"):
            shutil.copy2(whole / name, work / name)
        return kept, own(found), None, kept["source"]
    spans = wanted_spans(found, wanted, kept["silences"], kept["durationMs"])
    cut = whole / "cut.flac"
    save_lossless(take(original(source), spans), cut)
    part = prepare(cut, work, listen)
    cut.unlink()
    return part, place_all(part, work, units, listen), spans, kept["source"]


def check_audio(source: Path, exam_type: str, units: list[dict], work: Path,
                allow_length: str | None = None, listen=whisper) -> dict:
    """The report, also left in `work`/report.json. For some of the question
    types, only their part of the file is kept: `spans` says which."""
    numbers = audio_place.unit_numbers(units)
    complete = numbers == list(layout.numbers(exam_type, "listening"))
    if complete:
        kept, spans = prepare(source, work, listen), None
        marks = place_all(kept, work, units, listen)
        source_id = kept["source"]
    else:
        kept, marks, spans, source_id = own_part(source, exam_type, units, work, listen)

    problems = missing(marks, kept["transcription"], kept["silences"])
    minutes = kept["durationMs"] / 60000
    low, high = MINUTES[exam_type]
    # Only a whole listening part has a known length.
    if complete and not low <= minutes <= high:
        line = (f"{clock(minutes * 60)} long, a {exam_type} listening part is "
                f"{low} to {high} minutes")
        if allow_length:
            print(f"{line}; accepted: {allow_length}", file=sys.stderr)
        else:
            problems.insert(0, line)
    if problems:
        verdict = "stop"
    else:
        verdict = "pass" if all(m["checked"] for m in marks) else "listen"
    report = {"verdict": verdict, "type": exam_type, "questions": layout.spans(numbers),
              "source": str(source.resolve()), "sourceId": source_id, "spans": spans,
              "problems": problems, "file": str(work / "listening.mp3"), "sha256": kept["sha256"],
              "size": kept["size"], "durationMs": kept["durationMs"], "gainDb": kept["gainDb"],
              "allowLength": allow_length, "marks": marks}
    write(work / "report.json", report)
    return report
