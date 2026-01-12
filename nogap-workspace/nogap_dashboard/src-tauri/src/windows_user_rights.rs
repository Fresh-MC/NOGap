// NoGap Dashboard - Windows User Rights Assignment Module
// Handles audit, remediation, and rollback for Local Security Policy User Rights
//
// User Rights are managed via secedit /export and /configure /areas USER_RIGHTS
// NOT via registry edits (those are ineffective for user rights)

#[cfg(target_os = "windows")]
use anyhow::{anyhow, Result};
#[cfg(target_os = "windows")]
use std::collections::HashSet;
#[cfg(target_os = "windows")]
use std::process::Command;
#[cfg(target_os = "windows")]
use tempfile::NamedTempFile;

// ============================================================================
// SECURITY BACKGROUND: Windows User Rights Assignment
// ============================================================================
//
// User Rights Assignments control which users/groups can perform specific
// system-level operations. Unlike NTFS permissions, these are OS-wide privileges
// that affect security posture significantly.
//
// Common security-relevant user rights:
// - SeDenyNetworkLogonRight: Deny access to this computer from the network
// - SeDenyRemoteInteractiveLogonRight: Deny log on through Remote Desktop
// - SeDenyBatchLogonRight: Deny log on as a batch job
// - SeDenyServiceLogonRight: Deny log on as a service
// - SeNetworkLogonRight: Access this computer from the network
// - SeRemoteInteractiveLogonRight: Allow log on through Remote Desktop
// - SeBackupPrivilege: Back up files and directories
// - SeRestorePrivilege: Restore files and directories
// - SeDebugPrivilege: Debug programs
// - SeTakeOwnershipPrivilege: Take ownership of files or other objects
// - SeLoadDriverPrivilege: Load and unload device drivers
// - SeRemoteShutdownPrivilege: Force shutdown from a remote system
//
// IMPORTANT: User Rights are stored in the [Privilege Rights] section of secedit
// exports, with SIDs (not account names) as values.
// ============================================================================

/// User Rights snapshot for rollback support
#[derive(Debug, Clone)]
pub struct UserRightsSnapshot {
    pub policy_id: String,
    pub privilege_name: String,
    /// Previous SID list (comma-separated) or None if privilege was not assigned
    pub previous_sids: Option<String>,
    pub timestamp: i64,
}

/// Result of user rights audit
#[derive(Debug, Clone)]
pub struct UserRightsAuditResult {
    /// Whether the current state matches expected state
    pub compliant: bool,
    /// Current SID assignments (may be empty)
    pub current_sids: Vec<String>,
    /// Expected SID assignments
    pub expected_sids: Vec<String>,
    /// Human-readable message
    pub message: String,
    /// Whether this machine is domain-joined
    pub is_domain_joined: bool,
    /// Warning if domain-managed
    pub domain_warning: Option<String>,
}

/// Check if machine is domain-joined
#[cfg(target_os = "windows")]
pub fn is_domain_joined() -> bool {
    // Use WMI or registry to detect domain membership
    // Registry key: HKLM\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Domain
    use winreg::enums::*;
    use winreg::RegKey;

    let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
    if let Ok(key) = hklm.open_subkey("SYSTEM\\CurrentControlSet\\Services\\Tcpip\\Parameters") {
        if let Ok(domain) = key.get_value::<String, _>("Domain") {
            return !domain.is_empty();
        }
    }

    // Alternative check via ComputerNameDnsDomain
    if let Ok(key) = hklm.open_subkey("SYSTEM\\CurrentControlSet\\Control\\ComputerName\\ActiveComputerName") {
        if let Ok(_) = key.get_value::<String, _>("ComputerName") {
            // Check if there's a domain suffix
            if let Ok(domain_key) = hklm.open_subkey("SYSTEM\\CurrentControlSet\\Services\\Tcpip\\Parameters") {
                if let Ok(domain) = domain_key.get_value::<String, _>("NV Domain") {
                    return !domain.is_empty();
                }
            }
        }
    }

    false
}

