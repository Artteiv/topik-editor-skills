#!/usr/bin/env python3
"""Vocabulary extraction of a TOPIK exam by the agent, for the
topik-vocab-extraction skill.

Python 3.10+, standard library only. Uses the environment, token and HTTP
client of the topik-exam-upload skill (installed beside this one).

Work files go to .topik-vocab/<examId>/ in the current folder, so a batch cut
off half way is taken up again with the same commands.

  start   <examId>                       open an agent run
  batch   <examId> [--limit N]           take the next units, print their text (pass 1)
  resolve <examId> <pass1.txt>           look the lemmas up, print what to decide (pass 2)
  submit  <examId> <pass2.txt>           send the batch
  finish  <examId>                       pick the words into the exam's draft set
  status  <examId>                       the run and the units left
  review  <examId>                       inspect picked words (p1..pN) & candidates (c1..cM)
  drop    <examId> <target> [<target>…]  remove unworthy words from the draft set
  add     <examId> [<target>…] [--file]  add missed words/phrases into the draft set
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "topik-exam-upload" / "scripts"))

TAGGED_POS = {"noun", "pronoun", "verb", "adjective", "adverb", "determiner", "interjection",
              "expression", "particle", "ending", "proper_noun", "number"}
# Never words to learn: the server drops them, nothing to decide.
SKIP_POS = {"particle", "ending", "proper_noun", "number"}
# Store parts of speech the tagging calls otherwise.
STORE_POS = {"dependent_noun": "noun", "numeral": "noun"}
CODE = re.compile(r"^w(\d+)(?:s(\d+))?$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


# ---------------------------------------------------------------- pure steps

def parse_pass1(text: str) -> tuple[list[dict], list[str]]:
    """Rows `form | lemma | pos | kw` under `## U<n>` headers."""
    rows, errors, unit = [], [], None
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if line.startswith("##"):
            unit = line.lstrip("#").strip()
            continue
        cells = [c.strip() for c in line.split("|")]
        if unit is None or len(cells) < 3 or not cells[0] or not cells[1]:
            errors.append(f"line {n}: expected `form | lemma | pos | kw` under a `## U<n>` header: {line}")
            continue
        if cells[2] not in TAGGED_POS:
            errors.append(f"line {n}: part of speech {cells[2]!r} is not one of {sorted(TAGGED_POS)}")
            continue
        rows.append({"id": f"r{len(rows) + 1}", "unit": unit, "form": cells[0], "lemma": cells[1],
                     "partOfSpeech": cells[2], "isKeyword": len(cells) > 3 and cells[3] == "kw"})
    return rows, errors


def uncovered(units: dict, rows: list[dict]) -> tuple[list[str], list[str]]:
    """Units of the batch with no row (refused: sent with no words, a short
    unit would be marked extracted with none), and words of the text with
    no row (a warning: the server counts them against the coverage)."""
    errors, gaps = [], []
    for key, unit in units.items():
        forms = {r["form"] for r in rows if r["unit"] == key}
        if not forms:
            errors.append(f"{key}: no rows in pass 1")
            continue
        left = [t for t in unit["tokens"] if t not in forms]
        if left:
            gaps.append(f"{key}: {' '.join(left)}")
    return errors, gaps


def candidates(row: dict, lookups: dict) -> tuple[str, list[dict]]:
    """What the row is decided among: (kind, store words). kind is check,
    choose, suggest, new or skip."""
    if row["partOfSpeech"] in SKIP_POS:
        return "skip", []
    found = lookups.get(row["lemma"], {"exact": [], "suggestions": []})
    exact = found["exact"]
    if exact:
        same = [w for w in exact if STORE_POS.get(w["partOfSpeech"], w["partOfSpeech"]) == row["partOfSpeech"]]
        pool = same or exact
        # One word with one sense is preselected, and still shown: the store
        # may lack the homonym the sentence uses (간장 "soy sauce", not "liver").
        if len(pool) == 1 and len(pool[0]["senses"]) == 1:
            return "check", pool
        return "choose", pool
    if found["suggestions"]:
        return "suggest", found["suggestions"]
    return "new", []


def plan_pass2(rows: list[dict], lookups: dict) -> dict[str, list[str]]:
    plan = {"check": [], "choose": [], "suggest": [], "new": [], "skip": []}
    for row in rows:
        plan[candidates(row, lookups)[0]].append(row["id"])
    return plan


def parse_answers(text: str) -> dict[str, tuple[str, str | None]]:
    """Lines `r<n> <code>[: meaning]`; code wNsM (a sense), wN (a new sense
    of that word) or new (not in the store)."""
    answers = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(r\d+)\s+(\S+?)\s*(?::\s*(.+))?$", line)
        if m:
            answers[m.group(1)] = (m.group(2), (m.group(3) or "").strip() or None)
    return answers


def apply_pass2(rows: list[dict], lookups: dict, plan: dict, answers: dict):
    """The tagged words by unit, the store words shown to the agent, and the
    rows still to decide."""
    words: dict[str, list[dict]] = {}
    offered: list[str] = []
    missing: list[str] = []
    for row in rows:
        kind, pool = candidates(row, lookups)
        for w in pool:
            if w["id"] not in offered:
                offered.append(w["id"])
        code, meaning = answers.get(row["id"], ("w1s1" if kind == "check" else None, None))
        tagged = {"form": row["form"], "lemma": row["lemma"], "partOfSpeech": row["partOfSpeech"],
                  "meaning": row["lemma"], "isKeyword": row["isKeyword"], "wordId": None, "senseId": None}
        if kind != "skip":
            m = CODE.match(code or "")
            word = pool[int(m.group(1)) - 1] if m and 0 < int(m.group(1)) <= len(pool) else None
            sense = (word["senses"][int(m.group(2)) - 1]
                     if word and m.group(2) and 0 < int(m.group(2)) <= len(word["senses"]) else None)
            if code == "new" and meaning:
                tagged["meaning"] = meaning
            elif word and sense:
                tagged.update(lemma=word["term"], wordId=word["id"], senseId=sense["id"], meaning=sense["meaning"])
            elif word and not m.group(2) and meaning:
                tagged.update(lemma=word["term"], wordId=word["id"], meaning=meaning)
            else:
                missing.append(row["id"])
                continue
        words.setdefault(row["unit"], []).append(tagged)
    return words, offered, missing


def render_pass2(rows: list[dict], lookups: dict, plan: dict, labels: dict) -> str:
    by_id = {r["id"]: r for r in rows}
    out = []

    def where(row):
        return f"{row['form']} ({labels.get(row['unit'], row['unit'])})"

    def senses(pool):
        return "\n".join(
            f"    w{i}s{j} {w['term']}#{w['homonymNo']} [{w['partOfSpeech']}]: {s['meaning']}"
            for i, w in enumerate(pool, 1) for j, s in enumerate(w["senses"], 1)
        ) or "    (the word has no sense yet: answer wN: meaning)"

    sections = [
        ("choose", "Choose the sense the sentence uses: `rN wNsM`; none fits: `rN wN: meaning`"),
        ("suggest", "Not in the store as written; near terms. Take one: `rN wNsM`; or keep the lemma: `rN new: meaning`"),
        ("new", "Not in the store: `rN new: short Vietnamese meaning`"),
        ("check", "Preselected (one word, one sense). Write a line only when the sentence means something else: `rN wN: meaning` (a new sense of that word)"),
    ]
    for kind, title in sections:
        if not plan[kind]:
            continue
        out.append(f"### {kind} ({len(plan[kind])})\n{title}\n")
        for rid in plan[kind]:
            row = by_id[rid]
            pool = candidates(row, lookups)[1]
            if kind == "check":
                w = pool[0]
                out.append(f"{rid} {where(row)} → {w['term']}#{w['homonymNo']}: {w['senses'][0]['meaning']}")
            elif kind == "new":
                out.append(f"{rid} {where(row)} → {row['lemma']} [{row['partOfSpeech']}]")
            else:
                out.append(f"{rid} {where(row)} → {row['lemma']} [{row['partOfSpeech']}]\n{senses(pool)}")
        out.append("")
    return "\n".join(out)


def index_review(review_data: dict) -> dict:
    """Validate `vocab-review` payload and assign short codes `p1..pN` (picked)
    and `c1..cM` (non-excluded candidates outside the set, sorted by score desc
    then first unit order)."""
    set_id = review_data.get("setId")
    if not set_id:
        raise ValueError("exam has no vocab set yet: run `finish` first")
    units = review_data.get("units") or []
    unextracted = [
        u.get("label") or u.get("questionId") or u.get("groupId") or f"U{idx + 1}"
        for idx, u in enumerate(units)
        if u.get("hasText") and not u.get("extracted")
    ]
    if unextracted:
        raise ValueError(
            f"exam still has {len(unextracted)} unextracted unit(s): "
            + ", ".join(str(x) for x in unextracted)
        )

    grouped: dict[str, dict] = {}
    first_order: dict[str, int] = {}
    for unit_idx, u in enumerate(units):
        label = u.get("label") or f"U{unit_idx + 1}"
        for w in u.get("words") or []:
            wid = w["wordId"]
            if wid not in grouped:
                first_order[wid] = unit_idx
                grouped[wid] = {
                    "wordId": wid,
                    "senseId": w.get("senseId"),
                    "term": w["term"],
                    "homonymNo": w.get("homonymNo") or 0,
                    "partOfSpeech": w.get("partOfSpeech"),
                    "meaning": w.get("meaning") or "",
                    "forms": list(w.get("forms") or []),
                    "aiSuggested": bool(w.get("aiSuggested")),
                    "isKeyword": bool(w.get("isKeyword")),
                    "grade": w.get("grade"),
                    "level": w.get("level"),
                    "examCount": w.get("examCount") or 0,
                    "score": w.get("score") or 0,
                    "excluded": w.get("excluded"),
                    "inSet": bool(w.get("inSet")),
                    "units": [label],
                }
            else:
                cur = grouped[wid]
                if label not in cur["units"]:
                    cur["units"].append(label)
                for f in w.get("forms") or []:
                    if f not in cur["forms"]:
                        cur["forms"].append(f)
                cur["score"] = max(cur["score"], w.get("score") or 0)
                cur["isKeyword"] = cur["isKeyword"] or bool(w.get("isKeyword"))
                cur["inSet"] = cur["inSet"] or bool(w.get("inSet"))
                if w.get("excluded") is None:
                    cur["excluded"] = None
                if cur["senseId"] is None and w.get("senseId"):
                    cur["senseId"] = w["senseId"]
                    cur["meaning"] = w.get("meaning") or cur["meaning"]

    picked_raw = [
        w for w in sorted(grouped.values(), key=lambda x: first_order[x["wordId"]])
        if w["inSet"]
    ]
    cands_raw = [
        w for w in sorted(
            grouped.values(),
            key=lambda x: (-x["score"], first_order[x["wordId"]]),
        )
        if not w["inSet"] and w["excluded"] is None
    ]
    picked = [{"code": f"p{i}", **w} for i, w in enumerate(picked_raw, 1)]
    cands = [{"code": f"c{i}", **w} for i, w in enumerate(cands_raw, 1)]
    return {
        "examId": review_data.get("examId"),
        "examType": review_data.get("examType"),
        "setId": set_id,
        "setStatus": review_data.get("setStatus"),
        "picked": picked,
        "candidates": cands,
    }


def _word_meta(w: dict, include_score: bool = False) -> str:
    tags = []
    if w.get("partOfSpeech"):
        tags.append(str(w["partOfSpeech"]))
    rank = "/".join(
        part for part in (
            f"L{w['level']}" if w.get("level") is not None else "",
            str(w["grade"]) if w.get("grade") else "",
        ) if part
    )
    if rank:
        tags.append(rank)
    if w.get("isKeyword"):
        tags.append("kw")
    if w.get("aiSuggested"):
        tags.append("ai")
    if include_score:
        tags.append(f"score={w.get('score')}")
    return ", ".join(tags)


def render_review(indexed: dict) -> str:
    """Format `Picked (p1..pN)` and `Candidates (c1..cM)` for single-pass agent review."""
    status = indexed.get("setStatus")
    lines = [
        f"# Exam {indexed.get('examId')} ({indexed.get('examType')}) — "
        f"set {indexed.get('setId')} [{status}]"
    ]
    if status != "draft":
        lines.append(f"# WARNING: set status is {status!r} (read-only: drop/add will be refused)")
    lines.append("")

    picked = indexed.get("picked") or []
    lines.append(f"### Picked ({len(picked)})")
    for w in picked:
        meta = _word_meta(w)
        where = ", ".join(w.get("units") or [])
        lines.append(
            f"{w['code']} {w['term']}#{w.get('homonymNo') or 0} [{meta}]: "
            f"{w.get('meaning') or ''} — {where}"
        )
    lines.append("")

    cands = indexed.get("candidates") or []
    lines.append(f"### Candidates ({len(cands)})")
    for w in cands:
        meta = _word_meta(w, include_score=True)
        where = ", ".join(w.get("units") or [])
        lines.append(
            f"{w['code']} {w['term']}#{w.get('homonymNo') or 0} [{meta}]: "
            f"{w.get('meaning') or ''} — {where}"
        )
    return "\n".join(lines)


def _assert_draft_set(indexed: dict) -> None:
    status = indexed.get("setStatus")
    if status != "draft":
        raise ValueError(
            f"vocab set {indexed.get('setId')} has status {status!r}: "
            "only a 'draft' set can be modified"
        )


def resolve_drop_targets(indexed: dict, targets: list[str]) -> list[dict]:
    """Resolve `pN` codes or raw `wordId` UUIDs into `{wordId, term}` entries."""
    _assert_draft_set(indexed)
    if not targets:
        raise ValueError("give at least one target to drop")
    by_code = {p["code"]: p for p in indexed.get("picked") or []}
    by_id = {p["wordId"]: p for p in indexed.get("picked") or []}
    resolved: list[dict] = []
    seen: set[str] = set()
    for raw in targets:
        t = raw.strip()
        if t in by_code:
            entry = {"wordId": by_code[t]["wordId"], "term": by_code[t]["term"]}
        elif t in by_id:
            entry = {"wordId": by_id[t]["wordId"], "term": by_id[t]["term"]}
        elif UUID_RE.match(t):
            entry = {"wordId": t, "term": t}
        else:
            raise ValueError(
                f"unknown drop target {t!r}: expected p1..p{len(by_code)} or a wordId UUID"
            )
        if entry["wordId"] not in seen:
            seen.add(entry["wordId"])
            resolved.append(entry)
    return resolved


def resolve_add_targets(
    indexed: dict,
    targets: list[str],
    extra_items: list[dict] | None = None,
) -> list[dict]:
    """Resolve `cN` candidate codes and `--file` items for `POST .../words/bulk`."""
    _assert_draft_set(indexed)
    by_code = {c["code"]: c for c in indexed.get("candidates") or []}
    items: list[dict] = []
    for raw in targets:
        t = raw.strip()
        if t not in by_code:
            raise ValueError(
                f"unknown candidate code {t!r}: expected c1..c{len(by_code)}"
            )
        c = by_code[t]
        item: dict = {"term": c["term"], "wordId": c["wordId"]}
        if c.get("senseId"):
            item["senseId"] = c["senseId"]
        items.append(item)
    for extra in extra_items or []:
        if not isinstance(extra, dict) or not (extra.get("term") or "").strip():
            raise ValueError("each item in --file must be an object with a non-empty 'term'")
        items.append(dict(extra))
    if not items:
        raise ValueError("give at least one candidate code or --file item to add")
    return items


def format_bulk_failures(results: list[dict]) -> list[str]:
    """Format `conflict` (with homonym/sense candidates) and `invalid` items
    from `POST /v1/admin/vocab-sets/:id/words/bulk`."""
    messages: list[str] = []
    for r in results or []:
        status = r.get("status")
        if status == "conflict":
            cand_lines = []
            for c in r.get("candidates") or []:
                senses = "; ".join(
                    f"{s['id']}: {s.get('meaning') or ''}"
                    for s in (c.get("senses") or [])
                ) or "(no senses)"
                cand_lines.append(
                    f"  wordId={c['id']} {c.get('term')}#{c.get('homonymNo') or 0} "
                    f"[{c.get('partOfSpeech') or '?'}] -> {senses}"
                )
            detail = "\n".join(cand_lines) or "  (no candidate details)"
            messages.append(
                f"{r.get('term')}: conflict — retry via --file with exact wordId + senseId:\n{detail}"
            )
        elif status == "invalid":
            messages.append(f"{r.get('term')}: invalid ({r.get('error') or 'unknown error'})")
    return messages


# ---------------------------------------------------------------- commands

def api():
    import topik  # the upload skill's client: environment, token, HTTP
    return topik


def work_dir(exam_id: str) -> Path:
    path = Path(".topik-vocab") / exam_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path: Path):
    if not path.exists():
        sys.exit(f"{path} missing: run the earlier step first")
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def base(exam_id: str) -> str:
    return f"/v1/admin/exams/{exam_id}/vocab-extraction"


def cmd_start(a):
    t = api()
    run = t.data(t.request("POST", f"{base(a.exam)}/agent-runs"))
    write_json(work_dir(a.exam) / "run.json", run)
    t.out(run)


def cmd_batch(a):
    t = api()
    got = t.data(t.request("GET", f"{base(a.exam)}/units?limit={a.limit}"))
    units = {f"U{i}": u for i, u in enumerate(got["units"], 1)}
    write_json(work_dir(a.exam) / "batch.json", units)
    print(f"# {len(units)} units of {got['remaining']} left\n")
    for key, u in units.items():
        print(f"## {key} {u['label']}")
        for part in u["parts"]:
            print(f"[{part['label']}] {part['text']}")
        print(f"words: {' '.join(u['tokens'])}")
        if u.get("glossary"):
            print("booklet: " + "; ".join(f"{g['term']}: {g['meaning']}" for g in u["glossary"]))
        print()


def cmd_resolve(a):
    t = api()
    d = work_dir(a.exam)
    units = read_json(d / "batch.json")
    rows, errors = parse_pass1(Path(a.file).read_text(encoding="utf-8"))
    unknown = sorted({r["unit"] for r in rows} - set(units))
    if unknown:
        errors.append(f"units not in the batch: {', '.join(unknown)}")
    missing, gaps = uncovered(units, rows)
    errors += missing
    if errors:
        sys.exit("\n".join(errors))
    if gaps:
        print("# words of the text with no row (add them to pass1.txt and resolve again, unless left out on purpose):", file=sys.stderr)
        print("\n".join(gaps), file=sys.stderr)
    items = {}
    for r in rows:
        if r["partOfSpeech"] not in SKIP_POS:
            items.setdefault(r["lemma"], {"lemma": r["lemma"], "form": r["form"]})
    lookups = {}
    batch = list(items.values())
    for i in range(0, len(batch), 500):
        lookups.update(t.data(t.request("POST", "/v1/admin/vocab-extraction/lookups",
                                        {"items": batch[i:i + 500]}))["results"])
    plan = plan_pass2(rows, lookups)
    write_json(d / "pass1.json", {"rows": rows, "lookups": lookups, "plan": plan})
    labels = {k: u["label"] for k, u in units.items()}
    print(render_pass2(rows, lookups, plan, labels))


def cmd_submit(a):
    t = api()
    d = work_dir(a.exam)
    units = read_json(d / "batch.json")
    p1 = read_json(d / "pass1.json")
    run = read_json(d / "run.json")
    answers = parse_answers(Path(a.file).read_text(encoding="utf-8"))
    words, offered, missing = apply_pass2(p1["rows"], p1["lookups"], p1["plan"], answers)
    if missing:
        sys.exit(f"rows still to decide: {' '.join(missing)}")
    body = {
        "offeredWordIds": offered,
        "units": [{"kind": u["kind"], "id": u["id"], "textHash": u["textHash"], "words": words.get(key, [])}
                  for key, u in units.items()],
    }
    res = t.data(t.request("POST", f"{base(a.exam)}/agent-runs/{run['id']}/units", body))
    labels = {u["id"]: f"{key} {u['label']}" for key, u in units.items()}
    for r in res["results"]:
        note = f" {r.get('forms')} forms" if r["status"] == "written" else f" {r.get('reason') or ''}"
        print(f"{labels.get(r['id'], r['id'])}: {r['status']}{note}")


def cmd_finish(a):
    t = api()
    run = read_json(work_dir(a.exam) / "run.json")
    t.out(t.data(t.request("POST", f"{base(a.exam)}/agent-runs/{run['id']}/finish")))


def cmd_status(a):
    t = api()
    latest = t.data(t.request("GET", base(a.exam)))
    left = t.data(t.request("GET", f"{base(a.exam)}/units?limit=1"))["remaining"]
    t.out({"run": latest.get("job"), "unitsLeft": left})


def load_indexed_review(exam_id: str, refresh: bool = False) -> dict:
    path = work_dir(exam_id) / "review.json"
    if refresh or not path.exists():
        t = api()
        raw = t.data(t.request("GET", f"/v1/admin/exams/{exam_id}/vocab-review"))
        write_json(path, raw)
    else:
        raw = read_json(path)
    try:
        return index_review(raw)
    except ValueError as e:
        sys.exit(str(e))


def cmd_review(a):
    indexed = load_indexed_review(a.exam, refresh=True)
    print(render_review(indexed))


def cmd_drop(a):
    indexed = load_indexed_review(a.exam, refresh=False)
    try:
        resolved = resolve_drop_targets(indexed, a.targets)
    except ValueError as e:
        sys.exit(str(e))
    t = api()
    set_id = indexed["setId"]
    for item in resolved:
        t.request("DELETE", f"/v1/admin/vocab-sets/{set_id}/words/{item['wordId']}")
    t.out({"setId": set_id, "dropped": resolved})


def cmd_add(a):
    indexed = load_indexed_review(a.exam, refresh=False)
    extra_items: list[dict] = []
    if a.file:
        try:
            loaded = json.loads(Path(a.file).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as e:
            sys.exit(f"{a.file}: {e}")
        extra_items = loaded.get("items") if isinstance(loaded, dict) else loaded
        if not isinstance(extra_items, list):
            sys.exit(f"{a.file}: expected a JSON list of word items or {{\"items\": [...]}}")
    try:
        items = resolve_add_targets(indexed, a.targets or [], extra_items)
    except ValueError as e:
        sys.exit(str(e))
    t = api()
    set_id = indexed["setId"]
    res = t.data(t.request("POST", f"/v1/admin/vocab-sets/{set_id}/words/bulk", {"items": items}))
    results = res.get("results") or []
    added = [
        {"status": r.get("status"), "term": r.get("term"), "wordId": (r.get("word") or {}).get("id")}
        for r in results if r.get("status") in ("created", "linked")
    ]
    failures = format_bulk_failures(results)
    if failures:
        if added:
            t.out({"setId": set_id, "added": added})
        print("\n".join(failures), file=sys.stderr)
        sys.exit(1)
    t.out({"setId": set_id, "added": added})


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(required=True)
    for name, fn, extra in [
        ("start", cmd_start, []), ("finish", cmd_finish, []), ("status", cmd_status, []),
        ("batch", cmd_batch, [(["--limit"], {"type": int, "default": 35})]),
        ("resolve", cmd_resolve, [(["file"], {})]), ("submit", cmd_submit, [(["file"], {})]),
        ("review", cmd_review, []),
        ("drop", cmd_drop, [(["targets"], {"nargs": "+"})]),
        ("add", cmd_add, [
            (["targets"], {"nargs": "*"}),
            (["--file"], {"help": "JSON file with extra items for bulk add"}),
        ]),
    ]:
        sp = sub.add_parser(name)
        sp.add_argument("exam")
        for args, kwargs in extra:
            sp.add_argument(*args, **kwargs)
        sp.set_defaults(fn=fn)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
