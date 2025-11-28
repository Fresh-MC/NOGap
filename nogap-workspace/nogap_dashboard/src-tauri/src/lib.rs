// NoGap Dashboard - Tauri Backend
// IPC commands for native policy auditing and remediation

mod atomic;
mod elev_checks;
mod helpers;
mod privilege;
mod remediation_api;
mod remediation_session;
mod reporting;
mod reporting_csv;
mod rollback_commands;
pub mod rollback_state;
mod rollback_dto;
mod rollback_api;
mod utils;
mod commands_ostree;

#[cfg(test)]
mod rollback_integration_tests;

#[cfg(target_os = "windows")]
mod windows_registry;

#[cfg(target_os = "windows")]
mod windows_secedit;

use serde::{Deserialize, Serialize};
use serde_yaml::Value as YamlValue;
use std::collections::HashMap;

#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct Policy {
    pub id: String,
    pub title: String,
    pub description: String,
    pub platform: String,
    pub severity: String,
    pub status: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FullPolicy {
    pub id: String,
    pub title: String,
    pub description: String,
    pub platform: String,
    pub severity: String,
    pub reversible: bool,
    pub check_type: String,
    pub expected_state: YamlValue,
    pub remediate_type: String,
    pub post_reboot_required: bool,
    pub reference: String,
    #[serde(default)]
    pub policy_name: Option<String>,
    #[serde(default)]
    pub target_path: Option<String>,
    #[serde(default)]
    pub value_name: Option<String>,
    #[serde(default)]
    pub set_value: Option<YamlValue>,
    #[serde(default)]
    pub set_type: Option<String>,
    #[serde(default)]
    pub service_name: Option<String>,
    #[serde(default)]
    pub remediate_params: Option<HashMap<String, YamlValue>>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct AuditResult {
    pub policy_id: String,
    pub compliant: bool,
    pub message: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct RemediateResult {
    pub policy_id: String,
    pub success: bool,
    pub message: String,
    pub reboot_required: bool,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct RollbackResult {
    pub policy_id: String,
    pub success: bool,
    pub message: String,
}

// ========== PRIVILEGE ENFORCEMENT ==========

/// Check if the current process has elevated/admin privileges
#[tauri::command]
fn cmd_check_elevation() -> Result<bool, String> {
    elev_checks::is_elevated()
        .map_err(|e| format!("Failed to check elevation status: {}", e))
}

/// Require that the current process has elevated/admin privileges
#[tauri::command]
fn cmd_require_elevation() -> Result<(), String> {
    elev_checks::ensure_admin()
        .map_err(|e| format!("Admin privilege required: {}", e))
}

// Get current operating system
#[tauri::command]
fn get_current_os() -> Result<String, String> {
    let os = std::env::consts::OS;
    match os {
        "windows" => Ok("windows".to_string()),
        "linux" => Ok("linux".to_string()),
        "macos" => Ok("linux".to_string()), // Treat macOS as Unix-like
        other => Ok(other.to_string())
    }
}

// ========== USB-FIRST POLICY LOADER ==========

/// PolicyCounts: Diagnostics for loaded policy set
#[derive(Debug, Clone)]
struct PolicyCounts {
    total: usize,
    windows: usize,
    linux: usize,
}

impl PolicyCounts {
    fn from_policies(policies: &[FullPolicy]) -> Self {
        let total = policies.len();
        let windows = policies.iter().filter(|p| p.platform.to_lowercase() == "windows").count();
        let linux = policies.iter().filter(|p| p.platform.to_lowercase() == "linux").count();
        Self { total, windows, linux }
    }
}

/// Expected internal policy counts (for diagnostics)
const EXPECTED_INTERNAL_TOTAL: usize = 431;
const EXPECTED_INTERNAL_WINDOWS: usize = 171;
const EXPECTED_INTERNAL_LINUX: usize = 260;

/// Load policies with USB-first priority and detailed diagnostics
/// 
/// Priority:
/// 1. If USB with configs/policies.yaml exists -> load ONLY from USB (even if fewer policies)
/// 2. Otherwise -> load ONLY from internal bundled policies.yaml
/// 
/// If USB is used and has fewer policies than internal, logs warning and shows UI toast.
pub fn load_policies(_handle: &tauri::AppHandle) -> Result<Vec<FullPolicy>, anyhow::Error> {
    use nogap_core::policy_parser::{find_config_on_usb, load_policy};
    
    // Try USB first - if found, use it exclusively
    if let Some(usb_path) = find_config_on_usb() {
        log::info!("🔌 USB policy file detected: {}", usb_path.display());
        
        match load_policy(usb_path.to_str().unwrap()) {
            Ok(core_policies) => {
                let usb_policies = convert_to_full_policies(core_policies)?;
                let usb_counts = PolicyCounts::from_policies(&usb_policies);
                
                log::info!("✓ Loaded USB policies - Total: {}, Windows: {}, Linux: {}", 
                    usb_counts.total, usb_counts.windows, usb_counts.linux);
                
                // Check if USB has fewer policies than internal
                if usb_counts.total < EXPECTED_INTERNAL_TOTAL {
                    let missing_windows = EXPECTED_INTERNAL_WINDOWS.saturating_sub(usb_counts.windows);
                    let missing_linux = EXPECTED_INTERNAL_LINUX.saturating_sub(usb_counts.linux);
                    
                    log::warn!("⚠ WARNING: USB policies fewer than internal — USB Total: {}, Internal Total: {}", 
                        usb_counts.total, EXPECTED_INTERNAL_TOTAL);
                    log::warn!("   Missing policies: Windows: {}, Linux: {}", missing_windows, missing_linux);
                    
                    // Note: UI toast would be shown via Tauri event in production
                    // For now, just log the warning message
                    log::warn!("   UI Warning: Loaded policies from USB (incomplete). Internal has {} policies. Missing: W:{} L:{}.",
                        EXPECTED_INTERNAL_TOTAL, missing_windows, missing_linux);
                }
                
                if usb_policies.is_empty() {
                    return Err(anyhow::anyhow!(
                        "USB policy file found at {} but contains 0 policies after parsing",
                        usb_path.display()
                    ));
                }
                
                return Ok(usb_policies);
            }
            Err(e) => {
                // USB file exists but is invalid - show detailed error
                log::error!("❌ Failed to parse USB policies at {}: {}", usb_path.display(), e);
                
                // Try to extract location from error string and show snippet
                let error_str = format!("{:?}", e);
                if error_str.contains("line") && error_str.contains("column") {
                    // Parse error location from error message
                    log::error!("   Parse error details: {}", error_str);
                    
                    // Read and show 10-line snippet around error if possible
                    if let Ok(content) = std::fs::read_to_string(&usb_path) {
                        // Try to extract line number from error
                        if let Some(line_str) = error_str.split("line ").nth(1) {
                            if let Some(line_num_str) = line_str.split_whitespace().next() {
                                if let Ok(line) = line_num_str.trim_end_matches(',').parse::<usize>() {
                                    let lines: Vec<&str> = content.lines().collect();
                                    let start = line.saturating_sub(5).max(1);
                                    let end = (line + 5).min(lines.len());
                                    
                                    log::error!("   Context (lines {}-{}):", start, end);
                                    for i in start..=end {
                                        if i == line {
                                            log::error!("   >>> {} | {}", i, lines.get(i-1).unwrap_or(&""));
                                        } else {
                                            log::error!("       {} | {}", i, lines.get(i-1).unwrap_or(&""));
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                
                log::info!("ℹ Falling back to internal bundled policies due to USB parse error");
            }
        }
    } else {
        log::info!("ℹ No USB drive with configs/policies.yaml detected");
    }
    
    // Fallback: Load internal bundled policies
    log::info!("📦 Loading internal bundled policies...");
    
    const INTERNAL_POLICIES: &str = include_str!("../../../nogap_core/policies.yaml");
    
    let core_policies: Vec<nogap_core::types::Policy> = serde_yaml::from_str(INTERNAL_POLICIES)
        .map_err(|e| {
            if let Some(location) = e.location() {
                anyhow::anyhow!("Failed to parse internal policies at line {}:{}: {}", 
                    location.line(), location.column(), e)
            } else {
                anyhow::anyhow!("Failed to parse internal policies: {}", e)
            }
        })?;
    
    let internal_policies = convert_to_full_policies(core_policies)?;
    let internal_counts = PolicyCounts::from_policies(&internal_policies);
    
    log::info!("✓ Loaded internal policies - Total: {}, Windows: {}, Linux: {}", 
        internal_counts.total, internal_counts.windows, internal_counts.linux);
    
    if internal_policies.is_empty() {
        return Err(anyhow::anyhow!(
            "Internal bundled policies.yaml parsed successfully but contains 0 policies. \
             Expected {}, got {}. This indicates a critical bundling error.",
            EXPECTED_INTERNAL_TOTAL, internal_counts.total
        ));
    }
    
    Ok(internal_policies)
}

/// Reload policies at runtime (for hot-swap USB detection)
#[tauri::command]
fn reload_policies(app_handle: tauri::AppHandle) -> Result<Vec<Policy>, String> {
    log::info!("🔄 Reloading policies (checking for USB changes)...");
    
    let full_policies = load_policies(&app_handle)
        .map_err(|e| format!("Failed to reload policies: {}", e))?;
    
    let current_os = get_current_os()?;
    
    let policies: Vec<Policy> = full_policies
        .into_iter()
        .filter(|fp| fp.platform.to_lowercase() == current_os.to_lowercase())
        .map(|fp| Policy {
            id: fp.id,
            title: fp.title,
            description: fp.description,
            platform: fp.platform,
            severity: fp.severity,
            status: "pending".to_string(),
        })
        .collect();
    
    log::info!("✓ Reloaded {} policies (filtered for {})", policies.len(), current_os);
    Ok(policies)
}

/// Convert nogap_core::types::Policy to dashboard's FullPolicy
fn convert_to_full_policies(core_policies: Vec<nogap_core::types::Policy>) -> Result<Vec<FullPolicy>, anyhow::Error> {
    core_policies
        .into_iter()
        .map(|p| {
            Ok(FullPolicy {
                id: p.id.clone(),
                title: p.title.clone().unwrap_or_default(),
                description: p.description.clone().unwrap_or_default(),
                platform: p.platform.clone(),
                severity: p.severity.clone().unwrap_or_else(|| "medium".to_string()),
                reversible: p.reversible.unwrap_or(false),
                check_type: p.check_type.clone(),
                policy_name: p.policy_name.clone(),
                expected_state: serde_yaml::to_value(&p.expected_state)
                    .unwrap_or(serde_yaml::Value::Null),
                remediate_type: p.remediate_type.clone().unwrap_or_default(),
                set_value: p.set_value.clone(),
                post_reboot_required: p.post_reboot_required.unwrap_or(false),
                reference: p.reference.clone().unwrap_or_default(),
                target_path: p.target_path.clone(),
                value_name: p.value_name.clone(),
                set_type: p.set_type.clone(),
                service_name: p.service_name.clone(),
                remediate_params: None,
            })
        })
        .collect()
}

// Wrapper command for Tauri frontend (filters by OS)
#[tauri::command]
fn load_policies_command(app_handle: tauri::AppHandle) -> Result<Vec<Policy>, String> {
    let full_policies = load_policies(&app_handle)
        .map_err(|e| format!("Failed to load policies: {}", e))?;
    
    let current_os = get_current_os()?;
    
    let policies: Vec<Policy> = full_policies
        .into_iter()
        .filter(|fp| fp.platform.to_lowercase() == current_os.to_lowercase())
        .map(|fp| Policy {
            id: fp.id,
            title: fp.title,
            description: fp.description,
            platform: fp.platform,
            severity: fp.severity,
            status: "pending".to_string(),
        })
        .collect();
    
    log::info!("📋 Returning {} policies (filtered for {})", policies.len(), current_os);
    Ok(policies)
}

// Get policy source information (for UI notifications)
#[tauri::command]
fn get_policy_source() -> Result<String, String> {
    use nogap_core::policy_parser::find_config_on_usb;
    
    if let Some(usb_path) = find_config_on_usb() {
        Ok(format!("usb:{}", usb_path.display()))
    } else {
        Ok("internal".to_string())
    }
}

// Internal: Find a policy by ID
fn find_policy(app_handle: &tauri::AppHandle, policy_id: &str) -> Result<FullPolicy, String> {
    let policies = load_policies(app_handle)
        .map_err(|e| format!("Failed to load policies: {}", e))?;
    policies
        .into_iter()
        .find(|p| p.id == policy_id)
        .ok_or_else(|| format!("Policy {} not found", policy_id))
}

// Audit a single policy
#[tauri::command]
fn audit_policy(app_handle: tauri::AppHandle, policy_id: String) -> Result<AuditResult, String> {
    let policy = find_policy(&app_handle, &policy_id)?;

    // Detect current OS
    let current_os = std::env::consts::OS;
    let policy_platform = policy.platform.as_str();

    // Check platform compatibility
    if (policy_platform == "windows" && current_os != "windows")
        || (policy_platform == "linux" && current_os != "linux")
    {
        return Ok(AuditResult {
            policy_id,
            compliant: false,
            message: format!(
                "Policy is for {} but current OS is {}",
                policy_platform, current_os
            ),
        });
    }

    // Perform audit based on check_type
    match policy.check_type.as_str() {
        "local_policy" => audit_local_policy(&policy),
        "registry_key" => audit_registry_key(&policy),
        "service_status" => audit_service_status(&policy),
        "file_permission" => audit_file_permission(&policy),
        "sysctl" => audit_sysctl(&policy),
        "ssh_config" => audit_ssh_config(&policy),
        _ => Ok(AuditResult {
            policy_id,
            compliant: false,
            message: format!("Unknown check_type: {}", policy.check_type),
        }),
    }
}

// Audit all policies
#[tauri::command]
fn audit_all_policies(app_handle: tauri::AppHandle) -> Result<Vec<AuditResult>, String> {
    let policies = load_policies(&app_handle)
        .map_err(|e| format!("Failed to load policies: {}", e))?;
    let current_os = std::env::consts::OS;

    let results: Vec<AuditResult> = policies
        .into_iter()
        .filter(|p| {
            (p.platform == "windows" && current_os == "windows")
                || (p.platform == "linux" && current_os == "linux")
        })
        .map(|p| {
            let policy_id = p.id.clone();
            audit_policy(app_handle.clone(), policy_id).unwrap_or_else(|e| AuditResult {
                policy_id: p.id.clone(),
                compliant: false,
                message: format!("Error: {}", e),
            })
        })
        .collect();

    Ok(results)
}

// Remediate a single policy
#[tauri::command]
fn remediate_policy(
    app_handle: tauri::AppHandle,
    policy_id: String,
    session_manager: tauri::State<remediation_session::RemediationSessionManager>,
) -> Result<RemediateResult, String> {
    remediate_policy_with_session(app_handle, policy_id, session_manager, None)
}

/// Internal remediate function that accepts optional session_id for batch operations
fn remediate_policy_with_session(
    app_handle: tauri::AppHandle,
    policy_id: String,
    session_manager: tauri::State<remediation_session::RemediationSessionManager>,
    shared_session_id: Option<String>,
) -> Result<RemediateResult, String> {
    use nogap_core::snapshot::{SnapshotDB, get_db_path};
    
    // Enforce admin privileges before remediation
    elev_checks::ensure_admin()
        .map_err(|e| format!("Admin privilege required for remediation: {}", e))?;

    // Check privileges before attempting remediation
    #[cfg(target_os = "windows")]
    if let Err(e) = privilege::ensure_admin() {
        return Ok(RemediateResult {
            policy_id,
            success: false,
            message: e,
            reboot_required: false,
        });
    }

    #[cfg(target_os = "linux")]
    if let Err(e) = privilege::ensure_root() {
        return Ok(RemediateResult {
            policy_id,
            success: false,
            message: e,
            reboot_required: false,
        });
    }

    let policy = find_policy(&app_handle, &policy_id)?;

    // Detect current OS
    let current_os = std::env::consts::OS;
    let policy_platform = policy.platform.as_str();

    // Check platform compatibility
    if (policy_platform == "windows" && current_os != "windows")
        || (policy_platform == "linux" && current_os != "linux")
    {
        return Ok(RemediateResult {
            policy_id,
            success: false,
            message: format!(
                "Policy is for {} but current OS is {}",
                policy_platform, current_os
            ),
            reboot_required: false,
        });
    }

    // Clone policy_id for later use
    let policy_id_for_session = policy_id.clone();
    
    // Open SnapshotDB for capturing BEFORE state
    let snapshot_db = match get_db_path() {
        Ok(db_path) => {
            match SnapshotDB::open(&db_path) {
                Ok(db) => {
                    log::info!("[tauri-remediate] ✅ Opened SnapshotDB at {}", db_path.display());
                    Some(db)
                }
                Err(e) => {
                    log::warn!("[tauri-remediate] ⚠️ Failed to open SnapshotDB: {}. Proceeding without rollback support.", e);
                    None
                }
            }
        }
        Err(e) => {
            log::warn!("[tauri-remediate] ⚠️ Failed to get DB path: {}. Proceeding without rollback support.", e);
            None
        }
    };
    
    // Use shared session_id if provided (for batch operations), otherwise generate new one
    let session_id = shared_session_id.as_ref().map(|s| s.clone()).unwrap_or_else(|| {
        format!("remediation-{}", chrono::Utc::now().timestamp_millis())
    });
    
    println!("[DEBUG][remediate] Using session_id: {}", session_id);
    log::info!("[tauri-remediate] Using session_id: {}", session_id);
    
    // Create session in SnapshotDB if available (only once per session)
    if let Some(ref db) = snapshot_db {
        // Try to create session - ignore error if already exists
        match db.create_session(&session_id) {
            Ok(()) => {
                println!("[DEBUG][remediate] Created snapshot session: {}", session_id);
                log::info!("[tauri-remediate] Created snapshot session: {}", session_id);
            }
            Err(e) => {
                // Session might already exist in batch operations, that's ok
                println!("[DEBUG][remediate] Session already exists or creation failed: {}", e);
            }
        }
    }
    
    // Convert FullPolicy to serde_yaml::Value for snapshot capture
    let policy_yaml = serde_yaml::to_value(&policy)
        .map_err(|e| format!("Failed to serialize policy: {}", e))?;
    
    // Capture BEFORE state
    if let Some(ref db) = snapshot_db {
        match db.capture_before_change(&session_id, &policy_yaml) {
            Ok(()) => {
                log::info!("[tauri-remediate] ✅ Captured snapshot for policy {}", policy.id);
            }
            Err(e) => {
                log::warn!("[tauri-remediate] ⚠️ Failed to capture snapshot for policy {}: {}. Continuing with remediation.", policy.id, e);
            }
        }
    }

    // Perform remediation based on remediate_type
    let result = match policy.remediate_type.as_str() {
        "local_policy_set" => remediate_local_policy(&policy),
        "registry_set" => remediate_registry_set(&policy),
        "service_disable" => remediate_service_disable(&policy),
        "file_permission_set" => remediate_file_permission(&policy),
        "sysctl_set" => remediate_sysctl(&policy),
        "ssh_config_set" => remediate_ssh_config(&policy),
        _ => Ok(RemediateResult {
            policy_id,
            success: false,
            message: format!("Unknown remediate_type: {}", policy.remediate_type),
            reboot_required: false,
        }),
    };
    
    // Record success/failure in SnapshotDB
    if let Some(ref db) = snapshot_db {
        match &result {
            Ok(ref remediate_result) => {
                if remediate_result.success {
                    log::info!("[tauri-remediate] ✅ Applied policy {}", policy.id);
                    let _ = db.record_change_success(&session_id, &policy.id);
                } else {
                    log::warn!("[tauri-remediate] ❌ Failed to apply policy {}: {}", policy.id, remediate_result.message);
                    let _ = db.record_change_failure(&session_id, &policy.id, &remediate_result.message);
                }
            }
            Err(e) => {
                log::error!("[tauri-remediate] ❌ Error applying policy {}: {}", policy.id, e);
                let _ = db.record_change_failure(&session_id, &policy.id, e);
            }
        }
    }

    // For single policy remediation, record individual session
    // (batch operations will record aggregated session instead)
    if shared_session_id.is_none() {
        if let Ok(ref remediate_result) = result {
            let (success_count, failure_count) = if remediate_result.success {
                (1, 0)
            } else {
                (0, 1)
            };

            let mut session = remediation_session::RemediationSession::new(
                vec![policy_id_for_session],
                success_count,
                failure_count,
            );
            
            // Override the auto-generated session_id with our consistent one
            session.session_id = session_id.clone();

            println!("[DEBUG][remediate] Recording session: {}", session.session_id);
            if let Err(e) = session_manager.record_session(session) {
                println!("[WARN] Failed to record remediation session: {}", e);
            }
        }
    }

    result
}

// Remediate all policies
#[tauri::command]
fn remediate_all_policies(
    app_handle: tauri::AppHandle,
    session_manager: tauri::State<remediation_session::RemediationSessionManager>,
) -> Result<Vec<RemediateResult>, String> {
    // Enforce admin privileges before bulk remediation
    elev_checks::ensure_admin()
        .map_err(|e| format!("Admin privilege required for bulk remediation: {}", e))?;

    // Generate single session_id for entire batch
    let session_id = format!("remediation-{}", chrono::Utc::now().timestamp_millis());
    println!("[DEBUG][remediate_all] Starting batch remediation with session_id: {}", session_id);
    log::info!("[tauri-remediate-all] Batch session: {}", session_id);

    let policies = load_policies(&app_handle)
        .map_err(|e| format!("Failed to load policies: {}", e))?;
    let current_os = std::env::consts::OS;

    let results: Vec<RemediateResult> = policies
        .into_iter()
        .filter(|p| {
            (p.platform == "windows" && current_os == "windows")
                || (p.platform == "linux" && current_os == "linux")
        })
        .map(|p| {
            let policy_id = p.id.clone();
            // Pass shared session_id to all remediations
            remediate_policy_with_session(
                app_handle.clone(),
                policy_id,
                session_manager.clone(),
                Some(session_id.clone())
            )
            .unwrap_or_else(|e| RemediateResult {
                policy_id: p.id.clone(),
                success: false,
                message: format!("Error: {}", e),
                reboot_required: false,
            })
        })
        .collect();

    // Calculate aggregated session metrics
    let success_count = results.iter().filter(|r| r.success).count();
    let failure_count = results.iter().filter(|r| !r.success).count();
    let affected_policies: Vec<String> = results.iter().map(|r| r.policy_id.clone()).collect();

    // Record aggregated remediation session with the same session_id
    let mut session = remediation_session::RemediationSession::new(
        affected_policies,
        success_count,
        failure_count,
    );
    
    // Override auto-generated session_id with our consistent one
    session.session_id = session_id.clone();

    println!("[DEBUG][remediate_all] Recording batch session: {} (success={}, failed={})", 
             session.session_id, success_count, failure_count);
    
    if let Err(e) = session_manager.record_session(session) {
        println!("[WARN] Failed to record bulk remediation session: {}", e);
    }

    Ok(results)
}

// Get system information
#[tauri::command]
fn get_system_info() -> Result<String, String> {
    let os = std::env::consts::OS;
    let arch = std::env::consts::ARCH;
    let os_display = match os {
        "windows" => "Windows",
        "linux" => "Linux",
        "macos" => "macOS",
        _ => os
    };
    Ok(format!("{} ({})", os_display, arch))
}

// Rollback a single policy to its previous state
#[tauri::command]
fn rollback_policy(policy_id: String) -> Result<RollbackResult, String> {
    // Enforce admin privileges before rollback
    elev_checks::ensure_admin()
        .map_err(|e| format!("Admin privilege required for rollback: {}", e))?;

    log::info!("[ROLLBACK] Attempting rollback for policy: {}", policy_id);
    
    // Load all policies to find the one being rolled back
    let policies_yaml = match std::fs::read_to_string("../../nogap_core/policies.yaml") {
        Ok(content) => content,
        Err(e) => return Err(format!("Failed to load policies: {}", e)),
    };
    
    let policies: Vec<FullPolicy> = match serde_yaml::from_str(&policies_yaml) {
        Ok(p) => p,
        Err(e) => return Err(format!("Failed to parse policies: {}", e)),
    };
    
    // Convert FullPolicy to nogap_core Policy
    let policy = policies.iter()
        .find(|p| p.id == policy_id)
        .ok_or_else(|| format!("Policy {} not found", policy_id))?;
    
    let core_policy = convert_to_core_policy(policy);
    
    // Perform rollback using engine
    let state_provider = nogap_core::engine::DefaultPolicyStateProvider;
    let result = nogap_core::engine::rollback(&policy_id, &[core_policy], &state_provider)
        .map_err(|e| format!("Rollback failed: {}", e))?;
    
    log::info!(
        "[ROLLBACK] Policy {} rollback result: success={}",
        policy_id,
        result.success
    );
    
    Ok(RollbackResult {
        policy_id: result.policy_id,
        success: result.success,
        message: result.message,
    })
}

// Rollback all policies that have rollback snapshots
#[tauri::command]
fn rollback_all() -> Result<Vec<RollbackResult>, String> {
    // Enforce admin privileges before bulk rollback
    elev_checks::ensure_admin()
        .map_err(|e| format!("Admin privilege required for bulk rollback: {}", e))?;

    log::info!("[ROLLBACK] Attempting rollback for all policies");
    
    // Load all policies from assets
    let policies_yaml = include_str!("../assets/policies.yaml");
    
    let policies: Vec<FullPolicy> = match serde_yaml::from_str(policies_yaml) {
        Ok(p) => p,
        Err(e) => return Err(format!("Failed to parse policies: {}", e)),
    };
    
    let mut results = Vec::new();
    let state_provider = nogap_core::engine::DefaultPolicyStateProvider;
    
    // Try to rollback each policy
    for policy in &policies {
        let core_policy = convert_to_core_policy(policy);
        
        match nogap_core::engine::rollback(&policy.id, &[core_policy], &state_provider) {
            Ok(result) => results.push(RollbackResult {
                policy_id: result.policy_id,
                success: result.success,
                message: result.message,
            }),
            Err(e) => {
                // Skip policies without rollback snapshots
                log::debug!("[ROLLBACK] Skipping policy {}: {}", policy.id, e);
            }
        }
    }
    
    log::info!("[ROLLBACK] Rolled back {} policies", results.len());
    Ok(results)
}

// Helper function to convert FullPolicy to nogap_core::types::Policy
fn convert_to_core_policy(policy: &FullPolicy) -> nogap_core::types::Policy {
    nogap_core::types::Policy {
        id: policy.id.clone(),
        title: Some(policy.title.clone()),
        description: Some(policy.description.clone()),
        platform: policy.platform.clone(),
        severity: Some(policy.severity.clone()),
        reversible: Some(policy.reversible),
        check_type: policy.check_type.clone(),
        target_file: None,
        target_glob: None,
        regex: None,
        replace_regex: None,
        replace_with: None,
        key: None,
        expected_state: None, // Not needed for rollback
        package_name: None,
        service_name: policy.service_name.clone(),
        value_name: policy.value_name.clone(),
        target_path: policy.target_path.clone(),
        policy_name: policy.policy_name.clone(),
        right_name: None,
        port: None,
        protocol: None,
        remediate_type: Some(policy.remediate_type.clone()),
        value: None,
        set_value: policy.set_value.as_ref().map(|v| v.clone()),
        set_type: policy.set_type.clone(),
        remediate_params: policy.remediate_params.as_ref().map(|map| {
            nogap_core::types::RemediateParams {
                stop: map.get("stop").and_then(|v| v.as_bool()),
                disable: map.get("disable").and_then(|v| v.as_bool()),
                start: map.get("start").and_then(|v| v.as_bool()),
                enable: map.get("enable").and_then(|v| v.as_bool()),
            }
        }),
        chmod_mode: None,
        reference: Some(policy.reference.clone()),
        post_reboot_required: Some(policy.post_reboot_required),
    }
}

// Helper function to check for admin privileges (stub for now)
#[cfg(target_os = "windows")]
fn ensure_admin() -> anyhow::Result<()> {
    // In a real implementation, this would check if running as administrator
    // For now, just return Ok - actual admin check happens at registry/system level
    Ok(())
}

// ============================================================================
// AUDIT FUNCTIONS
// ============================================================================

#[cfg(target_os = "windows")]
fn audit_local_policy(policy: &FullPolicy) -> Result<AuditResult, String> {
    use std::env;

    log::info!(
        "[policy:{}] Audit start: check_type=local_policy",
        policy.id
    );

    let policy_name = policy
        .policy_name
        .as_ref()
        .ok_or_else(|| format!("No policy_name for policy {}", policy.id))?;

    // Export secedit configuration to temporary file
    let temp_dir = env::temp_dir();
    let temp_cfg = temp_dir.join("nogap_audit_cfg.inf");
    let temp_cfg_path = temp_cfg
        .to_str()
        .ok_or_else(|| "Failed to get temp path".to_string())?;

    match windows_secedit::export_secedit_cfg() {
        Ok(cfg_content) => {
            // Parse the current value
            let current_value = windows_secedit::parse_secedit_value(&cfg_content, policy_name);

            let compliant = if let Some(current) = current_value {
                // Convert current value to YamlValue
                let actual_yaml = if let Ok(num) = current.parse::<i64>() {
                    YamlValue::Number(serde_yaml::Number::from(num))
                } else {
                    YamlValue::String(current.clone())
                };

                // Parse expected_state and perform comparison
                if let Some(obj) = policy.expected_state.as_mapping() {
                    // Handle operator-based comparison: { operator: "gte", value: 14 }
                    if let (Some(op), Some(expected_val)) = (obj.get("operator"), obj.get("value"))
                    {
                        let op_str = op.as_str().unwrap_or("eq");
                        helpers::compare_with_operator(&actual_yaml, expected_val, op_str)
                            .unwrap_or(false)
                    } else {
                        false
                    }
                } else {
                    // Simple value comparison
                    helpers::compare_with_operator(&actual_yaml, &policy.expected_state, "eq")
                        .unwrap_or(false)
                }
            } else {
                false // Policy not found in configuration
            };

            // Clean up temp file
            let _ = std::fs::remove_file(temp_cfg_path);

            log::info!(
                "[policy:{}] Audit result: compliant={}",
                policy.id,
                compliant
            );
            Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant,
                message: if compliant {
                    format!("Local policy {} is correctly set", policy_name)
                } else {
                    format!("Local policy {} does not meet expected state", policy_name)
                },
            })
        }
        Err(e) => {
            // Log as debug if it's just a missing key (expected for unconfigured policies)
            if e.to_string().contains("does not exist") || e.to_string().contains("cannot find") {
                log::debug!("[policy:{}] Policy not configured: {}", policy.id, e);
            } else {
                if e.to_string().contains("does not exist") || e.to_string().contains("cannot find") { log::debug!("[policy:{}] Policy not configured: {}", policy.id, e); } else { log::error!("[policy:{}] Audit error: {}", policy.id, e); }
            }
            Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant: false,
                message: format!("Failed to audit local policy: {}", e),
            })
        }
    }
}

#[cfg(not(target_os = "windows"))]
fn audit_local_policy(policy: &FullPolicy) -> Result<AuditResult, String> {
    Ok(AuditResult {
        policy_id: policy.id.clone(),
        compliant: false,
        message: "Local policy checks only supported on Windows".to_string(),
    })
}

#[cfg(target_os = "windows")]
fn audit_registry_key(policy: &FullPolicy) -> Result<AuditResult, String> {
    log::info!(
        "[policy:{}] Audit start: check_type=registry_key",
        policy.id
    );

    let target_path = policy
        .target_path
        .as_ref()
        .ok_or_else(|| format!("No target_path for policy {}", policy.id))?;

    let value_name = policy
        .value_name
        .as_ref()
        .ok_or_else(|| format!("No value_name for policy {}", policy.id))?;

    match windows_registry::audit_registry_value(target_path, value_name, &policy.expected_state) {
        Ok(compliant) => {
            log::info!(
                "[policy:{}] Audit result: compliant={}",
                policy.id,
                compliant
            );
            Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant,
                message: if compliant {
                    format!("Registry value {} is correctly set", value_name)
                } else {
                    format!("Registry value {} does not meet expected state", value_name)
                },
            })
        }
        Err(e) => {
            // Log as debug if it's just a missing key (expected for unconfigured policies)
            if e.to_string().contains("does not exist") || e.to_string().contains("cannot find") {
                log::debug!("[policy:{}] Policy not configured: {}", policy.id, e);
            } else {
                if e.to_string().contains("does not exist") || e.to_string().contains("cannot find") { log::debug!("[policy:{}] Policy not configured: {}", policy.id, e); } else { log::error!("[policy:{}] Audit error: {}", policy.id, e); }
            }
            Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant: false,
                message: format!("Failed to audit registry: {}", e),
            })
        }
    }
}

#[cfg(not(target_os = "windows"))]
fn audit_registry_key(policy: &FullPolicy) -> Result<AuditResult, String> {
    Ok(AuditResult {
        policy_id: policy.id.clone(),
        compliant: false,
        message: "Registry checks only supported on Windows".to_string(),
    })
}

#[cfg(target_os = "windows")]
fn audit_service_status(policy: &FullPolicy) -> Result<AuditResult, String> {
    log::info!(
        "[policy:{}] Audit start: check_type=service_status",
        policy.id
    );

    let service_name = policy
        .service_name
        .as_ref()
        .ok_or_else(|| format!("No service_name for policy {}", policy.id))?;
    // Validate identifier to avoid shell injection or unsafe names
    if !utils::validate_identifier(service_name) {
        return Ok(AuditResult {
            policy_id: policy.id.clone(),
            compliant: false,
            message: format!("Invalid service name: {}", service_name),
        });
    }
    // Use sc query to check service status
    let output = match utils::run_command_safe("sc", &["query", service_name.as_str()]) {
        Ok(o) => o,
        Err(e) => {
            return Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant: false,
                message: format!("Failed to query service {}: {}", service_name, e),
            })
        }
    };

    let stdout = String::from_utf8_lossy(&output.stdout);

    // Determine actual status
    let actual_status = if stdout.contains("STOPPED") || !output.status.success() {
        "stopped_disabled"
    } else if stdout.contains("RUNNING") {
        "running"
    } else {
        "unknown"
    };

    // Parse expected_state and perform comparison
    let compliant = if let Some(obj) = policy.expected_state.as_mapping() {
        // Handle operator-based comparison: { operator: "eq", value: "stopped_disabled" }
        if let (Some(op), Some(expected_val)) = (obj.get("operator"), obj.get("value")) {
            let op_str = op.as_str().unwrap_or("eq");
            let actual_yaml = YamlValue::String(actual_status.to_string());
            helpers::compare_with_operator(&actual_yaml, expected_val, op_str).unwrap_or(false)
        } else {
            false
        }
    } else {
        // Simple string comparison
        let expected_str = policy.expected_state.as_str().unwrap_or("");
        let actual_yaml = YamlValue::String(actual_status.to_string());
        let expected_yaml = YamlValue::String(expected_str.to_string());
        helpers::compare_with_operator(&actual_yaml, &expected_yaml, "eq").unwrap_or(false)
    };

    log::info!(
        "[policy:{}] Audit result: compliant={}, service_status={}",
        policy.id,
        compliant,
        actual_status
    );
    Ok(AuditResult {
        policy_id: policy.id.clone(),
        compliant,
        message: if compliant {
            format!("Service {} is in expected state", service_name)
        } else {
            format!(
                "Service {} is NOT in expected state (current: {})",
                service_name, actual_status
            )
        },
    })
}