/// Export current User Rights using secedit
#[cfg(target_os = "windows")]
pub fn export_user_rights() -> Result<String> {
    log::info!("[USER_RIGHTS] Exporting current user rights configuration");

    let temp_file = NamedTempFile::new()
        .map_err(|e| anyhow!("Failed to create temp file: {}", e))?;
    let export_path = temp_file.path().with_extension("inf");

    let output = Command::new("secedit")
        .args(&[
            "/export",
            "/cfg",
            export_path.to_str().unwrap(),
            "/areas",
            "USER_RIGHTS",
            "/quiet",
        ])
        .output()
        .map_err(|e| anyhow!("Failed to execute secedit: {}", e))?;

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(anyhow!("secedit export failed: {}", stderr));
    }

    // Read and decode the INF file
    let raw_bytes = std::fs::read(&export_path)
        .map_err(|e| anyhow!("Failed to read export file: {}", e))?;

    let content = if raw_bytes.len() >= 2 && raw_bytes[0] == 0xFF && raw_bytes[1] == 0xFE {
        let (decoded, _, had_errors) = encoding_rs::UTF_16LE.decode(&raw_bytes[2..]);
        if had_errors {
            return Err(anyhow!("UTF-16 decode error"));
        }
        decoded.into_owned()
    } else {
        String::from_utf8_lossy(&raw_bytes).to_string()
    };

    Ok(content.replace("\r\n", "\n"))
}

/// Parse a specific privilege from secedit export
/// Returns the SID list for the privilege, or None if not assigned
#[cfg(target_os = "windows")]
pub fn parse_privilege_sids(cfg_content: &str, privilege_name: &str) -> Option<String> {
    let normalized = cfg_content.replace("\r\n", "\n");
    let priv_lower = privilege_name.to_lowercase();
    let mut in_privilege_rights = false;

    for line in normalized.lines() {
        let trimmed = line.trim();

        if trimmed.eq_ignore_ascii_case("[Privilege Rights]") {
            in_privilege_rights = true;
            continue;
        }

        if trimmed.starts_with('[') && in_privilege_rights {
            // Left the [Privilege Rights] section
            break;
        }

        if in_privilege_rights {
            if let Some(eq_pos) = trimmed.find('=') {
                let key = trimmed[..eq_pos].trim().to_lowercase();
                if key == priv_lower {
                    let value = trimmed[eq_pos + 1..].trim().to_string();
                    log::info!(
                        "[USER_RIGHTS] Found privilege {}: {}",
                        privilege_name,
                        value
                    );
                    return Some(value);
                }
            }
        }
    }

    log::info!(
        "[USER_RIGHTS] Privilege {} not found in export (empty assignment)",
        privilege_name
    );
    None
}

/// Convert account name to SID using PowerShell
#[cfg(target_os = "windows")]
pub fn account_to_sid(account: &str) -> Result<String> {
    // Handle well-known SIDs directly
    let well_known = match account.to_uppercase().as_str() {
        "ADMINISTRATORS" | "BUILTIN\\ADMINISTRATORS" => Some("*S-1-5-32-544"),
        "USERS" | "BUILTIN\\USERS" => Some("*S-1-5-32-545"),
        "GUESTS" | "BUILTIN\\GUESTS" => Some("*S-1-5-32-546"),
        "REMOTE DESKTOP USERS" | "BUILTIN\\REMOTE DESKTOP USERS" => Some("*S-1-5-32-555"),
        "LOCAL SERVICE" | "NT AUTHORITY\\LOCAL SERVICE" => Some("*S-1-5-19"),
        "NETWORK SERVICE" | "NT AUTHORITY\\NETWORK SERVICE" => Some("*S-1-5-20"),
        "SYSTEM" | "NT AUTHORITY\\SYSTEM" => Some("*S-1-5-18"),
        "AUTHENTICATED USERS" | "NT AUTHORITY\\AUTHENTICATED USERS" => Some("*S-1-5-11"),
        "EVERYONE" => Some("*S-1-1-0"),
        "ANONYMOUS LOGON" | "NT AUTHORITY\\ANONYMOUS LOGON" => Some("*S-1-5-7"),
        _ => None,
    };

    if let Some(sid) = well_known {
        return Ok(sid.to_string());
    }

    // If already a SID (starts with S-1- or *S-1-), return as-is with asterisk prefix
    if account.starts_with("S-1-") {
        return Ok(format!("*{}", account));
    }
    if account.starts_with("*S-1-") {
        return Ok(account.to_string());
    }

    // Use PowerShell to resolve the account to SID
    let ps_cmd = format!(
        r#"
        try {{
            $account = '{}'
            if ($account -like '*\*') {{
                $parts = $account -split '\\'
                $domain = $parts[0]
                $user = $parts[1]
                $obj = New-Object System.Security.Principal.NTAccount($domain, $user)
            }} else {{
                $obj = New-Object System.Security.Principal.NTAccount($account)
            }}
            $sid = $obj.Translate([System.Security.Principal.SecurityIdentifier])
            Write-Output "*$($sid.Value)"
        }} catch {{
            Write-Error "Failed to resolve account: $_"
            exit 1
        }}
        "#,
        account.replace("'", "''")
    );

    let output = Command::new("powershell")
        .args(&["-NoProfile", "-NonInteractive", "-Command", &ps_cmd])
        .output()
        .map_err(|e| anyhow!("Failed to execute PowerShell: {}", e))?;

    if output.status.success() {
        let sid = String::from_utf8_lossy(&output.stdout).trim().to_string();
        if !sid.is_empty() && sid.contains("S-1-") {
            log::info!("[USER_RIGHTS] Resolved {} -> {}", account, sid);
            return Ok(sid);
        }
    }

    let stderr = String::from_utf8_lossy(&output.stderr);
    Err(anyhow!(
        "Failed to resolve account '{}' to SID: {}",
        account,
        stderr
    ))
}

