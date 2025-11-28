# Stage 7 — Windows Registry & Service Rollback Testing Guide

⚠️ **WARNING: This stage touches Windows registry keys. Run only on a test machine or inside a VM. Do not run on production systems. Administrator privileges are required.**

## Overview

Stage 7 implements safe, repeatable verification of registry and service-config rollback on Windows. All operations use **test-only** registry keys under the `TestNoGap_*` namespace and do NOT interact with real Windows services.

### Safety Guarantees

✅ **SAFE:**
- Creates registry keys under `TestNoGap_*` namespace only
- Uses database rollback entries only
- Tests restoration of registry values (DWORD, SZ)
- All test data is cleaned up automatically

❌ **NOT ALLOWED:**
- Calling `sc.exe` to create/start/stop real services
- Modifying system-critical service configurations
- Touching services in the deny-list (see below)
- Running on production machines

## Critical Service Deny-List

The following services are **PROHIBITED** and will cause the injector to exit with an error:

```
wuauserv, TermService, RemoteRegistry, RpcSs, WinRM, TrustedInstaller, Dhcp,
BITS, EventLog, PlugPlay, Power, ProfSvc, Schedule, SENS, ShellHWDetection,
Spooler, SysMain, Themes, UserManager, W32Time, Winmgmt, WSearch
```

All test service names **MUST** start with `TestNoGap_` prefix.

## Prerequisites

### 1. Administrator Privileges

All tests and tools require elevated (Administrator) privileges to modify the Windows registry.

**Verify elevation:**
```powershell
# Run in PowerShell
$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($IsAdmin) {
    Write-Host "✓ Running as Administrator" -ForegroundColor Green
} else {
    Write-Host "✗ NOT running as Administrator" -ForegroundColor Red
}
```

**To open elevated PowerShell:**
1. Press `Win+X`
2. Select "Terminal (Admin)" or "PowerShell (Admin)"

### 2. Build Environment

Ensure nogap_core builds successfully:

```powershell
cd nogap-workspace
cargo build -p nogap_core
```

### 3. Database Path

Production database: `C:\ProgramData\NoGap\snapshots.db`

The directory is created automatically if missing.

## Tools Reference

### 1. rollback_registry_service_injector

**Purpose:** Inject test rollback sessions for registry and service configuration testing.

**Location:** `nogap_core/examples/rollback_registry_service_injector.rs`

**Modes:**

#### Registry Value Injection

Inject a rollback entry for a registry value:

```powershell
cargo run --example rollback_registry_service_injector -- \
  --reg HKLM "SOFTWARE\TestNoGap\Example" "TestValue" "SZ" "original_content"
```

**Parameters:**
- `<hive>`: HKLM, HKCU, HKCR, or HKU
- `<path>`: Registry subkey path (without value name)
- `<name>`: Value name
- `<type>`: SZ, EXPAND_SZ, or DWORD
- `<value>`: String value or number (for DWORD)

**Example (DWORD):**
```powershell
cargo run --example rollback_registry_service_injector -- \
  --reg HKLM "SOFTWARE\TestNoGap\Config" "Count" "DWORD" "42"
```

#### Service Registry Injection

Inject a rollback entry for service Start registry value:

```powershell
cargo run --example rollback_registry_service_injector -- \
  --svc-reg TestNoGap_Service_ABC 3 4
```

**Parameters:**
- `<service_name>`: Name of test service (MUST start with `TestNoGap_`)
- `<start_before>`: Original Start value (0-4)
- `<start_after>`: Remediated Start value (0-4)

**Start Values:**
- `0` = Boot
- `1` = System
- `2` = Auto
- `3` = Manual
- `4` = Disabled

**Safety Features:**
- Refuses to operate on services in deny-list
- Warns if service name doesn't start with `TestNoGap_`
- Only creates database entries (does not call `sc.exe`)

### 2. Windows Registry Helper (Internal)

**Purpose:** Test-only helper functions for creating/deleting registry keys.

**Location:** `nogap_core/src/test_helpers/windows_registry.rs`

