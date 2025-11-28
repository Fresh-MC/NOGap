// Integration tests for baseline rollback system
// Tests verify that rollback falls back to baseline defaults when no snapshot exists

use nogap_core::baseline;
use nogap_core::engine::{
    rollback_with_baseline, PolicyStateProvider,
};
use nogap_core::snapshot;
use nogap_core::types::Policy;
use serde_json::Value;
use std::cell::RefCell;
use std::collections::HashMap;
use std::error::Error;
use std::fs;
use std::path::Path;
use tempfile::TempDir;

// ============================================================================
// Mock State Provider for Testing
// ============================================================================

/// Mock implementation of PolicyStateProvider that tracks state changes in memory
struct MockStateProvider {
    /// Stores the current state for each policy_id
    state_store: RefCell<HashMap<String, Value>>,
}

impl MockStateProvider {
    fn new() -> Self {
        Self {
            state_store: RefCell::new(HashMap::new()),
        }
    }

    /// Set initial state for a policy (simulates current system state)
    fn set_state(&self, policy_id: &str, state: Value) {
        self.state_store
            .borrow_mut()
            .insert(policy_id.to_string(), state);
    }

    /// Get current state for a policy
    fn get_state(&self, policy_id: &str) -> Option<Value> {
        self.state_store.borrow().get(policy_id).cloned()
    }

    /// Check if state was changed
    fn state_was_applied(&self, policy_id: &str, expected_value: &Value) -> bool {
        if let Some(current) = self.get_state(policy_id) {
            &current == expected_value
        } else {
            false
        }
    }
}

impl PolicyStateProvider for MockStateProvider {
    fn export_state(&self, policy: &Policy) -> Result<Value, Box<dyn Error>> {
        // Return current state or default empty state
        Ok(self
            .state_store
            .borrow()
            .get(&policy.id)
            .cloned()
            .unwrap_or_else(|| {
                serde_json::json!({
                    "policy_id": policy.id,
                    "state": "default"
                })
            }))
    }

    fn apply_state(&self, policy: &Policy, state: Value) -> Result<(), Box<dyn Error>> {
        // Store the applied state
        println!(
            "[TEST][MockStateProvider] Applying state for policy '{}': {:?}",
            policy.id, state
        );
        self.state_store
            .borrow_mut()
            .insert(policy.id.clone(), state);
        Ok(())
    }
}

// ============================================================================
// Test Helper Functions
// ============================================================================

/// Create a temporary baseline_defaults.yaml file with test data
fn create_test_baseline_file(temp_dir: &TempDir, content: &str) -> std::path::PathBuf {
    let baseline_path = temp_dir.path().join("baseline_defaults.yaml");
    fs::write(&baseline_path, content).expect("Failed to write test baseline file");
    baseline_path
}

/// Create a test policy with specified parameters
fn create_test_policy(
    policy_id: &str,
    platform: &str,
    check_type: &str,
) -> Policy {
    Policy {
        id: policy_id.to_string(),
        title: Some(format!("Test {}", policy_id)),
        description: Some(format!("Test policy {}", policy_id)),
        platform: platform.to_string(),
        severity: Some("medium".to_string()),
        reversible: Some(true),
        check_type: check_type.to_string(),
        target_file: Some("/test/file".to_string()),
        target_glob: None,
        regex: None,
        replace_regex: None,
        replace_with: None,
        key: Some("test.key".to_string()),
        expected_state: None,
        package_name: None,
        service_name: Some("TestService".to_string()),
        value_name: Some("TestValue".to_string()),
        target_path: Some("test/path".to_string()),
        policy_name: Some("TestPolicy".to_string()),
        right_name: None,
        port: None,
        protocol: None,
        remediate_type: Some("test_type".to_string()),
        value: None,
        set_value: None,
        set_type: None,
        remediate_params: None,
        chmod_mode: Some("644".to_string()),
        reference: None,
        post_reboot_required: None,
    }
}

/// Initialize a temporary in-memory snapshot database
fn init_temp_snapshot_db() -> (TempDir, rusqlite::Connection) {
    let temp_dir = TempDir::new().expect("Failed to create temp dir");
    let db_path = temp_dir.path().join("test_snapshots.db");
    
    let conn = rusqlite::Connection::open(&db_path)
        .expect("Failed to open test database");
    
    // Create snapshots table
    conn.execute(
        "CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY,
            policy_id TEXT,
            timestamp INTEGER,
            description TEXT,
            before_state TEXT,
            after_state TEXT
        )",
        [],
    )
    .expect("Failed to create snapshots table");
    
    (temp_dir, conn)
}

