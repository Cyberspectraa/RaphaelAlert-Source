"""Fail closed on common accidental source/release uploads. Not a malware scanner."""
import json
import re
import os
import sys
from pathlib import Path

DENIED_DIRS={'.venv','.buildvenv','__pycache__','logs','data','dist','build','release','.git','.superpowers'}
DENIED_SUFFIXES={'.exe','.dll','.pyd','.pyc','.obj','.pem','.pfx','.key'}
SENSITIVE=re.compile(r'(?i)(?:"|\b)(token|password|secret|api_key)(?:"|\b)\s*[:=]\s*["\']([^"\']+)["\']')

def check_tree(root:Path)->list[str]:
    root=Path(root); issues=[]
    for current, dirs, files in os.walk(root):
        where=Path(current)
        for directory in list(dirs):
            if directory in DENIED_DIRS:
                # Transient test/build caches are not source; never traverse them.
                if directory not in {'__pycache__','.buildvenv','.git','.superpowers'}:
                    issues.append(f'excluded path: {(where/directory).relative_to(root)}')
                dirs.remove(directory)
        for filename in files:
            path=where/filename; rel=path.relative_to(root)
            if path.suffix.lower() in DENIED_SUFFIXES:
                issues.append(f'executable/secret file: {rel}'); continue
            if path.suffix.lower() not in {'.py','.json','.md','.txt','.yml','.yaml','.ps1','.iss','.spec','.bat','.toml','.ini','.lock'}:continue
            text=path.read_text(encoding='utf-8',errors='replace')
            for match in SENSITIVE.finditer(text):
                if match.group(2).strip() not in {'','REDACTED','CHANGE_ME','EXAMPLE'}:
                    issues.append(f'possible credential {match.group(1)} in {rel}')
    return sorted(set(issues))

if __name__=='__main__':
    issues=check_tree(Path(sys.argv[1]) if len(sys.argv)>1 else Path('.'))
    for issue in issues:print(issue)
    if issues:raise SystemExit(1)
    print('Source audit: no blocked files or credential patterns')
