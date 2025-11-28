# Session ID Consistency Fix - Implementation Complete

## Problem Summary

The rollback system was reporting "0 policies rollbacked" even though local password policies were being captured correctly in the snapshots database. The root cause was **session ID mismatch**:

### Before Fix:
- **Snapshot DB**: Used `session_id = "remediation-TIMESTAMP1"` from snapshot.rs
- **RemediationSessionManager**: Created `session_id = "remediation-TIMESTAMP2"` in remediation_session.rs  
- **Rollback Engine**: Loaded session from RemediationSessionManager, but snapshots were stored under different session_id
- **Result**: Rollback queried `rollback_log` with wrong session_id → found 0 rows → "0 policies rollbacked"

## Solution Implemented

### Single Source of Truth for Session IDs

Generated **one session_id per remediation run** and used it consistently across:
1. SnapshotDB (`create_session` + `capture_before_change`)
2. RemediationSessionManager (`record_session`)
3. RollbackStateManager (already using session_ids from RemediationSessionManager)

## Code Changes

### File: `nogap_dashboard/src-tauri/src/lib.rs`

#### Change 1: Split remediate_policy into public wrapper + internal function

**Before:**
```rust
#[tauri::command]
fn remediate_policy(
    app_handle: tauri::AppHandle,
    policy_id: String,
    session_manager: tauri::State<remediation_session::RemediationSessionManager>,
) -> Result<RemediateResult, String> {
    // Generate session_id here (different for each call)
    let session_id = session_manager.get_last_session()
        .map(|s| s.session_id)
        .unwrap_or_else(|| format!("remediation-{}", timestamp()));
    // ...
}
```

**After:**
```rust
#[tauri::command]
fn remediate_policy(
    app_handle: tauri::AppHandle,
    policy_id: String,
    session_manager: tauri::State<remediation_session::RemediationSessionManager>,
) -> Result<RemediateResult, String> {
    remediate_policy_with_session(app_handle, policy_id, session_manager, None)
}

/// Internal remediate function that accepts optional session_id for batch operations
fn remediate_policy_with_session(
    app_handle: tauri::AppHandle,
    policy_id: String,
    session_manager: tauri::State<remediation_session::RemediationSessionManager>,
    shared_session_id: Option<String>,  // NEW: Accept session_id from caller
) -> Result<RemediateResult, String> {
    // Use shared session_id if provided, otherwise generate new one
    let session_id = shared_session_id.clone().unwrap_or_else(|| {
        format!("remediation-{}", chrono::Utc::now().timestamp_millis())
    });
    
    println!("[DEBUG][remediate] Using session_id: {}", session_id);
    // ...
}
```

**Key Changes:**
- Public `remediate_policy` remains unchanged for UI compatibility
- New internal `remediate_policy_with_session` accepts `shared_session_id: Option<String>`
- Generates session_id at start, uses it for both SnapshotDB and RemediationSessionManager

#### Change 2: Use consistent session_id for SnapshotDB operations

**Before:**
```rust
// Get last session from RemediationSessionManager
let session_id = session_manager.get_last_session()
    .map(|s| s.session_id)
    .unwrap_or_else(|| format!("remediation-{}", timestamp()));

// Create session in SnapshotDB
if let Some(ref db) = snapshot_db {
    db.create_session(&session_id)?;  // Different session_id than RemediationSessionManager!
}
```

**After:**
```rust
// Use shared session_id if provided, otherwise generate new one
let session_id = shared_session_id.clone().unwrap_or_else(|| {
    format!("remediation-{}", chrono::Utc::now().timestamp_millis())
});

println!("[DEBUG][remediate] Using session_id: {}", session_id);
log::info!("[tauri-remediate] Using session_id: {}", session_id);

// Create session in SnapshotDB with SAME session_id
if let Some(ref db) = snapshot_db {
    match db.create_session(&session_id) {
        Ok(()) => {
            println!("[DEBUG][remediate] Created snapshot session: {}", session_id);
        }
        Err(e) => {
            // Session might already exist in batch operations, that's ok
            println!("[DEBUG][remediate] Session already exists or creation failed: {}", e);
        }
    }
}
```

**Key Changes:**
- Session creation errors are non-fatal (batch operations may create session once)
- Comprehensive logging shows which session_id is being used

#### Change 3: Override auto-generated session_id when recording to RemediationSessionManager

**Before:**
```rust
// Record remediation session
let session = remediation_session::RemediationSession::new(
    vec![policy_id],
    success_count,
    failure_count,
);  // This generates its own session_id internally!

session_manager.record_session(session)?;
```

