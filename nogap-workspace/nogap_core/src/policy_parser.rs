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

/// Resolve the policy file path using standardized lookup logic:
/// 1. Check NOGAP_POLICY_PATH environment variable (highest priority)
/// 2. Check for repository copy (../../nogap_core/policies.yaml from dashboard dev runtime)
/// 3. If ./policies.yaml exists in cwd (dev mode), use that
/// 4. Fallback to development repo path: D:\Project-26\NOGap\nogap-workspace\nogap_core\policies.yaml
///
/// Returns the resolved path and logs which path source was used.
pub fn resolve_policy_path() -> PathBuf {
    // FIRST: Check environment variable override (for development flexibility)
    if let Ok(env_path) = std::env::var("NOGAP_POLICY_PATH") {
        let path = PathBuf::from(&env_path);
        if path.exists() {
            log::info!("[POLICY] Using NOGAP_POLICY_PATH: {:?}", path);
            if let Ok(canonical) = path.canonicalize() {
                return canonical;
            }
            return path;
        } else {
            log::warn!("[POLICY] NOGAP_POLICY_PATH set but file not found: {:?}", path);
        }
    }
    
    // SECOND: Check for repository copy (dev mode from dashboard)
    let repo_relative_path = Path::new("../../nogap_core/policies.yaml");
    if repo_relative_path.exists() {
        log::info!("[POLICY] Using repository relative path: {:?}", repo_relative_path);
        if let Ok(canonical) = repo_relative_path.canonicalize() {
            return canonical;
        }
        return repo_relative_path.to_path_buf();
    }
    
    // THIRD: Check current working directory
    let local_path = Path::new("./policies.yaml");
    if local_path.exists() {
        log::info!("[POLICY] Using current directory path: {:?}", local_path);
        if let Ok(canonical) = local_path.canonicalize() {
            return canonical;
        }
        return local_path.to_path_buf();
    }
    
    // FOURTH: Fallback to known development repo path (Windows only for now)
    #[cfg(target_os = "windows")]
    {
        let dev_path = PathBuf::from(r"D:\Project-26\NOGap\nogap-workspace\nogap_core\policies.yaml");
        if dev_path.exists() {
            log::info!("[POLICY] Using development repo path: {:?}", dev_path);
            return dev_path;
        } else {
            log::error!("[POLICY] Development repo path not found: {:?}", dev_path);
        }
    }
    
    // If nothing works, return the relative path and let it fail with clear error
    log::error!("[POLICY] No valid policy file found! Tried all known paths.");
    PathBuf::from("policies.yaml")
}

pub fn load_policy(path: &str) -> Result<Vec<Policy>, PolicyError> {
    let file = File::open(path)?;
    let reader = BufReader::new(file);
    let policies: Vec<Policy> = serde_yaml::from_reader(reader)?;
    Ok(policies)
}
