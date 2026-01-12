// NoGap Dashboard - Windows Service Audit/Remediation Module
// Uses PowerShell for proper Status and StartType detection

#[cfg(target_os = "windows")]
use crate::utils;

/// Service state from PowerShell Get-Service
#[derive(Debug, Clone)]
pub struct ServiceState {
    pub exists: bool,
    pub status: Option<String>,      // Running, Stopped, etc.
    pub start_type: Option<String>,  // Automatic, Manual, Disabled
}

/// Get service state using PowerShell
/// Returns ServiceState with exists=false if service doesn't exist
#[cfg(target_os = "windows")]
pub fn get_service_state(service_name: &str) -> Result<ServiceState, String> {
    // PowerShell command to get service Status and StartType
    // Uses -ErrorAction SilentlyContinue to handle missing services gracefully
    let ps_command = format!(
        "$svc = Get-Service -Name '{}' -ErrorAction SilentlyContinue; \
         if ($svc) {{ \
             $svc | Select-Object Status, StartType | ConvertTo-Json -Compress \
         }} else {{ \
             Write-Output 'NOT_FOUND' \
         }}",
        service_name
    );

    let output = utils::run_command_safe(
        "powershell",
        &["-NoProfile", "-NonInteractive", "-Command", &ps_command],
    )
    .map_err(|e| format!("Failed to execute PowerShell: {}", e))?;

    let stdout = String::from_utf8_lossy(&output.stdout).trim().to_string();
    let stderr = String::from_utf8_lossy(&output.stderr);

    log::debug!(
        "[SERVICE] Get-Service output for {}: stdout='{}', stderr='{}'",
        service_name,
        stdout,
        stderr
    );

    // Check if service doesn't exist
    if stdout == "NOT_FOUND" || stdout.is_empty() {
        return Ok(ServiceState {
            exists: false,
            status: None,
            start_type: None,
        });
    }

    // Parse JSON output
    // Expected format: {"Status":4,"StartType":2} (numeric enum values)
    // or {"Status":"Running","StartType":"Automatic"} (string values)
    if let Ok(json) = serde_json::from_str::<serde_json::Value>(&stdout) {
        let status = parse_service_status(&json["Status"]);
        let start_type = parse_service_start_type(&json["StartType"]);

        Ok(ServiceState {
            exists: true,
            status: Some(status),
            start_type: Some(start_type),
        })
    } else {
        // Fallback: try to parse non-JSON output
        log::warn!(
            "[SERVICE] Failed to parse JSON output for {}: {}",
            service_name,
            stdout
        );
        Err(format!(
            "Failed to parse service state for {}: {}",
            service_name, stdout
        ))
    }
}

/// Parse Status value from PowerShell (handles both numeric and string)
fn parse_service_status(value: &serde_json::Value) -> String {
    match value {
        serde_json::Value::Number(n) => {
            // ServiceControllerStatus enum values
            match n.as_u64() {
                Some(1) => "Stopped".to_string(),
                Some(2) => "StartPending".to_string(),
                Some(3) => "StopPending".to_string(),
                Some(4) => "Running".to_string(),
                Some(5) => "ContinuePending".to_string(),
                Some(6) => "PausePending".to_string(),
                Some(7) => "Paused".to_string(),
                _ => format!("Unknown({})", n),
            }
        }
        serde_json::Value::String(s) => s.clone(),
        _ => "Unknown".to_string(),
    }
}

/// Parse StartType value from PowerShell (handles both numeric and string)
fn parse_service_start_type(value: &serde_json::Value) -> String {
    match value {
        serde_json::Value::Number(n) => {
            // ServiceStartMode enum values
            match n.as_u64() {
                Some(0) => "Boot".to_string(),
                Some(1) => "System".to_string(),
                Some(2) => "Automatic".to_string(),
                Some(3) => "Manual".to_string(),
                Some(4) => "Disabled".to_string(),
                _ => format!("Unknown({})", n),
            }
        }
        serde_json::Value::String(s) => s.clone(),
        _ => "Unknown".to_string(),
    }
}

