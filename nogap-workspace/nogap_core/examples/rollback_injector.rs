/// Rollback Test Injector
///
/// This tool injects test rollback sessions into the snapshots database
/// for manual verification of rollback functionality.
///
/// Usage:
///   cargo run --example rollback_injector -- --write C:\temp\test.txt "HELLO"
///   cargo run --example rollback_injector -- --delete C:\temp\kill_me.txt

use rusqlite::{Connection, params};
use std::env;
use uuid::Uuid;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();
    
    if args.len() < 3 {
        eprintln!("Usage:");
        eprintln!("  {} --write <file> <content>", args[0]);
        eprintln!("  {} --delete <file>", args[0]);
        eprintln!();
        eprintln!("Examples:");
        eprintln!("  {} --write C:\\temp\\test.txt \"HELLO\"", args[0]);
        eprintln!("  {} --delete C:\\temp\\kill_me.txt", args[0]);
        std::process::exit(1);
    }
    
    let mode = &args[1];
    let target_file = &args[2];
    
    // Open database at production path
    let db_path = r"C:\ProgramData\NoGap\snapshots.db";
    
    println!("[INJECTOR] Opening database: {}", db_path);
    
    let conn = Connection::open(db_path)?;
    
    // Ensure schema exists
    println!("[INJECTOR] Verifying schema...");
    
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
    
    println!("[INJECTOR] Schema verified");
    
    // Generate new session ID
    let session_id = Uuid::new_v4().to_string();
    
    // Insert session
    conn.execute(
        "INSERT INTO rollback_sessions (session_id, created_at)
         VALUES (?1, datetime('now'))",
        params![session_id],
    )?;
    
    println!("[INJECTOR] Created session: {}", session_id);
    
    // Insert rollback log entry based on mode
    match mode.as_str() {
        "--write" => {
            if args.len() < 4 {
                eprintln!("Error: --write requires <file> and <content>");
                std::process::exit(1);
            }
            
            let content = &args[3];
            let content_bytes = content.as_bytes();
            
            conn.execute(
                "INSERT INTO rollback_log
                 (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
                 VALUES (?1, ?2, 'file', ?3, ?4, NULL, datetime('now'))",
                params![session_id, "MANUAL.TEST.WRITE", target_file, content_bytes],
            )?;
            
            println!("[INJECTOR] Inserted WRITE entry:");
            println!("  Target file: {}", target_file);
            println!("  Content: {} ({} bytes)", content, content_bytes.len());
            println!();
            println!("✅ Test session injected successfully!");
            println!();
            println!("Next steps:");
            println!("1. Manually modify the target file:");
            println!("   echo BROKEN > {}", target_file);
            println!("2. Run rollback from dashboard (as Administrator)");
            println!("3. Verify file content restored to: {}", content);
        }
        "--delete" => {
            conn.execute(
                "INSERT INTO rollback_log
                 (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
                 VALUES (?1, ?2, 'file', ?3, NULL, 'NOT_FOUND', datetime('now'))",
                params![session_id, "MANUAL.TEST.DELETE", target_file],
            )?;
            
            println!("[INJECTOR] Inserted DELETE entry:");
            println!("  Target file: {}", target_file);
            println!("  Action: Delete file (restore NOT_FOUND state)");
            println!();
            println!("✅ Test session injected successfully!");
            println!();
            println!("Next steps:");
            println!("1. Manually create the target file:");
            println!("   echo JUNK > {}", target_file);
            println!("2. Run rollback from dashboard (as Administrator)");
            println!("3. Verify file was deleted");
        }
        _ => {
            eprintln!("Error: Unknown mode '{}'", mode);
            eprintln!("Use --write or --delete");
            std::process::exit(1);
        }
    }
    
    println!();
    println!("Session ID: {}", session_id);
    println!("Database: {}", db_path);
    
    Ok(())
}
