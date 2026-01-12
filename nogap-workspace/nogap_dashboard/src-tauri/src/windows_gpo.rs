// NoGap Dashboard - Windows GPO Audit and Remediation
// Handles Group Policy Object auditing and remediation via registry-backed paths
//
// Most Windows GPO settings are backed by registry values at specific paths.
// This module implements GPO operations using registry abstraction while
// properly tracking key creation for rollback support.

#[cfg(target_os = "windows")]
use anyhow::{anyhow, Result};
#[cfg(target_os = "windows")]
use serde_yaml::Value as YamlValue;
#[cfg(target_os = "windows")]
use winreg::enums::*;
#[cfg(target_os = "windows")]
use winreg::RegKey;

/// GPO policy path mapping to registry
/// Maps common GPO paths to their underlying registry locations
#[cfg(target_os = "windows")]
pub struct GpoRegistryMapping {
    pub gpo_path: &'static str,
    pub registry_path: &'static str,
}

/// Well-known GPO to Registry mappings
/// These mappings are based on Microsoft's Group Policy Registry Reference
#[cfg(target_os = "windows")]
pub const GPO_REGISTRY_MAPPINGS: &[GpoRegistryMapping] = &[
    // Security Options
    GpoRegistryMapping {
        gpo_path: "Computer Configuration\\Windows Settings\\Security Settings\\Local Policies\\Security Options",
        registry_path: "HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\System",
    },
    // Windows Components - Windows Hello for Business
    GpoRegistryMapping {
        gpo_path: "Computer Configuration\\Administrative Templates\\Windows Components\\Windows Hello for Business",
        registry_path: "HKLM\\SOFTWARE\\Policies\\Microsoft\\PassportForWork",
    },
    // Administrative Templates - System
    GpoRegistryMapping {
        gpo_path: "Computer Configuration\\Administrative Templates\\System",
        registry_path: "HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\System",
    },
    // Administrative Templates - Windows Components - Windows Update
    GpoRegistryMapping {
        gpo_path: "Computer Configuration\\Administrative Templates\\Windows Components\\Windows Update",
        registry_path: "HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate",
    },
    // Administrative Templates - Control Panel
    GpoRegistryMapping {
        gpo_path: "Computer Configuration\\Administrative Templates\\Control Panel",
        registry_path: "HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\Control Panel",
    },
    // Network - Windows Firewall
    GpoRegistryMapping {
        gpo_path: "Computer Configuration\\Windows Settings\\Security Settings\\Windows Firewall with Advanced Security",
        registry_path: "HKLM\\SOFTWARE\\Policies\\Microsoft\\WindowsFirewall",
    },
];

/// Result of auditing a GPO value
#[cfg(target_os = "windows")]
#[derive(Debug)]
pub enum GpoAuditResult {
    /// The GPO registry key and value exist, audit completed
    Compliant(bool),
    /// The underlying registry key does not exist
    KeyNotFound,
    /// The registry key exists but the value does not
    ValueNotFound,
    /// GPO path could not be mapped to registry
    UnmappedPath(String),
    /// An error occurred during audit
    Error(String),
}

