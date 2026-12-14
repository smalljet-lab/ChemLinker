# Puts ChemDraw drawings into a Word document with the Word desktop program
# installed on this PC: every paragraph whose whole text is a placeholder
# becomes an embedded ChemDraw object made from a .cdxml file (double-click in
# Word opens it in ChemDraw). Called by compound_registry/si_office.py; not
# meant to be run by hand.
#
# Input  (stdin): one line, base64 of UTF-8 JSON
#   {"docx":"<path>","out":"<path>","maxWidthPoints":<n or 0>,
#    "items":[{"text":"<placeholder>","cdxml":"<path>","fallback":"<text>"}, ...]}
#   "docx" is opened, "out" is where the result is saved (a new file or the
#   one the caller chose); "fallback" is the paragraph text when a drawing
#   cannot be embedded.
# Output (stdout), ASCII lines only:
#   before:<ids>  the WINWORD processes that were already running, written
#                 before Word is started (see si_word_cleanup.ps1);
#   result:<b64>  base64 of UTF-8 JSON, either
#                 {"ok":true,"embedded":n,"failed":[{"text":...,"message":...}],
#                  "missing":[<placeholders not found>],"quit":true|false}  or
#                 {"ok":false,"stage":"input|start|open|embed|save","message":...}.
#
# Word is started as a NEW hidden process: a Word window or document the user
# has open belongs to another process and is never touched. When Windows hands
# this script a Word that was already running (no new WINWORD process appears)
# only our own document is closed and Word is NOT quit.
param([string]$ProgId = 'Word.Application')

$ErrorActionPreference = 'Stop'

function Send-Line([string]$text) {
    [Console]::Out.WriteLine($text)
    [Console]::Out.Flush()
}

function Send-Result($value) {
    $json = $value | ConvertTo-Json -Compress -Depth 6
    Send-Line ('result:' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)))
}

function Get-WordIds {
    @(Get-Process -ErrorAction SilentlyContinue |
        Where-Object { $_.ProcessName -eq 'WINWORD' } |
        ForEach-Object { $_.Id })
}

$word = $null
$doc = $null
$ownProcess = $false
$stage = 'input'
try {
    $line = [Console]::In.ReadLine()
    if ([string]::IsNullOrWhiteSpace($line)) { throw 'No document was given.' }
    $job = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line.Trim())) | ConvertFrom-Json
    $wanted = @{}
    foreach ($item in @($job.items)) { $wanted[[string]$item.text] = $item }

    $stage = 'start'
    $before = @(Get-WordIds)
    Send-Line ('before:' + ($before -join ','))
    $word = New-Object -ComObject $ProgId
    $after = @(Get-WordIds)
    $ownProcess = (@($after | Where-Object { $before -notcontains $_ }).Count -gt 0)
    try { $word.Visible = $false } catch { }
    try { $word.DisplayAlerts = 0 } catch { }

    $stage = 'open'
    $missing = New-Object System.Collections.ArrayList
    $failed = New-Object System.Collections.ArrayList
    $embedded = 0
    $absent = [Type]::Missing
    $doc = $word.Documents.Open([string]$job.docx, $false, $false, $false)

    $maxWidth = [double]$job.maxWidthPoints
    if ($maxWidth -le 0) {
        $setup = $doc.PageSetup
        $maxWidth = [double]($setup.PageWidth - $setup.LeftMargin - $setup.RightMargin)
    }

    $stage = 'embed'
    $found = @{}
    $count = [int]$doc.Paragraphs.Count
    for ($i = 1; $i -le $count; $i++) {
        $paragraph = $doc.Paragraphs.Item($i)
        $text = [string]$paragraph.Range.Text
        $text = $text.Trim([char]13, [char]7, [char]10, ' ')
        if (-not $wanted.ContainsKey($text)) { continue }
        $item = $wanted[$text]
        $found[$text] = $true
        $range = $paragraph.Range
        [void]$range.MoveEnd(1, -1)     # keep the paragraph mark
        $range.Text = ''
        try {
            $shape = $doc.InlineShapes.AddOLEObject('', [string]$item.cdxml, $false, $false,
                                                    $absent, $absent, $absent, $range)
            if ($shape.Width -gt $maxWidth) {
                # Scale both sides by hand: with LockAspectRatio set, Word
                # still keeps the height of an inline OLE object when only
                # its width changes, which squeezes the drawing sideways.
                $ratio = $maxWidth / [double]$shape.Width
                $height = [double]$shape.Height * $ratio
                $shape.LockAspectRatio = 0
                $shape.Width = [single]$maxWidth
                $shape.Height = [single]$height
                $shape.LockAspectRatio = -1
            }
            $embedded++
        }
        catch {
            [void]$failed.Add(@{ text = $text; message = [string]$_.Exception.Message })
            $range.Text = [string]$item.fallback
        }
    }
    foreach ($key in $wanted.Keys) {
        if (-not $found.ContainsKey($key)) { [void]$missing.Add($key) }
    }

    $stage = 'save'
    # 16 = wdFormatDocumentDefault (.docx)
    $doc.SaveAs2([string]$job.out, 16)
    $doc.Close(0)
    $doc = $null
    Send-Result @{ ok = $true; embedded = $embedded; failed = @($failed); missing = @($missing);
                   quit = $ownProcess }
}
catch {
    Send-Result @{ ok = $false; stage = $stage; message = [string]$_.Exception.Message }
}
finally {
    if ($null -ne $doc) {
        try { $doc.Close(0) } catch { }
        try { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($doc) } catch { }
    }
    if ($null -ne $word) {
        if ($ownProcess) {
            try { $word.Quit() } catch { }
        }
        try { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word) } catch { }
    }
}
exit 0
