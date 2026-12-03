param([switch]$SkipBuild)

$ErrorActionPreference = 'Stop'

$version = '1.0.17'
$releaseDate = '2026-12-03'
$sourceRoot = $PSScriptRoot
$buildRoot = "C:\SYNTECBuild\InvoiceManager-v$version"
$distRoot = "C:\SYNTECBuild\dist-v$version"
$releaseRoot = Join-Path $sourceRoot "release\SYNTEC-InvoiceManager-v$version"
$releaseZip = "$releaseRoot.zip"
$python = 'C:\Users\20101749\AppData\Local\Programs\Python\Python38\python.exe'
$versionInfo = Join-Path $sourceRoot 'version_info.txt'
$versionInfoText = Get-Content -LiteralPath $versionInfo -Raw
$releaseNotesRelative = "docs/release-v$version.md"
$releaseNotesSource = Join-Path $sourceRoot $releaseNotesRelative
# Keep this script ASCII for Windows PowerShell 5.1; retain original document names in source hashes.
$manualBaseName = -join @([char]0x53D1, [char]0x7968, [char]0x7BA1, [char]0x7406, [char]0x7CFB, [char]0x7EDF, [char]0x64CD, [char]0x4F5C, [char]0x8BF4, [char]0x660E, [char]0x4E66)
$manualRelative = "docs/$manualBaseName-v$version.docx"
$manualSource = Join-Path $sourceRoot $manualRelative
$embeddedTemplateRelative = 'invoice_desktop/templates/private_car_v1.xlsx'
$embeddedTemplateSource = Join-Path $sourceRoot $embeddedTemplateRelative
$artifactToolSource = Join-Path $sourceRoot 'tools\release_artifacts.py'
$artifactTool = Join-Path $buildRoot 'tools\release_artifacts.py'
$rootTemplateName = -join @([char]0x65B0, [char]0x4EE3, [char]0x79C1, [char]0x8F66, [char]0x516C, [char]0x7528, [char]0x8D39, [char]0x7528, [char]0x7EDF, [char]0x8BA1, [char]0x8868, [char]0x005F, [char]0x6A21, [char]0x677F, [char]0x002E, [char]0x0078, [char]0x006C, [char]0x0073, [char]0x0078)
$rootTemplateSource = Join-Path $sourceRoot $rootTemplateName
Write-Output "BUILD_START=v$version; SkipBuild=$SkipBuild"

function Invoke-ReleasePython {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
    $previousPreference = $ErrorActionPreference
    try {
        # unittest/PyInstaller write progress to stderr; inspect the real exit code.
        $ErrorActionPreference = 'Continue'
        & $python @Arguments 2>&1 | ForEach-Object { Write-Output $_.ToString() }
        $exitCode = $LASTEXITCODE
    }
    finally { $ErrorActionPreference = $previousPreference }
    if ($exitCode -ne 0) { throw "Python command failed with exit code $exitCode" }
}

function Assert-BuildSnapshot {
    foreach ($relative in @($releaseNotesRelative, $manualRelative, $embeddedTemplateRelative, $rootTemplateName)) {
        if (-not $sourceHashes.Contains($relative)) { throw "Snapshot hash missing: $relative" }
    }
    Invoke-ReleasePython $artifactTool verify $buildRoot
}

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "Python not found: $python" }
if (-not (Test-Path -LiteralPath $artifactToolSource -PathType Leaf)) { throw 'Release artifact tool is missing.' }
if (-not (Test-Path -LiteralPath $releaseNotesSource -PathType Leaf)) { throw 'v1.0.17 release notes are missing.' }
if (-not (Test-Path -LiteralPath $manualSource -PathType Leaf)) { throw "v1.0.17 user manual is missing: $manualSource" }
if (-not (Test-Path -LiteralPath $embeddedTemplateSource -PathType Leaf)) { throw 'Embedded private-car template is missing.' }
if (-not (Test-Path -LiteralPath $rootTemplateSource -PathType Leaf)) { throw 'Private-car workbook template is missing.' }
if ($buildRoot -match '[^\x21-\x7e]' -or $distRoot -match '[^\x21-\x7e]') { throw 'Build paths must be ASCII without spaces.' }
if ($versionInfoText -notmatch "StringTable\(\s*u'000004B0'") { throw 'Version language must be neutral.' }
if ($versionInfoText -notmatch "VarStruct\(u'Translation',\s*\[0,\s*1200\]\)") { throw 'Translation must be [0, 1200].' }
$pythonVersion = (Invoke-ReleasePython -c "import sys; assert sys.version_info[:2] == (3, 8), sys.version; print('.'.join(map(str, sys.version_info[:3])))") -join ''
if ($pythonVersion -notmatch '^3\.8\.\d+$') { throw 'Release interpreter must be Python 3.8.' }

