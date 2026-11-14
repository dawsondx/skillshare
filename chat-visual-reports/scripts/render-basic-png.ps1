param(
  [Parameter(Mandatory=$true)][string]$Persona,
  [Parameter(Mandatory=$true)][string]$Out,
  [int]$Width = 1600,
  [int]$Height = 2400
)

$ErrorActionPreference = "Stop"
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
Add-Type -AssemblyName System.Drawing

function New-Brush($Hex) {
  return New-Object System.Drawing.SolidBrush([System.Drawing.ColorTranslator]::FromHtml($Hex))
}

function New-Pen($Hex, $Width = 1) {
  return New-Object System.Drawing.Pen([System.Drawing.ColorTranslator]::FromHtml($Hex), $Width)
}

function Draw-RoundRect($Graphics, $Brush, [float]$X, [float]$Y, [float]$W, [float]$H, [float]$R) {
  $path = New-Object System.Drawing.Drawing2D.GraphicsPath
  $d = $R * 2
  $path.AddArc($X, $Y, $d, $d, 180, 90)
  $path.AddArc($X + $W - $d, $Y, $d, $d, 270, 90)
  $path.AddArc($X + $W - $d, $Y + $H - $d, $d, $d, 0, 90)
  $path.AddArc($X, $Y + $H - $d, $d, $d, 90, 90)
  $path.CloseFigure()
  $Graphics.FillPath($Brush, $path)
  $path.Dispose()
}

function Draw-WrappedText($Graphics, $Text, $Font, $Brush, [float]$X, [float]$Y, [float]$W, [float]$LineHeight, [int]$MaxLines) {
  $value = (([string]$Text) -replace "`r|`n", " ")
  $value = ($value -replace "\s+", " ").Trim()
  if ([string]::IsNullOrWhiteSpace($value)) { return $Y }
  $line = ""
  $lines = New-Object System.Collections.Generic.List[string]
  foreach ($ch in $value.ToCharArray()) {
    $candidate = $line + $ch
    if ($Graphics.MeasureString($candidate, $Font).Width -gt $W -and $line.Length -gt 0) {
      $lines.Add($line)
      $line = [string]$ch
    } else {
      $line = $candidate
    }
  }
  if ($line.Length -gt 0) { $lines.Add($line) }
  $count = [Math]::Min($MaxLines, $lines.Count)
  for ($i = 0; $i -lt $count; $i++) {
    $outText = $lines[$i]
    if ($i -eq $count - 1 -and $lines.Count -gt $count -and $outText.Length -gt 1) {
      $outText = $outText.Substring(0, $outText.Length - 1) + "…"
    }
    $Graphics.DrawString($outText, $Font, $Brush, $X, $Y + $i * $LineHeight)
  }
  return $Y + $count * $LineHeight
}

function Resolve-AvatarPath($PathText, $BaseDir) {
  $text = ([string]$PathText).Trim()
  if ([string]::IsNullOrWhiteSpace($text)) { return "" }
  if ($text -match "^https?://") { return "" }
  if ([System.IO.Path]::IsPathRooted($text)) { return $text }
  return Join-Path $BaseDir $text
}

function Format-Count($Value) {
  $number = 0
  if ([int]::TryParse(([string]$Value), [ref]$number) -and $number -gt 0) {
    return $number.ToString("N0", [System.Globalization.CultureInfo]::GetCultureInfo("zh-CN"))
  }
  return ""
}

