"""`topik mix`: N packs of one exam type in, N new exams out, every question
used once and at its own number.

The exam is cut into blocks, one question type each; exam k takes block b
from pack (k + b) mod N. Types printed under one instruction in any of the
packs (writing 51-52) stay together in all. The listening file is cut in the
answering pause before each block and joined from the original recordings, so
it is encoded once, and then checked like any other file.

Runs with the Python of `topik setup`.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

import audio_check
import audio_place
import exam_layout as layout
import local_env
import pack as packs
from pack import Pack, PackError
from push import Store

Block = tuple[str, int, int]  # skill, first number, last number
PAUSE_MIN = 4000  # an answering pause; those inside an instruction are 1 to 2.5 s


def blocks(sources: list[Pack]) -> list[Block]:
    """The question types the packs have, joined where a printed group of any
    pack runs over the border between two."""
    exam_type = sources[0].type
    crossing = {(layout.SKILL[g["area"]], n) for p in sources for g in p.groups()
                for n in range(g["from"], g["to"])}  # n and n + 1 are one group
    have = {(skill, q["number"]) for skill, _, q in sources[0].questions()}
    found: list[Block] = []
    for skill, runs in layout.PATTERNS[exam_type].items():
        for first, last, _ in runs:
            if (skill, first) not in have:
                continue
            if found and found[-1][0] == skill and found[-1][2] == first - 1 \
                    and (skill, first - 1) in crossing:
                found[-1] = (skill, found[-1][1], last)
            else:
                found.append((skill, first, last))
    return found


def refuse(sources: list[Pack]) -> None:
    if len(sources) < 2:
        raise PackError("mixing takes at least two packs")
    for p in sources:
        errors = packs.check(p).errors()
        if errors:
            raise PackError(f"{p.folder} has {len(errors)} errors: correct them first "
                            "(`topik pack-check`)")
    first = sources[0]
    numbers = lambda p: sorted((skill, q["number"]) for skill, _, q in p.questions())
    for p in sources[1:]:
        if p.type != first.type:
            raise PackError(f"{first.title} is {first.type}, {p.title} is {p.type}")
        if numbers(p) != numbers(first):
            raise PackError(f"{first.title} and {p.title} do not have the same question numbers")
    with_audio = [p for p in sources if p.audio]
    if with_audio and len(with_audio) < len(sources):
        raise PackError("some packs have a listening file and some have not")
    shas = [d["sha256"] for p in sources for d in p.documents]
    if len(set(shas)) < len(shas):
        raise PackError("two packs were read from the same PDF")


def words_of(group: dict, question: dict) -> str:
    parts = [group.get("passage"), question.get("passage"), question.get("stem"),
             *(question.get("options") or [])]
    return audio_place.normalize(" ".join(p for p in parts if p))


def repeated(sources: list[Pack]) -> list[str]:
    """Questions two packs both have, word for word (a book that reuses an
    official exam)."""
    seen: dict[tuple[str, str], str] = {}
    lines = []
    for p in sources:
        own = {}
        for skill, g, q in p.questions():
            text = words_of(g, q)
            name = f"{p.title} {g['area']} {q['number']}"
            if len(text) >= 20:
                own[skill, text] = name
                if (skill, text) in seen:
                    lines.append(f"{name} is the same question as {seen[skill, text]}")
        seen = {**own, **seen}
    return lines


# ---------------------------------------------------------------- one exam

def chosen(group: dict, block: Block) -> bool:
    return (layout.SKILL[group["area"]] == block[0]
            and block[1] <= group["from"] and group["to"] <= block[2])


def has(row: dict, block: Block) -> bool:
    return layout.SKILL[row["area"]] == block[0] and block[1] <= row["number"] <= block[2]


def documents_of(source: Pack, own: list[Block]) -> list[tuple[dict, dict]]:
    """(document, booklet) of the blocks taken from a pack."""
    taken = []
    for document, booklet in zip(source.documents, source.booklets):
        groups = [g for g in booklet["groups"] if any(chosen(g, b) for b in own)]
        if groups:
            boxes = [x for x in booklet["boxes"] if packs.box_group(x, booklet["groups"]) in groups]
            taken.append(({k: v for k, v in document.items() if k != "booklet"},
                          {"groups": groups, "boxes": boxes}))
    return taken


def files_of(plan: list[tuple[Block, Pack]]) -> dict[str, dict]:
    files: dict[str, dict] = {}
    for role in packs.ROLES:
        parts = []
        for block, source in plan:
            content = source.files.get(role)
            if not content:
                continue
            part = {}
            for name in packs.LISTS[role]:
                keep = chosen if name == "groups" else has
                # Page numbers of several books mean nothing in one file.
                part[name] = [] if name == "pages" else \
                    [row for row in content.get(name) or [] if keep(row, block)]
            parts.append(part)
        if parts:
            files[role] = packs.join_role(role, parts)
    return files


def usual_points(mixed: Pack) -> list[str]:
    """The parts whose points no longer add up to 100 get the usual points of
    each number, in the answer key. Returns their names."""
    changed = []
    for skill, points in packs.points_of(mixed).items():
        whole = len(points) == len(layout.numbers(mixed.type, skill))
        if not whole or sum(points.values()) == layout.SECTION_POINTS:
            continue
        area = layout.AREA[skill]
        rows = mixed.files.setdefault("answer_key", {"answers": []})["answers"]
        have = {r["number"]: r for r in rows if r["area"] == area}
        for number in points:
            usual = layout.default_points(mixed.type, skill, number)
            if number in have:
                have[number]["points"] = usual
            else:
                rows.append({"area": area, "number": number, "points": usual, "option": None,
                             "blanks": [], "model_answer": None})
        changed.append(area)
    return changed


# ---------------------------------------------------------------- listening

def cuts(source: Pack, listening: list[Block]) -> list[tuple[int, int]]:
    """[start, end] in ms of each block in the pack's file: the borders are
    the middle of the last answering pause before the next block.

    How long that pause is depends on the question type (12 s after one
    question, 25 s after a pair), so it is told from the short ones around it
    in the same gap. A pair has two: one for each of its questions."""
    report = packs.read(source.audio / "report.json")
    silences = packs.read(source.audio / "heard.json")["silences"]
    marks = report["marks"]
    borders = [0]
    for (_, _, last), (_, first, _) in zip(listening, listening[1:]):
        before = next(m for m in marks if m["to"] == last)
        after = next(m for m in marks if m["from"] == first)
        gap = [(a, b) for a, b in silences
               if before["endMs"] is not None and a >= before["endMs"] - 1500
               and b <= after["startMs"] + 1000]
        longest = max((b - a for a, b in gap), default=0)
        if longest < PAUSE_MIN:
            raise PackError(f"{source.title}: no answering pause between questions {last} and "
                            f"{first}, the listening file cannot be cut there")
        a, b = [(a, b) for a, b in gap if b - a >= 0.6 * longest][-1]
        borders.append((a + b) // 2)
    borders.append(report["durationMs"])
    return list(zip(borders, borders[1:]))


def recording(source: Pack) -> np.ndarray:
    """The original recording at the loudness of its pack."""
    report = packs.read(source.audio / "report.json")
    original = Path(report["source"])
    if not original.exists():
        raise PackError(f"{source.title}: its original recording is needed: {original}")
    files = audio_check.source_files(original)
    if audio_check.digest(files) != report["sourceId"]:
        raise PackError(f"{original} changed since it was checked: run `topik audio` again")
    samples = np.concatenate([audio_check.decode(f, audio_check.MP3_RATE) for f in files])
    return audio_check.amplify(samples, report["gainDb"])


def join_recording(plan: list[tuple[Block, Pack]], recordings: dict[Pack, np.ndarray],
                   spans: dict[Pack, dict[Block, tuple[int, int]]], target: Path) -> None:
    rate = audio_check.MP3_RATE
    parts = []
    for block, source in plan:
        low, high = spans[source][block]
        parts.append(recordings[source][low * rate // 1000:high * rate // 1000])
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([local_env.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "s16le",
                    "-ar", str(rate), "-ac", "1", "-i", "pipe:0", str(target)],
                   input=np.concatenate(parts).tobytes(), check=True)


# ---------------------------------------------------------------- all of them

def mix(folders: list[Path], out: Path, title: str, listen=audio_check.whisper) -> dict:
    """The new exams in out/mix-1 …, each laid out like the folder of any exam
    (.upload/pack, .upload/audio), and out/mix.json that says what came from
    where."""
    sources = [Pack(f) for f in folders]
    refuse(sources)
    twins = repeated(sources)
    for line in twins:
        print(f"warning: {line}", file=sys.stderr)
    all_blocks = blocks(sources)
    listening = [b for b in all_blocks if b[0] == "listening"]
    sound = bool(listening) and all(p.audio for p in sources)
    if sound:
        spans = {p: dict(zip(listening, cuts(p, listening))) for p in sources}
        recordings = {p: recording(p) for p in sources}

    exams = []
    for k in range(len(sources)):
        plan = [(block, sources[(k + b) % len(sources)]) for b, block in enumerate(all_blocks)]
        exam, name = out / f"mix-{k + 1}", f"{title} {k + 1}"
        home = exam / ".upload"
        folder = packs.fresh(home / "pack")
        media = Store(home / "media.json")
        documents, booklets, pictures = [], [], {}
        for source in sources:
            sent = Store(source.folder.parent / "media.json")
            for document, booklet in documents_of(source, [b for b, s in plan if s is source]):
                documents.append(document)
                booklets.append(booklet)
                for file in {x["file"] for x in booklet["boxes"]}:
                    pictures[file] = source.pictures[file]
                    shutil.copy2(source.folder / "pictures" / file, folder / "pictures" / file)
                    # Uploaded with its own exam: the web has it already.
                    if source.pictures[file]["sha256"] in sent:
                        media[source.pictures[file]["sha256"]] = sent[source.pictures[file]["sha256"]]
        media.save()
        info = {"title": name, "type": sources[0].type, "scope": sources[0].scope}
        packs.save(folder, info, documents, booklets, files_of(plan), pictures, None)
        mixed = Pack(folder)
        usual = usual_points(mixed)
        if usual:
            print(f"warning: {name}: points of {', '.join(usual)} did not add up to 100, the usual "
                  "ones are used", file=sys.stderr)
        verdict = None
        if sound:
            joined = home / "joined.flac"
            own = [(b, s) for b, s in plan if b in listening]
            join_recording(own, recordings, spans, joined)
            numbers = [n for _, a, b in listening for n in range(a, b + 1)]
            units = packs.listening_units(mixed.type, numbers, packs.transcripts(mixed.files))
            verdict = audio_check.check_audio(joined, mixed.type, units, home / "audio",
                                              listen=listen)["verdict"]
            joined.unlink()
        packs.save(folder, info, documents, booklets, mixed.files, pictures,
                   home / "audio" if sound else None)
        problems = packs.check(Pack(folder))
        packs.show(problems)
        exams.append({"title": name, "folder": str(exam), "audio": verdict,
                      "errors": len(problems.errors()), "usual_points": usual,
                      "blocks": [{"skill": s, "from": a, "to": b, "source": source.title}
                                 for (s, a, b), source in plan]})
    result = {"sources": [{"title": p.title, "folder": str(p.folder)} for p in sources],
              "same_questions": twins, "exams": exams}
    packs.write(out / "mix.json", result)
    return result
