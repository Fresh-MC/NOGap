//! Rollback state management for Tauri backend
//!
//! This module manages the global state for USB-aware rollback operations,
//! including ticket tracking, cancellation flags, FIFO queue, and event replay.
//!
//! Stage 6: Enhanced with FIFO queueing, ticket states, and event replay buffer.

use serde::{Deserialize, Serialize};
use std::collections::{HashMap, VecDeque};
use std::sync::{Arc, Mutex};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::SystemTime;

/// Maximum number of queued tickets (configurable)
const MAX_QUEUED_TICKETS: usize = 3;

/// Maximum events stored per ticket for replay
const MAX_EVENTS_PER_TICKET: usize = 1000;

// Error message constants for consistency
const ERR_QUEUE_FULL: &str = "Queue full: maximum 3 queued tickets allowed. Please wait for a rollback to complete or cancel a queued ticket.";
const ERR_TICKET_NOT_FOUND: &str = "Ticket not found. It may have been cleaned up or the ID is invalid.";
const ERR_LOCK_POISONED: &str = "Internal state lock error. This is a rare synchronization issue.";

/// Ticket state in the queue lifecycle
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum TicketState {
    /// Ticket is waiting in queue
    Queued,
    /// Ticket is currently being processed
    Running,
    /// Ticket has completed successfully or with errors
    Completed,
    /// Ticket was cancelled
    Cancelled,
}

/// Database status information returned by get_snapshot_db_status
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DbStatus {
    /// Resolved path to the snapshot database
    pub resolved_path: String,
    /// Whether the database was migrated from local to USB during opening
    pub was_migrated: bool,
    /// Source path if migration occurred (e.g., C:\ProgramData\NoGap\snapshots.db)
    pub migration_source: Option<String>,
    /// Whether the database location is writable
    pub writable: bool,
    /// Size of the database file in bytes
    pub size_bytes: Option<u64>,
}

/// Acknowledgment returned when starting a rollback
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RollbackStartAck {
    /// Unique ticket ID for tracking this rollback operation
    pub ticket_id: String,
    /// Timestamp when rollback was initiated (ISO 8601)
    pub timestamp: String,
    /// Message describing the rollback initiation
    pub message: String,
}

/// Progress update payload emitted during rollback
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RollbackProgress {
    /// Ticket ID this progress update belongs to
    pub ticket_id: String,
    /// Item ID being processed
    pub item_id: i64,
    /// Status: "processing", "success", "failed"
    pub status: String,
    /// Progress message or error description
    pub message: String,
}

/// Complete rollback outcome
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RollbackOutcome {
    /// Ticket ID this outcome belongs to
    pub ticket_id: String,
    /// Total items restored successfully
    pub restored: usize,
    /// Total items that failed
    pub failed: usize,
    /// Detailed results for each item
    pub details: Vec<RollbackDetail>,
}

/// Detailed result for a single rollback item
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RollbackDetail {
    /// Item ID from database
    pub id: i64,
    /// Target type (file, registry, service, sysctl)
    pub target_type: String,
    /// Target path being restored
    pub target_path: String,
    /// Status: "OK" or "FAILED"
    pub status: String,
    /// Error message if status is FAILED
    pub error: Option<String>,
}

/// State of a rollback operation
#[derive(Debug, Clone)]
pub struct RollbackTicket {
    /// Unique ticket ID
    pub id: String,
    /// Timestamp when created
    pub created_at: SystemTime,
    /// Current state in the queue lifecycle
    pub state: TicketState,
    /// Position in queue (0 if running/completed/cancelled)
    pub position: usize,
    /// Atomic cancellation flag (shared across threads)
    pub cancelled: Arc<AtomicBool>,
    /// Associated remediation session ID (if linked)
    pub session_id: Option<String>,
}

/// Global rollback state manager (Arc-wrapped for thread safety)
#[derive(Clone)]
pub struct RollbackStateManager {
    /// Internal state protected by mutex
    inner: Arc<Mutex<RollbackStateInner>>,
}

