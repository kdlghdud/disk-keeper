# DiskKeeper: PC 용량 확보 및 백업 자동화 도구

> LLM 코딩 에이전트(Claude Code)를 활용해 만든 Python CLI 도구입니다.
> 하드디스크를 차지하는 **중복 파일**과 **오래된 임시 파일**을 찾아 안전하게 정리하고,
> **중요 작업 폴더를 날짜별 ZIP으로 압축해 클라우드(OneDrive, Google Drive 등)에 자동 백업**합니다.

- 발표 자료: [`docs/DiskKeeper_발표자료.pptx`](docs/DiskKeeper_발표자료.pptx) / [`docs/DiskKeeper_발표자료.pdf`](docs/DiskKeeper_발표자료.pdf)
- 개발 과정 기록 (프롬프트·디버깅 전체): [`docs/DEVELOPMENT_LOG.md`](docs/DEVELOPMENT_LOG.md)
- 실행 결과 예시 리포트: [`examples/sample_report/summary.md`](examples/sample_report/summary.md)

---

## 1. 프로젝트 개요

| 항목 | 내용 |
|---|---|
| 문제 | 다운로드 폴더의 같은 설치 파일, `보고서 - 복사본.pdf`, 빌드 캐시, 크래시 덤프가 쌓여 디스크가 부족해짐. 백업은 손으로 하다 보니 자주 빠짐 |
| 목표 | ① 무엇이 공간을 차지하는지 **리포트**로 보여 주고 ② 지워도 되는 파일만 **되돌릴 수 있게** 정리하고 ③ 중요한 폴더는 **매일 자동 백업** |
| 기술 | Python 3.11 이상, **표준 라이브러리만 사용** (설치할 패키지 없음) |
| 개발 방식 | Claude Code에 요구사항을 프롬프트로 주고, 설계 → 구현 → 테스트 → 디버깅을 반복 |

## 2. 주요 기능

| 명령 | 기능 | 파일 변경 |
|---|---|---|
| `scan` | 전체 용량, 상위 대용량 파일, 폴더·확장자별 용량, 중복·임시·오래된 파일을 분석하고 Markdown + CSV 리포트 생성 | 없음 (읽기 전용) |
| `clean` | 중복 사본과 임시 파일을 **격리 폴더로 이동** (기본은 미리보기, `--apply` 시 실행) | 격리 폴더로 이동 |
| `restore` | 격리한 파일을 원래 위치로 되돌리기 | 복원 |
| `purge` | 격리한 지 N일(기본 30일) 지난 파일을 영구 삭제 | 삭제 |
| `backup` | 중요 폴더를 `이름_YYYYmmdd_HHMMSS.zip`으로 압축하고 클라우드 동기화 폴더나 rclone으로 업로드, 최근 N개만 보관 | ZIP 생성 |
| `run` | `scan → clean → backup → purge`를 한 번에 실행 (작업 스케줄러·cron 용) | 설정에 따름 |

**탐지 방식**

- **중복 파일**: `파일 크기 → 앞 64KB 해시 → 전체 SHA-256` 3단계로 걸러서, 크기가 다른 파일은 아예 읽지 않습니다. 하드 링크는 중복으로 세지 않고, 원본은 가장 오래된 파일로 남깁니다 (`keep` 옵션으로 변경 가능).
- **임시 파일**: `*.tmp`, `~$*`, `*.dmp`, `*.crdownload`, `Thumbs.db`, `__pycache__/` 같은 패턴 중 **7일 이상 지난 것만** 대상으로 합니다. 지금 열려 있는 Office 잠금 파일은 건드리지 않습니다.
- **오래된 대용량 파일**: 1년 이상 수정되지 않은 큰 파일은 **보관 검토 후보로 보고만** 하고 자동으로 지우지 않습니다.

**안전 장치**

1. 기본 동작은 **dry-run(미리보기)** 이고, `--apply`를 붙여야 실제로 파일을 옮깁니다.
2. 파일을 바로 지우지 않고 **격리 폴더로 이동**한 뒤 `manifest.json`에 기록하므로 `restore`로 언제든 되돌릴 수 있습니다.
3. 이동 직전에 **크기와 수정 시각을 다시 확인**하고, 중복 파일은 **원본과 해시를 다시 비교**합니다. 스캔 뒤에 바뀐 파일이나 원본이 사라진 사본은 건너뜁니다.
4. 백업은 `.part` 임시 이름으로 쓰고, 압축 CRC 검사와 업로드 사본 해시 비교를 통과한 뒤에만 정식 이름으로 바꿉니다.
5. 내용이 바뀌지 않은 폴더는 백업을 건너뛰고, 업로드에 실패하면 다음 실행에서 다시 시도합니다.

## 3. 저장소 구조

