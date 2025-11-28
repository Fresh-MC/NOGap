//! Remediation session tracking for Stage 8
//!
//! This module tracks remediation sessions to link them with rollback operations,
//! providing a complete audit trail of remediate → rollback workflows.

use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::SystemTime;

/// Remediation session status
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum RemediationStatus {
    /// All policies remediated successfully
    Success,
    /// Some policies succeeded, some failed
    Partial,
    /// All policies failed or remediation error
    Error,
}

/// A single remediation session
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RemediationSession {
    /// Unique session ID (e.g., "remediation-1234567890")
    pub session_id: String,
    /// ISO 8601 timestamp when remediation started
    pub timestamp: String,
    /// Target machine identifier (hostname, IP, or "local")
    pub target_machine: String,
    /// List of policy IDs affected by this remediation
    pub affected_policies: Vec<String>,
    /// Overall remediation status
    pub status: RemediationStatus,
    /// Number of policies successfully remediated
    pub success_count: usize,
    /// Number of policies that failed
    pub failure_count: usize,
    /// Whether a rollback ticket has been created for this session
    pub has_rollback_ticket: bool,
    /// Rollback ticket ID if one exists
    pub rollback_ticket_id: Option<String>,
}

impl RemediationSession {
    /// Create a new remediation session
    pub fn new(affected_policies: Vec<String>, success_count: usize, failure_count: usize) -> Self {
        let session_id = format!("remediation-{}", chrono::Utc::now().timestamp_millis());
        let timestamp = chrono::Utc::now().to_rfc3339();
        
        let status = if failure_count == 0 {
            RemediationStatus::Success
        } else if success_count > 0 {
            RemediationStatus::Partial
        } else {
            RemediationStatus::Error
        };

        // Get hostname or default to "local"
        let target_machine = hostname::get()
            .ok()
            .and_then(|h| h.to_str().map(|s| s.to_string()))
            .unwrap_or_else(|| "local".to_string());

        Self {
            session_id,
            timestamp,
            target_machine,
            affected_policies,
            status,
            success_count,
            failure_count,
            has_rollback_ticket: false,
            rollback_ticket_id: None,
        }
    }

    /// Check if this session can be rolled back
    pub fn can_rollback(&self) -> bool {
        // Can rollback if at least one policy was successfully remediated
        // and no rollback ticket has been created yet
        self.success_count > 0 && !self.has_rollback_ticket
    }

    /// Mark that a rollback ticket has been created for this session
    pub fn set_rollback_ticket(&mut self, ticket_id: String) {
        self.has_rollback_ticket = true;
        self.rollback_ticket_id = Some(ticket_id);
    }
}

/// Manager for remediation sessions
#[derive(Debug, Clone)]
pub struct RemediationSessionManager {
    sessions: Arc<Mutex<HashMap<String, RemediationSession>>>,
    last_session_id: Arc<Mutex<Option<String>>>,
}

impl RemediationSessionManager {
    /// Create a new session manager
    pub fn new() -> Self {
        Self {
            sessions: Arc::new(Mutex::new(HashMap::new())),
            last_session_id: Arc::new(Mutex::new(None)),
        }
    }

    /// Record a new remediation session
    pub fn record_session(&self, session: RemediationSession) -> Result<String, String> {
        let session_id = session.session_id.clone();
        
        println!("[INFO][remediation-session] Recording session: {}", session_id);
        println!("[INFO][remediation-session] Affected policies: {}", session.affected_policies.len());
        println!("[INFO][remediation-session] Status: {:?}, success: {}, failures: {}", 
            session.status, session.success_count, session.failure_count);

        let mut sessions = self.sessions.lock()
            .map_err(|_| "Failed to acquire session lock")?;
        
        sessions.insert(session_id.clone(), session);

        // Update last session
        let mut last = self.last_session_id.lock()
            .map_err(|_| "Failed to acquire last session lock")?;
        *last = Some(session_id.clone());

        println!("[INFO][remediation-session] Session recorded successfully");
        
        Ok(session_id)
    }

    /// Get the last remediation session
    pub fn get_last_session(&self) -> Result<Option<RemediationSession>, String> {
        let last_id = self.last_session_id.lock()
            .map_err(|_| "Failed to acquire last session lock")?;
        
        if let Some(session_id) = last_id.as_ref() {
            let sessions = self.sessions.lock()
                .map_err(|_| "Failed to acquire session lock")?;
            
            Ok(sessions.get(session_id).cloned())
        } else {
            Ok(None)
        }
    }

    /// Get a specific session by ID
    pub fn get_session(&self, session_id: &str) -> Result<Option<RemediationSession>, String> {
        let sessions = self.sessions.lock()
            .map_err(|_| "Failed to acquire session lock")?;
        
        Ok(sessions.get(session_id).cloned())
    }