/// Convert SID to account name for display
#[cfg(target_os = "windows")]
pub fn sid_to_account(sid: &str) -> Result<String> {
    // Strip asterisk prefix if present
    let clean_sid = sid.trim_start_matches('*');

    // Well-known SIDs
    match clean_sid {
        "S-1-5-32-544" => return Ok("BUILTIN\\Administrators".to_string()),
        "S-1-5-32-545" => return Ok("BUILTIN\\Users".to_string()),
        "S-1-5-32-546" => return Ok("BUILTIN\\Guests".to_string()),
        "S-1-5-32-555" => return Ok("BUILTIN\\Remote Desktop Users".to_string()),
        "S-1-5-19" => return Ok("NT AUTHORITY\\LOCAL SERVICE".to_string()),
        "S-1-5-20" => return Ok("NT AUTHORITY\\NETWORK SERVICE".to_string()),
        "S-1-5-18" => return Ok("NT AUTHORITY\\SYSTEM".to_string()),
        "S-1-5-11" => return Ok("NT AUTHORITY\\Authenticated Users".to_string()),
        "S-1-1-0" => return Ok("Everyone".to_string()),
        "S-1-5-7" => return Ok("NT AUTHORITY\\ANONYMOUS LOGON".to_string()),
        _ => {}
    }

    // Use PowerShell to resolve
    let ps_cmd = format!(
        r#"
        try {{
            $sid = New-Object System.Security.Principal.SecurityIdentifier('{}')
            $account = $sid.Translate([System.Security.Principal.NTAccount])
            Write-Output $account.Value
        }} catch {{
            Write-Output '{}'
        }}
        "#,
        clean_sid, clean_sid
    );

    let output = Command::new("powershell")
        .args(&["-NoProfile", "-NonInteractive", "-Command", &ps_cmd])
        .output()
        .map_err(|e| anyhow!("PowerShell execution failed: {}", e))?;

    let name = String::from_utf8_lossy(&output.stdout).trim().to_string();
    Ok(if name.is_empty() { clean_sid.to_string() } else { name })
}

/// Parse SID list from secedit format (comma-separated, with asterisk prefixes)
pub fn parse_sid_list(sids_str: &str) -> Vec<String> {
    if sids_str.trim().is_empty() {
        return Vec::new();
    }

    sids_str
        .split(',')
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .collect()
}

/// Format SID list for secedit INF (comma-separated with asterisk prefixes)
pub fn format_sid_list(sids: &[String]) -> String {
    sids.iter()
        .map(|s| {
            if s.starts_with("*S-1-") || s.starts_with("S-1-") {
                if s.starts_with('*') {
                    s.clone()
                } else {
                    format!("*{}", s)
                }
            } else {
                s.clone()
            }
        })
        .collect::<Vec<_>>()
        .join(",")
}

