# 매일 오전 9시에 DiskKeeper를 실행하는 Windows 작업 스케줄러 항목을 등록합니다.
# 사용법 (PowerShell):  powershell -ExecutionPolicy Bypass -File scheduling\register_windows_task.ps1
$bat = Join-Path $PSScriptRoot "run_diskkeeper.bat"
$action = New-ScheduledTaskAction -Execute $bat
$trigger = New-ScheduledTaskTrigger -Daily -At 9:00am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "DiskKeeper" -Action $action -Trigger $trigger -Settings $settings `
    -Description "PC 용량 정리 및 백업 자동화" -Force
Write-Host "등록 완료. 확인: 작업 스케줄러 > 작업 스케줄러 라이브러리 > DiskKeeper"
