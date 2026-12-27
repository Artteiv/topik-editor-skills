"""The Python environment of the commands that need more than the standard
library: drawing PDF pages, cutting pictures, listening to audio.

`topik setup` builds it once in ~/.local/share/topik (TOPIK_HOME moves it):
  venv/      Python 3.12 with the packages of requirements.lock
  models/    the Whisper models, at a fixed version
Nothing of it is installed for the rest of the machine; deleting the folder
removes everything. Standard library only: topik.py loads this file with
whatever python3 the machine has.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCK = HERE / "requirements.lock"
PYTHON_VERSION = "3.12"
MODULES = ("pypdfium2", "PIL", "numpy", "imageio_ffmpeg", "huggingface_hub")
APPLE = platform.system() == "Darwin" and platform.machine() == "arm64"
WHISPER_MODULE = "mlx_whisper" if APPLE else "faster_whisper"
# Repository and version of each model.
MODELS = {
    "turbo": (("mlx-community/whisper-large-v3-turbo",
               "a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb") if APPLE else
              ("dropbox-dash/faster-whisper-large-v3-turbo",
               "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf")),
}
SETUP_HINT = "run `topik setup` (once per machine, downloads about 2 GB)"

DOWNLOAD = """
import sys
from huggingface_hub import snapshot_download
snapshot_download(sys.argv[1], revision=sys.argv[2], local_dir=sys.argv[3])
"""


def home() -> Path:
    return Path(os.environ.get("TOPIK_HOME") or Path.home() / ".local" / "share" / "topik")


def venv_python() -> Path:
    folder = home() / "venv"
    return folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def lock_id() -> str:
    return hashlib.sha256(LOCK.read_bytes()).hexdigest()


def model_dir(name: str) -> Path:
    repo, revision = MODELS[name]
    return home() / "models" / f"{repo.split('/')[-1]}-{revision[:8]}"


def model_ready(name: str) -> bool:
    return (model_dir(name) / ".complete").is_file()


def in_env() -> bool:
    return Path(sys.prefix).resolve() == (home() / "venv").resolve()


def missing(check_packages: bool = True) -> list[str]:
    """What the machine lacks, one line each; empty when all is there."""
    python = venv_python()
    if not python.is_file():
        return ["environment: not built yet"]
    lines = []
    stamp = home() / "lock-id"
    if not stamp.is_file() or stamp.read_text().strip() != lock_id():
        lines.append("environment: built for another version of the skill")
    if check_packages:
        for module in (*MODULES, WHISPER_MODULE):
            done = subprocess.run([str(python), "-c", f"import {module}"],
                                  capture_output=True, text=True)
            if done.returncode:
                reason = (done.stderr.strip().splitlines() or ["failed"])[-1]
                lines.append(f"package {module}: {reason}")
        done = subprocess.run(
            [str(python), "-c", "import imageio_ffmpeg as f, subprocess; "
             "subprocess.run([f.get_ffmpeg_exe(), '-version'], check=True)"],
            capture_output=True, text=True)
        if done.returncode:
            lines.append("ffmpeg: the packaged one does not run")
    for name in MODELS:
        if not model_ready(name):
            lines.append(f"Whisper model {name}: not downloaded")
    return lines


def setup() -> None:
    """Builds what is missing; safe to run again."""
    uv = shutil.which("uv")
    if not uv:
        sys.exit("uv not found: install it first (macOS: `brew install uv`; others: "
                 "https://docs.astral.sh/uv/getting-started/installation/), then run "
                 "`topik setup` again")
    folder = home()
    folder.mkdir(parents=True, exist_ok=True)
    # Its progress goes to stderr: stdout holds the command's JSON.
    run = lambda *args: subprocess.run([str(a) for a in args], check=True, stdout=sys.stderr)
    if not venv_python().is_file():
        run(uv, "venv", "--python", PYTHON_VERSION, folder / "venv")
    run(uv, "pip", "sync", "--python", venv_python(), "--require-hashes", LOCK)
    (folder / "lock-id").write_text(lock_id() + "\n")
    for name, (repo, revision) in MODELS.items():
        if model_ready(name):
            continue
        target = model_dir(name)
        print(f"downloading {repo} to {target}", file=sys.stderr)
        subprocess.run([str(venv_python()), "-c", DOWNLOAD, repo, revision, str(target)],
                       check=True, stdout=sys.stderr,
                       env={**os.environ, "HF_HUB_DISABLE_TELEMETRY": "1"})
        (target / ".complete").write_text(revision + "\n")


def run_in_env(argv: list[str]) -> None:
    """Runs this command again with the environment's Python, and does not
    return. Inside it already: does nothing."""
    if in_env():
        return
    lacking = missing(check_packages=False)
    if lacking:
        sys.exit("\n".join([*lacking, SETUP_HINT]))
    command = [str(venv_python()), *argv]
    if os.name == "nt":  # execv there returns to the caller before the end
        sys.exit(subprocess.run(command).returncode)
    os.execv(command[0], command)


def ffmpeg() -> str:
    chosen = os.environ.get("TOPIK_FFMPEG")
    if chosen:
        if not Path(chosen).is_file():
            sys.exit(f"TOPIK_FFMPEG: no file {chosen}")
        return chosen
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()
