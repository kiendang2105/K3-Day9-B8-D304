$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$validator = Join-Path $repoRoot "src\validate_outputs.py"
$outputDir = Join-Path $repoRoot "output"
$zipPath = Join-Path $repoRoot "output.zip"

python $validator
if ($LASTEXITCODE -ne 0) {
    throw "Semantic validation failed; submission ZIP was not created."
}

$outputFiles = @(Get-ChildItem -LiteralPath $outputDir -Filter "EC_*.json" | Sort-Object Name)
$expectedNames = 1..50 | ForEach-Object { "EC_{0:D3}.json" -f $_ }
$actualNames = @($outputFiles.Name)

if ($outputFiles.Count -ne 50) {
    throw "Expected 50 output files, found $($outputFiles.Count)."
}
if (Compare-Object -ReferenceObject $expectedNames -DifferenceObject $actualNames) {
    throw "Output filenames do not exactly match EC_001.json through EC_050.json."
}

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
if ([System.IO.File]::Exists($zipPath)) {
    [System.IO.File]::Delete($zipPath)
}

$archive = [System.IO.Compression.ZipFile]::Open(
    $zipPath,
    [System.IO.Compression.ZipArchiveMode]::Create
)
try {
    foreach ($file in $outputFiles) {
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $archive,
            $file.FullName,
            $file.Name,
            [System.IO.Compression.CompressionLevel]::Optimal
        ) | Out-Null
    }
}
finally {
    $archive.Dispose()
}

$verificationArchive = [System.IO.Compression.ZipFile]::OpenRead($zipPath)
try {
    $zipNames = @($verificationArchive.Entries.Name | Sort-Object)
    if ($zipNames.Count -ne 50) {
        throw "ZIP verification failed: expected 50 entries, found $($zipNames.Count)."
    }
    if (Compare-Object -ReferenceObject $expectedNames -DifferenceObject $zipNames) {
        throw "ZIP verification failed: unexpected entry names."
    }
}
finally {
    $verificationArchive.Dispose()
}

Write-Output "Created $zipPath with 50 validated JSON files."