function Build-ScopeLine($Data) {
  $scope = $Data.dataScope
  $parts = New-Object System.Collections.Generic.List[string]
  if ($scope) {
    $start = [string]$(if ($scope.sourceStartDate) { $scope.sourceStartDate } else { $scope.selectedStartDate })
    $end = [string]$(if ($scope.sourceEndDate) { $scope.sourceEndDate } else { $scope.selectedEndDate })
    if (-not [string]::IsNullOrWhiteSpace($start) -and -not [string]::IsNullOrWhiteSpace($end)) { $parts.Add("来源 $start 至 $end") }
    $original = Format-Count $scope.originalChatCount
    $period = Format-Count $scope.periodChatCount
    $cleaned = Format-Count $scope.cleanedMessageCount
    if ($original) { $parts.Add("原始聊天 $original 条") }
    if ($period -and $period -ne $original) { $parts.Add("本期统计 $period 条") }
    if ($cleaned -and $cleaned -ne $period -and $cleaned -ne $original) { $parts.Add("清洗后 $cleaned 条") }
  } else {
    $source = Format-Count $Data.sourceMessageCount
    $cleaned = Format-Count $Data.precleanedMessageCount
    if ($source) { $parts.Add("来源消息 $source 条") }
    if ($cleaned -and $cleaned -ne $source) { $parts.Add("清洗后 $cleaned 条") }
  }
  $core = Format-Count $Data.totalMessages
  if ($core) { $parts.Add("核心证据 $core 条") }
  if ($parts.Count -eq 0) { return "按当前上传聊天记录动态统计" }
  return ($parts -join " · ")
}

if (-not (Test-Path -LiteralPath $Persona)) { throw "画像数据不存在：$Persona" }
$personaFull = (Resolve-Path -LiteralPath $Persona).Path
$baseDir = Split-Path -Parent $personaFull
$data = Get-Content -LiteralPath $personaFull -Raw -Encoding UTF8 | ConvertFrom-Json

$bitmap = New-Object System.Drawing.Bitmap($Width, $Height)
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$graphics.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit

$fontName = "Microsoft YaHei"
$titleFont = New-Object System.Drawing.Font($fontName, 54, [System.Drawing.FontStyle]::Bold)
$subtitleFont = New-Object System.Drawing.Font($fontName, 22, [System.Drawing.FontStyle]::Regular)
$nameFont = New-Object System.Drawing.Font($fontName, 25, [System.Drawing.FontStyle]::Bold)
$bodyFont = New-Object System.Drawing.Font($fontName, 16, [System.Drawing.FontStyle]::Regular)
$smallFont = New-Object System.Drawing.Font($fontName, 13, [System.Drawing.FontStyle]::Regular)
$codeFont = New-Object System.Drawing.Font($fontName, 15, [System.Drawing.FontStyle]::Bold)
$avatarFont = New-Object System.Drawing.Font($fontName, 38, [System.Drawing.FontStyle]::Bold)
$avatarCodeFont = New-Object System.Drawing.Font($fontName, 12, [System.Drawing.FontStyle]::Bold)

$paper = New-Brush "#F7F4EF"
$ink = New-Brush "#172026"
$muted = New-Brush "#6B7280"
$white = New-Brush "#FFFFFF"
$linePen = New-Pen "#D8D1C7" 1
$accent = New-Brush "#E85D3F"

$graphics.FillRectangle($paper, 0, 0, $Width, $Height)
$graphics.DrawLine((New-Pen "#172026" 4), 80, 245, $Width - 80, 245)
$graphics.DrawString("$($data.groupName)", $titleFont, $ink, 80, 62)
$graphics.DrawString("SBTI 成员画像 Top10", $titleFont, $ink, 80, 128)
$graphics.DrawString("统计周期 $($data.period) · $(Build-ScopeLine $data)", $subtitleFont, $muted, 84, 205)

$kwX = 84
$kwY = 278
foreach ($kw in @($data.topKeywords | Select-Object -First 8)) {
  $label = [string]$kw.term
  $w = [Math]::Max(86, $graphics.MeasureString($label, $smallFont).Width + 28)
  Draw-RoundRect $graphics (New-Brush "#FFFFFF") $kwX $kwY $w 38 8
  $graphics.DrawRectangle($linePen, $kwX, $kwY, $w, 38)
  $graphics.DrawString($label, $smallFont, $ink, $kwX + 14, $kwY + 9)
  $kwX += $w + 12
}