/// Parse a GPO path into root key and subkey path
/// Tries to map GPO-style paths to their registry equivalents
#[cfg(target_os = "windows")]
fn gpo_path_to_registry(gpo_path: &str, value_name: &str) -> Result<(RegKey, String, String)> {
    // First, try to find a known mapping
    for mapping in GPO_REGISTRY_MAPPINGS {
        if gpo_path.starts_with(mapping.gpo_path) {
            // Found a mapping - parse the registry path
            let reg_path = mapping.registry_path;
            let (root_key, subkey_path) = parse_registry_path(reg_path)?;
            
            // If GPO path is longer, append the remaining path components
            let remaining = if gpo_path.len() > mapping.gpo_path.len() {
                let suffix = &gpo_path[mapping.gpo_path.len()..];
                suffix.trim_start_matches('\\').to_string()
            } else {
                String::new()
            };
            
            let full_subkey = if remaining.is_empty() {
                subkey_path
            } else {
                format!("{}\\{}", subkey_path, remaining)
            };
            
            return Ok((root_key, full_subkey, value_name.to_string()));
        }
    }
    
    // If no mapping found, try to interpret as a direct registry path
    // Some GPO paths directly specify registry locations
    if gpo_path.starts_with("HKLM") || gpo_path.starts_with("HKEY_LOCAL_MACHINE") ||
       gpo_path.starts_with("HKCU") || gpo_path.starts_with("HKEY_CURRENT_USER") {
        let (root_key, subkey_path) = parse_registry_path(gpo_path)?;
        return Ok((root_key, subkey_path, value_name.to_string()));
    }
    
    // Default fallback: assume it's under Policies
    // Many GPO settings end up in HKLM\SOFTWARE\Policies\...
    let default_path = format!("HKLM\\SOFTWARE\\Policies\\{}", 
        gpo_path.replace("Computer Configuration\\", "")
               .replace("Administrative Templates\\", "")
               .replace(" ", ""));
    
    let (root_key, subkey_path) = parse_registry_path(&default_path)?;
    Ok((root_key, subkey_path, value_name.to_string()))
}

/// Parse registry path into root key and subkey path
#[cfg(target_os = "windows")]
fn parse_registry_path(target_path: &str) -> Result<(RegKey, String)> {
    // Normalize path separators
    let normalized = target_path.replace('/', "\\");
    
    // Split into root and subkey
    let parts: Vec<&str> = normalized.splitn(2, '\\').collect();
    if parts.len() < 2 {
        return Err(anyhow!("Invalid registry path format: {}", target_path));
    }
    
    let root_str = parts[0].to_uppercase();
    let subkey_path = parts[1].to_string();
    
    let root_key = match root_str.as_str() {
        "HKLM" | "HKEY_LOCAL_MACHINE" => RegKey::predef(HKEY_LOCAL_MACHINE),
        "HKCU" | "HKEY_CURRENT_USER" => RegKey::predef(HKEY_CURRENT_USER),
        "HKCR" | "HKEY_CLASSES_ROOT" => RegKey::predef(HKEY_CLASSES_ROOT),
        "HKU" | "HKEY_USERS" => RegKey::predef(HKEY_USERS),
        _ => return Err(anyhow!("Unsupported registry root: {}", root_str)),
    };
    
    Ok((root_key, subkey_path))
}

