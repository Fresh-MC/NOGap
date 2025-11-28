# Stage 1 — USB-Aware Snapshot DB Path Resolver

## Status: ✅ COMPLETE

### Overview

Stage 1 implements an intelligent database path resolver that supports USB drive detection with automatic fallback to local storage. The resolver prioritizes environment variable overrides, scans for removable USB drives with marker directories, and falls back to default local paths.

### Implementation

**File Modified:** `nogap_core/src/snapshot.rs`

**New Function Added:**
```rust
pub fn resolve_snapshot_db_path() -> anyhow::Result<PathBuf>
```

### Priority Order

The resolver follows this exact priority:

1. **Environment Variable Override** (`NOGAP_SNAP_DB_PATH`)
   - If set, returns that absolute path
   - Relative paths are converted to absolute
   - No validation of existence required

2. **USB Drive Detection**
   - **Windows:** Uses `GetDriveTypeW()` to detect removable drives (A-Z)
   - **Linux/Mac:** Scans mount points: `/media`, `/run/media`, `/Volumes`
   - Looks for marker directory: `NoGap/rollback/`
   - Tests writability with temporary file
   - If multiple USBs found, chooses alphabetically first
   - Returns: `<USB_ROOT>/NoGap/rollback/snapshots.db`

3. **Default Local Path**
   - **Windows:** `C:\ProgramData\NoGap\snapshots.db`
   - **Linux/Mac:** `/var/lib/nogap/snapshots.db`

### Key Features

✅ **Environment Variable Support**
- `NOGAP_SNAP_DB_PATH` for custom path override
- Handles both absolute and relative paths
- Logs all decisions for debugging

✅ **USB Detection**
- Platform-specific drive enumeration
- Marker directory detection (`NoGap/rollback/`)
- Writability verification
- Alphabetical selection for multiple USBs
- Graceful handling of no USB present

✅ **Comprehensive Logging**
- All decisions logged with emoji indicators
- Path resolution trace
- USB scanning details
- Fallback notifications

✅ **No File Creation**
- Only resolves paths, doesn't create files
- Allows pre-flight path determination
- Enables external directory setup

### USB Marker Setup

To use a USB drive for snapshots:

1. Insert USB drive
2. Create marker directory structure:
   ```
   <USB_DRIVE>/
   └── NoGap/
       └── rollback/
   ```
3. Ensure USB is writable
4. Run application - database will be auto-detected

**Windows Example:**
```powershell
# If USB is E:
mkdir E:\NoGap\rollback
```

**Linux Example:**
```bash
# If USB mounted at /media/username/USBDRIVE
mkdir -p /media/username/USBDRIVE/NoGap/rollback
```

### Environment Variable Usage

**Windows PowerShell:**
```powershell
$env:NOGAP_SNAP_DB_PATH = "C:\CustomPath\snapshots.db"
cargo run --example usb_db_path_demo
```

**Linux/Mac Bash:**
```bash
export NOGAP_SNAP_DB_PATH="/custom/path/snapshots.db"
cargo run --example usb_db_path_demo
```

**Windows CMD:**
```cmd
set NOGAP_SNAP_DB_PATH=C:\CustomPath\snapshots.db
cargo run --example usb_db_path_demo
```

### Unit Tests

**5 comprehensive tests added:**

1. **`test_resolve_snapshot_db_path_env_override`**
   - Verifies environment variable takes priority
   - Tests Windows and Unix paths
   - Confirms path contains expected filename

2. **`test_resolve_snapshot_db_path_env_relative_becomes_absolute`**
   - Ensures relative env paths become absolute
   - Verifies `is_absolute()` returns true
   - Tests path resolution logic

3. **`test_resolve_snapshot_db_path_fallback_no_usb`**
   - Tests default fallback when no USB/env var
   - Platform-specific validation:
     - Windows: `C:\ProgramData\NoGap\snapshots.db`
     - Linux: `/var/lib/nogap/snapshots.db`

4. **`test_resolve_snapshot_db_path_usb_marker_simulation`**
   - Creates temporary USB-like structure
   - Verifies marker directory detection
   - Tests expected path construction

5. **`test_resolve_snapshot_db_path_missing_db_file_returns_path`**
   - Confirms path returned even if file doesn't exist
   - Tests pre-creation path resolution
   - Validates path accuracy

