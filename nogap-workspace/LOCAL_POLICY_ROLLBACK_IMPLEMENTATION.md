# Local Security Policy Snapshot & Rollback Implementation

## Summary

Implemented comprehensive support for local security policy snapshot capture and rollback to fix the "0 policies rollbacked" issue for `local_policy_set` policies like `A.1.a.i` (PasswordComplexity) and `A.1.a.ii` (MinimumPasswordLength).

## Problem

Previously, when capturing snapshots for `local_policy_set` policies, the system would:
1. Treat the policy name (e.g., "PasswordComplexity") as a registry path
2. Fail validation with "Invalid registry path format"
3. Store `value=NOT_FOUND` and `type=file`
4. During rollback, skip these rows → "0 policies rollbacked"

## Solution

### 1. **New Snapshot Type: `local_policy`**

Added dedicated handling for local security policies separate from file/registry/service types.

**Database Schema**: Rows are now stored with:
- `type = "local_policy"` (not "file")
- `path = <policy_name>` (e.g., "PasswordComplexity", "MinimumPasswordLength")
- `previous_value = <numeric_value>` (e.g., "0", "1")
- `metadata = JSON` with structure:
  ```json
  {
    "kind": "local_password_policy",
    "value_type": "DWORD",
    "policy_name": "PasswordComplexity"
  }
  ```

### 2. **Enhanced Snapshot Capture** (`snapshot.rs`)

#### New Functions:

**`read_local_policy_value(policy_name: &str) -> Result<String>`**
- Reads actual policy values from Windows registry
- Supported policies:
  - `PasswordComplexity` → `HKLM\SYSTEM\CurrentControlSet\Control\Lsa\PasswordComplexity` (DWORD)
  - `MinimumPasswordLength` → `HKLM\SYSTEM\CurrentControlSet\Control\Lsa\MinimumPasswordLength` (DWORD)
- Returns numeric value as string (e.g., "1", "0", "14")
- Falls back to "0" if key/value doesn't exist (instead of NOT_FOUND)

**`log_pre_remediation_state_with_type(...)`**
- New variant that accepts explicit `target_type` and `metadata`
- Bypasses auto-detection for special cases like local_policy
- Used by `capture_before_change` for local_policy_set policies

#### Updated Logic in `capture_before_change()`:

```rust
// NEW: Early detection and special handling for local_policy_set
if remediate_type == "local_policy_set" {
    let policy_name = policy.get("policy_name")?;
    
    // Read actual value from registry
    let current_value = Self::read_local_policy_value(policy_name)?;
    
    // Build proper metadata
    let metadata = json!({
        "kind": "local_password_policy",
        "value_type": "DWORD",
        "policy_name": policy_name
    }).to_string();
    
    // Store with type="local_policy"
    self.log_pre_remediation_state_with_type(
        session_id, policy_id, policy_name,
        &current_value, "local_policy", Some(&metadata)
    )?;
    
    return Ok(()); // Exit early, don't process as file/registry
}

// ... continue with other types (registry_set, service_disable, etc.)
```

#### Updated Type Detection in `log_pre_remediation_state()`:

```rust
// OLD: Everything without path separators defaulted to "file"
let target_type = if starts_with("HKLM\\") { "registry" }
                  else { "file" };  // BAD: catches policy names

// NEW: Explicit detection for local_policy and better file detection
let target_type = if starts_with("HKLM\\") { "registry" }
                  else if starts_with("service:") { "service" }
                  else if starts_with("sysctl:") { "sysctl" }
                  else if starts_with("local_policy:") { "local_policy" }
                  else if contains("\\") || starts_with("/") { "file" }  // Only real paths
                  else { "file" };  // Fallback with warning
```

### 3. **Rollback Support** (`restore_helpers.rs`)

**New Function: `restore_local_policy(item: &LoggedItem) -> Result<()>`**

Windows implementation:
```rust
pub fn restore_local_policy(item: &LoggedItem) -> Result<()> {
    let policy_name = &item.target_path;  // "PasswordComplexity"
    let value_str = String::from_utf8_lossy(item.previous_value?);
    let value_u32 = value_str.parse::<u32>()?;
    
    // Map policy name to registry location
    let (reg_path, reg_value_name) = match policy_name.as_str() {
        "PasswordComplexity" => ("SYSTEM\\CurrentControlSet\\Control\\Lsa", "PasswordComplexity"),
        "MinimumPasswordLength" => ("SYSTEM\\CurrentControlSet\\Control\\Lsa", "MinimumPasswordLength"),
        _ => return Err(anyhow!("Policy '{}' not supported", policy_name)),
    };
    
    // Write to registry
    let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
    let (key, _) = hklm.create_subkey(reg_path)?;
    key.set_value(reg_value_name, &value_u32)?;
    
    log::info!("✅ Restored local security policy: {} = {}", policy_name, value_u32);
    Ok(())
}
```