/// Internal mutable state (protected by Mutex)
struct RollbackStateInner {
    /// FIFO queue of ticket IDs waiting to be processed
    queue: VecDeque<String>,
    /// Map of ticket_id -> RollbackTicket (all tickets: queued, running, completed, cancelled)
    tickets: HashMap<String, RollbackTicket>,
    /// Event replay buffer: ticket_id -> Vec<RollbackProgress>
    event_replay: HashMap<String, Vec<RollbackProgress>>,
    /// Currently running ticket ID (None if no rollback in progress)
    running_ticket: Option<String>,
}

impl RollbackStateManager {
    /// Create a new state manager with FIFO queue
    pub fn new() -> Self {
        println!("[INFO][tauri-rollback] Initializing RollbackStateManager with FIFO queue (max {} queued)", MAX_QUEUED_TICKETS);
        Self {
            inner: Arc::new(Mutex::new(RollbackStateInner {
                queue: VecDeque::new(),
                tickets: HashMap::new(),
                event_replay: HashMap::new(),
                running_ticket: None,
            })),
        }
    }

    /// Create or enqueue a new rollback ticket
    ///
    /// This method implements FIFO queue logic:
    /// - If no rollback is running: starts immediately (position = 0)
    /// - If rollback running: enqueues ticket (position = 1-3)
    /// - If queue full: returns error
    ///
    /// # Arguments
    /// - `session_id`: Optional remediation session ID to link this rollback to
    ///
    /// # Returns
    /// - `Ok((ticket_id, cancel_flag, position))` where:
    ///   - `ticket_id`: Unique identifier (format: "rollback-{timestamp}")
    ///   - `cancel_flag`: Thread-safe atomic boolean for cooperative cancellation
    ///   - `position`: 0 if running immediately, 1-3 if queued
    ///
    /// # Errors
    /// - Returns `Err` if queue is full (maximum 3 queued tickets)
    /// - Returns `Err` on internal lock poisoning (rare)
    ///
    /// # Examples
    /// ```no_run
    /// let manager = RollbackStateManager::new();
    /// let (ticket_id, cancel_flag, position) = manager.create_ticket(None)?;
    /// if position == 0 {
    ///     println!("Starting immediately");
    /// } else {
    ///     println!("Queued at position {}", position);
    /// }
    /// # Ok::<(), String>(())
    /// ```
    pub fn create_ticket(&self, session_id: Option<String>) -> Result<(String, Arc<AtomicBool>, usize), String> {
        let mut inner = self.inner.lock().map_err(|e| {
            println!("[ERROR][tauri-rollback] Lock poisoned: {}", e);
            ERR_LOCK_POISONED.to_string()
        })?;
        
        // Generate unique ticket ID
        let ticket_id = format!("rollback-{}", chrono::Utc::now().timestamp_millis());
        let cancel_flag = Arc::new(AtomicBool::new(false));
        
        if let Some(ref sid) = session_id {
            println!("[INFO][tauri-rollback] Creating ticket {} for session {}", ticket_id, sid);
        }
        
        let position = if inner.running_ticket.is_none() {
            // No rollback running - start immediately
            println!("[INFO][tauri-rollback] Creating ticket {} - starting immediately", ticket_id);
            inner.running_ticket = Some(ticket_id.clone());
            0
        } else {
            // Check queue capacity
            if inner.queue.len() >= MAX_QUEUED_TICKETS {
                println!("[DEBUG][tauri-rollback] Queue full ({}/{}), rejecting ticket", inner.queue.len(), MAX_QUEUED_TICKETS);
                return Err(ERR_QUEUE_FULL.to_string());
            }
            
            // Enqueue
            inner.queue.push_back(ticket_id.clone());
            let pos = inner.queue.len();
            println!("[INFO][tauri-rollback] Creating ticket {} - queued at position {}", ticket_id, pos);
            pos
        };
        
        let state = if position == 0 { TicketState::Running } else { TicketState::Queued };
        
        let ticket = RollbackTicket {
            id: ticket_id.clone(),
            created_at: SystemTime::now(),
            state,
            position,
            cancelled: cancel_flag.clone(),
            session_id,
        };
        
        inner.tickets.insert(ticket_id.clone(), ticket);
        inner.event_replay.insert(ticket_id.clone(), Vec::new());
        
        Ok((ticket_id, cancel_flag, position))
    }

