# Stage 6 Rollback Queue - Usage Examples

This document demonstrates the FIFO queue system for rollback operations with progress streaming and event replay.

## Architecture Overview

```
Frontend                Tauri Commands              State Manager           Worker Thread
   |                          |                          |                          |
   |-- start_rollback() ----->|                          |                          |
   |                          |-- create_ticket() ------>|                          |
   |                          |<-- (id, flag, pos=0) ----|                          |
   |                          |                          |                          |
   |                          |-- spawn_worker() --------|------------------------->|
   |<-- {ticket_id, pos=0} ---|                          |                          |
   |                          |                          |                          |
   |                          |                          |<-- add_progress_event() -|
   |<-- "rollback-progress" --|<-- emit() ---------------|                          |
   |                          |                          |                          |
   |                          |                          |<-- mark_completed() -----|
   |                          |                          |-- Some(next_id) -------->|
   |                          |                          |                    [auto-start]
   |<-- "rollback-complete" --|<-- emit() ---------------|                          |
```

## Example 1: Immediate Start (No Queue)

### JavaScript Frontend
```javascript
import { invoke, listen } from '@tauri-apps/api';

async function startRollback() {
  // Listen for progress events
  const unlistenProgress = await listen('rollback-progress', (event) => {
    console.log(`Progress: Item ${event.payload.item_id} - ${event.payload.status}`);
    console.log(`  Message: ${event.payload.message}`);
  });

  // Listen for completion
  const unlistenComplete = await listen('rollback-complete', (event) => {
    console.log(`Rollback complete: ${event.payload.restored} restored, ${event.payload.failed} failed`);
    unlistenProgress();
    unlistenComplete();
  });

  // Start rollback
  try {
    const ack = await invoke('start_rollback', { resolvedOnly: true });
    console.log(`Started: ${ack.message}`);
    console.log(`Ticket ID: ${ack.ticket_id}`);
    console.log(`Position: 0 (immediate start)`);
  } catch (error) {
    console.error('Failed to start rollback:', error);
    unlistenProgress();
    unlistenComplete();
  }
}
```

### Expected Output
```
Started: Rollback started immediately. Monitor 'rollback-progress' and 'rollback-complete' events.
Ticket ID: rollback-1732723456789
Position: 0 (immediate start)

Progress: Item 1 - OK
  Message: /etc/config/file1.conf
Progress: Item 2 - OK
  Message: /etc/config/file2.conf
Progress: Item 3 - FAILED
  Message: Permission denied

Rollback complete: 2 restored, 1 failed
```

## Example 2: Queued Tickets

### JavaScript Frontend
```javascript
async function demonstrateQueue() {
  // Start first rollback (will run immediately)
  const ack1 = await invoke('start_rollback', { resolvedOnly: true });
  console.log(`Ticket 1: ${ack1.ticket_id}, position: 0`);

  // Start second rollback (will queue)
  const ack2 = await invoke('start_rollback', { resolvedOnly: true });
  console.log(`Ticket 2: ${ack2.ticket_id}, position: 1`);

  // Start third rollback (will queue)
  const ack3 = await invoke('start_rollback', { resolvedOnly: true });
  console.log(`Ticket 3: ${ack3.ticket_id}, position: 2`);

  // Try to start fourth (queue full - will fail)
  try {
    const ack4 = await invoke('start_rollback', { resolvedOnly: true });
  } catch (error) {
    console.error('Expected error:', error); // "Queue full: maximum 3 queued tickets allowed"
  }
}
```

### Backend Logs
```
[INFO][tauri-rollback] Created ticket rollback-1732723456789 (starting immediately)
[INFO][tauri-rollback] Worker started for ticket: rollback-1732723456789

[INFO][tauri-rollback] Created ticket rollback-1732723456790 (queued at position 1)

[INFO][tauri-rollback] Created ticket rollback-1732723456791 (queued at position 2)

[DEBUG][tauri-rollback] Queue full (3/3), rejecting ticket
```

## Example 3: Auto-Start Next Ticket

### Sequence Diagram
```
Ticket1 (Running)  -->  [Complete]
                           |
                           v
                    mark_completed()
                           |
                           v
                    Returns: Some(ticket2_id)
                           |
                           v
                    spawn_worker(ticket2)
                           |
                           v
Ticket2 (Queued)    -->  [Running]  -->  [Complete]
                                           |
                                           v
                                    Returns: Some(ticket3_id)
                                           |
                                           v
Ticket3 (Queued)    -->  [Running]  -->  [Complete]
                                           |
                                           v
                                    Returns: None (queue empty)
```

