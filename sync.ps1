param(
    [string]$Message = "Update public proxy rules",
    [switch]$DryRun,
    [switch]$Publish
)
$ErrorActionPreference = "Stop"
if ($DryRun -and $Publish) { throw "Choose either -DryRun or -Publish." }
if ((Split-Path -Leaf $PSScriptRoot) -ne "local") { throw "Run sync.ps1 from the local checkout." }
$remoteNames = git -C $PSScriptRoot remote
if ($LASTEXITCODE -ne 0 -or $remoteNames) { throw "The local checkout must have no remotes." }
$mode = if ($Publish) { "--publish" } else { "--dry-run" }
python (Join-Path $PSScriptRoot "build.py")
if ($LASTEXITCODE -ne 0) { throw "Build failed." }
python (Join-Path $PSScriptRoot "publish.py") $mode --message $Message
if ($LASTEXITCODE -ne 0) { throw "Release checks or publication failed." }

