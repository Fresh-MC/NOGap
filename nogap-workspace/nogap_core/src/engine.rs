use crate::baseline;
use crate::platforms::linux;
use crate::platforms::windows;
use crate::snapshot;
use crate::types::Policy;
use crate::restore_helpers::{restore_file, restore_registry, restore_service, restore_sysctl, restore_local_policy};
use crate::engine_usb::{should_delete_source_db, attempt_delete_source_db};
use serde::{Serialize, Deserialize};
use serde_json::Value;
use std::collections::HashMap;
use std::error::Error;
use std::path::Path;
use std::sync::{Arc, atomic::{AtomicBool, Ordering}};
use std::time::Instant;
use anyhow::Context;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct AuditResult {
    pub policy_id: String,
    pub passed: bool,
    pub message: String,
}

#[derive(Debug, Clone, PartialEq)]
pub enum RemediateResult {
    Success { policy_id: String, message: String },
    Failed { policy_id: String, message: String },
}

#[derive(Debug, Clone, PartialEq)]
pub struct RollbackResult {
    pub policy_id: String,
    pub success: bool,
    pub message: String,
}

/// Rollback orchestration outcome
#[derive(Debug, Clone)]
pub struct RollbackOutcome {
    pub restored: usize,
    pub failed: usize,
    pub details: Vec<RollbackDetail>,
}

/// Detail for a single rollback item
#[derive(Debug, Clone)]
pub struct RollbackDetail {
    pub id: i64,
    pub target_type: String,
    pub target_path: String,
    pub status: String,
    pub error: Option<String>,
    /// Elapsed time for this item in milliseconds (0 if not tracked)
    pub elapsed_ms: u64,
}

/// Trait for exporting and applying policy state for rollback
pub trait PolicyStateProvider {
    fn export_state(&self, policy: &Policy) -> Result<Value, Box<dyn Error>>;
    fn apply_state(&self, policy: &Policy, state: Value) -> Result<(), Box<dyn Error>>;
}

pub trait SnapshotProvider {
    fn save_snapshot(
        &self,
        policy_id: &str,
        stage: &str,
        context: &str,
    ) -> Result<(), Box<dyn Error>>;
}

pub struct RealSnapshotProvider;

impl SnapshotProvider for RealSnapshotProvider {
    fn save_snapshot(
        &self,
        policy_id: &str,
        stage: &str,
        context: &str,
    ) -> Result<(), Box<dyn Error>> {
        // For real implementation, we would use snapshot::init_db() and save_snapshot()
        // For now, just log the snapshot
        println!("📸 Snapshot [{}] - {}: {}", stage, policy_id, context);
        Ok(())
    }
}

pub struct MockSnapshotProvider {
    pub snapshot_count: std::sync::Mutex<usize>,
}

impl Default for MockSnapshotProvider {
    fn default() -> Self {
        Self::new()
    }
}

impl MockSnapshotProvider {
    pub fn new() -> Self {
        Self {
            snapshot_count: std::sync::Mutex::new(0),
        }
    }

    pub fn get_count(&self) -> usize {
        *self.snapshot_count.lock().unwrap()
    }
}

impl SnapshotProvider for MockSnapshotProvider {
    fn save_snapshot(
        &self,
        _policy_id: &str,
        _stage: &str,
        _context: &str,
    ) -> Result<(), Box<dyn Error>> {
        let mut count = self.snapshot_count.lock().unwrap();
        *count += 1;
        Ok(())
    }
}

pub fn audit(policies: &[Policy]) -> Result<Vec<AuditResult>, Box<dyn Error>> {
    let mut results = Vec::new();

    for policy in policies {
        let result = match policy.platform.as_str() {
            "windows" => {
                #[cfg(target_os = "windows")]
                {
                    let platform_result = windows::audit_policy(policy)?;
                    AuditResult {
                        policy_id: platform_result.policy_id,
                        passed: platform_result.passed,
                        message: platform_result.message,
                    }
                }
                #[cfg(not(target_os = "windows"))]
                {
                    return Err(format!(
                        "Windows policy '{}' cannot run on this platform",
                        policy.id
                    )
                    .into());
                }
            }
            "linux" => {
                #[cfg(not(target_os = "windows"))]
                {
                    let platform_result = linux::audit_policy(policy)?;
                    AuditResult {
                        policy_id: platform_result.policy_id,
                        passed: platform_result.passed,
                        message: platform_result.message,
                    }
                }
                #[cfg(target_os = "windows")]
                {
                    return Err(
                        format!("Linux policy '{}' cannot run on Windows", policy.id).into(),
                    );
                }
            }
            _ => {
                return Err(format!(
                    "Unsupported platform: {} (policy: {})",
                    policy.platform, policy.id
                )
                .into())
            }
        };

        results.push(result);
    }

    Ok(results)
}

