param([string]$Python = "", [string]$ExternalArchive = "")
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Push-Location -LiteralPath $root
$names = @('PYTHONUTF8','PYTHONDONTWRITEBYTECODE','PYTHONHASHSEED','OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','ARENA_EXTERNAL_ARCHIVE')
$old = @{}
foreach ($k in $names) { $old[$k] = [Environment]::GetEnvironmentVariable($k,'Process') }
try {
    $m = Get-Content -LiteralPath (Join-Path $root 'MANIFEST.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($m.version -ne 'arena-lab-v3.3') { throw 'Manifest version mismatch' }
    foreach ($f in $m.files) {
        if ($f.path -notmatch '^[A-Za-z0-9_./-]+$' -or $f.path -match '(^|/)(\.|\.\.)(/|$)' -or $f.path.StartsWith('/') -or $f.path.Contains('//')) { throw 'Invalid manifest path' }
        $p = Join-Path $root $f.path
        if (!(Test-Path -LiteralPath $p -PathType Leaf)) { throw "Missing: $($f.path)" }
        if ((Get-Item -LiteralPath $p).Length -ne $f.bytes) { throw "Size mismatch: $($f.path)" }
        if ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne $f.sha256) { throw "SHA256 mismatch: $($f.path)" }
    }
    $expected = '031a587f2bdadb5e99878b3f9c18f2c7f16d03d865d72f0ea730df4506bd50cb'
    if (!$ExternalArchive) {
        $dirs = @("$env:USERPROFILE\Desktop", "$env:USERPROFILE\Downloads")
        $candidate = Get-ChildItem -LiteralPath $dirs -Filter '*.zip' -File -ErrorAction SilentlyContinue |
            Where-Object { $_.Length -eq $m.external_archive_bytes } |
            Where-Object { (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash -eq $expected } |
            Select-Object -First 1
        if ($candidate) { $ExternalArchive = $candidate.FullName }
    }
    if (!$ExternalArchive -or !(Test-Path -LiteralPath $ExternalArchive -PathType Leaf)) { throw 'Original external archive not found; save it on Desktop/Downloads or specify -ExternalArchive' }
    $ExternalArchive = (Resolve-Path -LiteralPath $ExternalArchive).Path
    if ((Get-FileHash -LiteralPath $ExternalArchive -Algorithm SHA256).Hash -ne $expected) { throw 'External archive SHA256 mismatch' }
    $prefix = @()
    if (!$Python) {
        $existing = Join-Path $env:USERPROFILE 'Desktop\David_Mattiness\.arena-venv312\Scripts\python.exe'
        if (Test-Path -LiteralPath $existing -PathType Leaf) { $Python = $existing }
        else { $Python = (Get-Command py.exe -ErrorAction Stop).Source; $prefix = @('-3.12') }
    }
    $env:PYTHONUTF8='1'; $env:PYTHONHASHSEED='0'; $env:PYTHONDONTWRITEBYTECODE='1'
    $env:OPENBLAS_NUM_THREADS='1'; $env:OMP_NUM_THREADS='1'; $env:ARENA_EXTERNAL_ARCHIVE=$ExternalArchive
    & $Python @prefix (Join-Path $root 'VERIFY_V33.py') --archive $ExternalArchive
    if ($LASTEXITCODE -ne 0) { throw 'Package verification or tests failed' }
    Write-Host 'ARENA LAB V3.3 INSTALL AND TEST PASS' -ForegroundColor Green
} catch {
    Write-Host "ARENA LAB INSTALL STOP: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    foreach ($k in $names) { [Environment]::SetEnvironmentVariable($k,$old[$k],'Process') }
    Pop-Location
}
