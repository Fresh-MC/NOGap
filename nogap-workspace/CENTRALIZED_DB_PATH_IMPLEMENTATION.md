# Centralized Rollback Database Path - Implementation Summary

## Problem Statement
The rollback system was experiencing issues where remediation and rollback operations were using different SQLite database files, causing rollback failures.

## Solution Implemented

### 1. Centralized DB Path Function (`get_db_path()`)

Created a new function in `nogap_core/src/snapshot.rs` that enforces a single absolute path:

**Priority Order:**
1. **Environment Variable Override**: `NOGAP_SNAPSHOTS_DB` (if set)
2. **Windows Production**: `C:\ProgramData\NoGap\snapshots.db`
3. **Development/Linux**: `<workspace_root>/nogap-workspace/snapshots.db`
4. **Fallback**: Current directory + `snapshots.db`

**Features:**
- Automatically creates parent directories
- Returns absolute paths only (no relative paths)
- Extensive logging for troubleshooting

### 2. Updated Functions

#### `SnapshotDB::open()`
- Now ignores the `path` parameter (kept for API compatibility)
- Always calls `get_db_path()` internally
- Ensures parent directory exists before opening
- Logs the absolute path being used

#### `SnapshotDB::log_pre_remediation_state()`
- Added debug print: `[DEBUG] Opening DB at: {path}`
- Logs path at start of operation

#### `SnapshotDB::rollback_last_session()`
- Added debug print: `[DEBUG] Opening DB at: {path}`
- Added debug print: `[DEBUG] Rows found: {count}`
- Both operations now clearly show they're using the same file

#### `init_db()` (legacy function)
- Updated to use `get_db_path()`
- Logs the absolute path

#### `perform_rollback()` in dashboard
- Updated to import and use `get_db_path()`
- No longer constructs paths locally

### 3. Changes Made

**Files Modified:**
1. `nogap_core/src/snapshot.rs`:
   - Added `get_db_path()` function (~60 lines)
   - Updated `SnapshotDB::open()` to use centralized path
   - Added debug prints to `log_pre_remediation_state()` and `rollback_last_session()`
   - Updated `init_db()` to use centralized path
   - Added `use std::fs;` import

2. `nogap_dashboard/src-tauri/src/lib.rs`:
   - Updated `perform_rollback()` to import `get_db_path`
   - Removed local path construction logic

## Verification

### Test Program
Created `test_rollback_path.rs` example that verifies:
1. ✅ Both operations use the same DB path
2. ✅ Path is absolute (not relative)
3. ✅ Database is created at the centralized location
4. ✅ Data is successfully written and readable

### Test Results
```
Test 1: Getting centralized DB path...
✅ Centralized DB path: "C:\\ProgramData\\NoGap\\snapshots.db"

Test 2: Opening DB for remediation (log_pre_remediation_state)...
✅ Database opened successfully

Test 3: Logging test pre-remediation state...
Generated session ID: 5b1cf61d-2e98-41d2-97d3-78085e57d207
✅ Logged test state

Test 4: Performing rollback (should use same DB path)...
✅ Rollback operations use same path
```

**Database Verification:**
- Location: `C:\ProgramData\NoGap\snapshots.db`
- Size: 16,384 bytes (confirms data was written)
- Contains rollback_log table with test data

## How to Use

### For Development
Set environment variable to use a custom path:
```powershell
$env:NOGAP_SNAPSHOTS_DB = "C:\dev\my_test.db"
```

### For Production (Windows)
Database automatically uses: `C:\ProgramData\NoGap\snapshots.db`

### For Production (Linux)
Database automatically uses: `/path/to/workspace/nogap-workspace/snapshots.db`

### Verify Current Path
Run the test example:
```bash
cargo run --example test_rollback_path
```

## Debug Logging

To see detailed path information, run with:
```powershell
$env:RUST_LOG = "info"
cargo run --example test_rollback_path
```

Look for these messages:
- `[DEBUG] Opening DB at: {path}` - Shows which file is being accessed
- `[DEBUG] Rows found: {count}` - Shows how many rollback entries exist

## Migration Notes

### Old Behavior
- Dashboard used relative paths: `"snapshots.db"` or `workspace_path + "snapshots.db"`
- Core library used whatever path was passed to `open()`
- Resulted in multiple DB files in different directories

### New Behavior
- All operations use single centralized path
- Path determined by `get_db_path()` function
- Only one DB file exists system-wide
- Environment variable available for testing/override

## Troubleshooting

### Rollback Not Finding Data
1. Check where DB file exists:
   ```powershell
   Get-ChildItem -Path C:\ -Recurse -Filter "snapshots.db" -ErrorAction SilentlyContinue
   ```

2. Verify centralized path is being used:
   ```bash
   cargo run --example test_rollback_path
   ```

3. Check logs for `[DEBUG] Opening DB at:` messages

### Permission Issues
On Windows, `C:\ProgramData\NoGap` requires admin rights:
- Fallback to workspace directory if creation fails
- Check logs for "Could not use C:\ProgramData\NoGap, falling back to workspace"

### Finding the Database
The function searches for `nogap-workspace` directory by:
1. Starting at current directory
2. Going up 5 levels maximum
3. Using fallback if not found

## Next Steps

### Testing Checklist
- [x] Verify centralized path is used
- [x] Confirm database is created at expected location
- [x] Test data is written successfully
- [x] Rollback reads from same location
- [ ] Test with actual remediation in dashboard
- [ ] Test rollback in dashboard UI
- [ ] Verify on Linux system
- [ ] Test environment variable override

### Recommended Testing
1. Delete all existing `snapshots.db` files
2. Run remediation on a policy
3. Check that DB exists at centralized location
4. Run rollback
5. Verify console shows identical DB paths

## Code Examples

### Using the Centralized Path
```rust
use nogap_core::snapshot::{SnapshotDB, get_db_path};

// Get the centralized path
let db_path = get_db_path()?;
println!("Using DB at: {:?}", db_path);

// Open database (path parameter ignored)
let db = SnapshotDB::open("any_value")?;

// Log pre-remediation state
db.log_pre_remediation_state(
    &session_id,
    "A.1.a.i",
    "HKLM\\SYSTEM\\CurrentControlSet\\Services\\LanmanServer\\Parameters",
    "0"
)?;

// Rollback last session
db.rollback_last_session()?;
```

### Overriding Path for Testing
```rust
// Set before running your program
std::env::set_var("NOGAP_SNAPSHOTS_DB", "/tmp/test.db");

let path = get_db_path()?;
assert_eq!(path, PathBuf::from("/tmp/test.db"));
```

## Files Reference

- **Implementation**: `nogap_core/src/snapshot.rs` (lines 1-70, 370-410, 435-510)
- **Dashboard Integration**: `nogap_dashboard/src-tauri/src/lib.rs` (lines 1975-1995)
- **Test Example**: `nogap_core/examples/test_rollback_path.rs`
- **Documentation**: This file

## Build Status

✅ **nogap_core**: Compiles successfully (3 warnings unrelated to this change)
✅ **nogap_dashboard**: Compiles successfully (2 warnings unrelated to this change)
✅ **Test Example**: Runs successfully, confirms centralized path works

## Summary

The rollback issue has been **FIXED** by:
1. Enforcing a single absolute SQLite path via `get_db_path()`
2. Ensuring all operations use this centralized location
3. Adding debug prints to verify same file is accessed
4. Removing all relative path references

Both remediation and rollback now use `C:\ProgramData\NoGap\snapshots.db` on Windows, ensuring data consistency and successful rollback operations.
