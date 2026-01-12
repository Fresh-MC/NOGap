//! Windows Advanced Audit Policy module using auditpol.exe
//!
//! This module provides first-class support for Windows Advanced Audit Policies
//! which are NOT stored in registry or local policy but must be queried and set
//! using the auditpol.exe command-line tool.
//!
//! # Example Policy
//! ```yaml
//! - id: "WIN.AUDIT.CREDENTIAL_VALIDATION"
//!   title: "Audit Credential Validation"
//!   platform: "windows"
//!   check_type: "audit_policy"
//!   policy_name: "Credential Validation"
//!   expected_state:
//!     success: true
//!     failure: true
//!   remediate_type: "audit_policy_set"
//!   set_state:
//!     success: true
//!     failure: true
//! ```

use std::error::Error;
use std::process::Command;

/// Represents the audit state for a Windows Advanced Audit Policy subcategory
#[derive(Debug, Clone, PartialEq, Default)]
pub struct AuditPolicyState {
    pub subcategory: String,
    pub success: bool,
    pub failure: bool,
}

impl AuditPolicyState {
    pub fn new(subcategory: impl Into<String>, success: bool, failure: bool) -> Self {
        Self {
            subcategory: subcategory.into(),
            success,
            failure,
        }
    }
}

/// Trait for abstracting auditpol.exe operations to enable testing
pub trait AuditpolExecutor {
    /// Query the current audit policy state for a subcategory
    fn get_audit_policy(&self, subcategory: &str) -> Result<AuditPolicyState, Box<dyn Error>>;

    /// Set the audit policy for a subcategory
    fn set_audit_policy(
        &self,
        subcategory: &str,
        success: bool,
        failure: bool,
    ) -> Result<(), Box<dyn Error>>;
}

/// Real auditpol executor that calls actual auditpol.exe on Windows
#[cfg(target_os = "windows")]
pub struct RealAuditpolExecutor;

#[cfg(target_os = "windows")]
impl AuditpolExecutor for RealAuditpolExecutor {
    fn get_audit_policy(&self, subcategory: &str) -> Result<AuditPolicyState, Box<dyn Error>> {
        // Execute: auditpol /get /subcategory:"<subcategory>"
        let output = Command::new("auditpol")
            .args(&["/get", "/subcategory:", subcategory])
            .output()
            .map_err(|e| format!("Failed to execute auditpol.exe: {}", e))?;

        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr);
            let stdout = String::from_utf8_lossy(&output.stdout);

            // Check for specific error conditions
            if stderr.contains("0x00000057") || stdout.contains("0x00000057") {
                return Err(format!(
                    "Unknown audit subcategory '{}'. Verify the subcategory name matches exactly.",
                    subcategory
                )
                .into());
            }

            if stderr.contains("Access is denied") || stdout.contains("Access is denied") {
                return Err("Administrator privileges required to query audit policies".into());
            }

            return Err(format!(
                "AuditpolError: Query failed for '{}'. Exit Code: {:?}. Stderr: {}. Stdout: {}",
                subcategory,
                output.status.code(),
                stderr.trim(),
                stdout.trim()
            )
            .into());
        }

        // Parse the output to extract Success/Failure settings
        let stdout = String::from_utf8_lossy(&output.stdout);
        parse_auditpol_output(&stdout, subcategory)
    }

    fn set_audit_policy(
        &self,
        subcategory: &str,
        success: bool,
        failure: bool,
    ) -> Result<(), Box<dyn Error>> {
        // Build the command: auditpol /set /subcategory:"<name>" /success:enable|disable /failure:enable|disable
        let success_flag = if success { "enable" } else { "disable" };
        let failure_flag = if failure { "enable" } else { "disable" };

        let output = Command::new("auditpol")
            .args(&[
                "/set",
                "/subcategory:",
                subcategory,
                &format!("/success:{}", success_flag),
                &format!("/failure:{}", failure_flag),
            ])
            .output()
            .map_err(|e| format!("Failed to execute auditpol.exe: {}", e))?;

        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr);
            let stdout = String::from_utf8_lossy(&output.stdout);

            if stderr.contains("0x00000057") || stdout.contains("0x00000057") {
                return Err(format!(
                    "Unknown audit subcategory '{}'. Verify the subcategory name matches exactly.",
                    subcategory
                )
                .into());
            }

            if stderr.contains("Access is denied") || stdout.contains("Access is denied") {
                return Err("Administrator privileges required to modify audit policies".into());
            }

            return Err(format!(
                "AuditpolError: Set failed for '{}'. Exit Code: {:?}. Stderr: {}. Stdout: {}",
                subcategory,
                output.status.code(),
                stderr.trim(),
                stdout.trim()
            )
            .into());
        }

        Ok(())
    }
}

