//! Stage 7 API layer for rollback queue system
//!
//! This module provides HTTP-style REST API endpoints for the rollback system,
//! exposing DTOs and structured responses for frontend integration.
//!
//! Endpoints:
//! - POST /rollback/start - Start a new rollback operation
//! - GET /rollback/status/{ticket_id} - Get ticket status
//! - GET /rollback/events/{ticket_id} - Get ticket progress events
//! - POST /rollback/cancel/{ticket_id} - Cancel a rollback operation

use crate::rollback_dto::*;
use crate::rollback_state::RollbackStateManager;
use tauri::{AppHandle, Emitter, State};

/// POST /rollback/start
///
/// Start a new rollback operation. If no rollback is running, starts immediately.
/// Otherwise, enqueues the request (up to 3 queued tickets).
///
/// # Request Body
/// ```json
/// {
///   "session_id": "optional-session-id",
///   "resolved_only": true
/// }
/// ```
///
/// # Response
/// ```json
/// {
///   "ticket_id": "rollback-1234567890",
///   "state": "Running" | "Queued",
///   "queue_position": null | 1,
///   "timestamp": "2025-01-15T10:30:00Z",
///   "message": "Rollback started immediately..."
/// }
/// ```
///
/// # Errors
/// - Administrator privileges required (Windows)
/// - Queue full (maximum 3 queued tickets)
#[tauri::command]
pub async fn api_start_rollback(
    request: StartRollbackRequest,
    state: State<'_, RollbackStateManager>,
    app_handle: AppHandle,
) -> Result<StartRollbackResponse, String> {
    println!("[INFO][api] POST /rollback/start (resolved_only={}, session_id={:?})", 
             request.resolved_only, request.session_id);

    // Check Windows admin privileges
    #[cfg(target_os = "windows")]
    {
        use crate::elev_checks::is_elevated;
        let is_admin = is_elevated().unwrap_or(false);
        if !is_admin {
            let err_msg = "Administrator privileges required for rollback operations";
            println!("[ERROR][api] {}", err_msg);
            return Err(err_msg.to_string());
        }
        println!("[INFO][api] Administrator privileges verified");
    }

    // Create or enqueue ticket with session_id
    let (ticket_id, cancel_flag, position) = state.create_ticket(request.session_id.clone()).map_err(|e| {
        println!("[ERROR][api] Failed to create ticket: {}", e);
        e
    })?;

    let timestamp = chrono::Utc::now().to_rfc3339();

    // Determine state and queue_position
    let (ticket_state, queue_position) = if position == 0 {
        println!("[INFO][api] Created ticket {} (starting immediately)", ticket_id);
        (TicketStateDTO::Running, None)
    } else {
        println!("[INFO][api] Created ticket {} (queued at position {})", ticket_id, position);
        (TicketStateDTO::Queued, Some(position))
    };

    // Only spawn worker if position == 0 (immediate start)
    if position == 0 {
        let ticket_id_clone = ticket_id.clone();
        let state_manager = state.inner().clone();
        let app_handle_clone = app_handle.clone();
        let resolved_only = request.resolved_only;

        std::thread::spawn(move || {
            crate::rollback_commands::execute_rollback_worker(
                ticket_id_clone,
                cancel_flag,
                resolved_only,
                state_manager,
                app_handle_clone,
            );
        });
    }

    let message = if position == 0 {
        "Rollback started immediately. Monitor events for progress updates.".to_string()
    } else {
        format!("Rollback queued at position {}. Will auto-start when ready.", position)
    };

    Ok(StartRollbackResponse {
        ticket_id,
        state: ticket_state,
        queue_position,
        timestamp,
        message,
    })
}

/// GET /rollback/status/{ticket_id}
///
/// Get the current status of a rollback ticket.
///
/// # Response
/// ```json
/// {
///   "ticket_id": "rollback-1234567890",
///   "state": "Running" | "Queued" | "Completed" | "Cancelled",
///   "queue_position": null | 2
/// }
/// ```
///
/// # Errors
/// - Ticket not found
#[tauri::command]
pub async fn api_get_ticket_status(
    ticket_id: String,
    state: State<'_, RollbackStateManager>,
) -> Result<TicketStatusResponse, String> {
    println!("[DEBUG][api] GET /rollback/status/{}", ticket_id);

    let ticket_state = state.get_ticket_state(&ticket_id)?;
    let ticket_state_dto: TicketStateDTO = ticket_state.clone().into();

    // Calculate queue position for queued tickets
    let queue_position = if matches!(ticket_state, crate::rollback_state::TicketState::Queued) {
        // In production, expose position directly from RollbackTicket
        // For now, use queue_length as proxy
        let pos = state.queue_length();
        if pos > 0 { Some(pos) } else { None }
    } else {
        None
    };

    Ok(TicketStatusResponse {
        ticket_id,
        state: ticket_state_dto,
        queue_position,
    })
}