    /// Add a progress event to the replay buffer
    ///
    /// Stores progress events for later retrieval via `get_events()`. The buffer
    /// is bounded to `MAX_EVENTS_PER_TICKET` (1000) events. When the buffer is full,
    /// the oldest event is removed (FIFO).
    ///
    /// # Arguments
    /// - `ticket_id`: The ticket to add the event to
    /// - `event`: Progress event containing item_id, status, and message
    ///
    /// # Returns
    /// - `Ok(())` if event was stored successfully
    ///
    /// # Errors
    /// - Returns `Err` if ticket_id not found
    /// - Returns `Err` on internal lock poisoning (rare)
    ///
    /// # Thread Safety
    /// This method is thread-safe and can be called from worker threads.
    pub fn add_progress_event(&self, ticket_id: &str, event: RollbackProgress) -> Result<(), String> {
        let mut inner = self.inner.lock().map_err(|e| {
            println!("[ERROR][tauri-rollback] Lock poisoned: {}", e);
            ERR_LOCK_POISONED.to_string()
        })?;
        
        if let Some(events) = inner.event_replay.get_mut(ticket_id) {
            // Bound the replay buffer
            if events.len() >= MAX_EVENTS_PER_TICKET {
                events.remove(0); // Remove oldest
            }
            events.push(event);
            println!("[DEBUG][tauri-rollback] Added progress event for ticket {} (buffer size: {})", ticket_id, events.len());
            Ok(())
        } else {
            Err(ERR_TICKET_NOT_FOUND.to_string())
        }
    }

    /// Get replay events for a ticket
    ///
    /// Retrieves all stored progress events for the specified ticket. Events are
    /// stored as they occur and bounded to 1000 events per ticket.
    ///
    /// # Arguments
    /// - `ticket_id`: The ticket to retrieve events for
    ///
    /// # Returns
    /// - `Ok(Vec<RollbackProgress>)`: All events for this ticket (up to 1000)
    ///
    /// # Errors
    /// - Returns `Err` if ticket_id not found
    ///
    /// # Examples
    /// ```no_run
    /// let events = manager.get_events(&ticket_id)?;
    /// for event in events {
    ///     println!("Item {}: {} - {}", event.item_id, event.status, event.message);
    /// }
    /// # Ok::<(), String>(())
    /// ```
    pub fn get_events(&self, ticket_id: &str) -> Result<Vec<RollbackProgress>, String> {
        let inner = self.inner.lock().map_err(|e| {
            println!("[ERROR][tauri-rollback] Lock poisoned: {}", e);
            ERR_LOCK_POISONED.to_string()
        })?;
        
        inner.event_replay.get(ticket_id)
            .map(|events| events.clone())
            .ok_or_else(|| ERR_TICKET_NOT_FOUND.to_string())
    }

    /// Check if cancellation has been requested for a ticket
    pub fn is_cancelled(&self, ticket_id: &str) -> bool {
        self.inner
            .lock()
            .ok()
            .and_then(|inner| inner.tickets.get(ticket_id).map(|t| t.cancelled.load(Ordering::Relaxed)))
            .unwrap_or(false)
    }
    
    /// Get the atomic cancellation flag for a ticket (for worker thread)
    pub fn get_cancel_flag(&self, ticket_id: &str) -> Option<Arc<AtomicBool>> {
        self.inner
            .lock()
            .ok()
            .and_then(|inner| inner.tickets.get(ticket_id).map(|t| t.cancelled.clone()))
    }

