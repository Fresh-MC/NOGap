# Rollback Manual Verification Guide

This guide provides step-by-step instructions for manually testing the rollback functionality on a real Windows machine.

## Prerequisites

- Windows machine with Administrator privileges
- NOGap project built successfully
- `C:\ProgramData\NoGap` directory accessible

## Testing Tools

The project includes auxiliary tools for testing rollback:

1. **rollback_injector** - Injects test sessions into the database
2. **rollback_sql_debug** - Displays database contents
3. **rollback_emulator** - Executes rollback from CLI

---

## Test 1: File Restoration

### ⭐ Objective
Verify that rollback correctly restores a file to its previous content.

### Steps

#### 1. Inject a test session
```powershell
cargo run --example rollback_injector -- --write C:\temp\test.txt "HELLO"
```

**Expected output:**
```
[INJECTOR] Opening database: C:\ProgramData\NoGap\snapshots.db
[INJECTOR] Schema verified
[INJECTOR] Created session: <uuid>
[INJECTOR] Inserted WRITE entry:
  Target file: C:\temp\test.txt
  Content: HELLO (5 bytes)

✅ Test session injected successfully!

Next steps:
1. Manually modify the target file:
   echo BROKEN > C:\temp\test.txt
2. Run rollback from dashboard (as Administrator)
3. Verify file content restored to: HELLO

Session ID: <uuid>
Database: C:\ProgramData\NoGap\snapshots.db
```

#### 2. Manually modify the target file
```powershell
# Create temp directory if it doesn't exist
mkdir C:\temp -Force

# Corrupt the file
echo BROKEN > C:\temp\test.txt

# Verify corruption
Get-Content C:\temp\test.txt
# Should show: BROKEN
```

#### 3. Run rollback from dashboard

**Option A: Using Dashboard UI**
```powershell
cd nogap-workspace\nogap_dashboard
npm run tauri dev
```
- Start as Administrator
- Click "Rollback Last Change" button
- Verify message shows: "Restored 1 items, 0 failed"

**Option B: Using CLI Emulator**
```powershell
cargo run --example rollback_emulator -- --run
```

**Expected output:**
```
╔════════════════════════════════════════════════════════════════╗
║          ROLLBACK EMULATOR (CLI MODE)                         ║
╚════════════════════════════════════════════════════════════════╝

Database: C:\ProgramData\NoGap\snapshots.db

═══════════════════════════════════════════════════════════════
STARTING ROLLBACK
═══════════════════════════════════════════════════════════════

[DEBUG][snapshot] Using DB path: C:\ProgramData\NoGap\snapshots.db
[DEBUG][rollback] Found session <uuid> with 1 items
[DEBUG][rollback] Restoring item id=1 type=file path=C:\temp\test.txt
[DEBUG][restore_file] Writing file: C:\temp\test.txt
[DEBUG][snapshot] Deleted session: <uuid>
[DEBUG][rollback] Completed rollback: restored=1 failed=0

═══════════════════════════════════════════════════════════════
ROLLBACK COMPLETED
═══════════════════════════════════════════════════════════════

  ✅ Restored: 1
  ❌ Failed:   0

Restored items:
  ✓ id=1 type=file path=C:\temp\test.txt

═══════════════════════════════════════════════════════════════
```

#### 4. Verify restoration
```powershell
Get-Content C:\temp\test.txt
# Should show: HELLO
```

#### 5. Verify database cleanup
```powershell
cargo run --example rollback_sql_debug
```

**Expected output:**
```
╔════════════════════════════════════════════════════════════════╗
║          ROLLBACK DATABASE DEBUG UTILITY                       ║
╚════════════════════════════════════════════════════════════════╝

Database: C:\ProgramData\NoGap\snapshots.db

═══════════════════════════════════════════════════════════════
ROLLBACK SESSIONS
═══════════════════════════════════════════════════════════════

  (No sessions found)

═══════════════════════════════════════════════════════════════
DATABASE STATISTICS
═══════════════════════════════════════════════════════════════

  Total sessions: 0
  Total log entries: 0

  Database size: X KB

═══════════════════════════════════════════════════════════════
```

