#Requires -RunAsAdministrator
<#
.SYNOPSIS
  Bridge host Wi-Fi (192.168.50.x) to camera subnet (192.168.51.x) for Frigate RTSP.

.DESCRIPTION
  Cameras in config/config.yaml use:
    - 192.168.51.237 (NVR, cameras 3-12)
    - 192.168.51.250 (camera 13)

  Assigns 192.168.50.54/16 on Wi-Fi so both 50.x and 51.x are on-link.
#>

$ErrorActionPreference = 'Stop'
$InterfaceAlias = 'Wi-Fi'
$TargetIP = '192.168.50.54'
$PrefixLength = 16
$Gateway = '192.168.50.1'
$CameraIPs = @('192.168.51.237', '192.168.51.250')

Write-Host "`n=== STEP 1: Host vs Camera Subnet ===" -ForegroundColor Cyan

$existing = Get-NetIPAddress -InterfaceAlias $InterfaceAlias -AddressFamily IPv4 -ErrorAction SilentlyContinue
if (-not $existing) {
    Write-Warning "No IPv4 on '$InterfaceAlias'. Check interface name with: Get-NetAdapter"
    exit 1
}

Write-Host "Current Wi-Fi addresses:"
$existing | Format-Table IPAddress, PrefixLength, AddressState -AutoSize

$onCameraSubnet = $existing | Where-Object {
    $octets = $_.IPAddress.Split('.')
    $octets[0] -eq '192' -and $octets[1] -eq '168' -and $octets[2] -eq '51'
}
if ($onCameraSubnet) {
    Write-Host "Host already has a 192.168.51.x address — camera subnet may already be reachable." -ForegroundColor Green
} else {
    Write-Host "Host is NOT on 192.168.51.x; cameras are on 192.168.51.x — bridging required." -ForegroundColor Yellow
}

Write-Host "`nConfigured camera endpoints (from config/config.yaml):"
$CameraIPs | ForEach-Object { Write-Host "  - $_" }

Write-Host "`n=== STEP 2: Apply /16 static IP on Wi-Fi ===" -ForegroundColor Cyan

$hasTarget = $existing | Where-Object { $_.IPAddress -eq $TargetIP -and $_.PrefixLength -eq $PrefixLength }
if ($hasTarget) {
    Write-Host "Target $TargetIP/$PrefixLength already configured — skipping New-NetIPAddress." -ForegroundColor Green
} else {
  # Remove other 192.168.50.x /24 assignments that block cross-subnet routing
    $toRemove = $existing | Where-Object {
        $_.IPAddress -like '192.168.50.*' -and $_.PrefixLength -eq 24
    }
    foreach ($addr in $toRemove) {
        Write-Host "Removing $($addr.IPAddress)/$($addr.PrefixLength) ..."
        Remove-NetIPAddress -InterfaceAlias $InterfaceAlias -IPAddress $addr.IPAddress -PrefixLength $addr.PrefixLength -Confirm:$false
    }

    $targetExistsWrongMask = $existing | Where-Object { $_.IPAddress -eq $TargetIP -and $_.PrefixLength -ne $PrefixLength }
    if ($targetExistsWrongMask) {
        Write-Host "Updating $TargetIP prefix from /$($targetExistsWrongMask.PrefixLength) to /$PrefixLength ..."
        Set-NetIPAddress -InterfaceAlias $InterfaceAlias -IPAddress $TargetIP -PrefixLength $PrefixLength
    } else {
        Write-Host "Adding $TargetIP/$PrefixLength (gateway $Gateway) ..."
        New-NetIPAddress -InterfaceAlias $InterfaceAlias -IPAddress $TargetIP -PrefixLength $PrefixLength -DefaultGateway $Gateway
    }
}

# Ensure default route via 50.1
$route = Get-NetRoute -InterfaceAlias $InterfaceAlias -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue
if (-not $route -or ($route.NextHop -ne $Gateway)) {
    Write-Host "Setting default gateway to $Gateway ..."
    if ($route) { Remove-NetRoute -InterfaceAlias $InterfaceAlias -DestinationPrefix '0.0.0.0/0' -Confirm:$false -ErrorAction SilentlyContinue }
    New-NetRoute -InterfaceAlias $InterfaceAlias -DestinationPrefix '0.0.0.0/0' -NextHop $Gateway -RouteMetric 0 -ErrorAction SilentlyContinue
}

Write-Host "`n=== Verification ===" -ForegroundColor Cyan
Get-NetIPAddress -InterfaceAlias $InterfaceAlias -AddressFamily IPv4 | Format-Table IPAddress, PrefixLength -AutoSize

foreach ($cam in $CameraIPs) {
    $ping = Test-Connection -ComputerName $cam -Count 2 -Quiet
    $status = if ($ping) { 'REACHABLE' } else { 'UNREACHABLE' }
    $color = if ($ping) { 'Green' } else { 'Red' }
    Write-Host "  $cam : $status" -ForegroundColor $color
}

Write-Host "`nNext: restart Frigate — docker compose -f D:\surveillance-ok\docker-compose.yml restart frigate"
Write-Host "UI: http://localhost:5000 or http://${TargetIP}:5000`n"
