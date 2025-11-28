# Tauri Rollback API Documentation

## Overview

This document describes the Tauri backend API for USB-aware rollback operations integrated with the NoGap dashboard. The API exposes three commands that provide database status inspection, rollback initiation, and cancellation capabilities.

**Status**: Beta - Core functionality implemented, event emission pending Tauri v2 API verification.

**Last Updated**: November 27, 2025

---

## Architecture

### Backend Components

1. **`rollback_state.rs`** - State management and types
   - `RollbackStateManager`: Global state for ticket tracking and cancellation
   - `DbStatus`, `RollbackStartAck`: Response types
   - `RollbackProgress`, `RollbackOutcome`, `RollbackDetail`: Event payload types (future)

2. **`rollback_commands.rs`** - Tauri commands
   - `get_snapshot_db_status()`: Database inspection
   - `start_rollback()`: Initiate rollback in background thread
   - `cancel_rollback()`: Request cooperative cancellation

3. **Integration with nogap_core**
   - Uses `nogap_core::snapshot::SnapshotDB::open_resolved()` for USB-aware database access
   - Uses `nogap_core::engine::rollback_last_session_resolved()` for rollback execution
   - Honors all environment variables from Stages 1-3

---

## Commands

### 1. get_snapshot_db_status

**Description**: Retrieves status information about the snapshot database including USB migration details.

**Signature**:
```rust
#[tauri::command]
pub fn get_snapshot_db_status() -> Result<DbStatus, String>
```

**Parameters**: None

**Returns**: `DbStatus` object

```typescript
interface DbStatus {
  resolved_path: string;      // Full path to database (e.g., "E:\\NoGap\\snapshots.db")
  was_migrated: boolean;       // True if database was migrated during open
  migration_source: string | null;  // Source path if migrated (e.g., "C:\\ProgramData\\NoGap\\snapshots.db")
  writable: boolean;           // Whether database location is writable
  size_bytes: number | null;   // Database file size in bytes
}
```

**Errors**:
- `"Failed to open snapshot database: ..."` - Database open failure
- `"Failed to resolve path: ..."` - Path resolution failure

**Usage Example** (TypeScript/JavaScript):
```typescript
import { invoke } from '@tauri-apps/api/core';

async function checkDatabaseStatus() {
  try {
    const status: DbStatus = await invoke('get_snapshot_db_status');
    
    console.log(`Database path: ${status.resolved_path}`);
    console.log(`Migrated: ${status.was_migrated}`);
    
    if (status.was_migrated) {
      console.log(`  From: ${status.migration_source}`);
    }
    
    console.log(`Writable: ${status.writable}`);
    console.log(`Size: ${status.size_bytes} bytes`);
    
  } catch (error) {
    console.error('Failed to get database status:', error);
  }
}
```

**Environment Variables** (honored):
- `NOGAP_SNAP_DB_PATH`: Override database location
- `NOGAP_SNAP_DB_MIGRATE=1`: Enable migration from local to USB

**Logging**: All operations logged at `[INFO][tauri-rollback]` level

---

### 2. start_rollback

**Description**: Initiates a USB-aware rollback operation in a background thread. Returns immediately with a ticket ID for tracking.

**Signature**:
```rust
#[tauri::command]
pub fn start_rollback(
    resolved_only: bool,
    state: State<'_, RollbackStateManager>,
    app_handle: AppHandle,
) -> Result<RollbackStartAck, String>
```

**Parameters**:
- `resolved_only` (boolean): If `true`, uses USB-aware rollback (`rollback_last_session_resolved`). If `false`, returns error (non-USB rollback not yet implemented in Tauri backend).

**Returns**: `RollbackStartAck` object

```typescript
interface RollbackStartAck {
  ticket_id: string;          // Unique ticket (e.g., "rollback-1732747200000")
  timestamp: string;           // ISO 8601 timestamp (e.g., "2025-11-27T19:00:00Z")
  message: string;             // Success message
}
```