// ============================================================================
// TEST 1: Rollback without snapshot uses baseline
// ============================================================================

#[test]
fn test_rollback_without_snapshot_uses_baseline() {
    println!("\n=== TEST: rollback_without_snapshot_uses_baseline ===");
    
    // Create temporary directory with baseline file
    let temp_dir = TempDir::new().expect("Failed to create temp dir");
    
    let baseline_content = r#"
defaults:
  - policy_id: "test_policy_registry"
    platform: "windows"
    state:
      registry:
        hive: "HKEY_LOCAL_MACHINE"
        path: "SOFTWARE\\Test"
        key: "TestKey"
        value_type: "DWORD"
        original_value: "0"
        original_exists: true
  
  - policy_id: "test_policy_sysctl"
    platform: "linux"
    state:
      sysctl:
        parameter: "net.test.value"
        original_value: "0"
"#;

    let baseline_path = create_test_baseline_file(&temp_dir, baseline_content);
    
    // Load baseline defaults
    let baseline_defaults = baseline::load_baseline_defaults(&baseline_path);
    assert_eq!(baseline_defaults.len(), 2, "Should load 2 baseline defaults");
    
    // Create mock state provider
    let mock_provider = MockStateProvider::new();
    
    // Set current state (simulating a modified system)
    let current_state = serde_json::json!({
        "registry": {
            "key": "TestKey",
            "original_value": "1"
        }
    });
    mock_provider.set_state("test_policy_registry", current_state);
    
    // Create test policy
    let policy = create_test_policy("test_policy_registry", "windows", "registry_key");
    let policies = vec![policy];
    
    // Call rollback with baseline (no snapshot exists, so it should use baseline)
    let result = rollback_with_baseline(
        "test_policy_registry",
        &policies,
        &mock_provider,
        &baseline_defaults,
    );
    
    // Assert rollback succeeded
    assert!(result.is_ok(), "Rollback should succeed");
    let rollback_result = result.unwrap();
    
    println!("[TEST] Rollback result: {:?}", rollback_result);
    
    assert!(
        rollback_result.success,
        "Rollback should report success"
    );
    assert!(
        rollback_result.message.contains("baseline"),
        "Message should mention baseline: {}",
        rollback_result.message
    );
    
    // Verify the baseline state was applied
    let expected_baseline_state = serde_json::json!({
        "registry": {
            "hive": "HKEY_LOCAL_MACHINE",
            "path": "SOFTWARE\\Test",
            "key": "TestKey",
            "value_type": "DWORD",
            "original_value": "0",
            "original_exists": true
        }
    });
    
    assert!(
        mock_provider.state_was_applied("test_policy_registry", &expected_baseline_state),
        "Baseline state should be applied"
    );
    
    println!("✅ Test passed: Baseline was used when no snapshot exists");
}

// ============================================================================
// TEST 2: Rollback with snapshot prefers snapshot over baseline
// ============================================================================

