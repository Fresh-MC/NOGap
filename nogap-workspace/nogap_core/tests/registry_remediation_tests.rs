/// Integration tests for registry remediation and rollback with parent key creation
///
/// These tests verify:
/// 1. Remediation creates new registry subkeys automatically (with parent keys)
/// 2. Deletion of non-existent registry values is idempotent (returns Ok)
/// 3. Service operations handle non-existent services gracefully
///
/// Run with: cargo test -p nogap_core test_registry -- --test-threads=1

#[cfg(test)]
#[cfg(target_os = "windows")]
mod registry_remediation_tests {
    use nogap_core::platforms::windows::{Registry, RealRegistry};
    use winreg::enums::*;
    use winreg::RegKey;

    const TEST_ROOT: &str = "HKCU\\SOFTWARE\\NoGapTestRemediationSuite";
    const TEST_SUBKEY: &str = "HKCU\\SOFTWARE\\NoGapTestRemediationSuite\\Level1\\Level2\\Level3";
    const TEST_VALUE: &str = "TestValue";

    /// Setup: Clean up any existing test keys
    fn cleanup_test_keys() {
        let hkcu = RegKey::predef(HKEY_CURRENT_USER);
        hkcu.delete_subkey_all("SOFTWARE\\NoGapTestRemediationSuite").ok();
    }

    /// Test 1: Remediation creates new subkeys + parent keys automatically
    #[test]
    fn test_remediation_creates_parent_keys() {
        cleanup_test_keys();

        let registry = RealRegistry;
        
        // Write to a deeply nested key that doesn't exist
        // This should create: SOFTWARE\NoGapTestRemediationSuite\Level1\Level2\Level3
        let result = registry.set_dword(TEST_SUBKEY, TEST_VALUE, 12345);
        
        assert!(
            result.is_ok(),
            "Failed to create nested registry key: {:?}",
            result.err()
        );
        
        // Verify the value was written
        let read_result = registry.get_dword(TEST_SUBKEY, TEST_VALUE);
        assert!(read_result.is_ok(), "Failed to read created value");
        assert_eq!(read_result.unwrap(), 12345, "Value mismatch");
        
        // Verify all parent keys were created
        let hkcu = RegKey::predef(HKEY_CURRENT_USER);
        assert!(
            hkcu.open_subkey("SOFTWARE\\NoGapTestRemediationSuite").is_ok(),
            "Root test key not created"
        );
        assert!(
            hkcu.open_subkey("SOFTWARE\\NoGapTestRemediationSuite\\Level1").is_ok(),
            "Level1 not created"
        );
        assert!(
            hkcu.open_subkey("SOFTWARE\\NoGapTestRemediationSuite\\Level1\\Level2").is_ok(),
            "Level2 not created"
        );
        assert!(
            hkcu.open_subkey("SOFTWARE\\NoGapTestRemediationSuite\\Level1\\Level2\\Level3").is_ok(),
            "Level3 not created"
        );
        
        cleanup_test_keys();
        println!("✅ Test passed: Remediation creates parent keys automatically");
    }

    /// Test 2: Test string values also work with parent key creation
    #[test]
    fn test_remediation_creates_parent_keys_string() {
        cleanup_test_keys();

        let registry = RealRegistry;
        
        // Write string to nested key
        let result = registry.set_string(TEST_SUBKEY, "StringValue", "TestData");
        
        assert!(
            result.is_ok(),
            "Failed to create nested registry key for string: {:?}",
            result.err()
        );
        
        // Verify the value
        let read_result = registry.get_string(TEST_SUBKEY, "StringValue");
        assert!(read_result.is_ok(), "Failed to read string value");
        assert_eq!(read_result.unwrap(), "TestData", "String value mismatch");
        
        cleanup_test_keys();
        println!("✅ Test passed: String values work with parent key creation");
    }

