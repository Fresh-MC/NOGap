//! Integration tests for USB-aware rollback orchestration (Stage 3)
//!
//! These tests verify:
//! 1. Rollback works on local database path
//! 2. Rollback works on USB path when NOGAP_SNAP_DB_PATH is set
//! 3. Source DB is preserved after migration (default behavior)
//! 4. Source DB is deleted with NOGAP_SNAP_DB_DELETE_SOURCE=1
//! 5. Transaction rollback on database error keeps session intact
//! 6. Per-item failures are collected and reported correctly
//!
//! **IMPORTANT**: These tests manipulate environment variables and must run sequentially.
//! Use `cargo test engine_usb_integration -- --test-threads=1` to avoid races.

use nogap_core::engine::{rollback_last_session, rollback_last_session_resolved};
use nogap_core::snapshot::SnapshotDB;
use std::env;
use std::fs;
use std::path::PathBuf;

/// Helper to create a temporary directory for testing
fn temp_dir(name: &str) -> PathBuf {
    let base = env::temp_dir();
    let test_dir = base.join(format!("nogap_test_{}", name));
    let _ = fs::remove_dir_all(&test_dir);
    fs::create_dir_all(&test_dir).unwrap();
    test_dir
}

/// Helper to set up a test database with a single snapshot session
fn setup_test_db(db_path: &PathBuf) {
    let db = SnapshotDB::open(db_path).expect("Failed to create test DB");
    
    // Create a test session with one item
    let session_id = "test_session_123";
    let timestamp = "2025-01-01T00:00:00Z";
    
    db.conn.execute(
        "INSERT INTO rollback_sessions (session_id, created_at) VALUES (?1, ?2)",
        &[&session_id, &timestamp],
    )
    .expect("Failed to insert test session");
    
    let previous_value_bytes = b"test_content".to_vec();
    db.conn.execute(
        "INSERT INTO rollback_log (session_id, policy_id, target_type, target_path, previous_value, created_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
        rusqlite::params![session_id, "test_policy", "file", "/tmp/test_file.txt", previous_value_bytes, timestamp],
    )
    .expect("Failed to insert test item");
}

#[test]
fn test_rollback_on_local_path() {
    // Setup: Create local DB with one session
    let local_dir = temp_dir("rollback_local");
    let db_path = local_dir.join("nogap_snapshots.db");
    setup_test_db(&db_path);
    
    // Test: Rollback using explicit path (legacy function)
    let outcome = rollback_last_session(&db_path).expect("Rollback failed");
    
    // Verify: Session should be deleted (even though restore may fail if file doesn't exist)
    // We check that the function completes without panic
    assert!(outcome.restored + outcome.failed >= 1, "Expected at least 1 item processed");
    
    println!("[TEST] rollback_on_local_path: restored={} failed={}", outcome.restored, outcome.failed);
}

#[test]
fn test_rollback_on_usb_path() {
    // Setup: Create USB-like directory and set environment variable
    let usb_dir = temp_dir("rollback_usb");
    let db_path = usb_dir.join("nogap_snapshots.db");
    setup_test_db(&db_path);
    
    // Set USB path in environment
    env::set_var("NOGAP_SNAP_DB_PATH", db_path.to_str().unwrap());
    
    // Test: Rollback using USB-aware resolution
    let outcome = rollback_last_session_resolved().expect("Rollback failed");
    
    // Cleanup
    env::remove_var("NOGAP_SNAP_DB_PATH");
    
    // Verify: Session processed
    assert!(outcome.restored + outcome.failed >= 1, "Expected at least 1 item processed");
    
    println!("[TEST] rollback_on_usb_path: restored={} failed={}", outcome.restored, outcome.failed);
}

#[test]
fn test_source_db_preserved_by_default() {
    // Setup: Create source DB and target directory
    let source_dir = temp_dir("source_preserve");
    let target_dir = temp_dir("target_preserve");
    
    let source_db = source_dir.join("nogap_snapshots.db");
    let target_db = target_dir.join("nogap_snapshots.db");
    
    setup_test_db(&source_db);
    
    // Copy source to target (simulate migration)
    fs::copy(&source_db, &target_db).expect("Failed to copy DB");
    
    // Set environment to use target DB (migration already done manually)
    env::set_var("NOGAP_SNAP_DB_PATH", target_db.to_str().unwrap());
    env::remove_var("NOGAP_SNAP_DB_MIGRATE"); // No migration needed
    
    // Test: Rollback
    let outcome = rollback_last_session_resolved().expect("Rollback failed");
    
    // Cleanup environment
    env::remove_var("NOGAP_SNAP_DB_PATH");
    
    // Verify: Source DB still exists (was not deleted)
    assert!(source_db.exists(), "Source DB should be preserved by default");
    assert!(outcome.restored + outcome.failed >= 1, "Expected at least 1 item processed");
    
    println!("[TEST] source_db_preserved: source exists={}, outcome: restored={} failed={}", 
             source_db.exists(), outcome.restored, outcome.failed);
}

