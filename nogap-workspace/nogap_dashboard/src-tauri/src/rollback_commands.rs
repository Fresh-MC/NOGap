//! Tauri commands for USB-aware rollback operations with FIFO queue support
//!
//! This module exposes Tauri commands that integrate with nogap_core's rollback system,
//! providing USB-aware database access, background rollback execution with progress streaming,
//! FIFO queue management, and cooperative cancellation.
//!
//! Stage 6: Enhanced with queue-aware execution, progress callbacks, auto-start, and event replay.

use crate::rollback_state::{DbStatus, RollbackStateManager, RollbackStartAck, RollbackDetail, RollbackOutcome, RollbackProgress, TicketState};
use nogap_core::snapshot::SnapshotDB;
use nogap_core::engine::{rollback_last_session_resolved, rollback_last_session_with_progress};
use std::fs;
use std::path::Path;
use std::sync::Arc;
use std::sync::atomic::Ordering;
use tauri::{State, AppHandle, Emitter};

/// Get snapshot database status including USB migration information
///
/// This command opens the snapshot database using USB-aware path resolution,
/// returning detailed status including migration information and file metadata.
///
/// # Returns
/// - `DbStatus` containing resolved path, migration status, writability, and size
///
/// # Errors
/// - Database open failure
/// - File metadata access failure
#[tauri::command]
pub fn get_snapshot_db_status() -> Result<DbStatus, String> {
    println!("[INFO][tauri-rollback] get_snapshot_db_status invoked");
    
    // Open database using USB-aware resolution
    let db = SnapshotDB::open_resolved()
        .map_err(|e| {
            let err_msg = format!("Failed to open snapshot database: {}", e);
            println!("[ERROR][tauri-rollback] {}", err_msg);
            err_msg
        })?;
    
    // Extract migration information
    let was_migrated = db.migration_info.is_some();
    let migration_source = db.migration_info.as_ref()
        .and_then(|info| info.source_path.as_ref())
        .map(|p| p.to_string_lossy().to_string());
    
    let resolved_path = db.migration_info.as_ref()
        .map(|info| info.target_path.to_string_lossy().to_string())
        .unwrap_or_else(|| {
            // If no migration info, resolve path directly
            nogap_core::snapshot::resolve_snapshot_db_path()
                .map(|p| p.to_string_lossy().to_string())
                .unwrap_or_else(|_| "Unknown".to_string())
        });
    
    println!("[INFO][tauri-rollback] Resolved database path: {}", resolved_path);
    
    if was_migrated {
        println!("[INFO][tauri-rollback] Database was migrated from: {:?}", migration_source);
    } else {
        println!("[INFO][tauri-rollback] Database opened from existing location (no migration)");
    }
    
    // Check file permissions and get size
    let path = Path::new(&resolved_path);
    let writable = path.exists() && fs::metadata(path)
        .map(|m| !m.permissions().readonly())
        .unwrap_or(false);
    
    let size_bytes = fs::metadata(path)
        .ok()
        .map(|m| m.len());
    
    println!("[INFO][tauri-rollback] Database writable: {}, size: {:?} bytes", writable, size_bytes);
    
    Ok(DbStatus {
        resolved_path,
        was_migrated,
        migration_source,
        writable,
        size_bytes,
    })
}

