/// Test helpers for Windows registry operations
///
/// These functions are ONLY for testing and create safe, isolated registry keys
/// that do not interfere with system operation.
///
/// All keys are created under TestNoGap_* namespace for safety.

#[cfg(target_os = "windows")]
use winreg::enums::*;
#[cfg(target_os = "windows")]
use winreg::RegKey;
use anyhow::{Context, Result};

/// Creates a test service registry key (DOES NOT create actual service)
///
/// This creates registry entries under HKLM\SYSTEM\CurrentControlSet\Services\<service_name>
/// but does NOT register as an actual Windows service. The key is inert and safe.
///
/// # Arguments
/// * `service_name` - Name of test service (should start with TestNoGap_)
/// * `start_value` - Start type (0=boot, 1=system, 2=auto, 3=manual, 4=disabled)
/// * `image_path` - Path to executable (can be fake for testing)
///
/// # Safety
/// - Creates only registry keys, does not call sc.exe
/// - Keys are under TestNoGap_* namespace
/// - Requires Administrator privileges
#[cfg(target_os = "windows")]
pub fn create_test_service_registry(
    service_name: &str,
    start_value: u32,
    image_path: &str,
) -> Result<()> {
    println!("[TEST_HELPER] Creating test service registry: {}", service_name);
    
    // Ensure running as admin
    if !is_admin() {
        return Err(anyhow::anyhow!(
            "Administrator privileges required to create service registry keys"
        ));
    }
    
    // Open Services key
    let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
    let services_path = r"SYSTEM\CurrentControlSet\Services";
    let services = hklm.open_subkey_with_flags(services_path, KEY_WRITE)
        .context("Failed to open Services registry key - are you Administrator?")?;
    
    // Create service subkey
    let (service_key, _) = services.create_subkey(service_name)
        .with_context(|| format!("Failed to create service key: {}", service_name))?;
    
    // Write Start value (DWORD)
    service_key.set_value("Start", &start_value)
        .context("Failed to write Start value")?;
    
    // Write ImagePath (REG_EXPAND_SZ)
    service_key.set_value("ImagePath", &image_path)
        .context("Failed to write ImagePath value")?;
    
    // Write Type (SERVICE_WIN32_OWN_PROCESS)
    service_key.set_value("Type", &0x10u32)
        .context("Failed to write Type value")?;
    
    // Write ErrorControl (SERVICE_ERROR_NORMAL)
    service_key.set_value("ErrorControl", &0x1u32)
        .context("Failed to write ErrorControl value")?;
    
    println!("[TEST_HELPER] ✓ Created registry key with Start={}, ImagePath={}", 
        start_value, image_path);
    
    Ok(())
}

/// Deletes a test service registry key
///
/// # Safety
/// - Only deletes keys, does not call sc.exe delete
/// - Safe to use on TestNoGap_* keys
#[cfg(target_os = "windows")]
pub fn delete_test_service_registry(service_name: &str) -> Result<()> {
    println!("[TEST_HELPER] Deleting test service registry: {}", service_name);
    
    let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
    let services_path = r"SYSTEM\CurrentControlSet\Services";
    let services = hklm.open_subkey_with_flags(services_path, KEY_WRITE)
        .context("Failed to open Services registry key")?;
    
    // Delete the service subkey and all its values
    match services.delete_subkey_all(service_name) {
        Ok(_) => {
            println!("[TEST_HELPER] ✓ Deleted registry key");
            Ok(())
        }
        Err(e) => {
            if e.kind() == std::io::ErrorKind::NotFound {
                println!("[TEST_HELPER] ⚠ Key already deleted or doesn't exist");
                Ok(())
            } else {
                Err(anyhow::anyhow!("Failed to delete service key: {}", e))
            }
        }
    }
}