**Functions:**
- `create_test_service_registry()`: Creates inert service registry key
- `delete_test_service_registry()`: Removes test key
- `write_reg_value()`: Writes test registry values
- `read_reg_dword()`: Reads DWORD values for verification

**Usage (in tests only):**
```rust
use nogap_core::test_helpers::windows_registry::*;

// Create test service key
create_test_service_registry("TestNoGap_Service_XYZ", 3, r"C:\Windows\System32\notepad.exe")?;

// Write a registry value
write_reg_value("HKLM\\SOFTWARE\\TestNoGap\\Test", "Value", "DWORD", &[0x2A, 0x00, 0x00, 0x00])?;

// Read back
let value = read_reg_dword("HKLM\\SOFTWARE\\TestNoGap\\Test", "Value")?;
assert_eq!(value, 42);

// Cleanup
delete_test_service_registry("TestNoGap_Service_XYZ")?;
```

### 3. Integration Tests

**Purpose:** Automated tests for registry rollback functionality.

**Location:** `nogap_core/tests/rollback_windows_registry_service.rs`

**Tests:**
1. `test_rollback_service_registry_start_value()`: Service Start value restoration
2. `test_rollback_registry_string_value()`: String (SZ) value restoration

**Run tests:**
```powershell
# Must run as Administrator
cargo test --test rollback_windows_registry_service -- --nocapture
```

## Manual Testing Scenarios

### Test 1: Service Start Value Restoration

**Goal:** Verify rollback restores a service's Start value from disabled (4) back to manual (3).

**Steps:**

1. **Generate unique service name:**
   ```powershell
   $ServiceName = "TestNoGap_Service_" + (New-Guid).ToString().Substring(0,8)
   Write-Host "Service name: $ServiceName"
   ```

2. **Create test service registry key (manual Start=3):**
   ```powershell
   # This is done by the test helper internally, but you can verify:
   reg add "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName" /v Start /t REG_DWORD /d 3 /f
   reg add "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName" /v ImagePath /t REG_EXPAND_SZ /d "C:\Windows\System32\notepad.exe" /f
   reg add "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName" /v Type /t REG_DWORD /d 16 /f
   ```

3. **Verify initial state:**
   ```powershell
   reg query "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName" /v Start
   # Should show: 0x3 (3) - Manual
   ```

4. **Simulate remediation (change to disabled):**
   ```powershell
   reg add "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName" /v Start /t REG_DWORD /d 4 /f
   reg query "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName" /v Start
   # Should show: 0x4 (4) - Disabled
   ```

5. **Inject rollback entry (restore to manual):**
   ```powershell
   cargo run --example rollback_registry_service_injector -- --svc-reg $ServiceName 3 4
   ```

   **Expected output:**
   ```
   [INJECTOR] Opening database: C:\ProgramData\NoGap\snapshots.db
   [INJECTOR] Schema verified
   [INJECTOR] Created session: <uuid>
   
   [INJECTOR] Inserted SERVICE REGISTRY entry:
     Service name: TestNoGap_Service_XXXXXXXX
     Registry path: HKLM\SYSTEM\CurrentControlSet\Services\TestNoGap_Service_XXXXXXXX\Start
     Start value (before): 3 (manual)
     Start value (after): 4 (disabled)
   
   ✅ Test session injected successfully!
   ```

6. **View database:**
   ```powershell
   cargo run --example rollback_sql_debug
   ```

   **Expected output:**
   ```
   ╔════════════════════════════════════════════════════════════╗
   ║           NOGAP ROLLBACK DATABASE DEBUG VIEWER             ║
   ╚════════════════════════════════════════════════════════════╝
   
   Session: <uuid>
   Created: <timestamp>
   
   ┌─────────────────────────────────────────────────────────────┐
   │ Entry #1                                                    │
   ├─────────────────────────────────────────────────────────────┤
   │ Policy ID:      MANUAL.TEST.SERVICE_REG                     │
   │ Target type:    registry                                    │
   │ Target path:    HKLM\SYSTEM\...\TestNoGap_Service_XXX\Start│
   │ Previous value: 4 bytes (DWORD: 3)                          │
   │ Metadata:       {"service":true,"value_type":"DWORD",...}   │
   └─────────────────────────────────────────────────────────────┘
   ```

