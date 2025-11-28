use std::fs;
use nogap_core::engine::rollback_last_session;
use rusqlite::Connection;

#[test]
fn test_file_only_rollback() -> anyhow::Result<()> {
    // 1. Create temporary directory for isolated test
    let temp_dir = tempfile::tempdir()?;
    let db_path = temp_dir.path().join("test.db");
    
    println!("[TEST] Created temp directory: {}", temp_dir.path().display());
    println!("[TEST] Database path: {}", db_path.display());
    
    // 2. Initialize database with schema
    let conn = Connection::open(&db_path)?;
    
    conn.execute_batch("
        PRAGMA foreign_keys = ON;
        CREATE TABLE rollback_sessions (
            session_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        CREATE TABLE rollback_log (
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
    
    println!("[TEST] Database schema created");
    
    // 3. Insert test session
    conn.execute(
        "INSERT INTO rollback_sessions (session_id, created_at)
         VALUES (?1, datetime('now'))",
        ["TEST_SESSION"],
    )?;
    
    println!("[TEST] Created session: TEST_SESSION");
    
    // 4. Insert rollback_log entries
    
    // Create a target test file with modified content
    let target_file = temp_dir.path().join("rollback_target.txt");
    fs::write(&target_file, "MODIFIED")?;
    
    println!("[TEST] Created target file: {}", target_file.display());
    println!("[TEST] Initial content: MODIFIED");
    
    // Insert first log entry - restore "hello" into the file
    conn.execute(
        "INSERT INTO rollback_log
         (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
         VALUES (?1, ?2, 'file', ?3, ?4, NULL, datetime('now'))",
        rusqlite::params!["TEST_SESSION", "TEST.P1", target_file.to_string_lossy().to_string(), b"hello".to_vec()],
    )?;
    
    println!("[TEST] Inserted rollback entry 1: TEST.P1 -> 'hello'");
    
    // Insert second log entry for ordering test - this should overwrite the first
    conn.execute(
        "INSERT INTO rollback_log
         (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
         VALUES (?1, ?2, 'file', ?3, ?4, NULL, datetime('now'))",
        rusqlite::params!["TEST_SESSION", "TEST.P2", target_file.to_string_lossy().to_string(), b"hello2".to_vec()],
    )?;
    
    println!("[TEST] Inserted rollback entry 2: TEST.P2 -> 'hello2'");
    
    // Close connection before rollback
    drop(conn);
    
    // 5. Run rollback
    println!("[TEST] Running rollback_last_session...");
    
    let outcome = rollback_last_session(&db_path)?;
    
    println!("[TEST] Rollback completed: restored={} failed={}", outcome.restored, outcome.failed);
    
    // 6. Assertions
    
    // Check that no items failed
    assert_eq!(
        outcome.failed, 
        0, 
        "Expected 0 failed items, got {}", 
        outcome.failed
    );
    
    // Check that both items were restored
    assert_eq!(
        outcome.restored, 
        2, 
        "Expected 2 restored items, got {}", 
        outcome.restored
    );
    
    println!("[TEST] ✓ Restored count matches expected (2)");
    println!("[TEST] ✓ Failed count matches expected (0)");
    
    // File content must now equal "hello", because list_last_session_items() returns DESC order
    // (highest ID first), so ID 2 ("hello2") is processed first, then ID 1 ("hello") overwrites it
    let restored = fs::read_to_string(&target_file)?;
    assert_eq!(
        restored, 
        "hello", 
        "Expected file content 'hello', got '{}'", 
        restored
    );
    
    println!("[TEST] ✓ File content matches expected: 'hello'");
    
    // 7. Session deletion validation
    
    // Reopen connection to check session was deleted
    let conn = Connection::open(&db_path)?;
    
    let count: i64 = conn.query_row(
        "SELECT COUNT(*) FROM rollback_sessions WHERE session_id='TEST_SESSION'",
        [],
        |r| r.get(0),
    )?;
    
    assert_eq!(
        count, 
        0, 
        "Expected session to be deleted, but found {} session(s)", 
        count
    );
    
    println!("[TEST] ✓ Session deleted successfully (CASCADE worked)");
    
    // Verify rollback_log entries were also deleted (CASCADE)
    let log_count: i64 = conn.query_row(
        "SELECT COUNT(*) FROM rollback_log WHERE session_id='TEST_SESSION'",
        [],
        |r| r.get(0),
    )?;
    
    assert_eq!(
        log_count, 
        0, 
        "Expected log entries to be deleted, but found {} entries", 
        log_count
    );
    
    println!("[TEST] ✓ Log entries deleted successfully (CASCADE worked)");
    
    println!("[TEST] ===== ALL ASSERTIONS PASSED =====");
    
    Ok(())
}

#[test]
fn test_file_deletion_rollback() -> anyhow::Result<()> {
    // Test case: file should be deleted if previous_value is None and metadata contains NOT_FOUND
    
    let temp_dir = tempfile::tempdir()?;
    let db_path = temp_dir.path().join("test_delete.db");
    
    println!("[TEST] Testing file deletion rollback");
    
    // Initialize database
    let conn = Connection::open(&db_path)?;
    
    conn.execute_batch("
        PRAGMA foreign_keys = ON;
        CREATE TABLE rollback_sessions (
            session_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        CREATE TABLE rollback_log (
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
    
    // Create test session
    conn.execute(
        "INSERT INTO rollback_sessions (session_id, created_at)
         VALUES (?1, datetime('now'))",
        ["DELETE_SESSION"],
    )?;
    
    // Create a file that should be deleted during rollback
    let target_file = temp_dir.path().join("should_be_deleted.txt");
    fs::write(&target_file, "This file should not exist")?;
    
    println!("[TEST] Created file to be deleted: {}", target_file.display());
    
    // Insert log entry with NULL previous_value and NOT_FOUND metadata
    conn.execute(
        "INSERT INTO rollback_log
         (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
         VALUES (?1, ?2, 'file', ?3, NULL, 'NOT_FOUND', datetime('now'))",
        rusqlite::params!["DELETE_SESSION", "TEST.DELETE", target_file.to_string_lossy().to_string()],
    )?;
    
    println!("[TEST] Inserted rollback entry with NOT_FOUND metadata");
    
    drop(conn);
    
    // Run rollback
    let outcome = rollback_last_session(&db_path)?;
    
    // Verify rollback succeeded
    assert_eq!(outcome.failed, 0, "Expected 0 failed items");
    assert_eq!(outcome.restored, 1, "Expected 1 restored item");
    
    // Verify file was deleted
    assert!(
        !target_file.exists(), 
        "Expected file to be deleted, but it still exists"
    );
    
    println!("[TEST] ✓ File successfully deleted");
    println!("[TEST] ===== FILE DELETION TEST PASSED =====");
    
    Ok(())
}

#[test]
fn test_empty_session_rollback() -> anyhow::Result<()> {
    // Test case: rollback should succeed gracefully when no session exists
    
    let temp_dir = tempfile::tempdir()?;
    let db_path = temp_dir.path().join("test_empty.db");
    
    println!("[TEST] Testing empty session rollback");
    
    // Initialize database with empty session table
    let conn = Connection::open(&db_path)?;
    
    conn.execute_batch("
        PRAGMA foreign_keys = ON;
        CREATE TABLE rollback_sessions (
            session_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        CREATE TABLE rollback_log (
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
    
    drop(conn);
    
    // Run rollback on empty database
    let outcome = rollback_last_session(&db_path)?;
    
    // Verify rollback returns zero counts
    assert_eq!(outcome.restored, 0, "Expected 0 restored items");
    assert_eq!(outcome.failed, 0, "Expected 0 failed items");
    
    println!("[TEST] ✓ Empty session handled gracefully");
    println!("[TEST] ===== EMPTY SESSION TEST PASSED =====");
    
    Ok(())
}
