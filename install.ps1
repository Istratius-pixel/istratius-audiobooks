# -*- coding: utf-8 -*-
# Установка Istratius Audiobooks: виртуальное окружение, зависимости, модель Qwen3-TTS.
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Set-Location -LiteralPath $PSScriptRoot

function Write-Step([string]$text) {
    Write-Host ""
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

Write-Host "============================================================" -ForegroundColor DarkCyan
Write-Host "  Istratius Audiobooks - установка" -ForegroundColor White
Write-Host "============================================================" -ForegroundColor DarkCyan

# --- 1. Python 3.12 ---
$pyExe = $null
$pyPrefix = @()
try {
    & py -3.12 -c "import sys" *> $null
    if ($LASTEXITCODE -eq 0) { $pyExe = "py"; $pyPrefix = @("-3.12") }
} catch {}
if (-not $pyExe) {
    try {
        $ver = & python -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $ver -eq "3.12") { $pyExe = "python" }
    } catch {}
}
if (-not $pyExe) {
    Write-Host ""
    Write-Host "[ОШИБКА] Не найден Python 3.12 x64." -ForegroundColor Red
    Write-Host "Скачайте и установите его: https://www.python.org/downloads/release/python-312/"
    Write-Host 'При установке отметьте "Add python.exe to PATH", затем запустите install.bat заново.'
    exit 1
}

# --- 2. Виртуальное окружение ---
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Step "[1/4] Создаю виртуальное окружение .venv"
    & $pyExe @pyPrefix -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Не удалось создать .venv" }
} else {
    Write-Step "[1/4] Виртуальное окружение уже есть"
}

$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

# --- 3. Зависимости ---
Write-Step "[2/4] Устанавливаю зависимости Python (несколько минут, ~5 ГБ)"
& $venvPy -m pip install --upgrade pip
& $venvPy -m pip install -r (Join-Path $PSScriptRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Ошибка установки зависимостей (pip)" }

# --- 4. Модель ---
Write-Step "[3/4] Проверяю модель Qwen3-TTS-12Hz-1.7B-Base"
$modelFile = Join-Path $PSScriptRoot "models\Qwen3-TTS-12Hz-1.7B-Base\model.safetensors"
if (-not (Test-Path $modelFile)) {
    Write-Host "Скачиваю модель (~4,3 ГБ, один раз)..."
    & $venvPy (Join-Path $PSScriptRoot "tools\fetch_hf.py") Base
    if ($LASTEXITCODE -ne 0) { throw "Ошибка загрузки модели" }
} else {
    Write-Host "Модель уже скачана."
}

# --- 5. ffmpeg ---
$ffmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
$ffmpegLocal = Test-Path (Join-Path $PSScriptRoot "ffmpeg\ffmpeg.exe")
if (-not $ffmpegCmd -and -not $ffmpegLocal) {
    Write-Host ""
    Write-Host "[ВНИМАНИЕ] ffmpeg не найден." -ForegroundColor Yellow
    Write-Host "Установите его командой:  winget install Gyan.FFmpeg"
    Write-Host "или скачайте с https://www.gyan.dev/ffmpeg/builds/ и положите"
    Write-Host "ffmpeg.exe и ffprobe.exe в папку ffmpeg рядом с этой программой."
    Write-Host "Без ffmpeg не получится сохранить MP3."
}

Write-Step "[4/4] Готово!"
Write-Host ""
Write-Host "Запустите программу: run.bat (или Аудиокниги.bat)" -ForegroundColor Green
Write-Host ""