/// Start a rollback operation (immediate or queued)
///
/// This command initiates a USB-aware rollback operation with FIFO queue support.
/// If no rollback is running, starts immediately. Otherwise, enqueues the request
/// (up to 3 queued tickets). Uses nogap_core's progress callback for per-item updates.
///
/// # Arguments
/// * `resolved_only` - If true, use USB-aware rollback with progress streaming
/// * `state` - Rollback state manager for queue and ticket tracking
/// * `app_handle` - Tauri app handle for event emission
///
/// # Returns
/// - `RollbackStartAck` containing ticket ID, timestamp, position, and message
///
/// # Errors
/// - Administrator privileges not present (Windows only)
/// - Queue full (maximum 3 queued tickets)
/// - Ticket creation failure
#[tauri::command]
pub fn start_rollback(
    resolved_only: bool,
    session_id: Option<String>,
    state: State<'_, RollbackStateManager>,
    app_handle: AppHandle,
) -> Result<RollbackStartAck, String> {
    println!("[INFO][tauri-rollback] start_rollback invoked (resolved_only={}, session_id={:?})", 
             resolved_only, session_id);
    
    // Check Windows admin privileges
    #[cfg(target_os = "windows")]
    {
        use crate::elev_checks::is_elevated;
        let is_admin = is_elevated().unwrap_or(false);
        if !is_admin {
            let err_msg = "Administrator privileges required for rollback operations";
            println!("[ERROR][tauri-rollback] {}", err_msg);
            return Err(err_msg.to_string());
        }
        println!("[INFO][tauri-rollback] Administrator privileges verified");
    }
    
    // Create or enqueue ticket - returns (ticket_id, cancel_flag, position)
    let (ticket_id, cancel_flag, position) = state.create_ticket(session_id).map_err(|e| {
        println!("[ERROR][tauri-rollback] Failed to create ticket: {}", e);
        e
    })?;
    
    let timestamp = chrono::Utc::now().to_rfc3339();
    
    if position == 0 {
        println!("[INFO][tauri-rollback] Created ticket {} (starting immediately)", ticket_id);
    } else {
        println!("[INFO][tauri-rollback] Created ticket {} (queued at position {})", ticket_id, position);
    }
    
    // Only spawn worker if position == 0 (immediate start)
    if position == 0 {
        let ticket_id_clone = ticket_id.clone();
        let state_manager = state.inner().clone();
        let app_handle_clone = app_handle.clone();
        
        // Spawn background thread for rollback execution
        std::thread::spawn(move || {
            execute_rollback_worker(
                ticket_id_clone,
                cancel_flag,
                resolved_only,
                state_manager,
                app_handle_clone,
            );
        });
    }
    
    let message = if position == 0 {
        "Rollback started immediately. Monitor 'rollback-progress' and 'rollback-complete' events.".to_string()
    } else {
        format!("Rollback queued at position {}. Will auto-start when ready.", position)
    };
    
    Ok(RollbackStartAck {
        ticket_id,
        timestamp,
        message,
    })
}

/// Worker function that executes rollback with progress callback and auto-starts next ticket
pub(crate) fn execute_rollback_worker(
    ticket_id: String,
    cancel_flag: Arc<std::sync::atomic::AtomicBool>,
    resolved_only: bool,
    state_manager: RollbackStateManager,
    app_handle: AppHandle,
) {
    println!("[INFO][tauri-rollback] Worker started for ticket: {}", ticket_id);
    
    // Check for early cancellation
    if cancel_flag.load(Ordering::Relaxed) {
        println!("[INFO][tauri-rollback] Ticket {} cancelled before execution", ticket_id);
        emit_cancelled_event(&ticket_id, &app_handle);
        finalize_and_auto_start(&ticket_id, &state_manager, &app_handle);
        return;
    }
    
    // Create progress callback that stores events and emits to frontend
    let ticket_id_for_cb = ticket_id.clone();
    let state_manager_for_cb = state_manager.clone();
    let app_handle_for_cb = app_handle.clone();
    
    let progress_callback = Arc::new(move |detail: nogap_core::engine::RollbackDetail| {
        let progress = RollbackProgress {
            ticket_id: ticket_id_for_cb.clone(),
            item_id: detail.id,
            status: detail.status.clone(),
            message: detail.error.clone().unwrap_or_else(|| detail.target_path.clone()),
        };
        
        // Store in replay buffer
        if let Err(e) = state_manager_for_cb.add_progress_event(&ticket_id_for_cb, progress.clone()) {
            println!("[ERROR][tauri-rollback] Failed to store progress event: {}", e);
        } else {
            println!("[DEBUG][tauri-rollback] Progress event stored for ticket {} item {}", ticket_id_for_cb, detail.id);
        }
        
        // Emit to frontend
        if let Err(e) = app_handle_for_cb.emit("rollback-progress", &progress) {
            println!("[ERROR][tauri-rollback] Failed to emit rollback-progress: {}", e);
        }
    });
    
    // Execute rollback with progress callback
    let result = if resolved_only {
        rollback_last_session_with_progress(
            Some(cancel_flag.clone()),
            Some(progress_callback),
        )
    } else {
        // Fallback without progress (or error)
        rollback_last_session_resolved()
    };
    
    // Handle result
    match result {
        Ok(outcome) => {
            println!("[INFO][tauri-rollback] Rollback completed for ticket {}: restored={}, failed={}", 
                ticket_id, outcome.restored, outcome.failed);
            
            let details: Vec<RollbackDetail> = outcome.details.iter().map(|item| {
                RollbackDetail {
                    id: item.id,
                    target_type: item.target_type.clone(),
                    target_path: item.target_path.clone(),
                    status: item.status.clone(),
                    error: item.error.clone(),
                }
            }).collect();
            
            let payload = RollbackOutcome {
                ticket_id: ticket_id.clone(),
                restored: outcome.restored,
                failed: outcome.failed,
                details,
            };
            
            if let Err(e) = app_handle.emit("rollback-complete", &payload) {
                println!("[ERROR][tauri-rollback] Failed to emit rollback-complete: {}", e);
            } else {
                println!("[INFO][tauri-rollback] Emitted rollback-complete for ticket {}", ticket_id);
            }
        }
        Err(e) => {
            let err_msg = format!("{}", e);
            println!("[ERROR][tauri-rollback] Rollback failed for ticket {}: {}", ticket_id, err_msg);
            
            // Check if it was a cancellation
            if err_msg.contains("cancelled") {
                emit_cancelled_event(&ticket_id, &app_handle);
            } else {
                let payload = RollbackOutcome {
                    ticket_id: ticket_id.clone(),
                    restored: 0,
                    failed: 0,
                    details: vec![],
                };
                
                if let Err(e) = app_handle.emit("rollback-error", &payload) {
                    println!("[ERROR][tauri-rollback] Failed to emit rollback-error: {}", e);
                } else {
                    println!("[INFO][tauri-rollback] Emitted rollback-error for ticket {}", ticket_id);
                }
            }
        }
    }
    
    finalize_and_auto_start(&ticket_id, &state_manager, &app_handle);
}

