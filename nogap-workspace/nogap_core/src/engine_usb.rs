//! USB-aware helper functions for rollback orchestration
//!
//! This module provides private helper functions for managing source database
//! deletion during USB-aware rollback operations.

use anyhow::{Context, Result as AnyhowResult};
use std::fs;
use std::path::Path;

/// Checks if source database deletion is requested via environment variable
///
/// Returns `true` if `NOGAP_SNAP_DB_DELETE_SOURCE=1` is set, `false` otherwise.
///
/// # Example
/// ```no_run
/// if should_delete_source_db() {
///     println!("Source DB deletion enabled");
/// }
/// ```
pub(crate) fn should_delete_source_db() -> bool {
    std::env::var("NOGAP_SNAP_DB_DELETE_SOURCE")
        .map(|v| v == "1")
        .unwrap_or(false)
}

/// Attempts to delete the source database file after successful migration and rollback
///
/// This function performs an atomic filesystem remove operation with comprehensive
/// error handling. It should only be called when:
/// 1. Rollback completed successfully (failed == 0)
/// 2. Database was migrated (migration_info.was_migrated == true)
/// 3. NOGAP_SNAP_DB_DELETE_SOURCE=1 environment variable is set
///
/// # Safety
/// - Verifies file exists before attempting deletion
/// - Uses atomic `fs::remove_file()` operation
/// - Provides detailed error context for troubleshooting
/// - Does NOT modify database state (only filesystem)
///
/// # Arguments
/// * `source_path` - Path to the source database file to delete
///
/// # Returns
/// - `Ok(())` if deletion succeeded or file already doesn't exist
/// - `Err(...)` if deletion failed (file locked, permissions, etc.)
///
/// # Example
/// ```no_run
/// # use std::path::Path;
/// # use nogap_core::engine_usb::attempt_delete_source_db;
/// let source = Path::new("C:\\ProgramData\\NoGap\\snapshots.db");
/// 
/// match attempt_delete_source_db(source) {
///     Ok(()) => println!("✅ Source DB deleted"),
///     Err(e) => eprintln!("⚠️  Failed to delete source: {}", e),
/// }
/// ```
pub(crate) fn attempt_delete_source_db(source_path: &Path) -> AnyhowResult<()> {
    println!("🗑️  [rollback][delete_source] Attempting to delete source DB: {}", source_path.display());
    
    // Check if file exists
    if !source_path.exists() {
        println!("ℹ️  [rollback][delete_source] Source DB already deleted or doesn't exist");
        return Ok(());
    }
    
    // Verify it's a file (not a directory)
    if !source_path.is_file() {
        return Err(anyhow::anyhow!(
            "Source path is not a file: {}",
            source_path.display()
        ));
    }
    
    // Get file size for logging
    let metadata = fs::metadata(source_path)
        .with_context(|| format!(
            "Failed to get metadata for source DB: {}",
            source_path.display()
        ))?;
    
    let size_kb = metadata.len() as f64 / 1024.0;
    println!("📊 [rollback][delete_source] Source DB size: {:.2} KB ({} bytes)", 
        size_kb, metadata.len());
    
    // Perform atomic deletion
    fs::remove_file(source_path)
        .with_context(|| format!(
            "Failed to delete source database file: {}. \
             File may be locked by another process or insufficient permissions.",
            source_path.display()
        ))?;
    
    println!("✅ [rollback][delete_source] Successfully deleted source DB: {}", source_path.display());
    
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs::File;
    use tempfile::TempDir;
    
    #[test]
    fn test_should_delete_source_db_false_by_default() {
        std::env::remove_var("NOGAP_SNAP_DB_DELETE_SOURCE");
        assert!(!should_delete_source_db());
    }
    
    #[test]
    fn test_should_delete_source_db_true_when_set() {
        std::env::set_var("NOGAP_SNAP_DB_DELETE_SOURCE", "1");
        assert!(should_delete_source_db());
        std::env::remove_var("NOGAP_SNAP_DB_DELETE_SOURCE");
    }
    
    #[test]
    fn test_should_delete_source_db_false_when_not_1() {
        std::env::set_var("NOGAP_SNAP_DB_DELETE_SOURCE", "0");
        assert!(!should_delete_source_db());
        
        std::env::set_var("NOGAP_SNAP_DB_DELETE_SOURCE", "true");
        assert!(!should_delete_source_db());
        
        std::env::remove_var("NOGAP_SNAP_DB_DELETE_SOURCE");
    }
    
    #[test]
    fn test_attempt_delete_source_db_success() {
        let temp_dir = TempDir::new().unwrap();
        let test_file = temp_dir.path().join("test.db");
        
        // Create a test file
        File::create(&test_file).unwrap();
        assert!(test_file.exists());
        
        // Delete it
        let result = attempt_delete_source_db(&test_file);
        assert!(result.is_ok(), "Failed to delete: {:?}", result);
        assert!(!test_file.exists());
    }
    
    #[test]
    fn test_attempt_delete_source_db_nonexistent_ok() {
        let temp_dir = TempDir::new().unwrap();
        let nonexistent = temp_dir.path().join("nonexistent.db");
        
        // Should succeed (idempotent)
        let result = attempt_delete_source_db(&nonexistent);
        assert!(result.is_ok());
    }
    
    #[test]
    fn test_attempt_delete_source_db_directory_fails() {
        let temp_dir = TempDir::new().unwrap();
        let dir_path = temp_dir.path().join("test_dir");
        fs::create_dir(&dir_path).unwrap();
        
        // Should fail - it's a directory
        let result = attempt_delete_source_db(&dir_path);
        assert!(result.is_err());
        assert!(result.unwrap_err().to_string().contains("not a file"));
    }
}
