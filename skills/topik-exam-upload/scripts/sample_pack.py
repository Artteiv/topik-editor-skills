"""A whole invented exam as a pack folder, for the tests."""

import json
from pathlib import Path

import exam_layout as layout


def question(number, **more):
    return {"number": number, "type": "choice", "points": None, "stem": f"Question {number}",
            "options_layout": "vertical", "options": ["a", "b", "c", "d"],
            "material_kind": "none", **more}


def group(area, first, last, page=1, **more):
    return {"area": area, "from": first, "to": last, "header_page": page, "last_page": page,
            "instruction": "Listen.", "points_each": None, "material_kind": "none",
            "questions": [question(n) for n in range(first, last + 1)], **more}


def exam_groups(exam_type="topik_2"):
    """One group per question type, as printed."""
    groups = []
    for skill, runs in layout.PATTERNS[exam_type].items():
        for first, last, _ in runs:
            groups.append(group(layout.AREA[skill], first, last))
    for g in groups:
        if g["area"] == "쓰기":
            g["questions"][0].update(type="short_answer" if g["from"] < 53 else "essay", options=[])
    return groups


def answer_rows(groups):
    return [{"area": g["area"], "number": q["number"], "option": 1, "points": None,
             "blanks": [{"label": "㉠", "accepted": ["x"]}], "model_answer": "text"}
            for g in groups for q in g["questions"]]


def script(groups):
    return {"groups": [{"area": "듣기", "from": g["from"], "to": g["to"], "audio": [
        {"questions": [q["number"]], "lines": [{"speaker": "남자", "text": f"Line {q['number']}"}]}
        for q in g["questions"]]} for g in groups if g["area"] == "듣기"]}


def write_pack(folder: Path, groups=None, exam_type="topik_2", scope="full", rows=None,
               boxes=None, pictures=None, report=None, documents=None, title="Sample"):
    """documents: [(sha256, groups, boxes)], else one of all the groups."""
    folder.mkdir(parents=True, exist_ok=True)
    groups = exam_groups(exam_type) if groups is None else groups
    documents = documents or [("a" * 64, groups, boxes or [])]
    groups = [g for _, own, _ in documents for g in own]
    dump = lambda name, value: (folder / name).write_text(json.dumps(value, ensure_ascii=False))
    listed = []
    for i, (sha, own, own_boxes) in enumerate(documents, 1):
        dump(f"booklet-{i}.json", {"groups": own, "boxes": own_boxes})
        listed.append({"sha256": sha, "name": f"exam-{i}.pdf", "pages": 9,
                       "path": f"/nowhere/exam-{i}.pdf", "booklet": f"booklet-{i}.json"})
    dump("answer_key.json", {"answers": answer_rows(groups) if rows is None else rows})
    dump("script.json", script(groups))
    if report:
        (folder / "audio").mkdir(exist_ok=True)
        dump("audio/report.json", report)
        dump("audio/heard.json", {"sha256": "f" * 64, "durationMs": 60000,
                                  "transcription": {"provider": "local", "model": "m",
                                                    "words": [], "segments": []}})
        (folder / "audio" / "listening.mp3").write_bytes(b"mp3")
    dump("pack.json", {"title": title, "type": exam_type, "scope": scope, "documents": listed,
                       "files": {"answer_key": "answer_key.json", "script": "script.json"},
                       "pictures": pictures or {}, "audio": "audio" if report else None})
    return folder
