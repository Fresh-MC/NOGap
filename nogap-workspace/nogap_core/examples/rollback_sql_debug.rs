/// Rollback SQL Debug Utility
///
/// This tool displays the current state of the rollback database
/// in a human-readable format for debugging and verification.
///
/// Usage:
///   cargo run --example rollback_sql_debug

use rusqlite::{Connection, params};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let db_path = r"C:\ProgramData\NoGap\snapshots.db";
    
    println!("╔════════════════════════════════════════════════════════════════╗");
    println!("║          ROLLBACK DATABASE DEBUG UTILITY                       ║");
    println!("╚════════════════════════════════════════════════════════════════╝");
    println!();
    println!("Database: {}", db_path);
    println!();
    
    // Check if database exists
    if !std::path::Path::new(db_path).exists() {
        println!("❌ Database file does not exist!");
        println!("   Create it by running remediation first.");
        return Ok(());
    }
    
    let conn = Connection::open(db_path)?;
    
    // Query all sessions
    println!("═══════════════════════════════════════════════════════════════");
    println!("ROLLBACK SESSIONS");
    println!("═══════════════════════════════════════════════════════════════");
    println!();
    
    let mut stmt = conn.prepare(
        "SELECT session_id, created_at FROM rollback_sessions ORDER BY created_at DESC"
    )?;
    
    let sessions: Vec<(String, String)> = stmt
        .query_map([], |row| {
            Ok((row.get(0)?, row.get(1)?))
        })?
        .collect::<Result<Vec<_>, _>>()?;
    
    if sessions.is_empty() {
        println!("  (No sessions found)");
        println!();
    } else {
        for (idx, (session_id, created_at)) in sessions.iter().enumerate() {
            println!("SESSION #{}: {}", idx + 1, session_id);
            println!("  Created: {}", created_at);
            
            // Count log entries for this session
            let count: i64 = conn.query_row(
                "SELECT COUNT(*) FROM rollback_log WHERE session_id = ?1",
                params![session_id],
                |row| row.get(0),
            )?;
            
            println!("  Log entries: {}", count);
            println!();
            
            // Display log entries
            let mut log_stmt = conn.prepare(
                "SELECT id, policy_id, target_type, target_path, previous_value, metadata
                 FROM rollback_log
                 WHERE session_id = ?1
                 ORDER BY id DESC"
            )?;
            
            let entries = log_stmt.query_map(params![session_id], |row| {
                let id: i64 = row.get(0)?;
                let policy_id: Option<String> = row.get(1)?;
                let target_type: String = row.get(2)?;
                let target_path: String = row.get(3)?;
                let previous_value: Option<Vec<u8>> = row.get(4)?;
                let metadata: Option<String> = row.get(5)?;
                
                Ok((id, policy_id, target_type, target_path, previous_value, metadata))
            })?;
            
            for entry in entries {
                let (id, policy_id, target_type, target_path, previous_value, metadata) = entry?;
                
                let prev_str = match previous_value {
                    Some(ref bytes) => format!("{} bytes", bytes.len()),
                    None => "NULL".to_string(),
                };
                
                let meta_str = match metadata {
                    Some(ref m) => format!("\"{}\"", m),
                    None => "NULL".to_string(),
                };
                
                let policy_str = policy_id.unwrap_or_else(|| "NULL".to_string());
                
                println!("    id={:4} {} {} prev={} metadata={}",
                    id, target_type, target_path, prev_str, meta_str);
                println!("           policy={}", policy_str);
                
                // Show content preview for small files
                if let Some(bytes) = previous_value {
                    if bytes.len() <= 100 {
                        if let Ok(text) = String::from_utf8(bytes) {
                            let preview = text.replace('\n', "\\n").replace('\r', "\\r");
                            println!("           content=\"{}\"", preview);
                        }
                    }
                }
            }
            
            println!();
        }
    }
    
    // Database statistics
    println!("═══════════════════════════════════════════════════════════════");
    println!("DATABASE STATISTICS");
    println!("═══════════════════════════════════════════════════════════════");
    println!();
    
    let total_sessions: i64 = conn.query_row(
        "SELECT COUNT(*) FROM rollback_sessions",
        [],
        |row| row.get(0),
    )?;
    
    let total_logs: i64 = conn.query_row(
        "SELECT COUNT(*) FROM rollback_log",
        [],
        |row| row.get(0),
    )?;
    
    println!("  Total sessions: {}", total_sessions);
    println!("  Total log entries: {}", total_logs);
    println!();
    
    // Show file size
    let metadata = std::fs::metadata(db_path)?;
    let size_kb = metadata.len() / 1024;
    println!("  Database size: {} KB", size_kb);
    
    println!();
    println!("═══════════════════════════════════════════════════════════════");
    
    Ok(())
}