### Backend Implementation
```rust
// In finalize_and_auto_start()
match state_manager.mark_completed(ticket_id) {
    Ok(Some(next_ticket_id)) => {
        println!("[INFO] Auto-starting next queued ticket: {}", next_ticket_id);
        
        if let Some(next_cancel_flag) = state_manager.get_cancel_flag(&next_ticket_id) {
            std::thread::spawn(move || {
                execute_rollback_worker(
                    next_ticket_id,
                    next_cancel_flag,
                    true,
                    state_manager,
                    app_handle,
                );
            });
        }
    }
    Ok(None) => {
        println!("[DEBUG] No queued tickets to auto-start");
    }
    Err(e) => {
        println!("[ERROR] Failed to mark ticket completed: {}", e);
    }
}
```

## Example 4: Cancellation

### Cancel Queued Ticket
```javascript
async function cancelQueuedTicket(ticketId) {
  try {
    const result = await invoke('cancel_rollback', { ticketId });
    console.log(result); // "Ticket rollback-123 removed from queue."
    
    // Verify state
    const status = await invoke('get_ticket_status', { ticketId });
    console.log(status); // { ticket_id: "rollback-123", state: "cancelled", position: 0 }
  } catch (error) {
    console.error('Cancellation failed:', error);
  }
}
```

### Cancel Running Ticket
```javascript
async function cancelRunningTicket(ticketId) {
  // Listen for cancellation event
  const unlisten = await listen('rollback-cancelled', (event) => {
    console.log(`Rollback cancelled: ${event.payload.ticket_id}`);
    unlisten();
  });

  try {
    const result = await invoke('cancel_rollback', { ticketId });
    console.log(result); // "Cancellation requested for ticket rollback-123. Worker will stop cooperatively."
    
    // Worker checks cancel flag between items and stops
    // Eventually emits "rollback-cancelled" event
  } catch (error) {
    console.error('Cancellation failed:', error);
    unlisten();
  }
}
```

## Example 5: Event Replay

### Retrieve Progress History
```javascript
async function replayProgress(ticketId) {
  try {
    const events = await invoke('get_ticket_events', { ticketId });
    
    console.log(`Retrieved ${events.length} events for ticket ${ticketId}:`);
    events.forEach((event, index) => {
      console.log(`  ${index + 1}. Item ${event.item_id}: ${event.status} - ${event.message}`);
    });
    
    // Example: Find all failed items
    const failures = events.filter(e => e.status === 'FAILED');
    console.log(`\nTotal failures: ${failures.length}`);
  } catch (error) {
    console.error('Failed to retrieve events:', error);
  }
}
```

### Expected Output
```
Retrieved 25 events for ticket rollback-1732723456789:
  1. Item 1: OK - /etc/config/file1.conf
  2. Item 2: OK - /etc/config/file2.conf
  3. Item 3: FAILED - Permission denied
  4. Item 4: OK - /etc/config/file3.conf
  ...
  25. Item 25: OK - /etc/config/file25.conf

Total failures: 3
```

## Example 6: Get Ticket Status

### Query Ticket State
```javascript
async function checkTicketStatus(ticketId) {
  try {
    const status = await invoke('get_ticket_status', { ticketId });
    
    console.log(`Ticket: ${status.ticket_id}`);
    console.log(`State: ${status.state}`); // "queued" | "running" | "completed" | "cancelled"
    console.log(`Position: ${status.position}`); // 0 if running/completed, 1-3 if queued
    
    // Handle different states
    switch (status.state) {
      case 'queued':
        console.log(`Waiting in queue (position ${status.position})`);
        break;
      case 'running':
        console.log('Currently processing...');
        break;
      case 'completed':
        console.log('Finished successfully');
        break;
      case 'cancelled':
        console.log('Was cancelled');
        break;
    }
  } catch (error) {
    console.error('Ticket not found:', error);
  }
}
```

## Example 7: Error Handling