7. **Execute rollback:**
   ```powershell
   cargo run --example rollback_emulator -- --run
   ```

   **Expected output:**
   ```
   [DEBUG][snapshot] Using DB path: C:\ProgramData\NoGap\snapshots.db
   [DEBUG][rollback] Found session <uuid> with 1 items
   [DEBUG][rollback] Restoring item id=1 type=registry path=HKLM\SYSTEM\...\Start
   [INFO][rollback] Restored item id=1
   [DEBUG][rollback] Completed rollback: restored=1 failed=0
   
   ✅ Rollback completed successfully!
   
   Restored: 1 items
   Failed: 0 items
   ```

8. **Verify restoration:**
   ```powershell
   reg query "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName" /v Start
   # Should show: 0x3 (3) - Manual (restored!)
   ```

9. **Verify database cleanup:**
   ```powershell
   cargo run --example rollback_sql_debug
   # Should show: "No rollback sessions found" (CASCADE delete)
   ```

10. **Cleanup test registry key:**
    ```powershell
    reg delete "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName" /f
    ```

**Expected Result:** ✅ Start value restored from 4 (disabled) to 3 (manual), session deleted from database.

---

### Test 2: Registry String Value Restoration

**Goal:** Verify rollback restores a string (SZ) registry value.

**Steps:**

1. **Create test registry path:**
   ```powershell
   $TestGuid = (New-Guid).ToString().Substring(0,8)
   $TestPath = "SOFTWARE\TestNoGap\Test_$TestGuid"
   $ValueName = "TestValue"
   
   reg add "HKLM\$TestPath" /v $ValueName /t REG_SZ /d "OriginalValue" /f
   ```

2. **Verify initial state:**
   ```powershell
   reg query "HKLM\$TestPath" /v $ValueName
   # Should show: TestValue    REG_SZ    OriginalValue
   ```

3. **Simulate remediation (change value):**
   ```powershell
   reg add "HKLM\$TestPath" /v $ValueName /t REG_SZ /d "RemediatedValue" /f
   reg query "HKLM\$TestPath" /v $ValueName
   # Should show: TestValue    REG_SZ    RemediatedValue
   ```

4. **Inject rollback entry:**
   ```powershell
   cargo run --example rollback_registry_service_injector -- `
     --reg HKLM "$TestPath" "$ValueName" "SZ" "OriginalValue"
   ```

5. **Execute rollback:**
   ```powershell
   cargo run --example rollback_emulator -- --run
   ```

6. **Verify restoration:**
   ```powershell
   reg query "HKLM\$TestPath" /v $ValueName
   # Should show: TestValue    REG_SZ    OriginalValue (restored!)
   ```

7. **Cleanup:**
   ```powershell
   reg delete "HKLM\$TestPath" /f
   ```

**Expected Result:** ✅ String value restored from "RemediatedValue" to "OriginalValue".

---

### Test 3: Multiple Registry Values in One Session

**Goal:** Test rollback of multiple registry values in LIFO order.

**Steps:**

1. **Create three test values:**
   ```powershell
   $TestPath = "SOFTWARE\TestNoGap\MultiTest_" + (New-Guid).ToString().Substring(0,8)
   
   reg add "HKLM\$TestPath" /v Value1 /t REG_SZ /d "Original1" /f
   reg add "HKLM\$TestPath" /v Value2 /t REG_DWORD /d 100 /f
   reg add "HKLM\$TestPath" /v Value3 /t REG_SZ /d "Original3" /f
   ```

2. **Simulate remediation:**
   ```powershell
   reg add "HKLM\$TestPath" /v Value1 /t REG_SZ /d "Changed1" /f
   reg add "HKLM\$TestPath" /v Value2 /t REG_DWORD /d 200 /f
   reg add "HKLM\$TestPath" /v Value3 /t REG_SZ /d "Changed3" /f
   ```

3. **Inject three entries (they'll share one session):**
   
   **Note:** Current injector creates one session per invocation. To test multiple items in one session, you would need to modify the injector or manually insert into the database. For simplicity, we'll test three separate rollbacks:

   ```powershell
   # Inject entry 1
   cargo run --example rollback_registry_service_injector -- `
     --reg HKLM "$TestPath" "Value1" "SZ" "Original1"
   
   # Execute rollback 1
   cargo run --example rollback_emulator -- --run
   
   # Verify Value1 restored
   reg query "HKLM\$TestPath" /v Value1
   # Should show: Original1
   
   # Inject entry 2
   cargo run --example rollback_registry_service_injector -- `
     --reg HKLM "$TestPath" "Value2" "DWORD" "100"
   
   # Execute rollback 2
   cargo run --example rollback_emulator -- --run
   
   # Verify Value2 restored
   reg query "HKLM\$TestPath" /v Value2
   # Should show: 0x64 (100)
   
   # Inject entry 3
   cargo run --example rollback_registry_service_injector -- `
     --reg HKLM "$TestPath" "Value3" "SZ" "Original3"
   
   # Execute rollback 3
   cargo run --example rollback_emulator -- --run
   
   # Verify Value3 restored
   reg query "HKLM\$TestPath" /v Value3
   # Should show: Original3
   ```

