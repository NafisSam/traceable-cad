# Runs the official sample case with scripted answers (mock extractor, no API key) and opens the report.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:PYTHONIOENCODING = "utf-8"
.\.venv\Scripts\python.exe -m cad --mock-llm --kb-lenient --answers eval/vignettes/official_case.yaml
$report = Get-ChildItem runs -Recurse -Filter report.html | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($report) { Invoke-Item $report.FullName }