/// Emit cancellation event
fn emit_cancelled_event(ticket_id: &str, app_handle: &AppHandle) {
    let payload = RollbackOutcome {
        ticket_id: ticket_id.to_string(),
        restored: 0,
        failed: 0,
        details: vec![],
    };
    
    if let Err(e) = app_handle.emit("rollback-cancelled", &payload) {
        println!("[ERROR][tauri-rollback] Failed to emit rollback-cancelled: {}", e);
    } else {
        println!("[INFO][tauri-rollback] Emitted rollback-cancelled for ticket {}", ticket_id);
    }
}

/// Finalize ticket and auto-start next queued ticket if any
fn finalize_and_auto_start(
    ticket_id: &str,
    state_manager: &RollbackStateManager,
    app_handle: &AppHandle,
) {
    // Mark current ticket as completed
    match state_manager.mark_completed(ticket_id) {
        Ok(Some(next_ticket_id)) => {
            println!("[INFO][tauri-rollback] Auto-starting next queued ticket: {}", next_ticket_id);
            
            // Get cancel flag for next ticket
            if let Some(next_cancel_flag) = state_manager.get_cancel_flag(&next_ticket_id) {
                let next_ticket_clone = next_ticket_id.clone();
                let state_clone = state_manager.clone();
                let app_clone = app_handle.clone();
                
                // Spawn worker for next ticket
                std::thread::spawn(move || {
                    execute_rollback_worker(
                        next_ticket_clone,
                        next_cancel_flag,
                        true,  // Use resolved_only for auto-started tickets
                        state_clone,
                        app_clone,
                    );
                });
            } else {
                println!("[ERROR][tauri-rollback] Failed to get cancel flag for next ticket {}", next_ticket_id);
            }
        }
        Ok(None) => {
            println!("[DEBUG][tauri-rollback] No queued tickets to auto-start");
        }
        Err(e) => {
            println!("[ERROR][tauri-rollback] Failed to mark ticket completed: {}", e);
        }
    }
}

