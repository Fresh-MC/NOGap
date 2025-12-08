use crate::types::Policy;
use sha2::{Digest, Sha256};
use std::fs::File;
use std::io::BufReader;
use std::path::{Path, PathBuf};

#[derive(thiserror::Error, Debug)]
pub enum PolicyError {
    #[error("Failed to read YAML file: {0}")]
    Io(#[from] std::io::Error),

    #[error("Failed to parse YAML: {0}")]
    Yaml(#[from] serde_yaml::Error),

    #[error("Policy file integrity verification failed: {0}")]
    IntegrityCheckFailed(String),
}

/// Resolve the policy file path using standardized lookup logic:
/// 1. Check for repository copy (../../nogap_core/policies.yaml from dashboard dev runtime)
/// 2. If ./policies.yaml exists in cwd (dev mode), use that
/// 3. On Windows, use C:\ProgramData\NoGap\policies.yaml
/// 4. On Linux, use /etc/nogap/policies.yaml
pub fn resolve_policy_path() -> PathBuf {
    // FIRST: Check for repository copy (dev mode from dashboard)
    let repo_relative_path = Path::new("../../nogap_core/policies.yaml");
    if repo_relative_path.exists() {
        if let Ok(canonical) = repo_relative_path.canonicalize() {
            return canonical;
        }
        return repo_relative_path.to_path_buf();
    }
    
    // SECOND: Check current working directory
    let local_path = Path::new("./policies.yaml");
    if local_path.exists() {
        if let Ok(canonical) = local_path.canonicalize() {
            return canonical;
        }
        return local_path.to_path_buf();
    }
    
    // THIRD: Use system installation paths
    #[cfg(target_os = "windows")]
    {
        PathBuf::from(r"C:\ProgramData\NoGap\policies.yaml")
    }
    
    #[cfg(target_os = "linux")]
    {
        PathBuf::from("/etc/nogap/policies.yaml")
    }
    
    #[cfg(not(any(target_os = "windows", target_os = "linux")))]
    {
        PathBuf::from("./policies.yaml")
    }
}

/// Computes the SHA-256 hash of a file
///
/// # Arguments
/// * `path` - Path to the file to hash
///
/// # Returns
/// * `Result<String, PolicyError>` - Hex-encoded SHA-256 hash or error
fn compute_file_hash(path: &Path) -> Result<String, PolicyError> {
    let data = std::fs::read(path)?;
    let mut hasher = Sha256::new();
    hasher.update(&data);
    let hash = hasher.finalize();
    Ok(hex::encode(hash))
}

/// Verifies the integrity of a YAML policy file using its .sha256 file
///
/// # Arguments
/// * `yaml_path` - Path to the YAML policy file
///
/// # Returns
/// * `Result<(), PolicyError>` - Ok if integrity check passes, error otherwise
///
/// # Security
/// This function:
/// 1. Computes SHA-256 hash of the YAML file
/// 2. Reads the expected hash from the accompanying .sha256 file
/// 3. Compares hashes (case-insensitive, trimmed)
/// 4. Rejects loading if hashes differ
pub fn verify_policy_integrity(yaml_path: &Path) -> Result<(), PolicyError> {
    // Compute current hash of YAML file
    let computed_hash = compute_file_hash(yaml_path)?;

    // Construct path to .sha256 file
    let mut hash_file_path = yaml_path.to_path_buf();
    let mut extension = hash_file_path
        .extension()
        .unwrap_or_default()
        .to_os_string();
    extension.push(".sha256");
    hash_file_path.set_extension(extension);

    // Read expected hash from .sha256 file
    let expected_hash = std::fs::read_to_string(&hash_file_path).map_err(|e| {
        PolicyError::IntegrityCheckFailed(format!(
            "Failed to read hash file {}: {}",
            hash_file_path.display(),
            e
        ))
    })?;

    // Compare hashes (case-insensitive, trimmed)
    let expected_hash = expected_hash.trim().to_lowercase();
    let computed_hash = computed_hash.trim().to_lowercase();

    if expected_hash != computed_hash {
        return Err(PolicyError::IntegrityCheckFailed(format!(
            "Hash mismatch for {}: expected {}, got {}",
            yaml_path.display(),
            expected_hash,
            computed_hash
        )));
    }

    Ok(())
}

/// Generates a .sha256 file for a YAML policy file
///
/// # Arguments
/// * `yaml_path` - Path to the YAML policy file
///
/// # Returns
/// * `Result<PathBuf, PolicyError>` - Path to the created .sha256 file or error
///
/// # Usage
/// This is a utility function for administrators to generate hash files:
/// ```rust,no_run
/// use nogap_core::policy_parser::generate_policy_hash_file;
/// use std::path::Path;
///
/// let hash_file = generate_policy_hash_file(Path::new("policies.yaml")).unwrap();
/// println!("Created hash file: {}", hash_file.display());
/// ```
pub fn generate_policy_hash_file(yaml_path: &Path) -> Result<PathBuf, PolicyError> {
    // Compute hash
    let hash = compute_file_hash(yaml_path)?;

    // Construct path to .sha256 file
    let mut hash_file_path = yaml_path.to_path_buf();
    let mut extension = hash_file_path
        .extension()
        .unwrap_or_default()
        .to_os_string();
    extension.push(".sha256");
    hash_file_path.set_extension(extension);

    // Write hash to file
    std::fs::write(&hash_file_path, format!("{}\n", hash))?;

    Ok(hash_file_path)
}

pub fn load_policy(path: &str) -> Result<Vec<Policy>, PolicyError> {
    let yaml_path = Path::new(path);

    // STEP 1: Verify integrity BEFORE loading
    verify_policy_integrity(yaml_path)?;

    // STEP 2: Load and parse YAML (only if integrity check passed)
    let file = File::open(path)?;
    let reader = BufReader::new(file);
    let policies: Vec<Policy> = serde_yaml::from_reader(reader)?;
    Ok(policies)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use tempfile::TempDir;

    /// Helper: Creates a test policy YAML file
    fn create_test_policy_file(dir: &TempDir, filename: &str, content: &str) -> PathBuf {
        let path = dir.path().join(filename);
        let mut file = File::create(&path).unwrap();
        file.write_all(content.as_bytes()).unwrap();
        path
    }

    /// Helper: Creates a .sha256 hash file
    fn create_hash_file(yaml_path: &Path, hash_content: &str) -> PathBuf {
        let mut hash_path = yaml_path.to_path_buf();
        let mut extension = hash_path.extension().unwrap_or_default().to_os_string();
        extension.push(".sha256");
        hash_path.set_extension(extension);
        std::fs::write(&hash_path, hash_content).unwrap();
        hash_path
    }

    #[test]
    fn test_compute_file_hash() {
        let dir = TempDir::new().unwrap();
        let test_file = create_test_policy_file(&dir, "test.yaml", "test content");

        let hash = compute_file_hash(&test_file).unwrap();

        // SHA-256 of "test content" is known
        assert_eq!(hash.len(), 64); // SHA-256 produces 64 hex characters
        assert!(hash.chars().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn test_generate_policy_hash_file() {
        let dir = TempDir::new().unwrap();
        let yaml_content = "---\n- id: test\n  name: Test Policy\n";
        let yaml_file = create_test_policy_file(&dir, "policy.yaml", yaml_content);

        let hash_file = generate_policy_hash_file(&yaml_file).unwrap();

        // Verify hash file was created
        assert!(hash_file.exists());
        assert_eq!(hash_file.extension().unwrap(), "sha256");

        // Verify hash file contains valid hash
        let hash_content = std::fs::read_to_string(&hash_file).unwrap();
        assert_eq!(hash_content.trim().len(), 64);
    }

    #[test]
    fn test_verify_policy_integrity_success() {
        let dir = TempDir::new().unwrap();
        let yaml_content = "---\n- id: test\n  name: Test Policy\n";
        let yaml_file = create_test_policy_file(&dir, "policy.yaml", yaml_content);

        // Generate valid hash file
        generate_policy_hash_file(&yaml_file).unwrap();

        // Verify integrity should pass
        let result = verify_policy_integrity(&yaml_file);
        assert!(result.is_ok());
    }

    #[test]
    fn test_verify_policy_integrity_hash_mismatch() {
        let dir = TempDir::new().unwrap();
        let yaml_content = "---\n- id: test\n  name: Test Policy\n";
        let yaml_file = create_test_policy_file(&dir, "policy.yaml", yaml_content);

        // Create hash file with WRONG hash
        create_hash_file(&yaml_file, "0000000000000000000000000000000000000000000000000000000000000000");

        // Verify integrity should FAIL
        let result = verify_policy_integrity(&yaml_file);
        assert!(result.is_err());

        match result {
            Err(PolicyError::IntegrityCheckFailed(msg)) => {
                assert!(msg.contains("Hash mismatch"));
            }
            _ => panic!("Expected IntegrityCheckFailed error"),
        }
    }

    #[test]
    fn test_verify_policy_integrity_missing_hash_file() {
        let dir = TempDir::new().unwrap();
        let yaml_content = "---\n- id: test\n  name: Test Policy\n";
        let yaml_file = create_test_policy_file(&dir, "policy.yaml", yaml_content);

        // Do NOT create hash file

        // Verify integrity should FAIL (hash file not found)
        let result = verify_policy_integrity(&yaml_file);
        assert!(result.is_err());

        match result {
            Err(PolicyError::IntegrityCheckFailed(msg)) => {
                assert!(msg.contains("Failed to read hash file"));
            }
            _ => panic!("Expected IntegrityCheckFailed error"),
        }
    }

    #[test]
    fn test_load_policy_with_integrity_check() {
        let dir = TempDir::new().unwrap();
        
        // Create valid policy YAML with minimal required fields
        let yaml_content = r#"---
- id: test_policy
  title: Test Policy
  description: Test policy for integrity verification
  platform: windows
  check_type: file_exists
  target_path: C:\test\file.txt
"#;
        let yaml_file = create_test_policy_file(&dir, "policy.yaml", yaml_content);

        // Generate valid hash
        generate_policy_hash_file(&yaml_file).unwrap();

        // Load policy should succeed
        let result = load_policy(yaml_file.to_str().unwrap());
        assert!(result.is_ok(), "Failed to load policy: {:?}", result.err());

        let policies = result.unwrap();
        assert_eq!(policies.len(), 1);
        assert_eq!(policies[0].id, "test_policy");
    }

    #[test]
    fn test_load_policy_fails_on_tampered_file() {
        let dir = TempDir::new().unwrap();
        
        // Create valid policy YAML with minimal required fields
        let yaml_content = r#"---
- id: test_policy
  title: Original Content
  description: Original description
  platform: windows
  check_type: file_exists
  target_path: C:\test\file.txt
"#;
        let yaml_file = create_test_policy_file(&dir, "policy.yaml", yaml_content);

        // Generate hash for original content
        generate_policy_hash_file(&yaml_file).unwrap();

        // TAMPER: Modify the file
        let tampered_content = yaml_content.replace("Original Content", "TAMPERED CONTENT");
        std::fs::write(&yaml_file, tampered_content).unwrap();

        // Load policy should FAIL due to hash mismatch
        let result = load_policy(yaml_file.to_str().unwrap());
        assert!(result.is_err());

        match result {
            Err(PolicyError::IntegrityCheckFailed(msg)) => {
                assert!(msg.contains("Hash mismatch"));
            }
            _ => panic!("Expected IntegrityCheckFailed error"),
        }
    }

    #[test]
    fn test_hash_comparison_is_case_insensitive() {
        let dir = TempDir::new().unwrap();
        let yaml_content = "test";
        let yaml_file = create_test_policy_file(&dir, "test.yaml", yaml_content);

        // Compute actual hash
        let actual_hash = compute_file_hash(&yaml_file).unwrap();

        // Create hash file with UPPERCASE hash
        create_hash_file(&yaml_file, &actual_hash.to_uppercase());

        // Verify should succeed (case-insensitive comparison)
        let result = verify_policy_integrity(&yaml_file);
        assert!(result.is_ok());
    }
}