/// Parse auditpol /get output to extract Success/Failure state
///
/// Example output format:
/// ```text
/// System audit policy
/// Category/Subcategory                      Setting
/// Account Logon
///   Credential Validation                   Success and Failure
/// ```
///
/// Possible settings:
/// - "Success and Failure"
/// - "Success"
/// - "Failure"
/// - "No Auditing"
fn parse_auditpol_output(output: &str, subcategory: &str) -> Result<AuditPolicyState, Box<dyn Error>> {
    let subcategory_lower = subcategory.to_lowercase();

    for line in output.lines() {
        let trimmed = line.trim();

        // Look for lines containing the subcategory name (case-insensitive)
        if trimmed.to_lowercase().contains(&subcategory_lower) {
            // Parse the setting from the line
            // Format: "  Subcategory Name                   Setting"
            let line_lower = trimmed.to_lowercase();

            let success = line_lower.contains("success");
            let failure = line_lower.contains("failure");

            return Ok(AuditPolicyState::new(subcategory, success, failure));
        }
    }

    Err(format!(
        "Subcategory '{}' not found in auditpol output. Verify the exact subcategory name.",
        subcategory
    )
    .into())
}

/// Mock executor for testing (non-Windows platforms or unit tests)
pub struct MockAuditpolExecutor {
    pub mock_state: std::sync::Mutex<std::collections::HashMap<String, AuditPolicyState>>,
    pub fail_on_unknown: bool,
}

impl Default for MockAuditpolExecutor {
    fn default() -> Self {
        Self::new()
    }
}

impl MockAuditpolExecutor {
    pub fn new() -> Self {
        Self {
            mock_state: std::sync::Mutex::new(std::collections::HashMap::new()),
            fail_on_unknown: true,
        }
    }

    pub fn with_state(subcategory: &str, success: bool, failure: bool) -> Self {
        let executor = Self::new();
        executor.set_mock_state(subcategory, success, failure);
        executor
    }

    pub fn set_mock_state(&self, subcategory: &str, success: bool, failure: bool) {
        let mut state = self.mock_state.lock().unwrap();
        state.insert(
            subcategory.to_lowercase(),
            AuditPolicyState::new(subcategory, success, failure),
        );
    }
}

impl AuditpolExecutor for MockAuditpolExecutor {
    fn get_audit_policy(&self, subcategory: &str) -> Result<AuditPolicyState, Box<dyn Error>> {
        let state = self.mock_state.lock().unwrap();
        let key = subcategory.to_lowercase();

        if let Some(policy_state) = state.get(&key) {
            Ok(policy_state.clone())
        } else if self.fail_on_unknown {
            Err(format!("Unknown audit subcategory '{}'", subcategory).into())
        } else {
            // Default: No Auditing
            Ok(AuditPolicyState::new(subcategory, false, false))
        }
    }

    fn set_audit_policy(
        &self,
        subcategory: &str,
        success: bool,
        failure: bool,
    ) -> Result<(), Box<dyn Error>> {
        let mut state = self.mock_state.lock().unwrap();
        let key = subcategory.to_lowercase();

        if self.fail_on_unknown && !state.contains_key(&key) {
            return Err(format!("Unknown audit subcategory '{}'", subcategory).into());
        }

        state.insert(key, AuditPolicyState::new(subcategory, success, failure));
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_parse_auditpol_success_and_failure() {
        let output = r#"
System audit policy
Category/Subcategory                      Setting
Account Logon
  Credential Validation                   Success and Failure
"#;
        let result = parse_auditpol_output(output, "Credential Validation").unwrap();
        assert!(result.success);
        assert!(result.failure);
    }

    #[test]
    fn test_parse_auditpol_success_only() {
        let output = r#"
System audit policy
Category/Subcategory                      Setting
Account Logon
  Credential Validation                   Success
"#;
        let result = parse_auditpol_output(output, "Credential Validation").unwrap();
        assert!(result.success);
        assert!(!result.failure);
    }

    #[test]
    fn test_parse_auditpol_failure_only() {
        let output = r#"
System audit policy
Category/Subcategory                      Setting
Account Logon
  Credential Validation                   Failure
"#;
        let result = parse_auditpol_output(output, "Credential Validation").unwrap();
        assert!(!result.success);
        assert!(result.failure);
    }

    #[test]
    fn test_parse_auditpol_no_auditing() {
        let output = r#"
System audit policy
Category/Subcategory                      Setting
Account Logon
  Credential Validation                   No Auditing
"#;
        let result = parse_auditpol_output(output, "Credential Validation").unwrap();
        assert!(!result.success);
        assert!(!result.failure);
    }

    #[test]
    fn test_parse_auditpol_unknown_subcategory() {
        let output = r#"
System audit policy
Category/Subcategory                      Setting
Account Logon
  Credential Validation                   Success and Failure
"#;
        let result = parse_auditpol_output(output, "NonExistent Policy");
        assert!(result.is_err());
    }

    #[test]
    fn test_mock_executor() {
        let executor = MockAuditpolExecutor::with_state("Credential Validation", true, true);

        let state = executor.get_audit_policy("Credential Validation").unwrap();
        assert!(state.success);
        assert!(state.failure);

        // Modify state
        executor
            .set_audit_policy("Credential Validation", false, true)
            .unwrap();
        let state = executor.get_audit_policy("Credential Validation").unwrap();
        assert!(!state.success);
        assert!(state.failure);
    }

    #[test]
    fn test_mock_executor_unknown_fails() {
        let executor = MockAuditpolExecutor::new();
        let result = executor.get_audit_policy("Unknown Policy");
        assert!(result.is_err());
    }
}
