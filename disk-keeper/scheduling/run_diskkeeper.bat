@echo off
REM DiskKeeper 자동 실행 (Windows 작업 스케줄러에 등록해서 사용)
REM 저장소 폴더에서 config.json 을 읽어 scan -> clean -> backup -> purge 를 수행하고 로그를 남긴다.
chcp 65001 > nul
set PYTHONUTF8=1
cd /d "%~dp0.."
if not exist logs mkdir logs
python -m diskkeeper run -c config.json >> "logs\diskkeeper_%date:~0,4%%date:~5,2%%date:~8,2%.log" 2>&1
