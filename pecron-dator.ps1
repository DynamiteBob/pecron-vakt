<#
Stänger av en Windows-dator när Pecron-vakten säger till. Körs som vanlig användare.

Installera:    powershell -ExecutionPolicy Bypass -File pecron-dator.ps1 -Adress http://<NAS:ens adress>:8095
Avinstallera:  powershell -ExecutionPolicy Bypass -File pecron-dator.ps1 -Avinstallera

Skriptet frågar vakten två gånger i minuten. Vid signal visas en nedräkning som går att avbryta. Sedan går datorn
i viloläge, eller stängs av om viloläge saknas. Ingen port öppnas på datorn.
#>
param([string]$Adress, [switch]$Lyssna, [switch]$Avinstallera)

$Uppgift = 'Pecron-vakt'
$Mapp = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'PecronVakt'
$Nedrakning = 120      # sekunder

function Hamta-Lage([string]$Prov = '') {
    $u = "$Adress/api/dator?namn=$([uri]::EscapeDataString([Environment]::MachineName))"
    if ($Prov) { $u += "&prov=$Prov" }
    try { Invoke-RestMethod -Uri $u -TimeoutSec 10 -UseBasicParsing } catch { $null }
}

function Har-Vilolage {
    try {
        if (-not ('PecronVakt.Kraft' -as [type])) {
            Add-Type -Namespace PecronVakt -Name Kraft -MemberDefinition '[DllImport("powrprof.dll")] [return: MarshalAs(UnmanagedType.U1)] public static extern bool IsPwrHibernateAllowed();'
        }
        [PecronVakt.Kraft]::IsPwrHibernateAllowed()
    } catch { $false }
}

# Visar ett fönster överst på skärmen. Ger $true när tiden har gått ut och $false om användaren trycker på knappen.
function Visa-Ruta([string]$Text, [int]$Sekunder, [string]$Knapp) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $f = New-Object System.Windows.Forms.Form -Property @{
        Text = 'Pecron-vakt'; TopMost = $true; StartPosition = 'CenterScreen'; FormBorderStyle = 'FixedDialog'
        MaximizeBox = $false; MinimizeBox = $false; ClientSize = New-Object System.Drawing.Size(460, 190)
        Font = New-Object System.Drawing.Font('Segoe UI', 11) }
    $t = New-Object System.Windows.Forms.Label -Property @{ Left = 20; Top = 18; Width = 420; Height = 110 }
    $k = New-Object System.Windows.Forms.Button -Property @{ Text = $Knapp; Left = 320; Top = 138; Width = 120; Height = 36 }
    $k.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
    $f.CancelButton = $k
    $f.Controls.AddRange(@($t, $k))
    $slut = (Get-Date).AddSeconds($Sekunder)
    $visa = { $t.Text = $Text -f [math]::Max(0, [math]::Ceiling(($slut - (Get-Date)).TotalSeconds)) }
    $klocka = New-Object System.Windows.Forms.Timer -Property @{ Interval = 500 }
    $klocka.Add_Tick({ & $visa; if ((Get-Date) -ge $slut) { $f.DialogResult = [System.Windows.Forms.DialogResult]::OK } })
    & $visa
    $klocka.Start()
    try { $f.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK } finally { $klocka.Dispose(); $f.Dispose() }
}

function Stang-Datorn([bool]$Vilolage) {
    if (-not $Vilolage) { & "$env:SystemRoot\System32\shutdown.exe" /s /f /t 0; return }
    $fore = Get-Date
    & "$env:SystemRoot\System32\shutdown.exe" /h
    $kod = $LASTEXITCODE
    Start-Sleep -Seconds 60
    # Har klockan inte hoppat framåt somnade datorn aldrig. Då blir det avstängning nästa gång, efter en ny nedräkning.
    if ($kod -ne 0 -or ((Get-Date) - $fore).TotalSeconds -lt 75) { $script:VilolageFungerar = $false }
}

$script:VilolageFungerar = $true
$script:Avbrutet = $null       # strömavbrottet där användaren har tryckt på Avbryt
$script:SenastProv = $null

