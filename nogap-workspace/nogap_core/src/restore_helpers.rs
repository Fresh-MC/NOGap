use anyhow::{Context, Result};
use crate::snapshot::LoggedItem;

/// Restore a file from rollback data
///
/// # Behavior
/// - If previous_value exists: writes bytes to target_path (creates parent dirs)
/// - If previous_value is None and metadata contains "NOT_FOUND": deletes file
/// - Otherwise: returns error
pub fn restore_file(item: &LoggedItem) -> Result<()> {
    let target_path = std::path::Path::new(&item.target_path);
    
    if let Some(bytes) = &item.previous_value {
        // Create parent directories if needed
        if let Some(parent) = target_path.parent() {
            std::fs::create_dir_all(parent)
                .with_context(|| format!("Failed to create parent directory for: {}", item.target_path))?;
        }
        
        println!("[DEBUG][restore_file] Writing file: {}", item.target_path);
        
        // Write file content
        std::fs::write(target_path, bytes)
            .with_context(|| format!("Failed to write file: {}", item.target_path))?;
    } else if item.metadata.as_ref().map(|m| m.contains("NOT_FOUND")).unwrap_or(false) {
        // File didn't exist before - delete it if it exists now
        if target_path.exists() {
            println!("[DEBUG][restore_file] Deleting file: {}", item.target_path);
            
            std::fs::remove_file(target_path)
                .with_context(|| format!("Failed to delete file: {}", item.target_path))?;
        }
    } else {
        return Err(anyhow::anyhow!(
            "No previous_value and no NOT_FOUND metadata for file: {}",
            item.target_path
        ));
    }
    
    Ok(())
}

/// Restore a registry value from rollback data (Windows only)
///
/// # Behavior
/// - If previous_value exists: writes to registry (creates parent keys)
/// - If previous_value is None and metadata contains "NOT_FOUND": deletes value
/// - Uses winreg crate on Windows
#[cfg(target_os = "windows")]
pub fn restore_registry(item: &LoggedItem) -> Result<()> {
    use winreg::enums::*;
    use winreg::RegKey;
    
    // Parse registry path: HKLM\Path\To\Key
    let parts: Vec<&str> = item.target_path.splitn(2, '\\').collect();
    if parts.len() < 2 {
        return Err(anyhow::anyhow!("Invalid registry path: {}", item.target_path));
    }
    
    let hive_str = parts[0];
    let subkey_and_value = parts[1];
    
    // Split subkey and value name (last component after final backslash)
    let last_backslash = subkey_and_value.rfind('\\')
        .ok_or_else(|| anyhow::anyhow!("Registry path must contain subkey and value name"))?;
    
    let subkey_path = &subkey_and_value[..last_backslash];
    let value_name = &subkey_and_value[last_backslash + 1..];
    
    // Map hive string to RegKey
    let hive = match hive_str {
        "HKLM" | "HKEY_LOCAL_MACHINE" => RegKey::predef(HKEY_LOCAL_MACHINE),
        "HKCU" | "HKEY_CURRENT_USER" => RegKey::predef(HKEY_CURRENT_USER),
        "HKCR" | "HKEY_CLASSES_ROOT" => RegKey::predef(HKEY_CLASSES_ROOT),
        "HKU" | "HKEY_USERS" => RegKey::predef(HKEY_USERS),
        _ => return Err(anyhow::anyhow!("Unsupported registry hive: {}", hive_str)),
    };
    
    if let Some(bytes) = &item.previous_value {
        // Create or open the registry key
        let (key, _) = hive.create_subkey(subkey_path)
            .with_context(|| format!("Failed to create/open registry key: {}", subkey_path))?;
        
        println!("[DEBUG][restore_registry] Writing registry value: {}", item.target_path);
        
        // Convert bytes to string
        let value_str = String::from_utf8_lossy(bytes);
        
        // Try to detect if it's a DWORD (all digits)
        if let Ok(dword_val) = value_str.parse::<u32>() {
            // Check metadata for type hint
            if item.metadata.as_ref().map(|m| m.contains("DWORD")).unwrap_or(false) {
                key.set_value(value_name, &dword_val)
                    .with_context(|| format!("Failed to set DWORD value: {}", value_name))?;
                return Ok(());
            }
        }
        
        // Default to string value
        key.set_value(value_name, &value_str.as_ref())
            .with_context(|| format!("Failed to set string value: {}", value_name))?;
    } else if item.metadata.as_ref().map(|m| m.contains("NOT_FOUND")).unwrap_or(false) {
        // Value didn't exist before - delete it
        println!("[DEBUG][restore_registry] Deleting registry value: {}", item.target_path);
        
        match hive.open_subkey_with_flags(subkey_path, KEY_WRITE) {
            Ok(key) => {
                key.delete_value(value_name)
                    .with_context(|| format!("Failed to delete registry value: {}", value_name))?;
            }
            Err(_) => {
                // Key doesn't exist - value is already gone
            }
        }
    } else {
        return Err(anyhow::anyhow!(
            "No previous_value and no NOT_FOUND metadata for registry: {}",
            item.target_path
        ));
    }
    
    Ok(())
}