4. **Cleanup:**
   ```powershell
   reg delete "HKLM\$TestPath" /f
   ```

**Expected Result:** ✅ All three values restored in separate sessions.

---

### Test 4: Safety - Deny-List Enforcement

**Goal:** Verify that critical services are protected by the deny-list.

**Steps:**

1. **Attempt to inject for a critical service:**
   ```powershell
   cargo run --example rollback_registry_service_injector -- --svc-reg wuauserv 2 3
   ```

   **Expected output:**
   ```
   ❌ SAFETY VIOLATION ❌
   
   Service 'wuauserv' is in the deny-list of critical system services.
   This tool MUST NOT be used with real system services.
   
   Use only test service names like: TestNoGap_Service_*
   ```

2. **Verify exit code:**
   ```powershell
   echo $LASTEXITCODE
   # Should be: 1 (error)
   ```

**Expected Result:** ✅ Tool refuses to operate and exits with error.

---

### Test 5: Non-Admin Error Handling

**Goal:** Verify that tools detect and report missing Administrator privileges.

**Steps:**

1. **Open non-elevated PowerShell:**
   - Press `Win+R`, type `powershell`, press Enter (do NOT run as Admin)

2. **Attempt to run test:**
   ```powershell
   cd nogap-workspace
   cargo test --test rollback_windows_registry_service -- --nocapture
   ```

   **Expected output:**
   ```
   running 2 tests
   test test_rollback_registry_string_value ... FAILED
   test test_rollback_service_registry_start_value ... FAILED
   
   failures:
   
   ---- test_rollback_service_registry_start_value stdout ----
   
   === TEST: Rollback Service Registry Start Value ===
   
   ❌ This test requires Administrator privileges
      Run: cargo test --test rollback_windows_registry_service -- --nocapture
      from an Administrator PowerShell/CMD window
   thread 'test_rollback_service_registry_start_value' panicked at 'Administrator privileges required'
   ```

**Expected Result:** ✅ Clear error message directing user to run as Administrator.

## Automated Testing

### Run Integration Tests

```powershell
# MUST run as Administrator
cd nogap-workspace
cargo test --test rollback_windows_registry_service -- --nocapture
```

