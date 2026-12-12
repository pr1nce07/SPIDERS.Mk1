# Runs fwbuild.py inside WSL. Every argument is passed through, e.g.
#   .\firmware\builder\build_firmware.ps1 list
#   .\firmware\builder\build_firmware.ps1 --mirror /root/ardupilot-471 build --target pixhawk6c
#   .\firmware\builder\build_firmware.ps1 build --board CubeOrange --vehicle heli --scripts sd
# Set $env:SPIDERS_WSL_DISTRO to pick a distro (default: Ubuntu-24.04).
# No ErrorActionPreference=Stop: in Windows PowerShell 5.1 a native tool's stderr
# (git and waf progress) would then abort the script when output is redirected.
$distro = if ($env:SPIDERS_WSL_DISTRO) { $env:SPIDERS_WSL_DISTRO } else { 'Ubuntu-24.04' }
$script = Join-Path $PSScriptRoot 'fwbuild.py'
$wslScript = (& wsl.exe -d $distro -- wslpath -a ($script -replace '\\', '/')).Trim()
if (-not $wslScript) { throw "WSL distro '$distro' not available (wsl -l -v)" }
& wsl.exe -d $distro -- python3 $wslScript @args
exit $LASTEXITCODE