if (-not $SkipBuild) {
    foreach ($path in @($buildRoot, $distRoot, $releaseRoot, $releaseZip)) {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
    }
    New-Item -ItemType Directory -Path $buildRoot -Force | Out-Null
    foreach ($file in @('desktop_app.py', 'version_info.txt', 'requirements-python.txt', 'ui_config.txt')) {
        Copy-Item -LiteralPath (Join-Path $sourceRoot $file) -Destination $buildRoot
    }

    # Include trip_subsidy.py and every test automatically; never copy stale bytecode/build output.
    foreach ($package in @('invoice_desktop', 'python_recognizer', 'tests')) {
        $destination = Join-Path $buildRoot $package
        New-Item -ItemType Directory -Path $destination -Force | Out-Null
        Get-ChildItem -LiteralPath (Join-Path $sourceRoot $package) -Filter '*.py' -File |
            Where-Object { $package -ne 'invoice_desktop' -or $_.Name -ne 'usage_telemetry.py' } |
            Copy-Item -Destination $destination
    }
    $templateDirectory = Join-Path $buildRoot 'invoice_desktop\templates'
    New-Item -ItemType Directory -Path $templateDirectory -Force | Out-Null
    Copy-Item -LiteralPath $embeddedTemplateSource -Destination $templateDirectory
    Copy-Item -LiteralPath $rootTemplateSource -Destination $buildRoot
    $docsDirectory = Join-Path $buildRoot 'docs'
    New-Item -ItemType Directory -Path $docsDirectory -Force | Out-Null
    Copy-Item -LiteralPath $releaseNotesSource -Destination $docsDirectory
    Copy-Item -LiteralPath $manualSource -Destination $docsDirectory

    New-Item -ItemType Directory -Path (Join-Path $buildRoot 'tools') -Force | Out-Null
    Copy-Item -LiteralPath $artifactToolSource -Destination (Join-Path $buildRoot 'tools')
    Copy-Item -LiteralPath (Join-Path $sourceRoot 'tools\resume_release.py') -Destination (Join-Path $buildRoot 'tools')
    Copy-Item -LiteralPath (Join-Path $sourceRoot 'tools\publish_release_v1_0_17.py') -Destination (Join-Path $buildRoot 'tools')
    Copy-Item -LiteralPath (Join-Path $sourceRoot 'docs\release-process.md') -Destination $docsDirectory
    Invoke-ReleasePython $artifactTool manifest $buildRoot
}
else {
    # Revalidate the immutable snapshot and rerun all tests, rather than claiming an ambiguous prior pass.
    $hashPath = Join-Path $buildRoot 'source-hashes.json'
    if (-not (Test-Path -LiteralPath $hashPath -PathType Leaf)) {
        throw 'Build snapshot or source-hashes.json is missing; run without -SkipBuild first.'
    }
    foreach ($path in @($releaseRoot, $releaseZip)) {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
    }
}
$sourceHashes = [ordered]@{}
(Get-Content -LiteralPath (Join-Path $buildRoot 'source-hashes.json') -Raw -Encoding UTF8 | ConvertFrom-Json).PSObject.Properties | ForEach-Object {
    $sourceHashes[$_.Name] = $_.Value
}
Assert-BuildSnapshot
$prohibitedCalls = Get-ChildItem -LiteralPath (Join-Path $buildRoot 'invoice_desktop'),(Join-Path $buildRoot 'python_recognizer') -Filter '*.py' -File |
    Select-String -Pattern '\b(?:import\s+ctypes|from\s+ctypes\b|ctypes\s*\.|windll\s*\.|WinDLL\s*\()'
if ($prohibitedCalls) { throw 'Application source must not call Windows API through ctypes.' }