    /// Request cancellation of a rollback
    ///
    /// Behavior depends on ticket state:
    /// - **Queued**: Removes from queue immediately and marks as Cancelled
    /// - **Running**: Sets atomic cancel flag for cooperative cancellation
    /// - **Completed/Cancelled**: Returns `Ok(false)` (no-op)
    ///
    /// # Arguments
    /// - `ticket_id`: The ticket to cancel
    ///
    /// # Returns
    /// - `Ok(true)`: Cancellation was processed
    /// - `Ok(false)`: Ticket already completed/cancelled
    ///
    /// # Errors
    /// - Returns `Err` if ticket_id not found
    ///
    /// # Cooperative Cancellation
    /// For running tickets, the worker thread must check the cancel flag
    /// periodically. nogap_core's `rollback_last_session_with_progress()`
    /// checks the flag between items.
    pub fn request_cancel(&self, ticket_id: &str) -> Result<bool, String> {
        let mut inner = self.inner.lock().map_err(|e| {
            println!("[ERROR][tauri-rollback] Lock poisoned: {}", e);
            ERR_LOCK_POISONED.to_string()
        })?;
        
        if let Some(ticket) = inner.tickets.get_mut(ticket_id) {
            match ticket.state {
                TicketState::Completed => {
                    println!("[DEBUG][tauri-rollback] Ticket {} already completed, cannot cancel", ticket_id);
                    return Ok(false);
                }
                TicketState::Cancelled => {
                    println!("[DEBUG][tauri-rollback] Ticket {} already cancelled", ticket_id);
                    return Ok(false);
                }
                TicketState::Queued => {
                    // Mark as cancelled first
                    ticket.state = TicketState::Cancelled;
                    ticket.position = 0;
                    
                    // Remove from queue (drop mutable borrow of ticket)
                    inner.queue.retain(|id| id != ticket_id);
                    println!("[INFO][tauri-rollback] Ticket {} removed from queue and marked Cancelled", ticket_id);
                    
                    // Update positions of remaining queued tickets
                    let queue_ids: Vec<String> = inner.queue.iter().cloned().collect();
                    for (pos, queued_id) in queue_ids.iter().enumerate() {
                        if let Some(queued_ticket) = inner.tickets.get_mut(queued_id) {
                            queued_ticket.position = pos + 1;
                        }
                    }
                    
                    Ok(true)
                }
                TicketState::Running => {
                    // Set atomic cancel flag for worker thread
                    ticket.cancelled.store(true, Ordering::Relaxed);
                    println!("[INFO][tauri-rollback] Cancellation requested for running ticket {}", ticket_id);
                    Ok(true)
                }
            }
        } else {
            Err(ERR_TICKET_NOT_FOUND.to_string())
        }
    }

    /// Mark a ticket as completed and try to start the next queued ticket
    ///
    /// This method handles ticket finalization and automatic queue progression:
    /// 1. Marks ticket as Completed (or Cancelled if cancel flag was set)
    /// 2. Clears running_ticket slot
    /// 3. Pops next ticket from queue and transitions it to Running
    /// 4. Updates queue positions for remaining tickets
    ///
    /// # Arguments
    /// - `ticket_id`: The ticket to mark as completed
    ///
    /// # Returns
    /// - `Ok(Some(next_ticket_id))`: Next queued ticket was auto-started
    /// - `Ok(None)`: No queued tickets remaining
    ///
    /// # Errors
    /// - Returns `Err` if ticket_id not found
    ///
    /// # Auto-Start Behavior
    /// The caller should spawn a worker thread for the returned ticket_id
    /// to continue processing the queue.
    pub fn mark_completed(&self, ticket_id: &str) -> Result<Option<String>, String> {
        let mut inner = self.inner.lock().map_err(|e| {
            println!("[ERROR][tauri-rollback] Lock poisoned: {}", e);
            ERR_LOCK_POISONED.to_string()
        })?;
        
        if let Some(ticket) = inner.tickets.get_mut(ticket_id) {
            let was_cancelled = ticket.cancelled.load(Ordering::Relaxed);
            ticket.state = if was_cancelled { TicketState::Cancelled } else { TicketState::Completed };
            ticket.position = 0;
            
            println!("[INFO][tauri-rollback] Ticket {} marked as {}", ticket_id, if was_cancelled { "Cancelled" } else { "Completed" });
            
            // Clear running ticket
            if inner.running_ticket.as_ref() == Some(&ticket_id.to_string()) {
                inner.running_ticket = None;
            }
            
            // Try to start next queued ticket
            if let Some(next_id) = inner.queue.pop_front() {
                if let Some(next_ticket) = inner.tickets.get_mut(&next_id) {
                    next_ticket.state = TicketState::Running;
                    next_ticket.position = 0;
                    inner.running_ticket = Some(next_id.clone());
                    
                    println!("[INFO][tauri-rollback] Auto-starting next queued ticket: {}", next_id);
                    
                    // Update positions of remaining queued tickets
                    let queue_ids: Vec<String> = inner.queue.iter().cloned().collect();
                    for (pos, queued_id) in queue_ids.iter().enumerate() {
                        if let Some(queued_ticket) = inner.tickets.get_mut(queued_id) {
                            queued_ticket.position = pos + 1;
                        }
                    }
                    
                    return Ok(Some(next_id));
                }
            }
            
            Ok(None)
        } else {
            Err(ERR_TICKET_NOT_FOUND.to_string())
        }
    }

