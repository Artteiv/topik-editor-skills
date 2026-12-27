#!/usr/bin/env python3
"""Command-line client of the TOPIK exam API for the topik-exam-upload skill.

Python 3.10+. This file needs the standard library only; the commands of
IN_ENV (pages, pictures, audio) run with the Python `topik setup` builds
(local_env.py). Talks to one environment: local, dev or
production. The exam folder's .upload/env (written by `topik use`) picks it,
else TOPIK_ENV, else dev. Each has its own token, TOPIK_API_TOKEN_<ENV>, read
from the environment or from ~/.config/topik/agent.env (written by the
installer) when the agent's shell did not load it; never prints the token.
The API address comes from the environment's web (/api-config.json), else
TOPIK_API_URL_<ENV>; local defaults to http://localhost:3847.

Every call that writes (POST, PUT, PATCH, DELETE) is appended to the upload
log (method, path, status, no body): the file in TOPIK_UPLOAD_LOG, else
upload-log.md in the current folder when it exists. The exam folder keeps a
trace of what the agent did even when the agent forgets to write it down.

Run `python3 topik.py -h` for the commands. Output is JSON on stdout; errors
go to stderr with the API's message, exit code 1.
"""

from __future__ import annotations  # str | None on the Python 3.9 of macOS

import argparse
import datetime as dt
import functools
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import exam_layout
import local_env
import pack
import push

# Page share (of 1000) kept around a crop box: about one line above and below.
CROP_PAD = 30
AREA, SKILL = exam_layout.AREA, exam_layout.SKILL
MARKS = "①②③④"


# ---------------------------------------------------------------- HTTP

ENV_FILE = Path.home() / ".config" / "topik" / "agent.env"
ENVS = ("local", "dev", "production")
# A web's address never changes; its API's can. Every web build publishes the
# API it talks to at /api-config.json. local has no web build to ask, and
# production has no domain yet: TOPIK_WEB_URL_PRODUCTION sets it.
WEB_URLS = {"dev": "https://topik-web.artteiv.workers.dev"}
API_URLS = {"local": "http://localhost:3847"}
# Pins an exam folder to one environment, so an upload never mixes two
PIN_FILE = Path(".upload") / "env"
PACK_FOLDER = Path(".upload") / "pack"
_base: str | None = None


def load_env_file() -> None:
    """Fill TOPIK_* variables missing from the environment from ENV_FILE.

    The installer writes `export NAME='value'` lines there; agent apps that
    start commands without the user's shell profile never see them otherwise.
    """
    if not ENV_FILE.is_file():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"\s*(?:export\s+)?(TOPIK_\w+)=(['\"]?)(.*)\2\s*", line)
        if m and not os.environ.get(m[1]):
            os.environ[m[1]] = m[3]


def log_target() -> str | None:
    """The upload log: TOPIK_UPLOAD_LOG, else ./upload-log.md when it exists.

    Each agent command runs in a fresh shell, so an exported variable is lost;
    running the commands from the exam folder is enough.
    """
    target = os.environ.get("TOPIK_UPLOAD_LOG")
    if target:
        return target
    return "upload-log.md" if Path("upload-log.md").is_file() else None


def per_env(name: str, env: str) -> str:
    return os.environ.get(f"{name}_{env.upper()}", "").rstrip("/")


def target_env() -> str:
    load_env_file()
    pinned = PIN_FILE.read_text().strip() if PIN_FILE.is_file() else ""
    env = pinned or os.environ.get("TOPIK_ENV") or "dev"
    if env not in ENVS:
        sys.exit(f"unknown environment {env!r}: one of {', '.join(ENVS)}")
    return env


def token() -> str:
    env = target_env()
    # TOPIK_API_TOKEN: the one token of installs before environments existed
    value = (os.environ.get(f"TOPIK_API_TOKEN_{env.upper()}")
             or os.environ.get("TOPIK_API_TOKEN"))
    if not value:
        sys.exit(f"no token for {env}: set TOPIK_API_TOKEN_{env.upper()} "
                 "(run the installer again)")
    return value


def published_api_url(env: str) -> str | None:
    web = per_env("TOPIK_WEB_URL", env) or WEB_URLS.get(env, "")
    if not web:
        return None
    try:
        # Cloudflare answers 403 to urllib's default User-Agent
        req = urllib.request.Request(
            web + "/api-config.json",
            headers={"User-Agent": "topik-exam-upload"})
        with urllib.request.urlopen(req, timeout=20) as r:
            url = json.loads(r.read()).get("api_url") or ""
    # A web build without the file answers with index.html: not JSON
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        print(f"cannot read {web}/api-config.json: {e}", file=sys.stderr)
        return None
    return url.rstrip("/") or None


def base() -> str:
    """The API the environment's web publishes; TOPIK_API_URL_<ENV> only when
    there is no web to read, so a stale address never wins."""
    global _base
    if _base is None:
        env = target_env()
        token()
        _base = (published_api_url(env) or per_env("TOPIK_API_URL", env)
                 or API_URLS.get(env, ""))
        if not _base:
            sys.exit(f"no API address for {env}: set TOPIK_WEB_URL_"
                     f"{env.upper()} or TOPIK_API_URL_{env.upper()}")
        print(f"[{env}] {_base}", file=sys.stderr)
    return _base


def switch_base() -> bool:
    """After the API stops answering: move to the API the web now publishes.
    False when the web publishes the same address, or nothing."""
    global _base
    url = published_api_url(target_env())
    if not url or url == _base:
        return False
    print(f"API moved: {_base} -> {url} (from the web's api-config.json)",
          file=sys.stderr)
    _base = url
    return True


def log_write(method: str, path: str, status) -> None:
    target = log_target()
    if not target or method == "GET":
        return
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(target, "a", encoding="utf-8") as f:
        f.write(f"- {stamp} `{method} {path}` → {status}\n")