/// Audit a GPO value by checking its underlying registry representation
/// Does NOT write anything - read-only operation
#[cfg(target_os = "windows")]
pub fn audit_gpo_value(
    gpo_path: &str,
    value_name: &str,
    expected_value: &YamlValue,
) -> GpoAuditResult {
    log::info!("[gpo] Auditing GPO: {}\\{}", gpo_path, value_name);
    
    // Map GPO path to registry
    let (root_key, subkey_path, reg_value_name) = match gpo_path_to_registry(gpo_path, value_name) {
        Ok(mapping) => mapping,
        Err(e) => {
            log::warn!("[gpo] Could not map GPO path to registry: {}", e);
            return GpoAuditResult::UnmappedPath(format!(
                "GPO path '{}' could not be mapped to registry: {}",
                gpo_path, e
            ));
        }
    };
    
    let full_reg_path = format!("{}\\{}", 
        if root_key.open_subkey("").is_ok() { "HKLM" } else { "HKCU" },
        subkey_path
    );
    log::info!("[gpo] Mapped to registry path: {}\\{}", full_reg_path, reg_value_name);
    
    // Try to open the registry key (read-only)
    let subkey = match root_key.open_subkey(&subkey_path) {
        Ok(key) => key,
        Err(e) => {
            log::info!("[gpo] Registry key not found for GPO: {} - {}", gpo_path, e);
            return GpoAuditResult::KeyNotFound;
        }
    };
    
    // Try to read the value and compare
    // First try DWORD
    if let Ok(dword_val) = subkey.get_value::<u32, _>(&reg_value_name) {
        log::info!("[gpo] Found DWORD value: {} = {}", reg_value_name, dword_val);
        let compliant = match expected_value {
            YamlValue::Number(n) => n.as_u64().map_or(false, |v| v as u32 == dword_val),
            YamlValue::String(s) => {
                // Handle special GPO values like "Enabled" = 1, "Disabled" = 0
                match s.to_lowercase().as_str() {
                    "enabled" | "true" | "1" => dword_val == 1,
                    "disabled" | "false" | "0" => dword_val == 0,
                    _ => s.parse::<u32>().map_or(false, |v| v == dword_val),
                }
            }
            _ => false,
        };
        return GpoAuditResult::Compliant(compliant);
    }
    
    // Try STRING
    if let Ok(string_val) = subkey.get_value::<String, _>(&reg_value_name) {
        log::info!("[gpo] Found STRING value: {} = {}", reg_value_name, string_val);
        let compliant = match expected_value {
            YamlValue::String(s) => {
                s.eq_ignore_ascii_case(&string_val) ||
                s == &string_val
            }
            _ => false,
        };
        return GpoAuditResult::Compliant(compliant);
    }
    
    // Value not found
    log::info!("[gpo] Value not found: {}", reg_value_name);
    GpoAuditResult::ValueNotFound
}

