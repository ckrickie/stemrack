# Stemrack installer. In PowerShell:
#   irm https://github.com/ckrickie/stemrack/raw/release/install.ps1 | iex
# Puts the program into %USERPROFILE%\stemrack, with its own Python 3.12, PyTorch for your graphics card and the sound models' code.
# Run it again to repair everything. Songs and settings live in %LOCALAPPDATA%\Stemrack and stay. No administrator rights, no git.
param(
    [switch]$NoStart,          # only install
    [switch]$NoModels,         # do not download the sound models now
    [string]$Torch = 'auto'    # auto, cpu, cu126, cu130 ...
)

# Straight from the web there is no folder yet: get the program, then go on with the copy of this script in it.
if (-not $PSScriptRoot -or -not (Test-Path "$PSScriptRoot\stemrack\app.py")) {
    & {
        $ErrorActionPreference = 'Stop'
        $ProgressPreference = 'SilentlyContinue'         # its progress bar makes Windows PowerShell download many times slower
        $site = if ($env:STEMRACK_SOURCE) { $env:STEMRACK_SOURCE } else { 'https://github.com/ckrickie/stemrack' }
        $dir = if ($env:STEMRACK_DIR) { $env:STEMRACK_DIR } else { "$env:USERPROFILE\stemrack" }
        Write-Host "`nInstalling Stemrack in $dir" -ForegroundColor Cyan
        $open = { [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() | Where-Object { $_.Port -eq 47630 } }
        if (& $open) {
            Write-Host 'Closing Stemrack...'
            try { $null = Invoke-RestMethod -Method Post 'http://127.0.0.1:47630/api/quit' -TimeoutSec 5 } catch { }
            foreach ($i in 1..20) { if (-not (& $open)) { break }; Start-Sleep -Milliseconds 500 }
            if (& $open) { $null = Read-Host 'Stemrack is still open. Close it, then press Enter' }
            Start-Sleep 2
        }
        if (Test-Path "$dir\.git") {
            Write-Host 'This folder is a git checkout, so git brings it up to date.'
            try { git -C $dir pull --ff-only } catch { Write-Host "That did not work: $_" }
        }
        else {
            $tmp = Join-Path $env:TEMP "stemrack-$PID"
            $null = New-Item -ItemType Directory -Force $tmp, $dir
            try {
                Invoke-WebRequest "$site/archive/refs/heads/release.zip" -OutFile "$tmp\stemrack.zip" -UseBasicParsing
                Add-Type -AssemblyName System.IO.Compression.FileSystem
                [IO.Compression.ZipFile]::ExtractToDirectory("$tmp\stemrack.zip", "$tmp\new")
                $new = (Get-ChildItem "$tmp\new" -Directory | Select-Object -First 1).FullName
                if (Test-Path "$dir\stemrack\app.py") { Remove-Item "$dir\stemrack" -Recurse -Force }      # files the new version no longer has
                Copy-Item "$new\*" $dir -Recurse -Force
                $bytes = [IO.File]::ReadAllBytes("$tmp\stemrack.zip")
                $commit = [Text.Encoding]::ASCII.GetString($bytes, $bytes.Length - 40, 40)                  # GitHub ends the file with it
                $day = (Get-Item "$new\install.ps1").LastWriteTime.ToString('yyyy-MM-dd')
                if ($commit -match '^[0-9a-f]{40}$') { Set-Content "$dir\.version" "{`"commit`": `"$commit`", `"date`": `"$day`"}" -Encoding ascii }
            }
            finally { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
        }
        $more = @()
        if ($NoStart) { $more += '-NoStart' }
        if ($NoModels) { $more += '-NoModels' }
        if ($Torch -ne 'auto') { $more += '-Torch', $Torch }
        powershell -NoProfile -ExecutionPolicy Bypass -File "$dir\install.ps1" @more
    }
    return
}

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:UV_CACHE_DIR = "$PSScriptRoot\.uv-cache"      # downloads: kept when something fails, so the next try continues, and deleted at the end

function Say([string]$Text) { Write-Host ''; Write-Host $Text -ForegroundColor Cyan }
function Find-Uv {
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @("$env:USERPROFILE\.local\bin\uv.exe", "$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe", "$env:USERPROFILE\.cargo\bin\uv.exe")) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

# 1. Things Windows usually has already
if (-not (Test-Path "$env:WINDIR\System32\msvcp140.dll")) {
    Say 'Installing the Visual C++ runtime...'
    winget install -e --id Microsoft.VCRedist.2015+.x64 --accept-source-agreements --accept-package-agreements
}
$webview = @('HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
             'HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
             'HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}') | Where-Object { Test-Path $_ }
if (-not $webview -and (Get-Command winget -ErrorAction SilentlyContinue)) {
    Say 'Installing the WebView2 runtime (draws the window)...'
    winget install -e --id Microsoft.EdgeWebView2Runtime --accept-source-agreements --accept-package-agreements
}

# 2. Python environment
$py = "$PSScriptRoot\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $uv = Find-Uv
    if (-not $uv) {
        Say 'Installing uv (sets up Python)...'
        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
        $uv = Find-Uv
        if (-not $uv) { throw 'uv could not be installed. Install it by hand: winget install astral-sh.uv' }
    }
    Say 'Creating the Python 3.12 environment...'
    & $uv venv .venv --python 3.12 --managed-python
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
    & $uv pip install --python $py --quiet uv
    if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the Python environment.' }
}

# 3. Packages. PyTorch comes in one build per CUDA version, so try the newest that fits, then the one for older cards, then CPU.
if ($Torch -ne 'auto') { $builds = @($Torch) }
elseif (Get-Command nvidia-smi -ErrorAction SilentlyContinue) { $builds = @('auto', 'cu126', 'cpu') }
else { $builds = @('cpu') }
$done = $null
foreach ($b in $builds) {
    Say "Installing packages (PyTorch build: $b). The NVIDIA build is about 3 GB, so this can take a few minutes..."
    $extra = @()
    if ($b -ne $builds[0]) { $extra = @('--reinstall-package', 'torch', '--reinstall-package', 'torchaudio', '--reinstall-package', 'torchcodec') }
    & $py -m uv pip install --python $py -r requirements.txt "--torch-backend=$b" @extra
    if ($LASTEXITCODE -ne 0) { Write-Host "That build did not install."; continue }
    if ($b -eq 'cpu') { $done = $b; break }
    & $py -c "import sys, torch; ok = torch.cuda.is_available(); x = torch.ones(64, 64, device='cuda') if ok else None; sys.exit(0 if ok and float((x @ x).sum()) == 262144.0 else 3)"
    if ($LASTEXITCODE -eq 0) { $done = $b; break }
    Write-Host 'This build does not work with your graphics card or driver.'
}
if (-not $done) { throw 'No PyTorch build could be installed. Run the script again, or with -Torch cpu.' }
Set-Content -Path "$PSScriptRoot\.venv\torch-build.txt" -Value $done -Encoding ascii
Copy-Item requirements.txt .venv\requirements.txt -Force        # what is installed, for the updates
& $py -m uv cache clean --quiet

# 4. Models
if (-not $NoModels) {
    Say 'Downloading the sound models (once)...'
    & $py -m stemrack.worker --fetch-models
    if ($LASTEXITCODE -ne 0) { Write-Host 'Not all models are here yet. Stemrack downloads the rest with the first song.' -ForegroundColor Yellow }
}

# 5. Shortcuts
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    if (-not $dir) { continue }
    $link = $shell.CreateShortcut((Join-Path $dir 'Stemrack.lnk'))
    $link.TargetPath = "$PSScriptRoot\.venv\Scripts\pythonw.exe"
    $link.Arguments = "`"$PSScriptRoot\stemrack.pyw`""
    $link.WorkingDirectory = $PSScriptRoot
    $link.IconLocation = "$PSScriptRoot\stemrack\web\icon.ico"
    $link.Description = 'Split songs into stems'
    $link.Save()
}

Say 'Stemrack is installed. There is a shortcut on your desktop.'
if (-not $NoStart) { Start-Process -FilePath "$PSScriptRoot\.venv\Scripts\pythonw.exe" -ArgumentList "`"$PSScriptRoot\stemrack.pyw`"" -WorkingDirectory $PSScriptRoot }