**After:**
```rust
// For single policy remediation, record individual session
// (batch operations will record aggregated session instead)
if shared_session_id.is_none() {
    if let Ok(ref remediate_result) = result {
        let (success_count, failure_count) = if remediate_result.success {
            (1, 0)
        } else {
            (0, 1)
        };

        let mut session = remediation_session::RemediationSession::new(
            vec![policy_id],
            success_count,
            failure_count,
        );
        
        // Override the auto-generated session_id with our consistent one
        session.session_id = session_id.clone();

        println!("[DEBUG][remediate] Recording session: {}", session.session_id);
        if let Err(e) = session_manager.record_session(session) {
            println!("[WARN] Failed to record remediation session: {}", e);
        }
    }
}
```

**Key Changes:**
- Only record individual session if not part of batch (avoid duplicate sessions)
- Override `session.session_id` with our consistent `session_id` variable
- Logging confirms which session_id is recorded

#### Change 4: Fix remediate_all_policies to use single shared session_id

**Before:**
```rust
fn remediate_all_policies(...) -> Result<Vec<RemediateResult>, String> {
    let results: Vec<RemediateResult> = policies
        .iter()
        .map(|p| {
            // Each call generates its own session_id!
            remediate_policy(app_handle.clone(), p.id.clone(), session_manager.clone())
        })
        .collect();
    
    // Aggregate session with DIFFERENT session_id
    let session = RemediationSession::new(...);  // New session_id generated here!
    session_manager.record_session(session)?;
    
    Ok(results)
}
```

**After:**
```rust
fn remediate_all_policies(...) -> Result<Vec<RemediateResult>, String> {
    // Generate single session_id for entire batch
    let session_id = format!("remediation-{}", chrono::Utc::now().timestamp_millis());
    println!("[DEBUG][remediate_all] Starting batch remediation with session_id: {}", session_id);
    log::info!("[tauri-remediate-all] Batch session: {}", session_id);

    let results: Vec<RemediateResult> = policies
        .iter()
        .map(|p| {
            // Pass shared session_id to all remediations
            remediate_policy_with_session(
                app_handle.clone(),
                p.id.clone(),
                session_manager.clone(),
                Some(session_id.clone())  // SAME session_id for all!
            )
            .unwrap_or_else(|e| RemediateResult { ... })
        })
        .collect();

    // Record aggregated session with SAME session_id
    let mut session = RemediationSession::new(
        affected_policies,
        success_count,
        failure_count,
    );
    
    // Override auto-generated session_id
    session.session_id = session_id.clone();

    println!("[DEBUG][remediate_all] Recording batch session: {} (success={}, failed={})", 
             session.session_id, success_count, failure_count);
    
    session_manager.record_session(session)?;

    Ok(results)
}
```

**Key Changes:**
- Generate `session_id` ONCE at start of batch
- Pass `Some(session_id.clone())` to all `remediate_policy_with_session` calls
- Override aggregated session's auto-generated ID with batch session_id
- All policies in batch share same session_id in SnapshotDB and RemediationSessionManager

## Data Flow After Fix

### Remediate Single Policy (A.1.a.i)

1. **UI**: User clicks "Remediate" on A.1.a.i (PasswordComplexity)
2. **Tauri**: `remediate_policy(policy_id="A.1.a.i")` called
3. **Wrapper**: Calls `remediate_policy_with_session(..., shared_session_id=None)`
4. **Generate Session ID**: `session_id = "remediation-1764280000000"` (timestamp)
5. **SnapshotDB**: `db.create_session("remediation-1764280000000")`
6. **SnapshotDB**: `db.capture_before_change("remediation-1764280000000", policy)`
   - Stores: `session_id="remediation-1764280000000", policy_id="A.1.a.i", type="local_policy", path="PasswordComplexity", previous_value="0"`
7. **Remediate**: Applies policy changes (writes to registry)
8. **RemediationSessionManager**: Records session with **SAME** `session_id="remediation-1764280000000"`

### Remediate Multiple Policies (A.1.a.i + A.1.a.ii)

1. **UI**: User clicks "Remediate All"
2. **Tauri**: `remediate_all_policies()` called
3. **Generate Batch Session ID**: `session_id = "remediation-1764280005000"` (timestamp)
4. **For each policy**:
   - Calls `remediate_policy_with_session(..., shared_session_id=Some("remediation-1764280005000"))`
   - SnapshotDB operations use `"remediation-1764280005000"`
   - Stores snapshots under shared session_id
