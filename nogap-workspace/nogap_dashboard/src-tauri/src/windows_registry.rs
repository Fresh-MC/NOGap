#[cfg(target_os = "windows")]
use anyhow::{anyhow, Result};
#[cfg(target_os = "windows")]
use serde_yaml::Value as YamlValue;
#[cfg(target_os = "windows")]
use winreg::enums::*;
#[cfg(target_os = "windows")]
use winreg::RegKey;

#[cfg(target_os = "windows")]
use crate::helpers;

/// Represents the result of auditing a registry value
#[cfg(target_os = "windows")]
#[derive(Debug)]
pub enum RegistryAuditResult {
    /// The key and value exist, audit completed with compliance status
    Compliant(bool),
    /// The registry key does not exist
    KeyNotFound,
    /// The registry key exists but the value does not
    ValueNotFound,
    /// An error occurred during audit (not related to missing key/value)
    Error(String),
}

/// Parse registry path into root key and subkey path
/// Example: "HKLM\\System\\CurrentControlSet\\Services" -> (HKEY_LOCAL_MACHINE, "System\\CurrentControlSet\\Services")
#[cfg(target_os = "windows")]
fn parse_registry_path(target_path: &str) -> Result<(RegKey, String)> {
    if target_path.starts_with("HKLM\\") || target_path.starts_with("HKLM/") {
        let subkey = target_path[5..].replace('/', "\\");
        Ok((RegKey::predef(HKEY_LOCAL_MACHINE), subkey))
    } else if target_path.starts_with("HKCU\\") || target_path.starts_with("HKCU/") {
        let subkey = target_path[5..].replace('/', "\\");
        Ok((RegKey::predef(HKEY_CURRENT_USER), subkey))
    } else {
        Err(anyhow!(
            "Unsupported registry root. Only HKLM and HKCU are supported. Got: {}",
            target_path
        ))
    }
}

/// Audit a registry value against expected state using operator comparison
/// Returns detailed result indicating whether key/value exists or if compliant
#[cfg(target_os = "windows")]
pub fn audit_registry_value(
    target_path: &str,
    value_name: &str,
    expected_state: &YamlValue,
) -> RegistryAuditResult {
    let (root_key, subkey_path) = match parse_registry_path(target_path) {
        Ok(result) => result,
        Err(e) => return RegistryAuditResult::Error(e.to_string()),
    };

    log::info!("[registry] Opening registry key: {}", target_path);
    let subkey = match root_key.open_subkey(&subkey_path) {
        Ok(key) => key,
        Err(e) => {
            // Check if the error is "file not found" (key doesn't exist)
            let error_code = e.raw_os_error().unwrap_or(0);
            if error_code == 2 {
                // ERROR_FILE_NOT_FOUND
                log::info!(
                    "[registry] Key not found (secure default): {}",
                    target_path
                );
                return RegistryAuditResult::KeyNotFound;
            }
            log::error!("[registry] Failed to open key {}: {}", target_path, e);
            return RegistryAuditResult::Error(format!(
                "Failed to open registry key {}: {}",
                target_path, e
            ));
        }
    };

    log::info!("[registry] Reading registry value: {}", value_name);
    // Try to read as DWORD first, then as String
    let actual_value: YamlValue = if let Ok(dword_val) = subkey.get_value::<u32, _>(value_name) {
        log::info!(
            "[registry] Read DWORD value: {} = {}",
            value_name,
            dword_val
        );
        YamlValue::Number(serde_yaml::Number::from(dword_val as i64))
    } else if let Ok(string_val) = subkey.get_value::<String, _>(value_name) {
        log::info!("[registry] Read STRING value: {}", value_name);
        YamlValue::String(string_val)
    } else {
        // Value doesn't exist in the key
        log::info!(
            "[registry] Value not found (secure default): {} in {}",
            value_name,
            target_path
        );
        return RegistryAuditResult::ValueNotFound;
    };

    // Parse expected_state and perform comparison using operator helper
    let compliant = if let Some(obj) = expected_state.as_mapping() {
        // Handle operator-based comparison: { operator: "eq", value: 1 }
        if let (Some(op), Some(expected_val)) = (obj.get("operator"), obj.get("value")) {
            let op_str = op.as_str().unwrap_or("eq");
            helpers::compare_with_operator(&actual_value, expected_val, op_str).unwrap_or(false)
        } else {
            false
        }
    } else {
        // Simple value comparison
        helpers::compare_with_operator(&actual_value, expected_state, "eq").unwrap_or(false)
    };

    RegistryAuditResult::Compliant(compliant)
}

