[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [string]$Destination = (Join-Path (Split-Path -Parent $PSScriptRoot) 'dist')
)

$ErrorActionPreference = 'Stop'
$version = '2.2.2'
$url = "https://github.com/basil00/WinDivert/releases/download/v$version/WinDivert-$version-A.zip"
$expectedZipSha256 = '63cb41763bb4b20f600b6de04e991a9c2be73279e317d4d82f237b150c5f3f15'
$expectedDllSha256 = 'c1e060ee19444a259b2162f8af0f3fe8c4428a1c6f694dce20de194ac8d7d9a2'
$expectedSysSha256 = '8da085332782708d8767bcace5327a6ec7283c17cfb85e40b03cd2323a90ddc2'

function Get-BytesSha256([byte[]]$Bytes) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        return ([System.BitConverter]::ToString($sha.ComputeHash($Bytes))).Replace('-', '').ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Read-ZipEntryBytes($Entry) {
    $inputStream = $Entry.Open()
    $outputStream = New-Object System.IO.MemoryStream
    try {
        $inputStream.CopyTo($outputStream)
        return $outputStream.ToArray()
    } finally {
        $inputStream.Dispose()
        $outputStream.Dispose()
    }
}

New-Item -ItemType Directory -Force -Path $Destination | Out-Null
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ("hermes-windivert-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $temp | Out-Null
try {
    Write-Host "Downloading pinned WinDivert $version..."
    Add-Type -AssemblyName System.Net.Http
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $client = New-Object System.Net.Http.HttpClient
    try {
        $archiveBytes = $client.GetByteArrayAsync($url).GetAwaiter().GetResult()
    } finally {
        $client.Dispose()
    }
    $actualZipSha256 = Get-BytesSha256 $archiveBytes
    if ($actualZipSha256 -ne $expectedZipSha256) {
        throw "WinDivert archive hash mismatch: expected $expectedZipSha256, got $actualZipSha256"
    }

    $archiveStream = New-Object System.IO.MemoryStream(, $archiveBytes)
    $archive = [System.IO.Compression.ZipArchive]::new($archiveStream, [System.IO.Compression.ZipArchiveMode]::Read)
    try {
        $dllEntry = $archive.Entries | Where-Object { $_.FullName -match '/x64/WinDivert\.dll$' } | Select-Object -First 1
        $sysEntry = $archive.Entries | Where-Object { $_.FullName -match '/x64/WinDivert64\.sys$' } | Select-Object -First 1
        if ($null -eq $dllEntry -or $null -eq $sysEntry) {
            throw 'WinDivert x64 runtime files are missing from the verified archive'
        }
        $dllBytes = Read-ZipEntryBytes $dllEntry
        $sysBytes = Read-ZipEntryBytes $sysEntry
    } finally {
        $archive.Dispose()
        $archiveStream.Dispose()
    }

    $actualDllSha256 = Get-BytesSha256 $dllBytes
    $actualSysSha256 = Get-BytesSha256 $sysBytes
    if ($actualDllSha256 -ne $expectedDllSha256) {
        throw "WinDivert.dll hash mismatch: expected $expectedDllSha256, got $actualDllSha256"
    }
    if ($actualSysSha256 -ne $expectedSysSha256) {
        throw "WinDivert64.sys hash mismatch: expected $expectedSysSha256, got $actualSysSha256"
    }

    $dll = Join-Path $temp 'WinDivert.dll'
    $sys = Join-Path $temp 'WinDivert64.sys'
    [System.IO.File]::WriteAllBytes($dll, $dllBytes)
    [System.IO.File]::WriteAllBytes($sys, $sysBytes)
    $signature = Get-AuthenticodeSignature -LiteralPath $sys
    if ($signature.Status -ne 'Valid') {
        throw "WinDivert driver signature is not valid: $($signature.Status)"
    }

    Copy-Item -LiteralPath $dll -Destination (Join-Path $Destination 'WinDivert.dll') -Force
    Copy-Item -LiteralPath $sys -Destination (Join-Path $Destination 'WinDivert64.sys') -Force
    Write-Host "Verified WinDivert runtime copied to $Destination"
}
finally {
    if (Test-Path -LiteralPath $temp) {
        Remove-Item -LiteralPath $temp -Recurse -Force
    }
}
