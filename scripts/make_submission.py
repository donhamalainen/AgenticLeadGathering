"""Build the course submission zip safely: no API keys, no secrets, no run outputs.

    python scripts/make_submission.py --out ~/Desktop/submission.zip \
        --extra "Final project report.docx" "AI Engineering - Agents.pptx"
    python scripts/make_submission.py --check      # only scan (also run by the git pre-commit hook)

What it does:
1. Copies the project WITHOUT .env (the API key), .venv, outputs (run results with real
   people's contact details), caches and OS files. .env.example is kept, with placeholder values.
2. Scans every file that goes into the zip, including the text inside .docx/.pptx files, for
   secrets: the key value from your .env, anything that looks like an API key, tokens or
   private keys.
3. Stops WITHOUT writing the zip if anything suspicious is found, and lists where it was.
"""

from __future__ import annotations

import argparse
import io
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PLACEHOLDER = b"your-lehmus-api-key-here"
EXCLUDE_DIRS = {".venv", "venv", "__pycache__", ".pytest_cache", ".git", ".idea", ".vscode"}
EXCLUDE_FILES = {".env", ".DS_Store"}
SECRET_PATTERNS = [
    re.compile(rb"cm" + rb"_api_[A-Za-z0-9]{10,}"),             # Lehmus AI keys (prefix split on purpose)
    re.compile(rb"sk-[A-Za-z0-9_-]{20,}"),                     # OpenAI-style keys
    re.compile(rb"Bearer\s+[A-Za-z0-9._-]{20,}"),             # bearer tokens
    re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),        # private keys
    re.compile(rb"(?i)(api[_-]?key|token|secret|password)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{24,}"),
]


def included_files(root: Path) -> list[Path]:
    files = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in EXCLUDE_DIRS for part in rel.parts) or not path.is_file():
            continue
        if path.name in EXCLUDE_FILES or (path.name.startswith(".env") and path.name != ".env.example"):
            continue
        if rel.parts[0] == "outputs" and path.name != ".gitkeep":
            continue
        files.append(path)
    return files


def own_key_values() -> list[bytes]:
    """The real values from .env, so they are found even if they don't match a pattern."""
    env = ROOT / ".env"
    values = []
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                if any(w in key.upper() for w in ("KEY", "TOKEN", "SECRET", "PASSWORD")) and len(value.strip()) > 8:
                    values.append(value.strip().encode())
    return values


def contents_to_scan(path: Path) -> bytes:
    data = path.read_bytes()
    if path.suffix.lower() in (".docx", ".pptx", ".xlsx"):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:  # Office files are zips of XML
            data = b"\n".join(zf.read(n) for n in zf.namelist() if n.endswith((".xml", ".rels")))
    return data


def find_secrets(path: Path, known: list[bytes]) -> list[str]:
    data = contents_to_scan(path)
    hits = [f"value from your .env ({k[:6].decode(errors='ignore')}...)" for k in known if k in data]
    for pat in SECRET_PATTERNS:
        for m in pat.finditer(data):
            if PLACEHOLDER in m.group(0):
                continue
            hits.append(m.group(0)[:16].decode(errors="ignore") + "...")
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="Path of the zip to create")
    ap.add_argument("--check", action="store_true", help="Only scan the project for secrets; write nothing")
    ap.add_argument("--extra", nargs="*", default=[], help="Extra files for the zip root (report, agents table)")
    args = ap.parse_args()

    if not args.check and not args.out:
        ap.error("give --out FILE, or --check to only scan")
    known = own_key_values()
    project_files = included_files(ROOT)
    extras = [Path(e).expanduser() for e in args.extra]
    for e in extras:
        if not e.is_file():
            print(f"Missing file: {e}")
            return 1

    problems = []
    for path in [*project_files, *extras]:
        for hit in find_secrets(path, known):
            problems.append(f"  {path}: {hit}")
    example = ROOT / ".env.example"
    if example.exists() and "your-lehmus-api-key-here" not in example.read_text(encoding="utf-8"):
        problems.append("  .env.example: the API key line must keep the placeholder 'your-lehmus-api-key-here'")
    if problems:
        print("STOP - possible secrets found" + ("" if args.check else ", the zip was NOT created") + ":")
        print("\n".join(problems))
        return 2
    if args.check:
        print(f"OK - {len(project_files)} files scanned, no API keys or tokens found.")
        return 0

    out = Path(args.out).expanduser()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in project_files:
            zf.write(path, Path(ROOT.name) / path.relative_to(ROOT))
        for e in extras:
            zf.write(e, e.name)
    names = zipfile.ZipFile(out).namelist()
    assert not any(n.endswith("/.env") or n == ".env" for n in names)
    print(f"OK - {out} ({len(names)} files). Checked: no .env, no API keys or tokens, no run outputs.")
    print(f"Excluded on purpose: .env, .venv, outputs/ (run results with personal data), caches.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