/// Writes a registry value for testing
///
/// # Arguments
/// * `path` - Full registry path (e.g., "HKLM\\SOFTWARE\\TestNoGap\\Test")
/// * `name` - Value name
/// * `value_type` - Type: "SZ", "EXPAND_SZ", "DWORD"
/// * `value` - Raw bytes of the value
#[cfg(target_os = "windows")]
pub fn write_reg_value(
    path: &str,
    name: &str,
    value_type: &str,
    value: &[u8],
) -> Result<()> {
    println!("[TEST_HELPER] Writing registry value: {}\\{}", path, name);
    
    // Parse path to hive and subkey
    let parts: Vec<&str> = path.splitn(2, '\\').collect();
    if parts.len() < 2 {
        return Err(anyhow::anyhow!("Invalid registry path: {}", path));
    }
    
    let hive_str = parts[0];
    let subkey_path = parts[1];
    
    // Map hive string to RegKey
    let hive = match hive_str {
        "HKLM" | "HKEY_LOCAL_MACHINE" => RegKey::predef(HKEY_LOCAL_MACHINE),
        "HKCU" | "HKEY_CURRENT_USER" => RegKey::predef(HKEY_CURRENT_USER),
        "HKCR" | "HKEY_CLASSES_ROOT" => RegKey::predef(HKEY_CLASSES_ROOT),
        "HKU" | "HKEY_USERS" => RegKey::predef(HKEY_USERS),
        _ => return Err(anyhow::anyhow!("Unsupported hive: {}", hive_str)),
    };
    
    // Open or create the key
    let (key, _) = hive.create_subkey(subkey_path)
        .with_context(|| format!("Failed to create/open key: {}", subkey_path))?;
    
    // Write value based on type
    match value_type {
        "SZ" => {
            let string_value = String::from_utf8_lossy(value);
            key.set_value(name, &string_value.as_ref())
                .context("Failed to write SZ value")?;
        }
        "EXPAND_SZ" => {
            let string_value = String::from_utf8_lossy(value);
            key.set_value(name, &string_value.as_ref())
                .context("Failed to write EXPAND_SZ value")?;
        }
        "DWORD" => {
            if value.len() != 4 {
                return Err(anyhow::anyhow!("DWORD value must be 4 bytes"));
            }
            let dword = u32::from_le_bytes([value[0], value[1], value[2], value[3]]);
            key.set_value(name, &dword)
                .context("Failed to write DWORD value")?;
        }
        _ => return Err(anyhow::anyhow!("Unsupported value type: {}", value_type)),
    }
    
    println!("[TEST_HELPER] ✓ Written {} bytes as {}", value.len(), value_type);
    
    Ok(())
}

/// Reads a registry DWORD value
#[cfg(target_os = "windows")]
pub fn read_reg_dword(path: &str, name: &str) -> Result<u32> {
    let parts: Vec<&str> = path.splitn(2, '\\').collect();
    if parts.len() < 2 {
        return Err(anyhow::anyhow!("Invalid registry path: {}", path));
    }
    
    let hive_str = parts[0];
    let subkey_path = parts[1];
    
    let hive = match hive_str {
        "HKLM" | "HKEY_LOCAL_MACHINE" => RegKey::predef(HKEY_LOCAL_MACHINE),
        "HKCU" | "HKEY_CURRENT_USER" => RegKey::predef(HKEY_CURRENT_USER),
        _ => return Err(anyhow::anyhow!("Unsupported hive: {}", hive_str)),
    };
    
    let key = hive.open_subkey(subkey_path)
        .with_context(|| format!("Failed to open key: {}", subkey_path))?;
    
    let value: u32 = key.get_value(name)
        .with_context(|| format!("Failed to read value: {}", name))?;
    
    Ok(value)
}

/// Checks if running as Administrator on Windows
#[cfg(target_os = "windows")]
fn is_admin() -> bool {
    is_elevated::is_elevated()
}

#[cfg(not(target_os = "windows"))]
pub fn create_test_service_registry(_: &str, _: u32, _: &str) -> Result<()> {
    Err(anyhow::anyhow!("Windows registry functions only available on Windows"))
}

#[cfg(not(target_os = "windows"))]
pub fn delete_test_service_registry(_: &str) -> Result<()> {
    Err(anyhow::anyhow!("Windows registry functions only available on Windows"))
}

#[cfg(not(target_os = "windows"))]
pub fn write_reg_value(_: &str, _: &str, _: &str, _: &[u8]) -> Result<()> {
    Err(anyhow::anyhow!("Windows registry functions only available on Windows"))
}

#[cfg(not(target_os = "windows"))]
pub fn read_reg_dword(_: &str, _: &str) -> Result<u32> {
    Err(anyhow::anyhow!("Windows registry functions only available on Windows"))
}

#[cfg(test)]
mod tests {
    use super::*;
    
    #[test]
    #[cfg(target_os = "windows")]
    fn test_is_admin_detection() {
        // This test just verifies the function doesn't panic
        let _ = is_admin();
    }
}
