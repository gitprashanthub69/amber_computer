@echo off
cd /d "%~dp0\.."
.venv\Scripts\python.exe -m amber.cli reset
if exist outputs\report_job*.json del /q outputs\report_job*.json
if exist outputs\action_log_job*.jsonl del /q outputs\action_log_job*.jsonl
cls
echo Ready for recording in %CD%.