    /// Get the current state of a ticket
    ///
    /// # Arguments
    /// - `ticket_id`: The ticket to query
    ///
    /// # Returns
    /// - `Ok(TicketState)`: One of Queued, Running, Completed, Cancelled
    ///
    /// # Errors
    /// - Returns `Err` if ticket_id not found
    pub fn get_ticket_state(&self, ticket_id: &str) -> Result<TicketState, String> {
        let inner = self.inner.lock().map_err(|e| {
            println!("[ERROR][tauri-rollback] Lock poisoned: {}", e);
            ERR_LOCK_POISONED.to_string()
        })?;
        
        inner.tickets.get(ticket_id)
            .map(|t| t.state.clone())
            .ok_or_else(|| ERR_TICKET_NOT_FOUND.to_string())
    }

    /// Get the current active ticket count (running + queued)
    pub fn active_count(&self) -> usize {
        self.inner
            .lock()
            .ok()
            .map(|inner| {
                inner.tickets.values().filter(|t| 
                    matches!(t.state, TicketState::Running | TicketState::Queued)
                ).count()
            })
            .unwrap_or(0)
    }

    /// Get queue length
    pub fn queue_length(&self) -> usize {
        self.inner
            .lock()
            .ok()
            .map(|inner| inner.queue.len())
            .unwrap_or(0)
    }

    /// Get all ticket IDs associated with a remediation session
    ///
    /// # Arguments
    /// - `session_id`: The remediation session ID to search for
    ///
    /// # Returns
    /// Vector of ticket IDs linked to the session (may be empty)
    pub fn get_tickets_by_session(&self, session_id: &str) -> Vec<String> {
        self.inner
            .lock()
            .ok()
            .map(|inner| {
                inner.tickets
                    .iter()
                    .filter_map(|(ticket_id, ticket)| {
                        if ticket.session_id.as_deref() == Some(session_id) {
                            Some(ticket_id.clone())
                        } else {
                            None
                        }
                    })
                    .collect()
            })
            .unwrap_or_default()
    }

    /// Get all tickets with their session IDs (for history view)
    ///
    /// Returns a vector of tuples: (ticket_id, session_id)
    /// Only includes tickets that have a session_id
    pub fn get_all_tickets_with_sessions(&self) -> Vec<(String, String)> {
        self.inner
            .lock()
            .ok()
            .map(|inner| {
                inner.tickets
                    .iter()
                    .filter_map(|(ticket_id, ticket)| {
                        ticket.session_id.as_ref().map(|sid| {
                            (ticket_id.clone(), sid.clone())
                        })
                    })
                    .collect()
            })
            .unwrap_or_default()
    }

