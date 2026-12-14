# Stops a hidden Word that si_word_embed.ps1 started but could not close (the
# script had to be stopped after a time-out). Called by
# compound_registry/si_office.py; not meant to be run by hand.
#
# A WINWORD process is stopped only when ALL of this holds:
#   * it was not running before the embedding call (-Before: the ids that were);
#   * Windows started it for automation (its command line has "-Embedding" or
#     "/Automation"), which a Word the user opened never has.
# So a Word the user works in is never touched.
param([string]$Before = '')

$known = @($Before -split ',' | Where-Object { $_ -match '^\d+$' } | ForEach-Object { [int]$_ })
try {
    Get-CimInstance Win32_Process -Filter "Name='WINWORD.EXE'" -ErrorAction Stop |
        Where-Object { $known -notcontains [int]$_.ProcessId -and $_.CommandLine -match '(?i)[-/](Embedding|Automation)' } |
        ForEach-Object {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
            [Console]::Out.WriteLine("stopped:$($_.ProcessId)")
        }
}
catch { }
exit 0