#[cfg(target_os = "linux")]
fn audit_service_status(policy: &FullPolicy) -> Result<AuditResult, String> {
    use std::process::Command;

    log::info!(
        "[policy:{}] Audit start: check_type=service_status",
        policy.id
    );

    let service_name = policy
        .service_name
        .as_ref()
        .ok_or_else(|| format!("No service_name for policy {}", policy.id))?;

    // Validate identifier
    if !utils::validate_identifier(service_name) {
        return Ok(AuditResult {
            policy_id: policy.id.clone(),
            compliant: false,
            message: format!("Invalid service name: {}", service_name),
        });
    }

    // Use systemctl to check service status
    let output = match utils::run_command_safe("systemctl", &["is-active", service_name.as_str()]) {
        Ok(o) => o,
        Err(e) => {
            return Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant: false,
                message: format!("Failed to query service {}: {}", service_name, e),
            })
        }
    };

    let stdout = String::from_utf8_lossy(&output.stdout).trim().to_string();

    // Map systemctl status to normalized status
    let actual_status = if stdout == "inactive" || stdout == "failed" {
        "stopped_disabled"
    } else if stdout == "active" {
        "running"
    } else {
        &stdout
    };

    // Parse expected_state and perform comparison
    let compliant = if let Some(obj) = policy.expected_state.as_mapping() {
        // Handle operator-based comparison: { operator: "eq", value: "stopped_disabled" }
        if let (Some(op), Some(expected_val)) = (obj.get("operator"), obj.get("value")) {
            let op_str = op.as_str().unwrap_or("eq");
            let actual_yaml = YamlValue::String(actual_status.to_string());
            helpers::compare_with_operator(&actual_yaml, expected_val, op_str).unwrap_or(false)
        } else {
            false
        }
    } else {
        // Simple string comparison
        let expected_str = policy.expected_state.as_str().unwrap_or("");
        let actual_yaml = YamlValue::String(actual_status.to_string());
        let expected_yaml = YamlValue::String(expected_str.to_string());
        helpers::compare_with_operator(&actual_yaml, &expected_yaml, "eq").unwrap_or(false)
    };

    log::info!(
        "[policy:{}] Audit result: compliant={}, service_status={}",
        policy.id,
        compliant,
        actual_status
    );
    Ok(AuditResult {
        policy_id: policy.id.clone(),
        compliant,
        message: if compliant {
            format!("Service {} is in expected state", service_name)
        } else {
            format!(
                "Service {} is NOT in expected state (currently: {})",
                service_name, stdout
            )
        },
    })
}