#[cfg(not(target_os = "windows"))]
pub fn restore_registry(_item: &LoggedItem) -> Result<()> {
    Err(anyhow::anyhow!("Registry rollback not supported on this platform"))
}

/// Restore a service state from rollback data
///
/// # Behavior
/// - Reads metadata to determine target state (STOPPED, DISABLED, RUNNING)
/// - Uses platform-specific service manager to apply state
#[cfg(target_os = "windows")]
pub fn restore_service(item: &LoggedItem) -> Result<()> {
    use crate::platforms::windows::{ServiceManager, RealServiceManager};
    
    let service_name = item.target_path.strip_prefix("service:")
        .ok_or_else(|| anyhow::anyhow!("Service path must start with 'service:' prefix"))?;
    
    let metadata = item.metadata.as_ref()
        .ok_or_else(|| anyhow::anyhow!("No metadata for service restore"))?;
    
    let manager = RealServiceManager;
    
    println!("[DEBUG][restore_service] Restoring service: {} to state: {}", service_name, metadata);
    
    if metadata.contains("STOPPED") {
        manager.stop(service_name)
            .map_err(|e| anyhow::anyhow!("Failed to stop service {}: {}", service_name, e))?;
    } else if metadata.contains("DISABLED") {
        manager.disable(service_name)
            .map_err(|e| anyhow::anyhow!("Failed to disable service {}: {}", service_name, e))?;
    } else if metadata.contains("RUNNING") {
        manager.start(service_name)
            .map_err(|e| anyhow::anyhow!("Failed to start service {}: {}", service_name, e))?;
    } else {
        return Err(anyhow::anyhow!("Unknown service state in metadata: {}", metadata));
    }
    
    Ok(())
}

#[cfg(not(target_os = "windows"))]
pub fn restore_service(item: &LoggedItem) -> Result<()> {
    let service_name = item.target_path.strip_prefix("service:")
        .ok_or_else(|| anyhow::anyhow!("Service path must start with 'service:' prefix"))?;
    
    let metadata = item.metadata.as_ref()
        .ok_or_else(|| anyhow::anyhow!("No metadata for service restore"))?;
    
    println!("[DEBUG][restore_service] Restoring service: {} to state: {}", service_name, metadata);
    
    // Use systemctl on Linux
    let status = if metadata.contains("STOPPED") {
        std::process::Command::new("systemctl")
            .args(&["stop", service_name])
            .status()
            .with_context(|| format!("Failed to execute systemctl stop for: {}", service_name))?
    } else if metadata.contains("DISABLED") {
        std::process::Command::new("systemctl")
            .args(&["disable", service_name])
            .status()
            .with_context(|| format!("Failed to execute systemctl disable for: {}", service_name))?
    } else if metadata.contains("RUNNING") {
        std::process::Command::new("systemctl")
            .args(&["start", service_name])
            .status()
            .with_context(|| format!("Failed to execute systemctl start for: {}", service_name))?
    } else {
        return Err(anyhow::anyhow!("Unknown service state in metadata: {}", metadata));
    };
    
    if !status.success() {
        return Err(anyhow::anyhow!("systemctl command failed for service: {}", service_name));
    }
    
    Ok(())
}