/// GET /rollback/events/{ticket_id}
///
/// Get all progress events for a rollback ticket.
/// Events are bounded to 1000 per ticket.
///
/// # Response
/// ```json
/// {
///   "ticket_id": "rollback-1234567890",
///   "events": [
///     {
///       "timestamp": "2025-01-15T10:30:01Z",
///       "level": "info",
///       "kind": "file_rollback",
///       "message": "File restored successfully",
///       "details": { "item_id": 1, "status": "restored" }
///     }
///   ]
/// }
/// ```
///
/// # Errors
/// - Ticket not found
#[tauri::command]
pub async fn api_get_ticket_events(
    ticket_id: String,
    state: State<'_, RollbackStateManager>,
) -> Result<TicketEventsResponse, String> {
    println!("[DEBUG][api] GET /rollback/events/{}", ticket_id);

    let events = state.get_events(&ticket_id)?;
    let event_dtos: Vec<ProgressEventDTO> = events.into_iter().map(|e| e.into()).collect();

    println!("[DEBUG][api] Retrieved {} events for ticket {}", event_dtos.len(), ticket_id);

    Ok(TicketEventsResponse {
        ticket_id,
        events: event_dtos,
    })
}

/// POST /rollback/cancel/{ticket_id}
///
/// Cancel a rollback operation. For queued tickets, removes from queue.
/// For running tickets, sets cancellation flag for cooperative cancellation.
///
/// # Response
/// ```json
/// {
///   "ticket_id": "rollback-1234567890",
///   "state": "Cancelled",
///   "message": "Ticket removed from queue."
/// }
/// ```
///
/// # Errors
/// - Ticket not found
/// - Ticket already completed/cancelled
#[tauri::command]
pub async fn api_cancel_rollback(
    ticket_id: String,
    state: State<'_, RollbackStateManager>,
) -> Result<CancelRollbackResponse, String> {
    println!("[INFO][api] POST /rollback/cancel/{}", ticket_id);

    // Validate ticket_id format
    if !ticket_id.chars().all(|c| c.is_alphanumeric() || c == '-') {
        return Err("Invalid ticket ID format".to_string());
    }

    // Get ticket state before cancellation
    let ticket_state = state.get_ticket_state(&ticket_id)
        .map_err(|e| format!("Failed to get ticket state: {}", e))?;

    let cancelled = state.request_cancel(&ticket_id)?;

    let (state_dto, message) = if cancelled {
        match ticket_state {
            crate::rollback_state::TicketState::Queued => {
                println!("[INFO][api] Removed queued ticket: {}", ticket_id);
                (
                    TicketStateDTO::Cancelled,
                    format!("Ticket {} removed from queue.", ticket_id)
                )
            }
            crate::rollback_state::TicketState::Running => {
                println!("[INFO][api] Cancellation requested for running ticket: {}", ticket_id);
                (
                    TicketStateDTO::Running,
                    format!("Cancellation requested for ticket {}. Worker will stop cooperatively.", ticket_id)
                )
            }
            _ => (
                TicketStateDTO::Cancelled,
                format!("Ticket {} cancellation acknowledged.", ticket_id)
            )
        }
    } else {
        println!("[DEBUG][api] Ticket {} already completed/cancelled", ticket_id);
        (
            TicketStateDTO::Completed,
            format!("Ticket {} already completed or cancelled.", ticket_id)
        )
    };

    Ok(CancelRollbackResponse {
        ticket_id,
        state: state_dto,
        message,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_api_command_signatures() {
        // Verify command signatures compile
        let _ = api_start_rollback;
        let _ = api_get_ticket_status;
        let _ = api_get_ticket_events;
        let _ = api_cancel_rollback;
    }

    #[test]
    fn test_ticket_id_validation() {
        let invalid_ids = vec![
            "ticket/123",
            "tick#et",
            "tick et",
            "tick@123",
        ];

        for id in invalid_ids {
            assert!(!id.chars().all(|c| c.is_alphanumeric() || c == '-'));
        }

        let valid_ids = vec![
            "rollback-1234567890",
            "ticket-abc-123",
            "TEST-123",
        ];

        for id in valid_ids {
            assert!(id.chars().all(|c| c.is_alphanumeric() || c == '-'));
        }
    }
}