#[cfg(not(any(target_os = "windows", target_os = "linux")))]
fn audit_service_status(policy: &FullPolicy) -> Result<AuditResult, String> {
    Ok(AuditResult {
        policy_id: policy.id.clone(),
        compliant: false,
        message: "Service checks not supported on this platform".to_string(),
    })
}

#[cfg(target_os = "linux")]
fn audit_file_permission(policy: &FullPolicy) -> Result<AuditResult, String> {
    use std::fs;
    use std::os::unix::fs::PermissionsExt;

    log::info!(
        "[policy:{}] Audit start: check_type=file_permission",
        policy.id
    );

    let target_path = policy
        .target_path
        .as_ref()
        .ok_or_else(|| format!("No target_path for policy {}", policy.id))?;

    match fs::metadata(target_path) {
        Ok(metadata) => {
            let perms = metadata.permissions();
            let mode = perms.mode();
            let actual_mode = mode & 0o777;

            // Convert actual mode to YAML value for comparison
            let actual_yaml = YamlValue::Number(serde_yaml::Number::from(actual_mode));

            // Parse expected_state and perform comparison
            let compliant = if let Some(obj) = policy.expected_state.as_mapping() {
                // Handle operator-based comparison: { operator: "eq", value: 0o644 }
                if let (Some(op), Some(expected_val)) = (obj.get("operator"), obj.get("value")) {
                    let op_str = op.as_str().unwrap_or("eq");
                    helpers::compare_with_operator(&actual_yaml, expected_val, op_str)
                        .unwrap_or(false)
                } else {
                    false
                }
            } else {
                // Simple value comparison - handle string or number
                let expected_mode = if let Some(mode_str) = policy.expected_state.as_str() {
                    u32::from_str_radix(mode_str.trim_start_matches("0o"), 8).unwrap_or(0)
                } else if let Some(mode_int) = policy.expected_state.as_i64() {
                    mode_int as u32
                } else {
                    0
                };
                let expected_yaml =
                    YamlValue::Number(serde_yaml::Number::from(expected_mode & 0o777));
                helpers::compare_with_operator(&actual_yaml, &expected_yaml, "eq").unwrap_or(false)
            };

            log::info!(
                "[policy:{}] Audit result: compliant={}, file_mode={:o}",
                policy.id,
                compliant,
                actual_mode
            );
            Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant,
                message: if compliant {
                    format!("File {} has correct permissions", target_path)
                } else {
                    format!(
                        "File {} has incorrect permissions (current: {:o})",
                        target_path, actual_mode
                    )
                },
            })
        }
        Err(e) => {
            if e.to_string().contains("does not exist") || e.to_string().contains("cannot find") { log::debug!("[policy:{}] Policy not configured: {}", policy.id, e); } else { log::error!("[policy:{}] Audit error: {}", policy.id, e); }
            Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant: false,
                message: format!("Failed to check file {}: {}", target_path, e),
            })
        }
    }
}