**Errors**:
- `"Administrator privileges required for rollback operations"` - Not running as admin (Windows only)
- `"A rollback operation is already in progress. Only one concurrent rollback is allowed."` - Rate limit exceeded
- `"Failed to create ticket: ..."` - Ticket creation failure

**Usage Example** (TypeScript/JavaScript):
```typescript
import { invoke } from '@tauri-apps/api/core';

async function initiateRollback() {
  try {
    const ack: RollbackStartAck = await invoke('start_rollback', {
      resolvedOnly: true  // Use USB-aware rollback
    });
    
    console.log(`Rollback initiated successfully!`);
    console.log(`Ticket ID: ${ack.ticket_id}`);
    console.log(`Started at: ${ack.timestamp}`);
    console.log(ack.message);
    
    // TODO: Listen for rollback-complete event (pending API verification)
    
  } catch (error) {
    console.error('Failed to start rollback:', error);
  }
}
```

**Security**:
- **Windows**: Requires administrator privileges (checked via `is_elevated()`)
- **Linux/Unix**: No special privilege check (TODO: add root/sudo check)
- **Rate Limiting**: Maximum one concurrent rollback operation
- **RBAC**: Admin-only enforcement (extensible for future role-based access)

**Background Processing**:
- Spawns `std::thread` for rollback execution
- Calls `rollback_last_session_resolved()` from nogap_core
- Logs all outcomes at `[INFO][tauri-rollback]` level
- TODO: Emit `rollback-progress` events per item (pending Tauri v2 API)
- TODO: Emit `rollback-complete` event with final outcome (pending Tauri v2 API)

**Environment Variables** (honored):
- `NOGAP_SNAP_DB_PATH`: Database location
- `NOGAP_SNAP_DB_MIGRATE=1`: Enable USB migration
- `NOGAP_SNAP_DB_DELETE_SOURCE=1`: Delete local database after successful migration

---

### 3. cancel_rollback

**Description**: Requests cooperative cancellation of an in-progress rollback operation.

**Signature**:
```rust
#[tauri::command]
pub fn cancel_rollback(
    ticket_id: String,
    state: State<'_, RollbackStateManager>,
) -> Result<String, String>
```

**Parameters**:
- `ticket_id` (string): Ticket ID returned from `start_rollback`

**Returns**: Success message (string)

**Errors**:
- `"Invalid ticket ID format"` - Ticket ID contains invalid characters (must be alphanumeric with dashes)
- `"Ticket not found: ..."` - Ticket ID doesn't exist
- Lock errors (rare)

**Usage Example** (TypeScript/JavaScript):
```typescript
import { invoke } from '@tauri-apps/api/core';

async function cancelRollback(ticketId: string) {
  try {
    const message: string = await invoke('cancel_rollback', {
      ticketId: ticketId
    });
    
    console.log(message);
    // Example: "Cancellation requested for ticket rollback-1732747200000. Background thread will stop cooperatively."
    
  } catch (error) {
    console.error('Failed to cancel rollback:', error);
  }
}
```

**Cancellation Behavior**:
- **Cooperative**: Background thread checks cancellation flag periodically
- **Non-Forceful**: Does not terminate thread immediately
- **TODO**: Current implementation has lifetime constraints preventing state access in background thread
- **Future**: Thread will check `state.is_cancelled(ticket_id)` between items

**Validation**:
- Ticket ID must match pattern: `[a-zA-Z0-9-]+`
- Invalid characters return error immediately

---

## Event Payloads (Future)

### rollback-progress

**Status**: TODO - Pending Tauri v2 event emission API verification

**Payload**:
```typescript
interface RollbackProgress {
  ticket_id: string;          // Ticket this progress belongs to
  item_id: number;            // Database item ID being processed
  status: "processing" | "success" | "failed";
  message: string;            // Progress message or error description
}
```

**Usage Example**:
```typescript
import { listen } from '@tauri-apps/api/event';

const unlisten = await listen('rollback-progress', (event) => {
  const progress: RollbackProgress = event.payload;
  console.log(`[${progress.ticket_id}] Item ${progress.item_id}: ${progress.status}`);
  console.log(`  Message: ${progress.message}`);
});

// Later: unlisten();
```

