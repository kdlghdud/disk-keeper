"""데모용 더미 데이터 생성기.

실제 PC를 건드리지 않고 DiskKeeper를 시험할 수 있도록
중복 파일, 임시 파일, 캐시 폴더, 오래된 대용량 파일이 섞인 가짜 작업 폴더를 만든다.

    python scripts/make_sample_data.py                 # ./sample_workspace (약 30 MB)
    python scripts/make_sample_data.py --small --out sample_data   # 저장소에 포함된 1 MB 미만 버전

※ git은 파일의 수정 시각을 보존하지 않는다. '7일 지난 임시 파일', '1년 넘은 파일' 판정은
  수정 시각을 쓰므로, 이 스크립트가 파일마다 수정 시각을 과거로 직접 설정한다.
"""
from __future__ import annotations

import argparse
import os
import random
import shutil
import sys
import time
from pathlib import Path

DAY = 86400


def write(path: Path, data: bytes, age_days: float, now: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    t = now - age_days * DAY
    os.utime(path, (t, t))


def make(out: Path, small: bool, seed: int = 42) -> None:
    rnd = random.Random(seed)
    now = time.time()
    k = 1 if small else 16  # 용량 배율

    def blob(kb: int) -> bytes:
        return rnd.randbytes(kb * 1024 * k) if hasattr(rnd, "randbytes") else os.urandom(kb * 1024 * k)

    def text(lines: int, title: str) -> bytes:
        body = [f"{title} - line {i}: 측정값 {rnd.uniform(0, 5):.4f} V" for i in range(lines)]
        return ("\n".join(body) + "\n").encode("utf-8")

    if out.exists():
        shutil.rmtree(out)

    # ── 중요 문서 (백업 대상) ─────────────────────────────
    thesis = out / "Documents" / "Thesis"
    write(thesis / "chapter1_서론.md", text(200, "서론"), 3, now)
    write(thesis / "chapter2_실험.md", text(400, "실험"), 1, now)
    write(thesis / "data" / "measurement_25C.csv", text(800, "25C"), 10, now)
    write(thesis / "data" / "measurement_85C.csv", text(800, "85C"), 10, now)
    write(thesis / "figures" / "bode_plot.png", blob(40), 5, now)
    write(thesis / "~$chapter1_서론.docx", b"lock", 20, now)          # 백업에서 제외되어야 함

    # ── 중복 파일 ──────────────────────────────────────
    report = blob(120)
    write(out / "Documents" / "Reports" / "분기보고서_최종.pdf", report, 90, now)
    write(out / "Documents" / "Reports" / "분기보고서_최종 - 복사본.pdf", report, 60, now)
    write(out / "Downloads" / "분기보고서_최종.pdf", report, 30, now)

    installer = blob(300)
    write(out / "Downloads" / "tool_installer_v2.exe", installer, 200, now)
    write(out / "Downloads" / "tool_installer_v2 (1).exe", installer, 150, now)

    photo = blob(80)
    write(out / "Pictures" / "IMG_0001.jpg", photo, 400, now)
    write(out / "Pictures" / "backup_old" / "IMG_0001.jpg", photo, 380, now)

    # 크기는 같지만 내용이 다른 파일 (중복으로 잡히면 안 됨)
    write(out / "Downloads" / "firmware_A.bin", blob(64), 40, now)
    write(out / "Downloads" / "firmware_B.bin", blob(64), 40, now)

    # ── 임시 / 캐시 파일 ────────────────────────────────
    proj = out / "Projects" / "adc_logger"
    write(proj / "main.py", b"print('adc logger')\n", 15, now)
    write(proj / "__pycache__" / "main.cpython-311.pyc", blob(8), 15, now)
    write(proj / "__pycache__" / "utils.cpython-311.pyc", blob(6), 15, now)
    write(proj / "build" / "link_map.tmp", blob(50), 25, now)
    write(proj / "crash_20260301.dmp", blob(200), 45, now)
    write(out / "Documents" / "~$회의록.docx", b"owner-lock", 30, now)
    write(out / "Pictures" / "Thumbs.db", blob(10), 100, now)
    write(out / "Downloads" / "dataset_part.crdownload", blob(150), 20, now)
    # 최근 임시 파일: '지금 사용 중'일 수 있으므로 정리 대상에서 빠져야 함
    write(out / "Documents" / "~$작성중.docx", b"editing", 0.1, now)

    # ── 오래된 대용량 파일 (보관 검토 후보) ──────────────────
    write(out / "Projects" / "old_sim" / "em_sweep_result_2023.dat", blob(400), 700, now)
    write(out / "Downloads" / "ubuntu-22.04-desktop.iso", blob(350), 500, now)

    # ── 가짜 클라우드 동기화 폴더 (OneDrive 역할) ────────────
    (out.parent / "sample_output" / "FakeOneDrive").mkdir(parents=True, exist_ok=True)

    total = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"생성 완료: {out}  (파일 {sum(1 for p in out.rglob('*') if p.is_file())}개, {total / 1024 / 1024:.1f} MB)")


if __name__ == "__main__":
    # Windows 콘솔/CI(cp1252 등)에서 한글 출력 때문에 죽지 않도록
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="sample_workspace")
    ap.add_argument("--small", action="store_true", help="용량을 1/32로 줄인 버전")
    a = ap.parse_args()
    make(Path(a.out), a.small)
