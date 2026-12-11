#!/usr/bin/env python3
"""Verify original archive files byte-for-byte. Run before foundation integration only."""
from pathlib import Path
import hashlib, json, argparse

def verify(repo: Path, manifest: Path):
    expected=json.loads(manifest.read_text(encoding='utf-8'))['files']
    errors=[]
    for path,sha in expected.items():
        p=repo/path
        if not p.is_file() or p.is_symlink(): errors.append(f'MISSING/UNSAFE {path}'); continue
        if hashlib.sha256(p.read_bytes()).hexdigest()!=sha: errors.append(f'DIFFERENT {path}')
    if errors: raise RuntimeError('Baseline mismatch; STOP, do not overwrite:\n'+'\n'.join(errors))
    return len(expected)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',type=Path,required=True); a=p.parse_args()
    manifest=Path(__file__).resolve().parents[1]/'docs/phase2/BASELINE_MANIFEST.json'
    print(f'OK: {verify(a.repo.resolve(),manifest)} original files byte-identical.')
