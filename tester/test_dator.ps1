# Kör: pwsh tester/test_dator.ps1   Provar besluten i pecron-dator.ps1 utan att visa fönster eller stänga av något.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../pecron-dator.ps1') -Adress 'http://prov'
$script:svar = @(); $script:logg = @(); $script:tryck = $true; $script:vila = $true
function Hamta-Lage([string]$Prov = '') {
    if ($Prov) { $script:logg += "kvitto $Prov"; return }
    $s = $script:svar[0]; $script:svar = @($script:svar | Select-Object -Skip 1); $s
}
function Visa-Ruta([string]$Text, [int]$Sekunder, [string]$Knapp) { $null = $Text -f 5; $script:logg += "ruta $Sekunder"; $script:tryck }
function Har-Vilolage { $script:vila }
function Stang-Datorn([bool]$Vilolage) { $script:logg += $(if ($Vilolage) { 'vila' } else { 'av' }) }
function Lage($stang, $avbrott = 7, $prov = 0) { [pscustomobject]@{ stang = $stang; avbrott = $avbrott; pct = 30; prov = $prov } }
function Kolla($namn, $svar, $vantat) {
    $script:svar = @($svar); $script:logg = @()
    while ($script:svar.Count) { Ett-Varv }
    if (($script:logg -join ', ') -ne $vantat) { throw "${namn}: fick '$($script:logg -join ', ')', väntade '$vantat'" }
    "ok  $namn"
}
Kolla 'normalt' @((Lage $false), $null) ''
Kolla 'prov visas en gång' @((Lage $false 0 99), (Lage $false 0 99)) 'kvitto 99, ruta 30'
Kolla 'viloläge' @((Lage $true), (Lage $true)) 'ruta 120, vila'
Kolla 'vakten svarar inte efter nedräkningen' @((Lage $true), $null) 'ruta 120, vila'
Kolla 'strömmen kom tillbaka' @((Lage $true), (Lage $false)) 'ruta 120'
$script:vila = $false
Kolla 'viloläge saknas' @((Lage $true), (Lage $true)) 'ruta 120, av'
$script:vila = $true; $script:VilolageFungerar = $false
Kolla 'viloläge misslyckades' @((Lage $true), (Lage $true)) 'ruta 120, av'
$script:VilolageFungerar = $true; $script:tryck = $false
Kolla 'avbryt gäller hela avbrottet' @((Lage $true), (Lage $true), (Lage $true)) 'ruta 120'
$script:tryck = $true
Kolla 'nästa avbrott frågar igen' @((Lage $true 8), (Lage $true 8)) 'ruta 120, vila'