/// Audit a user rights assignment
#[cfg(target_os = "windows")]
pub fn audit_user_rights(
    privilege_name: &str,
    expected_principals: &[String],
    mode: UserRightsMode,
) -> Result<UserRightsAuditResult> {
    log::info!(
        "[USER_RIGHTS] Auditing privilege: {} with mode {:?}",
        privilege_name,
        mode
    );

    // Check domain membership
    let is_domain = is_domain_joined();
    let domain_warning = if is_domain {
        Some("WARNING: This machine is domain-joined. User rights may be controlled by Group Policy. Local changes may be overwritten.".to_string())
    } else {
        None
    };

    // Export current user rights
    let cfg = export_user_rights()?;
    let current_sids_str = parse_privilege_sids(&cfg, privilege_name);
    let current_sids = current_sids_str
        .as_ref()
        .map(|s| parse_sid_list(s))
        .unwrap_or_default();

    // Convert expected principals to SIDs
    let mut expected_sids: Vec<String> = Vec::new();
    for principal in expected_principals {
        match account_to_sid(principal) {
            Ok(sid) => expected_sids.push(sid),
            Err(e) => {
                log::warn!("[USER_RIGHTS] Could not resolve principal {}: {}", principal, e);
                // Keep the original for comparison
                expected_sids.push(principal.clone());
            }
        }
    }

    // Normalize SIDs for comparison (strip asterisks, uppercase)
    let normalize_sid = |s: &str| s.trim_start_matches('*').to_uppercase();
    
    let current_set: HashSet<String> = current_sids.iter().map(|s| normalize_sid(s)).collect();
    let expected_set: HashSet<String> = expected_sids.iter().map(|s| normalize_sid(s)).collect();

    let compliant = match mode {
        UserRightsMode::Exact => {
            // Must match exactly
            current_set == expected_set
        }
        UserRightsMode::MustInclude => {
            // Current must contain all expected
            expected_set.is_subset(&current_set)
        }
        UserRightsMode::MustExclude => {
            // Current must not contain any expected
            current_set.is_disjoint(&expected_set)
        }
        UserRightsMode::OnlyAllow => {
            // Current must be a subset of expected (no extra principals)
            current_set.is_subset(&expected_set)
        }
    };

    // Build message
    let message = if compliant {
        format!(
            "User right '{}' is correctly configured",
            privilege_name
        )
    } else {
        let current_display: Vec<String> = current_sids
            .iter()
            .map(|s| sid_to_account(s).unwrap_or_else(|_| s.clone()))
            .collect();
        let expected_display: Vec<String> = expected_principals.to_vec();

        format!(
            "User right '{}' is NOT correctly configured. Current: [{}], Expected ({:?}): [{}]",
            privilege_name,
            current_display.join(", "),
            mode,
            expected_display.join(", ")
        )
    };

    Ok(UserRightsAuditResult {
        compliant,
        current_sids,
        expected_sids,
        message,
        is_domain_joined: is_domain,
        domain_warning,
    })
}

/// User rights comparison mode
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UserRightsMode {
    /// Current assignment must exactly match expected
    Exact,
    /// Current assignment must include all expected (may have more)
    MustInclude,
    /// Current assignment must NOT include any of the specified principals
    MustExclude,
    /// Current assignment can only contain the specified principals (no extras)
    OnlyAllow,
}

impl UserRightsMode {
    pub fn from_str(s: &str) -> Self {
        match s.to_lowercase().as_str() {
            "exact" | "equals" | "eq" => UserRightsMode::Exact,
            "must_include" | "include" | "contains" => UserRightsMode::MustInclude,
            "must_exclude" | "exclude" | "deny" => UserRightsMode::MustExclude,
            "only_allow" | "only" | "restrict" => UserRightsMode::OnlyAllow,
            _ => UserRightsMode::Exact, // Default to exact
        }
    }
}

/// Generate INF template for user rights remediation
#[cfg(target_os = "windows")]
pub fn generate_user_rights_inf(privilege_name: &str, sids: &[String]) -> String {
    let sid_list = format_sid_list(sids);
    
    format!(
        r#"[Unicode]
Unicode=yes

[Version]
signature="$CHICAGO$"
Revision=1

[Privilege Rights]
{} = {}
"#,
        privilege_name, sid_list
    )
}