/// Remediate a registry value by setting it to the specified value
/// Captures the pre-remediation state for rollback support
/// Creates the registry key recursively if it doesn't exist
#[cfg(target_os = "windows")]
pub fn remediate_registry_value(
    policy_id: &str,
    target_path: &str,
    value_name: &str,
    set_value: &YamlValue,
    set_type: &str,
    db_path: &str,
) -> Result<()> {
    // Ensure we have admin privileges
    crate::ensure_admin()?;

    let (root_key, subkey_path) = parse_registry_path(target_path)?;

    log::info!("[registry] Opening/creating registry key for write: {}", target_path);
    
    // CRITICAL: Capture current state BEFORE remediation for rollback
    // Track both value existence AND key existence for proper rollback
    let (previous_value, value_existed, key_existed) = {
        // Try to open key for reading first
        match root_key.open_subkey(&subkey_path) {
            Ok(subkey) => {
                // Key exists - check if value exists
                if let Ok(dword_val) = subkey.get_value::<u32, _>(value_name) {
                    log::info!("[registry] Captured existing DWORD value before remediation: {}", dword_val);
                    (Some(dword_val.to_string()), true, true)
                } else if let Ok(string_val) = subkey.get_value::<String, _>(value_name) {
                    log::info!("[registry] Captured existing STRING value before remediation");
                    (Some(string_val), true, true)
                } else {
                    log::info!("[registry] Key exists but value does not exist before remediation");
                    (None, false, true)
                }
            }
            Err(_) => {
                log::info!("[registry] Key does not exist before remediation - will create recursively");
                (None, false, false)
            }
        }
    };
    
    // Save remediation snapshot for rollback
    // key_created = !key_existed means we're creating a new key
    if let Err(e) = nogap_core::remediation_tracker::save_remediation_snapshot_by_path(
        db_path,
        policy_id,
        target_path,
        value_name,
        set_type,
        previous_value.as_deref(),
        value_existed,
        !key_existed, // key_created: true if key didn't exist
    ) {
        log::error!("[registry] Failed to save remediation snapshot: {}", e);
        // Continue with remediation even if snapshot fails (warn but don't block)
    } else {
        log::info!("[registry] Saved remediation snapshot for policy: {} (key_created: {})", policy_id, !key_existed);
    }

    // Now perform the actual remediation
    // Use create_subkey_with_flags which creates the key recursively if it doesn't exist
    // This is equivalent to RegCreateKeyEx - it creates the key path if missing
    let (subkey, _disposition) = root_key
        .create_subkey_with_flags(&subkey_path, KEY_WRITE)
        .map_err(|e| {
            log::error!(
                "[registry] Failed to create/open key {} for writing: {}",
                target_path,
                e
            );
            anyhow!(
                "Failed to create/open registry key {} for writing: {}",
                target_path,
                e
            )
        })?;

    match set_type {
        "DWORD" => {
            let value = if let Some(num) = set_value.as_i64() {
                num as u32
            } else if let Some(s) = set_value.as_str() {
                s.parse::<u32>()
                    .map_err(|e| anyhow!("Failed to parse DWORD value '{}': {}", s, e))?
            } else {
                return Err(anyhow!(
                    "Invalid DWORD value type: expected number or string, got {:?}",
                    set_value
                ));
            };

            log::info!("[registry] Writing DWORD value: {} = {}", value_name, value);
            subkey.set_value(value_name, &value).map_err(|e| {
                log::error!(
                    "[registry] Failed to write DWORD value {}: {}",
                    value_name,
                    e
                );
                anyhow!("Failed to set DWORD registry value {}: {}", value_name, e)
            })?;
            log::info!("[registry] Successfully wrote DWORD value: {}", value_name);
        }
        "STRING" => {
            let value = set_value.as_str().ok_or_else(|| {
                anyhow!(
                    "Invalid STRING value type: expected string, got {:?}",
                    set_value
                )
            })?;

            log::info!("[registry] Writing STRING value: {}", value_name);
            subkey.set_value(value_name, &value).map_err(|e| {
                log::error!(
                    "[registry] Failed to write STRING value {}: {}",
                    value_name,
                    e
                );
                anyhow!("Failed to set STRING registry value {}: {}", value_name, e)
            })?;
            log::info!("[registry] Successfully wrote STRING value: {}", value_name);
        }
        _ => {
            return Err(anyhow!(
                "Unsupported registry value type '{}'. Only DWORD and STRING are supported.",
                set_type
            ));
        }
    }

    Ok(())
}