#[cfg(not(target_os = "linux"))]
fn audit_file_permission(policy: &FullPolicy) -> Result<AuditResult, String> {
    Ok(AuditResult {
        policy_id: policy.id.clone(),
        compliant: false,
        message: "File permission checks only supported on Linux".to_string(),
    })
}

#[cfg(target_os = "linux")]
fn audit_sysctl(policy: &FullPolicy) -> Result<AuditResult, String> {
    use std::process::Command;

    log::info!("[policy:{}] Audit start: check_type=sysctl", policy.id);

    let policy_name = policy
        .policy_name
        .as_ref()
        .ok_or_else(|| format!("No policy_name for policy {}", policy.id))?;

    let output = Command::new("sysctl").arg(policy_name).output();

    match output {
        Ok(out) => {
            let stdout = String::from_utf8_lossy(&out.stdout);
            let parts: Vec<&str> = stdout.trim().split('=').collect();

            if parts.len() == 2 {
                let current_value = parts[1].trim();

                // Try to parse as number, fall back to string
                let actual_yaml = if let Ok(num) = current_value.parse::<i64>() {
                    YamlValue::Number(serde_yaml::Number::from(num))
                } else {
                    YamlValue::String(current_value.to_string())
                };

                // Parse expected_state and perform comparison
                let compliant = if let Some(obj) = policy.expected_state.as_mapping() {
                    // Handle operator-based comparison: { operator: "gte", value: 1 }
                    if let (Some(op), Some(expected_val)) = (obj.get("operator"), obj.get("value"))
                    {
                        let op_str = op.as_str().unwrap_or("eq");
                        helpers::compare_with_operator(&actual_yaml, expected_val, op_str)
                            .unwrap_or(false)
                    } else {
                        false
                    }
                } else {
                    // Simple comparison - convert expected_state to appropriate type
                    helpers::compare_with_operator(&actual_yaml, &policy.expected_state, "eq")
                        .unwrap_or(false)
                };

                log::info!(
                    "[policy:{}] Audit result: compliant={}, sysctl_value={}",
                    policy.id,
                    compliant,
                    current_value
                );
                Ok(AuditResult {
                    policy_id: policy.id.clone(),
                    compliant,
                    message: if compliant {
                        format!("sysctl {} is correctly set", policy_name)
                    } else {
                        format!(
                            "sysctl {} is incorrect (current: {})",
                            policy_name, current_value
                        )
                    },
                })
            } else {
                log::error!(
                    "[policy:{}] Audit error: Failed to parse sysctl output",
                    policy.id
                );
                Ok(AuditResult {
                    policy_id: policy.id.clone(),
                    compliant: false,
                    message: format!("Failed to parse sysctl output for {}", policy_name),
                })
            }
        }
        Err(e) => {
            if e.to_string().contains("does not exist") || e.to_string().contains("cannot find") { log::debug!("[policy:{}] Policy not configured: {}", policy.id, e); } else { log::error!("[policy:{}] Audit error: {}", policy.id, e); }
            Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant: false,
                message: format!("Failed to query sysctl {}: {}", policy_name, e),
            })
        }
    }
}

