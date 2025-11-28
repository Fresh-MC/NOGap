Write-Host "=== NOGap Rollback Database Verification ===" -ForegroundColor Cyan
Write-Host ""
$centralizedPath = "C:\ProgramData\NoGap\snapshots.db"
if (Test-Path $centralizedPath) {
    $size = (Get-Item $centralizedPath).Length
    Write-Host "OK: Centralized DB exists: $centralizedPath" -ForegroundColor Green
    Write-Host "Size: $size bytes" -ForegroundColor Gray
} else {
    Write-Host "INFO: Centralized DB not yet created" -ForegroundColor Yellow
}
Write-Host ""
Write-Host "Running test..."
Push-Location "nogap-workspace\nogap_core"
cargo run --example test_rollback_path 2>&1 | Select-String -Pattern "Centralized DB path|Test.*:.*Opening DB|Database opened"
Pop-Location
