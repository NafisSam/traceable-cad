# Starts the interview UI on http://127.0.0.1:8000/ and opens it in the browser (API docs stay at /docs).
# Default: mock extractor (no API key). Pass -Llm to use the key in .env (create it first with:  .\.venv\Scripts\python.exe -m cad).
param([switch]$Llm, [switch]$AllowUnpriced)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:PYTHONIOENCODING = "utf-8"
$flags = @()
if (-not $Llm) { $flags += "--mock-llm" }
if ($AllowUnpriced) { $flags += "--allow-unpriced" }
Start-Job -ScriptBlock { Start-Sleep -Seconds 2; Start-Process "http://127.0.0.1:8000/" } | Out-Null
.\.venv\Scripts\python.exe -m cad.api @flags
