//! Integration tests for rollback state management
//! 
//! These tests verify the rollback state manager functionality
//! independently from the Tauri runtime.

use nogap_dashboard_lib::rollback_state::{RollbackStateManager, DbStatus, RollbackStartAck};

#[test]
fn test_create_ticket() {
    let manager = RollbackStateManager::new();
    let ticket_id = manager.create_ticket(None).expect("Failed to create ticket");
    assert!(ticket_id.starts_with("rollback-"));
    assert_eq!(manager.active_count(), 1);
    println!("[INFO] Created ticket: {}", ticket_id);
}

#[test]
fn test_concurrent_rollback_limit() {
    let manager = RollbackStateManager::new();
    
    // First ticket should succeed
    let ticket1 = manager.create_ticket(None).expect("First ticket should succeed");
    println!("[INFO] First ticket: {}", ticket1);
    
    // Second ticket should fail (concurrent limit)
    let result = manager.create_ticket(None);
    assert!(result.is_err());
    assert!(result.unwrap_err().contains("already in progress"));
    println!("[INFO] Correctly rejected second concurrent ticket");
    
    // Mark first as completed
    manager.mark_completed(&ticket1).unwrap();
    println!("[INFO] Completed first ticket");
    
    // Now second ticket should succeed
    let ticket2 = manager.create_ticket(None).expect("Second ticket should succeed after first completes");
    assert_ne!(ticket1, ticket2);
    println!("[INFO] Created second ticket after first completed: {}", ticket2);
}

#[test]
fn test_cancellation() {
    let manager = RollbackStateManager::new();
    let ticket_id = manager.create_ticket(None).unwrap();
    println!("[INFO] Created ticket for cancellation test: {}", ticket_id);
    
    // Initially not cancelled
    assert!(!manager.is_cancelled(&ticket_id));
    
    // Request cancellation
    let cancelled = manager.request_cancel(&ticket_id).unwrap();
    assert!(cancelled);
    println!("[INFO] Cancellation requested");
    
    // Should now be cancelled
    assert!(manager.is_cancelled(&ticket_id));
    println!("[INFO] Confirmed cancellation status");
    
    // Mark as completed
    manager.mark_completed(&ticket_id).unwrap();
    
    // Cannot cancel completed ticket
    let result = manager.request_cancel(&ticket_id).unwrap();
    assert!(!result);
    println!("[INFO] Correctly rejected cancellation of completed ticket");
}

#[test]
fn test_cancel_nonexistent_ticket() {
    let manager = RollbackStateManager::new();
    let result = manager.request_cancel("nonexistent-ticket");
    assert!(result.is_err());
    assert!(result.unwrap_err().contains("not found"));
    println!("[INFO] Correctly rejected cancellation of nonexistent ticket");
}

#[test]
fn test_active_count() {
    let manager = RollbackStateManager::new();
    assert_eq!(manager.active_count(), 0);
    println!("[INFO] Initial active count: 0");
    
    let (t1, _, _) = manager.create_ticket(None).unwrap();
    assert_eq!(manager.active_count(), 1);
    println!("[INFO] Active count after creation: 1");
    
    manager.mark_completed(&t1).unwrap();
    assert_eq!(manager.active_count(), 0);
    println!("[INFO] Active count after completion: 0");
}

#[test]
fn test_db_status_serialization() {
    let status = DbStatus {
        resolved_path: "E:\\NoGap\\snapshots.db".to_string(),
        was_migrated: true,
        migration_source: Some("C:\\ProgramData\\NoGap\\snapshots.db".to_string()),
        writable: true,
        size_bytes: Some(8192),
    };
    
    let json = serde_json::to_string(&status).expect("Failed to serialize");
    println!("[INFO] DbStatus JSON: {}", json);
    
    let deserialized: DbStatus = serde_json::from_str(&json).expect("Failed to deserialize");
    assert_eq!(deserialized.resolved_path, status.resolved_path);
    assert_eq!(deserialized.was_migrated, status.was_migrated);
    assert_eq!(deserialized.writable, status.writable);
}

#[test]
fn test_rollback_start_ack_serialization() {
    let ack = RollbackStartAck {
        ticket_id: "rollback-1234567890".to_string(),
        timestamp: "2025-01-15T10:30:00Z".to_string(),
        message: "Rollback initiated successfully".to_string(),
    };
    
    let json = serde_json::to_string(&ack).expect("Failed to serialize");
    println!("[INFO] RollbackStartAck JSON: {}", json);
    
    let deserialized: RollbackStartAck = serde_json::from_str(&json).expect("Failed to deserialize");
    assert_eq!(deserialized.ticket_id, ack.ticket_id);
    assert_eq!(deserialized.timestamp, ack.timestamp);
}
