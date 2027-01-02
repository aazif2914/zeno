param(
    [string]$Zip,
    [Parameter(Mandatory=$true)][string]$OutDir,
    [string]$CertificateThumbprint,
    [string]$SignTool,
    [string]$TimestampUrl,
    [switch]$MaintenanceOnly,
    [string]$MaintenancePath
)
$ErrorActionPreference = 'Stop'
$signing = $CertificateThumbprint -or $SignTool -or $TimestampUrl
if ($signing -and !($CertificateThumbprint -and $SignTool -and $TimestampUrl)) {
    throw 'Provide CertificateThumbprint, SignTool, and TimestampUrl together.'
}
$signer = Join-Path $PSScriptRoot 'Sign-WindowsFiles.ps1'
$csc = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$source = Join-Path $PSScriptRoot 'ZenoSetup.cs'
$manifest = Join-Path $PSScriptRoot 'ZenoSetup.manifest'
if (($MaintenanceOnly -and ($Zip -or $MaintenancePath)) -or (!$MaintenanceOnly -and !$Zip)) {
    throw 'Supply a ZIP for Setup or use MaintenanceOnly by itself.'
}
if ($MaintenancePath -and $signing) {
    throw 'Supply an already signed MaintenancePath or use local signing, not both.'
}
if (!$MaintenanceOnly) { $archive = (Resolve-Path -LiteralPath $Zip).Path }
$target = (New-Item -ItemType Directory -Force -Path $OutDir).FullName
$runtime = Join-Path $target 'ZenoMaintenance.exe'
$setup = Join-Path $target 'ZenoSetup-x64.exe'
$refs = @('/r:System.dll','/r:System.Core.dll','/r:System.Windows.Forms.dll','/r:Microsoft.CSharp.dll','/r:System.IO.Compression.dll')
$icon = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\assets\zeno.ico')).Path
$refs += @('/platform:x64','/codepage:65001','/r:System.Drawing.dll',"/win32icon:$icon")
[xml]$manifestXml = Get-Content -LiteralPath $manifest -Raw
$version = $manifestXml.assembly.assemblyIdentity.version
if ($version -notmatch '^[0-9]+(\.[0-9]+){3}$') { throw 'Expected a four-part installer version.' }
$metadata = Join-Path $target 'ZenoAssemblyInfo.cs'
@"
[assembly: System.Reflection.AssemblyProduct("Zeno")]
[assembly: System.Reflection.AssemblyFileVersion("$version")]
[assembly: System.Reflection.AssemblyInformationalVersion("$version")]
"@ | Set-Content -LiteralPath $metadata -Encoding UTF8
if ($MaintenancePath) {
    $runtime = (Resolve-Path -LiteralPath $MaintenancePath).Path
    $signature = Get-AuthenticodeSignature -LiteralPath $runtime
    if ($signature.Status -ne 'Valid' -or !$signature.TimeStamperCertificate) {
        throw 'MaintenancePath must have a valid timestamped signature.'
    }
} else {
    & $csc /nologo /target:winexe /optimize+ "/win32manifest:$manifest" "/out:$runtime" $refs $source $metadata
    if ($LASTEXITCODE -ne 0) { throw 'Could not build Zeno maintenance.' }
    if ($signing) {
        & $signer -Path $runtime -CertificateThumbprint $CertificateThumbprint -SignTool $SignTool -TimestampUrl $TimestampUrl
    }
}
if ($MaintenanceOnly) { return }
& $csc /nologo /target:winexe /optimize+ "/win32manifest:$manifest" "/out:$setup" $refs "/resource:$archive,Zeno-Windows-x64.zip" "/resource:$runtime,ZenoMaintenance.exe" $source $metadata
if ($LASTEXITCODE -ne 0) { throw 'Could not build Zeno Setup.' }

if ($signing) {
    & $signer -Path $setup -CertificateThumbprint $CertificateThumbprint -SignTool $SignTool -TimestampUrl $TimestampUrl
}
