"""Scan only source and shareable outputs. Never print matching text."""

import re
from pathlib import Path

code = re.compile(
    rb"(?:AIza[\w-]{32,}|AQ\.[\w.-]{35,}|sk-[\w-]{24,}|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----)"
)
files = [Path("README.md"), Path(".env.example"), Path("pyproject.toml"), Path("requirements.lock")]
for folder in ("src", "reports", "tests", "configs", "scripts", ".github"):
    files.extend(Path(folder).rglob("*"))
bad = [p for p in files if p.is_file() and p.suffix != ".pyc" and code.search(p.read_bytes())]
if bad:
    raise SystemExit("Review potential secrets in " + ", ".join(map(str, bad)))
print("No matching key patterns in project sources or reports.")
