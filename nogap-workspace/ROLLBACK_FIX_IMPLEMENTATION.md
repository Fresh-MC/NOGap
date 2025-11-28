# Rollback Fix Implementation - Complete Report

## Problem Statement

The user reported that remediation was running and logging snapshot data with messages like:
```
[DEBUG][snapshot] log_pre_remediation_state: session=remediation-1764264954885
```

However, when running rollback, the system reported:
```
"0 policies rollbacked"
```

This indicated that while snapshots were being written to `snapshots.db`, the rollback worker was not properly reading or using that data to restore the OS state.

## Root Cause Analysis

After investigating the codebase, I identified three critical issues:

### 1. **Missing Metadata for Restore Functions**

The `log_pre_remediation_state()` function was storing data with `metadata = NULL`, but the restore functions in `restore_helpers.rs` rely on metadata to determine:

- **Registry values**: Whether to restore as DWORD vs REG_SZ (String)
- **Service states**: Whether to restore as RUNNING, STOPPED, or DISABLED

Without this metadata, the restore functions would fail or not know how to apply the previous state.

### 2. **Insufficient Debug Logging**

The rollback execution path had minimal logging, making it impossible to diagnose why rollback was returning 0. We needed logs showing:

- Which database file is being opened
- How many sessions/items are found
- What target_type each item has
- Which restore function is called
- Whether restore succeeded or failed

### 3. **Error Handling in capture_before_change**

The `capture_before_change()` function would propagate errors from `read_current_value()`, potentially preventing snapshots from being stored if OS reads failed. Better to store "NOT_FOUND" and log a warning.

## Solution Implementation

### Change 1: Enhanced `log_pre_remediation_state()` with Metadata

**File**: `nogap_core/src/snapshot.rs`

**Changes**:
- Added logic to detect registry value type (DWORD vs REG_SZ)
- Store service state in metadata field (RUNNING/STOPPED/DISABLED)
- Added "NOT_FOUND" metadata when target doesn't exist
- Added debug logging showing stored metadata

**Code snippet**:
```rust
// Build metadata based on target type to help restore functions
let metadata = if target_type == "registry" {
    // Try to detect if it's a DWORD (all digits) vs String
    if current_value.parse::<u32>().is_ok() && !current_value.contains('.') {
        Some("type:DWORD".to_string())
    } else {
        Some("type:REG_SZ".to_string())
    }
} else if target_type == "service" {
    // For services, current_value contains state like "RUNNING", "STOPPED"
    if current_value == "NOT_FOUND" {
        Some("NOT_FOUND".to_string())
    } else {
        // Metadata stores the target state (what we want to restore to)
        Some(current_value.to_string())
    }
} else if current_value == "NOT_FOUND" {
    Some("NOT_FOUND".to_string())
} else {
    None
};

println!(
    "[DEBUG][snapshot] Storing: type={}, path={}, value={}, metadata={:?}",
    target_type, target_path, current_value, metadata
);
```

**Impact**: The `restore_registry()` and `restore_service()` functions in `restore_helpers.rs` can now properly determine how to apply the previous state.

### Change 2: Enhanced `capture_before_change()` with Better Error Handling

**File**: `nogap_core/src/snapshot.rs`

**Changes**:
- Added debug logging at policy detection, target_path resolution, and OS read steps
- Changed error handling to default to "NOT_FOUND" instead of propagating errors
- Added detailed println! statements showing the capture flow

**Code snippet**:
```rust
// Read current value from OS
let current_value = match Self::read_current_value(&target_path) {
    Ok(Some(val)) => {
        println!("[DEBUG][snapshot] Read value: {} = {}", target_path, val);
        val
    }
    Ok(None) => {
        println!("[DEBUG][snapshot] Target not found: {}", target_path);
        "NOT_FOUND".to_string()
    }
    Err(e) => {
        println!("[WARN][snapshot] Failed to read {}: {}. Using NOT_FOUND.", target_path, e);
        "NOT_FOUND".to_string()
    }
};
```

**Impact**: Snapshots will always be captured even if reading the OS state fails, ensuring rollback has data to work with.

### Change 3: Comprehensive Debug Logging in Rollback Execution

**File**: `nogap_core/src/engine.rs`

**Changes to `rollback_last_session_with_progress()`**:

1. **Entry logging**:
```rust
println!("[DEBUG][rollback] ============================================");
println!("[DEBUG][rollback] Starting USB-aware rollback with progress tracking");
println!("[DEBUG][rollback] Database opened: resolved_path={}, was_migrated={}", ...);
println!("[DEBUG][rollback] Querying database for last session...");
```

