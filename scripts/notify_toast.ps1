# Windows desktop toast for the bot's local alerts (D31). Fixed script: the text comes from the
# table below, never from the command line. Called as:  notify_toast.ps1 <kind> <n>
#   kind  ^[a-z_]{1,24}$   (alert kind; unknown kinds get a generic text)
#   n     ^\d{0,7}$        (seconds; shown as minutes for the duration alerts)
# Keep this file ASCII: Windows PowerShell 5.1 reads a BOM-less file in the ANSI code page.
param(
    [string]$Kind = "",
    [string]$N = ""
)
$ErrorActionPreference = "Stop"
if ($Kind -notmatch '^[a-z_]{1,24}$') { exit 2 }
if ($N -notmatch '^\d{0,7}$') { exit 2 }

$table = @{
    halt           = @("Yulgang bot halted", "The bot stopped and needs a look.")
    driver_failure = @("Yulgang bot: emulator failure", "The emulator or adb stopped answering.")
    stopped        = @("Yulgang bot stopped", "The bot was stopped.")
    disconnected   = @("Yulgang bot: disconnected", "Disconnected from the game server.")
    maintenance    = @("Yulgang bot: maintenance", "Server maintenance (-406). Waiting.")
    back_online    = @("Yulgang bot: back online", "The game is back online.")
    stalled        = @("Yulgang bot: no EXP", "EXP per minute has been 0 for a while.")
    no_progress    = @("Yulgang bot: no progress", "Not farming for a while.")
    no_signal      = @("Yulgang bot: no sign of progress", "No EXP, dungeon or boss for a while.")
    state_stuck    = @("Yulgang bot: stuck", "The same screen for a while.")
    purchase_cue   = @("Yulgang bot: purchase page", "A real-money purchase page was seen (not touched).")
}
$entry = $table[$Kind]
if ($null -eq $entry) { $entry = @("Yulgang bot", "Bot alert.") }
$title = $entry[0]
$body = $entry[1]
if (($N -ne "") -and ($Kind -in @("stalled", "no_progress", "no_signal", "state_stuck", "back_online"))) {
    $body = "$body ($([int]([int]$N / 60)) min)"
}

[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast><visual><binding template=""ToastGeneric""><text>$title</text><text>$body</text></binding></visual></toast>")
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
