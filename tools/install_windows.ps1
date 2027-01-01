# Установка/обновление Claude ПТО 1.4 из распакованного пакета с ОБЯЗАТЕЛЬНОЙ резервной копией действующей версии.
# Запуск: двойной щелчок «Установить_обновление.bat» в распакованном пакете
#   (или powershell -ExecutionPolicy Bypass -File tools\install_windows.ps1 [-Target C:\PTO-AI\Claude_PTO_1.4]).
# Порядок: 1) копия действующей папки в C:\PTO-AI\BACKUP_Claude_PTO_1.4_<дата_время> и сверка числа и размера файлов;
# 2) только после успешной сверки — копирование файлов пакета поверх. Без резервной копии ничего не перезаписывается.
# Не трогает: окружение Claude_PTO_1.4_env, оригиналы, 1.3.5, Skills, папки пилота.
param([string]$Target = "C:\PTO-AI\Claude_PTO_1.4", [string]$Source = "", [switch]$NoPause)
$ErrorActionPreference = "Stop"
function Done($code, $msg) { Write-Host $msg; if (-not $NoPause) { Read-Host "Нажмите Enter" | Out-Null }; exit $code }
if (-not $Source) { $Source = Split-Path -Parent $PSScriptRoot }
$Source = (Resolve-Path $Source).Path.TrimEnd("\")
$T = [IO.Path]::GetFullPath($Target).TrimEnd("\")
foreach ($bad in @("1.3.5", "PILOT", "Skills", "SKILLS", "BACKUP")) {
  if ($T -like "*$bad*") { Done 2 "Отказ: папка назначения «$T» похожа на защищённую (1.3.5 / пилот / Skills / резервные копии)." }
}
if ($Source -ieq $T) { Done 2 "Отказ: пакет уже находится в папке назначения «$T» — запускайте установку из распакованного пакета." }
if (-not (Test-Path (Join-Path $Source "pto_reader\gui.py"))) { Done 2 "Отказ: «$Source» не похож на пакет Claude ПТО 1.4 (нет pto_reader\gui.py)." }
if (Test-Path $T) {
  $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
  $backup = Join-Path (Split-Path -Parent $T) ("BACKUP_" + (Split-Path -Leaf $T) + "_" + $stamp)
  Write-Host "Резервная копия: $T -> $backup"
  Copy-Item -LiteralPath $T -Destination $backup -Recurse
  $a = Get-ChildItem -LiteralPath $T -Recurse -File -Force | Measure-Object Length -Sum
  $b = Get-ChildItem -LiteralPath $backup -Recurse -File -Force | Measure-Object Length -Sum
  if ($a.Count -ne $b.Count -or $a.Sum -ne $b.Sum) {
    Done 1 "ОШИБКА: резервная копия не совпала с оригиналом ($($a.Count)/$($b.Count) файлов). Обновление НЕ выполнено."
  }
  Write-Host "Резервная копия проверена: $($b.Count) файлов."
} else { New-Item -ItemType Directory -Path $T | Out-Null; $backup = "(папки не было — копия не нужна)" }
$files = Get-ChildItem -LiteralPath $Source -Recurse -File -Force | Where-Object { $_.FullName -notmatch '[\\/](\.git|__pycache__)[\\/]' }
foreach ($f in $files) {
  $rel = $f.FullName.Substring($Source.Length + 1)
  $dst = Join-Path $T $rel
  New-Item -ItemType Directory -Path (Split-Path -Parent $dst) -Force | Out-Null
  Copy-Item -LiteralPath $f.FullName -Destination $dst -Force
}
Done 0 "Установлено файлов: $($files.Count) в $T. Резервная копия прежней версии: $backup"
