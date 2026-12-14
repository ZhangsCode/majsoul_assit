$ErrorActionPreference = 'Stop'
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$meta = Join-Path $env:WINDIR 'System32\WinMetadata'
$refs = @('Foundation','Media','Storage','Globalization','Graphics') | ForEach-Object { "/r:$meta\Windows.$_.winmd" }
& "$framework\csc.exe" /nologo /optimize+ /target:winexe /platform:x64 "/out:$PSScriptRoot\LocalOcr.exe" /r:System.Runtime.dll /r:System.Web.Extensions.dll /r:System.Runtime.WindowsRuntime.dll /r:System.Runtime.WindowsRuntime.UI.Xaml.dll /r:System.Runtime.InteropServices.WindowsRuntime.dll $refs "$PSScriptRoot\LocalOcr.cs"
if ($LASTEXITCODE -ne 0) { throw 'C# build failed' }
