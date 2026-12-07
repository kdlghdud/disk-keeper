"""DiskKeeper 단위/통합 테스트 (표준 라이브러리 unittest).

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from diskkeeper import backup, cleaner  # noqa: E402
from diskkeeper.cli import main  # noqa: E402
from diskkeeper.duplicates import find_duplicates  # noqa: E402
from diskkeeper.junk import find_stale_large, find_temp_files  # noqa: E402
from diskkeeper.scanner import scan  # noqa: E402

DAY = 86400


def put(path: Path, data: bytes, age_days: float = 30) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    t = time.time() - age_days * DAY
    os.utime(path, (t, t))
    return path


class TmpCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        # Windows CI의 임시 폴더는 C:\Users\RUNNER~1 같은 짧은 이름일 수 있어 실제 경로로 바꿔 둔다
        self.tmp = Path(self._td.name).resolve()
        self.ws = self.tmp / "ws"

    def tearDown(self):
        self._td.cleanup()


class TestDuplicates(TmpCase):
    def test_identical_files_grouped_and_oldest_kept(self):
        put(self.ws / "a.bin", b"x" * 5000, age_days=100)
        put(self.ws / "sub" / "a_copy.bin", b"x" * 5000, age_days=10)
        put(self.ws / "other.bin", b"y" * 5000)  # 같은 크기, 다른 내용
        groups = find_duplicates(scan([self.ws]).files)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].keep.path.name, "a.bin")
        self.assertEqual([f.path.name for f in groups[0].extras], ["a_copy.bin"])
        self.assertEqual(groups[0].wasted, 5000)

    def test_same_prefix_different_tail_is_not_duplicate(self):
        # 앞 64KB가 같아도 뒷부분이 다르면 중복이 아니다 (부분 해시만 믿으면 안 됨)
        head = b"\0" * (64 * 1024)
        put(self.ws / "log1.dat", head + b"AAAA")
        put(self.ws / "log2.dat", head + b"BBBB")
        self.assertEqual(find_duplicates(scan([self.ws]).files), [])

    @unittest.skipIf(os.name == "nt", "하드 링크 테스트는 POSIX에서만")
    def test_hardlinks_are_not_duplicates(self):
        a = put(self.ws / "a.bin", b"z" * 3000)
        os.link(a, self.ws / "a_link.bin")
        self.assertEqual(find_duplicates(scan([self.ws]).files), [])

    def test_overlapping_roots_not_double_counted(self):
        put(self.ws / "sub" / "only.bin", b"q" * 100)
        res = scan([self.ws, self.ws / "sub"])
        self.assertEqual(len(res.files), 1)


class TestJunk(TmpCase):
    def test_patterns_dirs_and_recent_files(self):
        put(self.ws / "old.tmp", b"1", age_days=30)
        put(self.ws / "~$doc.docx", b"1", age_days=30)
        put(self.ws / "proj" / "__pycache__" / "m.pyc", b"1", age_days=30)
        put(self.ws / "recent.tmp", b"1", age_days=1)       # 최근 → 제외
        put(self.ws / "report.docx", b"1", age_days=30)     # 일반 파일 → 제외
        names = sorted(j.file.path.name for j in find_temp_files(scan([self.ws]).files, min_age_days=7))
        self.assertEqual(names, ["m.pyc", "old.tmp", "~$doc.docx"])

    def test_stale_large(self):
        put(self.ws / "big_old.iso", b"0" * 2048, age_days=800)
        put(self.ws / "big_new.iso", b"0" * 2048, age_days=5)
        put(self.ws / "small_old.txt", b"0", age_days=800)
        stale = find_stale_large(scan([self.ws]).files, min_size=1024, stale_days=365)
        self.assertEqual([f.path.name for f in stale], ["big_old.iso"])


class TestCleaner(TmpCase):
    def _plan(self):
        put(self.ws / "a.bin", b"d" * 4000, age_days=50)
        put(self.ws / "b.bin", b"d" * 4000, age_days=20)
        put(self.ws / "junk.tmp", b"t" * 10, age_days=30)
        files = scan([self.ws]).files
        return cleaner.plan_cleanup(find_duplicates(files), find_temp_files(files))

    def test_dry_run_moves_nothing(self):
        res = cleaner.execute(self._plan(), self.tmp / "q", apply=False)
        self.assertEqual(len(res.moved), 2)
        self.assertTrue((self.ws / "b.bin").exists())
        self.assertFalse((self.tmp / "q").exists())

    def test_apply_then_restore(self):
        res = cleaner.execute(self._plan(), self.tmp / "q", apply=True)
        self.assertEqual(res.freed, 4010)
        self.assertFalse((self.ws / "b.bin").exists())
        self.assertTrue((self.ws / "a.bin").exists())  # 원본은 남는다
        self.assertTrue((res.session_dir / "manifest.json").exists())
        n, problems = cleaner.restore(res.session_dir)
        self.assertEqual((n, problems), (2, []))
        self.assertTrue((self.ws / "b.bin").exists())
        self.assertFalse(res.session_dir.exists())

    def test_file_changed_after_scan_is_skipped(self):
        actions = self._plan()
        put(self.ws / "junk.tmp", b"modified!", age_days=0)
        res = cleaner.execute(actions, self.tmp / "q", apply=True)
        self.assertTrue((self.ws / "junk.tmp").exists())
        self.assertIn("변경", res.skipped[0][1])

    def test_duplicate_kept_if_original_disappears(self):
        actions = self._plan()
        (self.ws / "a.bin").unlink()  # 원본이 사라지면 사본을 지우면 안 된다
        res = cleaner.execute(actions, self.tmp / "q", apply=True)
        self.assertTrue((self.ws / "b.bin").exists())
        self.assertTrue(any("원본" in why for _, why in res.skipped))

    def test_purge(self):
        res = cleaner.execute(self._plan(), self.tmp / "q", apply=True)
        self.assertEqual(cleaner.purge(self.tmp / "q", older_than_days=30, apply=True), [])
        self.assertEqual(len(cleaner.purge(self.tmp / "q", older_than_days=0, apply=True)), 1)
        self.assertFalse(res.session_dir.exists())


class TestBackup(TmpCase):
    def setUp(self):
        super().setUp()
        self.src = self.ws / "Thesis"
        put(self.src / "ch1.md", "서론 내용".encode("utf-8"))
        put(self.src / "data" / "m.csv", b"1,2,3\n" * 100)
        put(self.src / "~$ch1.docx", b"lock")
        put(self.src / "__pycache__" / "x.pyc", b"pyc")
        self.cloud = self.tmp / "OneDrive"
        self.cloud.mkdir()

    def _run(self, **kw):
        return backup.run_backup([{"name": "thesis", "path": str(self.src)}], self.tmp / "bk", keep_last=2,
                                 targets=[{"type": "folder", "path": str(self.cloud)}], **kw)

    def test_zip_contents_manifest_and_upload(self):
        r = self._run()[0]
        self.assertEqual(r.errors, [])
        with zipfile.ZipFile(r.archive) as zf:
            names = sorted(zf.namelist())
            manifest = json.loads(zf.read("_manifest.json"))
        self.assertEqual(names, ["Thesis/ch1.md", "Thesis/data/m.csv", "_manifest.json"])
        self.assertEqual(len(manifest["files"]), 2)
        self.assertTrue((self.cloud / "DiskKeeperBackup" / r.archive.name).exists())

    def test_unchanged_source_is_skipped(self):
        self._run()
        r = self._run()[0]
        self.assertIsNone(r.archive)
        self.assertIn("변경 없음", r.skipped_reason)
        put(self.src / "ch2.md", b"new chapter", age_days=0)
        self.assertIsNotNone(self._run()[0].archive)

    def test_same_second_runs_do_not_overwrite(self):
        runs = [backup.run_backup([{"name": "t", "path": str(self.src)}], self.tmp / "bk2",
                                  keep_last=0, force=True)[0].archive for _ in range(3)]
        self.assertEqual(len(set(runs)), 3)
        self.assertEqual(len(list((self.tmp / "bk2").glob("t_*.zip"))), 3)

    def test_retention_keeps_latest(self):
        for _ in range(4):
            last = self._run(force=True)[0].archive
        local = list((self.tmp / "bk").glob("thesis_*.zip"))
        cloud = list((self.cloud / "DiskKeeperBackup").glob("*.zip"))
        self.assertEqual((len(local), len(cloud)), (2, 2))
        self.assertIn(last.name, [p.name for p in local])
        self.assertTrue((self.cloud / "DiskKeeperBackup" / last.name).exists())

    def test_retention_ignores_identical_mtimes(self):
        # Windows처럼 수정 시각 갱신 단위가 거친 환경: 연달아 만든 백업의 수정 시각이 모두 같아도
        # 가장 오래된 것부터 지워야 한다
        dest = self.tmp / "bk3"
        made = []
        for _ in range(4):
            made.append(backup.run_backup([{"name": "t", "path": str(self.src)}], dest,
                                          keep_last=0, force=True)[0].archive)
            for p in dest.glob("t_*.zip"):
                os.utime(p, (1_700_000_000, 1_700_000_000))
        backup.apply_retention(dest, "t", keep_last=2)
        self.assertEqual(sorted(p.name for p in dest.glob("t_*.zip")), sorted(p.name for p in made[-2:]))

    def test_missing_cloud_folder_reports_error_and_retries_next_time(self):
        r = backup.run_backup([{"name": "t", "path": str(self.src)}], self.tmp / "bk",
                              targets=[{"type": "folder", "path": str(self.tmp / "nope")}])[0]
        self.assertTrue(r.errors and "동기화 폴더" in r.errors[0])
        r2 = backup.run_backup([{"name": "t", "path": str(self.src)}], self.tmp / "bk", targets=[])[0]
        self.assertIsNotNone(r2.archive)  # 실패한 백업은 '완료'로 기록되지 않음


class TestCliEndToEnd(TmpCase):
    def test_sample_workflow(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import make_sample_data
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            with redirect_stdout(io.StringIO()):
                make_sample_data.make(Path("sample_workspace"), small=True)
            cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
            Path("config.json").write_text(json.dumps(cfg), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                rc = main(["run", "-c", "config.json", "--apply"])
            text = out.getvalue()
            self.assertEqual(rc, 0, text)
            self.assertIn("12개", text)  # 중복 4 + 임시 8
            self.assertFalse(Path("sample_workspace/Downloads/tool_installer_v2 (1).exe").exists())
            self.assertTrue(Path("sample_workspace/Documents/~$작성중.docx").exists())  # 최근 임시 파일 보존
            self.assertEqual(len(list(Path("sample_output/FakeOneDrive/DiskKeeperBackup").glob("*.zip"))), 1)
        finally:
            os.chdir(cwd)


if __name__ == "__main__":
    unittest.main()
