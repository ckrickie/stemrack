# The real window on Windows. First start: the page plays a song and reports what works in it. Second start: paste an MP3 copied in
# Explorer, pick an export folder in the Windows dialog, close with the X. Third start, from the desktop shortcut: a newer version is
# out (tests/fakehub.py makes one), which has to install itself before the window opens. Fourth start: nothing new, no delay.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force shots | Out-Null
$report = Join-Path $root 'shots\report.json'
$env:STEMRACK_HOME = (Get-ChildItem (Join-Path $root 'e2e') -Directory -Filter 'home*' | Select-Object -First 1).FullName
$pythonw = "$root\.venv\Scripts\pythonw.exe"
$api = 'http://127.0.0.1:47630/api'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing, UIAutomationClient, UIAutomationTypes
Add-Type -Namespace Win -Name Mouse -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y); [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e); [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);'
try { Set-DisplayResolution -Width 1920 -Height 1080 -Force | Out-Null; Start-Sleep 2 } catch { Write-Host "Screen stays as it is: $_" }

function Picture([string]$Name) {
    $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    [System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
    $bmp.Save((Join-Path $root "shots\$Name.png"))
}
function Log-Tail { Get-Content "$env:STEMRACK_HOME\stemrack.log" -Tail 40 }
function Until([int]$Seconds, [scriptblock]$What) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) { try { $r = & $What; if ($r) { return $r } } catch { }; Start-Sleep -Milliseconds 200 }
    return $null
}
$UI = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]
function Is($Property, $Value) { New-Object System.Windows.Automation.PropertyCondition($Property, $Value) }

# --- first start
$p = Start-Process -FilePath $pythonw -ArgumentList "`"$root\stemrack.pyw`" --selftest `"$report`"" -WorkingDirectory $root -PassThru
$null = Until 90 { Test-Path $report }
Start-Sleep 1
Picture 'window'
if (-not (Test-Path $report)) { Log-Tail; throw 'The page never reported back.' }
Get-Content $report
$r = Get-Content $report -Raw | ConvertFrom-Json
if (-not $r.native) { throw 'It ran in a browser, not in its own window.' }
if ($r.errors.Count) { throw "Errors in the page: $($r.errors -join '; ')" }
if ($r.time -lt 1) { throw "Playback did not move (at $($r.time) s)." }
$null = $p.WaitForExit(30000)
if (-not $p.HasExited) { throw 'The program did not close.' }
Write-Host 'ok    window, playback and closing by the program'

