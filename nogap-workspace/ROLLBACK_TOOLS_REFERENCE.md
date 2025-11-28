# Rollback Testing Tools Quick Reference

This document provides a quick reference for all rollback testing and debugging tools.

## Available Tools

### 1. rollback_injector
**Purpose:** Inject test rollback sessions into the database

**Usage:**
```powershell
# Inject file write test
cargo run --example rollback_injector -- --write <file> <content>

# Inject file deletion test
cargo run --example rollback_injector -- --delete <file>
```

**Examples:**
```powershell
cargo run --example rollback_injector -- --write C:\temp\test.txt "HELLO"
cargo run --example rollback_injector -- --delete C:\temp\kill_me.txt
```

**Output:** Session UUID and instructions for next steps

---

### 2. rollback_sql_debug
**Purpose:** Display database contents in human-readable format

**Usage:**
```powershell
cargo run --example rollback_sql_debug
```

**Output:**
- All sessions with creation timestamps
- Log entries with ID, type, path, value size, metadata
- Database statistics (total sessions, total logs, file size)
- Content preview for small values

**Use Cases:**
- Verify sessions were created correctly
- Check if sessions were deleted after rollback
- Debug database state issues
- View rollback history

---

### 3. rollback_emulator
**Purpose:** Execute rollback from CLI without dashboard

**Usage:**
```powershell
cargo run --example rollback_emulator -- --run
```

**Requirements:**
- Administrator/root privileges
- Database must exist and contain sessions

**Output:**
- Per-item restore logs
- Summary with restored/failed counts
- Detailed error messages for failures
- List of restored and failed items

**Use Cases:**
- Test rollback without starting dashboard
- Debug rollback failures
- Automate rollback in scripts
- Verify rollback behavior

---

### 4. debug_log module
**Purpose:** Centralized logging to file and console

**Location:** `nogap_core/src/debug_log.rs`

**Functions:**
```rust
use nogap_core::debug_log;

debug_log::dbg("Debug message");    // [DEBUG] level
debug_log::info("Info message");    // [INFO] level
debug_log::error("Error message");  // [ERROR] level
debug_log::clear_log();             // Clear log file
```

**Log File:** `C:\ProgramData\NoGap\rollback_debug.log`

**Features:**
- Timestamps with millisecond precision
- Writes to both console and file
- Automatically creates parent directory
- Fails gracefully if file write fails

---

## Typical Workflow

### Test File Restoration

```powershell
# 1. Inject test session
cargo run --example rollback_injector -- --write C:\temp\test.txt "ORIGINAL"

# 2. View database state
cargo run --example rollback_sql_debug

# 3. Corrupt the file
echo BROKEN > C:\temp\test.txt

# 4. Run rollback
cargo run --example rollback_emulator -- --run

# 5. Verify restoration
Get-Content C:\temp\test.txt
# Should show: ORIGINAL

# 6. Verify session deleted
cargo run --example rollback_sql_debug
# Should show: No sessions found
```

### Test File Deletion

```powershell
# 1. Inject deletion test
cargo run --example rollback_injector -- --delete C:\temp\kill_me.txt

# 2. Create the file
echo JUNK > C:\temp\kill_me.txt

# 3. Run rollback
cargo run --example rollback_emulator -- --run

# 4. Verify deletion
Test-Path C:\temp\kill_me.txt
# Should return: False
```

### Debug Failed Rollback

```powershell
# 1. View database state
cargo run --example rollback_sql_debug

# 2. Check debug log
Get-Content C:\ProgramData\NoGap\rollback_debug.log -Tail 50

# 3. Try rollback with verbose output
cargo run --example rollback_emulator -- --run

# 4. Analyze error messages and fix issues
```

---

## Common Commands

### View all sessions
```powershell
cargo run --example rollback_sql_debug
```

### Inject multiple test scenarios
```powershell
cargo run --example rollback_injector -- --write C:\temp\file1.txt "DATA1"
cargo run --example rollback_injector -- --write C:\temp\file2.txt "DATA2"
cargo run --example rollback_injector -- --delete C:\temp\file3.txt
```

