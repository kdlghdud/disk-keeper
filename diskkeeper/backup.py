"""중요 폴더를 날짜별 ZIP으로 압축하고 클라우드로 업로드한다.

클라우드 업로드 방식
  - folder : OneDrive / Google Drive / Dropbox 데스크톱 앱의 동기화 폴더로 복사
             (앱이 알아서 클라우드에 올려 주므로 API 키가 필요 없다)
  - rclone : rclone이 설치되어 있으면 `rclone copyto` 로 원격 저장소에 직접 업로드
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .utils import sha256_file, timestamp

STATE_FILE = ".diskkeeper_backup_state.json"
DEFAULT_BACKUP_EXCLUDES = ["*.tmp", "~$*", "Thumbs.db", ".DS_Store", "__pycache__", ".git", "node_modules"]


@dataclass
class BackupResult:
    name: str
    source: Path
    archive: Path | None = None
    files: int = 0
    raw_bytes: int = 0
    zip_bytes: int = 0
    skipped_reason: str = ""
    uploaded_to: list[str] = field(default_factory=list)
    removed_old: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _iter_files(src: Path, excludes: list[str]) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(src):
        # 제외 패턴에 걸리는 하위 폴더는 내려가지 않는다
        dirnames[:] = sorted(d for d in dirnames if not any(fnmatch.fnmatch(d, p) for p in excludes))
        for name in sorted(filenames):
            if any(fnmatch.fnmatch(name, p) for p in excludes):
                continue
            p = Path(dirpath) / name
            if p.is_file() and not p.is_symlink():
                yield p


def fingerprint(src: Path, excludes: list[str]) -> str:
    """폴더 내용의 지문. (경로, 크기, 수정시각)이 하나도 안 바뀌었으면 같은 값."""
    h = hashlib.sha256()
    for p in _iter_files(src, excludes):
        st = p.stat()
        h.update(f"{p.relative_to(src).as_posix()}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def make_archive(src: Path, dest_dir: Path, name: str, excludes: list[str]) -> tuple[Path, int, int]:
    """src 를 dest_dir/name_YYYYmmdd_HHMMSS.zip 으로 압축. 각 파일 SHA-256을 _manifest.json에 담는다."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = timestamp()
    final = dest_dir / f"{name}_{stamp}.zip"
    # 같은 초에 여러 번 실행되면 -2, -3 ... 번호를 붙인다. 지운 번호도 다시 쓰지 않도록
    # 남아 있는 같은 시각 백업 중 가장 큰 번호 + 1 을 쓴다.
    same = [k[1] for k in (_archive_key(name, p.name) for p in dest_dir.iterdir()) if k and k[0] == stamp]
    n = max(same) + 1 if same else 1
    if n > 1:
        final = dest_dir / f"{name}_{stamp}-{n}.zip"
    tmp = final.with_name(final.name + ".part")
    manifest, raw = [], 0
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6,
                         strict_timestamps=False) as zf:  # 1980년 이전 시각 파일도 허용
        for p in _iter_files(src, excludes):
            arc = f"{src.name}/{p.relative_to(src).as_posix()}"
            zf.write(p, arc)
            size = p.stat().st_size
            raw += size
            manifest.append({"path": arc, "size": size, "sha256": sha256_file(p)})
        zf.writestr("_manifest.json", json.dumps(
            {"source": str(src), "files": manifest}, ensure_ascii=False, indent=2))
    # 압축 파일 무결성 검사 (CRC)
    with zipfile.ZipFile(tmp) as zf:
        bad = zf.testzip()
        if bad:
            tmp.unlink(missing_ok=True)
            raise OSError(f"압축 검증 실패: {bad}")
    tmp.replace(final)  # 완성된 뒤에만 정식 이름으로 (중간에 끊겨도 반쪽 zip이 남지 않음)
    return final, len(manifest), raw


def _archive_key(name: str, filename: str) -> tuple[str, int] | None:
    """'name_YYYYmmdd_HHMMSS[-n].zip' -> ('YYYYmmdd_HHMMSS', n). 형식이 다르면 None."""
    m = re.fullmatch(rf"{re.escape(name)}_(\d{{8}}_\d{{6}})(?:-(\d+))?\.zip", filename)
    return (m.group(1), int(m.group(2) or 1)) if m else None


