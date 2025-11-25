// Test USB detection for policies.yaml
use std::path::Path;

fn find_config_on_usb() -> Option<std::path::PathBuf> {
    use std::fs;
    
    // Check all drive letters from D: to Z:
    for drive_letter in b'D'..=b'Z' {
        let drive_path = format!("{}:\\", drive_letter as char);
        let config_path = Path::new(&drive_path).join("configs").join("policies.yaml");
        
        println!("Checking: {}", config_path.display());
        
        if config_path.exists() {
            if let Ok(metadata) = fs::metadata(&config_path) {
                println!("  ✓ Found! Size: {} bytes", metadata.len());
                return Some(config_path);
            }
        }
    }
    
    println!("No USB with configs/policies.yaml found");
    None
}

fn main() {
    println!("Testing USB Detection for policies.yaml\n");
    
    match find_config_on_usb() {
        Some(path) => {
            println!("\n✅ SUCCESS: Found policies at: {}", path.display());
        }
        None => {
            println!("\n❌ FAILED: No USB with configs/policies.yaml found");
            println!("   Make sure your USB has this structure:");
            println!("   X:\\configs\\policies.yaml");
        }
    }
}