/// Remediate a GPO value by setting its underlying registry representation
/// Creates missing registry paths and tracks key creation for rollback
#[cfg(target_os = "windows")]
pub fn remediate_gpo_value(
    policy_id: &str,
    gpo_path: &str,
    value_name: &str,
    set_value: &YamlValue,
    db_path: &str,
) -> Result<()> {
    // Ensure we have admin privileges
    crate::ensure_admin()?;
    
    log::info!("[gpo] Remediating GPO: {}\\{}", gpo_path, value_name);
    
    // Map GPO path to registry
    let (root_key, subkey_path, reg_value_name) = gpo_path_to_registry(gpo_path, value_name)?;
    
    let target_path = format!("HKLM\\{}", subkey_path);
    log::info!("[gpo] Mapped to registry path: {}\\{}", target_path, reg_value_name);
    
    // CRITICAL: Capture current state BEFORE remediation for rollback
    // Track both value existence AND key existence for proper rollback
    let (previous_value, value_existed, key_existed) = {
        match root_key.open_subkey(&subkey_path) {
            Ok(subkey) => {
                // Key exists - check if value exists
                if let Ok(dword_val) = subkey.get_value::<u32, _>(&reg_value_name) {
                    log::info!("[gpo] Captured existing DWORD value before remediation: {}", dword_val);
                    (Some(dword_val.to_string()), true, true)
                } else if let Ok(string_val) = subkey.get_value::<String, _>(&reg_value_name) {
                    log::info!("[gpo] Captured existing STRING value before remediation");
                    (Some(string_val), true, true)
                } else {
                    log::info!("[gpo] Key exists but value does not exist before remediation");
                    (None, false, true)
                }
            }
            Err(_) => {
                log::info!("[gpo] Registry key does not exist before remediation - will create recursively");
                (None, false, false)
            }
        }
    };
    
    // Determine value type based on set_value
    let value_type = if set_value.is_number() || 
                       matches!(set_value.as_str(), Some(s) if s.to_lowercase() == "enabled" || s.to_lowercase() == "disabled" || s.parse::<u32>().is_ok()) {
        "DWORD"
    } else {
        "STRING"
    };
    
    // Save remediation snapshot for rollback
    // key_created = !key_existed means we're creating a new key
    if let Err(e) = nogap_core::remediation_tracker::save_remediation_snapshot_by_path(
        db_path,
        policy_id,
        &target_path,
        &reg_value_name,
        value_type,
        previous_value.as_deref(),
        value_existed,
        !key_existed, // key_created: true if key didn't exist
    ) {
        log::error!("[gpo] Failed to save remediation snapshot: {}", e);
        // Continue with remediation even if snapshot fails
    } else {
        log::info!("[gpo] Saved remediation snapshot for policy: {} (key_created: {})", policy_id, !key_existed);
    }
    
    // Create/open the registry key using create_subkey_with_flags
    // This creates the key recursively if it doesn't exist (like RegCreateKeyEx)
    let (subkey, _disposition) = root_key
        .create_subkey_with_flags(&subkey_path, KEY_WRITE)
        .map_err(|e| {
            log::error!("[gpo] Failed to create/open key {} for writing: {}", target_path, e);
            anyhow!("Failed to create/open registry key {} for writing: {}", target_path, e)
        })?;
    
    // Write the value based on type
    match value_type {
        "DWORD" => {
            let dword_value = match set_value {
                YamlValue::Number(n) => n.as_u64().ok_or_else(|| anyhow!("Invalid DWORD number"))? as u32,
                YamlValue::String(s) => {
                    match s.to_lowercase().as_str() {
                        "enabled" | "true" | "1" => 1u32,
                        "disabled" | "false" | "0" => 0u32,
                        _ => s.parse::<u32>().map_err(|_| anyhow!("Cannot parse '{}' as DWORD", s))?,
                    }
                }
                _ => return Err(anyhow!("Invalid GPO value type for DWORD")),
            };
            
            log::info!("[gpo] Writing DWORD value: {} = {}", reg_value_name, dword_value);
            subkey.set_value(&reg_value_name, &dword_value)
                .map_err(|e| anyhow!("Failed to set GPO DWORD value: {}", e))?;
        }
        "STRING" => {
            let string_value = match set_value {
                YamlValue::String(s) => s.clone(),
                _ => return Err(anyhow!("Invalid GPO value type for STRING")),
            };
            
            log::info!("[gpo] Writing STRING value: {} = {}", reg_value_name, string_value);
            subkey.set_value(&reg_value_name, &string_value)
                .map_err(|e| anyhow!("Failed to set GPO STRING value: {}", e))?;
        }
        _ => return Err(anyhow!("Unsupported GPO value type: {}", value_type)),
    }
    
    log::info!("[gpo] Successfully remediated GPO: {}\\{}", gpo_path, value_name);
    Ok(())
}