5. **Aggregate Session**: Records with **SAME** `session_id="remediation-1764280005000"`

### Rollback Flow

1. **UI**: User clicks "Run Rollback"
2. **RollbackStateManager**: Gets last session from RemediationSessionManager
   - Returns: `session_id="remediation-1764280005000"`
3. **Rollback Engine**: `rollback_last_session_with_progress()`
4. **SnapshotDB**: Queries `rollback_log WHERE session_id='remediation-1764280005000'`
   - **NOW FINDS ROWS!** (previously found 0 because session_ids didn't match)
   - Returns: 2 items (A.1.a.i and A.1.a.ii)
5. **Dispatch**: For each item with `type="local_policy"`:
   - Calls `restore_local_policy(item)`
   - Writes previous_value back to registry
6. **Summary**: `ROLLBACK SUMMARY: session_id=remediation-1764280005000, total_items=2, restored=2, failed=0`

## Expected Log Output After Fix

### Remediation Logs

```
[DEBUG][remediate_all] Starting batch remediation with session_id: remediation-1764280005000
[DEBUG][remediate] Using session_id: remediation-1764280005000
[DEBUG][remediate] Created snapshot session: remediation-1764280005000
[DEBUG][snapshot] capture_before_change: policy=A.1.a.i, type=local_policy_set
[DEBUG][snapshot] Resolved local_policy target: PasswordComplexity
[DEBUG][snapshot] Reading local_policy from registry: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\PasswordComplexity
[DEBUG][snapshot] Found local_policy value: PasswordComplexity = 0
[DEBUG][snapshot] Storing local_policy: name=PasswordComplexity, value=0, metadata={"kind":"local_password_policy",...}

[DEBUG][remediate] Using session_id: remediation-1764280005000
[DEBUG][remediate] Session already exists or creation failed: session already exists
[DEBUG][snapshot] capture_before_change: policy=A.1.a.ii, type=local_policy_set
[DEBUG][snapshot] Resolved local_policy target: MinimumPasswordLength
[DEBUG][snapshot] Reading local_policy from registry: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\MinimumPasswordLength
[DEBUG][snapshot] Found local_policy value: MinimumPasswordLength = 0
[DEBUG][snapshot] Storing local_policy: name=MinimumPasswordLength, value=0, metadata={"kind":"local_password_policy",...}

[DEBUG][remediate_all] Recording batch session: remediation-1764280005000 (success=2, failed=0)
[INFO][remediation-session] Recording session: remediation-1764280005000
```

### Rollback Logs

```
[DEBUG][rollback] ============================================
[DEBUG][rollback] Starting USB-aware rollback with progress tracking
[DEBUG][rollback] Database path: C:\ProgramData\NoGap\snapshots.db
[DEBUG][rollback] ============================================
[DEBUG][rollback] Session ID for rollback: remediation-1764280005000
[DEBUG][rollback] Total items to rollback: 2
[DEBUG][rollback] Sample items:
[DEBUG][rollback]   Item 1: id=15, session_id=remediation-1764280005000, policy_id=Some("A.1.a.ii"), type=local_policy, path=MinimumPasswordLength, previous_value=0
[DEBUG][rollback]   Item 2: id=14, session_id=remediation-1764280005000, policy_id=Some("A.1.a.i"), type=local_policy, path=PasswordComplexity, previous_value=0
[DEBUG][rollback] ============ BEGIN ROLLBACK EXECUTION ============

[DEBUG][rollback] [1/2] Processing item id=15 policy_id=Some("A.1.a.ii") type=local_policy path=MinimumPasswordLength
[DEBUG][rollback]   previous_value: 0
[DEBUG][rollback]   metadata: {"kind":"local_password_policy","policy_name":"MinimumPasswordLength","value_type":"DWORD"}
[DEBUG][rollback]   Dispatching to restore_local_policy
[DEBUG][restore_local_policy] Restoring local_policy: MinimumPasswordLength = 0
[DEBUG][restore_local_policy] Writing to registry: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\MinimumPasswordLength = 0
[DEBUG][restore_local_policy] ✅ Restored local_policy MinimumPasswordLength to 0
[DEBUG][rollback]   ✅ SUCCESS: Item 15 restored in 8ms

[DEBUG][rollback] [2/2] Processing item id=14 policy_id=Some("A.1.a.i") type=local_policy path=PasswordComplexity
[DEBUG][rollback]   previous_value: 0
[DEBUG][rollback]   metadata: {"kind":"local_password_policy","policy_name":"PasswordComplexity","value_type":"DWORD"}
[DEBUG][rollback]   Dispatching to restore_local_policy
[DEBUG][restore_local_policy] Restoring local_policy: PasswordComplexity = 0
[DEBUG][restore_local_policy] Writing to registry: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\PasswordComplexity = 0
[DEBUG][restore_local_policy] ✅ Restored local_policy PasswordComplexity to 0
[DEBUG][rollback]   ✅ SUCCESS: Item 14 restored in 6ms

[DEBUG][rollback] ============ ROLLBACK EXECUTION COMPLETE ============
[DEBUG][rollback] ROLLBACK SUMMARY: session_id=remediation-1764280005000, total_items=2, restored=2, failed=0
[INFO][rollback] ✅ Successfully restored 2 items
```

## Database Verification

After remediation, query the database:

```sql
-- Check rollback_sessions table
SELECT session_id, created_at FROM rollback_sessions ORDER BY created_at DESC LIMIT 1;
-- Result: remediation-1764280005000 | 2025-11-28T12:00:05.000Z

-- Check rollback_log entries
SELECT id, session_id, policy_id, target_type, target_path, previous_value, metadata
FROM rollback_log
WHERE session_id = 'remediation-1764280005000';
-- Result:
-- 15 | remediation-1764280005000 | A.1.a.ii | local_policy | MinimumPasswordLength | 0 | {"kind":"local_password_policy",...}
-- 14 | remediation-1764280005000 | A.1.a.i  | local_policy | PasswordComplexity    | 0 | {"kind":"local_password_policy",...}
```

**Key Point**: All rows have **SAME session_id** as stored in RemediationSessionManager!

## Testing Steps

1. **Start Dashboard**:
   ```powershell
   cd "C:\Users\Rajesh\Documents\hardening_tool(Nogap)\NOGap\nogap-workspace\nogap_dashboard"
   npm run tauri dev
   ```

2. **Remediate Policies**:
   - Select A.1.a.i (PasswordComplexity)
   - Select A.1.a.ii (MinimumPasswordLength)
   - Click "Remediate All"

3. **Observe Logs**:
   - Look for: `[DEBUG][remediate_all] Starting batch remediation with session_id: remediation-XXXXXXXXX`
   - Verify: `[DEBUG][remediate] Using session_id: remediation-XXXXXXXXX` (same for all)
   - Verify: `[DEBUG][remediate_all] Recording batch session: remediation-XXXXXXXXX`

4. **Check Database**:
   ```sql
   SELECT session_id, created_at FROM rollback_sessions ORDER BY created_at DESC LIMIT 1;
   SELECT session_id, policy_id, target_type FROM rollback_log WHERE session_id = '<session_id_from_above>';
   ```
   - Should see 2 rows with matching session_id

5. **Click "Run Rollback"**

6. **Verify Rollback Logs**:
   - Look for: `[DEBUG][rollback] Session ID for rollback: remediation-XXXXXXXXX` (matches remediation session_id)
   - Look for: `[DEBUG][rollback] Total items to rollback: 2`
   - Look for: `[DEBUG][rollback] ROLLBACK SUMMARY: ... restored=2, failed=0`

7. **Verify Registry**:
   ```powershell
   Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\Lsa" -Name "PasswordComplexity"
   Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\Lsa" -Name "MinimumPasswordLength"
   ```
   - Values should be restored to original (pre-remediation) values

## Summary of Benefits

✅ **Single Session ID**: One session_id per remediation run, used consistently  
✅ **Correct Rollback**: Rollback finds snapshots because session_ids match  
✅ **Batch Support**: Multiple policies share same session_id  
✅ **Clear Logging**: Session_id logged at every step for debugging  
✅ **Audit Trail**: Complete tracking from remediation → snapshot → rollback  

## Files Modified

| File | Lines Changed | Description |
|------|---------------|-------------|
| `nogap_dashboard/src-tauri/src/lib.rs` | ~80 lines | Split remediate_policy into wrapper + internal function with shared_session_id support; updated remediate_all_policies to use single batch session_id |

## Compilation Status

**✅ Code compiles successfully**

Only warnings (unused imports/methods in unrelated code):
- 2 warnings in nogap_core (unused param_name variables)
- 7 warnings in nogap_dashboard (unused imports, dead code)

No compilation errors blocking deployment.
