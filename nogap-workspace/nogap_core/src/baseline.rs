use serde_json::Value;
use std::collections::HashMap;
use std::path::Path;
use std::fs;

/// Load baseline default rollback states from baseline_defaults.yaml
///
/// This function reads the baseline defaults YAML file from platform-specific
/// absolute paths first, then falls back to relative paths if not found.
///
/// # Platform-specific paths (tried in order):
/// - Windows: `C:\ProgramData\NoGap\baseline_defaults.yaml`
/// - Linux: `/etc/nogap/baseline_defaults.yaml`
/// - Fallback: `./baseline_defaults.yaml` (current directory)
///
/// # Returns
/// * `HashMap<String, Value>` - Map of policy_id to default state as JSON
///
/// # Behavior
/// - If the file does not exist at any location, returns an empty HashMap
/// - If parsing fails, logs a warning and returns an empty HashMap
/// - Policy IDs are normalized: trimmed and lowercased
/// - Does not panic under any circumstances
///
/// # Example
/// ```no_run
/// use nogap_core::baseline::load_baseline_defaults;
///
/// let defaults = load_baseline_defaults();
/// if let Some(state) = defaults.get("registry_disable_autorun") {
///     println!("Found default state: {:?}", state);
/// }
/// ```
pub fn load_baseline_defaults() -> HashMap<String, Value> {
    // Platform-specific absolute paths
    #[cfg(target_os = "windows")]
    let absolute_path = Path::new(r"C:\ProgramData\NoGap\baseline_defaults.yaml");
    
    #[cfg(target_os = "linux")]
    let absolute_path = Path::new("/etc/nogap/baseline_defaults.yaml");
    
    #[cfg(not(any(target_os = "windows", target_os = "linux")))]
    let absolute_path = Path::new("/etc/nogap/baseline_defaults.yaml");
    
    // Try absolute path first
    println!("[baseline] Trying absolute path: {}", absolute_path.display());
    if absolute_path.exists() {
        return load_baseline_from_path(absolute_path);
    }
    
    // Fallback to relative path
    println!("[baseline] Absolute path not found, trying relative path...");
    let relative_path = Path::new("baseline_defaults.yaml");
    if relative_path.exists() {
        return load_baseline_from_path(relative_path);
    }
    
    // No file found at any location
    println!("[WARN][baseline] Baseline defaults file not found at any location");
    HashMap::new()
}

/// Internal helper to load baseline defaults from a specific path
fn load_baseline_from_path(path: &Path) -> HashMap<String, Value> {
    println!("[INFO][baseline] Loading baseline defaults from: {}", path.display());
    
    // Check if file exists
    if !path.exists() {
        println!("[WARN][baseline] Baseline defaults file not found: {}", path.display());
        return HashMap::new();
    }

    // Read the file
    let content = match fs::read_to_string(path) {
        Ok(c) => c,
        Err(e) => {
            println!("[WARN][baseline] Failed to read baseline defaults file: {}", e);
            return HashMap::new();
        }
    };

    // Parse YAML
    let yaml_value: serde_yaml::Value = match serde_yaml::from_str(&content) {
        Ok(v) => v,
        Err(e) => {
            println!("[WARN][baseline] Failed to parse baseline defaults YAML: {}", e);
            return HashMap::new();
        }
    };

    // Extract defaults array
    let defaults_array = match yaml_value.get("defaults") {
        Some(serde_yaml::Value::Sequence(arr)) => arr,
        _ => {
            println!("[WARN][baseline] No 'defaults' array found in baseline_defaults.yaml");
            return HashMap::new();
        }
    };

    let mut baseline_map = HashMap::new();

    // Process each default entry
    for entry in defaults_array {
        // Get policy_id
        let policy_id = match entry.get("policy_id") {
            Some(serde_yaml::Value::String(id)) => id,
            _ => {
                println!("[WARN][baseline] Skipping entry without valid policy_id");
                continue;
            }
        };

        // Normalize policy_id: trim and lowercase
        let normalized_id = policy_id.trim().to_lowercase();

        // Get state object
        let state = match entry.get("state") {
            Some(s) => s,
            None => {
                println!("[WARN][baseline] Skipping policy '{}' without state", policy_id);
                continue;
            }
        };

        // Convert YAML state to JSON Value
        let json_state = match yaml_to_json(state) {
            Ok(j) => j,
            Err(e) => {
                println!("[WARN][baseline] Failed to convert state for policy '{}': {}", policy_id, e);
                continue;
            }
        };

        baseline_map.insert(normalized_id, json_state);
    }

    println!("[INFO][baseline] Loaded {} baseline defaults from {}", baseline_map.len(), path.display());
    baseline_map
}

