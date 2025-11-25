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
