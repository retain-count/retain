#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

install_if_missing() {
    local name=$1
    local revision=$2
    if [[ ! -e lib/$name ]]; then
        forge install --root "$PWD" --no-git "$revision"
    fi
}

install_if_missing openzeppelin-contracts OpenZeppelin/openzeppelin-contracts@rev=c64a1edb67b6e3f4a15cca8909c9482ad33a02b0
install_if_missing forge-std foundry-rs/forge-std@rev=7117c90c8cf6c68e5acce4f09a6b24715cea4de6

python3 - <<'PY'
import hashlib
import os
from pathlib import Path

locked = {
    'openzeppelin-contracts': 'a551f61ffee55cc73b0a4e931d783527f1fd993cdb97c42d06ce3e5d02d4b04d',
    'forge-std': 'd7f2c8e404686763c0102ee7fe8b2a64d0686653293c761612279e9f0f88a7e6',
}
for name, expected in locked.items():
    root = Path('lib') / name
    if not root.is_dir() or root.is_symlink():
        raise SystemExit(f'{name} dependency directory missing or linked')
    digest = hashlib.sha256()
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root)
        if '.git' in relative.parts or not (path.is_file() or path.is_symlink()):
            continue
        if path.is_symlink():
            payload = os.readlink(path).encode()
            mode = b'link'
        else:
            payload = path.read_bytes()
            mode = b'executable' if path.stat().st_mode & 0o111 else b'file'
        digest.update(relative.as_posix().encode() + b'\0' + mode + b'\0' + hashlib.sha256(payload).digest())
    if digest.hexdigest() != expected:
        raise SystemExit(f'{name} dependency tree differs from the locked revision')
    print(f'{name} {expected}')
PY