### rollback-complete

**Status**: TODO - Pending Tauri v2 event emission API verification

**Payload**:
```typescript
interface RollbackOutcome {
  ticket_id: string;          // Ticket this outcome belongs to
  restored: number;           // Total items restored successfully
  failed: number;             // Total items that failed
  details: RollbackDetail[];  // Per-item results
}

interface RollbackDetail {
  id: number;                 // Item ID from database
  target_type: string;        // "file", "registry", "service", "sysctl"
  target_path: string;        // Path being restored
  status: "OK" | "FAILED";    // Result status
  error: string | null;       // Error message if FAILED
}
```

**Usage Example**:
```typescript
import { listen } from '@tauri-apps/api/event';

const unlisten = await listen('rollback-complete', (event) => {
  const outcome: RollbackOutcome = event.payload;
  
  console.log(`Rollback ${outcome.ticket_id} completed!`);
  console.log(`  Restored: ${outcome.restored}`);
  console.log(`  Failed: ${outcome.failed}`);
  
  for (const detail of outcome.details) {
    if (detail.status === 'OK') {
      console.log(`  ✓ ${detail.target_type}: ${detail.target_path}`);
    } else {
      console.log(`  ✗ ${detail.target_type}: ${detail.target_path}`);
      console.log(`    Error: ${detail.error}`);
    }
  }
});
```

---

## Integration with Stage 3 Rollback

The Tauri commands integrate seamlessly with Stage 3's USB-aware rollback implementation:

### USB-Aware Path Resolution (Stage 1)
- Uses `nogap_core::snapshot::resolve_snapshot_db_path()`
- Priority order: USB drive (E:\NoGap), environment variable, local default

### Database Migration (Stage 2)
- `SnapshotDB::open_resolved()` migrates database from local to USB when `NOGAP_SNAP_DB_MIGRATE=1`
- Atomic copy with verification and fallback

### Rollback Orchestration (Stage 3)
- `rollback_last_session_resolved()` performs full rollback with:
  - Transaction wrapping for atomicity
  - Per-item restoration (file, registry, service, sysctl)
  - Source database deletion with triple-layer safety (`NOGAP_SNAP_DB_DELETE_SOURCE=1`)
  - Comprehensive logging

---

## Security Considerations

### 1. Administrator Privileges
- **Windows**: `start_rollback` checks `is_elevated()` - returns error if not admin
- **Rationale**: Rollback operations modify system files, registry, and services
- **Future**: Add Linux root/sudo check

### 2. Rate Limiting
- **Enforcement**: `RollbackStateManager.create_ticket()` allows only one concurrent rollback
- **Behavior**: Second `start_rollback` call returns error until first completes
- **Rationale**: Prevents resource exhaustion and conflicting modifications

### 3. Input Validation
- **Ticket IDs**: Alphanumeric with dashes only (`[a-zA-Z0-9-]+`)
- **Path Validation**: Handled by nogap_core (automatic resolution)

### 4. RBAC (Future Extension)
- Current: Admin-only enforcement
- Future: Role-based access control for different privilege levels
- Extension point: Check user role before command execution

### 5. Audit Logging
- All operations logged at `[INFO][tauri-rollback]` level
- Includes: Command invocation, privilege checks, ticket creation, rollback progress, errors
- Log format: `[INFO][tauri-rollback] <message>`

---

## Environment Variables

### From Stage 1 (USB Path Resolution)
- **`NOGAP_SNAP_DB_PATH`**: Override database location
  - Example: `NOGAP_SNAP_DB_PATH=D:\Backups\snapshots.db`
  - Used by: `get_snapshot_db_status`, `start_rollback`

### From Stage 2 (Database Migration)
- **`NOGAP_SNAP_DB_MIGRATE=1`**: Enable automatic migration from local to USB
  - Used by: `get_snapshot_db_status` (reports migration status), `start_rollback` (triggers migration)
  - Atomic copy with verification