    /// Test 3: Deletion of non-existent values is idempotent (no error)
    #[test]
    fn test_delete_nonexistent_value_is_ok() {
        use nogap_core::platforms::windows;
        
        cleanup_test_keys();
        
        // Try to delete a value from a key that doesn't exist
        // This should NOT return an error (idempotent deletion)
        let result = windows::delete_target(&format!("{}\\NonExistentValue", TEST_SUBKEY));
        
        assert!(
            result.is_ok(),
            "Deleting non-existent value should succeed (idempotent): {:?}",
            result.err()
        );
        
        cleanup_test_keys();
        println!("✅ Test passed: Deleting non-existent values is idempotent");
    }

    /// Test 4: Deletion of value from non-existent key is idempotent
    #[test]
    fn test_delete_from_nonexistent_key_is_ok() {
        use nogap_core::platforms::windows;
        
        cleanup_test_keys();
        
        // Try to delete from a key that definitely doesn't exist
        let result = windows::delete_target("HKCU\\SOFTWARE\\NoGapNeverExistedKey123\\Value");
        
        assert!(
            result.is_ok(),
            "Deleting from non-existent key should succeed (idempotent): {:?}",
            result.err()
        );
        
        cleanup_test_keys();
        println!("✅ Test passed: Deleting from non-existent key is idempotent");
    }

    /// Test 5: Create key, delete value, verify idempotent on second delete
    #[test]
    fn test_delete_existing_then_nonexistent() {
        use nogap_core::platforms::windows;
        
        cleanup_test_keys();
        
        let registry = RealRegistry;
        
        // Create a value
        registry.set_dword(TEST_SUBKEY, TEST_VALUE, 999).expect("Failed to create test value");
        
        // Delete it once - should succeed
        let first_delete = windows::delete_target(&format!("{}\\{}", TEST_SUBKEY, TEST_VALUE));
        assert!(first_delete.is_ok(), "First deletion should succeed");
        
        // Delete it again - should also succeed (idempotent)
        let second_delete = windows::delete_target(&format!("{}\\{}", TEST_SUBKEY, TEST_VALUE));
        assert!(
            second_delete.is_ok(),
            "Second deletion (non-existent) should succeed (idempotent): {:?}",
            second_delete.err()
        );
        
        cleanup_test_keys();
        println!("✅ Test passed: Double deletion is idempotent");
    }
}

#[cfg(test)]
#[cfg(target_os = "windows")]
mod service_operations_tests {
    use nogap_core::platforms::windows::{ServiceManager, RealServiceManager};

    /// Test 6: Service operations on non-existent services should be idempotent
    #[test]
    fn test_stop_nonexistent_service_is_ok() {
        let service_mgr = RealServiceManager;
        
        // Try to stop a service that definitely doesn't exist
        let result = service_mgr.stop("NoGapFakeService12345XYZ");
        
        assert!(
            result.is_ok(),
            "Stopping non-existent service should succeed (idempotent): {:?}",
            result.err()
        );
        
        println!("✅ Test passed: Stopping non-existent service is idempotent");
    }

    /// Test 7: Disable non-existent service
    #[test]
    fn test_disable_nonexistent_service_is_ok() {
        let service_mgr = RealServiceManager;
        
        let result = service_mgr.disable("NoGapFakeService12345XYZ");
        
        assert!(
            result.is_ok(),
            "Disabling non-existent service should succeed (idempotent): {:?}",
            result.err()
        );
        
        println!("✅ Test passed: Disabling non-existent service is idempotent");
    }

    /// Test 8: Start non-existent service
    #[test]
    fn test_start_nonexistent_service_is_ok() {
        let service_mgr = RealServiceManager;
        
        let result = service_mgr.start("NoGapFakeService12345XYZ");
        
        assert!(
            result.is_ok(),
            "Starting non-existent service should succeed (idempotent): {:?}",
            result.err()
        );
        
        println!("✅ Test passed: Starting non-existent service is idempotent");
    }

    /// Test 9: Enable non-existent service
    #[test]
    fn test_enable_nonexistent_service_is_ok() {
        let service_mgr = RealServiceManager;
        
        let result = service_mgr.enable("NoGapFakeService12345XYZ");
        
        assert!(
            result.is_ok(),
            "Enabling non-existent service should succeed (idempotent): {:?}",
            result.err()
        );
        
        println!("✅ Test passed: Enabling non-existent service is idempotent");
    }
}
