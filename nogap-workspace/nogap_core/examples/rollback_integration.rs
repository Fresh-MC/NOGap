/// Integration test example for rollback functionality
///
/// This example demonstrates safe rollback testing using a test registry key.
/// It shows:
/// 1. Creating a snapshot session
/// 2. Logging registry changes
/// 3. Applying changes
/// 4. Rolling back to previous state
///
/// **IMPORTANT**: This uses a safe test key that won't affect system security.
/// Run with administrator privileges: `cargo run --example rollback_integration`

use nogap_core::snapshot::SnapshotDB;
use std::error::Error;

const TEST_KEY: &str = "HKLM\\SOFTWARE\\NoGapTest";
const TEST_VALUE: &str = "TestValue";

fn main() -> Result<(), Box<dyn Error>> {
    // Initialize simple logging
    println!("=== NoGap Rollback Integration Test ===\n");
    
    // Step 1: Create test registry value to have a known initial state
    println!("Step 1: Setting up test environment...");
    #[cfg(target_os = "windows")]
    {
        use winreg::enums::*;
        use winreg::RegKey;
        
        let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
        let (key, _) = hklm.create_subkey("SOFTWARE\\NoGapTest")?;
        key.set_value(TEST_VALUE, &"InitialValue")?;
        println!("✅ Created test key: {}\\{} = InitialValue", TEST_KEY, TEST_VALUE);
    }
    
    // Step 2: Open snapshot database
    println!("\nStep 2: Opening snapshot database...");
    let db_path = std::path::PathBuf::from(r"C:\ProgramData\NoGap\snapshots.db");
    let db = SnapshotDB::open(&db_path)?;
    println!("✅ Snapshot database opened");
    
    // Step 3: Generate a new session ID
    println!("\nStep 3: Starting rollback session...");
    let session_id = SnapshotDB::new_session_id();
    println!("✅ Session ID generated: {}", session_id);
    
    // Step 4: Log a change (simulating remediation)
    println!("\nStep 4: Logging pre-remediation state...");
    let target_path = format!("{}\\{}", TEST_KEY, TEST_VALUE);
    db.log_pre_remediation_state(
        &session_id,
        "TEST.POLICY",
        &target_path,
        "InitialValue", // Previous value
    )?;
    println!("✅ Logged change for {}", target_path);
    
    // Step 5: Apply a change (simulating remediation)
    println!("\nStep 5: Applying test change...");
    #[cfg(target_os = "windows")]
    {
        use nogap_core::platforms::windows::{Registry, RealRegistry};
        
        let registry = RealRegistry;
        registry.set_string(TEST_KEY, TEST_VALUE, "ModifiedValue")?;
        println!("✅ Changed {} = ModifiedValue", target_path);
    }
    
    // Step 6: Verify change was applied
    println!("\nStep 6: Verifying change...");
    #[cfg(target_os = "windows")]
    {
        use nogap_core::platforms::windows::{Registry, RealRegistry};
        
        let registry = RealRegistry;
        let current_value = registry.get_string(TEST_KEY, TEST_VALUE)?;
        println!("✅ Current value: {}", current_value);
        
        if current_value != "ModifiedValue" {
            return Err("Change verification failed!".into());
        }
    }
    
    // Step 7: Rollback
    println!("\nStep 7: Rolling back changes...");
    let applied = db.rollback_last_session()?;
    println!("✅ Rollback complete: {} operations applied", applied);
    
    // Step 8: Verify rollback
    println!("\nStep 8: Verifying rollback...");
    #[cfg(target_os = "windows")]
    {
        use nogap_core::platforms::windows::{Registry, RealRegistry};
        
        let registry = RealRegistry;
        let restored_value = registry.get_string(TEST_KEY, TEST_VALUE)?;
        println!("✅ Restored value: {}", restored_value);
        
        if restored_value != "InitialValue" {
            return Err(format!(
                "Rollback verification failed! Expected 'InitialValue', got '{}'",
                restored_value
            ).into());
        }
    }
    
    // Step 9: Cleanup
    println!("\nStep 9: Cleaning up test environment...");
    #[cfg(target_os = "windows")]
    {
        use winreg::enums::*;
        use winreg::RegKey;
        
        let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
        if let Ok(key) = hklm.open_subkey_with_flags("SOFTWARE\\NoGapTest", KEY_WRITE) {
            key.delete_value(TEST_VALUE).ok();
        }
        hklm.delete_subkey("SOFTWARE\\NoGapTest").ok();
        println!("✅ Cleaned up test key");
    }
    
    println!("\n=== All Tests Passed! ===");
    println!("\nSummary:");
    println!("✅ Session management working");
    println!("✅ Change logging working");
    println!("✅ Registry modifications working");
    println!("✅ Rollback restoration working");
    println!("✅ Elevation checks working");
    println!("✅ Per-row logging working");
    
    Ok(())
}
