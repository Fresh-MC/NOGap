/// Debug logging utilities for rollback operations
///
/// Provides simple logging functions that write to both console and file.
/// Log file location: C:\ProgramData\NoGap\rollback_debug.log

use std::fs::OpenOptions;
use std::io::Write;
use chrono::Utc;

const LOG_FILE: &str = r"C:\ProgramData\NoGap\rollback_debug.log";

/// Write a debug message to console and log file
pub fn dbg<T: std::fmt::Display>(msg: T) {
    let timestamp = Utc::now().format("%Y-%m-%d %H:%M:%S%.3f");
    let formatted = format!("[{}] [DEBUG] {}", timestamp, msg);
    
    println!("{}", formatted);
    append_to_log(&formatted);
}

/// Write an info message to console and log file
pub fn info<T: std::fmt::Display>(msg: T) {
    let timestamp = Utc::now().format("%Y-%m-%d %H:%M:%S%.3f");
    let formatted = format!("[{}] [INFO] {}", timestamp, msg);
    
    println!("{}", formatted);
    append_to_log(&formatted);
}

/// Write an error message to console and log file
pub fn error<T: std::fmt::Display>(msg: T) {
    let timestamp = Utc::now().format("%Y-%m-%d %H:%M:%S%.3f");
    let formatted = format!("[{}] [ERROR] {}", timestamp, msg);
    
    eprintln!("{}", formatted);
    append_to_log(&formatted);
}

/// Internal helper to append message to log file
fn append_to_log(msg: &str) {
    // Try to create parent directory if it doesn't exist
    if let Some(parent) = std::path::Path::new(LOG_FILE).parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    
    // Attempt to write to log file (ignore errors to not break main flow)
    if let Ok(mut file) = OpenOptions::new()
        .create(true)
        .append(true)
        .open(LOG_FILE)
    {
        let _ = writeln!(file, "{}", msg);
    }
}

/// Clear the log file (useful at start of new session)
pub fn clear_log() {
    if let Ok(mut file) = OpenOptions::new()
        .create(true)
        .write(true)
        .truncate(true)
        .open(LOG_FILE)
    {
        let _ = writeln!(file, "=== Rollback Debug Log Started ===");
        let _ = writeln!(file, "Timestamp: {}", Utc::now().to_rfc3339());
        let _ = writeln!(file, "");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    
    #[test]
    fn test_logging_functions() {
        // These should not panic
        dbg("Test debug message");
        info("Test info message");
        error("Test error message");
    }
}
