use crate::types::Policy;
use std::fs::File;
use std::io::BufReader;
use std::path::{Path, PathBuf};

#[derive(thiserror::Error, Debug)]
pub enum PolicyError {
    #[error("Failed to read YAML file: {0}")]
    Io(#[from] std::io::Error),

    #[error("Failed to parse YAML: {0}")]
    Yaml(#[from] serde_yaml::Error),

    #[error("No policies found: {0}")]
    NotFound(String),
}

/// Result type indicating the source of loaded policies
#[derive(Debug, Clone, PartialEq)]
pub enum PolicySource {
    /// Policies loaded from USB drive
    Usb(PathBuf),
    /// Policies loaded from internal/bundled resource
    Internal,
    /// Policies loaded from filesystem path
    File(PathBuf),
}

/// Load policies with dual-source priority: USB first, then internal fallback
/// 
/// Priority order:
/// 1. USB removable drive (configs/policies.yaml)
/// 2. Internal bundled policies (embedded in binary)
/// 
/// Returns: (policies, source) tuple
pub fn load_policies_with_source() -> Result<(Vec<Policy>, PolicySource), PolicyError> {
    // Try USB first
    if let Some(usb_path) = find_config_on_usb() {
        match load_policy(usb_path.to_str().unwrap()) {
            Ok(policies) => {
                log::info!("✓ Loaded {} policies from USB: {:?}", policies.len(), usb_path);
                return Ok((policies, PolicySource::Usb(usb_path)));
            }
            Err(e) => {
                log::warn!("⚠ USB policies.yaml found but invalid: {}. Falling back to internal.", e);
            }
        }
    } else {
        log::info!("ℹ No USB drive with policies.yaml detected. Using internal policies.");
    }
    
    // Fallback to internal bundled policies
    load_internal_policies()
}

/// Load internal bundled policies (embedded at compile time)
fn load_internal_policies() -> Result<(Vec<Policy>, PolicySource), PolicyError> {
    // Embedded policies.yaml content (bundled at compile time)
    const INTERNAL_POLICIES: &str = include_str!("../policies.yaml");
    
    let policies: Vec<Policy> = serde_yaml::from_str(INTERNAL_POLICIES)
        .map_err(|e| PolicyError::Yaml(e))?;
    
    log::info!("✓ Loaded {} internal policies from embedded resource", policies.len());
    Ok((policies, PolicySource::Internal))
}

/// Find policies.yaml on USB drives (removable storage)
/// Searches for configs/policies.yaml in the root of all removable drives
pub fn find_config_on_usb() -> Option<PathBuf> {
    #[cfg(target_os = "windows")]
    {
        use std::fs;
        
        // Check all drive letters from D: to Z: (skip C: as it's typically the system drive)
        for drive_letter in b'D'..=b'Z' {
            let drive_path = format!("{}:\\", drive_letter as char);
            let config_path = Path::new(&drive_path).join("configs").join("policies.yaml");
            
            if config_path.exists() {
                // Verify it's actually readable
                if let Ok(_) = fs::metadata(&config_path) {
                    return Some(config_path);
                }
            }
        }
    }
    
    #[cfg(target_os = "linux")]
    {
        use std::fs;
        
        // Check common Linux USB mount points
        let mount_points = vec![
            "/media",
            "/mnt",
            "/run/media",
        ];
        
        for mount_base in mount_points {
            if let Ok(entries) = fs::read_dir(mount_base) {
                for entry in entries.flatten() {
                    let path = entry.path();
                    if path.is_dir() {
                        let config_path = path.join("configs").join("policies.yaml");
                        if config_path.exists() {
                            return Some(config_path);
                        }
                        
                        // Also check username subdirectories (e.g., /media/username/USBDRIVE)
                        if let Ok(sub_entries) = fs::read_dir(&path) {
                            for sub_entry in sub_entries.flatten() {
                                let sub_path = sub_entry.path();
                                if sub_path.is_dir() {
                                    let config_path = sub_path.join("configs").join("policies.yaml");
                                    if config_path.exists() {
                                        return Some(config_path);
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    
    None
}

/// Resolve the policy file path using standardized lookup logic:
/// 1. Check for USB drive with configs/policies.yaml
/// 2. Check relative to executable location (deployed installations)
/// 3. Check for repository copy (../../nogap_core/policies.yaml from dashboard dev runtime)
/// 4. If ./policies.yaml exists in cwd (dev mode), use that
/// 5. On Windows, use C:\Program Files\NoGap\configs\policies.yaml
/// 6. On Linux, use /opt/nogap/configs/policies.yaml
pub fn resolve_policy_path() -> PathBuf {
    // FIRST: Check for USB drive with configs folder
    if let Some(usb_path) = find_config_on_usb() {
        return usb_path;
    }
    
    // SECOND: Check relative to executable (for installed binaries)
    if let Ok(exe_path) = std::env::current_exe() {
        if let Some(exe_dir) = exe_path.parent() {
            // Check ../configs/policies.yaml (one level up from exe)
            let config_path = exe_dir.parent()
                .map(|p| p.join("configs").join("policies.yaml"));
            
            if let Some(path) = config_path {
                if path.exists() {
                    return path;
                }
            }
        }
    }
    
    // THIRD: Check for repository copy (dev mode from dashboard)
    let repo_relative_path = Path::new("../../nogap_core/policies.yaml");
    if repo_relative_path.exists() {
        if let Ok(canonical) = repo_relative_path.canonicalize() {
            return canonical;
        }
        return repo_relative_path.to_path_buf();
    }
    
    // FOURTH: Check current working directory
    let local_path = Path::new("./policies.yaml");
    if local_path.exists() {
        if let Ok(canonical) = local_path.canonicalize() {
            return canonical;
        }
        return local_path.to_path_buf();
    }
    
    // FIFTH: Use system installation paths
    #[cfg(target_os = "windows")]
    {
        PathBuf::from(r"C:\Program Files\NoGap\configs\policies.yaml")
    }
    
    #[cfg(target_os = "linux")]
    {
        PathBuf::from("/opt/nogap/configs/policies.yaml")
    }
    
    #[cfg(not(any(target_os = "windows", target_os = "linux")))]
    {
        PathBuf::from("./policies.yaml")
    }
}

pub fn load_policy(path: &str) -> Result<Vec<Policy>, PolicyError> {
    let file = File::open(path)?;
    let reader = BufReader::new(file);
    let policies: Vec<Policy> = serde_yaml::from_reader(reader)?;
    Ok(policies)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_load_policies_fallback_to_internal() {
        // This test demonstrates that when USB is not present,
        // the system falls back to internal policies
        let result = load_policies_with_source();
        
        assert!(result.is_ok(), "Should load policies successfully");
        
        let (policies, source) = result.unwrap();
        
        // Should have loaded some policies
        assert!(!policies.is_empty(), "Should have at least one policy");
        
        // Source should be either USB (if available) or Internal (fallback)
        match source {
            PolicySource::Usb(path) => {
                println!("✓ Test: USB policies loaded from: {:?}", path);
            }
            PolicySource::Internal => {
                println!("✓ Test: Internal policies loaded (USB not present)");
            }
            _ => {
                panic!("Unexpected policy source");
            }
        }
        
        // Verify policies have required fields
        for policy in policies.iter().take(3) {
            assert!(!policy.id.is_empty(), "Policy ID should not be empty");
            if let Some(title) = &policy.title {
                assert!(!title.is_empty(), "Policy title should not be empty");
            }
        }
    }

    #[test]
    fn test_internal_policies_always_available() {
        // Internal policies should always be loadable
        let result = load_internal_policies();
        
        if let Err(ref e) = result {
            eprintln!("Error loading internal policies: {:?}", e);
        }
        
        assert!(result.is_ok(), "Internal policies should always load: {:?}", result.err());
        
        let (policies, source) = result.unwrap();
        assert!(!policies.is_empty(), "Should have internal policies");
        assert_eq!(source, PolicySource::Internal, "Source should be Internal");
    }

    #[test]
    #[cfg(target_os = "windows")]
    fn test_usb_detection_windows() {
        // Test USB detection on Windows
        let usb_result = find_config_on_usb();
        
        match usb_result {
            Some(path) => {
                println!("✓ USB detected at: {:?}", path);
                assert!(path.exists(), "USB path should exist");
                assert!(path.to_string_lossy().contains("policies.yaml"), "Should point to policies.yaml");
            }
            None => {
                println!("ℹ No USB drive detected (expected if no USB plugged in)");
            }
        }
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn test_usb_detection_linux() {
        // Test USB detection on Linux
        let usb_result = find_config_on_usb();
        
        match usb_result {
            Some(path) => {
                println!("✓ USB detected at: {:?}", path);
                assert!(path.exists(), "USB path should exist");
                assert!(path.to_string_lossy().contains("policies.yaml"), "Should point to policies.yaml");
            }
            None => {
                println!("ℹ No USB drive detected (expected if no USB plugged in)");
            }
        }
    }
}