### From Stage 3 (Source Deletion)
- **`NOGAP_SNAP_DB_DELETE_SOURCE=1`**: Delete local database after successful USB migration
  - Triple-layer safety: environment check + migration success + atomic deletion
  - Used by: `start_rollback` (via `rollback_last_session_resolved`)

---

## Testing

### Unit Tests
- **`rollback_state.rs`**: 5 unit tests covering:
  - Ticket creation
  - Concurrent rollback limit
  - Cancellation flow
  - Invalid ticket handling
  - Active count tracking

- **`rollback_commands.rs`**: 2 unit tests covering:
  - Command signature verification
  - Ticket ID validation patterns

### Integration Tests
- **Status**: Planned (Task 7)
- **Location**: `nogap_dashboard/src-tauri/tests/rollback_tauri.rs`
- **Coverage**: Database status with mocks, rollback with fixtures, cancellation, admin rejection, rate limiting

### Manual Testing
1. **Database Status**:
   ```bash
   # From Tauri dev console:
   await invoke('get_snapshot_db_status')
   ```

2. **Rollback Initiation**:
   ```bash
   # Requires admin privileges:
   await invoke('start_rollback', { resolvedOnly: true })
   ```

3. **Cancellation**:
   ```bash
   await invoke('cancel_rollback', { ticketId: 'rollback-1732747200000' })
   ```

---

## Known Limitations & TODOs

### 1. Event Emission (High Priority)
- **Status**: Pending Tauri v2 API verification
- **Issue**: `app_handle.emit()` method not found - need to verify Tauri v2 Manager trait usage
- **Workaround**: All events logged to console with `[INFO][tauri-rollback]` prefix
- **TODO**: Implement `rollback-progress` and `rollback-complete` event emission

### 2. Cooperative Cancellation (Medium Priority)
- **Status**: Design constraint
- **Issue**: Background thread cannot access `State<RollbackStateManager>` due to lifetime constraints
- **Workaround**: Cancellation flag set in state, but thread doesn't check it
- **TODO**: Pass `Arc<RollbackStateManager>` directly to thread or use channel-based signaling

### 3. Non-USB Rollback (Low Priority)
- **Status**: Not implemented
- **Issue**: `start_rollback` with `resolved_only=false` returns error
- **TODO**: Add fallback to `rollback_last_session()` for non-USB scenarios

### 4. Linux Privilege Check (Medium Priority)
- **Status**: Not implemented
- **Issue**: No root/sudo check on Linux systems
- **TODO**: Add Linux-specific privilege verification similar to Windows

### 5. Integration Tests (High Priority)
- **Status**: Planned
- **Issue**: Windows DLL linking prevents simple unit testing with Tauri types
- **TODO**: Create comprehensive integration tests with mocks

---

## Examples

See companion files:
- **Stage 3 Examples**: `nogap_core/examples/rollback_usb_emulator.rs` - Demonstrates core rollback functionality
- **Tauri Example** (TODO): `nogap_dashboard/examples/tauri_rollback_cli.rs` - Will demonstrate command usage

---

## Changelog

### November 27, 2025 - Initial Implementation
- Created `rollback_state.rs` (253 lines) with state management and types
- Created `rollback_commands.rs` (230+ lines) with 3 Tauri commands
- Integrated commands into `lib.rs` with `.manage()` and `.invoke_handler()`
- Added chrono dependency for timestamp generation
- Implemented admin privilege checking (Windows)
- Implemented rate limiting (one concurrent rollback)
- Added comprehensive logging
- Documented TODOs for event emission and cooperative cancellation

---

## Support

For issues or questions:
1. Check logs at `[INFO][tauri-rollback]` level
2. Verify environment variables are set correctly
3. Ensure administrator privileges on Windows
4. Review Stage 1-3 documentation for core rollback behavior
5. See `STAGE3_QUICK_REFERENCE.md` for USB-aware rollback details

---

**End of Documentation**