/// Restore a sysctl value from rollback data (Linux only)
///
/// # Behavior
/// - Writes previous_value to /proc/sys/<key_path>
/// - Or uses sysctl command
#[cfg(not(target_os = "windows"))]
pub fn restore_sysctl(item: &LoggedItem) -> Result<()> {
    let sysctl_key = item.target_path.strip_prefix("sysctl:")
        .ok_or_else(|| anyhow::anyhow!("Sysctl path must start with 'sysctl:' prefix"))?;
    
    let value_bytes = item.previous_value.as_ref()
        .ok_or_else(|| anyhow::anyhow!("No previous_value for sysctl restore"))?;
    
    let value_str = String::from_utf8_lossy(value_bytes);
    
    println!("[DEBUG][restore_sysctl] Restoring sysctl: {} = {}", sysctl_key, value_str);
    
    // Use sysctl -w command
    let output = std::process::Command::new("sysctl")
        .args(&["-w", &format!("{}={}", sysctl_key, value_str)])
        .output()
        .with_context(|| format!("Failed to execute sysctl -w for: {}", sysctl_key))?;
    
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(anyhow::anyhow!(
            "sysctl command failed for {}: {}",
            sysctl_key,
            stderr
        ));
    }
    
    Ok(())
}

#[cfg(target_os = "windows")]
pub fn restore_sysctl(_item: &LoggedItem) -> Result<()> {
    Err(anyhow::anyhow!("sysctl rollback not supported on Windows"))
}

/// Restore a local security policy value from rollback data
///
/// # Behavior
/// - Reads policy_name from target_path
/// - Reads previous_value (numeric string)
/// - Writes to appropriate registry key or uses secedit
///
/// Currently supports:
/// - PasswordComplexity
/// - MinimumPasswordLength
#[cfg(target_os = "windows")]
pub fn restore_local_policy(item: &LoggedItem) -> Result<()> {
    use winreg::enums::*;
    use winreg::RegKey;
    
    let policy_name = &item.target_path;
    
    // Check if previous_value exists
    let value_bytes = item.previous_value.as_ref()
        .ok_or_else(|| anyhow::anyhow!("No previous_value for local_policy restore"))?;
    
    let value_str = String::from_utf8_lossy(value_bytes);
    
    // Handle NOT_FOUND - this means capture wasn't supported, skip restoration
    if value_str == "NOT_FOUND" || value_str.trim() == "NOT_FOUND" {
        println!("[DEBUG][restore_local_policy] Skipping '{}' - previous_value is NOT_FOUND (capture not supported)", policy_name);
        log::info!("⏭️  Skipped local policy '{}' - NOT_FOUND (no previous value captured)", policy_name);
        // Return Ok to not count as failed, but caller should not count as restored either
        // We use a special error type that the caller can recognize
        return Err(anyhow::anyhow!("SKIP_NOT_FOUND: {}", policy_name));
    }
    
    // Parse as u32
    let value_u32 = value_str.parse::<u32>()
        .with_context(|| format!("Failed to parse local_policy value '{}' as u32", value_str))?;
    
    println!("[DEBUG][restore_local_policy] Restoring local_policy: {} = {}", policy_name, value_u32);
    
    // Map policy name to registry location
    let (reg_path, reg_value_name) = match policy_name.as_str() {
        "PasswordComplexity" => (
            "SYSTEM\\CurrentControlSet\\Control\\Lsa",
            "PasswordComplexity"
        ),
        "MinimumPasswordLength" => (
            "SYSTEM\\CurrentControlSet\\Control\\Lsa",
            "MinimumPasswordLength"
        ),
        _ => {
            return Err(anyhow::anyhow!(
                "Local policy '{}' not yet supported for rollback",
                policy_name
            ));
        }
    };
    
    println!("[DEBUG][restore_local_policy] Writing to registry: HKLM\\{}\\{} = {}", 
             reg_path, reg_value_name, value_u32);
    
    let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
    
    // Open or create the key
    let (key, _) = hklm.create_subkey(reg_path)
        .with_context(|| format!("Failed to open registry key: HKLM\\{}", reg_path))?;
    
    // Set the DWORD value
    key.set_value(reg_value_name, &value_u32)
        .with_context(|| format!("Failed to set registry value: {}", reg_value_name))?;
    
    println!("[DEBUG][restore_local_policy] ✅ Restored local_policy {} to {}", policy_name, value_u32);
    log::info!("✅ Restored local security policy: {} = {}", policy_name, value_u32);
    
    Ok(())
}

#[cfg(not(target_os = "windows"))]
pub fn restore_local_policy(_item: &LoggedItem) -> Result<()> {
    Err(anyhow::anyhow!("Local policy rollback not supported on this platform"))
}
