//! Stage 8 Remediation Session APIs
//!
//! Endpoints for managing remediation sessions and linking them to rollback operations.

use crate::remediation_session::{RemediationSession, RemediationSessionManager};
use serde::{Deserialize, Serialize};
use tauri::State;

/// Response for GET /remediation/last-session
#[derive(Debug, Clone, Serialize)]
pub struct LastSessionResponse {
    pub session_id: String,
    pub timestamp: String,
    pub affected_policies: Vec<String>,
    pub can_rollback: bool,
    pub status: String,
    pub success_count: usize,
    pub failure_count: usize,
}

/// Response for GET /remediation/sessions
#[derive(Debug, Clone, Serialize)]
pub struct SessionsListResponse {
    pub sessions: Vec<SessionSummary>,
}

#[derive(Debug, Clone, Serialize)]
pub struct SessionSummary {
    pub session_id: String,
    pub timestamp: String,
    pub policy_count: usize,
    pub status: String,
    pub has_rollback_ticket: bool,
    pub rollback_ticket_id: Option<String>,
    pub success_count: usize,
    pub failure_count: usize,
}

/// Response for GET /remediation/session/{id}
#[derive(Debug, Clone, Serialize)]
pub struct SessionDetailResponse {
    pub session_id: String,
    pub timestamp: String,
    pub target_machine: String,
    pub affected_policies: Vec<String>,
    pub status: String,
    pub success_count: usize,
    pub failure_count: usize,
    pub can_rollback: bool,
    pub has_rollback_ticket: bool,
    pub rollback_ticket_id: Option<String>,
}

/// GET /remediation/last-session
///
/// Get the most recent remediation session for this system.
///
/// # Response
/// ```json
/// {
///   "session_id": "remediation-1234567890",
///   "timestamp": "2025-11-27T10:30:00Z",
///   "affected_policies": ["POL001", "POL002"],
///   "can_rollback": true,
///   "status": "success",
///   "success_count": 2,
///   "failure_count": 0
/// }
/// ```
///
/// # Errors
/// - No remediation sessions found
#[tauri::command]
pub async fn api_get_last_remediation_session(
    session_manager: State<'_, RemediationSessionManager>,
) -> Result<LastSessionResponse, String> {
    println!("[INFO][api] GET /remediation/last-session");

    let session = session_manager.get_last_session()?
        .ok_or_else(|| "No remediation sessions found. Please run a remediation first.".to_string())?;

    let can_rollback = session.can_rollback();
    
    Ok(LastSessionResponse {
        session_id: session.session_id,
        timestamp: session.timestamp,
        affected_policies: session.affected_policies,
        can_rollback,
        status: format!("{:?}", session.status).to_lowercase(),
        success_count: session.success_count,
        failure_count: session.failure_count,
    })
}

/// GET /remediation/sessions
///
/// Get all remediation sessions (most recent first).
///
/// # Response
/// ```json
/// {
///   "sessions": [
///     {
///       "session_id": "remediation-1234567890",
///       "timestamp": "2025-11-27T10:30:00Z",
///       "policy_count": 5,
///       "status": "success",
///       "has_rollback_ticket": false,
///       "rollback_ticket_id": null,
///       "success_count": 5,
///       "failure_count": 0
///     }
///   ]
/// }
/// ```
#[tauri::command]
pub async fn api_get_remediation_sessions(
    session_manager: State<'_, RemediationSessionManager>,
) -> Result<SessionsListResponse, String> {
    println!("[INFO][api] GET /remediation/sessions");

    let sessions = session_manager.get_all_sessions()?;

    let summaries: Vec<SessionSummary> = sessions.into_iter().map(|s| {
        SessionSummary {
            session_id: s.session_id,
            timestamp: s.timestamp,
            policy_count: s.affected_policies.len(),
            status: format!("{:?}", s.status).to_lowercase(),
            has_rollback_ticket: s.has_rollback_ticket,
            rollback_ticket_id: s.rollback_ticket_id,
            success_count: s.success_count,
            failure_count: s.failure_count,
        }
    }).collect();

    println!("[INFO][api] Retrieved {} remediation sessions", summaries.len());

    Ok(SessionsListResponse { sessions: summaries })
}

/// GET /remediation/session/{id}
///
/// Get details of a specific remediation session.
///
/// # Response
/// ```json
/// {
///   "session_id": "remediation-1234567890",
///   "timestamp": "2025-11-27T10:30:00Z",
///   "target_machine": "localhost",
///   "affected_policies": ["POL001", "POL002"],
///   "status": "success",
///   "success_count": 2,
///   "failure_count": 0,
///   "can_rollback": true,
///   "has_rollback_ticket": false,
///   "rollback_ticket_id": null
/// }
/// ```
///
/// # Errors
/// - Session not found
#[tauri::command]
pub async fn api_get_remediation_session(
    session_id: String,
    session_manager: State<'_, RemediationSessionManager>,
) -> Result<SessionDetailResponse, String> {
    println!("[INFO][api] GET /remediation/session/{}", session_id);

    let session = session_manager.get_session(&session_id)?
        .ok_or_else(|| format!("Remediation session '{}' not found", session_id))?;

    let can_rollback = session.can_rollback();

    Ok(SessionDetailResponse {
        session_id: session.session_id,
        timestamp: session.timestamp,
        target_machine: session.target_machine,
        affected_policies: session.affected_policies,
        status: format!("{:?}", session.status).to_lowercase(),
        success_count: session.success_count,
        failure_count: session.failure_count,
        can_rollback,
        has_rollback_ticket: session.has_rollback_ticket,
        rollback_ticket_id: session.rollback_ticket_id,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::remediation_session::RemediationSession;

    #[test]
    fn test_last_session_response_serialization() {
        let response = LastSessionResponse {
            session_id: "remediation-123".to_string(),
            timestamp: "2025-11-27T10:30:00Z".to_string(),
            affected_policies: vec!["POL001".to_string()],
            can_rollback: true,
            status: "success".to_string(),
            success_count: 1,
            failure_count: 0,
        };

        let json = serde_json::to_value(&response).unwrap();
        assert_eq!(json["session_id"], "remediation-123");
        assert_eq!(json["can_rollback"], true);
    }

    #[test]
    fn test_session_summary_serialization() {
        let summary = SessionSummary {
            session_id: "remediation-456".to_string(),
            timestamp: "2025-11-27T10:30:00Z".to_string(),
            policy_count: 3,
            status: "partial".to_string(),
            has_rollback_ticket: true,
            rollback_ticket_id: Some("ticket-789".to_string()),
            success_count: 2,
            failure_count: 1,
        };

        let json = serde_json::to_value(&summary).unwrap();
        assert_eq!(json["policy_count"], 3);
        assert_eq!(json["has_rollback_ticket"], true);
    }
}
