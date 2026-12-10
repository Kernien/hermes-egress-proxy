# Build hermes-redirect.exe inside a Go container and place it in .\dist.
# Run from the redirect-helper project root: .\build\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root "dist"
New-Item -ItemType Directory -Force -Path $dist | Out-Null

Write-Host "Building hermes-redirect..."
docker build -f "$root\build\Dockerfile" -t hermes-egress-proxy-helper-build "$root"

$cid = docker create hermes-egress-proxy-helper-build
try {
    docker cp "${cid}:/out/hermes-redirect.exe" "$dist\hermes-redirect.exe"
} finally {
    docker rm $cid | Out-Null
}

& (Join-Path $PSScriptRoot "fetch-windivert.ps1") -Destination $dist

Write-Host "Done. dist\ contains:"
Get-ChildItem "$dist" | Select-Object Name, Length | Format-Table -AutoSize