def request(method: str, path: str, body=None, raw: bytes | None = None,
            content_type: str | None = None, auth: bool = True,
            want_bytes: bool = False):
    absolute = path.startswith("http")
    switched = False
    if not absolute:
        base()  # loads the token from ENV_FILE before the header needs it
    headers = {}
    if auth:
        headers["Authorization"] = "Bearer " + token()
    data = raw
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode()
        headers["Content-Type"] = "application/json"
    elif content_type:
        headers["Content-Type"] = content_type
    for attempt in range(5):
        url = path if absolute else base() + path
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                payload = r.read()
                log_write(method, path, r.status)
                if want_bytes:
                    return payload
                return json.loads(payload) if payload else None
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            if e.code == 429 and attempt < 4:
                wait = int(e.headers.get("Retry-After") or 30)
                print(f"429, waiting {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            # A write may have happened before a 5xx: sending it again could
            # create a second exam or import, so only reads are retried.
            if e.code >= 500 and method == "GET" and attempt < 2:
                time.sleep(5)
                continue
            log_write(method, path, e.code)
            print(f"{method} {path} -> {e.code}: {text[:2000]}",
                  file=sys.stderr)
            raise push.ApiError(e.code, text)
        except urllib.error.URLError as e:
            if method == "GET" and attempt < 2:
                time.sleep(5)
                continue
            # Unreachable: the address may be stale. Only a read moves on its
            # own; a write may have landed, and the next command reads the
            # new address anyway.
            if (method == "GET" and not absolute and not switched
                    and switch_base()):
                switched = True
                continue
            env = target_env()
            hint = (f". The web publishes {published_api_url(env) or 'nothing'}"
                    if per_env("TOPIK_WEB_URL", env) or env in WEB_URLS else "")
            sys.exit(f"{method} {url}: {e.reason}{hint}")


def data(resp):
    return resp.get("data", resp) if isinstance(resp, dict) else resp


def out(value) -> None:
    json.dump(value, sys.stdout, ensure_ascii=False, indent=1)
    print()


# ---------------------------------------------------------------- exam text

def picture_text(media) -> str | None:
    return (media or {}).get("text") or None


def question_text(q: dict) -> str:
    """The question as a reader meets it on the page, one block of text."""
    g = q.get("group") or {}
    parts = [g.get("instruction"), g.get("example"), g.get("passageText"),
             picture_text(g.get("imageMedia")), q.get("passageText"),
             picture_text(q.get("imageMedia")), q.get("givenSentence"),
             *(q.get("labeledItems") or []), q.get("prompt")]
    for o in sorted(q.get("options") or [], key=lambda o: o["position"]):
        text = o.get("text") or picture_text(o.get("media")) or ""
        parts.append(f"{MARKS[o['position'] - 1]} {text}")
    return "\n".join(p for p in parts if p)


def slot_number(exam: dict, section: dict, item: dict) -> int:
    """Printed number of a slot, from its order in the section."""
    first = exam_layout.SECTIONS[exam["type"]][section["skill"]][0]
    return first + item["order"] - 1


def exam_questions(exam: dict) -> list[dict]:
    rows = []
    for section in exam["sections"]:
        for item in sorted(section["items"], key=lambda i: i["order"]):
            q = item.get("question")
            if not q:
                continue
            g = q.get("group") or {}
            rows.append({
                "area": AREA[section["skill"]],
                "number": q.get("sourceNumber") or slot_number(exam, section, item),
                "question_id": q["id"],
                "group_id": q.get("groupId"),
                "pages": [g.get("sourcePageFrom"), g.get("sourcePageTo")],
                "status": q.get("status"),
                "text": question_text(q),
            })
    return rows


def norm(text: str | None) -> str:
    """Words only: no whitespace, punctuation, option marks, markup, points."""
    t = text or ""
    t = re.sub(r"</?(u|b|i|strong|em)>", "", t).replace("**", "")
    t = re.sub(r"\((각\s*)?\d+\s*점\)", "", t)
    t = re.sub(r"^\s*※?\s*\[\d+\s*[~～∼]\s*\d+\]", "", t)
    t = re.sub(r"[①②③④]|<?보기>?|〈보기〉", "", t)
    return re.sub(r"[^\w㉠㉡㉢㉣()%~]", "", t)


# ---------------------------------------------------------------- commands

def cmd_whoami(a):
    me = data(request("GET", "/v1/auth/me"))
    out({"env": target_env(), "api": base(), **me})


def cmd_setup(a):
    local_env.setup()
    cmd_doctor(a)


def cmd_doctor(a):
    lacking = local_env.missing()
    out({"ok": not lacking, "missing": lacking, "folder": str(local_env.home())})
    if lacking:
        print(local_env.SETUP_HINT, file=sys.stderr)
        sys.exit(1)


def cmd_use(a):
    pinned = PIN_FILE.read_text().strip() if PIN_FILE.is_file() else ""
    if pinned and pinned != a.env:
        sys.exit(f"this folder is pinned to {pinned}: its upload is there. "
                 f"Use another folder for {a.env}.")
    PIN_FILE.parent.mkdir(exist_ok=True)
    PIN_FILE.write_text(a.env + "\n")
    cmd_whoami(a)


def cmd_find_exam(a):
    resp = request("GET", "/v1/admin/exams?per=50&q="
                   + urllib.request.quote(a.title))
    out([{k: e[k] for k in ("id", "title", "type", "status")}
         for e in data(resp)])


def cmd_create_exam(a):
    e = data(request("POST", "/v1/admin/exams",
                     {"title": a.title, "type": a.type,
                      "scope": "partial" if a.partial else "full"}))
    out({"id": e["id"], "title": e["title"],
         "sections": [{"id": s["id"], "skill": s["skill"]}
                      for s in e.get("sections") or []]})


def cmd_delete_exam(a):
    """A draft this token created; the server refuses any other exam."""
    request("DELETE", f"/v1/admin/exams/{a.exam}")
    out({"deleted": a.exam})


def cmd_upload(a):
    m = upload(Path(a.file))
    out({"id": m["id"], "kind": m["kind"], "originalName": m["originalName"],
         "size": m.get("size")})


def upload(path: Path) -> dict:
    """Start, PUT the file to the signed storage URL, complete: as the web does."""
    size = path.stat().st_size
    start = data(request("POST", "/v1/media/uploads",
                         {"fileName": path.name, "size": size}))
    # Sent outside request(): the signed URL is a credential, kept out of the
    # upload log and of error output. Streamed, so a 200 MB mp3 stays on disk.
    with path.open("rb") as f:
        put = urllib.request.Request(
            start["url"], data=f, method="PUT",
            headers={"Content-Length": str(size),
                     "Content-Type": "application/octet-stream"})
        try:
            with urllib.request.urlopen(put, timeout=600) as r:
                status = r.status
        except urllib.error.HTTPError as e:
            status = e.code
        except urllib.error.URLError as e:
            sys.exit(f"PUT {path.name} to storage: {e.reason}")
    log_write("PUT", f"storage upload {start['uploadId']}", status)
    if status >= 300:
        sys.exit(f"PUT {path.name} to storage -> {status}")
    return data(request("POST", f"/v1/media/uploads/{start['uploadId']}/complete",
                        {"fileName": path.name}))


def form(fields: dict, name: str, content: bytes) -> tuple[bytes, str]:
    """A multipart body with one file, and its content type."""
    edge = uuid.uuid4().hex
    parts = [f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in fields.items()]
    parts.append(f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                 "Content-Type: application/octet-stream\r\n\r\n".encode() + content
                 + f"\r\n--{edge}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={edge}"


class Api:
    """What push.py needs of the web."""

    def __init__(self):
        self.env = target_env()

    quote = staticmethod(urllib.request.quote)

    def get(self, path: str):
        return data(request("GET", path))

    def send(self, method: str, path: str, body: dict):
        return data(request(method, path, body))

    def upload(self, path: Path) -> str:
        return upload(path)["id"]

    def put_page(self, sha256: str, page: int, name: str, pages: int, png: bytes) -> None:
        body, kind = form({"name": name, "pages": pages}, f"page-{page}.png", png)
        request("PUT", f"/v1/admin/source-documents/{sha256}/pages/{page}", raw=body,
                content_type=kind)


def cmd_push(a):
    """The pack, as one draft exam. Run it again after a failure: it goes on."""
    out(push.push(Path(a.out), Api(), a.allow_duplicate))


JSON_ROLES = ("booklet", "answer_key", "script", "solution")


def import_formats() -> list[dict]:
    return data(request("GET", "/v1/admin/imports/formats"))


def cmd_formats(a):
    """Save the prompt and JSON Schema of each kind the agent writes."""
    folder = Path(a.out)
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for f in import_formats():
        prompt = folder / f"{f['kind']}.prompt.md"
        schema = folder / f"{f['kind']}.schema.json"
        prompt.write_text(f["prompt"], encoding="utf-8")
        schema.write_text(json.dumps(f["schema"], ensure_ascii=False, indent=1),
                          encoding="utf-8")
        rows.append({"kind": f["kind"], "version": f["version"],
                     "prompt": str(prompt), "schema": str(schema)})
    out(rows)


MAX_IMPORT_FILES = 10  # the API's StartImportDto.files


def read_json(path: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as e:
        sys.exit(f"{path}: {e.strerror}")
    except json.JSONDecodeError as e:
        sys.exit(f"{path}: not JSON, line {e.lineno} column {e.colno}: {e.msg}")


def cmd_import(a):
    jsons = [j.partition(":")[::2] for j in a.json or []]
    for role, path in jsons:
        if role not in JSON_ROLES or not path:
            sys.exit(f"--json takes ROLE:FILE, ROLE one of {', '.join(JSON_ROLES)}")
    json_booklets = sum(role == "booklet" for role, _ in jsons)
    json_booklet = json_booklets > 0
    pdfs = [a.solution, a.answer_key, a.script]
    if json_booklets > 1:
        sys.exit("one booklet JSON per import: put the groups in one file or send twice")
    if a.attach and (not a.booklet or json_booklet or jsons or any(pdfs)):
        sys.exit("--attach goes alone: only --booklet <id>, no JSON or other PDF")
    if json_booklet and not a.booklet:
        sys.exit("a booklet JSON needs --booklet <attached booklet PDF id>")
    if a.booklet and not a.attach and not json_booklet and jsons and not a.model_read:
        sys.exit("--booklet goes with --attach or with --json booklet:FILE; "
                 "a solution, answer key or script JSON needs no --booklet")
    # A PDF without the JSON of what it says is read by the web with Gemini.
    model_read = any(pdfs) or (a.booklet and not a.attach and not json_booklet)
    if model_read and not a.model_read:
        sys.exit("this sends a PDF for the web to read with Gemini (paid): send "
                 "the JSON you read instead (--json ROLE:FILE), or add "
                 "--model-read only if the user allowed it")
    files = []
    # The booklet PDF of a booklet JSON is the one the JSON points at, not a
    # PDF for the web model to read.
    for role, media in (("booklet", None if json_booklet else a.booklet),
                        ("solution", a.solution), ("answer_key", a.answer_key),
                        ("script", a.script)):
        if not media:
            continue
        entry = {"role": role, "mediaId": media}
        if role == "booklet" and a.attach:
            entry["read"] = False
        files.append(entry)
    if len(files) + len(jsons) > MAX_IMPORT_FILES:
        sys.exit(f"at most {MAX_IMPORT_FILES} files per import: send the rest "
                 "after `topik job <exam> --wait`")
    results = [read_json(path) for _, path in jsons]
    versions = {f["kind"]: f["version"] for f in import_formats()} if jsons else {}
    for (role, path), result in zip(jsons, results):
        entry = {"role": role, "result": result, "formatVersion": versions[role]}
        if role == "booklet":
            entry["mediaId"] = a.booklet
        files.append(entry)
    if not files:
        sys.exit("give at least one file")
    out(data(request("POST", f"/v1/admin/exams/{a.exam}/imports",
                     {"files": files})))


def job_summary(j: dict) -> dict:
    return {
        "id": j["id"], "status": j["status"], "error": j["error"],
        "files": [(f["role"], f["contentSource"], f["originalName"])
                  for f in j["files"]],
        "reads": [{k: r[k] for k in ("role", "readNo", "mode", "status",
                                     "expectedQuestions", "doneQuestions",
                                     "error", "report")}
                  for r in j["reads"]],
        "summary": j["summary"],
        "openFlags": sum(f["count"] for f in j.get("openFlags") or []),
    }


def cmd_job(a):
    while True:
        j = data(request("GET", f"/v1/admin/exams/{a.exam}/imports/latest"))
        if not j:
            sys.exit("no import yet")
        if not a.wait or j["status"] not in ("queued", "running"):
            break
        done = [(r["role"], r["readNo"], r["doneQuestions"]) for r in j["reads"]]
        print(f"{j['status']} {done}", file=sys.stderr)
        time.sleep(20)
    out(job_summary(j))


def listening_section(exam_id: str) -> str:
    e = data(request("GET", f"/v1/admin/exams/{exam_id}"))
    return next(s["id"] for s in e["sections"] if s["skill"] == "listening")


AUDIO_EXTS = {".mp3", ".wav", ".wma", ".m4a", ".aac", ".ogg", ".flac"}
PCM_RATE = 44100
PCM_CHANNELS = 2
PCM_BYTES_PER_SEC = PCM_RATE * PCM_CHANNELS * 2  # s16le


def find_ffmpeg() -> str:
    env_bin = os.environ.get("TOPIK_FFMPEG")
    if env_bin and Path(env_bin).is_file():
        return env_bin
    found = shutil.which("ffmpeg")
    if found:
        return found
    # Fallback to the workspace's ffmpeg-static binary when running inside topik/
    for origin in (Path.cwd().resolve(), Path(__file__).resolve().parent):
        for parent in (origin, *origin.parents):
            candidate = parent / "topik-api" / "node_modules" / "ffmpeg-static" / "ffmpeg"
            if candidate.is_file():
                return str(candidate)
    sys.exit("ffmpeg not found: install ffmpeg (e.g. brew install ffmpeg) or set TOPIK_FFMPEG")


def natural_key(path: Path) -> list:
    return [(0, int(p)) if p.isdigit() else (1, p.lower())
            for p in re.split(r"(\d+)", path.name) if p]


def infer_has_intro(files: list[Path], intro_flag: bool | None) -> bool:
    if intro_flag is not None:
        return intro_flag
    n = len(files)
    if n in (31, 51):
        return True
    if n in (30, 50):
        return False
    first_nums = re.findall(r"\d+", files[0].stem)
    if first_nums and int(first_nums[-1]) == 0:
        return True
    sys.exit(f"cannot tell whether {n} tracks start with an intro track: "
             "pass --intro or --no-intro")


def cmd_merge_audio(a):
    folder = Path(a.folder)
    if not folder.is_dir():
        sys.exit(f"folder not found: {folder}")
    files = sorted(
        (p for p in folder.iterdir()
         if p.is_file() and not p.name.startswith(".")
         and p.suffix.lower() in AUDIO_EXTS),
        key=natural_key,
    )
    if len(files) < 2:
        sys.exit(f"need at least 2 audio files in {folder}, found {len(files)}")
    has_intro = infer_has_intro(files, a.intro)
    ffmpeg = find_ffmpeg()

    out_mp3 = Path(a.out)
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    marks_path = Path(a.marks)
    marks_path.parent.mkdir(parents=True, exist_ok=True)

    enc = subprocess.Popen(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
         "-f", "s16le", "-ar", str(PCM_RATE), "-ac", str(PCM_CHANNELS), "-i", "pipe:0",
         "-c:a", "libmp3lame", "-b:a", "128k", "-write_xing", "0", str(out_mp3)],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert enc.stdin is not None and enc.stderr is not None

    tracks = []
    total_bytes = 0
    try:
        for idx, track_file in enumerate(files):
            start_bytes = total_bytes
            dec = subprocess.Popen(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(track_file),
                 "-f", "s16le", "-ar", str(PCM_RATE), "-ac", str(PCM_CHANNELS), "pipe:1"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            assert dec.stdout is not None and dec.stderr is not None
            while True:
                chunk = dec.stdout.read(65536)
                if not chunk:
                    break
                enc.stdin.write(chunk)
                total_bytes += len(chunk)
            dec_err = dec.stderr.read().decode("utf-8", "replace").strip()
            if dec.wait() != 0:
                raise RuntimeError(f"ffmpeg failed decoding {track_file.name}: {dec_err}")
            q_num = (None if idx == 0 else idx) if has_intro else idx + 1
            tracks.append({
                "index": idx,
                "question": q_num,
                "file": track_file.name,
                "startMs": round(start_bytes * 1000 / PCM_BYTES_PER_SEC),
                "endMs": round(total_bytes * 1000 / PCM_BYTES_PER_SEC),
            })
        enc.stdin.close()
        enc_err = enc.stderr.read().decode("utf-8", "replace").strip()
        if enc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed encoding {out_mp3}: {enc_err}")
    except Exception as e:
        enc.kill()
        enc.wait()
        sys.exit(str(e))

    duration_ms = round(total_bytes * 1000 / PCM_BYTES_PER_SEC)
    payload = {
        "audio": str(out_mp3),
        "trackCount": len(files),
        "hasIntro": has_intro,
        "durationMs": duration_ms,
        "tracks": tracks,
    }
    marks_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    out({
        "audio": str(out_mp3),
        "marks": str(marks_path),
        "trackCount": len(files),
        "hasIntro": has_intro,
        "durationMs": duration_ms,
        "size": out_mp3.stat().st_size,
    })


def cmd_set_audio(a):
    section = listening_section(a.exam)
    request("PUT", f"/v1/admin/exams/{a.exam}/sections/{section}/audio",
            {"audioMediaId": a.media})
    out({"section": section, "audioMediaId": a.media})


def cmd_audio_marks(a):
    section = listening_section(a.exam)
    d = data(request("GET",
                     f"/v1/admin/exams/{a.exam}/sections/{section}/audio-marks"))
    units = d.get("units", d) if isinstance(d, dict) else d
    out({"audioTrimEnd": d.get("audioTrimEnd") if isinstance(d, dict) else None,
         "units": [{k: u.get(k) for k in ("from", "to", "startMs", "endMs",
                                          "status", "reasons")} for u in units]})


def cmd_auto_audio_marks(a):
    """Re-run automatic mark placement on the listening section (e.g. after
    saving Listening transcripts so `auto` marks with matching scripts become
    `checked`)."""
    exam = load_exam(a.exam)
    exam_id = exam.get("id") or a.exam
    section = next((s for s in (exam.get("sections") or [])
                    if s.get("skill") == "listening"), None)
    if not section:
        sys.exit("exam has no listening section")
    media_id = section.get("audioMediaId")
    if not media_id:
        marks = data(request("GET",
                             f"/v1/admin/exams/{exam_id}/sections/{section['id']}/audio-marks"))
        media_id = marks.get("mediaId") if isinstance(marks, dict) else None
    if not media_id:
        sys.exit("section has no audio yet: run set-audio first")
    placed = data(request("POST",
                          f"/v1/admin/exams/{exam_id}/sections/{section['id']}/audio-marks/auto",
                          {"mediaId": media_id}))
    units = placed.get("units", []) if isinstance(placed, dict) else []
    out({
        "total": len(units),
        "checked": sum(1 for u in units if u.get("status") == "checked"),
        "auto": sum(1 for u in units if u.get("status") == "auto"),
        "unmarked": sum(1 for u in units if u.get("startMs") is None),
        "toCheck": sum(1 for u in units if u.get("status") == "auto" and u.get("reasons")),
    })


def slice_stt_segment(seg: dict, win_start: float, win_end: float) -> str:
    """Text of `seg` falling inside `[win_start, win_end)`.

    Segments wholly inside `[win_start, win_end]` keep their full text; segments
    straddling a boundary are split by word midpoints `(startMs + endMs) / 2`
    in `[win_start, win_end)`, or by the segment midpoint if `words` is empty.
    """
    s_start = seg["startMs"]
    s_end = seg["endMs"]
    if s_start >= win_end or s_end < win_start or (s_end == win_start and s_start < win_start):
        return ""
    if s_start >= win_start and s_end <= win_end:
        return (seg.get("text") or "").strip()
    words = seg.get("words") or []
    if words:
        kept = [
            w["word"].strip()
            for w in words
            if (w.get("word") or "").strip()
            and win_start <= (w["startMs"] + w["endMs"]) / 2 < win_end
        ]
        return " ".join(kept)
    mid = (s_start + s_end) / 2
    return (seg.get("text") or "").strip() if win_start <= mid < win_end else ""


def format_stt_question(q: dict, number: int) -> dict:
    pic = picture_text(q.get("imageMedia"))
    return {
        "number": number,
        "id": q["id"],
        "prompt": html.unescape(q["prompt"]) if q.get("prompt") else None,
        "passage_text": html.unescape(q["passageText"]) if q.get("passageText") else None,
        "picture_text": html.unescape(pic) if pic else None,
        "options": [
            {
                "position": o["position"],
                "text": (html.unescape(o["text"]) if o.get("text")
                         else picture_text(o.get("media"))),
            }
            for o in sorted(q.get("options") or [], key=lambda o: o["position"])
        ],
        "correct_option": q.get("correctOption"),
    }


def align_stt_units(exam: dict, marks: dict, stt_segments: list[dict],
                    include_all: bool = False) -> dict:
    """Align stored Whisper `stt_segments` to Listening `marks['units']`.

    Units without `startMs` go into `unmarked_units` without guessing text.
    Each marked unit owns `[startMs, next_marked_startMs)`. On `topik_1`,
    `shared_group_dialogue` is set `True` only for 2-question pairs at
    `number >= 25` (`25-26`, `27-28`, `29-30`) whose `group.transcript` is
    currently blank.
    """
    section = next((s for s in (exam.get("sections") or [])
                    if s.get("skill") == "listening"), None)
    q_by_id: dict[str, tuple[dict, int, dict, str | None]] = {}
    groups: dict[str, dict] = {}
    if section:
        for item in sorted(section.get("items") or [], key=lambda i: i["order"]):
            q = item.get("question")
            if not q:
                continue
            num = q.get("sourceNumber") or slot_number(exam, section, item)
            g = q.get("group") or {}
            gid = g.get("id") or q.get("groupId")
            q_by_id[q["id"]] = (q, num, g, gid)
            if gid:
                entry = groups.setdefault(gid, {"group": g, "questions": []})
                entry["questions"].append((q, num))

    raw_units = marks.get("units") or []
    next_starts: list[float] = [float("inf")] * len(raw_units)
    nxt = float("inf")
    for idx in range(len(raw_units) - 1, -1, -1):
        next_starts[idx] = nxt
        if raw_units[idx].get("startMs") is not None:
            nxt = raw_units[idx]["startMs"]

    unmarked_units: list[dict] = []
    units_out: list[dict] = []
    missing_transcript_units = 0

    for idx, u in enumerate(raw_units):
        if u.get("startMs") is None:
            unmarked_units.append({
                "kind": u["kind"],
                "id": u["id"],
                "from": u["from"],
                "to": u["to"],
            })
            continue

        win_start = u["startMs"]
        win_end = next_starts[idx]
        lines = [
            piece for s in stt_segments
            if (piece := slice_stt_segment(s, win_start, win_end))
        ]
        stt_text = "\n".join(lines)

        if u["kind"] == "group":
            g_entry = groups.get(u["id"], {"group": {}, "questions": []})
            g = g_entry["group"]
            gid = u["id"]
            q_entries = g_entry["questions"]
            raw_tr = (g.get("transcript") or "").strip()
            transcript = html.unescape(raw_tr) if raw_tr else None
            shared_group_dialogue = False
            target = "group.transcript"
            question_id = None
        else:
            q, num, g, gid = q_by_id.get(u["id"], ({}, u["from"], {}, None))
            g_entry = groups.get(gid, {"group": g, "questions": [(q, num)] if q else []})
            g_qs = g_entry["questions"]
            g_tr = (g.get("transcript") or "").strip()
            q_tr = (q.get("transcript") or "").strip()
            raw_tr = q_tr or g_tr
            transcript = html.unescape(raw_tr) if raw_tr else None
            shared_group_dialogue = (
                exam.get("type") == "topik_1"
                and len(g_qs) == 2
                and all(qn >= 25 for _, qn in g_qs)
                and not g_tr
            )
            target = "group.transcript" if shared_group_dialogue else "question.transcript"
            question_id = u["id"]
            q_entries = g_qs if shared_group_dialogue else ([(q, num)] if q else [])

        if not transcript:
            missing_transcript_units += 1
        elif not include_all:
            continue

        aligned_unit = {
            "kind": u["kind"],
            "id": u["id"],
            "from": u["from"],
            "to": u["to"],
            "group_id": gid,
            "question_id": question_id,
            "target": target,
            "shared_group_dialogue": shared_group_dialogue,
            "start_ms": win_start,
            "next_start_ms": None if win_end == float("inf") else win_end,
            "mark_end_ms": u.get("endMs"),
            "mark_status": u.get("status"),
            "stt_text": stt_text,
            "stt_lines": lines,
            "transcript": transcript,
            "instruction": html.unescape(g["instruction"]) if g.get("instruction") else None,
            "questions": [format_stt_question(qe, qn) for qe, qn in q_entries],
        }
        if g_pic := picture_text(g.get("imageMedia")):
            aligned_unit["group_picture_text"] = html.unescape(g_pic)
        units_out.append(aligned_unit)

    return {
        "total_units": len(raw_units),
        "missing_transcript_units": missing_transcript_units,
        "unmarked_units": unmarked_units,
        "units": units_out,
    }


def cmd_listening_stt(a):
    """Export stored Whisper STT segments aligned to Listening audio marks so
    the agent can reconstruct missing Listening transcripts."""
    exam = load_exam(a.exam)
    exam_id = exam.get("id") or a.exam
    section = next((s for s in (exam.get("sections") or [])
                    if s.get("skill") == "listening"), None)
    if not section:
        sys.exit("exam has no listening section")
    marks = data(request("GET",
                         f"/v1/admin/exams/{exam_id}/sections/{section['id']}/audio-marks"))
    media_id = (marks.get("mediaId") if isinstance(marks, dict) else None) or section.get("audioMediaId")
    if not media_id:
        sys.exit("section has no audio yet: run set-audio first")
    stt = data(request("GET", f"/v1/admin/audio-transcriptions/{media_id}/segments"))
    status = stt.get("status") if isinstance(stt, dict) else None
    segments = stt.get("segments") if isinstance(stt, dict) else None
    if status != "done" or segments is None:
        sys.exit(
            f"audio transcription for {media_id} is {status!r} (no segments): "
            f"run `topik call POST /v1/admin/audio-transcriptions/{media_id}/rerun` "
            f"or `topik transcribe-audio {exam_id} <listening.mp3>` first"
        )
    aligned = align_stt_units(exam, marks, segments, include_all=a.all)
    payload = {"examId": exam_id, "sectionId": section["id"], "mediaId": media_id, **aligned}
    out_path = Path(a.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    out({
        "saved": a.out,
        "mediaId": media_id,
        "totalUnits": aligned["total_units"],
        "missingTranscriptUnits": aligned["missing_transcript_units"],
        "unmarkedUnits": len(aligned["unmarked_units"]),
    })


def cmd_audio_trim_end(a):
    section = listening_section(a.exam)
    d = data(request("PUT",
                     f"/v1/admin/exams/{a.exam}/sections/{section}/audio-trim-end",
                     {"audioTrimEnd": a.state == "on"}))
    out({"section": section, "audioTrimEnd": d.get("audioTrimEnd")})


def wait_analysis(media_id: str) -> str | None:
    deadline = time.time() + 300
    status = None
    while time.time() < deadline:
        an = data(request("GET", f"/v1/admin/media/{media_id}/audio-analysis"))
        status = an.get("status") if isinstance(an, dict) else None
        if status in ("done", "failed"):
            break
        print(f"audio analysis {status}, waiting 5s", file=sys.stderr)
        time.sleep(5)
    return status


WHISPER_MODEL = "mlx-community/whisper-large-v3-turbo"
WHISPER_RATE = 16000
# Run by topik-ai's venv, which has mlx-whisper: reads 16 kHz mono s16le PCM
# (passing samples, so mlx-whisper does not look for ffmpeg on PATH).
WHISPER_CODE = """
import json, sys
import mlx_whisper, numpy as np
pcm = open(sys.argv[1], "rb").read()
audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
result = mlx_whisper.transcribe(audio, path_or_hf_repo=sys.argv[2], language="ko",
    word_timestamps=True, verbose=None,
    # Long answering pauses would otherwise make Whisper repeat itself.
    condition_on_previous_text=False)
json.dump(result["segments"], sys.stdout, ensure_ascii=False)
"""


def find_whisper_python() -> str:
    env_bin = os.environ.get("TOPIK_WHISPER_PYTHON")
    if env_bin and Path(env_bin).is_file():
        return env_bin
    for origin in (Path.cwd().resolve(), Path(__file__).resolve().parent):
        for parent in (origin, *origin.parents):
            candidate = parent / "topik-ai" / ".venv" / "bin" / "python"
            if candidate.is_file():
                return str(candidate)
    sys.exit("python with mlx-whisper not found: set TOPIK_WHISPER_PYTHON "
             "(Apple Silicon Mac only)")


def whisper_payload(segments: list[dict]) -> dict:
    """mlx-whisper segments as the API takes them (times in seconds)."""
    return {
        "provider": "local",
        "model": WHISPER_MODEL,
        "words": [{"word": w["word"].strip(), "start": w["start"], "end": w["end"]}
                  for s in segments for w in s.get("words", [])],
        "segments": [{"start": s["start"], "end": s["end"], "text": s["text"].strip(),
                      "avgLogprob": s["avg_logprob"]} for s in segments],
    }


def cmd_transcribe_audio(a):
    section = listening_section(a.exam)
    marks = data(request("GET",
                         f"/v1/admin/exams/{a.exam}/sections/{section}/audio-marks"))
    media_id = marks.get("mediaId") if isinstance(marks, dict) else None
    if not media_id:
        sys.exit("section has no audio yet: run set-audio first")
    audio = Path(a.audio)
    if not audio.is_file():
        sys.exit(f"audio not found: {audio}")
    status = wait_analysis(media_id)
    if status != "done":
        sys.exit(f"audio analysis is {status}: the server needs it before taking the transcription")

    python = find_whisper_python()
    pcm = Path(a.work) / "listening-16k.pcm"
    pcm.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(audio), "-f", "s16le", "-ac", "1",
                    "-ar", str(WHISPER_RATE), str(pcm)], check=True)
    print(f"transcribing {audio.name} with {WHISPER_MODEL} (a few minutes for a full "
          "listening section)", file=sys.stderr)
    started = time.time()
    heard = subprocess.run([python, "-c", WHISPER_CODE, str(pcm), WHISPER_MODEL],
                           stdout=subprocess.PIPE, check=True)
    segments = json.loads(heard.stdout)
    pcm.unlink()
    if not segments:
        sys.exit("Whisper heard nothing in the file: check it is the listening audio; "
                 "nothing was sent")
    payload = whisper_payload(segments)
    (Path(a.work) / "whisper.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    stored = data(request("PUT", f"/v1/admin/audio-transcriptions/{media_id}", payload))
    placed = data(request("POST",
                          f"/v1/admin/exams/{a.exam}/sections/{section}/audio-marks/auto",
                          {"mediaId": media_id}))
    units = placed.get("units", []) if isinstance(placed, dict) else []
    out({
        "mediaId": media_id,
        "transcription": stored.get("status") if isinstance(stored, dict) else stored,
        "seconds": round(time.time() - started),
        "segments": len(payload["segments"]),
        "words": len(payload["words"]),
        "units": len(units),
        "unplaced": sum(1 for u in units if u.get("startMs") is None),
        "toCheck": sum(1 for u in units if u.get("status") == "auto" and u.get("reasons")),
    })


def cmd_set_audio_marks(a):
    raw = json.loads(Path(a.marks).read_text(encoding="utf-8-sig"))
    tracks = raw.get("tracks") if isinstance(raw, dict) else raw
    by_q = {t["question"]: t for t in tracks if t.get("question") is not None}

    section = listening_section(a.exam)
    d = data(request("GET",
                     f"/v1/admin/exams/{a.exam}/sections/{section}/audio-marks"))
    media_id = d.get("mediaId") if isinstance(d, dict) else None
    units = d.get("units", []) if isinstance(d, dict) else []
    if not media_id:
        sys.exit("section has no audio yet: run set-audio first")
    if not units:
        sys.exit("no listening units yet: import the listening booklet first")

    if a.wait:
        wait_analysis(media_id)

    placed = 0
    skipped = []
    missing = []
    # Reverse order so each unit's successor already has its startMs when the
    # server computes endBeforePause from the silence list.
    for u in reversed(units):
        if u.get("locked"):
            skipped.append({"from": u["from"], "to": u["to"], "reason": "locked"})
            continue
        start_t = by_q.get(u["from"])
        end_t = by_q.get(u["to"])
        if not start_t:
            missing.append({"from": u["from"], "to": u["to"]})
            continue
        body = {
            "mediaId": media_id,
            "kind": u["kind"],
            "id": u["id"],
            "startMs": int(start_t["startMs"]),
            "status": "manual",
        }
        if a.with_end and end_t:
            body["endMs"] = int(end_t["endMs"])
        request("PUT", f"/v1/admin/exams/{a.exam}/sections/{section}/audio-marks",
                body)
        placed += 1

    out({
        "section": section,
        "mediaId": media_id,
        "placed": placed,
        "skipped": list(reversed(skipped)),
        "missing": list(reversed(missing)),
    })


def local_pdf(value: str) -> Path:
    path = Path(value)
    if not path.is_file():
        sys.exit(f"no such file: {value}")
    return path


def is_media_id(source: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", source))


def page_image(source: str, page: int, cache: Path):
    """A page as a picture: of a PDF on this machine, or of one an exam
    uploaded earlier still has on the server (its media id)."""
    from PIL import Image

    import pages
    if not is_media_id(source):
        return pages.render_page(local_pdf(source), page, pages.VIEW_SCALE)
    kept = cache / f".page-{source[:8]}-{page:02d}.png"
    if not kept.exists():
        cache.mkdir(parents=True, exist_ok=True)
        kept.write_bytes(request("GET", f"/v1/media/{source}/pages/{page}", want_bytes=True))
    return Image.open(kept)


def cmd_pages(a):
    import pages
    if is_media_id(a.pdf):
        count = data(request("GET", f"/v1/media/{a.pdf}/pages"))
        total, name = count.get("pages") if isinstance(count, dict) else count, a.pdf[:8]
    else:
        pdf = local_pdf(a.pdf)
        total, name = pages.page_count(pdf), pages.sha256(pdf)[:8]
    folder = Path(a.out)
    folder.mkdir(parents=True, exist_ok=True)
    saved = []
    for n in range(a.first or 1, min(a.last or total, total) + 1):
        # The file's id keeps pages of the booklet and of the answers apart.
        target = folder / f"page-{name}-{n:02d}.png"
        if not target.exists():
            page_image(a.pdf, n, folder).save(target)
        saved.append(str(target))
    out({"pages": total, "saved": saved})


def cmd_cut(a):
    """Every picture of a booklet JSON, cut as it will be uploaded."""
    import pages
    booklet = read_json(a.booklet)
    cuts = pages.cut_boxes(booklet.get("boxes") or [], local_pdf(a.pdf), Path(a.out))
    out({"pictures": len(cuts), "folder": a.out,
         "problems": [c for c in cuts if c["problems"]],
         "saved": [{k: c[k] for k in ("file", "page", "target", "option", "size")} for c in cuts]})


def cmd_pack(a):
    """One folder with everything of the exam, built from the agent's files."""
    booklets = []
    for pair in a.booklet:
        pdf, sep, source = pair.rpartition("=")
        if not sep:
            sys.exit(f"--booklet takes PDF=JSON, not {pair!r}")
        booklets.append((local_pdf(pdf), Path(source)))
    folder = Path(a.out)
    others = {role: [Path(p) for p in getattr(a, role) or []] for role in pack.ROLES}
    pack.build(folder, a.type, a.title, "partial" if a.partial else "full", booklets,
               others, Path(a.audio) if a.audio else None)
    cmd_pack_check(a)


def cmd_pack_check(a):
    checked = pack.Pack(Path(a.out))
    problems = pack.check(checked)
    pack.show(problems)
    out({"title": checked.title, "type": checked.type, "scope": checked.scope,
         "questions": len(checked.questions()), "pictures": len(checked.pictures),
         "documents": [d["name"] for d in checked.documents], "files": sorted(checked.files),
         "audio": bool(checked.audio), "errors": len(problems.errors()),
         "warnings": len(problems) - len(problems.errors())})
    if problems.errors():
        sys.exit(1)


def cmd_exam(a):
    e = data(request("GET", f"/v1/admin/exams/{a.exam}"))
    Path(a.out).write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding="utf-8")
    out({"saved": a.out, "title": e["title"], "status": e["status"],
         "sections": [{"skill": s["skill"], "id": s["id"],
                       "questions": len(s["items"]),
                       "audioMediaId": s.get("audioMediaId")}
                      for s in e["sections"]]})


def load_exam(source: str) -> dict:
    if Path(source).exists():
        return data(json.loads(Path(source).read_text(encoding="utf-8")))
    return data(request("GET", f"/v1/admin/exams/{source}"))


def cmd_text(a):
    rows = exam_questions(load_exam(a.exam))
    if a.area:
        rows = [r for r in rows if r["area"] == a.area]
    if a.numbers:
        lo, _, hi = a.numbers.partition("-")  # "37" or "36-38"
        lo, hi = int(lo), int(hi or lo)
        rows = [r for r in rows if lo <= r["number"] <= hi]
    out(rows)


# Fields the API translates sentence by sentence (sentenceTranslations keys),
# with the exam JSON key that holds each field's text.
# The instruction ("※ [1~3] …") is not: the same in every exam.
GROUP_TRANSLATED = {"example": "example", "passage_text": "passageText",
                    "transcript": "transcript"}
QUESTION_TRANSLATED = {"prompt": "prompt", "passage_text": "passageText",
                       "given_sentence": "givenSentence",
                       "labeled_items": "labeledItems", "transcript": "transcript"}
CHOICE_TYPES = ("mcq", "order", "insert")
WRITING_TYPES = ("short_answer", "essay")
GAP_TYPES = (*CHOICE_TYPES, *WRITING_TYPES)


def untranslated(owner: dict, fields: dict[str, str]) -> list[str]:
    """Fields with text but no sentence translation, or with a stale one
    (its Korean no longer in the text: save-group refuses to keep it)."""
    done = owner.get("sentenceTranslations") or {}
    return [f for f, key in fields.items() if owner.get(key)
            and (not done.get(f) or any(u.get("stale") for u in done[f]))]


def kept_translations(owner: dict) -> dict:
    """The sentence translations to send back with a save-group, which
    replaces the whole object: stale sentences left out."""
    kept = {f: [{k: v for k, v in u.items() if k != "stale"}
                for u in units if not u.get("stale")]
            for f, units in (owner.get("sentenceTranslations") or {}).items()}
    return {f: units for f, units in kept.items() if units}


def field_texts(owner: dict, fields: dict[str, str]) -> dict:
    """The text of each field, by its sentenceTranslations key, unescaped
    (the server matches `ko` against the text with entities decoded)."""
    texts = {}
    for f, key in fields.items():
        value = owner.get(key)
        if value:
            texts[f] = ([html.unescape(v) for v in value] if isinstance(value, list)
                        else html.unescape(value))
    picture = picture_text(owner.get("imageMedia"))
    if picture:
        texts["picture_text"] = html.unescape(picture)  # context, not translated
    return texts


def exam_gaps(exam: dict) -> list[dict]:
    """Questions still missing an explanation, a sentence/option translation,
    or a Writing 51-54 accepted/model answer."""
    rows, checked, shown = [], set(), set()
    for section in exam["sections"]:
        for item in sorted(section["items"], key=lambda i: i["order"]):
            q = item.get("question")
            qtype = q.get("type") if q else None
            if not q or qtype not in GAP_TYPES:
                continue
            g = q.get("group") or {}
            gid = q.get("groupId")
            missing = []
            if gid not in checked:
                checked.add(gid)
                missing += [f"group.{f}" for f in untranslated(g, GROUP_TRANSLATED)]
            if qtype == "short_answer" and not (q.get("acceptedAnswers") or []):
                missing.append("accepted_answers")
            if qtype == "essay" and not (q.get("modelAnswer") or "").strip():
                missing.append("model_answer")
            if not (q.get("explanation") or "").strip():
                missing.append("explanation")
            missing += untranslated(q, QUESTION_TRANSLATED)
            # Options of order and insert are marks ((가)-(나), ㉠): nothing to translate.
            if qtype == "mcq" and any(
                    o.get("text") and not o.get("translation")
                    for o in q.get("options") or []):
                missing.append("options")
            if not missing:
                continue
            row = {"area": AREA[section["skill"]],
                   "number": q.get("sourceNumber") or slot_number(exam, section, item),
                   "type": qtype,
                   "question_id": q["id"], "group_id": gid,
                   "missing": missing}
            # Everything needed to write, nothing to fetch. The group's text
            # once, on its first row here.
            if gid not in shown:
                shown.add(gid)
                row["group"] = field_texts(g, {"instruction": "instruction", **GROUP_TRANSLATED})
                row["group_keep"] = kept_translations(g)
            row["question"] = field_texts(q, QUESTION_TRANSLATED)
            row["keep"] = kept_translations(q)
            if qtype in CHOICE_TYPES:
                row["correct_option"] = q.get("correctOption")
                # Sent back whole: save-group replaces the four options.
                # Unescaped: the server escapes the text it is sent.
                row["options"] = [{"position": o["position"],
                                   "text": html.unescape(o["text"]) if o.get("text") else None,
                                   "mediaId": o.get("mediaId"),
                                   "translation": o.get("translation"),
                                   "translationSource": o.get("translationSource")}
                                  for o in sorted(q.get("options") or [],
                                                  key=lambda o: o["position"])]
            elif qtype == "short_answer":
                accepted = q.get("acceptedAnswers") or []
                row["blank_labels"] = (
                    list(dict.fromkeys(a["label"] for a in accepted if a.get("label")))
                    or ["㉠", "㉡"]
                )
                row["accepted_answers"] = q.get("acceptedAnswers")
            elif qtype == "essay":
                row["char_range"] = [q.get("charMin"), q.get("charMax")]
                model_ans = (q.get("modelAnswer") or "").strip()
                row["model_answer"] = html.unescape(q["modelAnswer"]) if model_ans else None
            rows.append(row)
    return rows


def cmd_solution_check(a):
    """Exam questions no solution JSON of the folder covers: a question cut
    between two parts and left out of both shows here, the job report
    does not (it sees one send)."""
    # Patterns expanded here: PowerShell does not expand * for a program.
    files = sorted({f for pattern in a.files for f in glob.glob(pattern)})
    if not files:
        sys.exit(f"no file matches {' '.join(a.files)}")
    sent = {(q["area"], q["number"])
            for path in files for q in (read_json(path).get("questions") or [])}
    missing = {}
    for r in exam_questions(load_exam(a.exam)):
        if (r["area"], r["number"]) not in sent:
            missing.setdefault(r["area"], []).append(r["number"])
    out({"files": len(files), "questions": len(sent), "missing": missing})


def cmd_gaps(a):
    """Choice and Writing 51-54 questions still missing an explanation, a
    sentence/option translation, or an accepted/model answer."""
    rows = exam_gaps(load_exam(a.exam))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    out({"saved": a.out, "questions": len(rows),
         "missing": [[r["area"], r["number"], r["missing"]] for r in rows]})


def media_rows(q: dict) -> list[tuple[str, dict]]:
    g = q.get("group") or {}
    rows = [("group.imageMedia", g.get("imageMedia")),
            ("imageMedia", q.get("imageMedia"))]
    for o in q.get("options") or []:
        rows.append((f"options.{o['position']}", o.get("media")))
    return [(field, m) for field, m in rows if m]


def cmd_checks(a):
    """What the server cannot check itself: text printed in pictures, and
    the span of each underline. Only these pages need a look."""
    exam = load_exam(a.exam)
    pictures, underlines, seen = [], [], set()
    for section in exam["sections"]:
        for item in sorted(section["items"], key=lambda i: i["order"]):
            q = item.get("question")
            if not q:
                continue
            g = q.get("group") or {}
            where = {"area": AREA[section["skill"]], "number": q.get("sourceNumber") or slot_number(exam, section, item),
                     "group_id": q.get("groupId"),
                     "pages": [g.get("sourcePageFrom"), g.get("sourcePageTo")]}
            for field, m in media_rows(q):
                key = (q.get("groupId"), m.get("id"))
                if key in seen:
                    continue
                seen.add(key)
                pictures.append({**where, "field": field,
                                 "media_id": m.get("id"),
                                 "has_text": bool(m.get("text"))})
            text = question_text(q)
            if "밑줄" in text or "<u>" in text:
                underlines.append({**where, "underlined": re.findall(
                    r"<u>(.*?)</u>", text, re.S)})
    out({"pictures": pictures, "underlines": underlines,
         "ocr": ocr_flags(a.exam, exam)})


def ocr_flags(exam_id: str, exam: dict) -> list[dict]:
    """Open flags of the OCR text check. ocr_mismatch: the exam text differs
    from what the page prints; crop the page at `box` (topik crop) and look.
    ocr_page_range: the group's pages look wrong. ocr_unavailable: the check
    did not run (needs a person)."""
    sources = {}
    for section in exam["sections"]:
        for item in section["items"]:
            q = item.get("question") or {}
            g = q.get("group") or {}
            source = g.get("sourceMediaId"), g.get("sourceDocument")
            sources[q.get("id")] = sources[q.get("groupId")] = source
    flags = data(request("GET", f"/v1/admin/exams/{exam_id}/flags"))
    rows = []
    for f in flags:
        if not f["code"].startswith("ocr_"):
            continue
        s = f.get("suggestion") or {}
        media, document = sources.get(f.get("questionId") or f.get("groupId")) or (None, None)
        rows.append({"flag": f["id"], "code": f["code"], "number": f.get("number"),
                     "field": f.get("field"), "page": s.get("page"),
                     "exam": s.get("exam"), "ocr": s.get("ocr"), "box": s.get("box"),
                     "media_id": media, "document": document,
                     "message": f["message"]})
    return rows


def cmd_crop(a):
    """Cut a box out of a PDF page: box is y0,x0,y1,x1 on the page's 0-1000
    scale (the box of an ocr_mismatch flag). Keeps one line above and below."""
    out(crop(a.pdf, a.page, [int(v) for v in a.box.split(",")], a.out))


def cmd_crop_flags(a):
    """Every open ocr_mismatch flag with a box, cut out in one go: one PNG
    per flag in --out, named <area><number>-<flag id>.png."""
    rows = []
    for f in ocr_flags(a.exam, load_exam(a.exam)):
        if f["code"] != "ocr_mismatch" or not f["box"] or not (f["media_id"] or f["document"]):
            rows.append({**f, "image": None})
            continue
        source = f["media_id"] or str(find_pdf(f["document"]["sha256"], f["document"]["name"]))
        name = f"{f['number'] or 'group'}-{f['flag'][:8]}.png"
        crop(source, f["page"], f["box"], str(Path(a.out) / name))
        rows.append({**f, "image": str(Path(a.out) / name)})
    out(rows)


@functools.cache
def find_pdf(sha256: str, name: str) -> Path:
    """The PDF a group was read from, by its content: in the pack's list, else
    anywhere under the exam folder."""
    import pages
    packed = PACK_FOLDER / "pack.json"
    if packed.is_file():
        for d in read_json(str(packed))["documents"]:
            if d["sha256"] == sha256 and Path(d["path"]).is_file():
                return Path(d["path"])
    for path in sorted(Path.cwd().rglob("*.pdf")):
        if pages.sha256(path) == sha256:
            return path
    sys.exit(f"PDF not found: {name} (sha256 {sha256[:12]}…). "
             "Run this in the folder of the exam, with its PDF still there")


def crop(source: str, page_no: int, box: list[int], target: str) -> dict:
    import pages
    folder = Path(target).resolve().parent
    image = page_image(source, page_no, folder)
    picture = pages.crop(image, pages.widen(box, CROP_PAD), margin=0)
    folder.mkdir(parents=True, exist_ok=True)
    picture.save(target)
    return {"saved": target, "pixels": list(picture.size)}


def cmd_flags(a):
    flags = data(request("GET", f"/v1/admin/exams/{a.exam}/flags"))
    out([{k: f.get(k) for k in ("id", "code", "number", "field", "message",
                                "groupId", "questionId", "suggestion")}
         for f in flags])


def cmd_resolve(a):
    flag = next((f for f in data(request("GET", f"/v1/admin/exams/{a.exam}/flags"))
                 if f["id"] == a.flag), None)
    out(data(request("POST", f"/v1/admin/exams/{a.exam}/flags/{a.flag}/resolve",
                     {"resolution": a.resolution})))
    # The reason goes to the upload log, one line per flag: the person
    # reviewing the exam reads why each doubt was closed.
    target = log_target()
    if target and flag:
        where = " ".join(str(v) for v in (flag.get("number"), flag.get("field")) if v)
        with open(target, "a", encoding="utf-8") as f:
            f.write(f"- cờ {flag['code']} {where or 'đề'}: {a.resolution}, {a.why}\n")


def cmd_save_group(a):
    body = read_json(a.body)
    out(data(request("PUT", f"/v1/admin/exams/{a.exam}/groups/{a.group}", body)))


def cmd_image_text(a):
    out(data(request("PATCH",
                     f"/v1/admin/exams/{a.exam}/groups/{a.group}/images/{a.media}",
                     {"text": Path(a.text_file).read_text(encoding="utf-8-sig").strip() or None})))


def cmd_confirm(a):
    out(data(request("POST",
                     f"/v1/admin/exams/{a.exam}/groups/{a.group}/confirm", {})))


def cmd_checklist(a):
    out(data(request("GET", f"/v1/admin/exams/{a.exam}/checklist")))


def cmd_answers(a):
    e = load_exam(a.exam)
    out({s["skill"]: {str(slot_number(e, s, i)): (i.get("question") or {}).get("correctOption")
                      for i in sorted(s["items"], key=lambda i: i["order"])}
         for s in e["sections"]})


def cmd_writing_guide(a):
    path = f"/v1/admin/questions/{a.question}/writing-guide"
    if a.body:
        out(data(request("PUT", path, json.loads(Path(a.body).read_text(encoding="utf-8-sig")))))
    else:
        out(data(request("GET", path)))


def cmd_call(a):
    body = json.loads(Path(a.body).read_text(encoding="utf-8-sig")) if a.body else None
    out(data(request(a.method.upper(), a.path, body)))


# Commands that draw pages, cut pictures or read audio (see local_env.py).
IN_ENV = {"pages", "crop", "crop-flags", "cut", "pack", "push"}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_, *args):
        sp = sub.add_parser(name, help=help_)
        for arg in args:
            sp.add_argument(*arg[0], **arg[1])
        sp.set_defaults(fn=fn)

    E = (["exam"], {"help": "exam id"})
    add("setup", cmd_setup, "build the Python environment of the local commands, once per machine")
    add("doctor", cmd_doctor, "check that environment, list what is missing")
    add("whoami", cmd_whoami, "check the token: role must be editor")
    add("use", cmd_use, "pin this exam folder to an environment",
        (["env"], {"choices": ENVS}))
    add("find-exam", cmd_find_exam, "exams whose title contains TITLE",
        (["title"], {}))
    add("create-exam", cmd_create_exam, "create a draft exam",
        (["title"], {}), (["--type"], {"default": "topik_2",
                                       "choices": ["topik_1", "topik_2"]}),
        (["--partial"], {"action": "store_true", "help": "a practice set"}))
    add("delete-exam", cmd_delete_exam,
        "delete a draft exam this token created; uploaded files stay", E)
    add("upload", cmd_upload, "upload a file (pdf, mp3, png…), print media id",
        (["file"], {}))
    add("import", cmd_import, "send files to the exam import", E,
        (["--booklet"], {"help": "exam booklet PDF media id"}),
        (["--solution"], {"help": "answer/transcript/explanation PDF media id"}),
        (["--answer-key"], {"help": "answer key PDF media id"}),
        (["--script"], {"help": "listening script PDF media id"}),
        (["--attach"], {"action": "store_true",
                         "help": "attach the booklet PDF without the web reading it"}),
        (["--model-read"], {"action": "store_true",
                             "help": "let the web read the PDFs with Gemini (paid): only if the user allowed it"}),
        (["--json"], {"action": "append",
                      "help": "ROLE:FILE, JSON you wrote (role booklet, answer_key, script or solution); repeatable"}))
    add("formats", cmd_formats, "save the prompt and JSON Schema of each kind",
        (["--out"], {"default": ".upload/formats"}))
    add("job", cmd_job, "latest import job of the exam", E,
        (["--wait"], {"action": "store_true",
                      "help": "poll until it is no longer queued or running"}))
    add("merge-audio", cmd_merge_audio,
        "merge per-question audio tracks into one CBR MP3 and record track marks",
        (["folder"], {"help": "folder containing the split track files"}),
        (["--out"], {"default": ".upload/listening.mp3",
                     "help": "merged MP3 path (default .upload/listening.mp3)"}),
        (["--marks"], {"default": ".upload/audio-track-marks.json",
                       "help": "track offset JSON path (default .upload/audio-track-marks.json)"}),
        (["--intro"], {"action": argparse.BooleanOptionalAction, "default": None,
                       "help": "first track is intro/instructions (auto-detected for 30/31/50/51 tracks)"}))
    add("set-audio", cmd_set_audio, "attach the listening audio", E,
        (["media"], {}))
    add("audio-marks", cmd_audio_marks, "audio marks of the listening units", E)
    add("auto-audio-marks", cmd_auto_audio_marks,
        "re-run automatic audio mark placement on the listening section", E)
    add("listening-stt", cmd_listening_stt,
        "export stored STT segments aligned to listening units missing transcripts", E,
        (["--out"], {"default": ".upload/listening-stt.json",
                     "help": "output JSON path (default .upload/listening-stt.json)"}),
        (["--all"], {"action": "store_true",
                     "help": "include units that already have a transcript"}))
    add("audio-trim-end", cmd_audio_trim_end,
        "on: each listening unit stops at its end mark; off: it plays to the next unit's start", E,
        (["state"], {"choices": ["on", "off"]}))
    add("set-audio-marks", cmd_set_audio_marks,
        "push track-boundary audio marks from merge-audio to the exam", E,
        (["marks"], {"help": "JSON file produced by merge-audio"}),
        (["--with-end"], {"action": "store_true",
                          "help": "also send each track's endMs instead of letting the server trim answering pauses"}),
        (["--wait"], {"action": "store_true",
                      "help": "wait for audio analysis before setting marks so the server trims answering pauses"}))
    add("transcribe-audio", cmd_transcribe_audio,
        "hear the listening audio with Whisper on this Mac, send it, place marks", E,
        (["audio"], {"help": "the MP3 uploaded as the section audio"}),
        (["--work"], {"default": ".upload",
                      "help": "folder for whisper.json (default .upload)"}))
    add("cut", cmd_cut, "cut the pictures of a booklet JSON out of its PDF and check them",
        (["pdf"], {}), (["booklet"], {"help": "booklet JSON with boxes"}),
        (["--out"], {"default": ".upload/crops"}))
    PACK = (["--out"], {"default": str(PACK_FOLDER), "help": "pack folder"})
    add("pack", cmd_pack, "put everything of an exam in one folder and check it",
        (["--title"], {"required": True}),
        (["--type"], {"required": True, "choices": list(exam_layout.SECTIONS)}),
        (["--partial"], {"action": "store_true",
                         "help": "a practice set: some question types only, each one whole"}),
        (["--booklet"], {"action": "append", "required": True, "metavar": "PDF=JSON",
                         "help": "a booklet JSON and the PDF it was read from; repeat"}),
        (["--solution"], {"action": "append", "help": "solution JSON; repeat"}),
        (["--answer-key"], {"action": "append", "help": "answer key JSON; repeat"}),
        (["--script"], {"action": "append", "help": "listening script JSON; repeat"}),
        (["--audio"], {"help": "the folder `topik audio` wrote"}), PACK)
    add("push", cmd_push, "upload a pack as a draft exam; run again to go on after a failure",
        (["--allow-duplicate"], {"metavar": "WHY", "help": "the same questions of the same file "
                                 "are on the web already, and the user wants them twice"}), PACK)
    add("pack-check", cmd_pack_check, "check a pack again; nothing is sent", PACK)
    PDF = (["pdf"], {"help": "PDF file, or the media id of one on the server (older exams)"})
    add("pages", cmd_pages, "save PDF pages as PNG", PDF,
        (["--first"], {"type": int}), (["--last"], {"type": int}),
        (["--out"], {"default": "pages"}))
    add("exam", cmd_exam, "save the whole exam JSON", E,
        (["--out"], {"default": "exam.json"}))
    add("text", cmd_text, "questions as text blocks (exam id or saved JSON)", E,
        (["--area"], {"choices": list(SKILL)}),
        (["--numbers"], {"help": "e.g. 37 or 1-20"}))
    add("solution-check", cmd_solution_check,
        "exam questions none of the solution JSON files covers", E,
        (["files"], {"nargs": "*", "default": [".upload/solution-*.json"],
                     "help": "file names or patterns (default .upload/solution-*.json)"}))
    add("gaps", cmd_gaps, "questions missing an explanation, translation, or writing answer", E,
        (["--out"], {"default": ".upload/gaps.json"}))
    add("checks", cmd_checks, "pictures, underlines and OCR flags to check on the page", E)
    add("crop-flags", cmd_crop_flags, "cut the line of every open ocr_mismatch flag", E,
        (["--out"], {"required": True, "help": "folder for the PNG files"}))
    add("crop", cmd_crop, "cut a box (y0,x0,y1,x1 on 0-1000) out of a PDF page",
        PDF, (["page"], {"type": int}), (["box"], {"help": "y0,x0,y1,x1"}),
        (["--out"], {"default": "crop.png"}))
    add("flags", cmd_flags, "open review flags", E)
    add("resolve", cmd_resolve, "resolve a flag", E, (["flag"], {}),
        (["resolution"], {"choices": ["applied", "kept", "dismissed"]}),
        (["--why"], {"required": True,
                     "help": "căn cứ, ví dụ 'ảnh cắt trang 9: OCR đọc sai'; không chép chữ đề"}))
    add("save-group", cmd_save_group, "PUT a group and its changed questions", E,
        (["group"], {}), (["body"], {"help": "JSON file"}))
    add("image-text", cmd_image_text, "set the text printed in a picture", E,
        (["group"], {}), (["media"], {}), (["text_file"], {}))
    add("confirm", cmd_confirm, "confirm a group", E, (["group"], {}))
    add("checklist", cmd_checklist, "what still blocks publishing", E)
    add("answers", cmd_answers, "correct option of every question", E)
    add("writing-guide", cmd_writing_guide, "get or put a writing guide",
        (["question"], {}), (["--body"], {"help": "JSON file to PUT"}))
    add("call", cmd_call, "any other route", (["method"], {}), (["path"], {}),
        (["--body"], {}))
    # Windows pipes default to the machine's code page, which cannot print
    # Korean: every command's output would fail.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    a = p.parse_args()
    if a.cmd in IN_ENV:
        local_env.run_in_env(sys.argv)
    try:
        a.fn(a)
    except (pack.PackError, push.PushError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
