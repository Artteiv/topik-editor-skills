"""`topik push`: uploads a pack as one draft exam. No PDF is sent: the pages
go as pictures, to be read and thrown away by the server's text check, and
only the cut pictures and the listening file are kept there.

    text of the pages → pictures → draft exam → content → listening file → marks

Every step is written down next to the pack (push.json, media.json) before
the next one starts. After a lost connection or a refused file, correct the
pack and run the same command: what is up stays up, the exam is not made
twice. Standard library only, but for drawing the pages.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import exam_layout as layout
import pack as packs

MAX_FILES = 10  # of one import (StartImportDto.files)
WAIT_SECONDS = 5
# Pages sent together (BATCH_PAGES of the server). Its text reader takes few
# requests a minute, however many pages each has; when it has no room, wait.
PAGES_TOGETHER = 15
MAX_PICTURES = 27 * 1024 * 1024  # the server takes 28 MB; 15 scanned pages are about 21
PAGE_TRIES, PAGE_WAIT = 10, 20
# Marks of the server this close to ours are the same mark.
SAME_MARK_MS = 100


class PushError(Exception):
    """The upload stopped; the message says why and what to do."""


class PicturesGone(PushError):
    """Pictures sent earlier went with the draft they were in."""


class ApiError(SystemExit):
    """The API refused a request. Ends the command unless it is caught."""

    def __init__(self, status: int, text: str):
        super().__init__(1)
        self.status, self.text = status, text


class Store(dict):
    """A small JSON file, written after every change."""

    def __init__(self, path: Path):
        super().__init__(packs.read(path) if path.is_file() else {})
        self.path = path

    def save(self, **values) -> None:
        self.update(values)
        draft = self.path.with_suffix(".tmp")
        packs.write(draft, dict(self))
        draft.replace(self.path)


def say(text: str) -> None:
    print(text, file=sys.stderr)


def draw_pages(pdf: Path, sha256: str, numbers: list[int]) -> bytes:
    import pages
    if not pdf.is_file() or pages.sha256(pdf) != sha256:
        raise PushError(f"{pdf} is gone or changed: its pages are needed for the text check. "
                        "Put it back, or run `topik pack` again")
    return pages.pages_tiff(pdf, numbers)


def push(folder: Path, api, allow_duplicate: str | None = None, draw=draw_pages) -> dict:
    pack = packs.Pack(folder)
    problems = packs.check(pack)
    packs.show(problems)
    if problems.errors():
        raise PushError(f"{len(problems.errors())} errors in the pack: nothing sent")
    state, media = Store(folder.parent / "push.json"), Store(folder.parent / "media.json")
    if state.get("env", api.env) != api.env:
        raise PushError(f"this pack was sent to {state['env']}, not {api.env}: "
                        "use a copy of the folder for another server")
    state.save(env=api.env)

    refuse_duplicates(pack, api, state, allow_duplicate)
    send_pages(pack, api, draw)
    send_pictures(pack, api, media)
    exam = draft_exam(pack, api, state)
    try:
        job, sent = send_content(pack, api, state, media, exam["id"])
    except PicturesGone as e:
        say(f"{e}: sending them again")
        send_pictures(pack, api, media)
        job, sent = send_content(pack, api, state, media, exam["id"])
    marks = send_audio(pack, api, state, media, exam, again=sent) if pack.audio else None
    return {"exam": exam["id"], "title": pack.title, "env": api.env,
            "openFlags": sum(f["count"] for f in job.get("openFlags") or []),
            "import": job.get("summary"), "marks": marks}


def refuse_duplicates(pack, api, state: Store, reason: str | None) -> None:
    """The same questions of the same file must not be in the bank twice."""
    taken = []
    for document, booklet in zip(pack.documents, pack.booklets):
        mine: dict[str, set[int]] = {}
        for g in booklet["groups"]:
            mine.setdefault(layout.SKILL[g["area"]], set()).update(range(g["from"], g["to"] + 1))
        for exam in api.get(f"/v1/admin/source-documents/{document['sha256']}/patterns"):
            if exam["examId"] == (state.get("exam") or {}).get("id"):
                continue
            for key in exam["patternKeys"]:
                skill, numbers = layout.key_numbers(key)
                both = numbers & mine.get(skill, set())
                if both:
                    taken.append(f"{layout.AREA[skill]} {layout.spans(list(both))} of "
                                 f"{document['name']} is in \"{exam['title']}\" ({exam['examId']})")
    if not taken:
        return
    if not reason:
        raise PushError("\n".join([*taken, "already on the web: nothing sent. If the user wants "
                                           "them twice, add --allow-duplicate \"<why>\""]))
    for line in taken:
        say(f"{line}; sent again: {reason}")


def pages_needed(groups: list[dict], total: int) -> list[int]:
    """The pages the server compares the text of these groups with: theirs,
    and one before and after."""
    wanted = {p for g in groups for p in range(g["header_page"] - 1, g["last_page"] + 2)}
    return sorted(p for p in wanted if 1 <= p <= total)


def send_pages(pack, api, draw) -> None:
    for document, booklet in zip(pack.documents, pack.booklets):
        sha = document["sha256"]
        known = api.get(f"/v1/admin/source-documents/{sha}/pages")
        if not known["configured"]:
            say("the server checks no text: no page sent")
            return
        wanted = [p for p in pages_needed(booklet["groups"], document["pages"])
                  if p not in known["pages"]]
        while wanted:
            numbers = wanted[:PAGES_TOGETHER]
            while len(pictures := draw(Path(document["path"]), sha, numbers)) > MAX_PICTURES \
                    and len(numbers) > 1:
                numbers = numbers[:len(numbers) // 2]
            say(f"text of {document['name']}: pages {layout.spans(numbers)}")
            send_numbers(api, document, numbers, pictures)
            wanted = wanted[len(numbers):]


def send_numbers(api, document: dict, numbers: list[int], pictures: bytes) -> None:
    """Sent again while the text reader has no room: the same page twice is
    one page."""
    for left in reversed(range(PAGE_TRIES)):
        try:
            return api.put_pages(document, numbers, pictures)
        except ApiError as e:
            if e.status != 503:
                raise
            if not left:
                raise PushError(f"the server could not read the text of {document['name']} for "
                                f"{PAGE_TRIES * PAGE_WAIT // 60} minutes. Run the same command "
                                "later: it goes on from there") from e
            say(f"the text reader is busy, again in {PAGE_WAIT} s")
            time.sleep(PAGE_WAIT)


def send_pictures(pack, api, media: Store) -> None:
    todo = {name: p["sha256"] for name, p in pack.pictures.items() if p["sha256"] not in media}
    for i, (name, sha) in enumerate(todo.items(), 1):
        if sha in media:  # the same picture twice in one exam
            continue
        say(f"picture {i}/{len(todo)}")
        media.save(**{sha: api.upload(pack.folder / "pictures" / name)})


def draft_exam(pack, api, state: Store) -> dict:
    """The draft of this pack: the one made before, else a new one."""
    if state.get("exam"):
        try:
            exam = api.get(f"/v1/admin/exams/{state['exam']['id']}")
        except ApiError as e:
            if e.status != 404:
                raise
            say(f"exam {state['exam']['id']} is no longer on the web: making a new one")
            state.clear()
            state.save(env=api.env)
        else:
            if exam["status"] != "draft":
                raise PushError(f"exam {exam['id']} is {exam['status']}: only a draft takes content")
            return exam
    # A lost answer leaves the exam made and its id unknown: look for it.
    if state.get("creating") == pack.title:
        found = [e for e in api.get(f"/v1/admin/exams?per=50&q={api.quote(pack.title)}")
                 if (e["title"], e["type"], e["status"]) == (pack.title, pack.type, "draft")]
        if len(found) > 1:
            raise PushError(f"{len(found)} drafts are named \"{pack.title}\": delete the empty "
                            "ones on the web, then run this again")
        if found:
            state.save(exam={"id": found[0]["id"]}, creating=None)
            return draft_exam(pack, api, state)
    state.save(creating=pack.title)
    exam = api.send("POST", "/v1/admin/exams",
                    {"title": pack.title, "type": pack.type, "scope": pack.scope})
    state.save(exam={"id": exam["id"]}, creating=None)
    return exam


def import_file(entry: dict, pack, media: Store, versions: dict[str, str]) -> dict:
    """An entry of the pack as the API takes it: the pictures by their id."""
    result = entry["result"]
    if entry["role"] == "booklet":
        result = {**result, "boxes": [
            {**{k: v for k, v in box.items() if k != "file"},
             "media_id": media[pack.pictures[box["file"]]["sha256"]]}
            for box in result["boxes"]]}
    return {**entry, "result": result, "formatVersion": versions[entry["role"]]}


def send_content(pack, api, state: Store, media: Store, exam: str) -> tuple[dict, bool]:
    """(the last import, whether anything was sent now)"""
    entries = [{"role": "booklet", "result": booklet,
                "document": {k: document[k] for k in ("sha256", "name", "pages")}}
               for document, booklet in zip(pack.documents, pack.booklets)]
    entries += [{"role": role, "result": value} for role, value in pack.files.items()]
    versions = {f["kind"]: f["version"] for f in api.get("/v1/admin/imports/formats")}
    latest = f"/v1/admin/exams/{exam}/imports/latest"
    sent = False
    # Booklets come first in the list, so the rest never meets an empty exam.
    for part, start in enumerate(range(0, len(entries), MAX_FILES), 1):
        chunk, name = entries[start:start + MAX_FILES], f"import-{part}"
        content = hashlib.sha256(json.dumps(chunk, sort_keys=True).encode()).hexdigest()
        last = state.get(name) or {}
        if last.get("done"):
            if last["content"] != content:
                # The server never overwrites: it would only flag the differences.
                raise PushError(
                    f"the pack changed after its content went into exam {exam}: correct the exam "
                    "itself, or delete the draft (`topik delete-exam`) and run this again")
            continue
        now = api.get(latest)
        # Sent before, and the answer or the end of it was not seen: the
        # import that has appeared since is that one.
        seen = last.get("content") == content and now and now["id"] != last.get("before")
        if not seen or now["status"] == "failed":
            state.save(**{name: {"content": content, "before": now["id"] if now else None}})
            say(f"content: {len(chunk)} files")
            files = [import_file(e, pack, media, versions) for e in chunk]
            try:
                api.send("POST", f"/v1/admin/exams/{exam}/imports", {"files": files})
            except ApiError as e:
                if "no such media" not in e.text:
                    raise
                for picture in pack.pictures.values():
                    media.pop(picture["sha256"], None)
                media.save()
                raise PicturesGone("pictures sent earlier are no longer on the server") from e
        job = wait_import(api, latest)
        if job["status"] != "succeeded":
            raise PushError(f"import {job['id']} {job['status']}: {job.get('error')}")
        state.save(**{name: {"content": content, "done": job["id"]}})
        sent = True
    return api.get(latest), sent


def wait_import(api, path: str) -> dict:
    while (job := api.get(path))["status"] in ("queued", "running"):
        say(f"import {job['status']}")
        time.sleep(WAIT_SECONDS)
    return job


def send_audio(pack, api, state: Store, media: Store, exam: dict, again: bool) -> dict:
    """The listening file and what this machine heard in it; the server
    places the marks by the same rules, and they are compared with ours."""
    mp3 = pack.audio / "listening.mp3"
    sha = hashlib.sha256(mp3.read_bytes()).hexdigest()
    if sha not in media:
        say("listening file")
        media.save(**{sha: api.upload(mp3)})
    section = next(s["id"] for s in exam["sections"] if s["skill"] == "listening")
    base = f"/v1/admin/exams/{exam['id']}/sections/{section}"
    if state.get("audio") != sha or again:
        api.send("PUT", f"{base}/audio", {"audioMediaId": media[sha]})
        while (status := api.get(f"/v1/admin/media/{media[sha]}/audio-analysis")["status"]) \
                not in ("done", "failed"):
            say(f"listening file: analysis {status}")
            time.sleep(WAIT_SECONDS)
        if status == "failed":
            raise PushError("the server could not read the listening file: see its log")
        heard = packs.read(pack.audio / "heard.json")["transcription"]
        api.send("PUT", f"/v1/admin/audio-transcriptions/{media[sha]}",
                 {k: heard[k] for k in ("provider", "model", "words", "segments")})
        api.send("POST", f"{base}/audio-marks/auto", {"mediaId": media[sha]})
        state.save(audio=sha)
    units = api.get(f"{base}/audio-marks")["units"]
    ours = {m["from"]: m for m in packs.read(pack.audio / "report.json")["marks"]}
    return {"total": len(units),
            "to_listen": [layout.spans([u["from"], u["to"]]) for u in units
                          if u["status"] == "auto" and u["reasons"] or u["startMs"] is None],
            "unlike_ours": [layout.spans([u["from"], u["to"]]) for u in units
                            if not same_mark(u, ours.get(u["from"]))]}


def same_mark(theirs: dict, ours: dict | None) -> bool:
    if not ours or theirs["to"] != ours["to"]:
        return False
    if theirs["status"] == "manual":  # moved by a person since
        return True
    # No end: the unit plays until the next one starts.
    pairs = [(theirs[k], ours[k]) for k in ("startMs", "endMs") if theirs[k] is not None]
    return bool(pairs) and all(b is not None and abs(a - b) <= SAME_MARK_MS for a, b in pairs)
