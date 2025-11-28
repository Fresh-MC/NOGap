// Simple test to verify baseline_defaults.yaml loads from absolute path
use nogap_core::baseline;

fn main() {
    println!("Testing baseline_defaults.yaml loading from absolute path...\n");
    
    let defaults = baseline::load_baseline_defaults();
    
    println!("\nLoaded {} baseline defaults", defaults.len());
    
    for (policy_id, state) in defaults.iter() {
        println!("\nPolicy ID: {}", policy_id);
        println!("State: {}", serde_json::to_string_pretty(&state).unwrap());
    }
    
    if defaults.is_empty() {
        println!("\n⚠️  No baseline defaults loaded!");
        println!("Expected path: C:\\ProgramData\\NoGap\\baseline_defaults.yaml");
    } else {
        println!("\n✅ Successfully loaded baseline defaults from absolute path!");
    }
}