Push-Location $buildRoot
try {
    $previousQtPluginPath = $env:QT_PLUGIN_PATH
    $previousQtPlatform = $env:QT_QPA_PLATFORM
    $env:QT_PLUGIN_PATH = Join-Path (Split-Path -Parent $python) 'Lib\site-packages\PyQt5\Qt5\plugins'
    $env:QT_QPA_PLATFORM = 'windows'
    try {
        Invoke-ReleasePython -m unittest discover -s tests -v | Tee-Object -Variable testOutput
    }
    finally {
        $env:QT_PLUGIN_PATH = $previousQtPluginPath
        $env:QT_QPA_PLATFORM = $previousQtPlatform
    }
    $testText = $testOutput -join "`n"
    $testSummaries = [regex]::Matches($testText, '(?m)^Ran\s+([1-9]\d*)\s+tests?\s+in\b')
    if ($testSummaries.Count -ne 1 -or $testText.TrimEnd() -cnotmatch '(?m)^OK\z') {
        throw 'Could not verify a successful, non-skipped unittest summary.'
    }
    $testCount = [int]$testSummaries[0].Groups[1].Value
    $regressionTests = "$testCount passed under Python 3.8"
    $testEvidence = [ordered]@{
        status = 'passed'
        exit_code = 0
        python_version = $pythonVersion
        test_count = $testCount
        output = $testText
    }

    if (-not $SkipBuild) {
        $embeddedTemplateData = (Join-Path $buildRoot 'invoice_desktop\templates\private_car_v1.xlsx') + ';invoice_desktop/templates'
        Invoke-ReleasePython -m PyInstaller --onedir --windowed --noupx --clean --noconfirm `
            --collect-data rapidocr_onnxruntime --add-data $embeddedTemplateData `
            --name SYNTEC-InvoiceManager --version-file (Join-Path $buildRoot 'version_info.txt') `
            --distpath $distRoot --workpath (Join-Path $buildRoot 'build') `
            --specpath (Join-Path $buildRoot 'spec') desktop_app.py
    }
}
finally { Pop-Location }
Assert-BuildSnapshot

$appRoot = Join-Path $distRoot 'SYNTEC-InvoiceManager'
$exe = Join-Path $appRoot 'SYNTEC-InvoiceManager.exe'
$internal = Join-Path $appRoot '_internal'
$requiredFiles = @{
    Python = @(Get-ChildItem -LiteralPath $internal -Filter 'python38.dll' -File)
    Ctypes = @(Get-ChildItem -LiteralPath $internal -Filter '_ctypes.pyd' -File)
    QtWindows = @(Get-ChildItem -LiteralPath $internal -Filter 'qwindows.dll' -File -Recurse)
    DPAPI = @(Get-ChildItem -LiteralPath $internal -Filter 'win32crypt.pyd' -File -Recurse)
    OCR = @(Get-ChildItem -LiteralPath $internal -Filter '*.onnx' -File -Recurse)
    PrivateCarTemplate = @(Get-ChildItem -LiteralPath (Join-Path $internal 'invoice_desktop\templates') -Filter 'private_car_v1.xlsx' -File)
}
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Executable missing.' }
foreach ($entry in $requiredFiles.GetEnumerator()) {
    if ($entry.Value.Count -eq 0) { throw "Missing runtime component: $($entry.Key)" }
}
if ((Split-Path -Leaf $exe) -notmatch '^SYNTEC') { throw 'Executable must start with SYNTEC.' }
$fileVersion = (Get-Item -LiteralPath $exe).VersionInfo
if ($fileVersion.CompanyName -notmatch 'SYNTEC') { throw 'CompanyName must contain SYNTEC.' }
if ($fileVersion.LegalCopyright -notmatch 'SYNTEC') { throw 'LegalCopyright must contain SYNTEC.' }
if ($fileVersion.FileVersion -ne "$version.0" -or $fileVersion.ProductVersion -ne "$version.0") { throw 'Version mismatch.' }
& $python -c "import sys, win32api; translations = win32api.GetFileVersionInfo(sys.argv[1], r'\VarFileInfo\Translation'); assert list(translations) == [(0, 1200)], translations" $exe
if ($LASTEXITCODE -ne 0) { throw 'Executable translation must be neutral [0, 1200].' }

# Deliver only the verified snapshot, including editable and embedded finance templates.
Copy-Item -LiteralPath (Join-Path $buildRoot $rootTemplateName) -Destination $appRoot -Force
Copy-Item -LiteralPath (Join-Path $buildRoot 'ui_config.txt') -Destination $internal -Force
Copy-Item -LiteralPath $appRoot -Destination $releaseRoot -Recurse
Copy-Item -LiteralPath (Join-Path $buildRoot $releaseNotesRelative) -Destination (Join-Path $releaseRoot 'RELEASE-NOTES.md')
Copy-Item -LiteralPath (Join-Path $buildRoot $manualRelative) -Destination (Join-Path $releaseRoot 'USER-MANUAL.docx')
$deliveryEmbeddedTemplate = Join-Path $releaseRoot "_internal/$embeddedTemplateRelative"
$deliveryRootTemplate = Join-Path $releaseRoot $rootTemplateName
$deliveryManual = Join-Path $releaseRoot 'USER-MANUAL.docx'
$deliveryHashes = ((Invoke-ReleasePython $artifactTool delivery $releaseRoot --snapshot $buildRoot --version $version) -join "`n") | ConvertFrom-Json

