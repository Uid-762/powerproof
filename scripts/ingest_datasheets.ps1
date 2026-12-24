$ErrorActionPreference = "Stop"
$parts = @("TPS54331", "TPS563201", "TPS61088")
foreach ($part in $parts) {
    Write-Host "== fetching $part =="
    powerproof kb fetch $part
}
Write-Host "== indexed documents =="
powerproof kb list

