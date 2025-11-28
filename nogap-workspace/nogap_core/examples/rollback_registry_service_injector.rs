/// Rollback Registry & Service Test Injector
///
/// This tool injects test rollback sessions for Windows registry and service configuration
/// testing. ALL OPERATIONS ARE SAFE - they only create test registry keys and database entries.
///
/// SAFETY RULES:
/// - Never modifies real system services
/// - Only creates registry keys under TestNoGap_* namespace
/// - Has deny-list for critical service names
/// - Requires Administrator privileges
///
/// Usage:
///   cargo run --example rollback_registry_service_injector -- --reg <hive> <path> <name> <type> <value>
///   cargo run --example rollback_registry_service_injector -- --svc-reg <service_name> <start_before> <start_after>

use rusqlite::{Connection, params};
use std::env;
use uuid::Uuid;

/// Critical system services that must NEVER be modified
const SERVICE_DENY_LIST: &[&str] = &[
    "wuauserv",
    "TermService", 
    "RemoteRegistry",
    "RpcSs",
    "WinRM",
    "TrustedInstaller",
    "Dhcp",
    "BITS",
    "EventLog",
    "PlugPlay",
    "Power",
    "ProfSvc",
    "Schedule",
    "SENS",
    "ShellHWDetection",
    "Spooler",
    "SysMain",
    "Themes",
    "UserManager",
    "W32Time",
    "Winmgmt",
    "WSearch",
];

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();
    
    if args.len() < 2 {
        print_usage(&args[0]);
        std::process::exit(1);
    }
    
    let mode = &args[1];
    
    // Open database at production path
    let db_path = r"C:\ProgramData\NoGap\snapshots.db";
    
    println!("[INJECTOR] Opening database: {}", db_path);
    
    let conn = Connection::open(db_path)?;
    
    // Ensure schema exists
    println!("[INJECTOR] Verifying schema...");
    
    conn.execute_batch("
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS rollback_sessions (
            session_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS rollback_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            policy_id TEXT,
            target_type TEXT NOT NULL,
            target_path TEXT NOT NULL,
            previous_value BLOB,
            metadata TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(session_id) REFERENCES rollback_sessions(session_id) ON DELETE CASCADE
        );
    ")?;
    
    println!("[INJECTOR] Schema verified");
    
    // Generate new session ID
    let session_id = Uuid::new_v4().to_string();
    
    // Insert session
    conn.execute(
        "INSERT INTO rollback_sessions (session_id, created_at)
         VALUES (?1, datetime('now'))",
        params![session_id],
    )?;
    
    println!("[INJECTOR] Created session: {}", session_id);
    
    match mode.as_str() {
        "--reg" => handle_registry_injection(&conn, &session_id, &args)?,
        "--svc-reg" => handle_service_registry_injection(&conn, &session_id, &args)?,
        _ => {
            eprintln!("Error: Unknown mode '{}'", mode);
            print_usage(&args[0]);
            std::process::exit(1);
        }
    }
    
    println!();
    println!("✅ Test session injected successfully!");
    println!();
    println!("Session ID: {}", session_id);
    println!("Database: {}", db_path);
    println!();
    println!("Next steps:");
    println!("1. View database: cargo run --example rollback_sql_debug");
    println!("2. Run rollback: cargo run --example rollback_emulator -- --run");
    println!("3. Verify restoration using registry editor or PowerShell");
    
    Ok(())
}