$left = 80
$top = 350
$gap = 22
$cardW = ($Width - $left * 2 - $gap) / 2
$cardH = 350
$people = @($data.people | Select-Object -First 10)
for ($i = 0; $i -lt $people.Count; $i++) {
  $person = $people[$i]
  $col = $i % 2
  $row = [Math]::Floor($i / 2)
  $x = $left + $col * ($cardW + $gap)
  $y = $top + $row * ($cardH + $gap)
  $typeColor = if ($person.type.color) { [string]$person.type.color } else { "#2563EB" }
  Draw-RoundRect $graphics $white $x $y $cardW $cardH 10
  $graphics.DrawRectangle($linePen, $x, $y, $cardW, $cardH)
  $graphics.FillRectangle((New-Brush $typeColor), $x, $y, 10, $cardH)
  $graphics.DrawString("#$($person.rank)", $codeFont, (New-Brush $typeColor), $x + $cardW - 58, $y + 18)

  $avatarX = $x + 30
  $avatarY = $y + 86
  $avatarSize = 132
  $avatarPath = Resolve-AvatarPath $person.avatar.path $baseDir
  if (-not [string]::IsNullOrWhiteSpace($avatarPath) -and (Test-Path -LiteralPath $avatarPath)) {
    $img = [System.Drawing.Image]::FromFile($avatarPath)
    try { $graphics.DrawImage($img, $avatarX, $avatarY, $avatarSize, $avatarSize) } finally { $img.Dispose() }
  } else {
    Draw-RoundRect $graphics (New-Brush "#F3F4F6") $avatarX $avatarY $avatarSize $avatarSize 10
    $graphics.DrawEllipse((New-Pen $typeColor 4), $avatarX + 26, $avatarY + 22, 80, 80)
    $initial = ([string]$person.name)
    if ($initial.Length -gt 0) { $initial = $initial.Substring(0, 1) }
    $size = $graphics.MeasureString($initial, $avatarFont)
    $graphics.DrawString($initial, $avatarFont, (New-Brush $typeColor), $avatarX + 66 - ($size.Width / 2), $avatarY + 38)
    $code = [string]$person.type.code
    $codeSize = $graphics.MeasureString($code, $avatarCodeFont)
    $graphics.DrawString($code, $avatarCodeFont, (New-Brush $typeColor), $avatarX + 66 - ($codeSize.Width / 2), $avatarY + 105)
  }

  $textX = $avatarX + $avatarSize + 24
  $textW = $cardW - ($textX - $x) - 28
  Draw-WrappedText $graphics ([string]$person.name) $nameFont $ink $textX ($y + 62) $textW 34 1 | Out-Null
  $graphics.DrawString("$($person.count) 条 · $($person.percent)%", $bodyFont, $muted, $textX, $y + 104)
  Draw-RoundRect $graphics (New-Brush "#F3F4F6") $textX ($y + 138) 210 34 7
  $graphics.DrawString("$($person.type.code) · $($person.type.name)", $codeFont, (New-Brush $typeColor), $textX + 10, $y + 145)
  $terms = @($person.terms | Select-Object -First 4 | ForEach-Object { [string]$_.term }) -join " / "
  Draw-WrappedText $graphics $terms $smallFont $muted $textX ($y + 188) $textW 22 2 | Out-Null
  $graphics.FillRectangle($accent, $textX, $y + 248, 4, 58)
  Draw-WrappedText $graphics ([string]$person.quote) $bodyFont $ink ($textX + 14) ($y + 244) ($textW - 20) 25 2 | Out-Null
}

$graphics.DrawString("输出模式：system-drawing-fallback · HTML 已同步生成", $smallFont, $muted, 84, $Height - 52)

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Out) | Out-Null
$bitmap.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)

$graphics.Dispose()
$bitmap.Dispose()
$titleFont.Dispose()
$subtitleFont.Dispose()
$nameFont.Dispose()
$bodyFont.Dispose()
$smallFont.Dispose()
$codeFont.Dispose()
$avatarFont.Dispose()
$avatarCodeFont.Dispose()

[pscustomobject]@{
  ok = $true
  out = $Out
  width = $Width
  height = $Height
} | ConvertTo-Json -Depth 3