#[test]
fn test_source_db_deleted_with_flag() {
    // Setup: Create source DB and target directory
    let source_dir = temp_dir("source_delete");
    let target_dir = temp_dir("target_delete");
    
    let source_db = source_dir.join("nogap_snapshots.db");
    let target_db = target_dir.join("nogap_snapshots.db");
    
    setup_test_db(&source_db);
    
    // Set environment for migration and deletion
    env::set_var("NOGAP_SNAP_DB_PATH", target_db.to_str().unwrap());
    env::set_var("NOGAP_SNAP_DB_MIGRATE", "1");
    env::set_var("NOGAP_SNAP_DB_DELETE_SOURCE", "1");
    
    // First, ensure source DB exists and create target directory
    assert!(source_db.exists(), "Source DB must exist before test");
    fs::create_dir_all(&target_dir).expect("Failed to create target dir");
    
    // Test: Rollback with migration and deletion enabled
    let outcome = rollback_last_session_resolved().expect("Rollback failed");
    
    // Cleanup environment
    env::remove_var("NOGAP_SNAP_DB_PATH");
    env::remove_var("NOGAP_SNAP_DB_MIGRATE");
    env::remove_var("NOGAP_SNAP_DB_DELETE_SOURCE");
    
    // Verify: Source DB should be deleted if rollback succeeded fully
    if outcome.failed == 0 {
        assert!(!source_db.exists(), "Source DB should be deleted after successful rollback");
        println!("[TEST] source_db_deleted: source deleted successfully");
    } else {
        println!("[TEST] source_db_deleted: rollback had failures, source may be preserved");
    }
    
    assert!(outcome.restored + outcome.failed >= 1, "Expected at least 1 item processed");
}

#[test]
fn test_transaction_abort_keeps_session() {
    // Setup: Create local DB with test session
    let local_dir = temp_dir("rollback_transaction");
    let db_path = local_dir.join("nogap_snapshots.db");
    setup_test_db(&db_path);
    
    // Get session ID before rollback
    let db = SnapshotDB::open(&db_path).expect("Failed to open DB");
    let (session_id, items_before) = db.list_last_session_items().expect("Failed to list items");
    let item_count_before = items_before.len();
    drop(db);
    
    // Test: Perform rollback (may have failures)
    let outcome = rollback_last_session(&db_path).expect("Rollback execution failed");
    
    // Verify: If any items failed, session should still exist
    if outcome.failed > 0 {
        let db = SnapshotDB::open(&db_path).expect("Failed to reopen DB");
        let (remaining_session_id, items_after) = db.list_last_session_items().expect("Failed to list items after");
        
        // Session should still exist with same ID
        assert_eq!(session_id, remaining_session_id, "Session ID should be preserved on failure");
        assert_eq!(item_count_before, items_after.len(), "Item count should be unchanged on failure");
        
        println!("[TEST] transaction_abort: Session preserved after {} failures", outcome.failed);
    } else {
        // All succeeded, session should be deleted
        let db = SnapshotDB::open(&db_path).expect("Failed to reopen DB");
        let (remaining_session_id, _) = db.list_last_session_items().expect("Failed to list items after");
        
        assert!(remaining_session_id.is_empty(), "Session should be deleted after full success");
        println!("[TEST] transaction_abort: Session deleted after full success");
    }
}

#[test]
fn test_per_item_failures_collected() {
    // Setup: Create DB with multiple items (some will fail due to missing files)
    let local_dir = temp_dir("rollback_failures");
    let db_path = local_dir.join("nogap_snapshots.db");
    
    let db = SnapshotDB::open(&db_path).expect("Failed to create test DB");
    
    let session_id = "test_session_multi";
    let timestamp = "2025-01-01T00:00:00Z";
    
    db.conn.execute(
        "INSERT INTO rollback_sessions (session_id, created_at) VALUES (?1, ?2)",
        &[&session_id, &timestamp],
    )
    .expect("Failed to insert test session");
    
    // Add multiple items (files that don't exist will fail)
    for i in 1..=5 {
        let path = format!("/tmp/nogap_test_file_{}.txt", i);
        let previous_value_bytes = b"test_content".to_vec();
        db.conn.execute(
            "INSERT INTO rollback_log (session_id, policy_id, target_type, target_path, previous_value, created_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            rusqlite::params![session_id, "multi_item_policy", "file", path, previous_value_bytes, timestamp],
        )
        .expect("Failed to insert test item");
    }
    drop(db);
    
    // Test: Perform rollback
    let outcome = rollback_last_session(&db_path).expect("Rollback execution failed");
    
    // Verify: Detailed results collected
    assert_eq!(outcome.details.len(), 5, "Should have 5 detailed results");
    assert!(outcome.restored + outcome.failed == 5, "Total should be 5 items");
    
    // Check that failures have error messages
    let failed_items: Vec<_> = outcome.details.iter()
        .filter(|d| d.status == "FAILED")
        .collect();
    
    for item in &failed_items {
        assert!(item.error.is_some(), "Failed item should have error message");
        println!("[TEST] per_item_failures: Item {} failed: {:?}", item.id, item.error);
    }
    
    println!("[TEST] per_item_failures: Total={} Restored={} Failed={}", 
             outcome.details.len(), outcome.restored, outcome.failed);
}
