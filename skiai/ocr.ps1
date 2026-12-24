# Reads every PNG in $Dir with the OCR engine built into Windows and writes lines.tsv
# (file name, x, y, width, height, text). Needs Windows PowerShell 5.1. ASCII only: 5.1 misreads UTF-8 without BOM.
param([Parameter(Mandatory)][string]$Dir)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op, $type) {
    $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $null = $t.Wait(-1); $t.Result
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { throw 'no OCR language installed' }
$out = New-Object System.Collections.Generic.List[string]
foreach ($f in Get-ChildItem -LiteralPath $Dir -Filter *.png) {
    $file = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($f.FullName)) ([Windows.Storage.StorageFile])
    $s = Wait-Op ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Wait-Op ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $r = Wait-Op ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    foreach ($line in $r.Lines) {
        $b = @($line.Words | ForEach-Object { $_.BoundingRect })
        $x = ($b | ForEach-Object { $_.X } | Measure-Object -Minimum).Minimum
        $y = ($b | ForEach-Object { $_.Y } | Measure-Object -Minimum).Minimum
        $x2 = ($b | ForEach-Object { $_.X + $_.Width } | Measure-Object -Maximum).Maximum
        $y2 = ($b | ForEach-Object { $_.Y + $_.Height } | Measure-Object -Maximum).Maximum
        $out.Add((@($f.BaseName, [int]$x, [int]$y, [int]($x2 - $x), [int]($y2 - $y), $line.Text) -join "`t"))
    }
    $bmp.Dispose(); $s.Dispose()
}
[IO.File]::WriteAllLines((Join-Path $Dir 'lines.tsv'), $out)