#[cfg(not(target_os = "linux"))]
fn audit_sysctl(policy: &FullPolicy) -> Result<AuditResult, String> {
    Ok(AuditResult {
        policy_id: policy.id.clone(),
        compliant: false,
        message: "sysctl checks only supported on Linux".to_string(),
    })
}

#[cfg(target_os = "linux")]
fn audit_ssh_config(policy: &FullPolicy) -> Result<AuditResult, String> {
    use std::fs;

    log::info!("[policy:{}] Audit start: check_type=ssh_config", policy.id);

    let target_path = policy
        .target_path
        .as_ref()
        .unwrap_or(&"/etc/ssh/sshd_config".to_string());

    match fs::read_to_string(target_path) {
        Ok(content) => {
            let policy_name = policy
                .policy_name
                .as_ref()
                .ok_or_else(|| format!("No policy_name for policy {}", policy.id))?;

            // Find the current value in the config file
            let mut current_value: Option<String> = None;
            for line in content.lines() {
                let trimmed = line.trim();
                if trimmed.starts_with('#') {
                    continue;
                }
                if trimmed.starts_with(policy_name) {
                    // Extract value after the policy name
                    let parts: Vec<&str> = trimmed.splitn(2, char::is_whitespace).collect();
                    if parts.len() == 2 {
                        current_value = Some(parts[1].trim().to_string());
                        break;
                    }
                }
            }

            let compliant = if let Some(actual_value) = current_value {
                let actual_yaml = YamlValue::String(actual_value.clone());

                // Parse expected_state and perform comparison
                if let Some(obj) = policy.expected_state.as_mapping() {
                    // Handle operator-based comparison: { operator: "eq", value: "no" }
                    if let (Some(op), Some(expected_val)) = (obj.get("operator"), obj.get("value"))
                    {
                        let op_str = op.as_str().unwrap_or("eq");
                        helpers::compare_with_operator(&actual_yaml, expected_val, op_str)
                            .unwrap_or(false)
                    } else {
                        false
                    }
                } else {
                    // Simple string comparison
                    helpers::compare_with_operator(&actual_yaml, &policy.expected_state, "eq")
                        .unwrap_or(false)
                }
            } else {
                false // Setting not found in config
            };

            log::info!(
                "[policy:{}] Audit result: compliant={}",
                policy.id,
                compliant
            );
            Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant,
                message: if compliant {
                    format!("SSH config {} is correctly set", policy_name)
                } else {
                    format!("SSH config {} is not set to expected value", policy_name)
                },
            })
        }
        Err(e) => {
            if e.to_string().contains("does not exist") || e.to_string().contains("cannot find") { log::debug!("[policy:{}] Policy not configured: {}", policy.id, e); } else { log::error!("[policy:{}] Audit error: {}", policy.id, e); }
            Ok(AuditResult {
                policy_id: policy.id.clone(),
                compliant: false,
                message: format!("Failed to read SSH config: {}", e),
            })
        }
    }
}