```
disk-keeper/
├── diskkeeper/              # 본체 패키지
│   ├── scanner.py           #   폴더 재귀 탐색, 용량 통계
│   ├── duplicates.py        #   3단계 중복 탐지
│   ├── junk.py              #   임시/캐시/오래된 대용량 파일 분류
│   ├── cleaner.py           #   격리 이동, 복원, 영구 삭제
│   ├── backup.py            #   날짜별 ZIP, 보관 개수 관리, 클라우드 업로드
│   ├── report.py            #   Markdown + CSV 리포트
│   ├── config.py            #   JSON 설정 로드 (기본값 병합, 환경변수, 상대경로 처리)
│   └── cli.py               #   명령줄 인터페이스
├── sample_data/             # 바로 테스트해 볼 수 있는 더미 데이터 (2.5 MB)
├── scripts/make_sample_data.py  # 수정 시각까지 설정된 데모 데이터 생성기
├── config.example.json      # 데모용 설정 (sample_workspace 대상)
├── config.windows.example.json  # 실사용 설정 예시 (Windows)
├── scheduling/              # Windows 작업 스케줄러 / cron 등록 스크립트
├── tests/                   # unittest 18개 (단위 + 통합)
├── examples/sample_report/  # 실제 실행으로 만든 리포트 예시
├── docs/                    # 발표 자료, 개발 기록, 실행 화면 캡처
├── .github/workflows/ci.yml # GitHub Actions: 린트 + 3개 OS × 2개 Python 버전 테스트
└── requirements.txt
```

## 4. 실행 환경 설정

- Python **3.11 이상** (Windows, macOS, Linux)
- 본체 실행에 **추가 패키지가 필요 없습니다.** `requirements.txt`에는 린트용 `ruff`만 들어 있습니다(선택 사항).
- Google Drive 등으로 직접 올리려면 [rclone](https://rclone.org)을 설치하고 `rclone config`로 원격 저장소를 등록하세요 (선택 사항). OneDrive나 Google Drive 데스크톱 앱의 동기화 폴더를 쓰면 rclone 없이도 됩니다.

```bash
git clone https://github.com/kdlghdud/disk-keeper.git
cd disk-keeper
python --version              # 3.11 이상인지 확인
pip install -r requirements.txt   # 선택: 린트 도구
```

## 5. 빠른 시작 (데모 데이터로 5분 안에 체험)

실제 PC 파일은 건드리지 않고, 가짜 작업 폴더를 만들어서 모든 기능을 시험합니다.

```bash
# 1) 데모 데이터 생성: 중복·임시·오래된 파일이 섞인 sample_workspace/ (약 38 MB)
python scripts/make_sample_data.py

# 2) 분석 + 리포트 (아무 파일도 바꾸지 않음)
python -m diskkeeper scan -c config.example.json

# 3) 정리 미리보기 → 실제 정리 (격리 폴더로 이동)
python -m diskkeeper clean -c config.example.json
python -m diskkeeper clean -c config.example.json --apply

# 4) 되돌리기
python -m diskkeeper restore -c config.example.json --list
python -m diskkeeper restore -c config.example.json <세션이름>

# 5) 날짜별 ZIP 백업 + 가짜 OneDrive 폴더로 업로드
python -m diskkeeper backup -c config.example.json

# 6) 전체 자동 실행 (스케줄러가 매일 부르는 명령)
python -m diskkeeper run -c config.example.json --apply
```

결과는 `sample_output/` 아래에 생깁니다 (`reports/`, `quarantine/`, `backups/`, `FakeOneDrive/`).

> **`sample_data/` 폴더를 바로 쓰는 경우**
> git은 파일 수정 시각을 보존하지 않아서, clone한 직후에는 모든 파일이 "방금 수정된 파일"로 보입니다.
> 그래서 7일 기준 임시 파일 판정이 동작하지 않으니 `--min-age-days 0`을 붙여서 실행하세요.
> ```bash
> python -m diskkeeper scan sample_data --min-age-days 0
> ```
> 수정 시각까지 재현하려면 위 1)의 생성 스크립트를 쓰는 것을 권장합니다.

### 실행 화면

| 분석 (`scan`) | 백업 (`backup`) |
|---|---|
| ![scan](docs/images/01_scan.png) | ![backup](docs/images/04_backup.png) |

| 정리 실행 (`clean --apply`) | 테스트 (18개 통과) |
|---|---|
| ![clean](docs/images/03_clean_apply.png) | ![tests](docs/images/05_tests.png) |

## 6. 내 PC에 적용하기

