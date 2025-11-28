//! Stage 7 API Integration Tests
//!
//! Tests for the rollback API endpoints and frontend integration.

#[cfg(test)]
mod tests {
    use crate::rollback_dto::*;
    use crate::rollback_state::RollbackStateManager;
    use serde_json::json;

    #[test]
    fn test_start_rollback_request_deserialization() {
        // Test with all fields
        let json = r#"{
            "session_id": "test-session",
            "resolved_only": false
        }"#;
        let req: StartRollbackRequest = serde_json::from_str(json).unwrap();
        assert_eq!(req.session_id, Some("test-session".to_string()));
        assert_eq!(req.resolved_only, false);

        // Test with defaults
        let json = r#"{}"#;
        let req: StartRollbackRequest = serde_json::from_str(json).unwrap();
        assert_eq!(req.session_id, None);
        assert_eq!(req.resolved_only, true);
    }

    #[test]
    fn test_start_rollback_response_serialization() {
        let response = StartRollbackResponse {
            ticket_id: "rollback-123".to_string(),
            state: TicketStateDTO::Running,
            queue_position: None,
            timestamp: "2025-01-15T10:30:00Z".to_string(),
            message: "Rollback started".to_string(),
        };

        let json = serde_json::to_value(&response).unwrap();
        assert_eq!(json["ticket_id"], "rollback-123");
        assert_eq!(json["state"], "Running");
        assert_eq!(json["queue_position"], json!(null));
    }

    #[test]
    fn test_ticket_status_response_serialization() {
        let response = TicketStatusResponse {
            ticket_id: "rollback-456".to_string(),
            state: TicketStateDTO::Queued,
            queue_position: Some(2),
        };

        let json = serde_json::to_value(&response).unwrap();
        assert_eq!(json["ticket_id"], "rollback-456");
        assert_eq!(json["state"], "Queued");
        assert_eq!(json["queue_position"], 2);
    }

    #[test]
    fn test_progress_event_dto_serialization() {
        let event = ProgressEventDTO {
            timestamp: "2025-01-15T10:30:01Z".to_string(),
            level: EventLevel::Info,
            kind: "file_rollback".to_string(),
            message: "File restored".to_string(),
            details: json!({
                "item_id": 42,
                "path": "/test/file"
            }),
        };

        let json = serde_json::to_value(&event).unwrap();
        assert_eq!(json["level"], "info");
        assert_eq!(json["kind"], "file_rollback");
        assert_eq!(json["message"], "File restored");
    }

    #[test]
    fn test_cancel_rollback_response_serialization() {
        let response = CancelRollbackResponse {
            ticket_id: "rollback-789".to_string(),
            state: TicketStateDTO::Cancelled,
            message: "Ticket removed from queue".to_string(),
        };

        let json = serde_json::to_value(&response).unwrap();
        assert_eq!(json["ticket_id"], "rollback-789");
        assert_eq!(json["state"], "Cancelled");
    }

    #[test]
    fn test_rollback_event_variants() {
        // Test progress event
        let event = RollbackEvent::RollbackProgress {
            ticket_id: "test-1".to_string(),
            event: ProgressEventDTO {
                timestamp: "2025-01-15T10:30:00Z".to_string(),
                level: EventLevel::Info,
                kind: "test".to_string(),
                message: "Test event".to_string(),
                details: json!({}),
            },
        };
        let json = serde_json::to_value(&event).unwrap();
        assert_eq!(json["type"], "rollback-progress");

        // Test complete event
        let event = RollbackEvent::RollbackComplete {
            ticket_id: "test-2".to_string(),
            restored: 10,
            failed: 2,
        };
        let json = serde_json::to_value(&event).unwrap();
        assert_eq!(json["type"], "rollback-complete");
        assert_eq!(json["restored"], 10);

        // Test error event
        let event = RollbackEvent::RollbackError {
            ticket_id: "test-3".to_string(),
            message: "Test error".to_string(),
        };
        let json = serde_json::to_value(&event).unwrap();
        assert_eq!(json["type"], "rollback-error");

        // Test cancelled event
        let event = RollbackEvent::RollbackCancelled {
            ticket_id: "test-4".to_string(),
        };
        let json = serde_json::to_value(&event).unwrap();
        assert_eq!(json["type"], "rollback-cancelled");
    }

    #[test]
    fn test_ticket_state_dto_conversion() {
        use crate::rollback_state::TicketState;

        let internal = TicketState::Queued;
        let dto: TicketStateDTO = internal.into();
        assert_eq!(dto, TicketStateDTO::Queued);

        let internal = TicketState::Running;
        let dto: TicketStateDTO = internal.into();
        assert_eq!(dto, TicketStateDTO::Running);

        let internal = TicketState::Completed;
        let dto: TicketStateDTO = internal.into();
        assert_eq!(dto, TicketStateDTO::Completed);

        let internal = TicketState::Cancelled;
        let dto: TicketStateDTO = internal.into();
        assert_eq!(dto, TicketStateDTO::Cancelled);
    }

    #[test]
    fn test_progress_event_dto_from_rollback_progress() {
        use crate::rollback_state::RollbackProgress;

        // Test info level (restored)
        let progress = RollbackProgress {
            ticket_id: "test-123".to_string(),
            item_id: 1,
            status: "restored".to_string(),
            message: "File restored".to_string(),
        };
        let dto: ProgressEventDTO = progress.into();
        assert_eq!(dto.level, EventLevel::Info);
        assert_eq!(dto.message, "File restored");

        // Test error level (failed)
        let progress = RollbackProgress {
            ticket_id: "test-456".to_string(),
            item_id: 2,
            status: "failed".to_string(),
            message: "File restore failed".to_string(),
        };
        let dto: ProgressEventDTO = progress.into();
        assert_eq!(dto.level, EventLevel::Error);

        // Test warn level (skipped)
        let progress = RollbackProgress {
            ticket_id: "test-789".to_string(),
            item_id: 3,
            status: "skipped".to_string(),
            message: "File skipped".to_string(),
        };
        let dto: ProgressEventDTO = progress.into();
        assert_eq!(dto.level, EventLevel::Warn);
    }

    #[test]
    fn test_api_flow_simulation() {
        // This test simulates the API flow without actual Tauri invocation

        // 1. Create state manager
        let state = RollbackStateManager::new();

        // 2. Create ticket (simulating POST /rollback/start)
        let result = state.create_ticket(None);
        assert!(result.is_ok());
        let (ticket_id, _cancel_flag, position) = result.unwrap();
        assert_eq!(position, 0); // First ticket should start immediately

        // 3. Check ticket status (simulating GET /rollback/status/{id})
        let ticket_state = state.get_ticket_state(&ticket_id);
        assert!(ticket_state.is_ok());

        // 4. Add progress events (simulating worker updates)
        let progress = crate::rollback_state::RollbackProgress {
            ticket_id: ticket_id.clone(),
            item_id: 1,
            status: "restored".to_string(),
            message: "File restored".to_string(),
        };
        let result = state.add_progress_event(&ticket_id, progress);
        assert!(result.is_ok());

        // 5. Get events (simulating GET /rollback/events/{id})
        let events = state.get_events(&ticket_id);
        assert!(events.is_ok());
        assert_eq!(events.unwrap().len(), 1);

        // 6. Cancel ticket (simulating POST /rollback/cancel/{id})
        let result = state.request_cancel(&ticket_id);
        assert!(result.is_ok());

        // 7. Mark completed
        let result = state.mark_completed(&ticket_id);
        assert!(result.is_ok());
    }

    #[test]
    fn test_queue_overflow_scenario() {
        let state = RollbackStateManager::new();

        // Create 4 tickets (1 running + 3 queued)
        let t1 = state.create_ticket(None);
        assert!(t1.is_ok());
        let (ticket1, _, pos1) = t1.unwrap();
        assert_eq!(pos1, 0); // Running

        let t2 = state.create_ticket(None);
        assert!(t2.is_ok());
        let (_, _, pos2) = t2.unwrap();
        assert_eq!(pos2, 1); // Queued #1

        let t3 = state.create_ticket(None);
        assert!(t3.is_ok());
        let (_, _, pos3) = t3.unwrap();
        assert_eq!(pos3, 2); // Queued #2

        let t4 = state.create_ticket(None);
        assert!(t4.is_ok());
        let (_, _, pos4) = t4.unwrap();
        assert_eq!(pos4, 3); // Queued #3

        // 5th ticket should fail (queue full)
        let t5 = state.create_ticket(None);
        assert!(t5.is_err());
        assert!(t5.unwrap_err().contains("Queue full"));

        // Complete first ticket to free up queue
        let _ = state.mark_completed(&ticket1);

        // Now 5th ticket should succeed
        let t5 = state.create_ticket(None);
        assert!(t5.is_ok());
    }

    #[test]
    fn test_event_level_inference() {
        // Test info level
        assert_eq!(
            ProgressEventDTO::from(crate::rollback_state::RollbackProgress {
                ticket_id: "test".to_string(),
                item_id: 1,
                status: "restored".to_string(),
                message: "OK".to_string(),
            })
            .level,
            EventLevel::Info
        );

        // Test error level
        assert_eq!(
            ProgressEventDTO::from(crate::rollback_state::RollbackProgress {
                ticket_id: "test".to_string(),
                item_id: 2,
                status: "failed".to_string(),
                message: "Error".to_string(),
            })
            .level,
            EventLevel::Error
        );

        // Test warn level
        assert_eq!(
            ProgressEventDTO::from(crate::rollback_state::RollbackProgress {
                ticket_id: "test".to_string(),
                item_id: 3,
                status: "skipped".to_string(),
                message: "Skipped".to_string(),
            })
            .level,
            EventLevel::Warn
        );
    }
}
