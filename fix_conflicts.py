from pathlib import Path
import re

root = Path(r"d:\surveillance-ok")
skip_dirs = {".git", ".venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache"}
allowed_suffixes = {".py", ".ts", ".tsx", ".js", ".jsx", ".cjs", ".css", ".scss", ".less", ".json", ".yaml", ".yml", ".md", ".txt"}

pattern = re.compile(r"<<<<<<<[^\n]*\n(.*?)\n=======\n(.*?)\n>>>>>>>[^\n]*", re.DOTALL)

changed = []
for p in root.rglob("*"):
    if not p.is_file():
        continue
    if any(part in skip_dirs for part in p.parts):
        continue
    if p.suffix.lower() not in allowed_suffixes:
        continue
    try:
        text = p.read_text(encoding="utf-8")
    except Exception:
        continue
    if "<<<<<<<" not in text or "=======" not in text or ">>>>>>>" not in text:
        continue

    new_text = pattern.sub(lambda m: m.group(1) + "\n" + m.group(2), text)
    if new_text != text:
        p.write_text(new_text, encoding="utf-8")
        changed.append(str(p))

print(f"changed={len(changed)}")
for item in changed:
    print(item)