### ✅ Success Criteria
- [x] File content restored to "HELLO"
- [x] Dashboard shows "Restored 1 items, 0 failed"
- [x] Session deleted from database (CASCADE worked)

---

## Test 2: File Deletion

### ⭐ Objective
Verify that rollback correctly deletes a file that didn't exist before.

### Steps

#### 1. Inject a deletion test session
```powershell
cargo run --example rollback_injector -- --delete C:\temp\kill_me.txt
```

**Expected output:**
```
[INJECTOR] Opening database: C:\ProgramData\NoGap\snapshots.db
[INJECTOR] Schema verified
[INJECTOR] Created session: <uuid>
[INJECTOR] Inserted DELETE entry:
  Target file: C:\temp\kill_me.txt
  Action: Delete file (restore NOT_FOUND state)

✅ Test session injected successfully!

Next steps:
1. Manually create the target file:
   echo JUNK > C:\temp\kill_me.txt
2. Run rollback from dashboard (as Administrator)
3. Verify file was deleted
```

#### 2. Manually create the file
```powershell
echo JUNK > C:\temp\kill_me.txt

# Verify creation
Test-Path C:\temp\kill_me.txt
# Should return: True
```

#### 3. Run rollback
```powershell
cargo run --example rollback_emulator -- --run
```

#### 4. Verify deletion
```powershell
Test-Path C:\temp\kill_me.txt
# Should return: False
```

### ✅ Success Criteria
- [x] File successfully deleted
- [x] Dashboard shows "Restored 1 items, 0 failed"
- [x] Session deleted from database

---

## Test 3: Multiple Files

### ⭐ Objective
Verify rollback handles multiple files in correct order.

### Steps

#### 1. Inject multiple test entries
```powershell
# First file
cargo run --example rollback_injector -- --write C:\temp\file1.txt "CONTENT1"

# Second file (separate session)
cargo run --example rollback_injector -- --write C:\temp\file2.txt "CONTENT2"
```

#### 2. View database state
```powershell
cargo run --example rollback_sql_debug
```

**Expected output:**
```
SESSION #1: <uuid2>
  Created: 2025-11-27 XX:XX:XX
  Log entries: 1

    id=   2 file C:\temp\file2.txt prev=8 bytes metadata=NULL
           policy=MANUAL.TEST.WRITE
           content="CONTENT2"

SESSION #2: <uuid1>
  Created: 2025-11-27 XX:XX:XX
  Log entries: 1

    id=   1 file C:\temp\file1.txt prev=8 bytes metadata=NULL
           policy=MANUAL.TEST.WRITE
           content="CONTENT1"
```

#### 3. Corrupt both files
```powershell
echo BROKEN1 > C:\temp\file1.txt
echo BROKEN2 > C:\temp\file2.txt
```

#### 4. Run rollback (will restore ONLY the last session)
```powershell
cargo run --example rollback_emulator -- --run
```

#### 5. Verify only file2 was restored
```powershell
Get-Content C:\temp\file2.txt
# Should show: CONTENT2

Get-Content C:\temp\file1.txt
# Should still show: BROKEN1 (older session not rolled back)
```

#### 6. Run rollback again to restore file1
```powershell
cargo run --example rollback_emulator -- --run

Get-Content C:\temp\file1.txt
# Should now show: CONTENT1
```

### ✅ Success Criteria
- [x] Rollback processes sessions in LIFO order (newest first)
- [x] Each rollback restores one session at a time
- [x] Multiple rollbacks restore all sessions

---

## Test 4: Error Handling

### ⭐ Objective
Verify rollback handles errors gracefully.

### Steps

#### 1. Inject test for non-existent directory
```powershell
cargo run --example rollback_injector -- --write C:\nonexistent\dir\test.txt "DATA"
```

#### 2. Run rollback
```powershell
cargo run --example rollback_emulator -- --run
```

**Expected behavior:**
- Rollback attempts to create parent directories
- If creation fails, reports error but continues
- Session is NOT deleted (failed > 0)

#### 3. Verify error reporting
```
═══════════════════════════════════════════════════════════════
ROLLBACK COMPLETED
═══════════════════════════════════════════════════════════════

  ✅ Restored: 0
  ❌ Failed:   1

Failed items:
  - id=1 type=file path=C:\nonexistent\dir\test.txt
    Error: Failed to create parent directory for: ...
```