/// Map expected_state string to Status and StartType requirements
/// Returns (expected_status, expected_start_type)
pub fn parse_expected_service_state(expected: &str) -> (Option<&'static str>, Option<&'static str>) {
    match expected.to_lowercase().as_str() {
        "stopped_disabled" => (Some("Stopped"), Some("Disabled")),
        "running" => (Some("Running"), Some("Automatic")),
        "running_manual" => (Some("Running"), Some("Manual")),
        "running_automatic" => (Some("Running"), Some("Automatic")),
        "stopped" => (Some("Stopped"), None),
        "disabled" => (None, Some("Disabled")),
        "manual" => (None, Some("Manual")),
        "automatic" => (None, Some("Automatic")),
        _ => (None, None),
    }
}

/// Check if service state matches expected state
pub fn is_service_compliant(state: &ServiceState, expected: &str) -> bool {
    // Missing service is COMPLIANT (can't run if doesn't exist)
    if !state.exists {
        return true;
    }

    let (expected_status, expected_start_type) = parse_expected_service_state(expected);

    let status_ok = match expected_status {
        Some(exp) => state
            .status
            .as_ref()
            .map(|s| s.eq_ignore_ascii_case(exp))
            .unwrap_or(false),
        None => true, // No status requirement
    };

    let start_type_ok = match expected_start_type {
        Some(exp) => state
            .start_type
            .as_ref()
            .map(|s| s.eq_ignore_ascii_case(exp))
            .unwrap_or(false),
        None => true, // No start type requirement
    };

    status_ok && start_type_ok
}

/// Stop a service using PowerShell
#[cfg(target_os = "windows")]
pub fn stop_service(service_name: &str) -> Result<(), String> {
    let ps_command = format!(
        "Stop-Service -Name '{}' -Force -ErrorAction Stop",
        service_name
    );

    let output = utils::run_command_safe(
        "powershell",
        &["-NoProfile", "-NonInteractive", "-Command", &ps_command],
    )
    .map_err(|e| format!("Failed to stop service {}: {}", service_name, e))?;

    if output.status.success() {
        log::info!("[SERVICE] Successfully stopped service {}", service_name);
        Ok(())
    } else {
        let stderr = String::from_utf8_lossy(&output.stderr);
        // Service may already be stopped - that's ok
        if stderr.contains("already been stopped") || stderr.contains("not running") {
            log::info!("[SERVICE] Service {} already stopped", service_name);
            Ok(())
        } else {
            Err(format!(
                "Failed to stop service {}: {}",
                service_name, stderr
            ))
        }
    }
}

/// Start a service using PowerShell
#[cfg(target_os = "windows")]
pub fn start_service(service_name: &str) -> Result<(), String> {
    let ps_command = format!(
        "Start-Service -Name '{}' -ErrorAction Stop",
        service_name
    );

    let output = utils::run_command_safe(
        "powershell",
        &["-NoProfile", "-NonInteractive", "-Command", &ps_command],
    )
    .map_err(|e| format!("Failed to start service {}: {}", service_name, e))?;

    if output.status.success() {
        log::info!("[SERVICE] Successfully started service {}", service_name);
        Ok(())
    } else {
        let stderr = String::from_utf8_lossy(&output.stderr);
        Err(format!(
            "Failed to start service {}: {}",
            service_name, stderr
        ))
    }
}

/// Set service StartType using PowerShell
#[cfg(target_os = "windows")]
pub fn set_service_start_type(service_name: &str, start_type: &str) -> Result<(), String> {
    // Map our values to PowerShell Set-Service -StartupType values
    let ps_start_type = match start_type.to_lowercase().as_str() {
        "automatic" => "Automatic",
        "manual" => "Manual",
        "disabled" => "Disabled",
        "boot" => "Boot",
        "system" => "System",
        _ => return Err(format!("Invalid start type: {}", start_type)),
    };

    let ps_command = format!(
        "Set-Service -Name '{}' -StartupType {} -ErrorAction Stop",
        service_name, ps_start_type
    );

    let output = utils::run_command_safe(
        "powershell",
        &["-NoProfile", "-NonInteractive", "-Command", &ps_command],
    )
    .map_err(|e| format!("Failed to set service {} start type: {}", service_name, e))?;

    if output.status.success() {
        log::info!(
            "[SERVICE] Successfully set service {} start type to {}",
            service_name,
            start_type
        );
        Ok(())
    } else {
        let stderr = String::from_utf8_lossy(&output.stderr);
        Err(format!(
            "Failed to set service {} start type: {}",
            service_name, stderr
        ))
    }
}

