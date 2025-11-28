/// USB-Aware Snapshot DB Path Resolver Demo
///
/// This example demonstrates the new `resolve_snapshot_db_path()` function
/// which intelligently resolves where the snapshot database should be stored,
/// with support for USB drives.
///
/// Run this example:
///   cargo run --example usb_db_path_demo
///
/// Test with environment variable:
///   $env:NOGAP_SNAP_DB_PATH="C:\CustomPath\snapshots.db"
///   cargo run --example usb_db_path_demo

use nogap_core::snapshot::resolve_snapshot_db_path;
use std::env;

fn main() {
    println!("\n╔════════════════════════════════════════════════════════════╗");
    println!("║     USB-Aware Snapshot DB Path Resolver Demo              ║");
    println!("╚════════════════════════════════════════════════════════════╝\n");
    
    // Check for environment variable
    println!("🔍 Checking environment variable NOGAP_SNAP_DB_PATH...");
    match env::var("NOGAP_SNAP_DB_PATH") {
        Ok(val) => println!("   ✅ Set to: {}", val),
        Err(_) => println!("   ℹ️  Not set"),
    }
    
    println!();
    
    // Resolve the path
    println!("🔍 Resolving snapshot database path...");
    println!();
    
    match resolve_snapshot_db_path() {
        Ok(path) => {
            println!("✅ Resolved database path:");
            println!("   📁 {}", path.display());
            println!();
            
            // Check if file exists
            if path.exists() {
                println!("   ✅ Database file exists");
                
                // Get file size
                if let Ok(metadata) = std::fs::metadata(&path) {
                    let size = metadata.len();
                    println!("   📊 Size: {} bytes ({:.2} KB)", size, size as f64 / 1024.0);
                }
            } else {
                println!("   ℹ️  Database file does not exist yet");
                println!("   💡 It will be created on first use");
            }
            
            println!();
            
            // Show parent directory
            if let Some(parent) = path.parent() {
                println!("   📂 Parent directory: {}", parent.display());
                
                if parent.exists() {
                    println!("   ✅ Parent directory exists");
                } else {
                    println!("   ⚠️  Parent directory will need to be created");
                }
            }
        }
        Err(e) => {
            eprintln!("❌ Failed to resolve database path: {}", e);
            std::process::exit(1);
        }
    }
    
    println!();
    println!("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
    println!("Priority Order:");
    println!("  1️⃣  Environment variable: NOGAP_SNAP_DB_PATH");
    println!("  2️⃣  USB drive with marker: <USB>/NoGap/rollback/snapshots.db");
    println!("  3️⃣  Default local path:");
    
    #[cfg(windows)]
    println!("     Windows: C:\\ProgramData\\NoGap\\snapshots.db");
    
    #[cfg(not(windows))]
    println!("     Unix: /var/lib/nogap/snapshots.db");
    
    println!("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━");
    println!();
    
    println!("💡 Tips:");
    println!("   • To use a custom path:");
    
    #[cfg(windows)]
    println!(r#"     $env:NOGAP_SNAP_DB_PATH="C:\CustomPath\snapshots.db""#);
    
    #[cfg(not(windows))]
    println!(r#"     export NOGAP_SNAP_DB_PATH="/custom/path/snapshots.db""#);
    
    println!("   • To use USB drive:");
    println!("     1. Create directory: <USB>/NoGap/rollback/");
    println!("     2. Ensure USB is writable");
    println!("     3. Database will be auto-detected");
    println!();
}