/// Apply user rights configuration using secedit /configure /areas USER_RIGHTS
#[cfg(target_os = "windows")]
pub fn apply_user_rights(privilege_name: &str, sids: &[String]) -> Result<()> {
    log::info!(
        "[USER_RIGHTS] Applying privilege {}: {:?}",
        privilege_name,
        sids
    );

    let inf_content = generate_user_rights_inf(privilege_name, sids);

    // Create temp files
    let inf_temp = NamedTempFile::new()
        .map_err(|e| anyhow!("Failed to create temp INF: {}", e))?;
    let inf_path = inf_temp.path().with_extension("inf");

    let db_temp = NamedTempFile::new()
        .map_err(|e| anyhow!("Failed to create temp SDB: {}", e))?;
    let db_path = db_temp.path().with_extension("sdb");

    // Write INF file (UTF-16LE for secedit compatibility)
    let utf16_bytes: Vec<u8> = std::iter::once(0xFFFEu16) // BOM
        .chain(inf_content.encode_utf16())
        .flat_map(|c| c.to_le_bytes())
        .collect();
    std::fs::write(&inf_path, utf16_bytes)
        .map_err(|e| anyhow!("Failed to write INF file: {}", e))?;

    // Apply using secedit /configure /areas USER_RIGHTS
    let output = Command::new("secedit")
        .args(&[
            "/configure",
            "/db",
            db_path.to_str().unwrap(),
            "/cfg",
            inf_path.to_str().unwrap(),
            "/areas",
            "USER_RIGHTS",
            "/quiet",
        ])
        .output()
        .map_err(|e| anyhow!("Failed to execute secedit: {}", e))?;

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        let stdout = String::from_utf8_lossy(&output.stdout);
        return Err(anyhow!(
            "secedit configure failed. stderr: {}, stdout: {}",
            stderr,
            stdout
        ));
    }

    log::info!("[USER_RIGHTS] Successfully applied user rights configuration");
    Ok(())
}

/// Remediate user rights based on mode and expected principals
#[cfg(target_os = "windows")]
pub fn remediate_user_rights(
    privilege_name: &str,
    expected_principals: &[String],
    mode: UserRightsMode,
) -> Result<(Vec<String>, Vec<String>)> {
    // Get current state for snapshot
    let cfg = export_user_rights()?;
    let current_sids_str = parse_privilege_sids(&cfg, privilege_name);
    let current_sids = current_sids_str
        .as_ref()
        .map(|s| parse_sid_list(s))
        .unwrap_or_default();

    // Convert expected principals to SIDs
    let mut expected_sids: Vec<String> = Vec::new();
    for principal in expected_principals {
        let sid = account_to_sid(principal)?;
        expected_sids.push(sid);
    }

    // Calculate new SID list based on mode
    let new_sids: Vec<String> = match mode {
        UserRightsMode::Exact | UserRightsMode::OnlyAllow => {
            // Set to exactly the expected SIDs
            expected_sids.clone()
        }
        UserRightsMode::MustInclude => {
            // Add expected SIDs to current (union)
            let mut combined: HashSet<String> = current_sids
                .iter()
                .map(|s| s.trim_start_matches('*').to_string())
                .collect();
            for sid in &expected_sids {
                combined.insert(sid.trim_start_matches('*').to_string());
            }
            combined.into_iter().map(|s| format!("*{}", s)).collect()
        }
        UserRightsMode::MustExclude => {
            // Remove expected SIDs from current
            let exclude_set: HashSet<String> = expected_sids
                .iter()
                .map(|s| s.trim_start_matches('*').to_uppercase())
                .collect();
            current_sids
                .iter()
                .filter(|s| !exclude_set.contains(&s.trim_start_matches('*').to_uppercase()))
                .cloned()
                .collect()
        }
    };

    // Apply the new configuration
    apply_user_rights(privilege_name, &new_sids)?;

    Ok((current_sids, new_sids))
}

