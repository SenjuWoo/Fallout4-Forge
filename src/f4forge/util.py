"""Small shared helpers: errors, JSON output, files, hashes, external processes."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent
KNOWLEDGE_DIR = PKG_DIR / "knowledge"
TEMPLATES_DIR = PKG_DIR / "templates"


class ForgeError(Exception):
    """An expected failure with a named cause and a fix. Exit code 2 unless given. `file` names the input that
    caused it when one is known; `next` is the exact command to run next (usage errors name their subcommand)."""

    def __init__(self, message: str, fix: str = "", code: int = 2, file: str | None = None, next: str | None = None):
        super().__init__(message)
        self.fix = fix
        self.code = code
        self.file = file
        self.next = next

    def envelope(self) -> dict:
        out = {"error": str(self), "fix": self.fix}
        if self.file:
            out["file"] = self.file
        if self.next:
            out["next"] = self.next
        return out


def dumps(value, pretty: bool = False) -> str:
    kw = {"indent": 2} if pretty else {"separators": (",", ":")}
    return json.dumps(value, ensure_ascii=False, default=str, **kw)


def emit(value, pretty: bool = False) -> None:
    try:
        sys.stdout.write(dumps(value, pretty) + "\n")
    except UnicodeEncodeError:
        kw = {"indent": 2} if pretty else {"separators": (",", ":")}
        sys.stdout.write(json.dumps(value, ensure_ascii=True, default=str, **kw) + "\n")


def load_json(path: Path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def save_json(path: Path, value) -> None:
    """Atomic write: temp file in the same folder, then replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def sha256_file(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def read_text(path: Path, limit: int | None = None) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read(limit) if limit else f.read()


def iter_files(root: Path, suffixes: tuple[str, ...] | None = None):
    """Sorted, deterministic walk. Suffixes are matched case-insensitively."""
    if not root.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            if suffixes is None or name.lower().endswith(suffixes):
                yield Path(dirpath) / name


def ci_child(parent: Path, name: str) -> Path | None:
    """Case-insensitive child lookup (game folders mix case; CI runs on Linux too)."""
    p = parent / name
    if p.exists():
        return p
    if not parent.is_dir():
        return None
    low = name.lower()
    for c in parent.iterdir():
        if c.name.lower() == low:
            return c
    return None


def ci_path(root: Path, relpath: str) -> Path | None:
    cur = root
    for part in relpath.replace("\\", "/").split("/"):
        if not part:
            continue
        nxt = ci_child(cur, part)
        if nxt is None:
            return None
        cur = nxt
    return cur


def tool_output(r: dict) -> str:
    """Everything a run() result says: stdout, stderr and the start error, in that order."""
    return "\n".join(s for s in ((r.get("stdout") or ""), (r.get("stderr") or ""), (r.get("error") or "")) if s.strip())


_CAUSE_LINE = re.compile(r"\bERR\]|\berror\b|exception|\bfail(?:ed|ure)?\b|\.ya?ml\b", re.I)
_STACK_FRAME = re.compile(r"^\s*at\s+\S+")
_YAML_PATH = re.compile(r"(?:(?<![\w:])[A-Za-z]:[\\/]|(?<![\w.:\\/])/|(?<![\w.])\.{1,2}[\\/])[^\n\r\"'<>|*?]*?\.ya?ml\b",
                        re.I)


def tool_excerpt(text: str, limit: int = 1500, edge: int = 300) -> str:
    """The cause of an external tool's failure, not the tail of its stack. Short output is kept whole; longer output
    keeps its first and last `edge` characters plus every line between them that names an error, an exception or a
    YAML file (stack frames dropped, duplicates once, in order), within `limit` characters."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    head, tail = text[:edge], text[-edge:]
    seen, body, used = set(), [], 0
    budget = max(0, limit - 2 * edge - 2 * len("\n...\n") - len("[99999 more error lines]"))
    lines = [ln.strip() for ln in text[edge:-edge].splitlines()]
    cause = [s for s in lines if s and _CAUSE_LINE.search(s) and not _STACK_FRAME.match(s)]
    for i, s in enumerate(cause):
        if s in seen:
            continue
        if used + len(s) + 1 > budget:
            body.append(f"[{len(cause) - i} more error lines]")
            break
        seen.add(s)
        body.append(s)
        used += len(s) + 1
    return "\n...\n".join([head] + (["\n".join(body)] if body else []) + [tail])


def yaml_path_in(text: str) -> str | None:
    """The YAML file a Spriggit/Mutagen failure names: the path after FilePathedException when present, else the
    first YAML path in the output."""
    text = text or ""
    at = text.find("FilePathedException")
    for chunk in ((text[at:],) if at >= 0 else ()) + (text,):
        m = _YAML_PATH.search(chunk)
        if m:
            return m.group(0).strip()
    return None


def run(argv: list[str], timeout: int = 120, cwd: Path | None = None, input_text: str | None = None,
        env: dict | None = None) -> dict:
    """Run a program from an argv list (never a shell string). Output is captured."""
    import subprocess  # imported here: most commands never start a process, and it costs startup time
    try:
        cp = subprocess.run([str(a) for a in argv], capture_output=True, text=True, errors="replace", encoding="utf-8",
                            timeout=timeout, cwd=str(cwd) if cwd else None, input=input_text,
                            stdin=None if input_text is not None else subprocess.DEVNULL,
                            env={**os.environ, **env} if env else None)
    except FileNotFoundError as e:
        return {"ok": False, "exit": None, "error": f"not found: {e}"}
    except OSError as e:
        return {"ok": False, "exit": None, "error": f"cannot run {argv[0]}: {e}"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "exit": None, "error": f"timed out after {timeout}s"}
    return {"ok": cp.returncode == 0, "exit": cp.returncode, "stdout": cp.stdout, "stderr": cp.stderr}
