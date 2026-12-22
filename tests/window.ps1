# Starts Stemrack the way the desktop shortcut does, lets the page report what works in it, and takes a picture.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force shots | Out-Null
$report = Join-Path $root 'shots\report.json'
$env:STEMRACK_HOME = (Get-ChildItem (Join-Path $root 'e2e') -Directory -Filter 'home*' | Select-Object -First 1).FullName
$p = Start-Process -FilePath "$root\.venv\Scripts\pythonw.exe" -ArgumentList "`"$root\stemrack.pyw`" --selftest `"$report`"" -WorkingDirectory $root -PassThru
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
foreach ($i in 1..90) { Start-Sleep 1; if (Test-Path $report) { break } }
Start-Sleep 1
$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
[System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
$bmp.Save((Join-Path $root 'shots\window.png'))
if (-not (Test-Path $report)) { Get-Content "$env:STEMRACK_HOME\stemrack.log" -Tail 40; throw 'The page never reported back.' }
Get-Content $report
$r = Get-Content $report -Raw | ConvertFrom-Json
if (-not $r.native) { throw 'It ran in a browser, not in its own window.' }
if ($r.errors.Count) { throw "Errors in the page: $($r.errors -join '; ')" }
if ($r.time -lt 1) { throw "Playback did not move (at $($r.time) s)." }
$null = $p.WaitForExit(30000)
if (-not $p.HasExited) { throw 'The program did not close.' }
Write-Host 'Window, playback and closing work.'
