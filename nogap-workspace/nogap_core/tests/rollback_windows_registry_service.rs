//! Integration test for Windows registry and service configuration rollback
//!
//! SAFETY REQUIREMENTS:
//! - Must run as Administrator
//! - Only modifies TestNoGap_* registry keys
//! - Does NOT call sc.exe or interact with Service Control Manager
//! - Cleans up all test data after completion
//!
//! This test validates that the rollback system can correctly restore
//! Windows registry values, specifically service configuration settings.

#![cfg(target_os = "windows")]

use nogap_core::test_helpers::windows_registry::*;
use rusqlite::{Connection, params};
use tempfile::NamedTempFile;
use uuid::Uuid;

#[test]
fn test_rollback_service_registry_start_value() -> Result<(), Box<dyn std::error::Error>> {
    println!("\n=== TEST: Rollback Service Registry Start Value ===\n");
    
    // Check Administrator privileges
    if !is_elevated() {
        eprintln!("❌ This test requires Administrator privileges");
        eprintln!("   Run: cargo test --test rollback_windows_registry_service -- --nocapture");
        eprintln!("   from an Administrator PowerShell/CMD window");
        panic!("Administrator privileges required");
    }
    
    println!("[TEST] ✓ Running as Administrator");
    
    // Generate unique service name
    let test_uuid = Uuid::new_v4().to_string().split('-').next().unwrap().to_string();
    let service_name = format!("TestNoGap_Service_{}", test_uuid);
    
    println!("[TEST] Using test service: {}", service_name);
    
    // Step 1: Create temp database
    let temp_db = NamedTempFile::new()?;
    let db_path = temp_db.path().to_str().unwrap();
    
    println!("[TEST] Created temp database: {}", db_path);
    
    let conn = Connection::open(db_path)?;
    
    // Create schema
    conn.execute_batch("
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS rollback_sessions (
            session_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS rollback_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            policy_id TEXT,
            target_type TEXT NOT NULL,
            target_path TEXT NOT NULL,
            previous_value BLOB,
            metadata TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(session_id) REFERENCES rollback_sessions(session_id) ON DELETE CASCADE
        );
    ")?;
    
    println!("[TEST] ✓ Database schema created");
    
    // Step 2: Create test service registry key with Start = 3 (manual)
    let original_start = 3u32; // Manual
    let image_path = r"C:\Windows\System32\notepad.exe";
    
    println!("[TEST] Creating test registry key...");
    println!("  Service: {}", service_name);
    println!("  Start: {} (manual)", original_start);
    println!("  ImagePath: {}", image_path);
    
    create_test_service_registry(&service_name, original_start, image_path)?;
    
    println!("[TEST] ✓ Test registry key created");
    
    // Step 3: Verify initial state
    let reg_path = format!("HKLM\\SYSTEM\\CurrentControlSet\\Services\\{}", service_name);
    let initial_value = read_reg_dword(&reg_path, "Start")?;
    
    println!("[TEST] Verified initial Start value: {}", initial_value);
    assert_eq!(initial_value, original_start, "Initial value should be 3 (manual)");
    
    // Step 4: Simulate remediation by changing Start to 4 (disabled)
    let remediated_start = 4u32; // Disabled
    
    println!("[TEST] Simulating remediation (changing Start to disabled)...");
    
    write_reg_value(
        &reg_path,
        "Start",
        "DWORD",
        &remediated_start.to_le_bytes(),
    )?;
    
    let after_remediation = read_reg_dword(&reg_path, "Start")?;
    println!("[TEST] ✓ Start value after remediation: {} (disabled)", after_remediation);
    assert_eq!(after_remediation, remediated_start, "Should be disabled after remediation");
    
    // Step 5: Create rollback session in database
    let session_id = Uuid::new_v4().to_string();
    
    conn.execute(
        "INSERT INTO rollback_sessions (session_id, created_at)
         VALUES (?1, datetime('now'))",
        params![session_id],
    )?;
    
    println!("[TEST] Created rollback session: {}", session_id);
    
    // Step 6: Insert rollback_log entry
    let target_path = format!(
        "HKLM\\SYSTEM\\CurrentControlSet\\Services\\{}\\Start",
        service_name
    );
    let previous_value = original_start.to_le_bytes().to_vec();
    let metadata = r#"{"value_type":"DWORD","service":true,"desc":"test service config"}"#;
    
    conn.execute(
        "INSERT INTO rollback_log
         (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
         VALUES (?1, ?2, 'registry', ?3, ?4, ?5, datetime('now'))",
        params![session_id, "TEST.SERVICE.START", target_path, previous_value, metadata],
    )?;
    
    println!("[TEST] Inserted rollback entry:");
    println!("  Type: registry");
    println!("  Path: {}", target_path);
    println!("  Previous value: {} bytes (DWORD {})", previous_value.len(), original_start);
    
    // Step 7: Execute rollback using engine
    println!("\n[TEST] === EXECUTING ROLLBACK ===\n");
    
    let outcome = nogap_core::engine::rollback_last_session(std::path::Path::new(db_path))?;
    
    println!("[TEST] Rollback completed:");
    println!("  Restored: {}", outcome.restored);
    println!("  Failed: {}", outcome.failed);
    
    // Step 8: Verify results
    assert_eq!(outcome.restored, 1, "Should restore 1 item");
    assert_eq!(outcome.failed, 0, "Should have 0 failures");
    
    let after_rollback = read_reg_dword(&reg_path, "Start")?;
    println!("[TEST] Start value after rollback: {} (manual)", after_rollback);
    
    assert_eq!(after_rollback, original_start, "Should restore to original value 3 (manual)");
    
    // Step 9: Verify database cleanup (CASCADE delete)
    let session_count: i64 = conn.query_row(
        "SELECT COUNT(*) FROM rollback_sessions WHERE session_id = ?1",
        params![session_id],
        |row| row.get(0),
    )?;
    
    let log_count: i64 = conn.query_row(
        "SELECT COUNT(*) FROM rollback_log WHERE session_id = ?1",
        params![session_id],
        |row| row.get(0),
    )?;
    
    println!("[TEST] Database after rollback:");
    println!("  Sessions remaining: {}", session_count);
    println!("  Log entries remaining: {}", log_count);
    
    assert_eq!(session_count, 0, "Session should be deleted");
    assert_eq!(log_count, 0, "Log entries should be cascade-deleted");
    
    // Step 10: Cleanup
    println!("\n[TEST] === CLEANUP ===\n");
    
    delete_test_service_registry(&service_name)?;
    println!("[TEST] ✓ Deleted test registry key");
    
    drop(conn);
    drop(temp_db);
    println!("[TEST] ✓ Deleted temp database");
    
    println!("\n=== TEST PASSED ===\n");
    
    Ok(())
}

#[test]
fn test_rollback_registry_string_value() -> Result<(), Box<dyn std::error::Error>> {
    println!("\n=== TEST: Rollback Registry String Value ===\n");
    
    if !is_elevated() {
        eprintln!("❌ This test requires Administrator privileges");
        panic!("Administrator privileges required");
    }
    
    println!("[TEST] ✓ Running as Administrator");
    
    // Create temp database
    let temp_db = NamedTempFile::new()?;
    let db_path = temp_db.path().to_str().unwrap();
    
    let conn = Connection::open(db_path)?;
    
    conn.execute_batch("
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS rollback_sessions (
            session_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS rollback_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            policy_id TEXT,
            target_type TEXT NOT NULL,
            target_path TEXT NOT NULL,
            previous_value BLOB,
            metadata TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(session_id) REFERENCES rollback_sessions(session_id) ON DELETE CASCADE
        );
    ")?;
    
    println!("[TEST] ✓ Database schema created");
    
    // Create test registry key
    let test_uuid = Uuid::new_v4().to_string().split('-').next().unwrap().to_string();
    let test_path = format!("SOFTWARE\\TestNoGap\\Test_{}", test_uuid);
    let full_path = format!("HKLM\\{}", test_path);
    let value_name = "TestValue";
    
    // Write initial value
    let original_value = "OriginalString";
    println!("[TEST] Writing original value: {}", original_value);
    
    write_reg_value(&full_path, value_name, "SZ", original_value.as_bytes())?;
    
    // Simulate remediation (change value)
    let remediated_value = "RemediatedString";
    println!("[TEST] Simulating remediation: {}", remediated_value);
    
    write_reg_value(&full_path, value_name, "SZ", remediated_value.as_bytes())?;
    
    // Create rollback session
    let session_id = Uuid::new_v4().to_string();
    
    conn.execute(
        "INSERT INTO rollback_sessions (session_id, created_at)
         VALUES (?1, datetime('now'))",
        params![session_id],
    )?;
    
    let target_path = format!("{}\\{}", full_path, value_name);
    let previous_value = original_value.as_bytes().to_vec();
    let metadata = r#"{"value_type":"SZ"}"#;
    
    conn.execute(
        "INSERT INTO rollback_log
         (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
         VALUES (?1, ?2, 'registry', ?3, ?4, ?5, datetime('now'))",
        params![session_id, "TEST.REGISTRY.STRING", target_path, previous_value, metadata],
    )?;
    
    println!("[TEST] Created rollback entry for: {}", target_path);
    
    // Execute rollback
    println!("\n[TEST] === EXECUTING ROLLBACK ===\n");
    
    let outcome = nogap_core::engine::rollback_last_session(std::path::Path::new(db_path))?;
    
    println!("[TEST] Rollback completed: restored={} failed={}", 
        outcome.restored, outcome.failed);
    
    assert_eq!(outcome.restored, 1, "Should restore 1 item");
    assert_eq!(outcome.failed, 0, "Should have 0 failures");
    
    // Verify value restored (read using winreg)
    use winreg::RegKey;
    use winreg::enums::*;
    
    let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
    let key = hklm.open_subkey(&test_path)?;
    let restored_value: String = key.get_value(value_name)?;
    
    println!("[TEST] Restored value: {}", restored_value);
    assert_eq!(restored_value, original_value, "Should restore original string");
    
    // Cleanup
    println!("\n[TEST] === CLEANUP ===\n");
    
    hklm.delete_subkey_all(&test_path)?;
    println!("[TEST] ✓ Deleted test registry key");
    
    drop(conn);
    drop(temp_db);
    
    println!("\n=== TEST PASSED ===\n");
    
    Ok(())
}

/// Check if running with elevated (Administrator) privileges
fn is_elevated() -> bool {
    is_elevated::is_elevated()
}