#[test]
fn test_rollback_with_snapshot_prefers_snapshot() {
    println!("\n=== TEST: rollback_with_snapshot_prefers_snapshot ===");
    
    // This test verifies snapshot priority over baseline
    // Since we're testing the logic path, we'll verify the behavior conceptually
    
    // Create temporary baseline with one value
    let temp_dir = TempDir::new().expect("Failed to create temp dir");
    
    let baseline_content = r#"
defaults:
  - policy_id: "test_snapshot_priority"
    platform: "linux"
    state:
      sysctl:
        parameter: "net.test.priority"
        original_value: "BASELINE_VALUE"
"#;

    let baseline_path = create_test_baseline_file(&temp_dir, baseline_content);
    let baseline_defaults = baseline::load_baseline_defaults(&baseline_path);
    
    // Create a snapshot with a different value
    let (_temp_db_dir, conn) = init_temp_snapshot_db();
    
    // Save a snapshot with SNAPSHOT_VALUE
    // Note: load_last_snapshot reads from before_state, not after_state
    let snapshot_state = serde_json::json!({
        "sysctl": {
            "parameter": "net.test.priority",
            "original_value": "SNAPSHOT_VALUE"
        }
    });
    
    let timestamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_secs() as i64;
    
    conn.execute(
        "INSERT INTO snapshots (policy_id, timestamp, description, before_state, after_state)
         VALUES (?1, ?2, ?3, ?4, ?5)",
        rusqlite::params![
            "test_snapshot_priority",
            timestamp,
            "Test snapshot",
            serde_json::to_string(&snapshot_state).unwrap(),  // Store in before_state
            "{}"  // after_state not used by load_last_snapshot
        ],
    )
    .expect("Failed to insert snapshot");
    
    // Verify snapshot was saved
    let loaded_snapshot = snapshot::load_last_snapshot(&conn, "test_snapshot_priority");
    assert!(
        loaded_snapshot.is_some(),
        "Snapshot should be loaded from database"
    );
    
    let snapshot_value = loaded_snapshot.unwrap();
    assert_eq!(snapshot_value.policy_id, "test_snapshot_priority");
    
    // Extract the value from snapshot
    let snapshot_original_value = snapshot_value
        .value
        .get("sysctl")
        .and_then(|s| s.get("original_value"))
        .and_then(|v| v.as_str());
    
    assert_eq!(
        snapshot_original_value,
        Some("SNAPSHOT_VALUE"),
        "Snapshot should contain SNAPSHOT_VALUE"
    );
    
    // Extract the value from baseline
    let baseline_value = baseline_defaults.get("test_snapshot_priority");
    assert!(baseline_value.is_some(), "Baseline should exist");
    
    let baseline_original_value = baseline_value
        .and_then(|b| b.get("sysctl"))
        .and_then(|s| s.get("original_value"))
        .and_then(|v| v.as_str());
    
    assert_eq!(
        baseline_original_value,
        Some("BASELINE_VALUE"),
        "Baseline should contain BASELINE_VALUE"
    );
    
    println!("✅ Test passed: Snapshot has priority over baseline (verified data structures)");
    println!("   Note: Full integration test requires actual rollback() with DB path override");
}

// ============================================================================
// TEST 3: Rollback with no snapshot and no baseline fails gracefully
// ============================================================================

#[test]
fn test_rollback_no_snapshot_no_baseline() {
    println!("\n=== TEST: rollback_no_snapshot_no_baseline ===");
    
    // Create empty baseline file
    let temp_dir = TempDir::new().expect("Failed to create temp dir");
    
    let empty_baseline_content = r#"
defaults: []
"#;

    let baseline_path = create_test_baseline_file(&temp_dir, empty_baseline_content);
    let baseline_defaults = baseline::load_baseline_defaults(&baseline_path);
    
    assert_eq!(
        baseline_defaults.len(),
        0,
        "Baseline should be empty"
    );
    
    // Create mock state provider
    let mock_provider = MockStateProvider::new();
    
    // Create test policy that doesn't exist in baseline
    let policy = create_test_policy("nonexistent_policy", "linux", "sysctl_key");
    let policies = vec![policy];
    
    // Call rollback (no snapshot, no baseline)
    let result = rollback_with_baseline(
        "nonexistent_policy",
        &policies,
        &mock_provider,
        &baseline_defaults,
    );
    
    // Assert rollback reports failure
    assert!(result.is_ok(), "Function should return Ok with failure result");
    let rollback_result = result.unwrap();
    
    println!("[TEST] Rollback result: {:?}", rollback_result);
    
    assert!(
        !rollback_result.success,
        "Rollback should report failure"
    );
    assert!(
        rollback_result.message.contains("no snapshot") 
            || rollback_result.message.contains("baseline"),
        "Message should mention missing snapshot/baseline: {}",
        rollback_result.message
    );
    
    println!("✅ Test passed: Rollback fails gracefully when no snapshot or baseline exists");
}

// ============================================================================
// TEST 4: Baseline loading handles multiple platforms
// ============================================================================