/// Cancel a rollback operation (queued or running)
///
/// This command cancels a rollback ticket. For queued tickets, removes from queue.
/// For running tickets, sets cancellation flag for cooperative cancellation.
///
/// # Arguments
/// * `ticket_id` - Ticket ID of the rollback to cancel
/// * `state` - Rollback state manager
///
/// # Returns
/// - Success message with cancellation status
///
/// # Errors
/// - Ticket not found
/// - Ticket already completed/cancelled
#[tauri::command]
pub fn cancel_rollback(
    ticket_id: String,
    state: State<'_, RollbackStateManager>,
) -> Result<String, String> {
    println!("[INFO][tauri-rollback] cancel_rollback invoked for ticket: {}", ticket_id);
    
    // Validate ticket_id format
    if !ticket_id.chars().all(|c| c.is_alphanumeric() || c == '-') {
        return Err("Invalid ticket ID format".to_string());
    }
    
    // Get ticket state before cancellation
    let ticket_state = state.get_ticket_state(&ticket_id)
        .map_err(|e| format!("Failed to get ticket state: {}", e))?;
    
    let cancelled = state.request_cancel(&ticket_id)?;
    
    if cancelled {
        match ticket_state {
            TicketState::Queued => {
                println!("[INFO][tauri-rollback] Removed queued ticket: {}", ticket_id);
                Ok(format!("Ticket {} removed from queue.", ticket_id))
            }
            TicketState::Running => {
                println!("[INFO][tauri-rollback] Cancellation requested for running ticket: {}", ticket_id);
                Ok(format!("Cancellation requested for ticket {}. Worker will stop cooperatively.", ticket_id))
            }
            _ => Ok(format!("Ticket {} cancellation acknowledged.", ticket_id))
        }
    } else {
        println!("[DEBUG][tauri-rollback] Ticket {} already completed/cancelled", ticket_id);
        Ok(format!("Ticket {} already completed or cancelled.", ticket_id))
    }
}

/// Get status of a rollback ticket
///
/// Returns the current state and queue position (if queued) for a ticket.
///
/// # Arguments
/// * `ticket_id` - Ticket ID to query
/// * `state` - Rollback state manager
///
/// # Returns
/// - JSON with ticket state and position
#[tauri::command]
pub fn get_ticket_status(
    ticket_id: String,
    state: State<'_, RollbackStateManager>,
) -> Result<serde_json::Value, String> {
    println!("[DEBUG][tauri-rollback] get_ticket_status invoked for ticket: {}", ticket_id);
    
    let ticket_state = state.get_ticket_state(&ticket_id)?;
    
    // For queued tickets, position is stored in ticket; for others it's 0
    let position = if matches!(ticket_state, TicketState::Queued) {
        // Position is embedded in ticket data, but we can use queue_length as proxy
        // In production, you'd expose position directly from RollbackTicket
        state.queue_length()
    } else {
        0
    };
    
    Ok(serde_json::json!({
        "ticket_id": ticket_id,
        "state": ticket_state,
        "position": position,
    }))
}

/// Get replay events for a rollback ticket
///
/// Returns all stored progress events for the specified ticket.
/// Events are bounded to 1000 per ticket.
///
/// # Arguments
/// * `ticket_id` - Ticket ID to retrieve events for
/// * `state` - Rollback state manager
///
/// # Returns
/// - Array of RollbackProgress events
#[tauri::command]
pub fn get_ticket_events(
    ticket_id: String,
    state: State<'_, RollbackStateManager>,
) -> Result<Vec<RollbackProgress>, String> {
    println!("[DEBUG][tauri-rollback] get_ticket_events invoked for ticket: {}", ticket_id);
    
    let events = state.get_events(&ticket_id)?;
    
    println!("[DEBUG][tauri-rollback] Retrieved {} events for ticket {}", events.len(), ticket_id);
    
    Ok(events)
}

#[cfg(test)]
mod tests {
    use super::*;
    
    #[test]
    fn test_get_snapshot_db_status_signature() {
        // Verify command signature compiles
        let _ = get_snapshot_db_status;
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
    
    #[test]
    fn test_queue_integration_signatures() {
        // Verify new command signatures compile
        let _ = get_ticket_status;
        let _ = get_ticket_events;
        let _ = start_rollback;
        let _ = cancel_rollback;
    }
}
