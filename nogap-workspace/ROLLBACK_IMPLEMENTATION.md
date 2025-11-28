# Rollback (Undo) Backend Implementation

## Overview

This document describes the snapshot-before-write rollback system implemented for the NOGap security hardening tool. The system captures the state of system targets (registry keys, files, sysctl parameters, services) before remediation and provides the ability to restore them to their previous state.

## Architecture

### Components

1. **SnapshotDB** (`nogap_core/src/snapshot.rs`)
   - SQLite-based rollback database
   - Stores pre-remediation state with session tracking
   - Table: `rollback_log` with columns:
     - `id`: INTEGER PRIMARY KEY AUTOINCREMENT
     - `session_id`: TEXT NOT NULL (UUID v4)
     - `policy_id`: TEXT (policy identifier like "A.1.a.i")
     - `target_path`: TEXT NOT NULL (full path to target)
     - `previous_value`: TEXT (value before change or "NOT_FOUND")
     - `timestamp`: DATETIME NOT NULL (ISO 8601 format)

2. **Platform Helper Functions**
   - **Windows** (`nogap_core/src/platforms/windows.rs`):
     - `read_current_value()`: Reads registry values or service status
     - `write_target()`: Writes to registry or controls services
     - `delete_target()`: Deletes registry values
   
   - **Linux** (`nogap_core/src/platforms/linux.rs`):
     - `read_current_value()`: Reads file content or sysctl parameters
     - `write_target()`: Writes files or sets sysctl values
     - `delete_target()`: Deletes files

3. **Engine Integration** (`nogap_core/src/engine.rs`)
   - New function: `remediate_with_rollback()`
   - Generates session ID for each remediation batch
   - Logs pre-remediation state before applying changes
   - Maintains backward compatibility with original `remediate()`

4. **Tauri Command** (`nogap_dashboard/src-tauri/src/lib.rs`)
   - `perform_rollback()`: Invokable from frontend
   - Accepts optional workspace path parameter
   - Returns success/failure message

## Workflow

### Remediation with Rollback Logging

```
1. User initiates remediation from dashboard
2. Backend calls remediate_with_rollback()
3. System generates unique session_id (UUID v4)
4. For each policy:
   a. Read current value of target
   b. Log to rollback_log (session_id, policy_id, target_path, previous_value)
   c. Apply remediation
   d. Continue to next policy
5. All changes logged with same session_id
```

### Rollback Process

```
1. User clicks "Rollback Last Change" button
2. Frontend invokes perform_rollback()
3. Backend opens snapshots.db
4. Finds latest session_id by timestamp
5. Loads all changes for that session (in reverse order)
6. For each logged entry:
   a. If previous_value == "NOT_FOUND": delete target
   b. Otherwise: restore target to previous_value
7. Returns success message or error
```

## API Reference

### SnapshotDB

```rust
use nogap_core::snapshot::SnapshotDB;

// Open or create database
let db = SnapshotDB::open("snapshots.db")?;

// Generate session ID
let session_id = SnapshotDB::new_session_id();

// Log pre-remediation state
db.log_pre_remediation_state(
    &session_id,
    "A.1.a.i",
    "HKLM\\SYSTEM\\CurrentControlSet\\Services\\LanmanServer\\Parameters\\NullSessionShares",
    "0"
)?;

// Rollback last session
db.rollback_last_session()?;
```

### Tauri Command

```javascript
// Frontend JavaScript
import { invoke } from '@tauri-apps/api/tauri';

// Perform rollback
try {
    const result = await invoke('perform_rollback', {
        workspacePath: null  // or specify path
    });
    console.log(result);  // "Rollback completed successfully"
} catch (error) {
    console.error('Rollback failed:', error);
}
```

## Target Path Formats

### Windows
- **Registry**: `HKLM\\Path\\To\\Key\\ValueName`
- **Service**: `service:ServiceName`

### Linux
- **File**: `/path/to/file`
- **Sysctl**: `sysctl:kernel.parameter.name`

## Database Schema

```sql
CREATE TABLE rollback_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    policy_id TEXT,
    target_path TEXT NOT NULL,
    previous_value TEXT,
    timestamp DATETIME NOT NULL
);

CREATE INDEX idx_session_id ON rollback_log(session_id);
```

