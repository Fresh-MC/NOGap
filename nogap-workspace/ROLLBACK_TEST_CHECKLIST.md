# Rollback Fix - Testing Checklist

## ✅ Build Status

### Core Library
```
cargo build --package nogap_core
Status: ✅ SUCCESS
Warnings: 2 minor (unused variables in Linux code, unrelated to changes)
```

### Dashboard
```
cd nogap_dashboard/src-tauri; cargo build
Status: ✅ SUCCESS
Warnings: 2 minor (unused parameters, unrelated to changes)
```

### Integration Test Example
```
cargo build --example rollback_integration
Status: ✅ SUCCESS
Location: nogap_core/examples/rollback_integration.rs
```

## 🧪 Manual Testing Required

### Test 1: Elevation Check (WITHOUT Admin)
**Purpose**: Verify rollback detects lack of elevation and fails gracefully

**Steps**:
1. Open PowerShell (NOT as administrator)
2. Navigate to: `cd c:\Users\Rajesh\Documents\hardening_tool(Nogap)\NOGap\nogap-workspace`
3. Run: `cargo run --example rollback_integration`

**Expected Output**:
```
[DEBUG] === Rollback Environment ===
[DEBUG] current_exe: C:\Users\Rajesh\...
[DEBUG] current_dir: C:\Users\Rajesh\...
[FATAL] Rollback requires elevation! Current user: Rajesh
[FATAL] Error: Not running as administrator
Error: Rollback requires administrator privileges: ...
```

**Status**: ⬜ Not Tested

---

### Test 2: Full Rollback Integration (WITH Admin)
**Purpose**: Verify complete rollback workflow with registry operations

**Steps**:
1. Open PowerShell **as Administrator**
2. Navigate to: `cd c:\Users\Rajesh\Documents\hardening_tool(Nogap)\NOGap\nogap-workspace`
3. Run: `cargo run --example rollback_integration`

**Expected Output**:
```
=== NoGap Rollback Integration Test ===

Step 1: Setting up test environment...
✅ Created test key: HKLM\SOFTWARE\NoGapTest\TestValue = InitialValue

Step 2: Opening snapshot database...
[DEBUG] get_db_path_internal: Determined path: C:\ProgramData\NoGap\snapshots.db
✅ Snapshot database opened

Step 3: Starting rollback session...
✅ Session ID generated: <uuid>

Step 4: Logging pre-remediation state...
✅ Logged change for HKLM\SOFTWARE\NoGapTest\TestValue

Step 5: Applying test change...
✅ Changed HKLM\SOFTWARE\NoGapTest\TestValue = ModifiedValue

Step 6: Verifying change...
✅ Current value: ModifiedValue

Step 7: Rolling back changes...
[DEBUG] === Rollback Environment ===
[DEBUG] current_exe: C:\Users\Rajesh\...\rollback_integration.exe
[DEBUG] current_dir: C:\Users\Rajesh\...
[DEBUG] Elevation check: PASSED
[DEBUG] rollback_last_session: Opening DB at: C:\ProgramData\NoGap\snapshots.db
[DEBUG] DB file exists, size: XXXXX bytes
[DEBUG] Canonical DB path: C:\ProgramData\NoGap\snapshots.db
[DEBUG] Transaction begun for rollback reads
[DEBUG] Last session: <uuid>
[DEBUG] Rows found: 1 for session <uuid>
[DEBUG] Transaction committed (reads complete)
[DEBUG][rollback] applying id=X session=<uuid> policy=TEST.POLICY target=HKLM\SOFTWARE\NoGapTest\TestValue
[DEBUG][rollback] applied id=X ok
[DEBUG] Rollback complete: 1/1 applied, 0 failed
✅ Rollback complete: 1 operations applied

Step 8: Verifying rollback...
✅ Restored value: InitialValue

Step 9: Cleaning up test environment...
✅ Cleaned up test key

=== All Tests Passed! ===

Summary:
✅ Session management working
✅ Change logging working
✅ Registry modifications working
✅ Rollback restoration working
✅ Elevation checks working
✅ Per-row logging working
```

**Status**: ⬜ Not Tested

---

### Test 3: Real Policy Rollback (WITH Admin)
**Purpose**: Test rollback with actual remediation policies

**Prerequisites**:
- Run a remediation first to create rollback data
- Example: `nogap_cli remediate --policy A.1.a.i`

**Steps**:
1. Open PowerShell **as Administrator**
2. Navigate to CLI directory
3. Run remediation: `cargo run -- remediate --policy <policy-id>`
4. Wait for completion
5. Run rollback: `cargo run -- rollback`

**Expected Behavior**:
- Remediation creates rollback_log entries
- Rollback restores registry/service to original state
- All operations logged with per-row details
- Success count returned

**Verification**:
- Check registry key before remediation
- Check registry key after remediation (should be changed)
- Check registry key after rollback (should be original)

**Status**: ⬜ Not Tested

---

### Test 4: Service Rollback (WITH Admin)
**Purpose**: Verify service state restoration

