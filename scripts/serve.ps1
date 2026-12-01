# Starts the HTTP API on http://127.0.0.1:8000 (interactive docs at /docs).
# Default: mock extractor. Pass -Llm to use the key in .env (create it first with:  .\.venv\Scripts\python.exe -m cad).
param([switch]$Llm)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:PYTHONIOENCODING = "utf-8"
$flags = @("--kb-lenient")
if (-not $Llm) { $flags += "--mock-llm" }
Start-Process "http://127.0.0.1:8000/docs"
.\.venv\Scripts\python.exe -m cad.api @flags