#[cfg(not(target_os = "linux"))]
fn audit_ssh_config(policy: &FullPolicy) -> Result<AuditResult, String> {
    Ok(AuditResult {
        policy_id: policy.id.clone(),
        compliant: false,
        message: "SSH config checks only supported on Linux".to_string(),
    })
}

// ============================================================================
// REMEDIATION FUNCTIONS
// ============================================================================

#[cfg(target_os = "windows")]
fn remediate_local_policy(policy: &FullPolicy) -> Result<RemediateResult, String> {
    use std::env;

    log::info!(
        "[policy:{}] Remediate start: remediate_type=local_policy_set",
        policy.id
    );

    // Ensure admin privileges
    if let Err(e) = privilege::ensure_admin() {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("Administrator privileges required: {}", e),
            reboot_required: false,
        });
    }

    let policy_name = policy
        .policy_name
        .as_ref()
        .ok_or_else(|| format!("No policy_name for policy {}", policy.id))?;

    let set_value = policy
        .set_value
        .as_ref()
        .ok_or_else(|| format!("No set_value for policy {}", policy.id))?;

    // Convert set_value to string
    let value_str = if let Some(s) = set_value.as_str() {
        s.to_string()
    } else if let Some(num) = set_value.as_i64() {
        num.to_string()
    } else {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("Invalid set_value type: {:?}", set_value),
            reboot_required: false,
        });
    };

    // Export secedit configuration to temporary file
    let temp_dir = env::temp_dir();
    let temp_cfg = temp_dir.join("nogap_remediate_cfg.inf");
    let temp_cfg_path = temp_cfg
        .to_str()
        .ok_or_else(|| "Failed to get temp path".to_string())?;

    match windows_secedit::export_secedit_cfg() {
        Ok(cfg_content) => {
            // Update the configuration
            match windows_secedit::update_secedit_cfg(&cfg_content, policy_name, &value_str) {
                Ok(updated_cfg) => {
                    // Apply the configuration
                    match windows_secedit::apply_secedit_cfg(&updated_cfg) {
                        Ok(_) => {
                            log::info!(
                                "[policy:{}] Remediate success: set {} to {}",
                                policy.id,
                                policy_name,
                                value_str
                            );
                            Ok(RemediateResult {
                                policy_id: policy.id.clone(),
                                success: true,
                                message: format!(
                                    "Successfully set local policy {} to {}",
                                    policy_name, value_str
                                ),
                                reboot_required: policy.post_reboot_required,
                            })
                        }
                        Err(e) => {
                            // Clean up temp file
                            let _ = std::fs::remove_file(temp_cfg_path);

                            log::error!(
                                "[policy:{}] Remediate failure: apply secedit failed: {}",
                                policy.id,
                                e
                            );
                            Ok(RemediateResult {
                                policy_id: policy.id.clone(),
                                success: false,
                                message: format!("Failed to apply secedit configuration: {}", e),
                                reboot_required: false,
                            })
                        }
                    }
                }
                Err(e) => {
                    // Clean up temp file
                    let _ = std::fs::remove_file(temp_cfg_path);

                    log::error!(
                        "[policy:{}] Remediate failure: update secedit failed: {}",
                        policy.id,
                        e
                    );
                    Ok(RemediateResult {
                        policy_id: policy.id.clone(),
                        success: false,
                        message: format!("Failed to update secedit configuration: {}", e),
                        reboot_required: false,
                    })
                }
            }
        }
        Err(e) => {
            log::error!(
                "[policy:{}] Remediate failure: export secedit failed: {}",
                policy.id,
                e
            );
            Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: false,
                message: format!("Failed to export secedit configuration: {}", e),
                reboot_required: false,
            })
        }
    }
}

#[cfg(not(target_os = "windows"))]
fn remediate_local_policy(policy: &FullPolicy) -> Result<RemediateResult, String> {
    Ok(RemediateResult {
        policy_id: policy.id.clone(),
        success: false,
        message: "Local policy remediation only supported on Windows".to_string(),
        reboot_required: false,
    })
}

#[cfg(target_os = "windows")]
fn remediate_registry_set(policy: &FullPolicy) -> Result<RemediateResult, String> {
    log::info!(
        "[policy:{}] Remediate start: remediate_type=registry_set",
        policy.id
    );

    // Ensure admin privileges
    if let Err(e) = privilege::ensure_admin() {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("{}", e),
            reboot_required: false,
        });
    }

    let target_path = policy
        .target_path
        .as_ref()
        .ok_or_else(|| format!("No target_path for policy {}", policy.id))?;

    let value_name = policy
        .value_name
        .as_ref()
        .ok_or_else(|| format!("No value_name for policy {}", policy.id))?;

    let set_value = policy
        .set_value
        .as_ref()
        .ok_or_else(|| format!("No set_value for policy {}", policy.id))?;

    let set_type = policy
        .set_type
        .as_ref()
        .ok_or_else(|| format!("No set_type for policy {}", policy.id))?;

    match windows_registry::remediate_registry_value(target_path, value_name, set_value, set_type) {
        Ok(()) => {
            log::info!(
                "[policy:{}] Remediate success: set registry value {}",
                policy.id,
                value_name
            );
            Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: true,
                message: format!(
                    "Successfully set registry value {} to {:?}",
                    value_name, set_value
                ),
                reboot_required: policy.post_reboot_required,
            })
        }
        Err(e) => {
            log::error!("[policy:{}] Remediate failure: {}", policy.id, e);
            Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: false,
                message: format!("Failed to set registry value: {}", e),
                reboot_required: false,
            })
        }
    }
}

#[cfg(not(target_os = "windows"))]
fn remediate_registry_set(policy: &FullPolicy) -> Result<RemediateResult, String> {
    Ok(RemediateResult {
        policy_id: policy.id.clone(),
        success: false,
        message: "Registry remediation only supported on Windows".to_string(),
        reboot_required: false,
    })
}