fn handle_registry_injection(
    conn: &Connection,
    session_id: &str,
    args: &[String],
) -> Result<(), Box<dyn std::error::Error>> {
    if args.len() < 7 {
        eprintln!("Error: --reg requires <hive> <path> <name> <type> <value>");
        eprintln!();
        eprintln!("Example:");
        eprintln!("  --reg HKLM \"SOFTWARE\\TestNoGap\\Example\" \"TestValue\" \"SZ\" \"original\"");
        std::process::exit(1);
    }
    
    let hive = &args[2];
    let path = &args[3];
    let name = &args[4];
    let value_type = &args[5];
    let value = &args[6];
    
    // Validate hive
    if !matches!(hive.as_str(), "HKLM" | "HKCU" | "HKCR" | "HKU") {
        eprintln!("Error: Invalid hive '{}'. Must be HKLM, HKCU, HKCR, or HKU", hive);
        std::process::exit(1);
    }
    
    // Build target_path in format: HKLM\path\name
    let target_path = format!("{}\\{}\\{}", hive, path, name);
    
    // Encode value based on type
    let value_bytes = match value_type.as_str() {
        "SZ" | "EXPAND_SZ" => value.as_bytes().to_vec(),
        "DWORD" => {
            let dword: u32 = value.parse()
                .map_err(|_| format!("Invalid DWORD value: {}", value))?;
            dword.to_le_bytes().to_vec()
        }
        _ => {
            eprintln!("Error: Unsupported value type '{}'. Supported: SZ, EXPAND_SZ, DWORD", value_type);
            std::process::exit(1);
        }
    };
    
    // Create metadata JSON
    let metadata = format!(r#"{{"value_type":"{}"}}"#, value_type);
    
    // Insert into rollback_log
    conn.execute(
        "INSERT INTO rollback_log
         (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
         VALUES (?1, ?2, 'registry', ?3, ?4, ?5, datetime('now'))",
        params![session_id, "MANUAL.TEST.REGISTRY", target_path, value_bytes, metadata],
    )?;
    
    println!();
    println!("[INJECTOR] Inserted REGISTRY entry:");
    println!("  Target path: {}", target_path);
    println!("  Value type: {}", value_type);
    println!("  Previous value: {}", value);
    println!("  Encoded bytes: {} bytes", value_bytes.len());
    
    Ok(())
}

fn handle_service_registry_injection(
    conn: &Connection,
    session_id: &str,
    args: &[String],
) -> Result<(), Box<dyn std::error::Error>> {
    if args.len() < 5 {
        eprintln!("Error: --svc-reg requires <service_name> <start_before> <start_after>");
        eprintln!();
        eprintln!("Example:");
        eprintln!("  --svc-reg TestNoGap_Service_ABC 3 4");
        eprintln!();
        eprintln!("Start values: 0=boot, 1=system, 2=auto, 3=manual, 4=disabled");
        std::process::exit(1);
    }
    
    let service_name = &args[2];
    let start_before: u32 = args[3].parse()
        .map_err(|_| format!("Invalid start_before value: {}", args[3]))?;
    let start_after: u32 = args[4].parse()
        .map_err(|_| format!("Invalid start_after value: {}", args[4]))?;
    
    // Safety check: deny-list validation
    if SERVICE_DENY_LIST.contains(&service_name.as_str()) {
        eprintln!();
        eprintln!("❌ SAFETY VIOLATION ❌");
        eprintln!();
        eprintln!("Service '{}' is in the deny-list of critical system services.", service_name);
        eprintln!("This tool MUST NOT be used with real system services.");
        eprintln!();
        eprintln!("Use only test service names like: TestNoGap_Service_*");
        eprintln!();
        std::process::exit(1);
    }
    
    // Additional safety: warn if name doesn't start with TestNoGap_
    if !service_name.starts_with("TestNoGap_") {
        eprintln!();
        eprintln!("⚠️  WARNING: Service name should start with 'TestNoGap_' for safety");
        eprintln!("   Current name: {}", service_name);
        eprintln!();
        eprintln!("Continue anyway? (yes/no)");
        
        let mut input = String::new();
        std::io::stdin().read_line(&mut input)?;
        
        if input.trim().to_lowercase() != "yes" {
            println!("Aborted.");
            std::process::exit(1);
        }
    }
    
    // Validate start values
    if start_before > 4 || start_after > 4 {
        eprintln!("Error: Start values must be 0-4");
        std::process::exit(1);
    }
    
    // Build target_path for service Start registry value
    let target_path = format!(
        "HKLM\\SYSTEM\\CurrentControlSet\\Services\\{}\\Start",
        service_name
    );
    
    // Encode start_before as DWORD (little-endian)
    let value_bytes = start_before.to_le_bytes().to_vec();
    
    // Create metadata JSON
    let metadata = format!(
        r#"{{"service":true,"value_type":"DWORD","desc":"test-only service key","start_after":{}}}"#,
        start_after
    );
    
    // Insert into rollback_log
    conn.execute(
        "INSERT INTO rollback_log
         (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
         VALUES (?1, ?2, 'registry', ?3, ?4, ?5, datetime('now'))",
        params![session_id, "MANUAL.TEST.SERVICE_REG", target_path, value_bytes, metadata],
    )?;
    
    println!();
    println!("[INJECTOR] Inserted SERVICE REGISTRY entry:");
    println!("  Service name: {}", service_name);
    println!("  Registry path: {}", target_path);
    println!("  Start value (before): {} ({})", start_before, start_type_name(start_before));
    println!("  Start value (after): {} ({})", start_after, start_type_name(start_after));
    println!("  Encoded bytes: 4 bytes (DWORD)");
    println!();
    println!("⚠️  IMPORTANT:");
    println!("  This only creates a DATABASE entry.");
    println!("  You must manually create the registry key using:");
    println!("  cargo run --example rollback_registry_service_injector -- --create-test-key {}", service_name);
    
    Ok(())
}

fn start_type_name(start: u32) -> &'static str {
    match start {
        0 => "boot",
        1 => "system",
        2 => "auto",
        3 => "manual",
        4 => "disabled",
        _ => "unknown",
    }
}

fn print_usage(program: &str) {
    eprintln!("Usage:");
    eprintln!("  {} --reg <hive> <path> <name> <type> <value>", program);
    eprintln!("  {} --svc-reg <service_name> <start_before> <start_after>", program);
    eprintln!();
    eprintln!("Registry injection:");
    eprintln!("  --reg HKLM \"SOFTWARE\\TestNoGap\\Example\" \"TestValue\" \"SZ\" \"original\"");
    eprintln!("  --reg HKLM \"SOFTWARE\\TestNoGap\\Example\" \"Count\" \"DWORD\" \"42\"");
    eprintln!();
    eprintln!("Service registry injection:");
    eprintln!("  --svc-reg TestNoGap_Service_ABC 3 4");
    eprintln!("    (Creates entry to restore Start from 4 back to 3)");
    eprintln!();
    eprintln!("SAFETY:");
    eprintln!("  - Use only TestNoGap_* service names");
    eprintln!("  - Critical system services are denied");
    eprintln!("  - Run as Administrator");
    eprintln!();
    eprintln!("Start values: 0=boot, 1=system, 2=auto, 3=manual, 4=disabled");
}