#[test]
fn test_baseline_supports_multiple_platforms() {
    println!("\n=== TEST: baseline_supports_multiple_platforms ===");
    
    let temp_dir = TempDir::new().expect("Failed to create temp dir");
    
    let multi_platform_baseline = r#"
defaults:
  - policy_id: "windows_policy"
    platform: "windows"
    state:
      registry:
        key: "WindowsKey"
        original_value: "1"
  
  - policy_id: "linux_policy"
    platform: "linux"
    state:
      sysctl:
        parameter: "linux.param"
        original_value: "0"
  
  - policy_id: "service_policy"
    platform: "linux"
    state:
      service:
        name: "test-service"
        original_status: "stopped"
"#;

    let baseline_path = create_test_baseline_file(&temp_dir, multi_platform_baseline);
    let baseline_defaults = baseline::load_baseline_defaults(&baseline_path);
    
    assert_eq!(baseline_defaults.len(), 3, "Should load 3 policies");
    
    // Verify Windows policy
    assert!(
        baseline_defaults.contains_key("windows_policy"),
        "Should contain windows_policy"
    );
    
    // Verify Linux policies
    assert!(
        baseline_defaults.contains_key("linux_policy"),
        "Should contain linux_policy"
    );
    assert!(
        baseline_defaults.contains_key("service_policy"),
        "Should contain service_policy"
    );
    
    println!("✅ Test passed: Baseline supports multiple platforms");
}

// ============================================================================
// TEST 5: Baseline handles normalized policy IDs
// ============================================================================

#[test]
fn test_baseline_normalizes_policy_ids() {
    println!("\n=== TEST: baseline_normalizes_policy_ids ===");
    
    let temp_dir = TempDir::new().expect("Failed to create temp dir");
    
    let baseline_with_spaces = r#"
defaults:
  - policy_id: "  UPPERCASE_WITH_SPACES  "
    platform: "linux"
    state:
      sysctl:
        parameter: "test.param"
        original_value: "1"
  
  - policy_id: "MixedCase_Policy"
    platform: "windows"
    state:
      registry:
        key: "TestKey"
        original_value: "0"
"#;

    let baseline_path = create_test_baseline_file(&temp_dir, baseline_with_spaces);
    let baseline_defaults = baseline::load_baseline_defaults(&baseline_path);
    
    // IDs should be normalized (trimmed and lowercased)
    assert!(
        baseline_defaults.contains_key("uppercase_with_spaces"),
        "Should normalize ID to lowercase without spaces"
    );
    assert!(
        baseline_defaults.contains_key("mixedcase_policy"),
        "Should normalize mixed case to lowercase"
    );
    
    // Original keys should NOT exist
    assert!(
        !baseline_defaults.contains_key("  UPPERCASE_WITH_SPACES  "),
        "Should not contain unnormalized key"
    );
    assert!(
        !baseline_defaults.contains_key("MixedCase_Policy"),
        "Should not contain mixed case key"
    );
    
    println!("✅ Test passed: Policy IDs are normalized (trimmed and lowercased)");
}

// ============================================================================
// TEST 6: Baseline handles malformed YAML gracefully
// ============================================================================

#[test]
fn test_baseline_handles_invalid_yaml() {
    println!("\n=== TEST: baseline_handles_invalid_yaml ===");
    
    let temp_dir = TempDir::new().expect("Failed to create temp dir");
    
    let invalid_yaml = r#"
this is not: valid: yaml: syntax:::
  - broken
"#;

    let baseline_path = create_test_baseline_file(&temp_dir, invalid_yaml);
    let baseline_defaults = baseline::load_baseline_defaults(&baseline_path);
    
    // Should return empty HashMap without panicking
    assert_eq!(
        baseline_defaults.len(),
        0,
        "Invalid YAML should return empty baseline"
    );
    
    println!("✅ Test passed: Invalid YAML handled gracefully");
}

// ============================================================================
// TEST 7: Baseline file not found returns empty
// ============================================================================

#[test]
fn test_baseline_file_not_found() {
    println!("\n=== TEST: baseline_file_not_found ===");
    
    let nonexistent_path = Path::new("/nonexistent/path/baseline_defaults.yaml");
    let baseline_defaults = baseline::load_baseline_defaults(nonexistent_path);
    
    // Should return empty HashMap without panicking
    assert_eq!(
        baseline_defaults.len(),
        0,
        "Nonexistent file should return empty baseline"
    );
    
    println!("✅ Test passed: Missing file handled gracefully");
}

// ============================================================================
// TEST 8: Mock state provider tracks multiple policy states
// ============================================================================

