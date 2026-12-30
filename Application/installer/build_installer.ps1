# Reproducible RF Atlas Windows x64 installer build. Does not install RF Atlas.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$wslHere = (wsl.exe -e wslpath -a $here).Trim()
wsl.exe -e bash -lc "cd '$wslHere' && chmod +x ./build_installer.sh ./stage_release.sh ./provision_wsl.sh && ./build_installer.sh"
if ($LASTEXITCODE -ne 0) {
    throw "Installer build failed."
}