**Platform-Specific Tests:**

6. **`test_detect_usb_snapshot_path_no_drives`** (Windows)
   - Tests USB detection with no removable drives
   - Verifies graceful None return

7. **`test_detect_usb_snapshot_path_no_mount_points`** (Linux/Mac)
   - Tests mount point scanning with no USBs
   - Verifies graceful None return

### Test Results

```
running 5 tests
test snapshot::tests::test_resolve_snapshot_db_path_env_override ... ok
test snapshot::tests::test_resolve_snapshot_db_path_env_relative_becomes_absolute ... ok
test snapshot::tests::test_resolve_snapshot_db_path_fallback_no_usb ... ok
test snapshot::tests::test_resolve_snapshot_db_path_missing_db_file_returns_path ... ok
test snapshot::tests::test_resolve_snapshot_db_path_usb_marker_simulation ... ok

test result: ok. 5 passed; 0 failed; 0 ignored
```

**Full test suite:** All 16 snapshot tests pass ✅

### Example Usage

**Created:** `nogap_core/examples/usb_db_path_demo.rs`

Run the demo:
```powershell
cargo run --example usb_db_path_demo
```

**Sample Output:**
```
╔════════════════════════════════════════════════════════════╗
║     USB-Aware Snapshot DB Path Resolver Demo              ║
╚════════════════════════════════════════════════════════════╝

🔍 Checking environment variable NOGAP_SNAP_DB_PATH...
   ℹ️  Not set

🔍 Resolving snapshot database path...

✅ Resolved database path:
   📁 C:\ProgramData\NoGap\snapshots.db

   ✅ Database file exists
   📊 Size: 20480 bytes (20.00 KB)

   📂 Parent directory: C:\ProgramData\NoGap
   ✅ Parent directory exists

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Priority Order:
  1️⃣  Environment variable: NOGAP_SNAP_DB_PATH
  2️⃣  USB drive with marker: <USB>/NoGap/rollback/snapshots.db
  3️⃣  Default local path:
     Windows: C:\ProgramData\NoGap\snapshots.db
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

### Code Example

```rust
use nogap_core::snapshot::resolve_snapshot_db_path;

fn main() -> anyhow::Result<()> {
    // Resolve database path (priority: env var → USB → default)
    let db_path = resolve_snapshot_db_path()?;
    
    println!("Database will be stored at: {}", db_path.display());
    
    // Use the path to open database
    // (file will be created if it doesn't exist)
    let conn = rusqlite::Connection::open(&db_path)?;
    
    Ok(())
}
```

### Logging Output Examples

**Environment Variable Override:**
```
🔧 [resolve_snapshot_db_path] Using environment variable NOGAP_SNAP_DB_PATH: C:\CustomPath\snapshots.db
```

**USB Detection (Windows):**
```
🔍 [resolve_snapshot_db_path] No NOGAP_SNAP_DB_PATH env var, scanning for USB drives...
🔍 [detect_usb_snapshot_path] Scanning Windows drives for removable USB...
🔍 [detect_usb_snapshot_path] Found removable drive: E:\
   ✅ Found marker directory: E:\NoGap\rollback
   ✅ Drive is writable
✅ [detect_usb_snapshot_path] Selected USB path (alphabetically first): E:\NoGap\rollback\snapshots.db
✅ [resolve_snapshot_db_path] Found USB marker, using USB path: E:\NoGap\rollback\snapshots.db
```

**USB Detection (Linux):**
```
🔍 [detect_usb_snapshot_path] Scanning Linux/Mac mount points for removable USB...
🔍 [detect_usb_snapshot_path] Scanning mount root: /media
   🔍 Checking mount point: /media/username/USBDRIVE
      ✅ Found marker directory: /media/username/USBDRIVE/NoGap/rollback
      ✅ Mount point is writable
✅ [detect_usb_snapshot_path] Selected USB path (alphabetically first): /media/username/USBDRIVE/NoGap/rollback/snapshots.db
```

**Fallback:**
```
🔍 [resolve_snapshot_db_path] No NOGAP_SNAP_DB_PATH env var, scanning for USB drives...
ℹ️ [detect_usb_snapshot_path] No USB drives with marker found
📂 [resolve_snapshot_db_path] No USB found, falling back to default local path: C:\ProgramData\NoGap\snapshots.db
```

### Platform-Specific Implementation

#### Windows (`#[cfg(windows)]`)
- Uses `winapi::um::fileapi::GetDriveTypeW()`
- Checks drive type == 2 (DRIVE_REMOVABLE)
- Scans drive letters A-Z
- Converts paths to wide strings for Windows API