function Ett-Varv {
    $l = Hamta-Lage
    if (-not $l) { return }
    if ($l.prov -and $l.prov -ne $script:SenastProv) {
        $script:SenastProv = $l.prov
        $null = Hamta-Lage $l.prov
        $null = Visa-Ruta "Prov från Pecron-vakten. Signalen kom fram, och datorn stängs inte av.`n`nRutan stängs om {0} sekunder." 30 'Stäng'
    }
    if (-not $l.stang -or $l.avbrott -eq $script:Avbrutet) { return }
    $vila = $script:VilolageFungerar -and (Har-Vilolage)
    $text = if ($vila) { "Strömavbrott. Batteriet är nere på $($l.pct) %.`n`nDatorn går i viloläge om {0} sekunder. Det du har öppet finns kvar." }
            else { "Strömavbrott. Batteriet är nere på $($l.pct) %.`n`nDatorn stängs av om {0} sekunder. Spara det du arbetar med, annars försvinner det." }
    if (-not (Visa-Ruta $text $Nedrakning 'Avbryt')) { $script:Avbrutet = $l.avbrott; return }
    $nu = Hamta-Lage
    if ($nu -and -not $nu.stang) { return }        # strömmen kom tillbaka under nedräkningen
    Stang-Datorn $vila
}

function Stoppa-Lyssnaren {
    Stop-ScheduledTask -TaskName $Uppgift -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
        Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -like '*PecronVakt\pecron-dator.ps1*-Lyssna*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Installera {
    $u = $null
    if (-not [uri]::TryCreate($Adress, [UriKind]::Absolute, [ref]$u) -or $u.Scheme -notin 'http', 'https') {
        throw 'Ange adressen till Pecron-vakten, till exempel -Adress http://192.168.1.10:8095'
    }
    $script:Adress = $u.GetLeftPart([UriPartial]::Authority)
    if (-not (Hamta-Lage)) { throw "Pecron-vakten svarar inte på $script:Adress. Kontrollera adressen och att vakten är uppdaterad." }

    Stoppa-Lyssnaren
    $null = New-Item -ItemType Directory -Force -Path $Mapp
    $fil = Join-Path $Mapp 'pecron-dator.ps1'
    if ($PSCommandPath -ne $fil) { Copy-Item -LiteralPath $PSCommandPath -Destination $fil -Force }

    # conhost --headless gör att inget fönster blinkar till. Uppgiften startar om lyssnaren om den har dött.
    $ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $a = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\conhost.exe" `
        -Argument "--headless `"$ps`" -NoProfile -ExecutionPolicy Bypass -File `"$fil`" -Lyssna -Adress $script:Adress"
    $n = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(-1) -RepetitionInterval (New-TimeSpan -Minutes 1)
    $i = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    $null = Register-ScheduledTask -TaskName $Uppgift -Action $a -Trigger $n -Settings $i -Force -ErrorAction Stop `
        -Description 'Frågar Pecron-vakten om datorn ska stängas av vid strömavbrott.'
    Start-ScheduledTask -TaskName $Uppgift -ErrorAction Stop

    Write-Host 'Klart. Tryck på "Prova utan att stänga av" i Pecron-vaktens inställningar, under Avstängning av dator.'
    if (Har-Vilolage) { Write-Host 'Viloläge fungerar på den här datorn, så det du har öppet finns kvar efter ett strömavbrott.' }
    else {
        Write-Warning 'Viloläge är inte påslaget. Datorn stängs då av i stället, och det som inte är sparat försvinner.'
        Write-Host 'Slå på det med: powercfg /hibernate on   (i PowerShell som administratör)'
    }
}

if ($MyInvocation.InvocationName -eq '.') { return }      # inläst av testerna
if ($Avinstallera) {
    Stoppa-Lyssnaren
    Unregister-ScheduledTask -TaskName $Uppgift -Confirm:$false -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $Mapp) { Remove-Item -LiteralPath $Mapp -Recurse -Force }
    Write-Host 'Pecron-vakt är borttagen från den här datorn.'
} elseif ($Lyssna) {
    $ny = $false
    $las = New-Object System.Threading.Mutex($true, 'Local\PecronVaktDator', [ref]$ny)
    if (-not $ny) { return }
    while ($true) {
        try { Ett-Varv } catch { "$(Get-Date -Format s) $_" | Set-Content -LiteralPath (Join-Path $Mapp 'fel.txt') -Encoding UTF8 }
        Start-Sleep -Seconds 30
    }
} else { Installera }