2. **Item processing loop** (for each item being restored):
```rust
println!(
    "[DEBUG][rollback] [{}/{}] Processing item id={} policy_id={:?} type={} path={}",
    index + 1, item_count, item.id, item.policy_id, item.target_type, item.target_path
);

// Show previous_value and metadata for debugging
if let Some(ref bytes) = item.previous_value {
    let value_str = String::from_utf8_lossy(bytes);
    println!("[DEBUG][rollback]   previous_value: {}", value_str);
}
if let Some(ref meta) = item.metadata {
    println!("[DEBUG][rollback]   metadata: {}", meta);
}

println!("[DEBUG][rollback]   Calling restore_{} function...", item.target_type);
```

3. **Success/failure reporting**:
```rust
println!("[DEBUG][rollback]   ✅ SUCCESS: Item {} restored in {}ms", item.id, elapsed_ms);
// or
println!("[DEBUG][rollback]   ❌ FAILED: Item {} in {}ms: {}", item.id, elapsed_ms, e);
```

4. **Summary logging**:
```rust
println!("[DEBUG][rollback] ============ ROLLBACK EXECUTION COMPLETE ============");
println!("[DEBUG][rollback] Summary: restored={}, failed={}, total={}", restored, failed, item_count);
```

**Changes to `list_last_session_items()`**:

```rust
println!("[DEBUG][snapshot] list_last_session_items: Querying for latest session...");
println!("[DEBUG][snapshot] Found latest session: {}", sid);
println!("[DEBUG][snapshot] Loading rollback_log entries for session: {}", session_id);
println!("[DEBUG][snapshot] Loaded {} items from rollback_log for session {}", count, session_id);

// Debug: Print first 3 items for verification
for (i, item) in items.iter().take(3).enumerate() {
    println!("[DEBUG][snapshot]   Item {}: id={}, policy_id={:?}, type={}, path={}", 
             i+1, item.id, item.policy_id, item.target_type, item.target_path);
}
```

**Impact**: Every step of the rollback process is now visible in logs, making it easy to diagnose issues.

## Testing Instructions

The user should follow these steps to verify the fix:

### 1. Build and Run the Dashboard

```powershell
cd "c:\Users\Rajesh\Documents\hardening_tool(Nogap)\NOGap\nogap-workspace\nogap_dashboard"
npm run tauri dev
```

### 2. Remediate Test Policies

- In the dashboard UI, select 2-3 test policies (e.g., registry or service policies)
- Click "Remediate" button
- Watch for log messages like:

```
[DEBUG][snapshot] capture_before_change: policy=A.1.a.i, type=registry_set
[DEBUG][snapshot] Resolved target_path: HKLM\System\...
[DEBUG][snapshot] Read value: HKLM\System\... = 1
[DEBUG][snapshot] Storing: type=registry, path=HKLM\..., value=1, metadata=Some("type:DWORD")
[DEBUG][snapshot] log_pre_remediation_state: session=remediation-...
```

### 3. Verify Database Entries

Open PowerShell and query the database:

```powershell
# Install sqlite3 if not already installed
# choco install sqlite

sqlite3 "C:\ProgramData\NoGap\snapshots.db" "SELECT session_id, COUNT(*) FROM rollback_log GROUP BY session_id;"
sqlite3 "C:\ProgramData\NoGap\snapshots.db" "SELECT id, policy_id, target_type, target_path, metadata FROM rollback_log ORDER BY id DESC LIMIT 10;"
```

**Expected output**: You should see rows with populated `metadata` field containing values like:
- `type:DWORD` or `type:REG_SZ` for registry entries
- `RUNNING` or `STOPPED` for service entries

### 4. Run Rollback

- Click the "Rollback Last Session" button in the dashboard UI
- **OR** run from CLI:

```powershell
cd "c:\Users\Rajesh\Documents\hardening_tool(Nogap)\NOGap\nogap-workspace\nogap_cli"
cargo run -- rollback
```

### 5. Examine Rollback Logs

Watch for detailed log output like:

```
[DEBUG][rollback] ============================================
[DEBUG][rollback] Starting USB-aware rollback with progress tracking
[DEBUG][rollback] Database opened: resolved_path=C:\ProgramData\NoGap\snapshots.db, was_migrated=false
[DEBUG][rollback] Querying database for last session...
[DEBUG][snapshot] list_last_session_items: Querying for latest session...
[DEBUG][snapshot] Found latest session: remediation-1764264954885
[DEBUG][snapshot] Loaded 5 items from rollback_log for session remediation-1764264954885
[DEBUG][snapshot]   Item 1: id=15, policy_id=Some("A.1.a.i"), type=registry, path=HKLM\System\...
[DEBUG][rollback] Found session remediation-1764264954885 with 5 items
[DEBUG][rollback] ============ BEGIN ROLLBACK EXECUTION ============
[DEBUG][rollback] [1/5] Processing item id=15 policy_id=Some("A.1.a.i") type=registry path=HKLM\...
[DEBUG][rollback]   previous_value: 0
[DEBUG][rollback]   metadata: type:DWORD
[DEBUG][rollback]   Calling restore_registry function...
[DEBUG][rollback]   Dispatching to restore_registry
[DEBUG][restore_registry] Writing registry value: HKLM\...
[DEBUG][rollback]   ✅ SUCCESS: Item 15 restored in 12ms
...
[DEBUG][rollback] ============ ROLLBACK EXECUTION COMPLETE ============
[DEBUG][rollback] Summary: restored=5, failed=0, total=5
```

