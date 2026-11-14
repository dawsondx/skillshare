param(
  [Parameter(Mandatory=$true)][string]$Source,
  [Parameter(Mandatory=$true)][string]$RunDir,
  [Parameter(Mandatory=$true)][string]$Name,
  [Alias("DownloadDir")][string]$OutputDir = "",
  [Alias("DownloadName")][string]$OutputName = ""
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $Source)) {
  throw "源图片不存在：$Source"
}

$resolvedRunDir = (Resolve-Path -LiteralPath $RunDir).Path
$runOutput = Join-Path $resolvedRunDir "output"
New-Item -ItemType Directory -Force -Path $runOutput | Out-Null

$runDestination = Join-Path $runOutput $Name
$sourceFull = [System.IO.Path]::GetFullPath($Source)
$runFull = [System.IO.Path]::GetFullPath($runDestination)
if ($sourceFull -ne $runFull) {
  Copy-Item -LiteralPath $Source -Destination $runDestination -Force
}

if ([string]::IsNullOrWhiteSpace($OutputDir)) {
  $OutputDir = Join-Path $resolvedRunDir "output"
}

if ([string]::IsNullOrWhiteSpace($OutputName)) {
  $OutputName = $Name
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$outputDestination = Join-Path $OutputDir $OutputName
$outputFull = [System.IO.Path]::GetFullPath($outputDestination)
if ($sourceFull -ne $outputFull) {
  Copy-Item -LiteralPath $Source -Destination $outputDestination -Force
}

[pscustomobject]@{
  ok = $true
  source = $Source
  runOutput = $runDestination
  output = $outputDestination
} | ConvertTo-Json -Depth 3