    /// Get all remediation sessions (most recent first)
    pub fn get_all_sessions(&self) -> Result<Vec<RemediationSession>, String> {
        let sessions = self.sessions.lock()
            .map_err(|_| "Failed to acquire session lock")?;
        
        let mut session_list: Vec<RemediationSession> = sessions.values().cloned().collect();
        
        // Sort by timestamp (most recent first)
        session_list.sort_by(|a, b| b.timestamp.cmp(&a.timestamp));
        
        Ok(session_list)
    }

    /// Mark a session as having a rollback ticket
    pub fn link_rollback_ticket(&self, session_id: &str, ticket_id: String) -> Result<(), String> {
        let mut sessions = self.sessions.lock()
            .map_err(|_| "Failed to acquire session lock")?;
        
        if let Some(session) = sessions.get_mut(session_id) {
            session.set_rollback_ticket(ticket_id.clone());
            println!("[INFO][remediation-session] Linked ticket {} to session {}", ticket_id, session_id);
            Ok(())
        } else {
            Err(format!("Session {} not found", session_id))
        }
    }

    /// Cleanup old sessions (older than 7 days)
    pub fn cleanup_old_sessions(&self) -> Result<usize, String> {
        let mut sessions = self.sessions.lock()
            .map_err(|_| "Failed to acquire session lock")?;
        
        let now = SystemTime::now();
        let seven_days_ago = now - std::time::Duration::from_secs(7 * 24 * 60 * 60);
        
        let initial_count = sessions.len();
        
        sessions.retain(|_, session| {
            // Parse timestamp and check age
            if let Ok(session_time) = chrono::DateTime::parse_from_rfc3339(&session.timestamp) {
                let session_system_time: SystemTime = session_time.into();
                session_system_time > seven_days_ago
            } else {
                // Keep sessions with invalid timestamps (shouldn't happen)
                true
            }
        });
        
        let removed_count = initial_count - sessions.len();
        
        if removed_count > 0 {
            println!("[INFO][remediation-session] Cleaned up {} old sessions", removed_count);
        }
        
        Ok(removed_count)
    }
}

impl Default for RemediationSessionManager {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_create_session() {
        let policies = vec!["POL001".to_string(), "POL002".to_string()];
        let session = RemediationSession::new(policies.clone(), 2, 0);

        assert_eq!(session.affected_policies, policies);
        assert_eq!(session.success_count, 2);
        assert_eq!(session.failure_count, 0);
        assert_eq!(session.status, RemediationStatus::Success);
        assert_eq!(session.can_rollback(), true);
        assert_eq!(session.has_rollback_ticket, false);
    }

    #[test]
    fn test_session_status() {
        // All success
        let session1 = RemediationSession::new(vec!["P1".to_string()], 1, 0);
        assert_eq!(session1.status, RemediationStatus::Success);

        // Partial success
        let session2 = RemediationSession::new(vec!["P1".to_string(), "P2".to_string()], 1, 1);
        assert_eq!(session2.status, RemediationStatus::Partial);

        // All failed
        let session3 = RemediationSession::new(vec!["P1".to_string()], 0, 1);
        assert_eq!(session3.status, RemediationStatus::Error);
    }

    #[test]
    fn test_can_rollback() {
        // Can rollback if success_count > 0 and no ticket
        let mut session = RemediationSession::new(vec!["P1".to_string()], 1, 0);
        assert_eq!(session.can_rollback(), true);

        // Cannot rollback after ticket created
        session.set_rollback_ticket("ticket-123".to_string());
        assert_eq!(session.can_rollback(), false);

        // Cannot rollback if no successes
        let session2 = RemediationSession::new(vec!["P1".to_string()], 0, 1);
        assert_eq!(session2.can_rollback(), false);
    }

    #[test]
    fn test_session_manager() {
        let manager = RemediationSessionManager::new();

        // Record session
        let session = RemediationSession::new(vec!["P1".to_string()], 1, 0);
        let session_id = session.session_id.clone();
        manager.record_session(session).unwrap();

        // Get last session
        let last = manager.get_last_session().unwrap();
        assert!(last.is_some());
        assert_eq!(last.unwrap().session_id, session_id);

        // Get specific session
        let retrieved = manager.get_session(&session_id).unwrap();
        assert!(retrieved.is_some());

        // Get all sessions
        let all = manager.get_all_sessions().unwrap();
        assert_eq!(all.len(), 1);
    }

    #[test]
    fn test_link_rollback_ticket() {
        let manager = RemediationSessionManager::new();
        
        let session = RemediationSession::new(vec!["P1".to_string()], 1, 0);
        let session_id = session.session_id.clone();
        manager.record_session(session).unwrap();

        // Link ticket
        manager.link_rollback_ticket(&session_id, "ticket-456".to_string()).unwrap();

        // Verify link
        let session = manager.get_session(&session_id).unwrap().unwrap();
        assert_eq!(session.has_rollback_ticket, true);
        assert_eq!(session.rollback_ticket_id, Some("ticket-456".to_string()));
        assert_eq!(session.can_rollback(), false);
    }
}
