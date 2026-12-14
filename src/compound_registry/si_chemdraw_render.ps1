# Turns ChemDraw files (.cdxml) into EPS files with the ChemDraw desktop program
# installed on this PC, for the LaTeX supporting information (si_office.py makes
# PDFs of them). Called by compound_registry/si_office.py; not meant to be run
# by hand.
#
# Input  (stdin): one line, base64 of UTF-8 JSON
#                 {"items":[{"cdxml":"<path>","eps":"<path>"}, ...]}
# Output (stdout), ASCII lines only:
#   before:<ids>  the ChemDraw processes that were already running, written
#                 before ChemDraw is started (see chemdraw_cleanup.ps1);
#   result:<b64>  base64 of UTF-8 JSON, either
#                 {"ok":true,"results":[{"cdxml":...,"ok":true|false,"message":...}, ...]} or
#                 {"ok":false,"stage":"input|start","message":...}.
#
# ONE hidden ChemDraw (a new process; a ChemDraw window the user has open is
# another process and is not touched) handles every file, then quits. The files
# are only opened and exported; they are never saved.
param([string]$ProgId = 'ChemDraw_x64.Application')

$ErrorActionPreference = 'Stop'

function Send-Line([string]$text) {
    [Console]::Out.WriteLine($text)
    [Console]::Out.Flush()
}

function Send-Result($value) {
    $json = $value | ConvertTo-Json -Compress -Depth 6
    Send-Line ('result:' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)))
}

function Get-ChemDrawIds {
    @(Get-Process -ErrorAction SilentlyContinue |
        Where-Object { $_.ProcessName -eq 'ChemDraw' } |
        ForEach-Object { $_.Id })
}

$app = $null
$stage = 'input'
try {
    $line = [Console]::In.ReadLine()
    if ([string]::IsNullOrWhiteSpace($line)) { throw 'No files were given.' }
    $job = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line.Trim())) | ConvertFrom-Json
    $items = @($job.items)

    $stage = 'start'
    Send-Line ('before:' + ((Get-ChemDrawIds) -join ','))
    $app = New-Object -ComObject $ProgId
    try { $app.Visible = $false } catch { }

    $results = @()
    foreach ($item in $items) {
        $entry = @{ cdxml = [string]$item.cdxml; ok = $false; message = '' }
        $doc = $null
        try {
            if (Test-Path -LiteralPath $item.eps) { Remove-Item -LiteralPath $item.eps -Force }
            $doc = $app.Documents.Open([string]$item.cdxml)
            $doc.SaveAs([string]$item.eps)
            if (Test-Path -LiteralPath $item.eps) {
                $entry.ok = $true
            }
            else {
                $entry.message = 'ChemDraw wrote no EPS file.'
            }
        }
        catch {
            $entry.message = [string]$_.Exception.Message
        }
        finally {
            if ($null -ne $doc) {
                try { $doc.Close() } catch { }
                try { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($doc) } catch { }
            }
        }
        $results += $entry
    }
    Send-Result @{ ok = $true; results = $results }
}
catch {
    Send-Result @{ ok = $false; stage = $stage; message = [string]$_.Exception.Message }
}
finally {
    if ($null -ne $app) {
        try { $app.Quit() } catch { }
        try { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app) } catch { }
    }
}
exit 0