## Testing

### Manual Testing

1. **Query Database**:
   ```bash
   sqlite3 snapshots.db "SELECT session_id, policy_id, target_path, previous_value, timestamp FROM rollback_log ORDER BY timestamp DESC LIMIT 20;"
   ```

2. **Test Remediation with Rollback**:
   ```bash
   # Run dashboard
   cd nogap_dashboard
   npm run tauri dev
   
   # Remediate a policy
   # Check snapshots.db for logged entries
   # Click "Rollback Last Change"
   # Verify target restored
   ```

3. **Integration Test**:
   ```rust
   #[test]
   fn test_rollback_workflow() {
       use tempfile::NamedTempFile;
       use nogap_core::snapshot::SnapshotDB;
       
       let temp_file = NamedTempFile::new().unwrap();
       let db = SnapshotDB::open(temp_file.path()).unwrap();
       
       // Log fake pre-state
       let session_id = SnapshotDB::new_session_id();
       db.log_pre_remediation_state(
           &session_id,
           "TEST.1",
           "/tmp/test_file",
           "original_content"
       ).unwrap();
       
       // Simulate change (write new content to file)
       std::fs::write("/tmp/test_file", "new_content").unwrap();
       
       // Rollback
       db.rollback_last_session().unwrap();
       
       // Verify restoration
       let content = std::fs::read_to_string("/tmp/test_file").unwrap();
       assert_eq!(content, "original_content");
   }
   ```

## Implementation Status

### ✅ Completed
- [x] Added dependencies (uuid, chrono, anyhow) to nogap_core/Cargo.toml
- [x] Created SnapshotDB struct with rollback_log table
- [x] Implemented session management with UUID v4
- [x] Implemented log_pre_remediation_state()
- [x] Implemented rollback_last_session()
- [x] Added Windows platform helpers (read/write/delete)
- [x] Added Linux platform helpers (read/write/delete)
- [x] Created remediate_with_rollback() in engine.rs
- [x] Added Tauri perform_rollback command
- [x] Registered command in dashboard

### ⚠️ Remaining Issues
- [ ] Fix type compatibility issues between Box<dyn Error> and anyhow::Error in engine.rs
- [ ] Fix unused variable warnings in linux.rs (param_name)
- [ ] Add sysctl target path extraction (currently returns None)
- [ ] Wire frontend button to invoke perform_rollback
- [ ] Create integration tests for rollback workflow
- [ ] Test on actual Windows and Linux systems

## Known Limitations

1. **Sysctl Target Paths**: The `extract_target_path()` function doesn't yet extract sysctl parameter names from policies. This needs policy struct enhancement or metadata parsing.

2. **Error Handling**: There's a type mismatch between `Result<T, Box<dyn Error>>` used in engine.rs and anyhow's `Result<T>`. Need to convert appropriately.

3. **Service Deletion**: Services cannot be deleted via rollback (only stopped/disabled). This is by design but should be documented to users.

4. **File Permissions**: Rollback restores content but doesn't currently restore file permissions/ownership.

## Security Considerations

1. **Database Access**: snapshots.db should be protected with appropriate file permissions (admin/root only)
2. **Session IDs**: Using UUID v4 provides sufficient uniqueness and unpredictability
3. **Audit Trail**: All rollback operations are logged via log::info for security auditing
4. **Privilege Escalation**: Rollback operations require the same privileges as remediations (admin on Windows, root on Linux)

## Future Enhancements

1. **Selective Rollback**: Allow rollback of individual policies within a session
2. **Rollback History**: Track which sessions have been rolled back to prevent double-rollback
3. **Diff View**: Show before/after comparison before performing rollback
4. **File Permissions**: Capture and restore file mode/ownership on Linux
5. **Configuration**: Allow configuring rollback database path and retention policy
6. **Validation**: Add integrity checks to verify successful rollback
7. **UI Improvements**: Add rollback confirmation dialog with details of what will be restored

## References

- USB-First Loader Implementation: `USB_FIRST_LOADER_IMPLEMENTATION.md`
- Policy Format: `nogap_core/policies.yaml`
- Dashboard UI: `nogap_dashboard/src/index.html`
