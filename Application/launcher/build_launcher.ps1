# Rebuild the Windows x64 RF Atlas launcher. Does not build an installer.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    throw "csc.exe was not found. Install .NET Framework 4.x developer tools or the Windows targeting pack."
}
$source = Join-Path $here "RFAtlasLauncher.cs"
$info = Join-Path $here "AssemblyInfo.cs"
$icon = Join-Path (Split-Path -Parent $here) "branding\rfatlas.ico"
$out = Join-Path $here "RFAtlas.exe"
& $csc /nologo /target:winexe /platform:x64 /optimize+ /utf8output /win32icon:$icon /r:System.Web.Extensions.dll /r:System.Windows.Forms.dll /out:$out $source $info
if ($LASTEXITCODE -ne 0) {
    throw "Launcher compilation failed."
}
Write-Host "Built $out"