# Verify the actual delivery copy (including its non-ASCII parent path) starts and closes normally.
$deliveryExe = Join-Path $releaseRoot 'SYNTEC-InvoiceManager.exe'
$process = Start-Process -FilePath $deliveryExe -WorkingDirectory $releaseRoot -PassThru
try {
    if (-not $process.WaitForInputIdle(30000)) { throw 'GUI did not become idle within 30 seconds.' }
    $process.Refresh()
    if ($process.HasExited) { throw "GUI exited prematurely: $($process.ExitCode)" }
    if ($process.MainWindowHandle -eq [IntPtr]::Zero) { throw 'GUI main window was not created.' }
    $windowTitle = $process.MainWindowTitle
    if (-not $process.CloseMainWindow()) { throw 'GUI did not accept normal close.' }
    if (-not $process.WaitForExit(15000)) { throw 'GUI did not exit normally.' }
    if ($process.ExitCode -ne 0) { throw "GUI exit code: $($process.ExitCode)" }
}
finally {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
    $process.Dispose()
}

$report = [ordered]@{
    version = "$version.0"
    release_date = $releaseDate
    built_at = (Get-Date).ToString('o')
    company = $fileVersion.CompanyName
    copyright = $fileVersion.LegalCopyright
    language = $fileVersion.Language
    mode = 'onedir, windowed, noupx'
    ascii_build_path = $true
    application_ctypes_calls = $false
    regression_tests = $regressionTests
    regression_test_evidence = $testEvidence
    runtime_components = @($requiredFiles.Keys | Sort-Object)
    source_sha256 = $sourceHashes
    gui_startup = 'passed; delivery copy opened a main window and closed with exit code 0'
    window_title = $windowTitle
    domain_policy_validation = 'Requires verification on the target managed machine.'
    executable_sha256 = $deliveryHashes.executable_sha256
    manual_sha256 = $deliveryHashes.manual_sha256
}
$reportPath = Join-Path $releaseRoot 'BUILD-VERIFICATION.json'
$report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $reportPath -Encoding UTF8
Write-Output 'PACKAGING_AND_VERIFYING_ALL_FILES'
$checksum = ((Invoke-ReleasePython $artifactTool package $releaseRoot --zip $releaseZip) -join '').Trim()
if ($checksum -cnotmatch '^[0-9a-f]{64}$') { throw 'Missing verified ZIP checksum.' }

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::OpenRead($releaseZip)
try {
    $entries = @($archive.Entries | ForEach-Object { $_.FullName.Replace('\', '/') })
    if (@($entries | Select-Object -Unique).Count -ne $entries.Count) { throw 'ZIP contains duplicate entries.' }
    foreach ($pattern in @(
        '/SYNTEC-InvoiceManager\.exe$', '/_internal/python38\.dll$', '/_internal/_ctypes\.pyd$',
        '/qwindows\.dll$', '/win32crypt\.pyd$', '\.onnx$',
        '/_internal/invoice_desktop/templates/private_car_v1\.xlsx$',
        '/BUILD-VERIFICATION\.json$', '/USER-MANUAL\.docx$', '/RELEASE-NOTES\.md$'
    )) {
        if (-not ($entries | Where-Object { $_ -match $pattern })) { throw "ZIP missing required component: $pattern" }
    }
    if (-not ($entries | Where-Object { $_.EndsWith('/' + $rootTemplateName, [StringComparison]::Ordinal) })) {
        throw 'ZIP missing root private-car workbook template.'
    }
}
finally { $archive.Dispose() }

"$checksum  $(Split-Path -Leaf $releaseZip)" | Set-Content -LiteralPath (Join-Path $sourceRoot "release\SYNTEC-InvoiceManager-v$version-SHA256.txt") -Encoding ASCII
Write-Output "RELEASE_OK=$releaseZip"
Write-Output "GUI_STARTUP=PASS ($windowTitle)"
Write-Output "VERSION=$($fileVersion.FileVersion); LANGUAGE=$($fileVersion.Language)"
Write-Output "MANUAL_SHA256=$($report.manual_sha256)"
Write-Output "SHA256=$checksum"