/// Disable a service (stop and set to disabled)
#[cfg(target_os = "windows")]
pub fn disable_service(service_name: &str) -> Result<(), String> {
    // First stop the service (ignore errors if already stopped)
    let _ = stop_service(service_name);

    // Then disable it
    set_service_start_type(service_name, "disabled")
}

/// Restore service state from snapshot
#[cfg(target_os = "windows")]
pub fn restore_service_state(
    service_name: &str,
    previous_status: Option<&str>,
    previous_start_type: Option<&str>,
) -> Result<(), String> {
    // First restore StartType (must do before starting if changing from Disabled)
    if let Some(start_type) = previous_start_type {
        set_service_start_type(service_name, start_type)?;
    }

    // Then restore running state if was running
    if let Some(status) = previous_status {
        if status.eq_ignore_ascii_case("Running") {
            start_service(service_name)?;
        }
    }

    Ok(())
}

#[cfg(not(target_os = "windows"))]
pub fn get_service_state(_service_name: &str) -> Result<ServiceState, String> {
    Err("Service checks only supported on Windows".to_string())
}

#[cfg(not(target_os = "windows"))]
pub fn stop_service(_service_name: &str) -> Result<(), String> {
    Err("Service operations only supported on Windows".to_string())
}

#[cfg(not(target_os = "windows"))]
pub fn start_service(_service_name: &str) -> Result<(), String> {
    Err("Service operations only supported on Windows".to_string())
}

#[cfg(not(target_os = "windows"))]
pub fn set_service_start_type(_service_name: &str, _start_type: &str) -> Result<(), String> {
    Err("Service operations only supported on Windows".to_string())
}

#[cfg(not(target_os = "windows"))]
pub fn disable_service(_service_name: &str) -> Result<(), String> {
    Err("Service operations only supported on Windows".to_string())
}

#[cfg(not(target_os = "windows"))]
pub fn restore_service_state(
    _service_name: &str,
    _previous_status: Option<&str>,
    _previous_start_type: Option<&str>,
) -> Result<(), String> {
    Err("Service operations only supported on Windows".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_parse_expected_service_state() {
        assert_eq!(
            parse_expected_service_state("stopped_disabled"),
            (Some("Stopped"), Some("Disabled"))
        );
        assert_eq!(
            parse_expected_service_state("running"),
            (Some("Running"), Some("Automatic"))
        );
        assert_eq!(
            parse_expected_service_state("running_manual"),
            (Some("Running"), Some("Manual"))
        );
    }

    #[test]
    fn test_is_service_compliant_missing_service() {
        let state = ServiceState {
            exists: false,
            status: None,
            start_type: None,
        };
        // Missing service is always compliant
        assert!(is_service_compliant(&state, "stopped_disabled"));
        assert!(is_service_compliant(&state, "running"));
    }

    #[test]
    fn test_is_service_compliant_stopped_disabled() {
        let state = ServiceState {
            exists: true,
            status: Some("Stopped".to_string()),
            start_type: Some("Disabled".to_string()),
        };
        assert!(is_service_compliant(&state, "stopped_disabled"));
        assert!(!is_service_compliant(&state, "running"));
    }

    #[test]
    fn test_is_service_compliant_running() {
        let state = ServiceState {
            exists: true,
            status: Some("Running".to_string()),
            start_type: Some("Automatic".to_string()),
        };
        assert!(is_service_compliant(&state, "running"));
        assert!(!is_service_compliant(&state, "stopped_disabled"));
    }

    #[test]
    fn test_parse_service_status_numeric() {
        assert_eq!(
            parse_service_status(&serde_json::Value::Number(1.into())),
            "Stopped"
        );
        assert_eq!(
            parse_service_status(&serde_json::Value::Number(4.into())),
            "Running"
        );
    }

    #[test]
    fn test_parse_service_start_type_numeric() {
        assert_eq!(
            parse_service_start_type(&serde_json::Value::Number(2.into())),
            "Automatic"
        );
        assert_eq!(
            parse_service_start_type(&serde_json::Value::Number(4.into())),
            "Disabled"
        );
    }
}
