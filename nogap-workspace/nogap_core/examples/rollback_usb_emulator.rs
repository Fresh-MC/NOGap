//! USB-Aware Rollback Emulator Example
//!
//! This example demonstrates the USB-aware rollback orchestration system implemented in Stage 3.
//! It shows how `rollback_last_session_resolved()` works with environment variables to:
//! 1. Automatically detect USB drives and find snapshot databases
//! 2. Migrate databases from USB to local storage when requested
//! 3. Perform rollback operations with transaction safety
//! 4. Optionally delete source databases after successful migration and rollback
//!
//! # Usage
//!
//! Basic rollback (local DB):
//! ```bash
//! cargo run --example rollback_usb_emulator
//! ```
//!
//! Rollback from USB with migration:
//! ```bash
//! NOGAP_SNAP_DB_PATH=/media/usb/nogap_snapshots.db \
//! NOGAP_SNAP_DB_MIGRATE=1 \
//! cargo run --example rollback_usb_emulator
//! ```
//!
//! Rollback with migration and source deletion:
//! ```bash
//! NOGAP_SNAP_DB_PATH=/media/usb/nogap_snapshots.db \
//! NOGAP_SNAP_DB_MIGRATE=1 \
//! NOGAP_SNAP_DB_DELETE_SOURCE=1 \
//! cargo run --example rollback_usb_emulator
//! ```

use nogap_core::engine::rollback_last_session_resolved;
use nogap_core::snapshot::SnapshotDB;
use std::env;
use std::fs;
use std::path::PathBuf;

fn main() -> anyhow::Result<()> {
    println!("═══════════════════════════════════════════════════════════════");
    println!("    NOGap USB-Aware Rollback Emulator (Stage 3 Demo)");
    println!("═══════════════════════════════════════════════════════════════\n");
    
    // Display current environment configuration
    println!("📋 Environment Configuration:");
    println!("  NOGAP_SNAP_DB_PATH:          {}", env::var("NOGAP_SNAP_DB_PATH").unwrap_or_else(|_| "(not set - using default)".into()));
    println!("  NOGAP_SNAP_DB_MIGRATE:       {}", env::var("NOGAP_SNAP_DB_MIGRATE").unwrap_or_else(|_| "(not set - no migration)".into()));
    println!("  NOGAP_SNAP_DB_DELETE_SOURCE: {}", env::var("NOGAP_SNAP_DB_DELETE_SOURCE").unwrap_or_else(|_| "(not set - preserve source)".into()));
    println!();
    
    // Check if demo DB exists, otherwise create one
    let demo_db_path = get_or_create_demo_db()?;
    println!("📂 Using demo database: {}", demo_db_path.display());
    println!();
    
    // Display database contents before rollback
    display_db_contents(&demo_db_path)?;
    println!();
    
    // Perform USB-aware rollback
    println!("🔄 Starting USB-aware rollback...");
    println!("───────────────────────────────────────────────────────────────");
    
    match rollback_last_session_resolved() {
        Ok(outcome) => {
            println!("───────────────────────────────────────────────────────────────");
            println!("✅ Rollback completed successfully!");
            println!();
            
            println!("📊 Rollback Summary:");
            println!("  Total Items:     {}", outcome.details.len());
            println!("  Restored:        {}", outcome.restored);
            println!("  Failed:          {}", outcome.failed);
            println!();
            
            if !outcome.details.is_empty() {
                println!("📝 Detailed Results:");
                println!("  ┌─────┬──────────────┬─────────────────────────────────┬──────────┐");
                println!("  │ ID  │ Type         │ Path                            │ Status   │");
                println!("  ├─────┼──────────────┼─────────────────────────────────┼──────────┤");
                
                for detail in &outcome.details {
                    let status_icon = if detail.status == "OK" { "✓" } else { "✗" };
                    let path_truncated = truncate_string(&detail.target_path, 31);
                    let type_padded = format!("{:<12}", detail.target_type);
                    
                    println!("  │ {:<3} │ {} │ {:<31} │ {} {:<6} │",
                             detail.id,
                             type_padded,
                             path_truncated,
                             status_icon,
                             detail.status);
                    
                    if let Some(err) = &detail.error {
                        let err_truncated = truncate_string(err, 70);
                        println!("  │     │              │   Error: {:<58} │",
                                 err_truncated);
                    }
                }
                println!("  └─────┴──────────────┴─────────────────────────────────┴──────────┘");
            }
            
            println!();
            println!("═══════════════════════════════════════════════════════════════");
            println!("    Rollback emulation complete");
            println!("═══════════════════════════════════════════════════════════════");
        }
        Err(e) => {
            println!("───────────────────────────────────────────────────────────────");
            println!("❌ Rollback failed!");
            println!("   Error: {}", e);
            println!();
            println!("   This may be expected if:");
            println!("   - No snapshot database exists at the resolved path");
            println!("   - The database has no recorded sessions");
            println!("   - Database migration failed (check paths and permissions)");
            println!();
            println!("═══════════════════════════════════════════════════════════════");
            return Err(e);
        }
    }
    
    Ok(())
}