/// Rollback user rights to previous state
#[cfg(target_os = "windows")]
pub fn rollback_user_rights(privilege_name: &str, previous_sids: Option<&str>) -> Result<()> {
    log::info!(
        "[USER_RIGHTS] Rolling back privilege {} to: {:?}",
        privilege_name,
        previous_sids
    );

    let sids: Vec<String> = previous_sids
        .map(|s| parse_sid_list(s))
        .unwrap_or_default();

    apply_user_rights(privilege_name, &sids)
}

// ============================================================================
// Non-Windows stubs
// ============================================================================

#[cfg(not(target_os = "windows"))]
pub fn is_domain_joined() -> bool {
    false
}

#[cfg(not(target_os = "windows"))]
pub fn export_user_rights() -> Result<String, String> {
    Err("User rights operations only supported on Windows".to_string())
}

#[cfg(not(target_os = "windows"))]
pub fn audit_user_rights(
    _privilege_name: &str,
    _expected_principals: &[String],
    _mode: UserRightsMode,
) -> Result<UserRightsAuditResult, String> {
    Err("User rights operations only supported on Windows".to_string())
}

#[cfg(not(target_os = "windows"))]
pub fn remediate_user_rights(
    _privilege_name: &str,
    _expected_principals: &[String],
    _mode: UserRightsMode,
) -> Result<(Vec<String>, Vec<String>), String> {
    Err("User rights operations only supported on Windows".to_string())
}

#[cfg(not(target_os = "windows"))]
pub fn rollback_user_rights(_privilege_name: &str, _previous_sids: Option<&str>) -> Result<(), String> {
    Err("User rights operations only supported on Windows".to_string())
}

// ============================================================================
// Tests
// ============================================================================

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_parse_sid_list() {
        let sids = "*S-1-5-32-544,*S-1-5-32-546";
        let parsed = parse_sid_list(sids);
        assert_eq!(parsed.len(), 2);
        assert!(parsed.contains(&"*S-1-5-32-544".to_string()));
        assert!(parsed.contains(&"*S-1-5-32-546".to_string()));
    }

    #[test]
    fn test_parse_sid_list_empty() {
        let parsed = parse_sid_list("");
        assert!(parsed.is_empty());
    }

    #[test]
    fn test_format_sid_list() {
        let sids = vec!["S-1-5-32-544".to_string(), "*S-1-5-32-546".to_string()];
        let formatted = format_sid_list(&sids);
        assert!(formatted.contains("*S-1-5-32-544"));
        assert!(formatted.contains("*S-1-5-32-546"));
    }

    #[test]
    fn test_user_rights_mode_from_str() {
        assert_eq!(UserRightsMode::from_str("exact"), UserRightsMode::Exact);
        assert_eq!(UserRightsMode::from_str("must_include"), UserRightsMode::MustInclude);
        assert_eq!(UserRightsMode::from_str("must_exclude"), UserRightsMode::MustExclude);
        assert_eq!(UserRightsMode::from_str("only_allow"), UserRightsMode::OnlyAllow);
    }

    #[test]
    fn test_parse_privilege_sids() {
        let cfg = r#"
[Unicode]
Unicode=yes

[Privilege Rights]
SeDenyNetworkLogonRight = *S-1-5-32-546,*S-1-5-7
SeDenyRemoteInteractiveLogonRight = *S-1-5-32-546

[Version]
signature="$CHICAGO$"
"#;
        let sids = parse_privilege_sids(cfg, "SeDenyNetworkLogonRight");
        assert_eq!(sids, Some("*S-1-5-32-546,*S-1-5-7".to_string()));

        let sids2 = parse_privilege_sids(cfg, "SeDenyRemoteInteractiveLogonRight");
        assert_eq!(sids2, Some("*S-1-5-32-546".to_string()));

        let sids3 = parse_privilege_sids(cfg, "NonExistentRight");
        assert_eq!(sids3, None);
    }

    #[test]
    fn test_generate_user_rights_inf() {
        let inf = generate_user_rights_inf(
            "SeDenyRemoteInteractiveLogonRight",
            &["*S-1-5-32-546".to_string()],
        );
        assert!(inf.contains("[Privilege Rights]"));
        assert!(inf.contains("SeDenyRemoteInteractiveLogonRight = *S-1-5-32-546"));
    }
}
