// Test program to verify centralized DB path for rollback functionality
// Run with: cargo run --example test_rollback_path

use nogap_core::snapshot::{SnapshotDB, get_db_path};
use std::fs;

fn main() {
    println!("=== Testing Centralized Rollback Database Path ===\n");
    
    // Test 1: Get DB path
    println!("Test 1: Getting centralized DB path...");
    let db_path = match get_db_path() {
        Ok(path) => {
            println!("✅ Centralized DB path: {:?}\n", path);
            path
        }
        Err(e) => {
            eprintln!("❌ Failed to get DB path: {}\n", e);
            return;
        }
    };
    
    // Test 2: Verify path is absolute and canonical
    println!("Test 2: Verifying path is absolute and canonical...");
    if db_path.is_absolute() {
        println!("✅ Path is absolute");
    } else {
        println!("❌ Path is NOT absolute");
    }
    
    let canonical = fs::canonicalize(&db_path).unwrap_or(db_path.clone());
    println!("📂 Canonical path: {:?}\n", canonical);
    
    // Test 3: Open database (simulating remediation)
    println!("Test 3: Opening DB for remediation (log_pre_remediation_state)...");
    let db_path = std::path::PathBuf::from(r"C:\ProgramData\NoGap\snapshots.db");
    let db = match SnapshotDB::open(&db_path) {
        Ok(db) => {
            println!("✅ Database opened successfully\n");
            db
        }
        Err(e) => {
            eprintln!("❌ Failed to open database: {}\n", e);
            return;
        }
    };
    
    // Test 4: Verify DB file exists with assertion
    println!("Test 4: Runtime assertion - DB file exists...");
    match fs::metadata(&db_path) {
        Ok(metadata) => {
            println!("✅ DB file exists");
            println!("📊 Size: {} bytes", metadata.len());
            let canonical2 = fs::canonicalize(&db_path).unwrap_or(db_path.clone());
            println!("📂 Canonical (after open): {:?}", canonical2);
            
            if canonical == canonical2 {
                println!("✅ Path consistency verified\n");
            } else {
                println!("❌ WARNING: Path mismatch!\n");
            }
        }
        Err(e) => {
            eprintln!("❌ DB file does not exist: {}\n", e);
            return;
        }
    }
    
    // Test 5: Log some test data with transaction
    println!("Test 5: Logging test pre-remediation state (with transaction)...");
    let session_id = SnapshotDB::new_session_id();
    println!("Generated session ID: {}", session_id);
    
    match db.log_pre_remediation_state(
        &session_id,
        "TEST.1",
        "HKLM\\SYSTEM\\Test\\Value",
        "original_value",
    ) {
        Ok(()) => println!("✅ Logged test state\n"),
        Err(e) => {
            eprintln!("❌ Failed to log state: {}\n", e);
            return;
        }
    }
    
    // Test 6: Perform rollback (should use same DB path)
    println!("Test 6: Performing rollback (should use same DB path)...");
    match db.rollback_last_session() {
        Ok(count) => println!("✅ Rollback completed: {} operations applied\n", count),
        Err(e) => {
            eprintln!("⚠️ Rollback failed (may be expected): {}\n", e);
        }
    }
    
    println!("=== Test Complete ===");
    println!("\n📋 Summary:");
    println!("1. Both operations should show the SAME DB path in debug logs");
    println!("2. Look for '[DEBUG]' messages showing absolute paths");
    println!("3. Transaction begin/commit messages should appear");
    println!("4. Canonical paths should match between operations");
}