Non-Windows platforms:
```rust
pub fn restore_local_policy(_item: &LoggedItem) -> Result<()> {
    Err(anyhow!("Local policy rollback not supported on this platform"))
}
```

### 4. **Rollback Engine Integration** (`engine.rs`)

Updated dispatch logic in `rollback_last_session_with_progress()`:

```rust
let result = match item.target_type.as_str() {
    "file" => restore_file(&item),
    "registry" => restore_registry(&item),
    "service" => restore_service(&item),
    "sysctl" => restore_sysctl(&item),
    "local_policy" => restore_local_policy(&item),  // NEW
    _ => Err(anyhow!("Unknown target_type: {}", item.target_type)),
};
```

Added import:
```rust
use crate::restore_helpers::{..., restore_local_policy};
```

## Testing Workflow

### 1. **Remediate Local Policies**

In dashboard UI:
- Select policy `A.1.a.i` (PasswordComplexity)
- Select policy `A.1.a.ii` (MinimumPasswordLength)
- Click "Remediate All"

**Expected Logs**:
```
[DEBUG][snapshot] capture_before_change: policy=A.1.a.i, type=local_policy_set
[DEBUG][snapshot] Resolved local_policy target: PasswordComplexity
[DEBUG][snapshot] Reading local_policy from registry: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\PasswordComplexity
[DEBUG][snapshot] Found local_policy value: PasswordComplexity = 0
[DEBUG][snapshot] Storing local_policy: name=PasswordComplexity, value=0, metadata={"kind":"local_password_policy","value_type":"DWORD","policy_name":"PasswordComplexity"}
[INFO][snapshot] ✅ Captured local_policy snapshot for A.1.a.i

[DEBUG][snapshot] capture_before_change: policy=A.1.a.ii, type=local_policy_set
[DEBUG][snapshot] Resolved local_policy target: MinimumPasswordLength
[DEBUG][snapshot] Reading local_policy from registry: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\MinimumPasswordLength
[DEBUG][snapshot] Found local_policy value: MinimumPasswordLength = 8
[DEBUG][snapshot] Storing local_policy: name=MinimumPasswordLength, value=8, metadata={"kind":"local_password_policy","value_type":"DWORD","policy_name":"MinimumPasswordLength"}
[INFO][snapshot] ✅ Captured local_policy snapshot for A.1.a.ii
```

### 2. **Verify Database Entries**

```powershell
sqlite3 "C:\ProgramData\NoGap\snapshots.db" "SELECT id, policy_id, target_type, target_path, previous_value, metadata FROM rollback_log ORDER BY id DESC LIMIT 5;"
```

**Expected Output**:
```
15|A.1.a.ii|local_policy|MinimumPasswordLength|8|{"kind":"local_password_policy","value_type":"DWORD","policy_name":"MinimumPasswordLength"}
14|A.1.a.i|local_policy|PasswordComplexity|0|{"kind":"local_password_policy","value_type":"DWORD","policy_name":"PasswordComplexity"}
```

**Key Points**:
- ✅ `target_type = "local_policy"` (not "file")
- ✅ `previous_value` contains actual numeric value (not "NOT_FOUND")
- ✅ `metadata` is valid JSON with policy details

### 3. **Run Rollback**

Click "Rollback Last Session" button or run CLI:
```powershell
cd nogap-workspace\nogap_cli
cargo run -- rollback
```

**Expected Logs**:
```
[DEBUG][rollback] ============================================
[DEBUG][rollback] Starting USB-aware rollback with progress tracking
[DEBUG][rollback] Database opened: resolved_path=C:\ProgramData\NoGap\snapshots.db
[DEBUG][snapshot] list_last_session_items: Querying for latest session...
[DEBUG][snapshot] Found latest session: remediation-1764264954885
[DEBUG][snapshot] Loaded 2 items from rollback_log for session remediation-1764264954885
[DEBUG][snapshot]   Item 1: id=15, policy_id=Some("A.1.a.ii"), type=local_policy, path=MinimumPasswordLength
[DEBUG][snapshot]   Item 2: id=14, policy_id=Some("A.1.a.i"), type=local_policy, path=PasswordComplexity
[DEBUG][rollback] Found session remediation-1764264954885 with 2 items
[DEBUG][rollback] ============ BEGIN ROLLBACK EXECUTION ============

[DEBUG][rollback] [1/2] Processing item id=15 policy_id=Some("A.1.a.ii") type=local_policy path=MinimumPasswordLength
[DEBUG][rollback]   previous_value: 8
[DEBUG][rollback]   metadata: {"kind":"local_password_policy","value_type":"DWORD","policy_name":"MinimumPasswordLength"}
[DEBUG][rollback]   Calling restore_local_policy function...
[DEBUG][rollback]   Dispatching to restore_local_policy
[DEBUG][restore_local_policy] Restoring local_policy: MinimumPasswordLength = 8
[DEBUG][restore_local_policy] Writing to registry: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\MinimumPasswordLength = 8
[DEBUG][restore_local_policy] ✅ Restored local_policy MinimumPasswordLength to 8
[DEBUG][rollback]   ✅ SUCCESS: Item 15 restored in 8ms

[DEBUG][rollback] [2/2] Processing item id=14 policy_id=Some("A.1.a.i") type=local_policy path=PasswordComplexity
[DEBUG][rollback]   previous_value: 0
[DEBUG][rollback]   metadata: {"kind":"local_password_policy","value_type":"DWORD","policy_name":"PasswordComplexity"}
[DEBUG][rollback]   Calling restore_local_policy function...
[DEBUG][rollback]   Dispatching to restore_local_policy
[DEBUG][restore_local_policy] Restoring local_policy: PasswordComplexity = 0
[DEBUG][restore_local_policy] Writing to registry: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\PasswordComplexity = 0
[DEBUG][restore_local_policy] ✅ Restored local_policy PasswordComplexity to 0
[DEBUG][rollback]   ✅ SUCCESS: Item 14 restored in 6ms

[DEBUG][rollback] ============ ROLLBACK EXECUTION COMPLETE ============
[DEBUG][rollback] Summary: restored=2, failed=0, total=2
```