**Expected output:**
```
running 2 tests

test test_rollback_service_registry_start_value ...
=== TEST: Rollback Service Registry Start Value ===

[TEST] ✓ Running as Administrator
[TEST] Using test service: TestNoGap_Service_XXXXXXXX
[TEST] Created temp database: C:\Users\...\Temp\...
[TEST] ✓ Database schema created
[TEST] Creating test registry key...
  Service: TestNoGap_Service_XXXXXXXX
  Start: 3 (manual)
  ImagePath: C:\Windows\System32\notepad.exe
[TEST] ✓ Test registry key created
[TEST] Verified initial Start value: 3
[TEST] Simulating remediation (changing Start to disabled)...
[TEST] ✓ Start value after remediation: 4 (disabled)
[TEST] Created rollback session: <uuid>
[TEST] Inserted rollback entry:
  Type: registry
  Path: HKLM\SYSTEM\CurrentControlSet\Services\TestNoGap_Service_XXXXXXXX\Start
  Previous value: 4 bytes (DWORD 3)

[TEST] === EXECUTING ROLLBACK ===

[DEBUG][snapshot] Using DB path: C:\Users\...\Temp\...
[DEBUG][rollback] Found session <uuid> with 1 items
[DEBUG][rollback] Restoring item id=1 type=registry path=HKLM\...\Start
[INFO][rollback] Restored item id=1
[DEBUG][rollback] Completed rollback: restored=1 failed=0
[TEST] Rollback completed:
  Restored: 1
  Failed: 0
[TEST] Start value after rollback: 3 (manual)
[TEST] Database after rollback:
  Sessions remaining: 0
  Log entries remaining: 0

[TEST] === CLEANUP ===

[TEST] ✓ Deleted test registry key
[TEST] ✓ Deleted temp database

=== TEST PASSED ===

ok

test test_rollback_registry_string_value ...
=== TEST: Rollback Registry String Value ===

[TEST] ✓ Running as Administrator
[TEST] ✓ Database schema created
[TEST] Writing original value: OriginalString
[TEST] Simulating remediation: RemediatedString
[TEST] Created rollback entry for: HKLM\SOFTWARE\TestNoGap\Test_XXXXXXXX\TestValue

[TEST] === EXECUTING ROLLBACK ===

[DEBUG][snapshot] Using DB path: ...
[DEBUG][rollback] Found session <uuid> with 1 items
[DEBUG][rollback] Restoring item id=1 type=registry path=HKLM\SOFTWARE\...\TestValue
[INFO][rollback] Restored item id=1
[DEBUG][rollback] Completed rollback: restored=1 failed=0
[TEST] Rollback completed: restored=1 failed=0
[TEST] Restored value: OriginalString

[TEST] === CLEANUP ===

[TEST] ✓ Deleted test registry key

=== TEST PASSED ===

ok

test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.85s
```

## Troubleshooting

### Issue: "Administrator privileges required"

**Cause:** Not running elevated PowerShell/CMD.

**Solution:**
1. Close current terminal
2. Press `Win+X` → "Terminal (Admin)"
3. Navigate to workspace and retry

### Issue: "Failed to open Services registry key"

**Cause:** Even as Administrator, registry access may be blocked.

**Solution:**
1. Verify Windows is not in Safe Mode
2. Check antivirus/security software is not blocking registry access
3. Try running PowerShell as SYSTEM (use PsExec): `psexec -i -s powershell.exe`

### Issue: "Session not found" when running rollback

**Cause:** Database is empty or session was already rolled back.

**Solution:**
1. Run `cargo run --example rollback_sql_debug` to verify database contents
2. Inject new test session
3. Ensure you're using the correct database path

### Issue: Registry value not restored

**Possible Causes:**
1. Target path mismatch (check forward slashes vs backslashes)
2. Value type mismatch (DWORD vs SZ)
3. Incorrect byte encoding in previous_value

**Debug Steps:**
1. Check logs in `C:\ProgramData\NoGap\rollback_debug.log`
2. Verify database entry: `cargo run --example rollback_sql_debug`
3. Manually check registry before/after: `reg query <path>`

### Issue: "Service '<name>' is in deny-list"

**Cause:** Attempting to use a real system service name.

**Solution:** Only use test service names starting with `TestNoGap_`:
```powershell
$ServiceName = "TestNoGap_Service_" + (New-Guid).ToString().Substring(0,8)
```

## Best Practices

### 1. Always Use Test Prefixes

✅ **Good:**
```
TestNoGap_Service_ABC123
TestNoGap_MyTest
SOFTWARE\TestNoGap\Example
```

❌ **Bad:**
```
MyService
TestService
SOFTWARE\MyApp\Config
```

### 2. Generate Unique Names

Use GUIDs or timestamps to avoid conflicts:

```powershell
$Guid = (New-Guid).ToString().Substring(0,8)
$ServiceName = "TestNoGap_Service_$Guid"
```

### 3. Always Cleanup

Delete test registry keys after testing:

```powershell
reg delete "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName" /f
reg delete "HKLM\SOFTWARE\TestNoGap\Test_$Guid" /f
```

### 4. Verify Before and After

```powershell
# Before remediation
reg query "<path>" /v "<name>"

# After remediation
reg query "<path>" /v "<name>"

# After rollback
reg query "<path>" /v "<name>"
```

### 5. Check Logs

Monitor the debug log for detailed execution traces:

```powershell
Get-Content C:\ProgramData\NoGap\rollback_debug.log -Tail 50
```

## Integration with Dashboard

The registry rollback functionality integrates with the NOGap dashboard's existing rollback UI:

1. **Inject test session** using CLI tool
2. **Open dashboard** (run as Administrator)
3. **Navigate to Rollback screen**
4. **Click "Rollback Latest"**
5. **Verify registry restoration** using `reg query`

The dashboard will display:
- Number of items restored
- Number of failures
- Detailed error messages if any

## Logging

All rollback operations emit structured logs:

### Console Output
```
[DEBUG][snapshot] Using DB path: C:\ProgramData\NoGap\snapshots.db
[DEBUG][rollback] Found session <uuid> with 1 items
[DEBUG][rollback] Restoring item id=1 type=registry path=HKLM\...\Start
[INFO][rollback] Restored item id=1
[DEBUG][rollback] Completed rollback: restored=1 failed=0
```

### File Output
Location: `C:\ProgramData\NoGap\rollback_debug.log`

```
2025-11-27 10:15:32.123 [DEBUG][snapshot] Using DB path: C:\ProgramData\NoGap\snapshots.db
2025-11-27 10:15:32.234 [DEBUG][rollback] Found session abc-123 with 1 items
2025-11-27 10:15:32.345 [DEBUG][rollback] Restoring item id=1 type=registry path=HKLM\SYSTEM\...\Start
2025-11-27 10:15:32.456 [INFO][rollback] Restored item id=1
2025-11-27 10:15:32.567 [DEBUG][rollback] Completed rollback: restored=1 failed=0
```

## Acceptance Checklist

Before considering Stage 7 complete, verify:

- [ ] All tests run as Administrator and pass
- [ ] No real system services are modified
- [ ] All test registry keys are cleaned up
- [ ] Database CASCADE delete works (sessions and logs removed)
- [ ] Logs contain all required debug lines
- [ ] Deny-list prevents critical service modification
- [ ] Non-admin execution shows clear error message
- [ ] Manual test scenarios 1-5 pass
- [ ] Dashboard integration works (if applicable)
- [ ] Documentation complete and accurate

## Limitations & Future Work

### Current Limitations

1. **Registry-Only:** Only restores registry values, does not call Service Control Manager
2. **No Service Binary Creation:** Does not create actual service executables
3. **Windows-Only:** Tests are `#[cfg(target_os = "windows")]`
4. **Single-Item Sessions:** Injector creates one entry per session (can be extended)

### Future Enhancements

1. **Multi-Item Sessions:** Modify injector to support multiple entries in one session
2. **Service State Restoration:** Add safe service stop/start for TestNoGap_* services only
3. **ACL Restoration:** Test registry permission rollback
4. **Cross-Platform:** Add Linux service config tests (systemd)
5. **GUI Injector:** Visual tool for creating test scenarios

## References

- **Stage 1-6 Documentation:** See `ROLLBACK_MANUAL_VERIFICATION.md`
- **Tools Reference:** See `ROLLBACK_TOOLS_REFERENCE.md`
- **Database Schema:** See `nogap_core/src/snapshot.rs`
- **Registry Restore Implementation:** See `nogap_core/src/restore_helpers.rs`

---

**End of Stage 7 Documentation**

⚠️ **FINAL REMINDER:** Always run these tests in a safe environment (VM or test machine). Never test on production systems. Administrator privileges are required for all operations.