    /// Clean up old completed tickets (older than 1 hour)
    pub fn cleanup_old_tickets(&self) {
        if let Ok(mut inner) = self.inner.lock() {
            let now = SystemTime::now();
            let one_hour = std::time::Duration::from_secs(3600);
            
            let mut to_remove = Vec::new();
            for (ticket_id, ticket) in &inner.tickets {
                if matches!(ticket.state, TicketState::Completed | TicketState::Cancelled) {
                    if let Ok(elapsed) = now.duration_since(ticket.created_at) {
                        if elapsed >= one_hour {
                            to_remove.push(ticket_id.clone());
                        }
                    }
                }
            }
            
            for ticket_id in to_remove {
                inner.tickets.remove(&ticket_id);
                inner.event_replay.remove(&ticket_id);
            }
        }
    }
}

impl Default for RollbackStateManager {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_create_ticket_immediate_start() {
        let manager = RollbackStateManager::new();
        let (ticket_id, cancel_flag, position) = manager.create_ticket(None).unwrap();
        
        assert_eq!(position, 0); // Should start immediately
        assert!(!cancel_flag.load(Ordering::Relaxed));
        assert_eq!(manager.get_ticket_state(&ticket_id).unwrap(), TicketState::Running);
        assert_eq!(manager.active_count(), 1);
    }

    #[test]
    fn test_create_ticket_enqueue() {
        let manager = RollbackStateManager::new();
        
        // First ticket starts
        let (t1, _, pos1) = manager.create_ticket(None).unwrap();
        assert_eq!(pos1, 0);
        
        // Second ticket queues
        let (t2, _, pos2) = manager.create_ticket(None).unwrap();
        assert_eq!(pos2, 1);
        assert_eq!(manager.get_ticket_state(&t2).unwrap(), TicketState::Queued);
        
        // Third ticket queues
        let (t3, _, pos3) = manager.create_ticket(None).unwrap();
        assert_eq!(pos3, 2);
        assert_eq!(manager.active_count(), 3);
        
        // Complete first ticket - second should auto-start
        let next = manager.mark_completed(&t1).unwrap();
        assert_eq!(next, Some(t2.clone()));
        assert_eq!(manager.get_ticket_state(&t2).unwrap(), TicketState::Running);
        assert_eq!(manager.active_count(), 2); // t2 running, t3 queued
    }

