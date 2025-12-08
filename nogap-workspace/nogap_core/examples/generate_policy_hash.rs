/// Example: Generate .sha256 hash files for YAML policy files
///
/// Usage:
///   cargo run --example generate_policy_hash <path-to-policy.yaml>
///
/// Example:
///   cargo run --example generate_policy_hash policies.yaml

use nogap_core::policy_parser::generate_policy_hash_file;
use std::env;
use std::path::Path;
use std::process;

fn main() {
    let args: Vec<String> = env::args().collect();

    if args.len() < 2 {
        eprintln!("Usage: {} <path-to-policy.yaml>", args[0]);
        eprintln!("\nExample:");
        eprintln!("  cargo run --example generate_policy_hash policies.yaml");
        eprintln!("  cargo run --example generate_policy_hash ../nogap_dashboard/src-tauri/assets/policies.yaml");
        process::exit(1);
    }

    let yaml_path = Path::new(&args[1]);

    if !yaml_path.exists() {
        eprintln!("❌ Error: File not found: {}", yaml_path.display());
        process::exit(1);
    }

    println!("📄 Generating SHA-256 hash for: {}", yaml_path.display());

    match generate_policy_hash_file(yaml_path) {
        Ok(hash_file) => {
            println!("✅ Successfully created hash file: {}", hash_file.display());
            
            // Read and display the hash
            if let Ok(hash) = std::fs::read_to_string(&hash_file) {
                println!("🔒 SHA-256: {}", hash.trim());
            }
        }
        Err(e) => {
            eprintln!("❌ Error generating hash file: {}", e);
            process::exit(1);
        }
    }
}
