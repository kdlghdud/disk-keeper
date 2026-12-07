"""명령줄 인터페이스.

    python -m diskkeeper scan    [경로...]          분석 + 리포트 생성 (아무것도 바꾸지 않음)
    python -m diskkeeper clean   [경로...] [--apply] 중복/임시파일을 격리 폴더로 이동
    python -m diskkeeper restore [세션] [--list]     격리한 파일 되돌리기
    python -m diskkeeper purge   [--apply]           오래된 격리 세션 영구 삭제
    python -m diskkeeper backup  [--force]           중요 폴더 ZIP 백업 + 클라우드 업로드
    python -m diskkeeper run     [--apply]           scan → clean → backup → purge 한 번에 (스케줄러용)
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import __version__
from .backup import run_backup
from .cleaner import execute, list_sessions, plan_cleanup, purge, restore
from .config import load_config
from .duplicates import find_duplicates
from .junk import find_stale_large, find_temp_files
from .report import write_reports
from .scanner import scan
from .utils import fmt_time, human_size

LINE = "─" * 64


def _p(msg: str = "") -> None:
    print(msg, flush=True)


def _analyze(cfg: dict, paths: list[str]):
    roots = paths or cfg["scan_paths"]
    if not roots:
        sys.exit("스캔할 경로가 없습니다. 경로를 인자로 주거나 설정 파일의 scan_paths를 채우세요.")
    excl = [cfg["cleanup"]["quarantine_dir"], cfg["backup"]["dest_dir"], cfg["report_dir"]]
    _p(f"[1/4] 스캔 중: {', '.join(roots)}")
    res = scan(roots, cfg["exclude_dirs"], exclude_paths=excl)
    _p(f"      파일 {len(res.files):,}개, {human_size(res.total_size)} ({res.elapsed:.2f}초, 오류 {len(res.errors)}건)")

    dups = []
    d = cfg["duplicates"]
    if d["enabled"]:
        _p("[2/4] 중복 파일 탐지 중 (크기 → 앞 64KB 해시 → 전체 SHA-256)")
        dups = find_duplicates(res.files, int(d["min_size_kb"] * 1024), d["keep"], res.errors)
        _p(f"      중복 그룹 {len(dups)}개, 낭비 {human_size(sum(g.wasted for g in dups))}")

    temps = []
    t = cfg["temp_files"]
    if t["enabled"]:
        _p(f"[3/4] 임시/캐시 파일 탐지 중 ({t['min_age_days']}일 이상 지난 것만)")
        temps = find_temp_files(res.files, t["patterns"], t["dir_names"], t["min_age_days"])
        _p(f"      {len(temps)}개, {human_size(sum(j.file.size for j in temps))}")

    s = cfg["stale_files"]
    stale = find_stale_large(res.files, int(s["min_size_mb"] * 1024 * 1024), s["stale_days"])
    return res, dups, temps, stale


def _print_summary(res, dups, temps, stale, report_paths) -> None:
    dup_w = sum(g.wasted for g in dups)
    tmp_w = sum(j.file.size for j in temps)
    _p(LINE)
    _p(f" 중복 파일        {sum(len(g.extras) for g in dups):>6}개  {human_size(dup_w):>10}")
    _p(f" 임시/캐시 파일   {len(temps):>6}개  {human_size(tmp_w):>10}")
    _p(f" ▶ 확보 가능 합계          {human_size(dup_w + tmp_w):>10}")
    _p(f" 오래된 대용량    {len(stale):>6}개  {human_size(sum(f.size for f in stale)):>10}  (보관 검토)")
    _p(LINE)
    _p(" 용량 상위 5개 파일")
    for f in res.largest(5):
        _p(f"   {human_size(f.size):>10}  {f.path}")
    if report_paths:
        _p(LINE)
        _p(f" 리포트: {report_paths['summary'].parent}")


def cmd_scan(args, cfg) -> int:
    res, dups, temps, stale = _analyze(cfg, args.paths)
    _p("[4/4] 리포트 작성 중")
    paths = write_reports(Path(cfg["report_dir"]), res, dups, temps, stale, top=args.top)
    _print_summary(res, dups, temps, stale, paths)
    return 0


def cmd_clean(args, cfg) -> int:
    if args.no_dups:
        cfg["duplicates"]["enabled"] = False
    if args.no_temp:
        cfg["temp_files"]["enabled"] = False
    _res, dups, temps, _stale = _analyze(cfg, args.paths)
    apply = args.apply or (args.from_run and cfg["cleanup"]["auto_apply"])
    actions = plan_cleanup(dups, temps)
    _p(f"[4/4] 정리 {'실행' if apply else '미리보기(dry-run)'}: 대상 {len(actions)}개")
    result = execute(actions, Path(cfg["cleanup"]["quarantine_dir"]), apply=apply)
    _p(LINE)
    for m in result.moved[: args.show]:
        _p(f" {'이동' if apply else '예정'}  {human_size(m['size']):>9}  {m['original']}")
        _p(f"        └ {m['reason']}")
    if len(result.moved) > args.show:
        _p(f" ... 외 {len(result.moved) - args.show}개")
    for path, why in result.skipped:
        _p(f" 건너뜀  {path}  ({why})")
    _p(LINE)
    if apply:
        _p(f" {len(result.moved)}개 파일, {human_size(result.freed)} 를 격리 폴더로 옮겼습니다.")
        if result.session_dir:
            _p(f" 되돌리기: python -m diskkeeper restore \"{result.session_dir}\"")
    else:
        _p(f" 실제로 정리하면 {human_size(result.freed)} 를 확보할 수 있습니다.")
        _p(" 실행하려면 같은 명령에 --apply 를 붙이세요. (파일은 격리 폴더로 이동되며 되돌릴 수 있습니다)")
    return 0


def cmd_restore(args, cfg) -> int:
    qroot = Path(cfg["cleanup"]["quarantine_dir"])
    sessions = list_sessions(qroot)
    if args.list or not args.session:
        if not sessions:
            _p(f"격리된 세션이 없습니다. ({qroot})")
        for d, n, size, created in sessions:
            _p(f" {d.name}  {n:>5}개  {human_size(size):>10}  격리일 {fmt_time(created)}")
        if sessions and not args.list:
            _p("\n되돌릴 세션 이름을 인자로 주세요. 예) python -m diskkeeper restore " + sessions[-1][0].name)
        return 0
    target = Path(args.session)
    if not target.is_absolute():
        target = qroot / args.session
    n, problems = restore(target, overwrite=args.overwrite)
    _p(f"{n}개 파일을 원래 위치로 되돌렸습니다.")
    for p, why in problems:
        _p(f" 문제: {p} ({why})")
    return 0 if not problems else 1


def cmd_purge(args, cfg) -> int:
    days = args.days if args.days is not None else cfg["cleanup"]["purge_after_days"]
    targets = purge(Path(cfg["cleanup"]["quarantine_dir"]), days, apply=args.apply)
    verb = "영구 삭제함" if args.apply else "삭제 예정 (--apply 필요)"
    for d, size in targets:
        _p(f" {verb}: {d.name} ({human_size(size)})")
    _p(f"{days}일 지난 격리 세션 {len(targets)}개, {human_size(sum(s for _, s in targets))}")
    return 0


def cmd_backup(args, cfg) -> int:
    b = cfg["backup"]
    if not b["sources"]:
        _p("설정 파일의 backup.sources 가 비어 있습니다.")
        return 1
    _p(f"백업 저장 위치: {b['dest_dir']} (최근 {b['keep_last']}개 보관)")
    results = run_backup(b["sources"], Path(b["dest_dir"]), b["keep_last"], b["targets"],
                         b["excludes"], force=args.force, dry_run=args.dry_run)
    rc = 0
    for r in results:
        _p(LINE)
        _p(f" [{r.name}] {r.source}")
        if r.skipped_reason:
            _p(f"   건너뜀: {r.skipped_reason}")
        if r.archive:
            ratio = (1 - r.zip_bytes / r.raw_bytes) * 100 if r.raw_bytes else 0
            _p(f"   압축: {r.archive.name}  파일 {r.files}개  {human_size(r.raw_bytes)} → "
               f"{human_size(r.zip_bytes)} ({ratio:.0f}% 절감)")
        for u in r.uploaded_to:
            _p(f"   업로드: {u}")
        for o in r.removed_old:
            _p(f"   보관 개수 초과로 삭제: {Path(o).parent.name}/{Path(o).name}")
        for e in r.errors:
            _p(f"   오류: {e}")
            rc = 1
    _p(LINE)
    return rc


def cmd_run(args, cfg) -> int:
    started = time.time()
    _p(f"=== DiskKeeper 자동 실행 ({fmt_time(started)}) ===")
    args.top, args.show, args.no_dups, args.no_temp, args.from_run = 20, 10, False, False, True
    res, dups, temps, stale = _analyze(cfg, args.paths)
    paths = write_reports(Path(cfg["report_dir"]), res, dups, temps, stale)
    _print_summary(res, dups, temps, stale, paths)
    apply = args.apply or cfg["cleanup"]["auto_apply"]
    result = execute(plan_cleanup(dups, temps), Path(cfg["cleanup"]["quarantine_dir"]), apply=apply)
    _p(f"정리: {len(result.moved)}개 {human_size(result.freed)} "
       f"{'격리 완료' if apply else '(미리보기 — auto_apply=false)'}")
    rc = 0
    if cfg["backup"]["sources"]:
        args.force, args.dry_run = False, False
        rc = cmd_backup(args, cfg)
    if apply:
        args.days = None
        cmd_purge(args, cfg)
    _p(f"완료 ({time.time() - started:.1f}초)")
    return rc


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="diskkeeper", description="PC 용량 확보 및 백업 자동화 도구")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--config", help="설정 파일(JSON) 경로")
    common.add_argument("--min-age-days", type=float,
                        help="이 일수보다 최근에 수정된 임시 파일은 제외 (기본: 설정값 7)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("scan", parents=[common], help="분석 및 리포트 생성 (읽기 전용)")
    sp.add_argument("paths", nargs="*")
    sp.add_argument("--top", type=int, default=20, help="대용량 파일 상위 N개 (기본 20)")
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser("clean", parents=[common], help="중복/임시 파일을 격리 폴더로 이동")
    sp.add_argument("paths", nargs="*")
    sp.add_argument("--apply", action="store_true", help="실제로 이동 (없으면 미리보기)")
    sp.add_argument("--no-dups", action="store_true", help="중복 파일은 정리하지 않음")
    sp.add_argument("--no-temp", action="store_true", help="임시 파일은 정리하지 않음")
    sp.add_argument("--show", type=int, default=30, help="화면에 보여줄 항목 수")
    sp.set_defaults(func=cmd_clean, from_run=False)

    sp = sub.add_parser("restore", parents=[common], help="격리한 파일 되돌리기")
    sp.add_argument("session", nargs="?", help="세션 이름 또는 경로 (생략 시 목록 표시)")
    sp.add_argument("--list", action="store_true")
    sp.add_argument("--overwrite", action="store_true", help="원래 위치에 파일이 있어도 덮어쓰기")
    sp.set_defaults(func=cmd_restore)

    sp = sub.add_parser("purge", parents=[common], help="오래된 격리 세션 영구 삭제")
    sp.add_argument("--days", type=float, help="며칠 지난 세션을 지울지 (기본: 설정값)")
    sp.add_argument("--apply", action="store_true")
    sp.set_defaults(func=cmd_purge)

    sp = sub.add_parser("backup", parents=[common], help="중요 폴더 날짜별 ZIP 백업 + 업로드")
    sp.add_argument("--force", action="store_true", help="변경이 없어도 백업")
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(func=cmd_backup)

    sp = sub.add_parser("run", parents=[common], help="scan → clean → backup → purge 일괄 실행")
    sp.add_argument("paths", nargs="*")
    sp.add_argument("--apply", action="store_true", help="정리를 실제로 실행")
    sp.set_defaults(func=cmd_run)
    return ap


def main(argv: list[str] | None = None) -> int:
    # Windows 콘솔(cp949)에서 출력 불가 문자로 죽지 않도록
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:  # pragma: no cover
            pass
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config)
    if args.min_age_days is not None:
        cfg["temp_files"]["min_age_days"] = args.min_age_days
    return args.func(args, cfg)
