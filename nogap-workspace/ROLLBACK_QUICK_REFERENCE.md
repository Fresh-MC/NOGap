# Rollback System - Quick Reference

## Debug Log Patterns to Look For

### ✅ Correct Behavior
```
[DEBUG] get_db_path -> \\?\C:\ProgramData\NoGap\snapshots.db
[DEBUG] Opening DB at: \\?\C:\ProgramData\NoGap\snapshots.db
[DEBUG] Transaction begin for session: abc123...
[DEBUG] Transaction committed for session: abc123...
[DEBUG] Last session: abc123...
[DEBUG] Rows found: 5
```

### ❌ Problem Indicators
- **Different paths**: Core and Dashboard showing different DB locations
- **Missing transactions**: No "Transaction begin" or "Transaction committed"
- **Rows found: 0**: Data not persisted or wrong session
- **DB file does not exist**: Permission or path issues

## Quick Commands

### Delete All Old Databases
```powershell
Get-ChildItem -Recurse -Filter "snapshots.db" | Remove-Item -Force
```

### Run Test
```powershell
cd nogap-workspace\nogap_core
cargo run --example test_rollback_path
```

### Check Current DB
```powershell
$path = "C:\ProgramData\NoGap\snapshots.db"
if (Test-Path $path) {
    Write-Host "Size: $((Get-Item $path).Length) bytes"
} else {
    Write-Host "Not found"
}
```

### Override DB Path
```powershell
$env:NOGAP_SNAPSHOTS_DB = "C:\temp\test.db"
```

## Code Patterns

### Opening Database
```rust
// ✅ CORRECT
use nogap_core::snapshot::{SnapshotDB, get_db_path};
let db = SnapshotDB::open(None)?;

// ❌ WRONG (will be ignored but confusing)
let db = SnapshotDB::open(Some(Path::new("snapshots.db")))?;
```

### Getting Path
```rust
// ✅ CORRECT - Always use this
let path = get_db_path()?;
println!("[DEBUG] Using: {}", path.display());

// ❌ WRONG - Don't hardcode paths
let path = PathBuf::from("snapshots.db");
```

### Logging Pre-Remediation
```rust
// Automatic transaction handling
db.log_pre_remediation_state(
    &session_id,
    "A.1.a.i",
    "HKLM\\SYSTEM\\...",
    "current_value"
)?;
// Transaction committed automatically
```

### Dashboard Integration
```rust
use nogap_core::snapshot::get_db_path;
let path = get_db_path()?;
println!("[DASHBOARD] Using DB: {}", path.display());
// Verify file exists before operations
std::fs::metadata(&path)?;
```

## Verification Checklist

Before declaring rollback working:

- [ ] Run `test_rollback_path` - all tests pass
- [ ] Delete all old `snapshots.db` files
- [ ] Perform remediation - check `[DEBUG]` logs
- [ ] Check DB file created at correct location
- [ ] Run rollback - check `[DEBUG]` logs
- [ ] Verify same path printed in both operations
- [ ] Verify transaction begin/commit messages
- [ ] Verify "Rows found" matches expectations

## Common Issues

### Windows Long Path (\\?\)
**Normal:** Windows canonicalization adds `\\?\` prefix
**Action:** No action needed, paths are equivalent

### Permission Denied
**Symptom:** Cannot create `C:\ProgramData\NoGap\`
**Solution:** Run as administrator or set `NOGAP_SNAPSHOTS_DB` to user-writable location

### No Rows Found
**Symptom:** `[DEBUG] Rows found: 0`
**Causes:**
1. Remediation didn't call `log_pre_remediation_state()`
2. Transaction not committed
3. Wrong session ID
4. Different database files

**Solution:**
1. Check for "Transaction committed" message
2. Verify only one `snapshots.db` exists
3. Check session IDs match

## Environment Variables

| Variable | Purpose | Example |
|----------|---------|---------|
| `NOGAP_SNAPSHOTS_DB` | Override DB location | `C:\temp\test.db` |
| `RUST_LOG` | Control log level | `info`, `debug`, `trace` |

## File Locations

| Environment | Path |
|-------------|------|
| Windows Production | `C:\ProgramData\NoGap\snapshots.db` |
| Development | `<workspace>/nogap-workspace/snapshots.db` |
| Custom | Value of `NOGAP_SNAPSHOTS_DB` |

## Testing Workflow

1. **Clean Start**
   ```powershell
   Get-ChildItem -Recurse -Filter "snapshots.db" | Remove-Item -Force
   ```

2. **Run Core Test**
   ```powershell
   cargo run --example test_rollback_path
   ```

3. **Verify Output**
   - All paths identical? ✅
   - Transaction messages? ✅
   - Rows found > 0? ✅

4. **Test Dashboard**
   ```powershell
   npm run tauri dev
   ```

5. **Perform Remediation**
   - Check console for `[DEBUG]` messages
   - Note the session ID

6. **Perform Rollback**
   - Check console for `[DASHBOARD]` messages
   - Verify same session ID
   - Verify same canonical path

## Debug Output Levels

### Minimal (Production)
- No `[DEBUG]` messages
- Only INFO/WARN/ERROR logs

### Verbose (Development)
- All `[DEBUG]` messages via `println!`
- Full transaction tracking
- Path verification at every step

## Success Criteria

✅ **Working Rollback:**
- Same canonical path in all logs
- Transaction begin + commit messages
- Rows found > 0
- No "DB file does not exist" errors
- Remediation and rollback use same session ID

❌ **Broken Rollback:**
- Different paths in logs
- Missing transaction messages
- Rows found = 0 when data expected
- File not found errors
- Permission denied errors