def apply_retention(folder: Path, name: str, keep_last: int) -> list[str]:
    """name_*.zip 중 최신 keep_last 개만 남긴다."""
    if keep_last <= 0 or not folder.is_dir():
        return []
    # 수정 시각이 아니라 파일 이름(시각+번호)으로 정렬한다. Windows는 수정 시각 갱신 단위가
    # 거칠어서 연달아 만든 파일의 수정 시각이 같을 수 있기 때문이다.
    keyed = [(k, p) for p in folder.iterdir() if (k := _archive_key(name, p.name))]
    archives = [p for _, p in sorted(keyed)]
    old = archives[:-keep_last] if len(archives) > keep_last else []
    for p in old:
        p.unlink()
    return [str(p) for p in old]


def upload(archive: Path, target: dict, name: str, keep_last: int) -> tuple[str, list[str]]:
    kind = target.get("type", "folder")
    if kind == "folder":
        dest_dir = Path(os.path.expandvars(target["path"])).expanduser()
        if not dest_dir.exists():
            raise FileNotFoundError(f"동기화 폴더가 없습니다: {dest_dir}")
        dest_dir = dest_dir / target.get("subdir", "DiskKeeperBackup")
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / archive.name
        part = dest.with_name(dest.name + ".part")
        shutil.copy2(archive, part)
        if sha256_file(part) != sha256_file(archive):
            part.unlink(missing_ok=True)
            raise OSError("업로드 사본의 해시가 원본과 다릅니다")
        part.replace(dest)
        removed = apply_retention(dest_dir, name, keep_last)
        return str(dest), removed
    if kind == "rclone":
        exe = shutil.which(target.get("rclone_path", "rclone"))
        if not exe:
            raise FileNotFoundError("rclone 이 설치되어 있지 않습니다 (https://rclone.org)")
        remote = target["remote"].rstrip("/") + "/" + archive.name
        subprocess.run([exe, "copyto", str(archive), remote, "--checksum"], check=True,
                       capture_output=True, text=True)
        return remote, []
    raise ValueError(f"알 수 없는 업로드 방식: {kind}")


def run_backup(
    sources: list[dict],
    dest_dir: Path,
    keep_last: int = 7,
    targets: list[dict] | None = None,
    excludes: list[str] | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> list[BackupResult]:
    dest_dir = Path(dest_dir).expanduser().resolve()
    excludes = DEFAULT_BACKUP_EXCLUDES if excludes is None else excludes
    state_path = dest_dir / STATE_FILE
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    results: list[BackupResult] = []

    for s in sources:
        src = Path(os.path.expandvars(s["path"])).expanduser().resolve()
        name = s.get("name") or src.name
        r = BackupResult(name=name, source=src)
        results.append(r)
        if not src.is_dir():
            r.errors.append(f"원본 폴더 없음: {src}")
            continue
        fp = fingerprint(src, excludes)
        if not force and state.get(name) == fp:
            r.skipped_reason = "지난 백업 이후 변경 없음"
            continue
        if dry_run:
            r.skipped_reason = "dry-run (실제 압축 안 함)"
            continue
        try:
            r.archive, r.files, r.raw_bytes = make_archive(src, dest_dir, name, excludes)
            r.zip_bytes = r.archive.stat().st_size
        except OSError as e:
            r.errors.append(f"압축 실패: {e}")
            continue
        r.removed_old += apply_retention(dest_dir, name, keep_last)
        for t in targets or []:
            try:
                where, removed = upload(r.archive, t, name, keep_last)
                r.uploaded_to.append(where)
                r.removed_old += removed
            except (OSError, ValueError, subprocess.CalledProcessError) as e:
                detail = getattr(e, "stderr", "") or str(e)
                r.errors.append(f"업로드 실패({t.get('type')}): {detail.strip()}")
        if not r.errors:  # 업로드까지 성공해야 '백업 완료'로 기록 → 실패 시 다음 실행에서 재시도
            state[name] = fp

    if not dry_run:
        dest_dir.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return results