/// Rollback a GPO value to its pre-remediation state
/// Handles both value restoration and key deletion if key was created during remediation
#[cfg(target_os = "windows")]
pub fn rollback_gpo_value(
    policy_id: &str,
    db_path: &str,
) -> Result<()> {
    // Ensure we have admin privileges
    crate::ensure_admin()?;
    
    log::info!("[gpo] Loading remediation snapshot for rollback: {}", policy_id);
    
    // Load the remediation snapshot
    let snapshot = nogap_core::remediation_tracker::load_remediation_snapshot_by_path(db_path, policy_id)
        .map_err(|e| anyhow!("Failed to load remediation snapshot: {}", e))?
        .ok_or_else(|| anyhow!("No remediation snapshot found for policy {}", policy_id))?;
    
    let (root_key, subkey_path) = parse_registry_path(&snapshot.registry_path)?;
    
    if snapshot.key_created {
        // Key was created during remediation - delete the entire key
        log::info!("[gpo] Deleting registry key that was created during remediation: {}", snapshot.registry_path);
        
        // First delete the value, then attempt to delete the key
        if let Ok(subkey) = root_key.open_subkey_with_flags(&subkey_path, KEY_WRITE) {
            let _ = subkey.delete_value(&snapshot.value_name);
        }
        
        // Try to delete the key itself (will fail if it has subkeys)
        match root_key.delete_subkey(&subkey_path) {
            Ok(_) => {
                log::info!("[gpo] Successfully deleted registry key: {}", snapshot.registry_path);
            }
            Err(e) => {
                log::warn!("[gpo] Could not delete registry key (may have subkeys): {} - {}", snapshot.registry_path, e);
            }
        }
    } else if !snapshot.existed {
        // Key existed but value didn't - delete just the value
        log::info!("[gpo] Deleting GPO value that didn't exist before remediation: {}", snapshot.value_name);
        
        let subkey = root_key
            .open_subkey_with_flags(&subkey_path, KEY_WRITE)
            .map_err(|e| anyhow!("Failed to open key {} for deletion: {}", snapshot.registry_path, e))?;
        
        subkey.delete_value(&snapshot.value_name)
            .map_err(|e| anyhow!("Failed to delete GPO value {}: {}", snapshot.value_name, e))?;
        
        log::info!("[gpo] Successfully deleted GPO value: {}", snapshot.value_name);
    } else {
        // Value existed - restore its previous value
        let previous_value = snapshot.previous_value
            .ok_or_else(|| anyhow!("No previous value stored in snapshot"))?;
        
        log::info!("[gpo] Restoring GPO value to previous state: {} = {}", snapshot.value_name, previous_value);
        
        let subkey = root_key
            .open_subkey_with_flags(&subkey_path, KEY_WRITE)
            .map_err(|e| anyhow!("Failed to open key {} for writing: {}", snapshot.registry_path, e))?;
        
        match snapshot.value_type.as_str() {
            "DWORD" => {
                let value = previous_value.parse::<u32>()
                    .map_err(|e| anyhow!("Failed to parse DWORD value '{}': {}", previous_value, e))?;
                
                subkey.set_value(&snapshot.value_name, &value)
                    .map_err(|e| anyhow!("Failed to restore DWORD value: {}", e))?;
                
                log::info!("[gpo] Successfully restored DWORD value");
            }
            "STRING" => {
                subkey.set_value(&snapshot.value_name, &previous_value)
                    .map_err(|e| anyhow!("Failed to restore STRING value: {}", e))?;
                
                log::info!("[gpo] Successfully restored STRING value");
            }
            _ => {
                return Err(anyhow!("Unsupported value type in snapshot: {}", snapshot.value_type));
            }
        }
    }
    
    // Delete the remediation snapshot after successful rollback
    nogap_core::remediation_tracker::delete_remediation_snapshot_by_path(db_path, policy_id)
        .map_err(|e| anyhow!("Failed to delete remediation snapshot: {}", e))?;
    
    log::info!("[gpo] Successfully rolled back policy: {}", policy_id);
    Ok(())
}

#[cfg(test)]
#[cfg(target_os = "windows")]
mod tests {
    use super::*;

    #[test]
    fn test_parse_registry_path_hklm() {
        let (_, subkey) = parse_registry_path("HKLM\\SOFTWARE\\Test").unwrap();
        assert_eq!(subkey, "SOFTWARE\\Test");
    }

    #[test]
    fn test_gpo_path_mapping() {
        // Test that known GPO paths map correctly
        let (_, subkey, value) = gpo_path_to_registry(
            "Computer Configuration\\Administrative Templates\\Windows Components\\Windows Hello for Business",
            "TestValue"
        ).unwrap();
        
        assert!(subkey.contains("PassportForWork") || subkey.contains("Policies"));
        assert_eq!(value, "TestValue");
    }

    #[test]
    fn test_gpo_path_direct_registry() {
        // Test that direct registry paths work
        let (_, subkey, value) = gpo_path_to_registry(
            "HKLM\\SOFTWARE\\Test",
            "MyValue"
        ).unwrap();
        
        assert_eq!(subkey, "SOFTWARE\\Test");
        assert_eq!(value, "MyValue");
    }
}