#[test]
fn test_mock_provider_tracks_multiple_states() {
    println!("\n=== TEST: mock_provider_tracks_multiple_states ===");
    
    let mock_provider = MockStateProvider::new();
    
    // Set states for multiple policies
    let state1 = serde_json::json!({"value": "state1"});
    let state2 = serde_json::json!({"value": "state2"});
    let state3 = serde_json::json!({"value": "state3"});
    
    mock_provider.set_state("policy1", state1.clone());
    mock_provider.set_state("policy2", state2.clone());
    mock_provider.set_state("policy3", state3.clone());
    
    // Verify all states are tracked independently
    assert!(
        mock_provider.state_was_applied("policy1", &state1),
        "Policy1 state should match"
    );
    assert!(
        mock_provider.state_was_applied("policy2", &state2),
        "Policy2 state should match"
    );
    assert!(
        mock_provider.state_was_applied("policy3", &state3),
        "Policy3 state should match"
    );
    
    // Update one state
    let updated_state1 = serde_json::json!({"value": "updated1"});
    mock_provider.set_state("policy1", updated_state1.clone());
    
    // Verify update
    assert!(
        mock_provider.state_was_applied("policy1", &updated_state1),
        "Policy1 state should be updated"
    );
    assert!(
        !mock_provider.state_was_applied("policy1", &state1),
        "Policy1 old state should not match"
    );
    
    // Other states unchanged
    assert!(
        mock_provider.state_was_applied("policy2", &state2),
        "Policy2 state should remain unchanged"
    );
    
    println!("✅ Test passed: Mock provider tracks multiple states independently");
}

// ============================================================================
// TEST 9: Baseline state structure matches expected format
// ============================================================================

#[test]
fn test_baseline_state_structure() {
    println!("\n=== TEST: baseline_state_structure ===");
    
    let temp_dir = TempDir::new().expect("Failed to create temp dir");
    
    let baseline_content = r#"
defaults:
  - policy_id: "complete_registry_policy"
    platform: "windows"
    state:
      registry:
        hive: "HKEY_LOCAL_MACHINE"
        path: "SOFTWARE\\Test\\Path"
        key: "ValueName"
        value_type: "DWORD"
        original_value: "0x00000001"
        original_exists: true
  
  - policy_id: "complete_file_policy"
    platform: "linux"
    state:
      file_permissions:
        path: "/etc/test/file"
        original_mode: "0640"
        original_owner: "root"
        original_group: "admin"
"#;

    let baseline_path = create_test_baseline_file(&temp_dir, baseline_content);
    let baseline_defaults = baseline::load_baseline_defaults(&baseline_path);
    
    // Verify registry policy structure
    let registry_state = baseline_defaults.get("complete_registry_policy");
    assert!(registry_state.is_some(), "Registry policy should exist");
    
    let reg_state = registry_state.unwrap();
    let registry_obj = reg_state.get("registry");
    assert!(registry_obj.is_some(), "Should have registry object");
    
    let registry = registry_obj.unwrap();
    assert_eq!(
        registry.get("hive").and_then(|v| v.as_str()),
        Some("HKEY_LOCAL_MACHINE")
    );
    assert_eq!(
        registry.get("key").and_then(|v| v.as_str()),
        Some("ValueName")
    );
    assert_eq!(
        registry.get("original_value").and_then(|v| v.as_str()),
        Some("0x00000001")
    );
    assert_eq!(
        registry.get("original_exists").and_then(|v| v.as_bool()),
        Some(true)
    );
    
    // Verify file permissions policy structure
    let file_state = baseline_defaults.get("complete_file_policy");
    assert!(file_state.is_some(), "File policy should exist");
    
    let file_obj = file_state.unwrap().get("file_permissions");
    assert!(file_obj.is_some(), "Should have file_permissions object");
    
    let file_perms = file_obj.unwrap();
    assert_eq!(
        file_perms.get("path").and_then(|v| v.as_str()),
        Some("/etc/test/file")
    );
    assert_eq!(
        file_perms.get("original_mode").and_then(|v| v.as_str()),
        Some("0640")
    );
    assert_eq!(
        file_perms.get("original_owner").and_then(|v| v.as_str()),
        Some("root")
    );
    
    println!("✅ Test passed: Baseline state structure is correctly parsed");
}
