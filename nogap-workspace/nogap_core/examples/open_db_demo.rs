//! Demo: SnapshotDB::open_resolved() with Migration Support
//!
//! This example demonstrates:
//! - Automatic database path resolution (env var → USB → default)
//! - Migration information tracking
//! - WAL mode and foreign keys verification
//! - Basic database operations
//!
//! Usage:
//!   cargo run --example open_db_demo
//!   
//!   # With custom path:
//!   set NOGAP_SNAP_DB_PATH=C:\temp\custom.db
//!   cargo run --example open_db_demo
//!   
//!   # With migration enabled:
//!   set NOGAP_SNAP_DB_MIGRATE=1
//!   cargo run --example open_db_demo

use nogap_core::snapshot::SnapshotDB;
use anyhow::Result;

fn main() -> Result<()> {
    println!("╔════════════════════════════════════════════════════════╗");
    println!("║  NoGap SnapshotDB::open_resolved() Demo              ║");
    println!("╚════════════════════════════════════════════════════════╝\n");
    
    // Check environment variables
    println!("📋 Environment Variables:");
    match std::env::var("NOGAP_SNAP_DB_PATH") {
        Ok(path) => println!("   NOGAP_SNAP_DB_PATH = {}", path),
        Err(_) => println!("   NOGAP_SNAP_DB_PATH = <not set>"),
    }
    
    match std::env::var("NOGAP_SNAP_DB_MIGRATE") {
        Ok(val) => println!("   NOGAP_SNAP_DB_MIGRATE = {}", val),
        Err(_) => println!("   NOGAP_SNAP_DB_MIGRATE = <not set>"),
    }
    println!();
    
    // Open database with automatic path resolution
    println!("🔍 Opening database with automatic path resolution...");
    let db = SnapshotDB::open_resolved()?;
    println!("✅ Database opened successfully!\n");
    
    // Display migration information
    println!("📊 Migration Information:");
    if let Some(info) = db.migration_info() {
        println!("   📍 Target Path: {}", info.target_path.display());
        println!("   🕐 Timestamp: {}", info.timestamp);
        
        if info.was_migrated {
            println!("   🚚 Migration: YES");
            if let Some(source) = &info.source_path {
                println!("   📤 Source Path: {}", source.display());
            }
        } else {
            println!("   🚚 Migration: NO (opened at resolved location)");
        }
    } else {
        println!("   ℹ️  Database opened via direct open() - no migration info");
    }
    println!();
    
    // Verify database file exists
    if let Some(info) = db.migration_info() {
        if info.target_path.exists() {
            let metadata = std::fs::metadata(&info.target_path)?;
            let size_kb = metadata.len() as f64 / 1024.0;
            println!("📁 Database File:");
            println!("   ✅ File exists: {}", info.target_path.display());
            println!("   📊 Size: {:.2} KB ({} bytes)", size_kb, metadata.len());
        } else {
            println!("⚠️  Database file not found (created in-memory?)");
        }
        println!();
    }
    
    // Verify WAL mode and foreign keys
    println!("⚙️  Database Configuration:");
    
    let journal_mode: String = db.conn.pragma_query_value(None, "journal_mode", |row| row.get(0))?;
    println!("   📝 Journal Mode: {}", journal_mode);
    
    let foreign_keys: bool = db.conn.pragma_query_value(None, "foreign_keys", |row| row.get(0))?;
    println!("   🔗 Foreign Keys: {}", if foreign_keys { "ON" } else { "OFF" });
    
    let auto_vacuum: i32 = db.conn.pragma_query_value(None, "auto_vacuum", |row| row.get(0))?;
    let auto_vacuum_str = match auto_vacuum {
        0 => "NONE",
        1 => "FULL",
        2 => "INCREMENTAL",
        _ => "UNKNOWN",
    };
    println!("   🧹 Auto Vacuum: {} ({})", auto_vacuum, auto_vacuum_str);
    println!();
    
    // Show database statistics
    println!("📈 Database Statistics:");
    
    let session_count: i64 = db.conn.query_row(
        "SELECT COUNT(*) FROM rollback_sessions",
        [],
        |row| row.get(0),
    )?;
    println!("   📋 Total Sessions: {}", session_count);
    
    let log_count: i64 = db.conn.query_row(
        "SELECT COUNT(*) FROM rollback_log",
        [],
        |row| row.get(0),
    )?;
    println!("   📝 Total Log Entries: {}", log_count);
    
    // Show most recent session if exists
    if session_count > 0 {
        let (last_session_id, items) = db.list_last_session_items()?;
        if !last_session_id.is_empty() {
            println!("   🔍 Last Session ID: {}", last_session_id);
            println!("   📊 Last Session Entries: {}", items.len());
            
            // Show first 3 entries
            if !items.is_empty() {
                println!("\n   Recent Entries:");
                for (i, item) in items.iter().take(3).enumerate() {
                    println!("      {}. {} ({})", 
                        i + 1, 
                        item.target_path,
                        item.target_type
                    );
                }
                if items.len() > 3 {
                    println!("      ... and {} more", items.len() - 3);
                }
            }
        }
    }
    println!();
    
    // Demo: Create a test session
    println!("🔧 Demo: Creating Test Session...");
    let test_session = db.begin_session()?;
    println!("   ✅ Session created: {}", test_session);
    
    // Try to log an entry - handle schema errors gracefully
    match db.log_pre_remediation_state(
        &test_session,
        "DEMO.1.a",
        "HKLM\\Software\\NoGap\\Demo",
        "demo_value",
    ) {
        Ok(_) => println!("   ✅ Logged test entry"),
        Err(e) if e.to_string().contains("no column named") => {
            println!("   ⚠️  Database schema outdated - please delete existing DB file");
            println!("   ℹ️  Run: del \"{}\"", 
                if let Some(info) = db.migration_info() {
                    info.target_path.display().to_string()
                } else {
                    String::from("C:\\ProgramData\\NoGap\\snapshots.db")
                }
            );
        }
        Err(e) => return Err(e),
    }
    println!();
    
    // Usage tips
    println!("💡 Usage Tips:");
    println!("   1. Set NOGAP_SNAP_DB_PATH to override default location");
    println!("   2. Set NOGAP_SNAP_DB_MIGRATE=1 to enable auto-migration to USB");
    println!("   3. Place NoGap/rollback/ folder on USB for auto-detection");
    println!("   4. WAL mode enables better concurrency and crash recovery");
    println!("   5. Foreign keys ensure referential integrity");
    println!();
    
    println!("✅ Demo completed successfully!");
    
    Ok(())
}