/// Get or create a demo database for testing
fn get_or_create_demo_db() -> anyhow::Result<PathBuf> {
    // Check if user specified a custom path
    if let Ok(custom_path) = env::var("NOGAP_SNAP_DB_PATH") {
        let path = PathBuf::from(custom_path);
        if path.exists() {
            return Ok(path);
        }
    }
    
    // Otherwise, create a temporary demo database
    let temp_dir = env::temp_dir().join("nogap_rollback_demo");
    fs::create_dir_all(&temp_dir)?;
    
    let demo_db = temp_dir.join("nogap_snapshots.db");
    
    if !demo_db.exists() {
        println!("ℹ️  Creating demo database with sample data...");
        create_demo_database(&demo_db)?;
    }
    
    Ok(demo_db)
}

/// Create a demo database with sample snapshot data
fn create_demo_database(db_path: &PathBuf) -> anyhow::Result<()> {
    let db = SnapshotDB::open(db_path)?;
    
    // Create a sample session
    let session_id = "demo_session_2025_01_16";
    let timestamp = "2025-01-16T12:00:00Z";
    
    db.conn.execute(
        "INSERT INTO rollback_sessions (session_id, created_at) VALUES (?1, ?2)",
        &[&session_id, &timestamp],
    )?;
    
    // Add sample snapshot items
    let items = vec![
        ("file", "/etc/ssh/sshd_config", "PermitRootLogin yes\nPasswordAuthentication yes"),
        ("file", "/etc/security/limits.conf", "* soft nofile 1024\n* hard nofile 4096"),
        ("sysctl", "net.ipv4.ip_forward", "0"),
    ];
    
    let item_count = items.len();
    
    for (target_type, target_path, previous_value) in items {
        let previous_value_bytes = previous_value.as_bytes().to_vec();
        db.conn.execute(
            "INSERT INTO rollback_log (session_id, policy_id, target_type, target_path, previous_value, created_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            rusqlite::params![session_id, "security_hardening_v1", target_type, target_path, previous_value_bytes, timestamp],
        )?;
    }
    
    println!("   ✓ Demo database created with 1 session and {} items", item_count);
    
    Ok(())
}

/// Display database contents for debugging
fn display_db_contents(db_path: &PathBuf) -> anyhow::Result<()> {
    let db = SnapshotDB::open(db_path)?;
    let (session_id, items) = db.list_last_session_items()?;
    
    if session_id.is_empty() {
        println!("⚠️  No sessions found in database");
        return Ok(());
    }
    
    println!("📦 Current Database Contents:");
    println!("  Session ID: {}", session_id);
    println!("  Item Count: {}", items.len());
    
    if !items.is_empty() {
        println!("  Items:");
        for item in items {
            println!("    - [{}] {} (ID: {})", item.target_type, item.target_path, item.id);
        }
    }
    
    Ok(())
}

/// Truncate a string to a maximum length with ellipsis
fn truncate_string(s: &str, max_len: usize) -> String {
    if s.len() <= max_len {
        s.to_string()
    } else {
        format!("{}...", &s[..max_len - 3])
    }
}