/// Convert serde_yaml::Value to serde_json::Value
///
/// This helper function recursively converts YAML values to JSON values,
/// ensuring compatibility with the snapshot state format.
fn yaml_to_json(yaml: &serde_yaml::Value) -> Result<Value, String> {
    match yaml {
        serde_yaml::Value::Null => Ok(Value::Null),
        serde_yaml::Value::Bool(b) => Ok(Value::Bool(*b)),
        serde_yaml::Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Ok(Value::Number(i.into()))
            } else if let Some(u) = n.as_u64() {
                Ok(Value::Number(u.into()))
            } else if let Some(f) = n.as_f64() {
                serde_json::Number::from_f64(f)
                    .map(Value::Number)
                    .ok_or_else(|| "Invalid float value".to_string())
            } else {
                Err("Invalid number value".to_string())
            }
        }
        serde_yaml::Value::String(s) => Ok(Value::String(s.clone())),
        serde_yaml::Value::Sequence(arr) => {
            let mut json_arr = Vec::new();
            for item in arr {
                json_arr.push(yaml_to_json(item)?);
            }
            Ok(Value::Array(json_arr))
        }
        serde_yaml::Value::Mapping(map) => {
            let mut json_obj = serde_json::Map::new();
            for (k, v) in map {
                let key = match k {
                    serde_yaml::Value::String(s) => s.clone(),
                    _ => return Err("Non-string key in YAML mapping".to_string()),
                };
                json_obj.insert(key, yaml_to_json(v)?);
            }
            Ok(Value::Object(json_obj))
        }
        serde_yaml::Value::Tagged(tagged) => yaml_to_json(&tagged.value),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs::File;
    use std::io::Write;
    use tempfile::TempDir;

    #[test]
    fn test_load_baseline_from_path_file_not_found() {
        let result = load_baseline_from_path(Path::new("/nonexistent/path/baseline_defaults.yaml"));
        assert!(result.is_empty());
    }

    #[test]
    fn test_load_baseline_from_path_success() {
        let temp_dir = TempDir::new().unwrap();
        let yaml_path = temp_dir.path().join("baseline_defaults.yaml");
        
        let yaml_content = r#"
defaults:
  - policy_id: "test_policy_1"
    platform: "windows"
    state:
      registry:
        hive: "HKEY_LOCAL_MACHINE"
        path: "SOFTWARE\\Test"
        key: "TestKey"
        original_value: "1"
        original_exists: true
  - policy_id: "  TEST_POLICY_2  "
    platform: "linux"
    state:
      sysctl:
        parameter: "net.test.value"
        original_value: "0"
"#;

        let mut file = File::create(&yaml_path).unwrap();
        file.write_all(yaml_content.as_bytes()).unwrap();

        let result = load_baseline_from_path(&yaml_path);
        
        assert_eq!(result.len(), 2);
        assert!(result.contains_key("test_policy_1"));
        assert!(result.contains_key("test_policy_2")); // normalized (trimmed, lowercased)
        
        // Verify structure of first entry
        let policy1_state = result.get("test_policy_1").unwrap();
        assert!(policy1_state.is_object());
        assert!(policy1_state.get("registry").is_some());
        
        let registry = policy1_state.get("registry").unwrap();
        assert_eq!(registry.get("hive").unwrap().as_str().unwrap(), "HKEY_LOCAL_MACHINE");
        assert_eq!(registry.get("key").unwrap().as_str().unwrap(), "TestKey");
        assert_eq!(registry.get("original_value").unwrap().as_str().unwrap(), "1");
    }

    #[test]
    fn test_load_baseline_from_path_invalid_yaml() {
        let temp_dir = TempDir::new().unwrap();
        let yaml_path = temp_dir.path().join("invalid.yaml");
        
        let invalid_yaml = "this is not: valid: yaml: content";
        let mut file = File::create(&yaml_path).unwrap();
        file.write_all(invalid_yaml.as_bytes()).unwrap();

        let result = load_baseline_from_path(&yaml_path);
        assert!(result.is_empty());
    }

    #[test]
    fn test_load_baseline_from_path_missing_defaults_key() {
        let temp_dir = TempDir::new().unwrap();
        let yaml_path = temp_dir.path().join("no_defaults.yaml");
        
        let yaml_content = r#"
other_key:
  - policy_id: "test"
"#;
        let mut file = File::create(&yaml_path).unwrap();
        file.write_all(yaml_content.as_bytes()).unwrap();

        let result = load_baseline_from_path(&yaml_path);
        assert!(result.is_empty());
    }

    #[test]
    fn test_yaml_to_json_conversion() {
        let yaml_str = r#"
registry:
  hive: "HKEY_LOCAL_MACHINE"
  key: "TestKey"
  original_value: "123"
  original_exists: true
"#;
        let yaml_value: serde_yaml::Value = serde_yaml::from_str(yaml_str).unwrap();
        let json_value = yaml_to_json(&yaml_value).unwrap();
        
        assert!(json_value.is_object());
        assert!(json_value.get("registry").is_some());
        
        let registry = json_value.get("registry").unwrap();
        assert_eq!(registry.get("hive").unwrap().as_str().unwrap(), "HKEY_LOCAL_MACHINE");
        assert_eq!(registry.get("original_exists").unwrap().as_bool().unwrap(), true);
    }
}