### Run rollback multiple times (one session per run)
```powershell
cargo run --example rollback_emulator -- --run
cargo run --example rollback_emulator -- --run
cargo run --example rollback_emulator -- --run
```

### Monitor debug log in real-time
```powershell
Get-Content C:\ProgramData\NoGap\rollback_debug.log -Wait
```

### Clean database manually
```powershell
sqlite3 C:\ProgramData\NoGap\snapshots.db "DELETE FROM rollback_sessions;"
```

---

## Tool Comparison

| Tool | Purpose | Requires Admin | Modifies DB |
|------|---------|----------------|-------------|
| rollback_injector | Create test sessions | No | Yes (INSERT) |
| rollback_sql_debug | View database | No | No |
| rollback_emulator | Execute rollback | Yes | Yes (DELETE) |
| debug_log | Write logs | No | No |

---

## Integration with Dashboard

All tools work alongside the dashboard:

1. **Before Dashboard Testing:**
   - Use `rollback_injector` to create test scenarios
   - Use `rollback_sql_debug` to verify sessions created

2. **During Dashboard Testing:**
   - Dashboard executes rollback via `perform_rollback()` command
   - Same backend code as `rollback_emulator`

3. **After Dashboard Testing:**
   - Use `rollback_sql_debug` to verify cleanup
   - Check `rollback_debug.log` for detailed logs

---

## Troubleshooting

### "Database locked"
```powershell
# Close dashboard and all tools
taskkill /F /IM nogap_dashboard.exe

# Try again
cargo run --example rollback_emulator -- --run
```

### "Permission denied"
```powershell
# Run PowerShell as Administrator
# Then execute commands
```

### "No sessions found"
```powershell
# Check database
cargo run --example rollback_sql_debug

# Inject test session
cargo run --example rollback_injector -- --write C:\temp\test.txt "TEST"
```

### "Database file does not exist"
```powershell
# Create directory
New-Item -ItemType Directory -Force -Path C:\ProgramData\NoGap

# Inject first session (creates database)
cargo run --example rollback_injector -- --write C:\temp\test.txt "INIT"
```

---

## Advanced Usage

### Create complex test scenario
```powershell
# Session 1: Multiple files
cargo run --example rollback_injector -- --write C:\temp\config.txt "setting=1"
cargo run --example rollback_injector -- --write C:\temp\data.txt "value=100"

# Session 2: Deletion test  
cargo run --example rollback_injector -- --delete C:\temp\temp.txt

# View all sessions
cargo run --example rollback_sql_debug

# Rollback newest session first
cargo run --example rollback_emulator -- --run

# Rollback next session
cargo run --example rollback_emulator -- --run
```

### Automated test script
```powershell
# test_all.ps1
function Test-Rollback {
    param($File, $Content)
    
    Write-Host "Testing: $File" -ForegroundColor Yellow
    
    # Inject
    cargo run --example rollback_injector -- --write $File $Content
    
    # Corrupt
    echo "BROKEN" > $File
    
    # Rollback
    cargo run --example rollback_emulator -- --run
    
    # Verify
    $actual = Get-Content $File
    if ($actual -eq $Content) {
        Write-Host "✅ PASS" -ForegroundColor Green
    } else {
        Write-Host "❌ FAIL" -ForegroundColor Red
    }
}

Test-Rollback "C:\temp\test1.txt" "DATA1"
Test-Rollback "C:\temp\test2.txt" "DATA2"
```

---

## Documentation

- Full testing guide: `ROLLBACK_MANUAL_VERIFICATION.md`
- Integration tests: `nogap_core/tests/rollback_integration.rs`
- Core implementation: `nogap_core/src/engine.rs`
- Restore helpers: `nogap_core/src/restore_helpers.rs`

---

## Quick Test

Run this command to verify all tools work:

```powershell
# Test injector
cargo run --example rollback_injector -- --write C:\temp\quick_test.txt "QUICK_TEST" 2>$null

# Test debug
cargo run --example rollback_sql_debug 2>$null | Select-String "SESSION"

# Test emulator  
cargo run --example rollback_emulator -- --run 2>$null | Select-String "COMPLETED"

Write-Host "✅ All tools working!" -ForegroundColor Green
```