#[cfg(target_os = "windows")]
fn remediate_service_disable(policy: &FullPolicy) -> Result<RemediateResult, String> {
    log::info!(
        "[policy:{}] Remediate start: remediate_type=service_disable",
        policy.id
    );

    // Ensure admin privileges
    if let Err(e) = privilege::ensure_admin() {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("{}", e),
            reboot_required: false,
        });
    }

    let service_name = policy
        .service_name
        .as_ref()
        .ok_or_else(|| format!("No service_name for policy {}", policy.id))?;

    // Validate identifier
    if !utils::validate_identifier(service_name) {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("Invalid service name: {}", service_name),
            reboot_required: false,
        });
    }

    // Stop the service
    let stop_output = match utils::run_command_safe("sc", &["stop", service_name.as_str()]) {
        Ok(o) => o,
        Err(e) => {
            return Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: false,
                message: format!("Failed to stop service {}: {}", service_name, e),
                reboot_required: false,
            })
        }
    };

    // Disable the service
    let disable_output = match utils::run_command_safe(
        "sc",
        &["config", service_name.as_str(), "start=", "disabled"],
    ) {
        Ok(o) => o,
        Err(e) => {
            return Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: false,
                message: format!("Failed to disable service {}: {}", service_name, e),
                reboot_required: false,
            })
        }
    };

    if stop_output.status.success() && disable_output.status.success() {
        log::info!(
            "[policy:{}] Remediate success: service {} stopped and disabled",
            policy.id,
            service_name
        );
        Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: true,
            message: format!("Service {} stopped and disabled successfully", service_name),
            reboot_required: policy.post_reboot_required,
        })
    } else {
        log::error!(
            "[policy:{}] Remediate failure: failed to stop/disable service {}",
            policy.id,
            service_name
        );
        Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!(
                "Failed to stop/disable service {}. May require administrator privileges.",
                service_name
            ),
            reboot_required: false,
        })
    }
}

#[cfg(target_os = "linux")]
fn remediate_service_disable(policy: &FullPolicy) -> Result<RemediateResult, String> {
    use std::process::Command;

    log::info!(
        "[policy:{}] Remediate start: remediate_type=service_disable",
        policy.id
    );

    // Ensure root privileges
    if let Err(e) = privilege::ensure_root() {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("{}", e),
            reboot_required: false,
        });
    }

    let service_name = policy
        .service_name
        .as_ref()
        .ok_or_else(|| format!("No service_name for policy {}", policy.id))?;

    // Validate identifier
    if !utils::validate_identifier(service_name) {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("Invalid service name: {}", service_name),
            reboot_required: false,
        });
    }

    // Stop the service
    let stop_output = match utils::run_command_safe("systemctl", &["stop", service_name.as_str()]) {
        Ok(o) => o,
        Err(e) => {
            return Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: false,
                message: format!("Failed to stop service {}: {}", service_name, e),
                reboot_required: false,
            })
        }
    };

    // Disable the service
    let disable_output =
        match utils::run_command_safe("systemctl", &["disable", service_name.as_str()]) {
            Ok(o) => o,
            Err(e) => {
                return Ok(RemediateResult {
                    policy_id: policy.id.clone(),
                    success: false,
                    message: format!("Failed to disable service {}: {}", service_name, e),
                    reboot_required: false,
                })
            }
        };

    if stop_output.status.success() && disable_output.status.success() {
        log::info!(
            "[policy:{}] Remediate success: service {} stopped and disabled",
            policy.id,
            service_name
        );
        Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: true,
            message: format!("Service {} stopped and disabled successfully", service_name),
            reboot_required: policy.post_reboot_required,
        })
    } else {
        log::error!(
            "[policy:{}] Remediate failure: failed to stop/disable service {}",
            policy.id,
            service_name
        );
        Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!(
                "Failed to stop/disable service {}. May require root privileges.",
                service_name
            ),
            reboot_required: false,
        })
    }
}

#[cfg(not(any(target_os = "windows", target_os = "linux")))]
fn remediate_service_disable(policy: &FullPolicy) -> Result<RemediateResult, String> {
    Ok(RemediateResult {
        policy_id: policy.id.clone(),
        success: false,
        message: "Service remediation not supported on this platform".to_string(),
        reboot_required: false,
    })
}

#[cfg(target_os = "linux")]
fn remediate_file_permission(policy: &FullPolicy) -> Result<RemediateResult, String> {
    use std::fs;
    use std::os::unix::fs::PermissionsExt;

    log::info!(
        "[policy:{}] Remediate start: remediate_type=file_permission_set",
        policy.id
    );

    // Ensure root privileges
    if let Err(e) = privilege::ensure_root() {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("{}", e),
            reboot_required: false,
        });
    }

    let target_path = policy
        .target_path
        .as_ref()
        .ok_or_else(|| format!("No target_path for policy {}", policy.id))?;

    let set_value = policy
        .set_value
        .as_ref()
        .ok_or_else(|| format!("No set_value for policy {}", policy.id))?;

    let mode = if let Some(mode_str) = set_value.as_str() {
        u32::from_str_radix(mode_str.trim_start_matches("0o"), 8).unwrap_or(0o644)
    } else if let Some(mode_int) = set_value.as_i64() {
        mode_int as u32
    } else {
        0o644
    };

    match fs::set_permissions(target_path, fs::Permissions::from_mode(mode)) {
        Ok(_) => {
            log::info!(
                "[policy:{}] Remediate success: set file {} permissions to {:o}",
                policy.id,
                target_path,
                mode
            );
            Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: true,
                message: format!("File {} permissions set to {:o}", target_path, mode),
                reboot_required: policy.post_reboot_required,
            })
        }
        Err(e) => {
            log::error!("[policy:{}] Remediate failure: {}", policy.id, e);
            Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: false,
                message: format!(
                    "Failed to set permissions on {}: {}. May require root privileges.",
                    target_path, e
                ),
                reboot_required: false,
            })
        }
    }
}

#[cfg(not(target_os = "linux"))]
fn remediate_file_permission(policy: &FullPolicy) -> Result<RemediateResult, String> {
    Ok(RemediateResult {
        policy_id: policy.id.clone(),
        success: false,
        message: "File permission remediation only supported on Linux".to_string(),
        reboot_required: false,
    })
}

#[cfg(target_os = "linux")]
fn remediate_sysctl(policy: &FullPolicy) -> Result<RemediateResult, String> {
    use std::process::Command;

    log::info!(
        "[policy:{}] Remediate start: remediate_type=sysctl_set",
        policy.id
    );

    // Ensure root privileges
    if let Err(e) = privilege::ensure_root() {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("{}", e),
            reboot_required: false,
        });
    }

    let policy_name = policy
        .policy_name
        .as_ref()
        .ok_or_else(|| format!("No policy_name for policy {}", policy.id))?;

    let set_value = policy
        .set_value
        .as_ref()
        .ok_or_else(|| format!("No set_value for policy {}", policy.id))?;

    let value_str = set_value
        .as_str()
        .or_else(|| set_value.as_i64().map(|v| v.to_string()).as_deref())
        .unwrap_or("");

    let output = Command::new("sysctl")
        .args(&["-w", &format!("{}={}", policy_name, value_str)])
        .output();

    match output {
        Ok(out) if out.status.success() => {
            log::info!(
                "[policy:{}] Remediate success: set sysctl {} to {}",
                policy.id,
                policy_name,
                value_str
            );
            Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: true,
                message: format!("sysctl {} set to {}", policy_name, value_str),
                reboot_required: policy.post_reboot_required,
            })
        }
        _ => {
            log::error!(
                "[policy:{}] Remediate failure: failed to set sysctl {}",
                policy.id,
                policy_name
            );
            Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: false,
                message: format!(
                    "Failed to set sysctl {}. May require root privileges.",
                    policy_name
                ),
                reboot_required: false,
            })
        }
    }
}

#[cfg(not(target_os = "linux"))]
fn remediate_sysctl(policy: &FullPolicy) -> Result<RemediateResult, String> {
    Ok(RemediateResult {
        policy_id: policy.id.clone(),
        success: false,
        message: "sysctl remediation only supported on Linux".to_string(),
        reboot_required: false,
    })
}

