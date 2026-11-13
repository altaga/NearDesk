# Build the NearDesk hardware registry contract.
#
# Everything is local: the Rust toolchain lives in <repo>/.toolchain, the MSVC
# linker comes from the Visual Studio Build Tools that are already installed,
# and nothing is written outside the repository.
#
#   powershell -ExecutionPolicy Bypass -File contracts\build.ps1

$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$contract = Join-Path $PSScriptRoot "hardware_registry"
$toolchain = Join-Path $repo ".toolchain"

# Local toolchain (never a global one).
$env:RUSTUP_HOME = Join-Path $toolchain "rustup"
$env:CARGO_HOME = Join-Path $toolchain "cargo"
$env:PATH = "$($env:CARGO_HOME)\bin;$env:PATH"

# MSVC environment (cl/link) from the installed Build Tools.
$vcvars = @(
  "C:\Program Files (x86)\Microsoft Visual Studio\2019\BuildTools\VC\Auxiliary\Build\vcvars64.bat",
  "C:\Program Files\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($vcvars) {
  Write-Output "MSVC env: $vcvars"
  cmd /c "`"$vcvars`" >nul && set" | ForEach-Object {
    if ($_ -match '^([^=]+)=(.*)$') {
      Set-Item -Path "Env:$($matches[1])" -Value $matches[2]
    }
  }
} else {
  Write-Output "MSVC env not found; relying on the default linker."
}

Push-Location $contract
try {
  & "$($env:CARGO_HOME)\bin\cargo.exe" --version
  & "$($env:CARGO_HOME)\bin\rustup.exe" target add wasm32-unknown-unknown
  # `--cfg near` is what cargo-near sets. It makes near-sdk call the chain's host functions (real panic
  # messages, native SHA-256 and Ed25519) instead of its pure-Rust fallbacks, which are not for on-chain use.
  $env:RUSTFLAGS = "--cfg near"
  & "$($env:CARGO_HOME)\bin\cargo.exe" build --target wasm32-unknown-unknown --release
  if ($LASTEXITCODE -ne 0) { throw "cargo build failed" }

  $wasm = Join-Path $contract "target\wasm32-unknown-unknown\release\hardware_registry.wasm"
  if (-not (Test-Path $wasm)) { throw "the wasm artifact was not produced" }
  Write-Output "wasm: $wasm ($((Get-Item $wasm).Length) bytes)"
} finally {
  Pop-Location
}
