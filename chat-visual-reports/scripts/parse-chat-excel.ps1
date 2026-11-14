param(
  [Parameter(Mandatory=$true)][string]$Xlsx,
  [Parameter(Mandatory=$true)][string]$OutDir,
  [string]$GroupName = "",
  [string]$StartDate = "",
  [string]$EndDate = "",
  [string]$SheetName = "",
  [string]$AssetDir = ""
)

$ErrorActionPreference = "Stop"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8NoBom
Add-Type -AssemblyName System.IO.Compression.FileSystem

function Clean-Text($Value) {
  return (([string]$Value) -replace "`r|`n", " " -replace "\s+", " ").Trim()
}

function Normalize-Header($Value) {
  return (Clean-Text $Value).ToLowerInvariant() -replace "\s+", "" -replace "：|:", ""
}

function Read-ZipEntryText($Zip, $Name) {
  $entry = $Zip.GetEntry($Name)
  if (-not $entry) { $entry = $Zip.GetEntry(([string]$Name).Replace("/", "\")) }
  if (-not $entry) { return "" }
  $stream = $entry.Open()
  try {
    $reader = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::UTF8, $true)
    try { return $reader.ReadToEnd() } finally { $reader.Dispose() }
  } finally {
    $stream.Dispose()
  }
}

function Save-ZipEntry($Zip, $Name, $Destination) {
  $entry = $Zip.GetEntry($Name)
  if (-not $entry) { $entry = $Zip.GetEntry(([string]$Name).Replace("/", "\")) }
  if (-not $entry) { return $false }
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Destination) | Out-Null
  $inputStream = $entry.Open()
  try {
    $outputStream = [System.IO.File]::Open($Destination, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write)
    try { $inputStream.CopyTo($outputStream) } finally { $outputStream.Dispose() }
  } finally {
    $inputStream.Dispose()
  }
  return $true
}

function Normalize-ZipPath($BaseEntry, $Target) {
  $targetText = ([string]$Target).Replace("\", "/")
  if ($targetText.StartsWith("/")) { return $targetText.TrimStart("/") }
  $baseDir = ([System.IO.Path]::GetDirectoryName($BaseEntry)).Replace("\", "/")
  $parts = New-Object System.Collections.Generic.List[string]
  foreach ($part in (($baseDir + "/" + $targetText) -split "/")) {
    if ([string]::IsNullOrWhiteSpace($part) -or $part -eq ".") { continue }
    if ($part -eq "..") {
      if ($parts.Count -gt 0) { $parts.RemoveAt($parts.Count - 1) }
      continue
    }
    $parts.Add($part)
  }
  return ($parts -join "/")
}

function Get-RelsEntryName($EntryName) {
  $dir = ([System.IO.Path]::GetDirectoryName($EntryName)).Replace("\", "/")
  $file = [System.IO.Path]::GetFileName($EntryName)
  return "$dir/_rels/$file.rels"
}

function Get-ColumnIndex($CellRef) {
  $letters = ([string]$CellRef -replace "\d", "").ToUpperInvariant()
  if ([string]::IsNullOrWhiteSpace($letters)) { return -1 }
  $sum = 0
  foreach ($ch in $letters.ToCharArray()) {
    $sum = $sum * 26 + ([int][char]$ch - [int][char]'A' + 1)
  }
  return $sum - 1
}

function Get-CellValue($Cell, $Strings) {
  $raw = ""
  $vNodes = $Cell.GetElementsByTagName("v")
  if ($vNodes.Count -gt 0) {
    $raw = $vNodes[0].InnerText
  } elseif ($Cell.t -eq "inlineStr") {
    return Clean-Text $Cell.InnerText
  }
  if ($Cell.t -eq "s" -and $raw -ne "") {
    $index = [int]$raw
    if ($index -ge 0 -and $index -lt $Strings.Count) { return $Strings[$index] }
  }
  return Clean-Text $raw
}

function Get-RowValues($Row, $Strings) {
  $map = @{}
  $fallbackIndex = 0
  foreach ($cell in $Row.GetElementsByTagName("c")) {
    $idx = Get-ColumnIndex $cell.r
    if ($idx -lt 0) { $idx = $fallbackIndex }
    $map[$idx] = Get-CellValue $cell $Strings
    $fallbackIndex++
  }
  return $map
}

function Convert-ExcelTime($Value) {
  $text = Clean-Text $Value
  if ([string]::IsNullOrWhiteSpace($text)) { return "" }
  $number = 0.0
  if ([double]::TryParse($text, [ref]$number) -and $number -gt 20000 -and $number -lt 80000) {
    return ([DateTime]::FromOADate($number)).ToString("yyyy-MM-dd HH:mm:ss")
  }
  $date = [DateTime]::MinValue
  if ([DateTime]::TryParse($text, [ref]$date)) {
    return $date.ToString("yyyy-MM-dd HH:mm:ss")
  }
  return $text
}

function Matches-DateRange($TimeText, $StartText, $EndText) {
  if ([string]::IsNullOrWhiteSpace($StartText) -and [string]::IsNullOrWhiteSpace($EndText)) { return $true }
  $time = [DateTime]::MinValue
  if (-not [DateTime]::TryParse($TimeText, [ref]$time)) { return $true }
  if (-not [string]::IsNullOrWhiteSpace($StartText)) {
    $start = [DateTime]::Parse($StartText)
    if ($time -lt $start) { return $false }
  }
  if (-not [string]::IsNullOrWhiteSpace($EndText)) {
    $end = [DateTime]::Parse($EndText)
    if ($time -ge $end) { return $false }
  }
  return $true
}

function Format-DateOnly($Value) {
  if ($null -eq $Value) { return "" }
  return ([DateTime]$Value).ToString("yyyy-MM-dd")
}

function Find-Column($Headers, $Aliases) {
  foreach ($alias in $Aliases) {
    $normalizedAlias = Normalize-Header $alias
    foreach ($key in $Headers.Keys) {
      $header = Normalize-Header $Headers[$key]
      if ($header -eq $normalizedAlias -or $header.Contains($normalizedAlias)) { return [int]$key }
    }
  }
  return $null
}

function Get-FirstWorksheetEntry($Zip, $SheetName) {
  $workbookText = Read-ZipEntryText $Zip "xl/workbook.xml"
  $relsText = Read-ZipEntryText $Zip "xl/_rels/workbook.xml.rels"
  if ([string]::IsNullOrWhiteSpace($workbookText) -or [string]::IsNullOrWhiteSpace($relsText)) {
    return "xl/worksheets/sheet1.xml"
  }
  [xml]$workbook = $workbookText
  [xml]$rels = $relsText
  $targetSheet = $null
  foreach ($sheet in $workbook.GetElementsByTagName("sheet")) {
    if ([string]::IsNullOrWhiteSpace($SheetName) -or $sheet.name -eq $SheetName) {
      $targetSheet = $sheet
      break
    }
  }
  if (-not $targetSheet) { throw "找不到工作表：$SheetName" }
  $rid = $targetSheet.GetAttribute("id", "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
  foreach ($rel in $rels.Relationships.Relationship) {
    if ($rel.Id -eq $rid) {
      return Normalize-ZipPath "xl/workbook.xml" $rel.Target
    }
  }
  return "xl/worksheets/sheet1.xml"
}

function Get-SharedStrings($Zip) {
  $strings = New-Object System.Collections.Generic.List[string]
  $text = Read-ZipEntryText $Zip "xl/sharedStrings.xml"
  if ([string]::IsNullOrWhiteSpace($text)) { return $strings }
  [xml]$xml = $text
  foreach ($si in $xml.GetElementsByTagName("si")) {
    $strings.Add((Clean-Text $si.InnerText))
  }
  return $strings
}

function Get-EmbeddedImages($Zip, $SheetEntry, $AssetDir) {
  $result = @{}
  $sheetText = Read-ZipEntryText $Zip $SheetEntry
  if ([string]::IsNullOrWhiteSpace($sheetText)) { return $result }
  [xml]$sheetXml = $sheetText
  $drawingNodes = @($sheetXml.GetElementsByTagName("drawing"))
  if ($drawingNodes.Count -eq 0) { return $result }
  $sheetRelsEntry = Get-RelsEntryName $SheetEntry
  $sheetRelsText = Read-ZipEntryText $Zip $sheetRelsEntry
  if ([string]::IsNullOrWhiteSpace($sheetRelsText)) { return $result }
  [xml]$sheetRels = $sheetRelsText
  foreach ($drawingNode in $drawingNodes) {
    $drawingRid = $drawingNode.GetAttribute("id", "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
    $drawingTarget = ""
    foreach ($rel in $sheetRels.Relationships.Relationship) {
      if ($rel.Id -eq $drawingRid) { $drawingTarget = $rel.Target; break }
    }
    if ([string]::IsNullOrWhiteSpace($drawingTarget)) { continue }
    $drawingEntry = Normalize-ZipPath $SheetEntry $drawingTarget
    $drawingText = Read-ZipEntryText $Zip $drawingEntry
    if ([string]::IsNullOrWhiteSpace($drawingText)) { continue }
    [xml]$drawingXml = $drawingText
    $drawingRelsText = Read-ZipEntryText $Zip (Get-RelsEntryName $drawingEntry)
    if ([string]::IsNullOrWhiteSpace($drawingRelsText)) { continue }
    [xml]$drawingRels = $drawingRelsText
    $relTargets = @{}
    foreach ($rel in $drawingRels.Relationships.Relationship) {
      $relTargets[$rel.Id] = Normalize-ZipPath $drawingEntry $rel.Target
    }
    foreach ($anchor in $drawingXml.DocumentElement.ChildNodes) {
      $from = $null
      foreach ($node in $anchor.ChildNodes) {
        if ($node.LocalName -eq "from") { $from = $node; break }
      }
      if (-not $from) { continue }
      $rowZero = -1
      $colZero = -1
      foreach ($node in $from.ChildNodes) {
        if ($node.LocalName -eq "row") { $rowZero = [int]$node.InnerText }
        if ($node.LocalName -eq "col") { $colZero = [int]$node.InnerText }
      }
      if ($rowZero -lt 0 -or $colZero -lt 0) { continue }
      $embedId = ""
      foreach ($node in $anchor.GetElementsByTagName("*")) {
        if ($node.LocalName -eq "blip") {
          $embedId = $node.GetAttribute("embed", "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
          break
        }
      }
      if ([string]::IsNullOrWhiteSpace($embedId) -or -not $relTargets.ContainsKey($embedId)) { continue }
      $mediaEntry = $relTargets[$embedId]
      $fileName = "{0}_{1}_{2}" -f ($rowZero + 1), ($colZero + 1), ([System.IO.Path]::GetFileName($mediaEntry))
      $destination = Join-Path $AssetDir $fileName
      if (Save-ZipEntry $Zip $mediaEntry $destination) {
        $result["$rowZero`:$colZero"] = (Resolve-Path -LiteralPath $destination).Path
      }
    }
  }
  return $result
}

if (-not (Test-Path -LiteralPath $Xlsx)) { throw "Excel 文件不存在：$Xlsx" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
if ([string]::IsNullOrWhiteSpace($AssetDir)) {
  $runDir = Split-Path -Parent $OutDir
  $AssetDir = Join-Path $runDir "avatar-reference\embedded"
}
New-Item -ItemType Directory -Force -Path $AssetDir | Out-Null

$zip = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $Xlsx).Path)
try {
  $strings = Get-SharedStrings $zip
  $sheetEntry = Get-FirstWorksheetEntry $zip $SheetName
  $sheetText = Read-ZipEntryText $zip $sheetEntry
  if ([string]::IsNullOrWhiteSpace($sheetText)) { throw "无法读取工作表：$sheetEntry" }
  [xml]$sheet = $sheetText
  $rows = @($sheet.GetElementsByTagName("row"))
  $rowValues = @()
  foreach ($row in $rows) {
    $rowNumber = if ($row.r) { [int]$row.r } else { $rowValues.Count + 1 }
    $rowValues += [pscustomobject]@{ rowNumber = $rowNumber; values = (Get-RowValues $row $strings) }
  }

  $headerRow = $null
  $bestScore = -1
  foreach ($row in ($rowValues | Select-Object -First 30)) {
    $headers = @($row.values.Values | ForEach-Object { Normalize-Header $_ })
    $joined = $headers -join "|"
    $score = 0
    if ($joined -match "时间|date|datetime") { $score++ }
    if ($joined -match "内容|消息内容|message|text") { $score++ }
    if ($joined -match "发送者|昵称|发送人|群昵称|身份|sender|name") { $score++ }
    if ($joined -match "消息类型|类型|type") { $score++ }
    if ($score -gt $bestScore) {
      $bestScore = $score
      $headerRow = $row
    }
  }
  if (-not $headerRow -or $bestScore -lt 2) { throw "无法自动识别表头行，请确认 Excel 包含时间、发送者和内容字段。" }

  $headers = $headerRow.values
  $columns = [ordered]@{
    sequence = Find-Column $headers @("序号", "编号", "no", "id")
    time = Find-Column $headers @("时间", "发送时间", "消息时间", "date", "datetime")
    senderName = Find-Column $headers @("发送者昵称", "发送者", "发送人", "昵称", "群昵称", "user", "username", "name")
    senderId = Find-Column $headers @("发送者微信ID", "微信ID", "wxid", "userid")
    senderRemark = Find-Column $headers @("发送者备注", "备注", "remark")
    senderRole = Find-Column $headers @("发送者身份", "身份", "角色", "role")
    messageType = Find-Column $headers @("消息类型", "类型", "type")
    content = Find-Column $headers @("内容", "消息内容", "文本", "正文", "message", "text")
    avatar = Find-Column $headers @("头像", "头像路径", "头像url", "头像URL", "头像链接", "图片", "图片路径", "avatar", "avatarpath", "avatarurl", "image", "imageurl")
  }
  if ($null -eq $columns.senderName -and $null -ne $columns.senderRole) { $columns.senderName = $columns.senderRole }
  if ($null -eq $columns.time -or $null -eq $columns.content -or $null -eq $columns.senderName) {
    throw "字段不足：至少需要时间、内容和发送者字段。当前映射：$($columns | ConvertTo-Json -Compress)"
  }

  $embeddedImages = Get-EmbeddedImages $zip $sheetEntry $AssetDir
  $messages = New-Object System.Collections.Generic.List[object]
  $members = @{}
  $xlsxDir = Split-Path -Parent (Resolve-Path -LiteralPath $Xlsx).Path
  $sourceRows = @($rowValues | Where-Object { $_.rowNumber -gt $headerRow.rowNumber })
  $sourceStartTime = $null
  $sourceEndTime = $null
  $sourceDatedRows = 0

  foreach ($row in $sourceRows) {
    $v = $row.values
    $timeRaw = if ($null -ne $columns.time -and $v.ContainsKey($columns.time)) { $v[$columns.time] } else { "" }
    $time = Convert-ExcelTime $timeRaw
    $sourceTime = [DateTime]::MinValue
    if ([DateTime]::TryParse($time, [ref]$sourceTime)) {
      $sourceDatedRows++
      if ($null -eq $sourceStartTime -or $sourceTime -lt $sourceStartTime) { $sourceStartTime = $sourceTime }
      if ($null -eq $sourceEndTime -or $sourceTime -gt $sourceEndTime) { $sourceEndTime = $sourceTime }
    }
    if (-not (Matches-DateRange $time $StartDate $EndDate)) { continue }
    $senderName = if ($v.ContainsKey($columns.senderName)) { Clean-Text $v[$columns.senderName] } else { "" }
    $content = if ($v.ContainsKey($columns.content)) { Clean-Text $v[$columns.content] } else { "" }
    if ([string]::IsNullOrWhiteSpace($senderName) -and [string]::IsNullOrWhiteSpace($content)) { continue }

    $avatarText = ""
    if ($null -ne $columns.avatar -and $v.ContainsKey($columns.avatar)) { $avatarText = Clean-Text $v[$columns.avatar] }
    $avatarPath = ""
    $avatarUrl = ""
    $avatarSource = ""
    if (-not [string]::IsNullOrWhiteSpace($avatarText)) {
      if ($avatarText -match "^https?://") {
        $avatarUrl = $avatarText
        $avatarSource = "url"
      } else {
        $candidate = if ([System.IO.Path]::IsPathRooted($avatarText)) { $avatarText } else { Join-Path $xlsxDir $avatarText }
        if (Test-Path -LiteralPath $candidate) {
          $avatarPath = (Resolve-Path -LiteralPath $candidate).Path
          $avatarSource = "path"
        } else {
          $avatarSource = "text"
        }
      }
    }
    if ([string]::IsNullOrWhiteSpace($avatarPath) -and [string]::IsNullOrWhiteSpace($avatarUrl)) {
      $rowZero = $row.rowNumber - 1
      $candidate = $null
      if ($null -ne $columns.avatar) { $candidate = $embeddedImages["$rowZero`:$($columns.avatar)"] }
      if (-not $candidate) {
        foreach ($key in $embeddedImages.Keys) {
          if ($key.StartsWith("$rowZero`:")) { $candidate = $embeddedImages[$key]; break }
        }
      }
      if ($candidate) {
        $avatarPath = $candidate
        $avatarSource = "embedded"
      }
    }

    $senderId = if ($null -ne $columns.senderId -and $v.ContainsKey($columns.senderId)) { Clean-Text $v[$columns.senderId] } else { "" }
    $key = if (-not [string]::IsNullOrWhiteSpace($senderId)) { $senderId } else { $senderName }
    if (-not $members.ContainsKey($key)) {
      $members[$key] = [ordered]@{
        id = $senderId
        name = $senderName
        remark = if ($null -ne $columns.senderRemark -and $v.ContainsKey($columns.senderRemark)) { Clean-Text $v[$columns.senderRemark] } else { "" }
        role = if ($null -ne $columns.senderRole -and $v.ContainsKey($columns.senderRole)) { Clean-Text $v[$columns.senderRole] } else { "" }
        messageCount = 0
        avatarPath = ""
        avatarUrl = ""
        avatarSource = ""
      }
    }
    $members[$key].messageCount++
    if ([string]::IsNullOrWhiteSpace($members[$key].avatarPath) -and -not [string]::IsNullOrWhiteSpace($avatarPath)) {
      $members[$key].avatarPath = $avatarPath
      $members[$key].avatarSource = $avatarSource
    }
    if ([string]::IsNullOrWhiteSpace($members[$key].avatarUrl) -and -not [string]::IsNullOrWhiteSpace($avatarUrl)) {
      $members[$key].avatarUrl = $avatarUrl
      $members[$key].avatarSource = $avatarSource
    }

    $messages.Add([ordered]@{
      row = $row.rowNumber
      sequence = if ($null -ne $columns.sequence -and $v.ContainsKey($columns.sequence)) { Clean-Text $v[$columns.sequence] } else { "" }
      time = $time
      timeRaw = Clean-Text $timeRaw
      senderName = $senderName
      senderId = $senderId
      senderRemark = if ($null -ne $columns.senderRemark -and $v.ContainsKey($columns.senderRemark)) { Clean-Text $v[$columns.senderRemark] } else { "" }
      senderRole = if ($null -ne $columns.senderRole -and $v.ContainsKey($columns.senderRole)) { Clean-Text $v[$columns.senderRole] } else { "" }
      messageType = if ($null -ne $columns.messageType -and $v.ContainsKey($columns.messageType)) { Clean-Text $v[$columns.messageType] } else { "" }
      content = $content
      avatarText = $avatarText
      avatarPath = $avatarPath
      avatarUrl = $avatarUrl
      avatarSource = $avatarSource
    })
  }

  $memberList = @($members.Values | Sort-Object messageCount -Descending)
  $summary = [ordered]@{
    ok = $true
    groupName = $GroupName
    xlsx = (Resolve-Path -LiteralPath $Xlsx).Path
    sheetEntry = $sheetEntry
    headerRow = $headerRow.rowNumber
    columns = $columns
    totalRows = $rowValues.Count
    sourceTotalRows = $sourceRows.Count
    sourceDatedRows = $sourceDatedRows
    sourceStartTime = if ($null -ne $sourceStartTime) { $sourceStartTime.ToString("yyyy-MM-dd HH:mm:ss") } else { "" }
    sourceEndTime = if ($null -ne $sourceEndTime) { $sourceEndTime.ToString("yyyy-MM-dd HH:mm:ss") } else { "" }
    sourceStartDate = (Format-DateOnly $sourceStartTime)
    sourceEndDate = (Format-DateOnly $sourceEndTime)
    messageCount = $messages.Count
    memberCount = $memberList.Count
    startDate = $StartDate
    endDate = $EndDate
    selectedStartDate = $StartDate
    selectedEndDate = $EndDate
    embeddedImageCount = $embeddedImages.Count
  }

  [System.IO.File]::WriteAllText((Join-Path $OutDir "messages.json"), (($messages | ConvertTo-Json -Depth 8) + "`n"), $utf8NoBom)
  [System.IO.File]::WriteAllText((Join-Path $OutDir "members.json"), (($memberList | ConvertTo-Json -Depth 8) + "`n"), $utf8NoBom)
  [System.IO.File]::WriteAllText((Join-Path $OutDir "source-summary.json"), (($summary | ConvertTo-Json -Depth 8) + "`n"), $utf8NoBom)
  $summary | ConvertTo-Json -Depth 8
} finally {
  $zip.Dispose()
}