### Comprehensive Error Handling
```javascript
async function robustRollback() {
  let ticketId = null;
  
  // Set up event listeners
  const cleanups = [];
  
  try {
    // Listen for all rollback events
    cleanups.push(await listen('rollback-progress', handleProgress));
    cleanups.push(await listen('rollback-complete', handleComplete));
    cleanups.push(await listen('rollback-error', handleError));
    cleanups.push(await listen('rollback-cancelled', handleCancelled));
    
    // Start rollback
    const ack = await invoke('start_rollback', { resolvedOnly: true });
    ticketId = ack.ticket_id;
    
    if (ack.message.includes('queued')) {
      console.log('Rollback queued, will start automatically');
    }
    
  } catch (error) {
    if (error.includes('Queue full')) {
      console.error('Too many rollbacks in progress. Please wait.');
    } else if (error.includes('Administrator privileges')) {
      console.error('Please run as administrator');
    } else {
      console.error('Unexpected error:', error);
    }
    
    // Cleanup listeners
    cleanups.forEach(cleanup => cleanup());
  }
  
  return ticketId;
}

function handleProgress(event) {
  console.log(`[${event.payload.ticket_id}] Item ${event.payload.item_id}: ${event.payload.status}`);
}

function handleComplete(event) {
  console.log(`Rollback ${event.payload.ticket_id} completed`);
  console.log(`Success: ${event.payload.restored}, Failed: ${event.payload.failed}`);
}

function handleError(event) {
  console.error(`Rollback ${event.payload.ticket_id} failed`);
}

function handleCancelled(event) {
  console.warn(`Rollback ${event.payload.ticket_id} was cancelled`);
}
```

## Configuration

### Queue Limits
```rust
// In rollback_state.rs
const MAX_QUEUED_TICKETS: usize = 3;       // Maximum tickets in queue
const MAX_EVENTS_PER_TICKET: usize = 1000; // Event replay buffer size
```

### Adjust Limits (if needed)
To change queue capacity, modify `MAX_QUEUED_TICKETS` in `rollback_state.rs`:
```rust
const MAX_QUEUED_TICKETS: usize = 5; // Allow 5 queued tickets
```

**Note:** Higher limits increase memory usage (1000 events × queue size).

## Testing

### Run Unit Tests
```bash
# Test rollback_state.rs queue logic
cargo test --package nogap_dashboard --lib rollback_state

# Test rollback_commands.rs integration
cargo test --package nogap_dashboard --lib rollback_commands

# Run all tests
cargo test --package nogap_dashboard --lib
```

### Manual Testing Checklist
- [ ] Start rollback with no queue → immediate execution
- [ ] Start 4 rollbacks → 1 running, 3 queued, 4th rejected
- [ ] Cancel queued ticket → removed from queue
- [ ] Cancel running ticket → stops cooperatively
- [ ] Complete rollback → next ticket auto-starts
- [ ] Retrieve progress events → max 1000 events
- [ ] Get ticket status → correct state and position

## Troubleshooting

### Queue Full Error
**Symptom:** `"Queue full: maximum 3 queued tickets allowed"`
**Solution:** Wait for running rollback to complete, or cancel queued tickets

### Missing Progress Events
**Symptom:** `get_ticket_events()` returns empty array
**Solution:** Ensure worker uses `rollback_last_session_with_progress()` with callback

### Auto-Start Not Working
**Symptom:** Queued tickets remain Queued after completion
**Solution:** Verify `finalize_and_auto_start()` is called in worker thread

### Cancellation Not Stopping
**Symptom:** Running ticket continues after cancellation
**Solution:** Ensure nogap_core checks cancel flag between items

## Best Practices

1. **Always handle queue-full errors** - Provide user feedback
2. **Listen before invoking** - Set up event listeners before starting rollback
3. **Store ticket IDs** - Keep track of tickets for cancellation/status queries
4. **Use event replay** - Retrieve history for debugging or user display
5. **Cleanup listeners** - Remove event listeners after completion
6. **Check privileges** - Windows requires administrator rights
7. **Log ticket lifecycle** - Track ticket states for debugging

## Related Documentation

- `STAGE5_EVENTING_CANCELLATION_COMPLETE.md` - Stage 5 implementation details
- `nogap_core/src/engine.rs` - `rollback_last_session_with_progress()` API
- `src-tauri/src/rollback_state.rs` - Queue state management
- `src-tauri/src/rollback_commands.rs` - Tauri command handlers