/// Rollback a registry value to its pre-remediation state
/// Handles both value restoration and key deletion if the key was created during remediation
#[cfg(target_os = "windows")]
pub fn rollback_registry_value(
    policy_id: &str,
    db_path: &str,
) -> Result<()> {
    // Ensure we have admin privileges
    crate::ensure_admin()?;

    log::info!("[registry] Loading remediation snapshot for rollback: {}", policy_id);
    
    // Load the remediation snapshot
    let snapshot = nogap_core::remediation_tracker::load_remediation_snapshot_by_path(db_path, policy_id)
        .map_err(|e| anyhow!("Failed to load remediation snapshot: {}", e))?
        .ok_or_else(|| anyhow!("No remediation snapshot found for policy {}", policy_id))?;
    
    let (root_key, subkey_path) = parse_registry_path(&snapshot.registry_path)?;
    
    if snapshot.key_created {
        // Key was created during remediation - delete the entire key
        // Note: This will only delete the key if it has no subkeys (Windows behavior)
        log::info!("[registry] Deleting registry key that was created during remediation: {}", snapshot.registry_path);
        
        // First delete the value, then attempt to delete the key
        if let Ok(subkey) = root_key.open_subkey_with_flags(&subkey_path, KEY_WRITE) {
            let _ = subkey.delete_value(&snapshot.value_name);
        }
        
        // Try to delete the key itself (will fail if it has subkeys)
        match root_key.delete_subkey(&subkey_path) {
            Ok(_) => {
                log::info!("[registry] Successfully deleted registry key: {}", snapshot.registry_path);
            }
            Err(e) => {
                // Key deletion may fail if it has subkeys - this is acceptable
                log::warn!("[registry] Could not delete registry key (may have subkeys): {} - {}", snapshot.registry_path, e);
            }
        }
    } else if !snapshot.existed {
        // Key existed but value didn't exist before remediation - delete just the value
        log::info!("[registry] Deleting registry value that didn't exist before remediation: {}", snapshot.value_name);
        
        let subkey = root_key
            .open_subkey_with_flags(&subkey_path, KEY_WRITE)
            .map_err(|e| anyhow!("Failed to open key {} for deletion: {}", snapshot.registry_path, e))?;
        
        subkey.delete_value(&snapshot.value_name)
            .map_err(|e| anyhow!("Failed to delete registry value {}: {}", snapshot.value_name, e))?;
        
        log::info!("[registry] Successfully deleted registry value: {}", snapshot.value_name);
    } else {
        // Value existed - restore its previous value
        let previous_value = snapshot.previous_value
            .ok_or_else(|| anyhow!("No previous value stored in snapshot"))?;
        
        log::info!("[registry] Restoring registry value to previous state: {} = {}", snapshot.value_name, previous_value);
        
        let subkey = root_key
            .open_subkey_with_flags(&subkey_path, KEY_WRITE)
            .map_err(|e| anyhow!("Failed to open key {} for writing: {}", snapshot.registry_path, e))?;
        
        match snapshot.value_type.as_str() {
            "DWORD" => {
                let value = previous_value.parse::<u32>()
                    .map_err(|e| anyhow!("Failed to parse DWORD value '{}': {}", previous_value, e))?;
                
                subkey.set_value(&snapshot.value_name, &value)
                    .map_err(|e| anyhow!("Failed to restore DWORD value: {}", e))?;
                
                log::info!("[registry] Successfully restored DWORD value");
            }
            "STRING" => {
                subkey.set_value(&snapshot.value_name, &previous_value)
                    .map_err(|e| anyhow!("Failed to restore STRING value: {}", e))?;
                
                log::info!("[registry] Successfully restored STRING value");
            }
            _ => {
                return Err(anyhow!("Unsupported value type in snapshot: {}", snapshot.value_type));
            }
        }
    }
    
    // Delete the remediation snapshot after successful rollback
    nogap_core::remediation_tracker::delete_remediation_snapshot_by_path(db_path, policy_id)
        .map_err(|e| anyhow!("Failed to delete remediation snapshot: {}", e))?;
    
    log::info!("[registry] Successfully rolled back policy: {}", policy_id);
    Ok(())
}

#[cfg(test)]
#[cfg(target_os = "windows")]
mod tests {
    use super::*;

    #[test]
    fn test_parse_registry_path_hklm() {
        let (_, subkey) = parse_registry_path("HKLM\\System\\Test").unwrap();
        assert_eq!(subkey, "System\\Test");
    }

    #[test]
    fn test_parse_registry_path_hkcu() {
        let (_, subkey) = parse_registry_path("HKCU\\Software\\Test").unwrap();
        assert_eq!(subkey, "Software\\Test");
    }

    #[test]
    fn test_parse_registry_path_forward_slash() {
        let (_, subkey) = parse_registry_path("HKLM/System/Test").unwrap();
        assert_eq!(subkey, "System\\Test");
    }

    #[test]
    fn test_parse_registry_path_invalid() {
        let result = parse_registry_path("HKEY_LOCAL_MACHINE\\System\\Test");
        assert!(result.is_err());
    }
}