**Test Case**: Policy that stops/starts a service

**Steps**:
1. Note initial service state: `sc query <service-name>`
2. Run remediation that changes service state
3. Verify service state changed: `sc query <service-name>`
4. Run rollback
5. Verify service state restored: `sc query <service-name>`

**Expected**:
- Service state before and after rollback should match
- No errors about service dependencies

**Status**: ⬜ Not Tested

---

### Test 5: Parent Key Creation (WITH Admin)
**Purpose**: Verify registry operations create parent keys

**Manual Test**:
```powershell
# Delete a test key if it exists
Remove-Item -Path "HKLM:\SOFTWARE\NoGapTestParent" -Recurse -Force -ErrorAction SilentlyContinue

# Run code that writes to: HKLM\SOFTWARE\NoGapTestParent\SubKey\SubSubKey\Value
# This should create all parent keys automatically
```

**Expected**:
- All parent keys created automatically
- No "key not found" errors
- Value successfully written

**Status**: ⬜ Not Tested

---

### Test 6: Error Handling
**Purpose**: Verify errors are logged properly

**Test Scenarios**:
a) **Invalid registry path**
   - Try to rollback with malformed target_path
   - Expect: Error logged with `[ERROR][rollback] failed id=...`

b) **Permission denied**
   - Try to rollback without elevation (see Test 1)
   - Expect: Fatal error with username

c) **Service not found**
   - Create rollback entry for non-existent service
   - Expect: Error logged but doesn't crash

**Status**: ⬜ Not Tested

---

### Test 7: Database Path Verification
**Purpose**: Verify get_db_path() creates parent directories

**Steps**:
1. Delete: `C:\ProgramData\NoGap` directory
2. Run any operation that uses `get_db_path()`
3. Verify directory is created automatically

**Expected**:
- Directory created: `C:\ProgramData\NoGap`
- Database created: `C:\ProgramData\NoGap\snapshots.db`
- No "directory not found" errors

**Status**: ⬜ Not Tested

---

### Test 8: Transaction Safety
**Purpose**: Verify DB transaction commits before OS operations

**Test Approach**:
- Add debug logging to confirm transaction timing
- Simulate OS operation failure
- Verify DB is still committed

**Expected**:
- DB reads wrapped in transaction
- Transaction committed after loading all rows
- OS operations happen after commit
- If OS operations fail, DB still consistent

**Status**: ⬜ Not Tested

---

## 📊 Test Results Summary

| Test | Status | Notes |
|------|--------|-------|
| Build - Core | ✅ PASS | 2 minor warnings (unrelated) |
| Build - Dashboard | ✅ PASS | 2 minor warnings (unrelated) |
| Build - Example | ✅ PASS | No errors |
| Test 1 - Elevation Check | ⬜ Not Run | |
| Test 2 - Integration Test | ⬜ Not Run | |
| Test 3 - Real Policy | ⬜ Not Run | |
| Test 4 - Service Rollback | ⬜ Not Run | |
| Test 5 - Parent Keys | ⬜ Not Run | |
| Test 6 - Error Handling | ⬜ Not Run | |
| Test 7 - DB Path | ⬜ Not Run | |
| Test 8 - Transaction | ⬜ Not Run | |

## 🐛 Known Issues

None discovered during implementation. Awaiting manual testing results.

## 📝 Next Steps

1. **Immediate**: Run Test 2 (Full Integration Test) as Administrator
2. **High Priority**: Run Test 3 (Real Policy Rollback)
3. **Medium Priority**: Tests 1, 4, 5, 7
4. **Low Priority**: Tests 6, 8 (edge cases)

## 🔍 Debugging Tips

### View Detailed Logs
Set environment variable before running:
```powershell
$env:RUST_LOG="debug"
cargo run --example rollback_integration
```

### Check Database Manually
```powershell
sqlite3 "C:\ProgramData\NoGap\snapshots.db"
sqlite> SELECT * FROM rollback_log ORDER BY id DESC LIMIT 10;
sqlite> .quit
```

### Registry Verification
```powershell
# Check if key exists
Test-Path "HKLM:\SOFTWARE\NoGapTest"

# Read value
Get-ItemProperty "HKLM:\SOFTWARE\NoGapTest" -Name "TestValue"

# Monitor registry changes
# Use Process Monitor from Sysinternals to see all registry operations
```

### Service State Check
```powershell
# Query service
sc query <service-name>

# Or use PowerShell
Get-Service <service-name> | Select-Object Name, Status, StartType
```

## ⚠️ Important Notes

1. **Always run as Administrator** for Tests 2-8
2. **Backup registry** before running real policy tests
3. **Test in VM** if possible for safety
4. **Check Windows Event Viewer** for any system errors
5. **Monitor C:\ProgramData\NoGap** directory for DB file

## 📞 Reporting Issues

If any test fails, collect:
1. Full console output
2. Contents of `rollback_log` table
3. Registry state (before/after/rollback)
4. Windows version and architecture
5. User privileges (admin/non-admin)
