$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

if (-not [Environment]::Is64BitOperatingSystem -or
    [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'This setup supports Windows x64. Install Tesseract and rus/eng for your platform.'
}

$ocrDir = Join-Path (Split-Path -Parent $PSScriptRoot) '.ocr'
$downloads = Join-Path $ocrDir 'downloads'
$languages = Join-Path $ocrDir 'tessdata'
$tesseract = Join-Path $ocrDir 'tesseract.exe'
New-Item -ItemType Directory -Force -Path $downloads, $languages | Out-Null

function Download-Verified($Url, $Path, $Sha256) {
    if (-not (Test-Path -LiteralPath $Path) -or (Get-FileHash -LiteralPath $Path).Hash -ne $Sha256) {
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Path -TimeoutSec 180
    }
    if ((Get-FileHash -LiteralPath $Path).Hash -ne $Sha256) {
        throw "Checksum mismatch: $Path"
    }
}

function Expand-With7Zip($Tool, $Archive, $OutputDir, $Files) {
    & $Tool x -y -bso0 "-o$OutputDir" $Archive @Files
    if ($LASTEXITCODE -ne 0) { throw "Could not extract $Archive" }
}

if (-not (Test-Path -LiteralPath $tesseract)) {
    $sevenZip = 'https://github.com/ip7z/7zip/releases/download/26.04'
    $bootstrap = Join-Path $downloads '7zr.exe'
    $archive = Join-Path $downloads '7z2604-x64.exe'
    $fullTool = Join-Path $downloads '7z.exe'
    $setup = Join-Path $downloads 'tesseract-5.5.3.exe'
    Download-Verified "$sevenZip/7zr.exe" $bootstrap '256feca8e274e5da655e2a284fabafd9f554365eb164862089dacd4e8276d282'
    Download-Verified "$sevenZip/7z2604-x64.exe" $archive 'd54bf805f9f3704d1e8db2fa3498ae7ef2df0312b40b558e7c71c734430a665d'
    Expand-With7Zip $bootstrap $archive $downloads @('7z.exe', '7z.dll')

    $release = 'https://github.com/tesseract-ocr/tesseract/releases/download/5.5.3'
    Download-Verified "$release/tesseract-ocr-w64-setup-5.5.3.20260724.exe" $setup 'bee9e3434bd94fd65387d9be28cd467a41f61b1275383b55b0f59a1331270ae4'
    Expand-With7Zip $fullTool $setup $ocrDir @('tesseract.exe', '*.dll')
}

$models = 'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/923915d4ced2a7235221788285785a29c4a42d4a'
Download-Verified "$models/rus.traineddata" (Join-Path $languages 'rus.traineddata') 'e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225'
Download-Verified "$models/eng.traineddata" (Join-Path $languages 'eng.traineddata') '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'
$available = @(& $tesseract --tessdata-dir $languages --list-langs)
if ($LASTEXITCODE -ne 0 -or 'rus' -notin $available -or 'eng' -notin $available) {
    throw 'Tesseract could not load Russian and English language models.'
}
Write-Output 'Local OCR is ready. Start or restart the RegRadar backend.'
