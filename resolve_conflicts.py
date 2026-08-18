from pathlib import Path
import re

from pathlib import Path

# Scan repository for files containing git conflict markers and resolve them
files = []
dirs_to_scan = ['frigate', 'web', 'migrations', 'scripts']
for d in dirs_to_scan:
    dir_path = Path(d)
    if not dir_path.exists():
        continue
    for p in dir_path.rglob('*'):
        if 'node_modules' in p.as_posix() or '.venv' in p.as_posix() or '.git' in p.as_posix():
            continue
        try:
            if not p.is_file():
                continue
        except Exception:
            continue
        if p.suffix.lower() in ('.py', '.ts', '.tsx', '.json', '.cjs', '.css'):
            try:
                text = p.read_text(encoding='utf-8')
            except Exception:
                continue
            if '<<<<<<< Updated upstream' in text:
                files.append(str(p))
marker_start = '<<<<<<< Updated upstream'
marker_middle = '======='
marker_end = '>>>>>>> Stashed changes'

for f in files:
    path = Path(f)
    text = path.read_text(encoding='utf-8')
    if marker_start not in text:
        print(f'NO CONFLICTS {f}')
        continue
    out = ''
    i = 0
    while True:
        start = text.find(marker_start, i)
        if start == -1:
            out += text[i:]
            break
        out += text[i:start]
        mid = text.find(marker_middle, start)
        end = text.find(marker_end, mid)
        if mid == -1 or end == -1:
            print(f'WARNING malformed conflict in {f}; skipping')
            out = text
            break
        head = text[start+len(marker_start):mid]
        other = text[mid+len(marker_middle):end]
        # Keep both sides (head then other) to preserve changes from both branches
        out += head + other
        i = end + len(marker_end)
    path.write_text(out, encoding='utf-8')
    print(f'RESOLVED {f}')