# --- second start
$p = Start-Process -FilePath $pythonw -ArgumentList "`"$root\stemrack.pyw`"" -WorkingDirectory $root -PassThru
$main = Until 60 { $UI::RootElement.FindFirst($scope::Children, (Is $UI::NameProperty 'Stemrack')) }
if (-not $main) { Log-Tail; throw 'No window on the normal start.' }
if (-not (Until 30 { (Invoke-RestMethod "$api/ping").app -eq 'stemrack' })) { throw 'The server does not answer.' }
Start-Sleep 5
$before = @((Invoke-RestMethod "$api/state").songs).Count

# An MP3 copied in Explorer, Ctrl+V in the window
$mp3 = Join-Path $env:TEMP 'Pasted song.mp3'
Copy-Item (Get-ChildItem "$env:STEMRACK_HOME\songs\*\source.mp3" | Select-Object -First 1).FullName $mp3 -Force
Set-Clipboard -Path $mp3
$null = [Win.Mouse]::SetForegroundWindow([IntPtr]$main.Current.NativeWindowHandle)
$box = $main.Current.BoundingRectangle
$area = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
if ($box.Bottom -gt $area.Bottom + 10 -or $box.Right -gt $area.Right + 10) { Picture 'place'; throw "The window hangs over the edge: $box in $area" }
$null = [Win.Mouse]::SetCursorPos([int]($box.Left + $box.Width / 2), [int]($box.Top + $box.Height * 0.8))
[Win.Mouse]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); [Win.Mouse]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
Start-Sleep 1
[System.Windows.Forms.SendKeys]::SendWait('^v')
$new = Until 20 { $s = @((Invoke-RestMethod "$api/state").songs); if ($s.Count -gt $before) { $s | Where-Object { $_.title -like 'Pasted*' -or $_.status -ne 'ready' } | Select-Object -First 1 } }
Start-Sleep 4
Picture 'pasted'
if (-not $new) { throw 'Pasting a copied MP3 did nothing.' }
Write-Host "ok    pasted MP3 is in the list: $($new.title), $($new.status)"
$null = Invoke-RestMethod -Method Post "$api/songs/$($new.id)/cancel"
if (-not (Until 20 { -not (@((Invoke-RestMethod "$api/state").jobs) | Where-Object { $_.state -eq 'running' }) })) { throw 'Cancel does not stop the work.' }
Write-Host 'ok    cancel stops it'

# The Windows folder dialog behind "Browse"
$want = (New-Item -ItemType Directory -Force (Join-Path $env:TEMP 'My stems')).FullName
$job = Start-Job { param($a) (Invoke-RestMethod -Method Post "$a/pick-folder" -ContentType 'application/json' -Body '{"start": ""}' -TimeoutSec 90).path } -ArgumentList $api
$dialog = Until 30 { $main.FindFirst($scope::Descendants, (Is $UI::ClassNameProperty '#32770')) }
if (-not $dialog) { $dialog = Until 5 { $UI::RootElement.FindFirst($scope::Children, (Is $UI::ClassNameProperty '#32770')) } }
Start-Sleep 2
Picture 'folder'
if (-not $dialog) { Log-Tail; throw 'The folder dialog did not open.' }
[System.Windows.Forms.SendKeys]::SendWait($want + '{ENTER}')
$null = Wait-Job $job -Timeout 15
if ($job.State -eq 'Running') { Picture 'folder2'; [System.Windows.Forms.SendKeys]::SendWait('{ENTER}'); $null = Wait-Job $job -Timeout 15 }
$got = Receive-Job $job
if ("$got" -ne $want) { Log-Tail; throw "Picked '$want' but got '$got'." }
Write-Host "ok    folder dialog gives back $got"

# Close with the X
$main.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
$null = $p.WaitForExit(30000)
if (-not $p.HasExited) { throw 'Closing the window does not end the program.' }
Write-Host 'ok    closing with the X ends the program'

# --- third start
if (-not $env:STEMRACK_SOURCE) { return }
$hub = $env:STEMRACK_SOURCE -replace '/ckrickie/.*', ''
$commit = Invoke-RestMethod "$hub/next?version=9.9.9&package=toolz"
$link = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Stemrack.lnk'
$program = { $UI::RootElement.FindAll($scope::Children, (Is $UI::NameProperty 'Stemrack')) | Where-Object { $_.Current.ClassName -ne 'TkTopLevel' } | Select-Object -First 1 }
$clock = [Diagnostics.Stopwatch]::StartNew()
Start-Process $link
$small = Until 40 { $UI::RootElement.FindFirst($scope::Children, (Is $UI::ClassNameProperty 'TkTopLevel')) }
$seen = $clock.Elapsed.TotalSeconds
Start-Sleep -Milliseconds 300
Picture 'updating'
$s = Until 120 { $x = Invoke-RestMethod "$api/state" -TimeoutSec 2; if ($x.version -eq '9.9.9') { $x } }
$main = Until 30 $program
$took = $clock.Elapsed.TotalSeconds
Start-Sleep 3
Picture 'updated'
Get-Content "$env:STEMRACK_HOME\update.log" -ErrorAction SilentlyContinue
if (-not $small) { Log-Tail; throw 'The small window of the update never showed up.' }
if (-not $s -or -not $main) { Log-Tail; throw 'The new version did not start.' }
if ($s.update.news.done.to -ne $commit -or $s.update.ready -or -not (Test-Path "$root\stemrack\new_file.py")) { throw "Not what was released: $($s.update | ConvertTo-Json -Compress)" }
& "$root\.venv\Scripts\python.exe" -c "import toolz"
if ($LASTEXITCODE -ne 0) { throw 'The package the new version needs is missing.' }
if (Until 3 { -not $UI::RootElement.FindFirst($scope::Children, (Is $UI::ClassNameProperty 'TkTopLevel')) }) { Write-Host ("ok    updates itself at the start: small window after {0:n1} s, version 9.9.9 with its new package open after {1:n1} s" -f $seen, $took) } else { throw 'The small window stays open.' }
$main.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
if (-not (Until 30 { -not (Get-Process pythonw -ErrorAction SilentlyContinue) })) { throw 'Something keeps running after closing.' }

# --- fourth start
$clock.Restart()
Start-Process $link
$main = Until 40 $program
$took = $clock.Elapsed.TotalSeconds
if (-not $main -or -not (Until 20 { (Invoke-RestMethod "$api/state" -TimeoutSec 2).version -eq '9.9.9' })) { Log-Tail; throw 'It does not start again.' }
Write-Host ("ok    the next start has nothing to install and shows the window after {0:n1} s" -f $took)
$null = Invoke-RestMethod -Method Post "$api/quit"
if (-not (Until 30 { -not (Get-Process pythonw -ErrorAction SilentlyContinue) })) { throw 'It does not quit when the installer asks.' }
Write-Host 'ok    quits when the installer asks'
