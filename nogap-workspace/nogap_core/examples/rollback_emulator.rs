/// Rollback Emulator
///
/// This tool simulates the exact rollback process from the command line
/// without requiring the dashboard UI. Useful for testing and debugging.
///
/// Usage:
///   cargo run --example rollback_emulator -- --run

use nogap_core::engine::rollback_last_session;
use std::env;
use std::path::PathBuf;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();
    
    println!("╔════════════════════════════════════════════════════════════════╗");
    println!("║          ROLLBACK EMULATOR (CLI MODE)                         ║");
    println!("╚════════════════════════════════════════════════════════════════╝");
    println!();
    
    if args.len() < 2 || args[1] != "--run" {
        eprintln!("Usage:");
        eprintln!("  {} --run", args[0]);
        eprintln!();
        eprintln!("This will execute rollback on the last session in the database.");
        eprintln!("Requires Administrator/root privileges.");
        std::process::exit(1);
    }
    
    // Define database path
    let db_path = PathBuf::from(r"C:\ProgramData\NoGap\snapshots.db");
    
    println!("Database: {}", db_path.display());
    
    // Check if database exists
    if !db_path.exists() {
        eprintln!();
        eprintln!("❌ Database file does not exist!");
        eprintln!("   Path: {}", db_path.display());
        eprintln!();
        eprintln!("   Create sessions by:");
        eprintln!("   1. Running remediation, or");
        eprintln!("   2. Using rollback_injector tool");
        std::process::exit(1);
    }
    
    println!();
    println!("═══════════════════════════════════════════════════════════════");
    println!("STARTING ROLLBACK");
    println!("═══════════════════════════════════════════════════════════════");
    println!();
    
    // Run rollback using the actual engine function
    match rollback_last_session(&db_path) {
        Ok(outcome) => {
            println!();
            println!("═══════════════════════════════════════════════════════════════");
            println!("ROLLBACK COMPLETED");
            println!("═══════════════════════════════════════════════════════════════");
            println!();
            println!("  ✅ Restored: {}", outcome.restored);
            println!("  ❌ Failed:   {}", outcome.failed);
            println!();
            
            if outcome.failed > 0 {
                println!("Failed items:");
                for detail in &outcome.details {
                    if detail.status != "ok" {
                        println!("  - id={} type={} path={}",
                            detail.id, detail.target_type, detail.target_path);
                        if let Some(ref err) = detail.error {
                            println!("    Error: {}", err);
                        }
                    }
                }
                println!();
            }
            
            if outcome.restored > 0 {
                println!("Restored items:");
                for detail in &outcome.details {
                    if detail.status == "ok" {
                        println!("  ✓ id={} type={} path={}",
                            detail.id, detail.target_type, detail.target_path);
                    }
                }
                println!();
            }
            
            if outcome.restored == 0 && outcome.failed == 0 {
                println!("  ⚠️  No sessions found to rollback");
                println!();
            }
            
            println!("═══════════════════════════════════════════════════════════════");
            
            if outcome.failed > 0 {
                std::process::exit(1);
            }
        }
        Err(e) => {
            eprintln!();
            eprintln!("═══════════════════════════════════════════════════════════════");
            eprintln!("ROLLBACK FAILED");
            eprintln!("═══════════════════════════════════════════════════════════════");
            eprintln!();
            eprintln!("  ❌ Error: {}", e);
            eprintln!();
            eprintln!("Common causes:");
            eprintln!("  - Insufficient privileges (run as Administrator/root)");
            eprintln!("  - Database locked by another process");
            eprintln!("  - File system permissions");
            eprintln!("  - Corrupted database");
            eprintln!();
            eprintln!("═══════════════════════════════════════════════════════════════");
            std::process::exit(1);
        }
    }
    
    Ok(())
}
