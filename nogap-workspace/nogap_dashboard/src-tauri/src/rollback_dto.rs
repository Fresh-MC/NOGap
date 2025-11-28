//! Data Transfer Objects (DTOs) for Stage 7 API layer
//!
//! This module defines the serializable DTOs used for the rollback API endpoints,
//! providing a clean separation between internal state and external API contracts.

use serde::{Deserialize, Serialize};

/// Ticket state exposed through the API
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "PascalCase")]
pub enum TicketStateDTO {
    /// Ticket is waiting in queue
    Queued,
    /// Ticket is currently being processed
    Running,
    /// Ticket has completed successfully
    Completed,
    /// Ticket was cancelled by user
    Cancelled,
    /// Ticket encountered an error during execution
    Error,
}

impl From<crate::rollback_state::TicketState> for TicketStateDTO {
    fn from(state: crate::rollback_state::TicketState) -> Self {
        match state {
            crate::rollback_state::TicketState::Queued => TicketStateDTO::Queued,
            crate::rollback_state::TicketState::Running => TicketStateDTO::Running,
            crate::rollback_state::TicketState::Completed => TicketStateDTO::Completed,
            crate::rollback_state::TicketState::Cancelled => TicketStateDTO::Cancelled,
        }
    }
}

/// Progress event severity level
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum EventLevel {
    Info,
    Warn,
    Error,
}

/// Progress event DTO exposed through API
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProgressEventDTO {
    /// ISO 8601 timestamp of the event
    pub timestamp: String,
    /// Event severity level
    pub level: EventLevel,
    /// Event kind/category (e.g., "file_rollback", "registry_rollback")
    pub kind: String,
    /// Human-readable message
    pub message: String,
    /// Additional structured details (item_id, path, etc.)
    pub details: serde_json::Value,
}

impl From<crate::rollback_state::RollbackProgress> for ProgressEventDTO {
    fn from(progress: crate::rollback_state::RollbackProgress) -> Self {
        // Determine level based on status
        let level = match progress.status.as_str() {
            "restored" => EventLevel::Info,
            "failed" => EventLevel::Error,
            "skipped" => EventLevel::Warn,
            _ => EventLevel::Info,
        };

        // Extract kind from status or default to "rollback"
        let kind = if progress.status.contains("file") {
            "file_rollback".to_string()
        } else if progress.status.contains("registry") {
            "registry_rollback".to_string()
        } else {
            "rollback".to_string()
        };

        ProgressEventDTO {
            timestamp: chrono::Utc::now().to_rfc3339(),
            level,
            kind,
            message: progress.message.clone(),
            details: serde_json::json!({
                "item_id": progress.item_id,
                "status": progress.status,
            }),
        }
    }
}

/// Request body for POST /rollback/start
#[derive(Debug, Clone, Deserialize)]
pub struct StartRollbackRequest {
    /// Optional session ID (for future multi-session support)
    #[serde(default)]
    pub session_id: Option<String>,
    /// Whether to use USB-aware rollback with progress streaming
    #[serde(default = "default_resolved_only")]
    pub resolved_only: bool,
}

fn default_resolved_only() -> bool {
    true
}

/// Response for POST /rollback/start
#[derive(Debug, Clone, Serialize)]
pub struct StartRollbackResponse {
    /// Unique ticket ID for this rollback operation
    pub ticket_id: String,
    /// Current ticket state
    pub state: TicketStateDTO,
    /// Queue position (null if immediately running, number if queued)
    pub queue_position: Option<usize>,
    /// Timestamp of ticket creation
    pub timestamp: String,
    /// User-facing message
    pub message: String,
}

/// Response for GET /rollback/status/{ticket_id}
#[derive(Debug, Clone, Serialize)]
pub struct TicketStatusResponse {
    /// Ticket ID
    pub ticket_id: String,
    /// Current ticket state
    pub state: TicketStateDTO,
    /// Queue position (null if not queued, number if queued)
    pub queue_position: Option<usize>,
}

/// Response for GET /rollback/events/{ticket_id}
#[derive(Debug, Clone, Serialize)]
pub struct TicketEventsResponse {
    /// Ticket ID
    pub ticket_id: String,
    /// Array of progress events
    pub events: Vec<ProgressEventDTO>,
}

/// Response for POST /rollback/cancel/{ticket_id}
#[derive(Debug, Clone, Serialize)]
pub struct CancelRollbackResponse {
    /// Ticket ID
    pub ticket_id: String,
    /// Updated ticket state after cancellation
    pub state: TicketStateDTO,
    /// User-facing message
    pub message: String,
}

/// WebSocket event envelope
#[derive(Debug, Clone, Serialize)]
#[serde(tag = "type", rename_all = "kebab-case")]
pub enum RollbackEvent {
    /// Progress update for a ticket
    RollbackProgress {
        ticket_id: String,
        event: ProgressEventDTO,
    },
    /// Ticket completed successfully
    RollbackComplete {
        ticket_id: String,
        restored: usize,
        failed: usize,
    },
    /// Ticket encountered an error
    RollbackError {
        ticket_id: String,
        message: String,
    },
    /// Ticket was cancelled
    RollbackCancelled {
        ticket_id: String,
    },
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_ticket_state_dto_serialization() {
        let state = TicketStateDTO::Queued;
        let json = serde_json::to_string(&state).unwrap();
        assert_eq!(json, "\"Queued\"");
    }

    #[test]
    fn test_event_level_serialization() {
        let level = EventLevel::Info;
        let json = serde_json::to_string(&level).unwrap();
        assert_eq!(json, "\"info\"");
    }

    #[test]
    fn test_start_rollback_request_defaults() {
        let json = r#"{}"#;
        let req: StartRollbackRequest = serde_json::from_str(json).unwrap();
        assert_eq!(req.session_id, None);
        assert_eq!(req.resolved_only, true);
    }

    #[test]
    fn test_progress_event_dto_from_rollback_progress() {
        let progress = crate::rollback_state::RollbackProgress {
            ticket_id: "test-123".to_string(),
            item_id: 42,
            status: "restored".to_string(),
            message: "File restored successfully".to_string(),
        };

        let dto: ProgressEventDTO = progress.into();
        assert_eq!(dto.level, EventLevel::Info);
        assert_eq!(dto.message, "File restored successfully");
    }

    #[test]
    fn test_rollback_event_serialization() {
        let event = RollbackEvent::RollbackComplete {
            ticket_id: "test-123".to_string(),
            restored: 10,
            failed: 2,
        };

        let json = serde_json::to_value(&event).unwrap();
        assert_eq!(json["type"], "rollback-complete");
        assert_eq!(json["ticket_id"], "test-123");
    }
}