#### Linux/Mac (`#[cfg(not(windows))]`)
- Scans standard mount points:
  - `/media` (Ubuntu, Debian)
  - `/run/media` (Fedora, RHEL)
  - `/Volumes` (macOS)
- Iterates subdirectories of mount points
- Uses `std::fs::read_dir()` for directory traversal

### Constraints Followed

✅ **Modified only `nogap_core/src/snapshot.rs`**
- No changes to other modules
- No frontend modifications
- No engine changes

✅ **Function signature as specified:**
```rust
pub fn resolve_snapshot_db_path() -> anyhow::Result<PathBuf>
```

✅ **Priority order exactly as specified:**
1. `NOGAP_SNAP_DB_PATH` environment variable
2. USB with `NoGap/rollback/` marker
3. Default local path

✅ **USB detection requirements met:**
- Windows: `GetDriveTypeW()` for removable detection
- Linux/Mac: `/media`, `/run/media`, `/Volumes` scanning
- Marker directory: `NoGap/rollback/`
- Alphabetically first selection
- Writability check

✅ **No file creation:**
- Only resolves paths
- Doesn't open or create DB files
- Suitable for pre-flight checks

✅ **Comprehensive logging:**
- All decision points logged
- Emoji indicators for readability
- Detailed USB scanning trace

✅ **Unit tests provided:**
- 5 main tests + 2 platform-specific
- Environment variable override
- USB marker detection
- Missing DB file handling
- Fallback validation

### Build Verification

```powershell
# Core library builds
cargo build -p nogap_core
# Output: Finished in 2.04s ✅

# Tests pass
cargo test -p nogap_core --lib resolve_snapshot_db_path
# Output: test result: ok. 5 passed; 0 failed ✅

# Example builds
cargo build --example usb_db_path_demo
# Output: Finished in 25.55s ✅

# Full test suite passes
cargo test -p nogap_core --lib snapshot
# Output: test result: ok. 16 passed; 0 failed ✅
```

### No Breaking Changes

✅ Existing `get_db_path()` function **unchanged**
✅ All existing tests still pass
✅ No modifications to other modules
✅ Frontend untouched
✅ Engine untouched

### Dependencies

**No new dependencies required** - uses existing:
- `winapi` (already present for Windows)
- `anyhow` (already present)
- `std::fs`, `std::env`, `std::path` (standard library)

### Future Integration (Next Stages)

Stage 1 provides the foundation for:
- Stage 2: Modify existing DB functions to use new resolver
- Stage 3: Frontend integration for USB status display
- Stage 4: Automatic USB detection on insert
- Stage 5: Migration tools for moving DBs between locations

### Documentation

Files created:
1. `nogap_core/examples/usb_db_path_demo.rs` - Interactive demo
2. `STAGE1_USB_DB_PATH_SUMMARY.md` - This comprehensive guide

### Commit Message

```
feat(snapshot): Add USB-aware database path resolver

Implements resolve_snapshot_db_path() with intelligent path resolution:

Priority order:
1. NOGAP_SNAP_DB_PATH environment variable
2. USB drives with NoGap/rollback/ marker
3. Default local path (C:\ProgramData\NoGap\snapshots.db)

Features:
- Platform-specific USB detection (Windows/Linux/Mac)
- Writability verification
- Alphabetical USB selection
- Comprehensive logging
- No file creation (path-only resolution)

Testing:
- 5 unit tests covering all scenarios
- Platform-specific tests (Windows/Linux)
- Example demo application

All existing tests pass. No breaking changes.
```

---

**Stage 1 Implementation:** ✅ COMPLETE  
**Date:** 2025-11-27  
**Modified Files:** 1 (nogap_core/src/snapshot.rs)  
**New Files:** 2 (usb_db_path_demo.rs, this documentation)  
**Tests Added:** 7 (5 main + 2 platform-specific)  
**All Tests Passing:** ✅ 16/16 snapshot tests pass