1. `config.windows.example.json`을 복사해서 `config.json`으로 저장합니다 (`config.json`은 `.gitignore`에 들어 있어 커밋되지 않습니다).
2. `scan_paths`(정리할 폴더), `backup.sources`(백업할 폴더), `backup.targets`(OneDrive 경로 등)를 본인 환경에 맞게 고칩니다. `%USERPROFILE%`, `%OneDrive%`, `~` 같은 표기를 쓸 수 있습니다.
3. 처음에는 `scan`과 `clean`(미리보기)으로 결과를 확인합니다.
4. 결과가 괜찮으면 `"auto_apply": true`로 바꾸고 스케줄러에 등록합니다.

```powershell
# Windows: 매일 오전 9시 자동 실행 등록
powershell -ExecutionPolicy Bypass -File scheduling\register_windows_task.ps1
```
```bash
# macOS / Linux
crontab -e    # scheduling/crontab.example 내용을 추가
```

### 주요 설정 항목

| 키 | 기본값 | 설명 |
|---|---|---|
| `scan_paths` | `[]` | 분석·정리할 폴더 목록 |
| `exclude_dirs` | `.git`, `node_modules` 등 | 건너뛸 폴더 이름 패턴 (기본 목록에 추가됨) |
| `duplicates.min_size_kb` | `1` | 이보다 작은 파일은 중복 검사 제외 |
| `duplicates.keep` | `oldest` | 남길 원본: `oldest`, `newest`, `shortest-path` |
| `temp_files.min_age_days` | `7` | 이 기간보다 최근 임시 파일은 보존 |
| `stale_files.min_size_mb` / `stale_days` | `100` / `365` | 오래된 대용량 파일 기준 |
| `cleanup.quarantine_dir` | `~/.diskkeeper_quarantine` | 격리 폴더 |
| `cleanup.purge_after_days` | `30` | 격리 후 영구 삭제까지 기간 |
| `cleanup.auto_apply` | `false` | `run` 명령에서 정리를 실제로 실행할지 |
| `backup.keep_last` | `7` | 원본 폴더별로 남길 백업 개수 |
| `backup.targets` | `[]` | `{"type": "folder", "path": ...}` 또는 `{"type": "rclone", "remote": "gdrive:경로"}` |

## 7. 테스트와 CI

```bash
python -m unittest discover -s tests -v   # 18개 테스트
ruff check .                              # 린트
```

`.github/workflows/ci.yml`이 push할 때마다 **린트 + (Ubuntu, Windows, macOS) × (Python 3.11, 3.13) 테스트 + 데모 실행**을 자동으로 돌립니다.

테스트가 확인하는 내용: 중복 판정(앞 64KB가 같아도 뒷부분이 다르면 중복 아님, 하드 링크 제외, 겹치는 스캔 경로), 최근 임시 파일 보존, dry-run 시 변경 없음, 격리 후 복원, 스캔 뒤 바뀐 파일 건너뛰기, 원본이 사라지면 사본 보존, ZIP 내용과 manifest, 변경 없을 때 백업 생략, 같은 초에 백업해도 덮어쓰지 않음, 보관 개수 유지(수정 시각이 같아도 오래된 것부터 삭제), 업로드 실패 시 재시도, 전체 CLI 흐름.

## 8. 개발 과정: LLM(Claude Code) 활용

전체 기록은 [`docs/DEVELOPMENT_LOG.md`](docs/DEVELOPMENT_LOG.md)에 있습니다. 여기서는 요약만 정리합니다.

### 핵심 프롬프트

| 단계 | 프롬프트 (요약) |
|---|---|
| ① 요구사항·설계 | "PC 용량 확보 및 백업 자동화 도구를 Python으로 만들어줘. 중복 대용량 파일과 오래된 임시 파일을 찾아 정리하고, 중요 폴더를 날짜별로 압축해 클라우드로 백업해야 해. 다른 사람이 바로 실행할 수 있게 **외부 패키지 없이 표준 라이브러리만** 쓰고, 기능별로 모듈을 나눠줘." |
| ② 안전성 | "실수로 중요한 파일을 지우면 안 돼. 기본은 미리보기로 하고, 바로 삭제하지 말고 격리 폴더로 옮긴 다음 되돌릴 수 있게 해줘. 스캔한 뒤에 파일이 바뀌면 건너뛰어." |
| ③ 성능 | "GB 단위 폴더에서도 빨라야 해. 모든 파일을 해시하지 말고 크기 → 부분 해시 → 전체 해시 순서로 걸러줘." |
| ④ 테스트 데이터 | "실제 PC를 건드리지 않고 시연할 수 있게 중복·임시·오래된 파일이 섞인 더미 폴더를 만드는 스크립트를 써줘. 수정 시각도 과거로 설정해." |
| ⑤ 검증 | "각 기능을 unittest로 검증하고, 엣지 케이스(하드 링크, 앞부분만 같은 파일, 같은 초에 두 번 백업)도 넣어줘. GitHub Actions로 Windows/macOS/Linux에서 돌려줘." |

