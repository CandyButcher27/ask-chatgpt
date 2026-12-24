[CmdletBinding(PositionalBinding = $false)]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Text,
    [switch]$On,
    [switch]$Off,
    [switch]$Status,
    [switch]$Chrome,
    [switch]$New,
    [string]$Project,
    [switch]$Where,
    [switch]$Unpin,
    [switch]$Gemini,
    [string[]]$File,
    [string[]]$Drive,
    [string]$Tool,
    [switch]$Read,
    [switch]$Think
)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $root ".venv\Scripts\python.exe"
$hook = Join-Path $root "stop_hook.py"
$bridge = Join-Path $root "gpt_bridge.py"

$targetFile = Join-Path $root $(if ($Gemini) { "target_gemini.txt" } else { "target.txt" })

if ($Chrome) { & (Join-Path $root "start-chrome-cdp.bat"); return }
if ($On) { & $py $hook --on; return }
if ($Off) { & $py $hook --off; return }
if ($Status) { & $py $hook --status; return }
if ($Unpin) { Remove-Item $targetFile -ErrorAction SilentlyContinue; "unpinned"; return }
if ($Where) {
    if (Test-Path $targetFile) { Get-Content $targetFile } else { "no pinned chat (uses whatever the tab is on)" }
    return
}

$nav = @()
if ($Gemini) { $nav += "--gemini" }
foreach ($f in $File) { $nav += @("--file", $f) }
foreach ($d in $Drive) { $nav += @("--drive", $d) }
if ($Tool) { $nav += @("--tool", $Tool) }
if ($New) { $nav += "--new" }
if ($Think -and $Text) { $nav += "--think" }
if ($Project) { $nav += @("--target", $Project) }

if ($Read) { & $py $bridge @nav --read }
elseif ($Text) { & $py $bridge @nav ($Text -join " ") }
else { & $py $hook --relay @nav }