#[cfg(target_os = "linux")]
fn remediate_ssh_config(policy: &FullPolicy) -> Result<RemediateResult, String> {
    use std::fs;
    use std::io::Write;

    log::info!(
        "[policy:{}] Remediate start: remediate_type=ssh_config_set",
        policy.id
    );

    // Ensure root privileges
    if let Err(e) = privilege::ensure_root() {
        return Ok(RemediateResult {
            policy_id: policy.id.clone(),
            success: false,
            message: format!("{}", e),
            reboot_required: false,
        });
    }

    let target_path = policy
        .target_path
        .as_ref()
        .unwrap_or(&"/etc/ssh/sshd_config".to_string());
    let policy_name = policy
        .policy_name
        .as_ref()
        .ok_or_else(|| format!("No policy_name for policy {}", policy.id))?;
    let set_value = policy
        .set_value
        .as_ref()
        .ok_or_else(|| format!("No set_value for policy {}", policy.id))?;

    let value_str = set_value.as_str().unwrap_or("");

    match fs::read_to_string(target_path) {
        Ok(mut content) => {
            // Comment out existing lines with this setting
            content = content
                .lines()
                .map(|line| {
                    let trimmed = line.trim();
                    if !trimmed.starts_with('#') && trimmed.starts_with(policy_name) {
                        format!("# {}", line)
                    } else {
                        line.to_string()
                    }
                })
                .collect::<Vec<_>>()
                .join("\n");

            // Add new setting
            content.push_str(&format!("\n{} {}\n", policy_name, value_str));

            // Write back atomically
            match atomic::atomic_write(target_path, &content) {
                Ok(_) => {
                    log::info!(
                        "[policy:{}] Remediate success: set SSH config {} to {}",
                        policy.id,
                        policy_name,
                        value_str
                    );
                    Ok(RemediateResult {
                        policy_id: policy.id.clone(),
                        success: true,
                        message: format!("SSH config {} set to {}", policy_name, value_str),
                        reboot_required: policy.post_reboot_required,
                    })
                }
                Err(e) => {
                    log::error!(
                        "[policy:{}] Remediate failure: atomic_write failed: {}",
                        policy.id,
                        e
                    );
                    Ok(RemediateResult {
                        policy_id: policy.id.clone(),
                        success: false,
                        message: format!(
                            "Failed to write SSH config: {}. May require root privileges.",
                            e
                        ),
                        reboot_required: false,
                    })
                }
            }
        }
        Err(e) => {
            log::error!(
                "[policy:{}] Remediate failure: read SSH config failed: {}",
                policy.id,
                e
            );
            Ok(RemediateResult {
                policy_id: policy.id.clone(),
                success: false,
                message: format!("Failed to read SSH config: {}", e),
                reboot_required: false,
            })
        }
    }
}

#[cfg(not(target_os = "linux"))]
fn remediate_ssh_config(policy: &FullPolicy) -> Result<RemediateResult, String> {
    Ok(RemediateResult {
        policy_id: policy.id.clone(),
        success: false,
        message: "SSH config remediation only supported on Linux".to_string(),
        reboot_required: false,
    })
}

// ========== ROLLBACK COMMAND ==========

/// Result structure for perform_rollback command (session-level rollback)
#[derive(serde::Serialize)]
pub struct SessionRollbackResult {
    pub restored: usize,
    pub failed: usize,
    pub message: String,
}

/// Performs rollback of the last remediation session using the core rollback engine
///
/// # Returns
/// Structured result with restored count, failed count, and message, or error string
#[tauri::command]
fn perform_rollback() -> Result<SessionRollbackResult, String> {
    println!("[DEBUG][tauri] Invoking rollback_last_session");
    
    // Define centralized database path
    let db_path = std::path::PathBuf::from(r"C:\ProgramData\NoGap\snapshots.db");
    
    println!("[DEBUG][tauri] DB path: {}", db_path.display());
    log::info!("🔄 Starting rollback from database: {:?}", db_path);
    
    // Call the core rollback engine
    match nogap_core::engine::rollback_last_session(&db_path) {
        Ok(outcome) => {
            println!("[DEBUG][tauri] Rollback result: restored={} failed={}", outcome.restored, outcome.failed);
            log::info!("✅ Rollback completed: {} restored, {} failed", outcome.restored, outcome.failed);
            
            Ok(SessionRollbackResult {
                restored: outcome.restored,
                failed: outcome.failed,
                message: format!("Restored {} items, {} failed", outcome.restored, outcome.failed),
            })
        }
        Err(e) => {
            log::error!("❌ Rollback failed: {}", e);
            println!("[DEBUG][tauri] Rollback error: {}", e);
            Err(format!("Rollback failed: {}", e))
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // Initialize logger (only once)
    let _ = env_logger::try_init();

    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .manage(rollback_state::RollbackStateManager::new())  // Global state for rollback operations
        .manage(remediation_session::RemediationSessionManager::new())  // Global state for remediation sessions
        .invoke_handler(tauri::generate_handler![
            cmd_check_elevation,
            cmd_require_elevation,
            load_policies_command,
            reload_policies,
            audit_policy,
            audit_all_policies,
            remediate_policy,
            remediate_all_policies,
            rollback_policy,
            rollback_all,
            perform_rollback,
            get_system_info,
            get_current_os,
            get_policy_source,
            reporting::generate_html_report,
            reporting::export_pdf,
            reporting_csv::generate_csv_report,
            commands_ostree::cmd_scan_usb_repos,
            commands_ostree::cmd_preview_repo,
            commands_ostree::cmd_import_repo,
            commands_ostree::cmd_export_commit,
            commands_ostree::cmd_list_all_drives,
            rollback_commands::get_snapshot_db_status,
            rollback_commands::start_rollback,
            rollback_commands::cancel_rollback,
            rollback_commands::get_ticket_status,
            rollback_commands::get_ticket_events,
            // Stage 7 API endpoints
            rollback_api::api_start_rollback,
            rollback_api::api_get_ticket_status,
            rollback_api::api_get_ticket_events,
            rollback_api::api_cancel_rollback,
            // Stage 8 Remediation Session APIs
            remediation_api::api_get_last_remediation_session,
            remediation_api::api_get_remediation_sessions,
            remediation_api::api_get_remediation_session
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

// ========== TESTS ==========

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_usb_loader_with_fewer_policies() {
        // This test simulates USB present with fewer policies
        // and verifies that loader returns USB counts and logs warning
        
        // Create mock Tauri app handle (in real test, would use tauri::test::mock_app)
        // For now, just test the PolicyCounts logic
        
        let mock_usb_policies = vec![
            FullPolicy {
                id: "TEST.1".to_string(),
                title: "Test Policy 1".to_string(),
                description: "Windows test".to_string(),
                platform: "windows".to_string(),
                severity: "high".to_string(),
                reversible: true,
                check_type: "manual".to_string(),
                expected_state: serde_yaml::Value::String("enabled".to_string()),
                remediate_type: "manual".to_string(),
                post_reboot_required: false,
                reference: "Test".to_string(),
                policy_name: None,
                target_path: None,
                value_name: None,
                set_value: None,
                set_type: None,
                service_name: None,
                remediate_params: None,
            },
            FullPolicy {
                id: "TEST.2".to_string(),
                title: "Test Policy 2".to_string(),
                description: "Linux test".to_string(),
                platform: "linux".to_string(),
                severity: "medium".to_string(),
                reversible: true,
                check_type: "manual".to_string(),
                expected_state: serde_yaml::Value::String("disabled".to_string()),
                remediate_type: "manual".to_string(),
                post_reboot_required: false,
                reference: "Test".to_string(),
                policy_name: None,
                target_path: None,
                value_name: None,
                set_value: None,
                set_type: None,
                service_name: None,
                remediate_params: None,
            },
        ];
        
        let counts = PolicyCounts::from_policies(&mock_usb_policies);
        
        assert_eq!(counts.total, 2, "Should have 2 policies");
        assert_eq!(counts.windows, 1, "Should have 1 Windows policy");
        assert_eq!(counts.linux, 1, "Should have 1 Linux policy");
        
        // Verify warning logic
        assert!(counts.total < EXPECTED_INTERNAL_TOTAL, "USB should have fewer than internal");
        
        let missing_windows = EXPECTED_INTERNAL_WINDOWS.saturating_sub(counts.windows);
        let missing_linux = EXPECTED_INTERNAL_LINUX.saturating_sub(counts.linux);
        
        assert_eq!(missing_windows, 170, "Should be missing 170 Windows policies");
        assert_eq!(missing_linux, 259, "Should be missing 259 Linux policies");
        
        println!("✓ Test: USB loader warning logic works correctly");
        println!("  USB: {} policies (W:{}, L:{})", counts.total, counts.windows, counts.linux);
        println!("  Missing: W:{}, L:{}", missing_windows, missing_linux);
    }

    #[test]
    fn test_policy_counts_calculation() {
        let policies = vec![
            FullPolicy {
                id: "W1".to_string(),
                title: "Win".to_string(),
                description: "".to_string(),
                platform: "windows".to_string(),
                severity: "high".to_string(),
                reversible: true,
                check_type: "manual".to_string(),
                expected_state: serde_yaml::Value::Null,
                remediate_type: "manual".to_string(),
                post_reboot_required: false,
                reference: "".to_string(),
                policy_name: None,
                target_path: None,
                value_name: None,
                set_value: None,
                set_type: None,
                service_name: None,
                remediate_params: None,
            },
            FullPolicy {
                id: "L1".to_string(),
                title: "Lin".to_string(),
                description: "".to_string(),
                platform: "linux".to_string(),
                severity: "medium".to_string(),
                reversible: true,
                check_type: "manual".to_string(),
                expected_state: serde_yaml::Value::Null,
                remediate_type: "manual".to_string(),
                post_reboot_required: false,
                reference: "".to_string(),
                policy_name: None,
                target_path: None,
                value_name: None,
                set_value: None,
                set_type: None,
                service_name: None,
                remediate_params: None,
            },
        ];
        
        let counts = PolicyCounts::from_policies(&policies);
        assert_eq!(counts.total, 2);
        assert_eq!(counts.windows, 1);
        assert_eq!(counts.linux, 1);
    }
}