### 문제 해결 과정 (실제로 겪은 버그)

| # | 증상 | 원인 | 해결 |
|---|---|---|---|
| 1 | 백업을 연달아 실행하면 ZIP이 1개만 남음 | 파일 이름이 초 단위 시각이라 같은 초에 만든 백업이 이전 것을 덮어씀 | 이름이 겹치면 `-2`, `-3` 번호를 붙이도록 수정 |
| 2 | 테스트 실패 `3 != 4` | 보관 개수 정리로 지운 이름을 다음 백업이 다시 사용 → 이름순 정렬이 시간순과 달라짐 | 정규식으로 백업 파일만 고르고 **수정 시각 기준**으로 정렬, 테스트를 실제 요구사항(덮어쓰기 금지, 최신 N개 유지) 중심으로 재작성 |
| 3 | 업로드가 실패했는데 다음 실행에서 "변경 없음"으로 건너뜀 | 압축 직후에 "백업 완료" 상태를 저장 | 업로드까지 모두 성공했을 때만 상태 저장 → 실패하면 다음 실행에서 재시도 |
| 4 | clone한 샘플 데이터에서 임시 파일이 하나도 안 잡힘 | git은 파일 수정 시각을 보존하지 않음 (모두 "방금 만든 파일") | 생성 스크립트가 `os.utime`으로 시각을 직접 설정, `--min-age-days` 옵션 추가 |
| 5 | 샘플 데이터의 `__pycache__`가 커밋되지 않음 | `.gitignore`의 `__pycache__/` 규칙에 걸림 | `!sample_data/**` 예외 규칙 추가 |
| 6 | 중복 탐지 시 같은 파일을 두 번 해시 | 그룹을 만든 뒤 대표 해시를 다시 계산 | 그룹 키(해시)를 함께 반환하도록 리팩터링 |
| 7 | `ruff` 경고 18건 | 전역 설정의 엄격한 규칙 적용, 사용하지 않는 변수 | 프로젝트용 `ruff.toml` 추가, 코드 수정 → 경고 0건 |
| 8 | GitHub Actions에서 Python 3.9 작업 실패 | 지원이 끝난 3.9가 새 Ubuntu 26.04 러너에 설치 파일이 없음 (`version 3.9 was not found`) | 테스트 대상을 지원 중인 Python 3.11·3.13으로 변경 |
| 9 | GitHub Actions에서 Windows 테스트만 실패 | Windows의 `os.scandir()`는 파일 고유번호(inode)를 항상 0으로 돌려줘서, 겹치는 스캔 경로의 같은 파일을 두 번 셈 | 다른 경로 안에 포함된 스캔 경로는 합치고, 고유번호가 0이면 경로로 중복을 구분. 로컬에서 고유번호를 0으로 흉내 내 실패 재현 후 수정 확인 |
| 10 | 9번을 고친 뒤에도 Windows 테스트 실패 | 오래된 백업을 고를 때 수정 시각으로 정렬했는데, Windows는 시각 갱신 단위가 거칠어 연달아 만든 백업의 시각이 같음 → 최신 백업을 지울 수 있음 | 파일 이름의 시각+번호로 정렬하고 지운 번호는 재사용하지 않음. 수정 시각을 일부러 같게 만든 테스트로 재현·검증 |
| 11 | (Windows 대비 점검 중 발견) 임시 폴더 경로 비교 실패, 데모 데이터 생성기 한글 출력 오류 | Windows CI의 임시 폴더는 `RUNNER~1` 같은 짧은 이름이라 실제 경로와 비교가 어긋남 / Windows 콘솔(cp1252)은 한글을 출력하지 못함 | 테스트에서 경로를 실제 경로로 바꿔 비교, 생성기 출력에 `errors="replace"` 적용. 심볼릭 링크 임시 폴더와 `PYTHONIOENCODING=cp1252`로 재현·검증 |

미리 막아 둔 문제: 엑셀에서 한글 CSV가 깨지는 문제(`utf-8-sig`로 저장), Windows 콘솔(cp949) 출력 오류(`errors="replace"`), 1980년 이전 시각 파일 압축 오류(`strict_timestamps=False`), 메모장이 붙이는 BOM이 들어간 설정 파일(`utf-8-sig`로 읽기).

## 9. 한계와 개선 방향

- 클라우드 업로드는 동기화 폴더 복사나 rclone에 맡깁니다 (클라우드 API를 직접 호출하지 않음).
- 백업은 매번 전체 압축합니다. 대용량 폴더는 증분 백업으로 개선할 수 있습니다.
- GUI 없이 CLI만 제공합니다. 리포트를 HTML 대시보드로 확장할 수 있습니다.

## 라이선스

MIT