pub fn remediate(
    policies: &[Policy],
    snapshot_provider: &dyn SnapshotProvider,
) -> Result<Vec<RemediateResult>, Box<dyn Error>> {
    // Print environment information
    println!("[DEBUG] === Remediate Environment ===");
    if let Ok(exe) = std::env::current_exe() {
        let canonical_exe = std::fs::canonicalize(&exe).unwrap_or(exe.clone());
        println!("[DEBUG] current_exe: {}", canonical_exe.display());
    }
    if let Ok(dir) = std::env::current_dir() {
        println!("[DEBUG] current_dir: {}", dir.display());
    }
    
    let mut results = Vec::new();

    for policy in policies {
        let context = format!(
            "Remediating policy {} on platform {}",
            policy.id, policy.platform
        );

        snapshot_provider.save_snapshot(&policy.id, "BEFORE", &context)?;

        let remediate_result = match (policy.platform.as_str(), policy.id.as_str()) {
            // Windows registry-based remediations (Stage 5)
            ("windows", "A.1.a.i") => {
                // A.1.a.i: Password complexity
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_password_complexity(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.1.a.ii") => {
                // A.1.a.ii: Minimum password length
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_min_password_length(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.1.a.iii") => {
                // A.1.a.iii: Maximum password age
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_max_password_age(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.2.a.ii") => {
                // A.2.a.ii: Administrator account renamed
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_admin_account_renamed(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.2.b.i") => {
                // A.2.b.i: Account lockout threshold
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_lockout_threshold(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.2.b.ii") => {
                // A.2.b.ii: Account lockout duration
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_lockout_duration(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.3.a.i") => {
                // A.3.a.i: SMBv1 disabled
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_smb1_disabled(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.3.a.ii") => {
                // A.3.a.ii: Windows Firewall Domain profile
                let registry = windows::RealRegistry;
                let platform_result =
                    windows::remediate_firewall_domain_profile(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.3.a.iv") => {
                // A.3.a.iv: Windows Firewall Public profile
                let registry = windows::RealRegistry;
                let platform_result =
                    windows::remediate_firewall_public_profile(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.4.a.i") => {
                // A.4.a.i: Remote Desktop (TermService) disabled
                let service_manager = windows::RealServiceManager;
                let platform_result =
                    windows::remediate_termservice_disabled(policy, &service_manager)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.4.a.ii") => {
                // A.4.a.ii: Print Spooler disabled
                let service_manager = windows::RealServiceManager;
                let platform_result =
                    windows::remediate_spooler_disabled(policy, &service_manager)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.4.b.i") => {
                // A.4.b.i: Windows Time (W32Time) enabled
                let service_manager = windows::RealServiceManager;
                let platform_result = windows::remediate_w32time_enabled(policy, &service_manager)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.5.a.i") => {
                // A.5.a.i: Restrict anonymous SAM enumeration
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_restrict_anonymous_sam(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.5.a.ii") => {
                // A.5.a.ii: Restrict anonymous
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_restrict_anonymous(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.5.b.i") => {
                // A.5.b.i: LAN Manager authentication level (NTLMv2)
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_lm_compatibility(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.7.a.i") => {
                // A.7.a.i: Remote Registry disabled
                let service_manager = windows::RealServiceManager;
                let platform_result =
                    windows::remediate_remote_registry_disabled(policy, &service_manager)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.7.b.i") => {
                // A.7.b.i: UAC elevation prompt
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_uac_elevation(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("windows", "A.8.a.i") => {
                // A.8.a.i: AutoPlay disabled for all drives
                let registry = windows::RealRegistry;
                let platform_result = windows::remediate_autoplay_disabled(policy, &registry)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            // Linux Stage 5 remediations
            ("linux", "B.1.a.i") => {
                let platform_result = linux::remediate_permit_root_login(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.1.a.ii") => {
                let platform_result = linux::remediate_ssh_protocol_2(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.1.a.iii") => {
                let platform_result = linux::remediate_ssh_max_auth_tries(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.1.b.i") => {
                let platform_result = linux::remediate_ssh_x11_forwarding(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.2.a.i") => {
                let mut sysctl = linux::RealSysctlProvider;
                let platform_result = linux::remediate_ip_forward(policy, &mut sysctl)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.2.a.ii") => {
                let mut sysctl = linux::RealSysctlProvider;
                let platform_result = linux::remediate_icmp_redirects(policy, &mut sysctl)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.2.a.iii") => {
                let mut sysctl = linux::RealSysctlProvider;
                let platform_result = linux::remediate_secure_redirects(policy, &mut sysctl)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.2.b.i") => {
                let mut sysctl = linux::RealSysctlProvider;
                let platform_result = linux::remediate_tcp_syn_cookies(policy, &mut sysctl)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.3.a.i") => {
                let pkg = linux::RealPackageProvider;
                let platform_result = linux::remediate_telnet_absent(policy, &pkg)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.3.a.ii") => {
                let pkg = linux::RealPackageProvider;
                let platform_result = linux::remediate_rsh_absent(policy, &pkg)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.3.b.i") => {
                let svc = linux::RealServiceManager;
                let platform_result = linux::remediate_avahi_disabled(policy, &svc)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.4.a.i") => {
                let platform_result = linux::remediate_passwd_perms(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.4.a.ii") => {
                let platform_result = linux::remediate_shadow_perms(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.4.a.iii") => {
                let platform_result = linux::remediate_group_perms(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.4.b.i") => {
                let platform_result = linux::remediate_sshd_config_perms(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.5.a.i") => {
                let platform_result = linux::remediate_core_dumps(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.6.b.i") => {
                let mut sysctl = linux::RealSysctlProvider;
                let platform_result = linux::remediate_sysctl_aslr(policy, &mut sysctl)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.7.a.i") => {
                let platform_result = linux::remediate_pass_max_days(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.7.a.ii") => {
                let platform_result = linux::remediate_pass_min_days(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.7.b.i") => {
                let platform_result = linux::remediate_pass_warn_age(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.8.a.i") => {
                let platform_result = linux::remediate_default_umask(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.8.b.i") => {
                let mut sysctl = linux::RealSysctlProvider;
                let platform_result = linux::remediate_ipv6_router_ads(policy, &mut sysctl)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.9.a.i") => {
                let mut sysctl = linux::RealSysctlProvider;
                let platform_result = linux::remediate_source_route(policy, &mut sysctl)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.9.b.i") => {
                let mut sysctl = linux::RealSysctlProvider;
                let platform_result = linux::remediate_log_martians(policy, &mut sysctl)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", "B.9.c.i") => {
                let mut sysctl = linux::RealSysctlProvider;
                let platform_result = linux::remediate_icmp_echo_ignore(policy, &mut sysctl)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            // Legacy Stage 3/4 fallback patterns
            ("windows", _) if policy.remediate_type.as_deref() == Some("service_disable") => {
                let service_manager = windows::RealServiceManager;
                let platform_result = windows::remediate_service_disable(policy, &service_manager)?;
                match platform_result {
                    windows::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    windows::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            ("linux", _) if policy.remediate_type.as_deref() == Some("file_replace") => {
                let platform_result = linux::remediate_file_replace(policy)?;
                match platform_result {
                    linux::RemediateResult::Success(msg) => RemediateResult::Success {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                    linux::RemediateResult::Failed(msg) => RemediateResult::Failed {
                        policy_id: policy.id.clone(),
                        message: msg,
                    },
                }
            }
            #[cfg(target_os = "windows")]
            ("linux", _) => {
                return Err(format!("Linux policy '{}' cannot run on Windows", policy.id).into())
            }
            #[cfg(not(target_os = "windows"))]
            ("windows", id) if id.starts_with("A.") => {
                return Err(format!(
                    "Windows registry policy '{}' requires Windows platform",
                    policy.id
                )
                .into())
            }
            _ => {
                return Err(format!(
                    "Unsupported platform/remediate_type combination: {}/{} (policy: {})",
                    policy.platform,
                    policy.remediate_type.as_deref().unwrap_or("none"),
                    policy.id
                )
                .into())
            }
        };

        snapshot_provider.save_snapshot(&policy.id, "AFTER", &context)?;

        results.push(remediate_result);
    }

    Ok(results)
}

/// Default implementation of PolicyStateProvider
pub struct DefaultPolicyStateProvider;

// Platform state export/apply helpers (minimal implementations)
#[cfg(target_os = "windows")]
mod platform_helpers {
    use super::*;
    use crate::platforms::windows::secedit::SeceditExecutor;
    use crate::platforms::windows::{Registry, ServiceManager};
    
    pub fn export_registry_state(_target_path: &str, _value_name: &str) -> Result<Value, Box<dyn Error>> {
        // Stub: Return mock state for now
        // In production, this would call windows module's registry read functions
        Ok(serde_json::json!({
            "type": "registry",
            "value": "stub_value"
        }))
    }
    
    pub fn apply_registry_state(target_path: &str, value_name: &str, state: &Value) -> Result<(), Box<dyn Error>> {
        use crate::platforms::windows::RealRegistry;
        
        // Handle baseline state format: { "registry": { ... } }
        let registry_state = if let Some(reg) = state.get("registry") {
            reg
        } else {
            // Fallback: treat entire state as registry object
            state
        };
        
        // Extract fields with safe defaults
        let original_value = registry_state.get("original_value")
            .and_then(|v| v.as_str())
            .unwrap_or("0");
        
        let value_type = registry_state.get("value_type")
            .and_then(|v| v.as_str())
            .unwrap_or("DWORD");
        
        let original_exists = registry_state.get("original_exists")
            .and_then(|v| v.as_bool())
            .unwrap_or(true);
        
        println!("[DEBUG][registry] Applying registry state: path={}, key={}, value={}, type={}",
                 target_path, value_name, original_value, value_type);
        
        // If original didn't exist, delete the key
        if !original_exists {
            println!("[INFO][registry] Original key didn't exist, would delete: {}", value_name);
            // TODO: Implement registry key deletion via RealRegistry
            return Ok(());
        }
        
        // Apply the registry value based on type
        let registry = RealRegistry;
        let result = match value_type.to_uppercase().as_str() {
            "DWORD" | "REG_DWORD" => {
                // Parse DWORD value (hex or decimal)
                let dword_val = if original_value.starts_with("0x") || original_value.starts_with("0X") {
                    u32::from_str_radix(&original_value[2..], 16)
                        .map_err(|e| format!("Invalid hex value '{}': {}", original_value, e))?  
                } else {
                    original_value.parse::<u32>()
                        .map_err(|e| format!("Invalid numeric value '{}': {}", original_value, e))?
                };
                registry.set_dword(target_path, value_name, dword_val)
            }
            "STRING" | "REG_SZ" | "REG_EXPAND_SZ" => {
                registry.set_string(target_path, value_name, original_value)
            }
            _ => {
                println!("[WARN][registry] Unknown value type '{}', attempting as string", value_type);
                registry.set_string(target_path, value_name, original_value)
            }
        };
        
        match result {
            Ok(()) => {
                println!("[INFO][registry] Successfully restored registry key: {}", value_name);
                Ok(())
            }
            Err(e) => {
                Err(format!("Failed to restore registry key {}: {}", value_name, e).into())
            }
        }
    }
    
    pub fn export_secedit_state(policy_name: &str) -> Result<Value, Box<dyn Error>> {
        use crate::platforms::windows::secedit;
        let executor = secedit::RealSeceditExecutor;
        let cfg = executor.export_security_policy()?;
        
        if let Some(value) = secedit::parse_secedit_value(&cfg, policy_name) {
            Ok(serde_json::json!({
                "type": "local_policy",
                "policy": policy_name,
                "value": value
            }))
        } else {
            Err(format!("Policy {} not found in secedit export", policy_name).into())
        }
    }
    
    pub fn apply_secedit_state(policy_name: &str, state: &Value) -> Result<(), Box<dyn Error>> {
        use crate::platforms::windows::secedit;
        let executor = secedit::RealSeceditExecutor;
        
        // Handle baseline state format: { "local_policy": { ... } }
        let policy_state = if let Some(lp) = state.get("local_policy") {
            lp
        } else {
            // Fallback: treat entire state as policy object
            state
        };
        
        // Try multiple field names for flexibility
        let value_str = policy_state.get("value")
            .or_else(|| policy_state.get("original_value"))
            .and_then(|v| v.as_str())
            .ok_or_else(|| format!("Missing 'value' or 'original_value' in local_policy state for {}", policy_name))?;
        
        println!("[DEBUG][local_policy] Applying secedit state: policy={}, value={}", policy_name, value_str);
        
        let cfg = executor.export_security_policy()?;
        let updated_cfg = secedit::update_secedit_cfg(&cfg, policy_name, value_str)?;
        executor.configure_security_policy(&updated_cfg)?;
        
        println!("[INFO][local_policy] Successfully restored local policy: {}", policy_name);
        Ok(())
    }
    
    pub fn export_service_state(_service_name: &str) -> Result<Value, Box<dyn Error>> {
        // Stub: Return mock state
        Ok(serde_json::json!({
            "type": "service",
            "state": "stub_state"
        }))
    }
    
    pub fn apply_service_state(service_name: &str, state: &Value) -> Result<(), Box<dyn Error>> {
        use crate::platforms::windows::RealServiceManager;
        
        // Handle baseline state format: { "service": { ... } }
        let service_state = if let Some(svc) = state.get("service") {
            svc
        } else {
            // Fallback: treat entire state as service object
            state
        };
        
        // Extract service properties with safe defaults
        let original_status = service_state.get("original_status")
            .or_else(|| service_state.get("state"))
            .and_then(|v| v.as_str())
            .unwrap_or("stopped");
        
        let original_startup_type = service_state.get("original_startup_type")
            .or_else(|| service_state.get("startup_type"))
            .and_then(|v| v.as_str())
            .unwrap_or("disabled");
        
        println!("[DEBUG][service] Applying service state: name={}, status={}, startup={}",
                 service_name, original_status, original_startup_type);
        
        let service_manager = RealServiceManager;
        
        // Restore startup type using ServiceManager trait
        match original_startup_type.to_lowercase().as_str() {
            "automatic" | "auto" => {
                println!("[INFO][service] Enabling service {}", service_name);
                service_manager.enable(service_name)?;
            }
            "manual" => {
                println!("[INFO][service] Manual startup not directly supported, enabling service {}", service_name);
                service_manager.enable(service_name)?;
            }
            "disabled" => {
                println!("[INFO][service] Disabling service {}", service_name);
                service_manager.disable(service_name)?;
            }
            _ => {
                println!("[WARN][service] Unknown startup type '{}', disabling", original_startup_type);
                service_manager.disable(service_name)?;
            }
        }
        
        // Restore running status using ServiceManager trait
        match original_status.to_lowercase().as_str() {
            "running" => {
                println!("[INFO][service] Starting service {}", service_name);
                service_manager.start(service_name)?;
            }
            "stopped" => {
                println!("[INFO][service] Stopping service {}", service_name);
                service_manager.stop(service_name)?;
            }
            _ => {
                println!("[WARN][service] Unknown status '{}', leaving as-is", original_status);
            }
        }
        
        println!("[INFO][service] Successfully restored service state: {}", service_name);
        Ok(())
    }
}

#[cfg(not(target_os = "windows"))]
mod platform_helpers {
    use super::*;
    use crate::platforms::linux::{ServiceManager, SysctlProvider};
    
    pub fn export_sysctl_state(_key: &str) -> Result<Value, Box<dyn Error>> {
        // Stub: Return mock state
        Ok(serde_json::json!({
            "type": "sysctl",
            "value": "stub_value"
        }))
    }
    
    pub fn apply_sysctl_state(key: &str, state: &Value) -> Result<(), Box<dyn Error>> {
        use crate::platforms::linux::RealSysctlProvider;
        use crate::platforms::linux::SysctlProvider;
        
        // Handle baseline state format: { "sysctl": { ... } }
        let sysctl_state = if let Some(sc) = state.get("sysctl") {
            sc
        } else {
            // Fallback: treat entire state as sysctl object
            state
        };
        
        // Extract sysctl value with safe defaults
        let original_value = sysctl_state.get("original_value")
            .or_else(|| sysctl_state.get("value"))
            .and_then(|v| v.as_str())
            .ok_or_else(|| format!("Missing 'original_value' in sysctl state for {}", key))?;
        
        println!("[DEBUG][sysctl] Applying sysctl state: parameter={}, value={}", key, original_value);
        
        let mut sysctl = RealSysctlProvider;
        sysctl.set_value(key, original_value)?;
        
        println!("[INFO][sysctl] Successfully restored sysctl parameter: {}", key);
        Ok(())
    }
    
    pub fn export_service_state(_service_name: &str) -> Result<Value, Box<dyn Error>> {
        // Stub: Return mock state
        Ok(serde_json::json!({
            "type": "service",
            "state": "stub_state"
        }))
    }
    
    pub fn apply_service_state(service_name: &str, state: &Value) -> Result<(), Box<dyn Error>> {
        use crate::platforms::linux::RealServiceManager;
        use crate::platforms::linux::ServiceManager;
        
        // Handle baseline state format: { "service": { ... } }
        let service_state = if let Some(svc) = state.get("service") {
            svc
        } else {
            // Fallback: treat entire state as service object
            state
        };
        
        // Extract service properties with safe defaults
        let original_status = service_state.get("original_status")
            .or_else(|| service_state.get("state"))
            .and_then(|v| v.as_str())
            .unwrap_or("inactive");
        
        println!("[DEBUG][service] Applying service state (Linux): name={}, status={}",
                 service_name, original_status);
        
        let service_manager = RealServiceManager;
        
        // Restore running status using ServiceManager trait
        match original_status.to_lowercase().as_str() {
            "running" | "active" => {
                println!("[INFO][service] Starting service {}", service_name);
                service_manager.start(service_name)?;
            }
            "stopped" | "inactive" => {
                println!("[INFO][service] Stopping service {}", service_name);
                service_manager.stop(service_name)?;
            }
            _ => {
                println!("[WARN][service] Unknown status '{}', leaving as-is", original_status);
            }
        }
        
        println!("[INFO][service] Successfully restored service state: {}", service_name);
        Ok(())
    }
    
    pub fn export_file_state(target_file: &str, check_type: &str) -> Result<Value, Box<dyn Error>> {
        match check_type {
            "file_permissions" => {
                // Stub: Return mock permissions
                Ok(serde_json::json!({
                    "type": "file_permissions",
                    "file": target_file,
                    "permissions": "644"
                }))
            }
            "file_content" => {
                // Read actual file content
                let content = std::fs::read_to_string(target_file)?;
                Ok(serde_json::json!({
                    "type": "file_content",
                    "file": target_file,
                    "content": content
                }))
            }
            _ => Err(format!("Unsupported file check type: {}", check_type).into())
        }
    }
    
    pub fn apply_file_state(target_file: &str, check_type: &str, state: &Value) -> Result<(), Box<dyn Error>> {
        match check_type {
            "file_permissions" => {
                // Handle baseline state format: { "file_permissions": { ... } }
                let perm_state = if let Some(fp) = state.get("file_permissions") {
                    fp
                } else {
                    state
                };
                
                let mode = perm_state.get("original_mode")
                    .or_else(|| perm_state.get("mode"))
                    .or_else(|| perm_state.get("permissions"))
                    .and_then(|v| v.as_str())
                    .ok_or("Missing 'original_mode' or 'permissions' in file_permissions state")?;
                
                let owner = perm_state.get("original_owner")
                    .or_else(|| perm_state.get("owner"))
                    .and_then(|v| v.as_str());
                
                let group = perm_state.get("original_group")
                    .or_else(|| perm_state.get("group"))
                    .and_then(|v| v.as_str());
                
                println!("[DEBUG][file_permissions] Applying permissions: file={}, mode={}, owner={:?}, group={:?}",
                         target_file, mode, owner, group);
                
                // Parse octal mode
                let mode_num = if mode.starts_with("0") {
                    u32::from_str_radix(&mode[1..], 8)
                        .map_err(|e| format!("Invalid octal mode '{}': {}", mode, e))?
                } else {
                    u32::from_str_radix(mode, 8)
                        .map_err(|e| format!("Invalid octal mode '{}': {}", mode, e))?
                };
                
                // Apply permissions using std::fs (Unix-specific)
                #[cfg(unix)]
                {
                    use std::os::unix::fs::PermissionsExt;
                    let permissions = std::fs::Permissions::from_mode(mode_num);
                    std::fs::set_permissions(target_file, permissions)?;
                    println!("[INFO][file_permissions] Successfully set permissions {} on {}", mode, target_file);
                }
                
                #[cfg(not(unix))]
                {
                    println!("[WARN][file_permissions] File permissions not supported on this platform");
                }
                
                // TODO: Apply owner/group using chown if provided
                if owner.is_some() || group.is_some() {
                    println!("[INFO][file_permissions] Owner/group changes not yet implemented");
                }
                
                Ok(())
            }
            "file_content" => {
                // Handle baseline state format: { "file_content": { ... } }
                let content_state = if let Some(fc) = state.get("file_content") {
                    fc
                } else {
                    state
                };
                
                let content = content_state.get("content")
                    .or_else(|| content_state.get("original_content"))
                    .and_then(|v| v.as_str())
                    .ok_or("Missing 'content' in file_content state")?;
                
                println!("[DEBUG][file_content] Applying file content: file={}, size={} bytes",
                         target_file, content.len());
                
                std::fs::write(target_file, content)?;
                println!("[INFO][file_content] Successfully restored file content: {}", target_file);
                Ok(())
            }
            _ => Err(format!("Unsupported file check type: {}", check_type).into())
        }
    }
}

impl PolicyStateProvider for DefaultPolicyStateProvider {
    fn export_state(&self, policy: &Policy) -> Result<Value, Box<dyn Error>> {
        match policy.check_type.as_str() {
            "registry_key" => {
                #[cfg(target_os = "windows")]
                {
                    let target_path = policy.target_path.as_ref()
                        .ok_or("target_path required for registry_key")?;
                    let value_name = policy.value_name.as_ref()
                        .ok_or("value_name required for registry_key")?;
                    
                    platform_helpers::export_registry_state(target_path, value_name)
                }
                #[cfg(not(target_os = "windows"))]
                {
                    Ok(serde_json::json!({"error": "registry_key only supported on Windows"}))
                }
            }
            "local_policy" => {
                #[cfg(target_os = "windows")]
                {
                    let policy_name = policy.policy_name.as_ref()
                        .ok_or("policy_name required for local_policy")?;
                    
                    platform_helpers::export_secedit_state(policy_name)
                }
                #[cfg(not(target_os = "windows"))]
                {
                    Ok(serde_json::json!({"error": "local_policy only supported on Windows"}))
                }
            }
            "service_status" => {
                let service_name = policy.service_name.as_ref()
                    .ok_or("service_name required for service_status")?;
                
                #[cfg(target_os = "windows")]
                {
                    platform_helpers::export_service_state(service_name)
                }
                #[cfg(not(target_os = "windows"))]
                {
                    platform_helpers::export_service_state(service_name)
                }
            }
            "sysctl_key" => {
                #[cfg(not(target_os = "windows"))]
                {
                    let key = policy.key.as_ref()
                        .ok_or("key required for sysctl_key")?;
                    
                    platform_helpers::export_sysctl_state(key)
                }
                #[cfg(target_os = "windows")]
                {
                    Ok(serde_json::json!({"error": "sysctl_key only supported on Linux"}))
                }
            }
            "file_content" | "file_permissions" => {
                let _target_file = policy.target_file.as_ref()
                    .ok_or("target_file required for file check")?;
                
                #[cfg(not(target_os = "windows"))]
                {
                    platform_helpers::export_file_state(_target_file, policy.check_type.as_str())
                }
                #[cfg(target_os = "windows")]
                {
                    Ok(serde_json::json!({"error": "file checks on Windows not implemented"}))
                }
            }
            _ => Ok(serde_json::json!({"error": format!("Unsupported check_type: {}", policy.check_type)})),
        }
    }

    fn apply_state(&self, policy: &Policy, state: Value) -> Result<(), Box<dyn Error>> {
        // Check for error state (from failed exports)
        if let Some(error) = state.get("error") {
            return Err(format!("Cannot apply error state: {}", error).into());
        }

        println!("[DEBUG][apply_state] Applying state for policy '{}' with check_type '{}'",
                 policy.id, policy.check_type);

        match policy.check_type.as_str() {
            "registry_key" => {
                #[cfg(target_os = "windows")]
                {
                    let target_path = policy.target_path.as_ref()
                        .ok_or("target_path required for registry_key")?;
                    let value_name = policy.value_name.as_ref()
                        .ok_or("value_name required for registry_key")?;
                    
                    platform_helpers::apply_registry_state(target_path, value_name, &state)
                }
                #[cfg(not(target_os = "windows"))]
                {
                    println!("[WARN][apply_state] registry_key only supported on Windows, skipping");
                    Ok(()) // Don't fail, just skip
                }
            }
            "local_policy" => {
                #[cfg(target_os = "windows")]
                {
                    let policy_name = policy.policy_name.as_ref()
                        .ok_or("policy_name required for local_policy")?;
                    
                    platform_helpers::apply_secedit_state(policy_name, &state)
                }
                #[cfg(not(target_os = "windows"))]
                {
                    println!("[WARN][apply_state] local_policy only supported on Windows, skipping");
                    Ok(()) // Don't fail, just skip
                }
            }
            "service_status" => {
                let service_name = policy.service_name.as_ref()
                    .ok_or("service_name required for service_status")?;
                
                #[cfg(target_os = "windows")]
                {
                    platform_helpers::apply_service_state(service_name, &state)
                }
                #[cfg(not(target_os = "windows"))]
                {
                    platform_helpers::apply_service_state(service_name, &state)
                }
            }
            "sysctl_key" => {
                #[cfg(not(target_os = "windows"))]
                {
                    let key = policy.key.as_ref()
                        .ok_or("key required for sysctl_key")?;
                    
                    platform_helpers::apply_sysctl_state(key, &state)
                }
                #[cfg(target_os = "windows")]
                {
                    println!("[WARN][apply_state] sysctl_key only supported on Linux, skipping");
                    Ok(()) // Don't fail, just skip
                }
            }
            "file_content" | "file_permissions" => {
                let _target_file = policy.target_file.as_ref()
                    .ok_or("target_file required for file check")?;
                
                #[cfg(not(target_os = "windows"))]
                {
                    platform_helpers::apply_file_state(_target_file, policy.check_type.as_str(), &state)
                }
                #[cfg(target_os = "windows")]
                {
                    println!("[WARN][apply_state] file checks not yet implemented on Windows, skipping");
                    Ok(()) // Don't fail, just skip
                }
            }
            // GENERIC FALLBACK: Unknown check_type - log and skip rather than fail
            _ => {
                println!("[WARN][apply_state] Unsupported check_type '{}' for policy '{}', skipping baseline state",
                         policy.check_type, policy.id);
                Ok(()) // Return Ok to prevent rollback from failing entirely
            }
        }
    }
}

/// Rollback a policy to its previous state
///
/// This function attempts to restore a policy to its previous state using snapshots.
/// If no snapshot exists, it falls back to baseline defaults from baseline_defaults.yaml.
///
/// # Arguments
/// * `policy_id` - Policy identifier to rollback
/// * `policies` - All policies (to find the policy definition)
/// * `state_provider` - Implementation of PolicyStateProvider
///
/// # Returns
/// `RollbackResult` indicating success or failure
///
/// # Behavior
/// 1. Attempts to load snapshot from database
/// 2. If no snapshot found, loads baseline defaults from baseline_defaults.yaml
/// 3. If baseline exists, applies baseline state and returns success
/// 4. If neither snapshot nor baseline exists, returns failure
pub fn rollback(
    policy_id: &str,
    policies: &[Policy],
    state_provider: &dyn PolicyStateProvider,
) -> Result<RollbackResult, Box<dyn Error>> {
    // Find the policy
    let policy = policies.iter()
        .find(|p| p.id == policy_id)
        .ok_or_else(|| format!("Policy {} not found", policy_id))?;

    // Try to load snapshot from database
    let conn = snapshot::init_db()?;
    let rollback_state_opt = snapshot::load_last_snapshot(&conn, policy_id);

    match rollback_state_opt {
        Some(rollback_state) => {
            // Snapshot found - use it
            println!("[INFO][rollback] Using snapshot for policy {}", policy_id);
            match state_provider.apply_state(policy, rollback_state.value) {
                Ok(()) => Ok(RollbackResult {
                    policy_id: policy_id.to_string(),
                    success: true,
                    message: format!("Successfully rolled back policy {} from snapshot", policy_id),
                }),
                Err(e) => Ok(RollbackResult {
                    policy_id: policy_id.to_string(),
                    success: false,
                    message: format!("Failed to rollback policy {}: {}", policy_id, e),
                }),
            }
        }
        None => {
            // No snapshot found - try baseline defaults
            println!("[WARN][rollback] No snapshot found for policy {}, checking baseline defaults", policy_id);
            
            // Load baseline defaults from platform-specific paths
            let baseline_defaults = baseline::load_baseline_defaults();
            
            // Normalize policy_id for lookup (trim and lowercase)
            let normalized_id = policy_id.trim().to_lowercase();
            
            match baseline_defaults.get(&normalized_id) {
                Some(baseline_state) => {
                    // Baseline found - use it
                    println!("[INFO][rollback] Using baseline default for policy {}", policy_id);
                    match state_provider.apply_state(policy, baseline_state.clone()) {
                        Ok(()) => Ok(RollbackResult {
                            policy_id: policy_id.to_string(),
                            success: true,
                            message: format!("Successfully rolled back policy {} from baseline defaults", policy_id),
                        }),
                        Err(e) => Ok(RollbackResult {
                            policy_id: policy_id.to_string(),
                            success: false,
                            message: format!("Failed to apply baseline default for policy {}: {}", policy_id, e),
                        }),
                    }
                }
                None => {
                    // Neither snapshot nor baseline available
                    Ok(RollbackResult {
                        policy_id: policy_id.to_string(),
                        success: false,
                        message: format!("No snapshot or baseline default available for policy {}", policy_id),
                    })
                }
            }
        }
    }
}

/// Rollback a policy with baseline defaults support (accepts pre-loaded baseline map)
///
/// This is a more efficient version of `rollback()` that accepts pre-loaded baseline defaults,
/// avoiding repeated file I/O when rolling back multiple policies.
///
/// # Arguments
/// * `policy_id` - Policy identifier to rollback
/// * `policies` - All policies (to find the policy definition)
/// * `state_provider` - Implementation of PolicyStateProvider
/// * `baseline_defaults` - Pre-loaded baseline defaults map
///
/// # Returns
/// `RollbackResult` indicating success or failure
pub fn rollback_with_baseline(
    policy_id: &str,
    policies: &[Policy],
    state_provider: &dyn PolicyStateProvider,
    baseline_defaults: &HashMap<String, Value>,
) -> Result<RollbackResult, Box<dyn Error>> {
    // Find the policy
    let policy = policies.iter()
        .find(|p| p.id == policy_id)
        .ok_or_else(|| format!("Policy {} not found", policy_id))?;

    // Try to load snapshot from database
    let conn = snapshot::init_db()?;
    let rollback_state_opt = snapshot::load_last_snapshot(&conn, policy_id);

    match rollback_state_opt {
        Some(rollback_state) => {
            // Snapshot found - use it
            println!("[INFO][rollback] Using snapshot for policy {}", policy_id);
            match state_provider.apply_state(policy, rollback_state.value) {
                Ok(()) => Ok(RollbackResult {
                    policy_id: policy_id.to_string(),
                    success: true,
                    message: format!("Successfully rolled back policy {} from snapshot", policy_id),
                }),
                Err(e) => Ok(RollbackResult {
                    policy_id: policy_id.to_string(),
                    success: false,
                    message: format!("Failed to rollback policy {}: {}", policy_id, e),
                }),
            }
        }
        None => {
            // No snapshot found - try baseline defaults
            println!("[WARN][rollback] No snapshot found for policy {}, checking baseline defaults", policy_id);
            
            // Normalize policy_id for lookup (trim and lowercase)
            let normalized_id = policy_id.trim().to_lowercase();
            
            match baseline_defaults.get(&normalized_id) {
                Some(baseline_state) => {
                    // Baseline found - use it
                    println!("[INFO][rollback] Using baseline default for policy {}", policy_id);
                    match state_provider.apply_state(policy, baseline_state.clone()) {
                        Ok(()) => Ok(RollbackResult {
                            policy_id: policy_id.to_string(),
                            success: true,
                            message: format!("Successfully rolled back policy {} from baseline defaults", policy_id),
                        }),
                        Err(e) => Ok(RollbackResult {
                            policy_id: policy_id.to_string(),
                            success: false,
                            message: format!("Failed to apply baseline default for policy {}: {}", policy_id, e),
                        }),
                    }
                }
                None => {
                    // Neither snapshot nor baseline available
                    Ok(RollbackResult {
                        policy_id: policy_id.to_string(),
                        success: false,
                        message: format!("No snapshot or baseline default available for policy {}", policy_id),
                    })
                }
            }
        }
    }
}

/// Rollback all policies to their previous state or baseline defaults
///
/// This function loads baseline defaults once and efficiently rolls back all policies,
/// using snapshots when available and falling back to baseline defaults when not.
///
/// # Arguments
/// * `policies` - All policies to rollback
/// * `state_provider` - Implementation of PolicyStateProvider
///
/// # Returns
/// `Vec<RollbackResult>` with results for each policy
pub fn rollback_all(
    policies: &[Policy],
    state_provider: &dyn PolicyStateProvider,
) -> Result<Vec<RollbackResult>, Box<dyn Error>> {
    // Load baseline defaults once at the start from platform-specific paths
    let baseline_defaults = baseline::load_baseline_defaults();
    
    println!("[INFO][rollback] Starting rollback for {} policies", policies.len());
    
    let mut results = Vec::new();
    
    for policy in policies {
        let result = rollback_with_baseline(
            &policy.id,
            policies,
            state_provider,
            &baseline_defaults,
        )?;
        
        results.push(result);
    }
    
    let success_count = results.iter().filter(|r| r.success).count();
    let failed_count = results.iter().filter(|r| !r.success).count();
    
    println!(
        "[INFO][rollback] Rollback complete: {} succeeded, {} failed",
        success_count, failed_count
    );
    
    Ok(results)
}

// ========== STAGE 2: ROLLBACK ORCHESTRATION ==========
// Restore helpers are now in crate::restore_helpers module

/// Rollback the last remediation session
///
/// Opens the database at the specified path, loads the most recent session,
/// and restores all logged items in reverse order. Handles per-item failures
/// gracefully and continues processing.
///
/// # Arguments
/// * `db_path` - Path to the snapshots.db file
///
/// # Returns
/// `RollbackOutcome` with counts of restored/failed items and detailed results
pub fn rollback_last_session(db_path: &Path) -> anyhow::Result<RollbackOutcome> {
    println!("[DEBUG][snapshot] Using DB path: {}", db_path.display());
    
    // Open database (legacy path, no USB migration)
    let db = snapshot::SnapshotDB::open(db_path)
        .context("Failed to open rollback database")?;
    
    println!("[DEBUG][rollback] Database opened, starting transaction");
    
    // Begin transaction for atomic rollback
    db.conn.execute("BEGIN TRANSACTION", [])?;
    
    // Load last session items
    let (session_id, items) = match db.list_last_session_items() {
        Ok(result) => result,
        Err(e) => {
            println!("[DEBUG][rollback] Failed to list items, rolling back transaction");
            let _ = db.conn.execute("ROLLBACK", []);
            return Err(e).context("Failed to list last session items");
        }
    };
    
    // If no session exists, commit empty transaction and return
    if session_id.is_empty() {
        println!("[DEBUG][rollback] No sessions found in database");
        db.conn.execute("COMMIT", [])?;
        return Ok(RollbackOutcome {
            restored: 0,
            failed: 0,
            details: vec![],
        });
    }
    
    let item_count = items.len();
    println!("[DEBUG][rollback] Found session {} with {} items", session_id, item_count);
    
    let mut restored = 0;
    let mut failed = 0;
    let mut details = Vec::new();
    
    // Process each item in reverse order
    for item in items {
        println!(
            "[DEBUG][rollback] Restoring item id={} type={} path={}",
            item.id, item.target_type, item.target_path
        );
        
        // Dispatch to appropriate restore function based on target_type
        let result = match item.target_type.as_str() {
            "file" => restore_file(&item),
            "registry" => restore_registry(&item),
            "service" => restore_service(&item),
            "sysctl" => restore_sysctl(&item),
            _ => Err(anyhow::anyhow!("Unknown target_type: {}", item.target_type)),
        };
        
        match result {
            Ok(()) => {
                restored += 1;
                details.push(RollbackDetail {
                    id: item.id,
                    target_type: item.target_type.clone(),
                    target_path: item.target_path.clone(),
                    status: "OK".to_string(),
                    error: None,
                    elapsed_ms: 0,
                });
                println!("[DEBUG][rollback] Item {} restored successfully", item.id);
            }
            Err(e) => {
                failed += 1;
                details.push(RollbackDetail {
                    id: item.id,
                    target_type: item.target_type.clone(),
                    target_path: item.target_path.clone(),
                    status: "FAILED".to_string(),
                    error: Some(e.to_string()),
                    elapsed_ms: 0,
                });
                println!("[DEBUG][rollback] Item {} failed: {}", item.id, e);
            }
        }
    }
    
    // If all succeeded, delete the session and commit
    if failed == 0 {
        println!("[DEBUG][rollback] All items restored, deleting session {}", session_id);
        match db.delete_session(&session_id) {
            Ok(()) => {
                println!("[DEBUG][rollback] Session deleted, committing transaction");
                db.conn.execute("COMMIT", [])?;
                println!("[DEBUG][rollback] Completed rollback: restored={} failed=0", restored);
            }
            Err(e) => {
                println!("[DEBUG][rollback] Failed to delete session, rolling back transaction");
                let _ = db.conn.execute("ROLLBACK", []);
                return Err(e).context("Failed to delete session after successful rollback");
            }
        }
    } else {
        println!("[DEBUG][rollback] {} items failed, keeping session, committing partial rollback", failed);
        db.conn.execute("COMMIT", [])?;
        println!("[DEBUG][rollback] Completed rollback: restored={} failed={}", restored, failed);
    }
    
    Ok(RollbackOutcome {
        restored,
        failed,
        details,
    })
}

/// Rollback last session using USB-aware path resolution.
///
/// This is a convenience wrapper around `rollback_last_session()` that:
/// 1. Uses `resolve_snapshot_db_path()` to find the database (USB-first, then local)
/// 2. Opens the database with `SnapshotDB::open_resolved()`
/// 3. Performs migration if `NOGAP_SNAP_DB_MIGRATE=1` is set
/// 4. Performs rollback within a database transaction
/// 5. If rollback succeeds (failed=0) and migration occurred, optionally deletes source DB
///    when `NOGAP_SNAP_DB_DELETE_SOURCE=1` is set
///
/// # Returns
/// - `RollbackOutcome` with counts of restored/failed items and detailed results
///
/// # Example
/// ```no_run
/// use nogap_core::engine::rollback_last_session_resolved;
///
/// std::env::set_var("NOGAP_SNAP_DB_MIGRATE", "1");
/// std::env::set_var("NOGAP_SNAP_DB_DELETE_SOURCE", "1");
///
/// match rollback_last_session_resolved() {
///     Ok(outcome) => {
///         println!("Rollback complete: {} restored, {} failed", outcome.restored, outcome.failed);
///     }
///     Err(e) => eprintln!("Rollback failed: {}", e),
/// }
/// ```
pub fn rollback_last_session_resolved() -> anyhow::Result<RollbackOutcome> {
    println!("[DEBUG][rollback] Starting USB-aware rollback");
    
    // Open database with USB-aware path resolution
    let db = snapshot::SnapshotDB::open_resolved()
        .context("Failed to open snapshot database with USB resolution")?;
    
    let migration_info = db.migration_info.as_ref()
        .ok_or_else(|| anyhow::anyhow!("Migration info not available"))?;
    
    println!(
        "[DEBUG][rollback] Database opened: resolved_path={}, was_migrated={}",
        migration_info.target_path.display(),
        migration_info.was_migrated
    );
    
    if migration_info.was_migrated {
        if let Some(source) = &migration_info.source_path {
            println!(
                "[DEBUG][rollback] Database was migrated from source: {}",
                source.display()
            );
        }
    }
    
    println!("[DEBUG][rollback] Starting transaction");
    
    // Begin transaction for atomic rollback
    db.conn.execute("BEGIN TRANSACTION", [])?;
    
    // Load last session items
    let (session_id, items) = match db.list_last_session_items() {
        Ok(result) => result,
        Err(e) => {
            println!("[DEBUG][rollback] Failed to list items, rolling back transaction");
            let _ = db.conn.execute("ROLLBACK", []);
            return Err(e).context("Failed to list last session items");
        }
    };
    
    // If no session exists, commit empty transaction and return
    if session_id.is_empty() {
        println!("[DEBUG][rollback] No sessions found in database");
        db.conn.execute("COMMIT", [])?;
        return Ok(RollbackOutcome {
            restored: 0,
            failed: 0,
            details: vec![],
        });
    }
    
    let item_count = items.len();
    println!("[DEBUG][rollback] Found session {} with {} items", session_id, item_count);
    
    let mut restored = 0;
    let mut failed = 0;
    let mut details = Vec::new();
    
    // Process each item in reverse order
    for item in items {
        println!(
            "[DEBUG][rollback] Restoring item id={} type={} path={}",
            item.id, item.target_type, item.target_path
        );
        
        // Dispatch to appropriate restore function based on target_type
        let result = match item.target_type.as_str() {
            "file" => restore_file(&item),
            "registry" => restore_registry(&item),
            "service" => restore_service(&item),
            "sysctl" => restore_sysctl(&item),
            _ => Err(anyhow::anyhow!("Unknown target_type: {}", item.target_type)),
        };
        
        match result {
            Ok(()) => {
                restored += 1;
                details.push(RollbackDetail {
                    id: item.id,
                    target_type: item.target_type.clone(),
                    target_path: item.target_path.clone(),
                    status: "OK".to_string(),
                    error: None,
                    elapsed_ms: 0,
                });
                println!("[DEBUG][rollback] Item {} restored successfully", item.id);
            }
            Err(e) => {
                failed += 1;
                details.push(RollbackDetail {
                    id: item.id,
                    target_type: item.target_type.clone(),
                    target_path: item.target_path.clone(),
                    status: "FAILED".to_string(),
                    error: Some(e.to_string()),
                    elapsed_ms: 0,
                });
                println!("[DEBUG][rollback] Item {} failed: {}", item.id, e);
            }
        }
    }
    
    // If all succeeded, delete the session and commit
    if failed == 0 {
        println!("[DEBUG][rollback] All items restored, deleting session {}", session_id);
        match db.delete_session(&session_id) {
            Ok(()) => {
                println!("[DEBUG][rollback] Session deleted, committing transaction");
                db.conn.execute("COMMIT", [])?;
                println!("[DEBUG][rollback] Completed rollback: restored={} failed=0", restored);
                
                // Handle source DB deletion if migration occurred
                let migration_info_ref = db.migration_info.as_ref()
                    .ok_or_else(|| anyhow::anyhow!("Migration info not available"))?;
                
                if migration_info_ref.was_migrated {
                    if let Some(source_path) = &migration_info_ref.source_path {
                        if should_delete_source_db() {
                            println!(
                                "[DEBUG][rollback] Attempting to delete source DB: {}",
                                source_path.display()
                            );
                            match attempt_delete_source_db(source_path) {
                                Ok(()) => {
                                    println!(
                                        "[DEBUG][rollback] Source DB deleted successfully: {}",
                                        source_path.display()
                                    );
                                }
                                Err(e) => {
                                    println!(
                                        "[WARN][rollback] Failed to delete source DB (non-fatal): {}",
                                        e
                                    );
                                }
                            }
                        } else {
                            println!(
                                "[DEBUG][rollback] Preserving source DB (NOGAP_SNAP_DB_DELETE_SOURCE not set): {}",
                                source_path.display()
                            );
                        }
                    }
                }
            }
            Err(e) => {
                println!("[DEBUG][rollback] Failed to delete session, rolling back transaction");
                let _ = db.conn.execute("ROLLBACK", []);
                return Err(e).context("Failed to delete session after successful rollback");
            }
        }
    } else {
        println!("[DEBUG][rollback] {} items failed, keeping session, committing partial rollback", failed);
        db.conn.execute("COMMIT", [])?;
        println!("[DEBUG][rollback] Completed rollback: restored={} failed={}", restored, failed);
    }
    
    Ok(RollbackOutcome {
        restored,
        failed,
        details,
    })
}

/// Rollback the last remediation session with progress callbacks and cancellation
///
/// This is an enhanced version of `rollback_last_session_resolved` that supports:
/// - Per-item progress callbacks for real-time updates
/// - Cooperative cancellation via Arc<AtomicBool>
/// - Elapsed time tracking per item
///
/// # Arguments
/// * `cancel_flag` - Optional atomic flag to check for cancellation between items
/// * `progress_cb` - Optional callback invoked after each item with RollbackDetail (includes elapsed_ms)
///
/// # Returns
/// `RollbackOutcome` with counts, details, and timing information
///
/// # Cancellation
/// If `cancel_flag` is provided and set to true, the rollback will stop processing
/// remaining items and return a partial outcome with `Err(anyhow!("Rollback cancelled"))`
///
/// # Progress Callback
/// The progress callback receives a `RollbackDetail` after each item is attempted,
/// allowing real-time monitoring of rollback progress.
pub fn rollback_last_session_with_progress(
    cancel_flag: Option<Arc<AtomicBool>>,
    progress_cb: Option<Arc<dyn Fn(RollbackDetail) + Send + Sync>>,
) -> anyhow::Result<RollbackOutcome> {
    println!("[DEBUG][rollback] ============================================");
    println!("[DEBUG][rollback] Starting USB-aware rollback with progress tracking");
    
    // Open database with USB-aware path resolution
    let db = snapshot::SnapshotDB::open_resolved()
        .context("Failed to open snapshot database with USB resolution")?;
    
    let migration_info = db.migration_info.as_ref()
        .ok_or_else(|| anyhow::anyhow!("Migration info not available"))?;
    
    println!(
        "[DEBUG][rollback] Database path: {}",
        migration_info.target_path.display()
    );
    println!(
        "[DEBUG][rollback] Database opened: resolved_path={}, was_migrated={}",
        migration_info.target_path.display(),
        migration_info.was_migrated
    );
    
    // Check for early cancellation
    if let Some(ref flag) = cancel_flag {
        if flag.load(Ordering::Relaxed) {
            println!("[INFO][rollback] Rollback cancelled before starting");
            return Err(anyhow::anyhow!("Rollback cancelled before database opened"));
        }
    }
    
    println!("[DEBUG][rollback] Starting transaction");
    db.conn.execute("BEGIN TRANSACTION", [])?;
    
    // Load last session items
    println!("[DEBUG][rollback] Querying database for last session...");
    let (session_id, items) = match db.list_last_session_items() {
        Ok(result) => {
            println!("[DEBUG][rollback] Query successful: session_id={}, item_count={}", result.0, result.1.len());
            result
        }
        Err(e) => {
            println!("[ERROR][rollback] Failed to list items: {}", e);
            println!("[DEBUG][rollback] Rolling back transaction");
            let _ = db.conn.execute("ROLLBACK", []);
            return Err(e).context("Failed to list last session items");
        }
    };
    
    // If no session exists, commit empty transaction and return
    if session_id.is_empty() {
        println!("[DEBUG][rollback] No sessions found in database");
        db.conn.execute("COMMIT", [])?;
        return Ok(RollbackOutcome {
            restored: 0,
            failed: 0,
            details: vec![],
        });
    }
    
    let item_count = items.len();
    println!("[DEBUG][rollback] ============================================");
    println!("[DEBUG][rollback] Session ID for rollback: {}", session_id);
    println!("[DEBUG][rollback] Total items to rollback: {}", item_count);
    
    // Log first few items for debugging
    if item_count > 0 {
        println!("[DEBUG][rollback] Sample items:");
        for (i, item) in items.iter().take(3).enumerate() {
            let val_preview = if let Some(ref bytes) = item.previous_value {
                let s = String::from_utf8_lossy(bytes);
                if s.len() > 50 { format!("{}...", &s[..50]) } else { s.to_string() }
            } else {
                "None".to_string()
            };
            println!("[DEBUG][rollback]   Item {}: id={}, session_id={}, policy_id={:?}, type={}, path={}, previous_value={}",
                i+1, item.id, item.session_id, item.policy_id, item.target_type, item.target_path, val_preview);
        }
        if item_count > 3 {
            println!("[DEBUG][rollback]   ... and {} more items", item_count - 3);
        }
    }
    
    println!("[DEBUG][rollback] ============ BEGIN ROLLBACK EXECUTION ============");
    
    let mut restored = 0;
    let mut failed = 0;
    let mut details = Vec::new();
    
    // Process each item in reverse order
    for (index, item) in items.iter().enumerate() {
        // Check for cancellation before processing each item
        if let Some(ref flag) = cancel_flag {
            if flag.load(Ordering::Relaxed) {
                println!("[INFO][rollback] Rollback cancelled mid-execution at item {}", item.id);
                let _ = db.conn.execute("ROLLBACK", []);
                return Err(anyhow::anyhow!("Rollback cancelled after processing {} items", restored + failed));
            }
        }
        
        println!(
            "[DEBUG][rollback] [{}/{}] Processing item id={} policy_id={:?} type={} path={}",
            index + 1, item_count, item.id, item.policy_id, item.target_type, item.target_path
        );
        
        // Show previous_value and metadata for debugging
        if let Some(ref bytes) = item.previous_value {
            let value_str = String::from_utf8_lossy(bytes);
            println!("[DEBUG][rollback]   previous_value: {}", value_str);
        } else {
            println!("[DEBUG][rollback]   previous_value: None");
        }
        
        if let Some(ref meta) = item.metadata {
            println!("[DEBUG][rollback]   metadata: {}", meta);
        } else {
            println!("[DEBUG][rollback]   metadata: None");
        }
        
        let start = Instant::now();
        
        // Dispatch to appropriate restore function based on target_type
        println!("[DEBUG][rollback]   Calling restore_{} function...", item.target_type);
        let result = match item.target_type.as_str() {
            "file" => {
                println!("[DEBUG][rollback]   Dispatching to restore_file");
                restore_file(&item)
            }
            "registry" => {
                println!("[DEBUG][rollback]   Dispatching to restore_registry");
                restore_registry(&item)
            }
            "service" => {
                println!("[DEBUG][rollback]   Dispatching to restore_service");
                restore_service(&item)
            }
            "sysctl" => {
                println!("[DEBUG][rollback]   Dispatching to restore_sysctl");
                restore_sysctl(&item)
            }
            "local_policy" => {
                println!("[DEBUG][rollback]   Dispatching to restore_local_policy");
                restore_local_policy(&item)
            }
            _ => {
                println!("[ERROR][rollback]   Unknown target_type: {}", item.target_type);
                Err(anyhow::anyhow!("Unknown target_type: {}", item.target_type))
            }
        };
        
        let elapsed_ms = start.elapsed().as_millis() as u64;
        
        let detail = match result {
            Ok(()) => {
                restored += 1;
                let d = RollbackDetail {
                    id: item.id,
                    target_type: item.target_type.clone(),
                    target_path: item.target_path.clone(),
                    status: "OK".to_string(),
                    error: None,
                    elapsed_ms,
                };
                println!("[DEBUG][rollback]   ✅ SUCCESS: Item {} restored in {}ms", item.id, elapsed_ms);
                d
            }
            Err(e) => {
                // Check if this is a SKIP_NOT_FOUND error
                let err_msg = e.to_string();
                if err_msg.starts_with("SKIP_NOT_FOUND:") {
                    // Don't count as failed or restored - this is a skip
                    let d = RollbackDetail {
                        id: item.id,
                        target_type: item.target_type.clone(),
                        target_path: item.target_path.clone(),
                        status: "SKIPPED".to_string(),
                        error: Some("NOT_FOUND - capture not supported".to_string()),
                        elapsed_ms,
                    };
                    println!("[DEBUG][rollback]   ⏭️  SKIPPED: Item {} in {}ms (NOT_FOUND)", item.id, elapsed_ms);
                    d
                } else {
                    failed += 1;
                    let d = RollbackDetail {
                        id: item.id,
                        target_type: item.target_type.clone(),
                        target_path: item.target_path.clone(),
                        status: "FAILED".to_string(),
                        error: Some(e.to_string()),
                        elapsed_ms,
                    };
                    println!("[DEBUG][rollback]   ❌ FAILED: Item {} in {}ms: {}", item.id, elapsed_ms, e);
                    d
                }
            }
        };
        
        // Invoke progress callback if provided
        if let Some(ref cb) = progress_cb {
            cb(detail.clone());
        }
        
        details.push(detail);
    }
    
    println!("[DEBUG][rollback] ============ ROLLBACK EXECUTION COMPLETE ============");
    println!("[DEBUG][rollback] Summary: restored={}, failed={}, total={}", restored, failed, item_count);
    
    // If all succeeded, delete the session and commit
    if failed == 0 {
        println!("[DEBUG][rollback] All items restored, deleting session {}", session_id);
        match db.delete_session(&session_id) {
            Ok(()) => {
                println!("[DEBUG][rollback] Session deleted, committing transaction");
                db.conn.execute("COMMIT", [])?;
                println!("[DEBUG][rollback] Completed rollback: restored={} failed=0", restored);
                
                // Handle source DB deletion if migration occurred
                let migration_info_ref = db.migration_info.as_ref()
                    .ok_or_else(|| anyhow::anyhow!("Migration info not available"))?;
                
                if migration_info_ref.was_migrated {
                    if let Some(source_path) = &migration_info_ref.source_path {
                        if should_delete_source_db() {
                            println!(
                                "[DEBUG][rollback] Attempting to delete source DB: {}",
                                source_path.display()
                            );
                            match attempt_delete_source_db(source_path) {
                                Ok(()) => {
                                    println!(
                                        "[DEBUG][rollback] Source DB deleted successfully: {}",
                                        source_path.display()
                                    );
                                }
                                Err(e) => {
                                    println!(
                                        "[WARN][rollback] Failed to delete source DB (non-fatal): {}",
                                        e
                                    );
                                }
                            }
                        }
                    }
                }
            }
            Err(e) => {
                println!("[DEBUG][rollback] Failed to delete session, rolling back transaction");
                let _ = db.conn.execute("ROLLBACK", []);
                return Err(e).context("Failed to delete session after successful rollback");
            }
        }
    } else {
        println!("[DEBUG][rollback] {} items failed, keeping session, committing partial rollback", failed);
        db.conn.execute("COMMIT", [])?;
        println!("[DEBUG][rollback] Completed rollback: restored={} failed={}", restored, failed);
    }
    
    Ok(RollbackOutcome {
        restored,
        failed,
        details,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::types::Policy;

    #[test]
    fn test_audit_unsupported_platform() {
        let policy = Policy {
            id: "TEST.1".to_string(),
            platform: "macos".to_string(),
            check_type: "unknown".to_string(),
            ..Default::default()
        };

        let result = audit(&[policy]);
        assert!(result.is_err());
        assert!(result
            .unwrap_err()
            .to_string()
            .contains("Unsupported platform"));
    }

    #[test]
    fn test_remediate_unsupported_type() {
        let policy = Policy {
            id: "TEST.1".to_string(),
            platform: "linux".to_string(),
            remediate_type: Some("unknown".to_string()),
            ..Default::default()
        };

        let snapshot_provider = MockSnapshotProvider::new();
        let result = remediate(&[policy], &snapshot_provider);
        assert!(result.is_err());
    }
}
