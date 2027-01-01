# Распознавание PNG встроенным OCR Windows (Windows.Media.Ocr, язык ru). Только чтение изображений.
# Вход: папка с PNG (по имени). Вывод: JSON [{ "file", "lines": [...], "words": [{t,l,x,y,w,h}] }] в UTF-8 (-Out).
param([Parameter(Mandatory=$true)][string]$Dir, [Parameter(Mandatory=$true)][string]$Out, [string]$Lang = "ru")
$Images = @(Get-ChildItem -LiteralPath $Dir -Filter *.png | Sort-Object Name | ForEach-Object { $_.FullName })
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Lang))
if ($null -eq $engine) { throw "OCR language $Lang not available" }
$res = @()
foreach ($img in $Images) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($img)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $ocr = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $li = 0
    $words = @(foreach ($ln in $ocr.Lines) { $li++; foreach ($w in $ln.Words) {
        [pscustomobject]@{ t = $w.Text; l = $li; x = $w.BoundingRect.X; y = $w.BoundingRect.Y; w = $w.BoundingRect.Width; h = $w.BoundingRect.Height } } })
    $res += [pscustomobject]@{ file = $img; lines = @($ocr.Lines | ForEach-Object { $_.Text }); words = $words }
    $stream.Dispose()
}
[System.IO.File]::WriteAllText($Out, (ConvertTo-Json -InputObject $res -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
