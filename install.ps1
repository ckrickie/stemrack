# Stemrack installer. Safe to run again at any time.
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
# Puts everything into this folder (.venv): its own Python 3.12, PyTorch for your graphics card, the sound models' code.
# Songs and settings live in %LOCALAPPDATA%\Stemrack, exports go where you choose in the app.
param(
    [switch]$NoStart,          # only install
    [switch]$NoModels,         # do not download the sound models now
    [string]$Torch = 'auto'    # auto, cpu, cu126, cu130 ...
)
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
