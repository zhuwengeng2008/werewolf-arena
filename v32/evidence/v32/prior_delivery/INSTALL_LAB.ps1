param([string]$Python = "")
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Push-Location -LiteralPath $root
$oldUtf8 = $env:PYTHONUTF8
$oldBytecode = $env:PYTHONDONTWRITEBYTECODE
$oldHashSeed = $env:PYTHONHASHSEED
try {
    $m = Get-Content -LiteralPath (Join-Path $root "MANIFEST.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($m.version -ne "arena-lab-v3.1.1") { throw "Manifest version mismatch" }
    foreach ($f in $m.files) {
        if ($f.path -notmatch '^[A-Za-z0-9_./-]+$' -or $f.path -match '(^|/)\.\.(/|$)' -or $f.path.StartsWith('/')) { throw "Invalid manifest path" }
        $p = Join-Path $root $f.path
        if (!(Test-Path -LiteralPath $p -PathType Leaf)) { throw "Missing file: $($f.path)" }
        if ((Get-Item -LiteralPath $p).Length -ne $f.bytes) { throw "Size mismatch: $($f.path)" }
        if ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne $f.sha256) { throw "SHA256 mismatch: $($f.path)" }
    }
    $prefix = @()
    if (!$Python) {
        $existing = Join-Path $env:USERPROFILE "Desktop\David_Mattiness\.arena-venv312\Scripts\python.exe"
        if (Test-Path -LiteralPath $existing -PathType Leaf) { $Python = $existing }
        else { $Python = (Get-Command py.exe -ErrorAction Stop).Source; $prefix = @('-3') }
    }
    $null = Get-Command git -ErrorAction Stop
    $env:PYTHONUTF8 = "1"
    $env:PYTHONHASHSEED = "0"
    $env:PYTHONDONTWRITEBYTECODE = "1"
    & $Python @prefix -c "import sys; assert sys.version_info >= (3,9); print(sys.version)"
    if ($LASTEXITCODE -ne 0) { throw "Python 3.9+ required" }
    & $Python @prefix (Join-Path $root "VERIFY_LAB.py")
    if ($LASTEXITCODE -ne 0) { throw "Package verification or regression failed" }
    Write-Host "ARENA LAB V3.1.1 INSTALL AND TEST PASS" -ForegroundColor Green
} catch {
    Write-Host "ARENA LAB INSTALL STOP: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    $env:PYTHONUTF8 = $oldUtf8
    $env:PYTHONDONTWRITEBYTECODE = $oldBytecode
    $env:PYTHONHASHSEED = $oldHashSeed
    Pop-Location
}