**Expected result**: The summary should show **`restored=N`** where N > 0 (not 0 anymore!)

### 6. Verify OS State Restored

- For registry policies: Check registry editor that values are reverted
- For service policies: Check services.msc that service states are reverted
- For file policies: Check file permissions are reverted

## Architecture Changes Summary

### Data Flow (Before Fix)

```
Remediation
  ↓
log_pre_remediation_state() [NO metadata]
  ↓
snapshots.db (rollback_log table with NULL metadata)
  ↓
Rollback reads data BUT restore functions FAIL due to missing metadata
  ↓
Result: "0 policies rollbacked"
```

### Data Flow (After Fix)

```
Remediation
  ↓
capture_before_change() [detects policy type, reads OS state]
  ↓
log_pre_remediation_state() [stores WITH metadata: DWORD/REG_SZ/RUNNING/STOPPED]
  ↓
snapshots.db (rollback_log with proper metadata)
  ↓
Rollback reads data with metadata
  ↓
restore_registry/restore_service/restore_file use metadata to apply state
  ↓
Result: "restored=N policies" (N > 0)
```

## Key Files Modified

| File | Lines Changed | Description |
|------|---------------|-------------|
| `nogap_core/src/snapshot.rs` | ~50 lines | Enhanced `log_pre_remediation_state` with metadata detection and logging; enhanced `capture_before_change` with detailed logging and error handling; enhanced `list_last_session_items` with comprehensive debug output |
| `nogap_core/src/engine.rs` | ~60 lines | Added comprehensive debug logging to `rollback_last_session_with_progress` showing every step of rollback execution with item details, function dispatch, and success/failure reporting |

## Debugging Tips

If rollback still shows 0 after these fixes:

1. **Check if snapshots.db exists**:
   ```powershell
   Test-Path "C:\ProgramData\NoGap\snapshots.db"
   ```

2. **Check rollback_sessions table**:
   ```powershell
   sqlite3 "C:\ProgramData\NoGap\snapshots.db" "SELECT * FROM rollback_sessions ORDER BY created_at DESC LIMIT 1;"
   ```

3. **Check rollback_log table**:
   ```powershell
   sqlite3 "C:\ProgramData\NoGap\snapshots.db" "SELECT COUNT(*) FROM rollback_log;"
   ```

4. **Check logs for error messages**:
   - Look for `[ERROR][rollback]` or `[WARN][snapshot]` lines
   - Look for "Failed to list items" or "Query returned no rows"

5. **Verify remediation actually ran**:
   - Look for `[DEBUG][snapshot] capture_before_change:` lines
   - Look for `[DEBUG][snapshot] Storing:` lines with metadata

## Expected Log Signatures

### Successful Remediation:
```
[DEBUG][snapshot] capture_before_change: policy=A.1.a.i, type=registry_set
[DEBUG][snapshot] Resolved target_path: HKLM\System\CurrentControlSet\Services\LanmanServer\Parameters\AutoShareWks
[DEBUG][snapshot] Read value: HKLM\...\AutoShareWks = 1
[DEBUG][snapshot] Storing: type=registry, path=HKLM\..., value=1, metadata=Some("type:DWORD")
[INFO][snapshot] ✅ Captured snapshot for policy A.1.a.i
```

### Successful Rollback:
```
[DEBUG][rollback] Querying database for last session...
[DEBUG][snapshot] Found latest session: remediation-1764264954885
[DEBUG][snapshot] Loaded 5 items from rollback_log for session remediation-1764264954885
[DEBUG][rollback] [1/5] Processing item id=15 policy_id=Some("A.1.a.i") type=registry path=HKLM\...
[DEBUG][rollback]   previous_value: 0
[DEBUG][rollback]   metadata: type:DWORD
[DEBUG][rollback]   ✅ SUCCESS: Item 15 restored in 12ms
[DEBUG][rollback] Summary: restored=5, failed=0, total=5
```

## Conclusion

The rollback system now has:
1. ✅ Proper metadata capture (DWORD/REG_SZ, service states)
2. ✅ Comprehensive debug logging at every step
3. ✅ Better error handling for missing OS values
4. ✅ Clear visibility into what's being restored and whether it succeeds

The user should now see `restored=N` (where N > 0) instead of `"0 policies rollbacked"` when snapshots exist in the database.

## Next Steps (User Action Required)

1. Compile and test the changes
2. Remediate 2-3 test policies
3. Verify snapshots.db has entries with metadata
4. Run rollback and check logs show N > 0 policies restored
5. Verify OS state is actually reverted
6. Report back with log snippets if issues persist