#### 4. Verify session NOT deleted
```powershell
cargo run --example rollback_sql_debug
# Should still show the session with 1 log entry
```

### ✅ Success Criteria
- [x] Errors reported clearly
- [x] Failed session remains in database
- [x] Detailed error messages provided

---

## Debugging Tips

### View real-time logs
```powershell
# Tail the debug log
Get-Content C:\ProgramData\NoGap\rollback_debug.log -Wait
```

### Check database integrity
```powershell
cargo run --example rollback_sql_debug
```

### Clear all test sessions manually
```powershell
# Connect to database with SQLite CLI
sqlite3 C:\ProgramData\NoGap\snapshots.db

# Delete all sessions (CASCADE will delete logs)
DELETE FROM rollback_sessions;

# Verify cleanup
SELECT COUNT(*) FROM rollback_sessions;
SELECT COUNT(*) FROM rollback_log;

# Exit
.quit
```

### Force database recreation
```powershell
# Backup existing database
Copy-Item C:\ProgramData\NoGap\snapshots.db C:\ProgramData\NoGap\snapshots.db.backup

# Delete and let next operation recreate
Remove-Item C:\ProgramData\NoGap\snapshots.db

# Run injector to recreate schema
cargo run --example rollback_injector -- --write C:\temp\test.txt "TEST"
```

---

## Common Issues

### Issue: "Database locked"
**Cause:** Dashboard or another process has the database open

**Solution:**
```powershell
# Close dashboard
# Kill any running processes
taskkill /F /IM nogap_dashboard.exe

# Try again
cargo run --example rollback_emulator -- --run
```

### Issue: "Permission denied"
**Cause:** Not running as Administrator

**Solution:**
```powershell
# Open PowerShell as Administrator
# Navigate to project directory
cd C:\Users\...\NOGap\nogap-workspace

# Run command
cargo run --example rollback_emulator -- --run
```

### Issue: "No sessions found"
**Cause:** Database is empty or sessions already rolled back

**Solution:**
```powershell
# Check database state
cargo run --example rollback_sql_debug

# Inject new test session
cargo run --example rollback_injector -- --write C:\temp\test.txt "HELLO"
```

---

## Automated Test Script

For convenience, here's a PowerShell script that runs all tests:

```powershell
# test_rollback.ps1

Write-Host "=== NOGap Rollback Manual Test Suite ===" -ForegroundColor Cyan
Write-Host ""

# Test 1: File Restoration
Write-Host "TEST 1: File Restoration" -ForegroundColor Yellow
cargo run --example rollback_injector -- --write C:\temp\test.txt "HELLO"
echo "BROKEN" > C:\temp\test.txt
cargo run --example rollback_emulator -- --run
$content = Get-Content C:\temp\test.txt
if ($content -eq "HELLO") {
    Write-Host "✅ PASSED" -ForegroundColor Green
} else {
    Write-Host "❌ FAILED: Expected HELLO, got $content" -ForegroundColor Red
}
Write-Host ""

# Test 2: File Deletion
Write-Host "TEST 2: File Deletion" -ForegroundColor Yellow
cargo run --example rollback_injector -- --delete C:\temp\kill_me.txt
echo "JUNK" > C:\temp\kill_me.txt
cargo run --example rollback_emulator -- --run
if (!(Test-Path C:\temp\kill_me.txt)) {
    Write-Host "✅ PASSED" -ForegroundColor Green
} else {
    Write-Host "❌ FAILED: File still exists" -ForegroundColor Red
}
Write-Host ""

Write-Host "=== All tests completed ===" -ForegroundColor Cyan
```

Run as Administrator:
```powershell
.\test_rollback.ps1
```

---

## Next Steps

After manual verification:

1. **Document findings** in test results
2. **Report any bugs** with debug output
3. **Add integration tests** for discovered edge cases
4. **Verify on production** environment with real policies

---

## Support

For issues or questions:
- Check `C:\ProgramData\NoGap\rollback_debug.log`
- Run `cargo run --example rollback_sql_debug`
- Review Stage 1-5 implementation documentation