**Key Success Indicator**: `restored=2` (not 0!)

### 4. **Verify Registry Restoration**

Check that values were actually written back:

```powershell
# Check PasswordComplexity
Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\Lsa" -Name "PasswordComplexity"

# Check MinimumPasswordLength  
Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\Lsa" -Name "MinimumPasswordLength"
```

Values should match the `previous_value` from the database.

## Code Changes Summary

### Files Modified

| File | Lines Changed | Description |
|------|---------------|-------------|
| `nogap_core/src/snapshot.rs` | ~180 lines | Added `read_local_policy_value()`, `log_pre_remediation_state_with_type()`, updated `capture_before_change()` with early local_policy detection, improved type detection in `log_pre_remediation_state()` |
| `nogap_core/src/restore_helpers.rs` | ~70 lines | Added `restore_local_policy()` for Windows and non-Windows platforms |
| `nogap_core/src/engine.rs` | ~5 lines | Added `local_policy` case to rollback dispatch, added import |

### Key Architectural Changes

1. **Type System**: Added `"local_policy"` as a distinct snapshot type alongside `"registry"`, `"service"`, `"file"`, `"sysctl"`

2. **Metadata Structure**: Local policies now store structured JSON metadata with:
   - `kind`: Policy category
   - `value_type`: Data type (DWORD, String, etc.)
   - `policy_name`: Original policy identifier

3. **Early Branch**: `capture_before_change()` now handles local_policy_set early, bypassing generic path parsing

4. **Registry Mapping**: Direct registry mapping for supported policies:
   - PasswordComplexity → `HKLM\SYSTEM\CurrentControlSet\Control\Lsa\PasswordComplexity`
   - MinimumPasswordLength → `HKLM\SYSTEM\CurrentControlSet\Control\Lsa\MinimumPasswordLength`

## Extension Points

To add support for more local security policies (e.g., LockoutDuration, MaximumPasswordAge):

### 1. Update `read_local_policy_value()` in `snapshot.rs`:

```rust
let value_name = match policy_name {
    "PasswordComplexity" => "PasswordComplexity",
    "MinimumPasswordLength" => "MinimumPasswordLength",
    "MaximumPasswordAge" => "MaximumPasswordAge",  // NEW
    "LockoutDuration" => "LockoutDuration",        // NEW
    _ => return Err(anyhow!("Policy '{}' not supported", policy_name)),
};
```

### 2. Update `restore_local_policy()` in `restore_helpers.rs`:

```rust
let (reg_path, reg_value_name) = match policy_name.as_str() {
    "PasswordComplexity" => ("SYSTEM\\CurrentControlSet\\Control\\Lsa", "PasswordComplexity"),
    "MinimumPasswordLength" => ("SYSTEM\\CurrentControlSet\\Control\\Lsa", "MinimumPasswordLength"),
    "MaximumPasswordAge" => ("SYSTEM\\CurrentControlSet\\Control\\Lsa", "MaximumPasswordAge"),  // NEW
    _ => return Err(anyhow!("Policy '{}' not supported", policy_name)),
};
```

## Notes

- **Windows-Only**: Local policy support currently only implemented for Windows (uses `winreg` crate)
- **Registry Direct Access**: Uses direct registry access for speed and reliability instead of `secedit` export/import
- **Extensible**: Easy to add support for more policies by adding registry path mappings
- **Backward Compatible**: Existing file/registry/service/sysctl rollback continues to work unchanged

## Compilation Status

✅ **Code compiles successfully** with only minor warnings (unused variables/imports)

```
warning: unused variable: `param_name` (in linux.rs)
warning: unused import: `RemediationSession` (in dashboard)
warning: variant `Other` is never constructed (in elev_checks.rs)
```

No compilation errors blocking deployment.