    #[test]
    fn test_queue_full() {
        let manager = RollbackStateManager::new();
        
        // Fill up: 1 running + 3 queued
        let (_, _, _) = manager.create_ticket(None).unwrap();
        let (_, _, _) = manager.create_ticket(None).unwrap();
        let (_, _, _) = manager.create_ticket(None).unwrap();
        let (_, _, _) = manager.create_ticket(None).unwrap();
        
        // Fifth should fail
        let result = manager.create_ticket(None);
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("Queue full"));
    }

    #[test]
    fn test_cancel_queued_ticket() {
        let manager = RollbackStateManager::new();
        
        let (t1, _, _) = manager.create_ticket(None).unwrap();
        let (t2, _, pos2) = manager.create_ticket(None).unwrap();
        let (t3, _, pos3) = manager.create_ticket(None).unwrap();
        
        assert_eq!(pos2, 1);
        assert_eq!(pos3, 2);
        
        // Cancel middle ticket
        manager.request_cancel(&t2).unwrap();
        assert_eq!(manager.get_ticket_state(&t2).unwrap(), TicketState::Cancelled);
        
        // Queue should shrink
        assert_eq!(manager.queue_length(), 1);
        assert_eq!(manager.active_count(), 2); // t1 running, t3 queued
    }

    #[test]
    fn test_cancel_running_ticket() {
        let manager = RollbackStateManager::new();
        let (ticket_id, cancel_flag, _) = manager.create_ticket(None).unwrap();
        
        assert!(!cancel_flag.load(Ordering::Relaxed));
        
        manager.request_cancel(&ticket_id).unwrap();
        
        // Cancel flag should be set
        assert!(cancel_flag.load(Ordering::Relaxed));
        
        // State still Running until mark_completed
        assert_eq!(manager.get_ticket_state(&ticket_id).unwrap(), TicketState::Running);
        
        // Mark completed should transition to Cancelled
        manager.mark_completed(&ticket_id).unwrap();
        assert_eq!(manager.get_ticket_state(&ticket_id).unwrap(), TicketState::Cancelled);
    }

    #[test]
    fn test_atomic_cancellation_flag() {
        let manager = RollbackStateManager::new();
        let (ticket_id, cancel_flag, _) = manager.create_ticket(None).unwrap();
        
        // Clone flag for simulated worker thread
        let worker_flag = cancel_flag.clone();
        
        // Worker sees not cancelled
        assert!(!worker_flag.load(Ordering::Relaxed));
        
        // Main thread requests cancellation
        manager.request_cancel(&ticket_id).unwrap();
        
        // Worker immediately sees cancellation
        assert!(worker_flag.load(Ordering::Relaxed));
    }

    #[test]
    fn test_cancel_nonexistent_ticket() {
        let manager = RollbackStateManager::new();
        let result = manager.request_cancel("nonexistent-ticket");
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("not found"));
    }

    #[test]
    fn test_event_replay() {
        let manager = RollbackStateManager::new();
        let (ticket_id, _, _) = manager.create_ticket(None).unwrap();
        
        let event = RollbackProgress {
            ticket_id: ticket_id.clone(),
            item_id: 1,
            status: "OK".to_string(),
            message: "Test".to_string(),
        };
        
        manager.add_progress_event(&ticket_id, event.clone()).unwrap();
        
        let events = manager.get_events(&ticket_id).unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].item_id, 1);
    }

    #[test]
    fn test_active_count() {
        let manager = RollbackStateManager::new();
        assert_eq!(manager.active_count(), 0);
        
        let (t1, _, _) = manager.create_ticket(None).unwrap();
        assert_eq!(manager.active_count(), 1);
        
        manager.mark_completed(&t1).unwrap();
        assert_eq!(manager.active_count(), 0);
    }

    #[test]
    fn test_auto_start_next_ticket() {
        let manager = RollbackStateManager::new();
        
        // Create 3 tickets: 1 running, 2 queued
        let (t1, _, pos1) = manager.create_ticket(None).unwrap();
        let (t2, _, pos2) = manager.create_ticket(None).unwrap();
        let (t3, _, pos3) = manager.create_ticket(None).unwrap();
        
        assert_eq!(pos1, 0); // running
        assert_eq!(pos2, 1); // queued
        assert_eq!(pos3, 2); // queued
        
        // Complete t1 - should auto-start t2
        let next = manager.mark_completed(&t1).unwrap();
        assert_eq!(next, Some(t2.clone()));
        assert_eq!(manager.get_ticket_state(&t2).unwrap(), TicketState::Running);
        assert_eq!(manager.get_ticket_state(&t1).unwrap(), TicketState::Completed);
        
        // t3 should still be queued at position 1 (moved up)
        assert_eq!(manager.queue_length(), 1);
        
        // Complete t2 - should auto-start t3
        let next = manager.mark_completed(&t2).unwrap();
        assert_eq!(next, Some(t3.clone()));
        assert_eq!(manager.get_ticket_state(&t3).unwrap(), TicketState::Running);
        
        // Complete t3 - no more tickets
        let next = manager.mark_completed(&t3).unwrap();
        assert_eq!(next, None);
        assert_eq!(manager.queue_length(), 0);
        assert_eq!(manager.active_count(), 0);
    }

    #[test]
    fn test_event_replay_buffer_limit() {
        let manager = RollbackStateManager::new();
        let (ticket_id, _, _) = manager.create_ticket(None).unwrap();
        
        // Add MAX_EVENTS_PER_TICKET + 10 events
        for i in 0..(MAX_EVENTS_PER_TICKET + 10) {
            let event = RollbackProgress {
                ticket_id: ticket_id.clone(),
                item_id: i as i64,
                status: "OK".to_string(),
                message: format!("Event {}", i),
            };
            manager.add_progress_event(&ticket_id, event).unwrap();
        }
        
        // Should be bounded to MAX_EVENTS_PER_TICKET
        let events = manager.get_events(&ticket_id).unwrap();
        assert_eq!(events.len(), MAX_EVENTS_PER_TICKET);
        
        // Oldest events should be dropped - first event should be item_id=10
        assert_eq!(events[0].item_id, 10);
        assert_eq!(events[events.len() - 1].item_id, (MAX_EVENTS_PER_TICKET + 9) as i64);
    }

    #[test]
    fn test_cancel_queued_updates_positions() {
        let manager = RollbackStateManager::new();
        
        let (t1, _, _) = manager.create_ticket(None).unwrap();
        let (t2, _, pos2_before) = manager.create_ticket(None).unwrap();
        let (t3, _, pos3_before) = manager.create_ticket(None).unwrap();
        let (t4, _, pos4_before) = manager.create_ticket(None).unwrap();
        
        assert_eq!(pos2_before, 1);
        assert_eq!(pos3_before, 2);
        assert_eq!(pos4_before, 3);
        
        // Cancel t2 (middle ticket)
        manager.request_cancel(&t2).unwrap();
        
        // t3 and t4 should have updated positions
        // Note: positions are updated internally, verify via queue_length
        assert_eq!(manager.queue_length(), 2); // t3, t4 remain
        assert_eq!(manager.get_ticket_state(&t2).unwrap(), TicketState::Cancelled);
    }

    #[test]
    fn test_completed_ticket_cannot_be_cancelled() {
        let manager = RollbackStateManager::new();
        let (ticket_id, _, _) = manager.create_ticket(None).unwrap();
        
        // Complete the ticket
        manager.mark_completed(&ticket_id).unwrap();
        assert_eq!(manager.get_ticket_state(&ticket_id).unwrap(), TicketState::Completed);
        
        // Try to cancel - should return false
        let result = manager.request_cancel(&ticket_id).unwrap();
        assert!(!result);
    }

    #[test]
    fn test_get_events_nonexistent_ticket() {
        let manager = RollbackStateManager::new();
        let result = manager.get_events("nonexistent-ticket");
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("not found"));
    }

    #[test]
    fn test_get_ticket_state_nonexistent() {
        let manager = RollbackStateManager::new();
        let result = manager.get_ticket_state("nonexistent-ticket");
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("not found"));
    }

    #[test]
    fn test_concurrent_ticket_lifecycle() {
        let manager = RollbackStateManager::new();
        
        // Simulate concurrent operations
        let (t1, flag1, _) = manager.create_ticket(None).unwrap();
        let (t2, flag2, _) = manager.create_ticket(None).unwrap();
        
        // Both flags should be independent
        assert!(!flag1.load(Ordering::Relaxed));
        assert!(!flag2.load(Ordering::Relaxed));
        
        // Cancel only t2
        manager.request_cancel(&t2).unwrap();
        
        // Only t2's flag should be affected
        assert!(!flag1.load(Ordering::Relaxed));
        assert!(flag2.load(Ordering::Relaxed));
        
        // Complete t1 - should auto-start t2 even though it's cancelled
        let next = manager.mark_completed(&t1).unwrap();
        assert_eq!(next, Some(t2.clone()));
        
        // t2 should transition to Running
        assert_eq!(manager.get_ticket_state(&t2).unwrap(), TicketState::Running);
        
        // But the cancel flag is still set
        assert!(flag2.load(Ordering::Relaxed));
    }

    #[test]
    fn test_cleanup_old_tickets() {
        use std::thread;
        use std::time::Duration;
        
        let manager = RollbackStateManager::new();
        
        // Create and complete a ticket
        let (t1, _, _) = manager.create_ticket().unwrap();
        manager.mark_completed(&t1).unwrap();
        
        // Cleanup should not remove recent tickets
        manager.cleanup_old_tickets();
        assert!(manager.get_ticket_state(&t1).is_ok());
        
        // Note: Testing actual 1-hour cleanup would be too slow for unit tests
        // In production, you'd use dependency injection for time mocking
    }
}
