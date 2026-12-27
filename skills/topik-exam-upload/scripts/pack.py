"""`topik pack`: everything of one exam in one folder, ready to upload, and
`topik pack-check`: what is wrong with it. Nothing is sent from here.

The folder is built again from the agent's JSON files each time; correct
those, never the files in here:
  pack.json          what the exam is, its documents, its files
  booklet-1.json …   one per PDF, all its groups and boxes; each box names
                     its picture (`file`), which `topik push` uploads
  solution.json, answer_key.json, script.json   as many as there are
  pictures/*.png     cut pictures, named by their content
  audio/             listening.mp3, heard.json, report.json of `topik audio`

check() needs only the standard library; build() cuts pictures and runs with
the Python of `topik setup`.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import exam_layout as layout

ROLES = ("solution", "answer_key", "script")
# Lists of a JSON of each role; files of one role are joined list by list.
LISTS = {"solution": ("pages", "table", "groups", "questions"),
         "answer_key": ("answers",), "script": ("groups",)}
# material_kind values shown as a picture (visual_kinds of the server).
VISUAL = {"chart", "email", "message", "notice", "picture", "poster", "web_page"}
CHOICE = {"choice", "order", "insert"}
AUDIO_FILES = ("listening.mp3", "heard.json", "report.json")
# In a pack folder from its first moment: a build that broke off is ours to
# clear away, though it has no pack.json yet.
OURS = ".topik-pack"


class PackError(Exception):
    """The pack cannot be built; the message says why."""


def read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as e:
        raise PackError(f"{path}: {e.strerror}") from e
    except json.JSONDecodeError as e:
        raise PackError(f"{path}: not JSON, line {e.lineno} column {e.colno}: {e.msg}") from e


def write(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- building

def join_booklets(parts: list[tuple[str, dict]]) -> dict:
    """The JSON files read from one PDF as one."""
    joined: dict = {"groups": [], "boxes": []}
    seen: dict[tuple, str] = {}
    for name, part in parts:
        if not isinstance(part.get("groups"), list):
            raise PackError(f"{name}: no groups")
        if part.get("exam") and "exam" not in joined:
            joined["exam"] = part["exam"]
        for group in part["groups"]:
            key = (group["area"], group["from"])
            if key in seen:
                raise PackError(f"group {key[0]} [{key[1]}~{group['to']}] is in {seen[key]} "
                                f"and in {name}")
            seen[key] = name
            joined["groups"].append(group)
        joined["boxes"] += part.get("boxes") or []
    return joined


def join_role(role: str, parts: list[dict]) -> dict:
    joined = {k: v for part in reversed(parts) for k, v in part.items() if k not in LISTS[role]}
    for name in LISTS[role]:
        if any(name in part for part in parts):
            joined[name] = [row for part in parts for row in part.get(name) or []]
    return joined


def only(files: dict[str, dict], asked: set[tuple[str, int]]) -> dict[str, dict]:
    """The files without what is of no question in `asked`: the server would
    make an empty question of each. A practice set often comes with the
    answers of the whole exam."""
    ours = lambda area, numbers: any((area, n) in asked for n in numbers)
    kept = {}
    for role, content in files.items():
        kept[role] = {**content}
        for name in LISTS[role]:
            rows = content.get(name)
            if name == "pages" or rows is None:
                continue
            if name == "groups":
                rows = [g for g in rows if ours(g["area"], range(g["from"], g["to"] + 1))]
            else:
                rows = [r for r in rows if (r["area"], r["number"]) in asked]
            if role == "script":
                rows = [{**g, "audio": [a for a in g.get("audio") or []
                                        if not a.get("questions") or ours(g["area"], a["questions"])]}
                        for g in rows]
            kept[role][name] = rows
    return kept


def strangers(files: dict[str, dict], asked: set[tuple[str, int]]) -> list[tuple[str, str]]:
    """(role, questions) the files have something of, but the exam has not."""
    key, shown, table = answers(files)
    spoken_of = {(layout.AREA["listening"], n) for a, b in transcripts(files) for n in range(a, b + 1)}
    lines = []
    for role, has in (("answer_key", key), ("solution", {**table, **shown}), ("script", spoken_of)):
        extra = set(has) - asked
        lines += [(role, f"{area} {layout.spans([n for a, n in extra if a == area])}")
                  for area in sorted({a for a, _ in extra})]
    return lines


def fresh(folder: Path) -> Path:
    """An empty pack folder in place of the pack that was there; any other
    folder with something in it is refused."""
    if folder.exists():
        if any(folder.iterdir()) and not any((folder / n).is_file() for n in ("pack.json", OURS)):
            raise PackError(f"{folder} holds something that is not a pack: give another --out")
        shutil.rmtree(folder)
    (folder / "pictures").mkdir(parents=True)
    (folder / OURS).touch()
    return folder


def build(folder: Path, exam_type: str, title: str, scope: str,
          booklets: list[tuple[Path, Path]], others: dict[str, list[Path]],
          audio: Path | None) -> None:
    import pages
    by_pdf: dict[Path, list[tuple[str, dict]]] = {}
    for pdf, source in booklets:
        if not pdf.is_file():
            raise PackError(f"no such PDF: {pdf}")
        by_pdf.setdefault(pdf.resolve(), []).append((source.name, read(source)))
    joined = {role: join_role(role, [read(p) for p in others.get(role) or []])
              for role in ROLES if others.get(role)}
    if audio:
        lacking = [n for n in AUDIO_FILES if not (audio / n).is_file()]
        if lacking:
            raise PackError(f"{audio}: no {', '.join(lacking)}; it is the folder `topik audio` wrote")
    contents = [(pdf, join_booklets(parts)) for pdf, parts in by_pdf.items()]
    asked = {(g["area"], q["number"]) for _, booklet in contents
             for g in booklet["groups"] for q in g["questions"]}
    for role, where in strangers(joined, asked):
        print(f"left out: {where} of the {role}, not in this exam", file=sys.stderr)
    joined = only(joined, asked)

    fresh(folder)
    documents, pictures = [], {}
    for pdf, booklet in contents:
        boxes = []
        for cut in pages.cut_boxes(booklet["boxes"], pdf, folder / "pictures"):
            pictures[cut["file"]] = {k: cut[k] for k in ("sha256", "size", "problems")}
            boxes.append({k: cut[k] for k in ("page", "target", "option", "box_2d", "file")})
        booklet["boxes"] = boxes
        documents.append({"sha256": pages.sha256(pdf), "name": pdf.name,
                          "pages": pages.page_count(pdf), "path": str(pdf)})
    save(folder, {"title": title, "type": exam_type, "scope": scope}, documents,
         [booklet for _, booklet in contents], joined, pictures, audio)


def save(folder: Path, info: dict, documents: list[dict], booklets: list[dict],
         files: dict[str, dict], pictures: dict[str, dict], audio: Path | None) -> None:
    """The files of a pack whose pictures are in place already."""
    listed = []
    for i, (document, booklet) in enumerate(zip(documents, booklets), 1):
        name = f"booklet-{i}.json"
        write(folder / name, booklet)
        listed.append({**document, "booklet": name})
    for role, value in files.items():
        write(folder / f"{role}.json", value)
    if audio:
        (folder / "audio").mkdir()
        for name in AUDIO_FILES:
            shutil.copy2(audio / name, folder / "audio" / name)
    # Last: a folder without it was not finished.
    write(folder / "pack.json", {
        **info, "documents": listed, "files": {role: f"{role}.json" for role in files},
        "pictures": pictures, "audio": "audio" if audio else None})


# ---------------------------------------------------------------- reading

class Pack:
    """A pack folder, loaded."""

    def __init__(self, folder: Path):
        self.folder = folder
        if not (folder / "pack.json").is_file():
            raise PackError(f"no pack in {folder}: run `topik pack` first")
        info = read(folder / "pack.json")
        self.title, self.type, self.scope = info["title"], info["type"], info["scope"]
        self.documents = info["documents"]
        self.booklets = [read(folder / d["booklet"]) for d in self.documents]
        self.files = {role: read(folder / name) for role, name in info["files"].items()}
        self.pictures = info["pictures"]
        self.audio = folder / info["audio"] if info["audio"] else None

    def groups(self) -> list[dict]:
        return [g for b in self.booklets for g in b["groups"]]

    def questions(self) -> list[tuple[str, dict, dict]]:
        """(skill, group, question)"""
        return [(layout.SKILL[g["area"]], g, q) for g in self.groups() for q in g["questions"]]


def spoken(lines: list[dict]) -> str:
    return "\n".join(f"{x['speaker']}: {x['text']}" if x.get("speaker") else x["text"]
                     for x in lines)


def transcripts(files: dict[str, dict]) -> dict[tuple[int, int], str]:
    """The listening script by the run of questions it is for; the script
    file wins over the solution book."""
    listening = layout.AREA["listening"]
    found: dict[tuple[int, int], str] = {}
    solution = files.get("solution") or {}
    for g in solution.get("groups") or []:
        if g["area"] == listening and g.get("transcript"):
            found[g["from"], g["to"]] = spoken(g["transcript"])
    for q in solution.get("questions") or []:
        if q["area"] == listening and q.get("transcript"):
            found[q["number"], q["number"]] = spoken(q["transcript"])
    for g in (files.get("script") or {}).get("groups") or []:
        if g["area"] != listening:
            continue
        parts: dict[tuple[int, int], list[str]] = {}
        for piece in g.get("audio") or []:
            run = piece.get("questions") or [g["from"], g["to"]]
            parts.setdefault((min(run), max(run)), []).append(spoken(piece["lines"]))
        found.update({run: "\n\n".join(texts) for run, texts in parts.items()})
    return found


def listening_units(exam_type: str, wanted: list[int],
                    scripts: dict[tuple[int, int], str]) -> list[dict]:
    """What a listening file is marked into, as on the server
    (audio-units.ts): TOPIK II always pairs from 21 on; TOPIK I pairs the
    questions that share one script."""
    units, rest = [], sorted(set(wanted))
    while rest:
        first = rest.pop(0)
        last = first
        if exam_type == "topik_2":
            if first > 20 and first % 2 and rest[:1] == [first + 1]:
                last = rest.pop(0)
        else:
            shared = max((b for a, b in scripts if a == first and b > a), default=first)
            while rest and rest[0] <= shared:
                last = rest.pop(0)
        script = scripts.get((first, last)) or "\n\n".join(
            text for (a, b), text in sorted(scripts.items()) if first <= a and b <= last)
        units.append({"from": first, "to": last, "transcript": script or None})
    return units


# ---------------------------------------------------------------- checking

def picture_options(q: dict) -> bool:
    options = q.get("options") or []
    return q.get("options_layout") == "images" or bool(options) and not any(options)


def needed_pictures(group: dict) -> list[dict]:
    """The pictures the server asks of a group (pictures.ts)."""
    shared = group["material_kind"] in VISUAL and group["from"] != group["to"]
    wanted = [{"what": "material", "group": [group["from"], group["to"]]}] if shared else []
    for q in group["questions"]:
        if picture_options(q):
            wanted.append({"what": "options", "number": q["number"]})
        elif not shared and (q["material_kind"] in VISUAL or group["material_kind"] in VISUAL):
            wanted.append({"what": "material", "number": q["number"]})
    return wanted


def box_group(box: dict, groups: list[dict]) -> dict | None:
    """The group a box belongs to: by its page too, as TOPIK II reading
    counts from 1 again."""
    target = box["target"]
    for g in groups:
        if not g["header_page"] <= box["page"] <= g["last_page"]:
            continue
        if target.get("group"):
            if list(target["group"]) == [g["from"], g["to"]]:
                return g
        elif any(q["number"] == target.get("number") for q in g["questions"]):
            return g
    return None


def answers(files: dict[str, dict]) -> tuple[dict, dict, dict]:
    """{(area, number): …} of the answer key, of the solution book's
    questions, and of its answer table."""
    key = {(r["area"], r["number"]): r for r in (files.get("answer_key") or {}).get("answers") or []}
    solution = files.get("solution") or {}
    shown = {(r["area"], r["number"]): r for r in solution.get("questions") or []}
    table = {(r["area"], r["number"]): r for r in solution.get("table") or []}
    return key, shown, table


class Problems(list):
    """{level, where, message}: an error stops `topik push`, a warning is to
    be looked at."""

    def error(self, where: str, message: str) -> None:
        self.append({"level": "error", "where": where, "message": message})

    def warning(self, where: str, message: str) -> None:
        self.append({"level": "warning", "where": where, "message": message})

    def errors(self) -> list[dict]:
        return [p for p in self if p["level"] == "error"]


def check(pack: Pack) -> Problems:
    found = Problems()
    check_numbers(pack, found)
    check_questions(pack, found)
    check_points(pack, found)
    check_pictures(pack, found)
    check_audio(pack, found)
    return found


def check_numbers(pack: Pack, found: Problems) -> None:
    have: dict[str, list[int]] = {skill: [] for skill in layout.SECTIONS[pack.type]}
    for document, booklet in zip(pack.documents, pack.booklets):
        for g in booklet["groups"]:
            where = f"{g['area']} [{g['from']}~{g['to']}]"
            skill = layout.SKILL[g["area"]]
            if skill not in have:
                found.error(where, f"{pack.type} has no such part")
                continue
            own = [q["number"] for q in g["questions"]]
            if own != list(range(g["from"], g["to"] + 1)):
                found.error(where, f"holds questions {layout.spans(own)}")
            if not 1 <= g["header_page"] <= g["last_page"] <= document["pages"]:
                found.error(where, f"pages {g['header_page']}-{g['last_page']}, but "
                                   f"{document['name']} has {document['pages']}")
            have[skill] += own
    if not any(have.values()):
        found.error("exam", "no question")
    for skill, own in have.items():
        area, valid = layout.AREA[skill], set(layout.numbers(pack.type, skill))
        twice = [n for n in set(own) if own.count(n) > 1]
        if twice:
            found.error(f"{area} {layout.spans(twice)}", "read twice")
        if set(own) - valid:
            found.error(f"{area} {layout.spans(list(set(own) - valid))}",
                        f"not a number of {pack.type}")
        if pack.scope == "full":
            missing = valid - set(own)
        else:
            # Learners get a question type whole.
            missing = {n for a, b, _ in layout.PATTERNS[pack.type][skill]
                       if set(range(a, b + 1)) & set(own) for n in range(a, b + 1)} - set(own)
        if missing:
            found.error(f"{area} {layout.spans(list(missing))}", "missing")


def check_questions(pack: Pack, found: Problems) -> None:
    key, shown, table = answers(pack.files)
    asked = {(g["area"], q["number"]) for _, g, q in pack.questions()}
    for role, where in strangers(pack.files, asked):
        found.error(where, f"in {role}, not in the exam: the server would make empty questions")
    for _, g, q in pack.questions():
        at = g["area"], q["number"]
        where = f"{at[0]} {at[1]}"
        given = {name: rows[at]["option"] for name, rows in
                 (("answer key", key), ("solution", shown), ("answer table", table))
                 if at in rows and rows[at].get("option")}
        if q["type"] in CHOICE:
            if len(q.get("options") or []) != 4:
                found.error(where, f"{len(q.get('options') or [])} options, not 4")
            elif not picture_options(q) and not all(q["options"]):
                found.error(where, "an option is empty")
            if not given:
                found.error(where, "no answer")
            elif len(set(given.values())) > 1:
                found.warning(where, "answers differ: "
                              + ", ".join(f"{k} {v}" for k, v in given.items()))
        else:
            field = "blanks" if q["type"] == "short_answer" else "model_answer"
            if not any((rows.get(at) or {}).get(field) for rows in (key, shown)):
                found.warning(where, f"no {field}: the exam cannot be published without")


def points_of(pack: Pack) -> dict[str, dict[int, int]]:
    """The points each question gets on the server, {skill: {number: points}}."""
    key, _, _ = answers(pack.files)
    points: dict[str, dict[int, int]] = {}
    for skill, g, q in pack.questions():
        if skill not in layout.SECTIONS[pack.type] or \
                q["number"] not in layout.numbers(pack.type, skill):
            continue
        given = (key.get((g["area"], q["number"])) or {}).get("points")
        for value in (given, q.get("points"), g.get("points_each"),
                      layout.default_points(pack.type, skill, q["number"])):
            if value is not None:
                points.setdefault(skill, {})[q["number"]] = value
                break
    return points


def check_points(pack: Pack, found: Problems) -> None:
    for skill, points in points_of(pack).items():
        whole = len(points) == len(layout.numbers(pack.type, skill))
        if whole and sum(points.values()) != layout.SECTION_POINTS:
            odd = [n for n, p in points.items()
                   if p != layout.default_points(pack.type, skill, n)]
            found.error(layout.AREA[skill],
                        f"points add up to {sum(points.values())}, not {layout.SECTION_POINTS}; "
                        f"unlike the usual ones: {layout.spans(odd)}")


def check_pictures(pack: Pack, found: Problems) -> None:
    for booklet in pack.booklets:
        by_group: dict[tuple, list[dict]] = {}
        for box in booklet["boxes"]:
            name = describe(box["target"])
            group = box_group(box, booklet["groups"])
            if not group:
                found.error(f"{name}, page {box['page']}", "picture of no question on that page")
                continue
            if box["target"] not in needed_pictures(group):
                found.error(f"{group['area']} {name}", "needs no picture: check material_kind "
                                                       "and options_layout")
                continue
            by_group.setdefault((group["area"], group["from"]), []).append(box)
            for problem in pack.pictures[box["file"]]["problems"]:
                level = found.warning if problem == "ink_at_edge" else found.error
                level(f"{group['area']} {name}" + (f" option {box['option']}" if box["option"] else ""),
                      f"picture {problem}: look at pictures/{box['file']}, "
                      f"box {box['box_2d']} on page {box['page']}")
        for g in booklet["groups"]:
            for target in needed_pictures(g):
                own = [b["option"] for b in by_group.get((g["area"], g["from"]), [])
                       if b["target"] == target]
                wanted = [1, 2, 3, 4] if target["what"] == "options" else [None]
                where = f"{g['area']} {describe(target)}"
                if not own:
                    found.error(where, "no picture")
                elif sorted(own, key=str) != wanted:
                    found.error(where, f"pictures {own}, expected {wanted}")


def describe(target: dict) -> str:
    if target.get("group"):
        return f"[{target['group'][0]}~{target['group'][1]}]"
    return str(target["number"])


def check_audio(pack: Pack, found: Problems) -> None:
    listening = [q["number"] for skill, _, q in pack.questions() if skill == "listening"]
    if not listening:
        if pack.audio:
            found.error("audio", "the exam has no listening question")
        return
    scripts = transcripts(pack.files)
    silent = [n for u in listening_units(pack.type, listening, scripts) if not u["transcript"]
              for n in range(u["from"], u["to"] + 1)]
    if silent:
        found.warning(f"{layout.AREA['listening']} {layout.spans(silent)}", "no script")
    if not pack.audio:
        found.warning("audio", "no listening file: the exam cannot be published without")
        return
    report = read(pack.audio / "report.json")
    marked = [n for m in report["marks"] for n in range(m["from"], m["to"] + 1)]
    if sorted(marked) != sorted(set(listening)):
        found.error("audio", f"checked for questions {layout.spans(marked) or 'none'}, the exam has "
                             f"{layout.spans(listening)}: run `topik audio` again")
    if report["verdict"] == "stop":
        for p in report["problems"]:
            found.error("audio", p)
    elif report["verdict"] == "listen":
        for m in report["marks"]:
            if not m["checked"]:
                found.warning(f"audio {layout.spans([m['from'], m['to']])}",
                              f"listen to this mark: {', '.join(m['reasons'])}")


def show(problems: Problems) -> None:
    for p in sorted(problems, key=lambda p: p["level"]):
        print(f"{p['level']}: {p['where']}: {p['message']}", file=sys.stderr)
