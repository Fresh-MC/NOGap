/**
 * Stage 7 Rollback Store - Frontend state management for rollback queue system
 * 
 * This module provides a reactive store for managing rollback operations,
 * including ticket state, progress events, and queue position tracking.
 */

import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

// Type definitions matching backend DTOs

export type TicketState = "Queued" | "Running" | "Completed" | "Cancelled" | "Error";

export interface ProgressEvent {
  timestamp: string;
  level: "info" | "warn" | "error";
  kind: string;
  message: string;
  details: Record<string, any>;
}

export interface StartRollbackResponse {
  ticket_id: string;
  state: TicketState;
  queue_position: number | null;
  timestamp: string;
  message: string;
}

export interface TicketStatusResponse {
  ticket_id: string;
  state: TicketState;
  queue_position: number | null;
}

export interface TicketEventsResponse {
  ticket_id: string;
  events: ProgressEvent[];
}

export interface CancelRollbackResponse {
  ticket_id: string;
  state: TicketState;
  message: string;
}

// Rollback store state
class RollbackStore {
  private ticketId: string | null = null;
  private state: TicketState | null = null;
  private queuePosition: number | null = null;
  private events: ProgressEvent[] = [];
  private listeners: Set<() => void> = new Set();
  private unlistenProgress: (() => void) | null = null;
  private unlistenComplete: (() => void) | null = null;
  private unlistenError: (() => void) | null = null;
  private unlistenCancelled: (() => void) | null = null;

  constructor() {
    this.initializeEventListeners();
  }

  /**
   * Initialize Tauri event listeners for rollback events
   */
  private async initializeEventListeners() {
    // Listen for progress events
    this.unlistenProgress = await listen<any>("rollback-progress", (event) => {
      console.log("[RollbackStore] Progress event:", event.payload);
      
      if (event.payload.ticket_id === this.ticketId) {
        const progressEvent: ProgressEvent = {
          timestamp: new Date().toISOString(),
          level: this.inferLevel(event.payload.status),
          kind: "rollback",
          message: event.payload.message || "Processing...",
          details: {
            item_id: event.payload.item_id,
            status: event.payload.status,
          },
        };
        
        this.events.push(progressEvent);
        this.notifyListeners();
      }
    });

    // Listen for completion events
    this.unlistenComplete = await listen<any>("rollback-complete", (event) => {
      console.log("[RollbackStore] Complete event:", event.payload);
      
      if (event.payload.ticket_id === this.ticketId) {
        this.state = "Completed";
        this.queuePosition = null;
        
        const restored = event.payload.restored || 0;
        const failed = event.payload.failed || 0;
        const total = restored + failed;
        
        let message: string;
        if (total === 0) {
          message = "No changes available to rollback";
        } else if (failed === 0) {
          message = `Rollback complete: restored ${restored} change${restored !== 1 ? 's' : ''}`;
        } else {
          message = `Rollback complete: restored ${restored}, ${failed} failed`;
        }
        
        const completionEvent: ProgressEvent = {
          timestamp: new Date().toISOString(),
          level: total === 0 ? "warn" : (failed > 0 ? "warn" : "info"),
          kind: "completion",
          message: message,
          details: {
            restored: restored,
            failed: failed,
            total: total,
          },
        };
        
        this.events.push(completionEvent);
        this.notifyListeners();
      }
    });

    // Listen for error events
    this.unlistenError = await listen<any>("rollback-error", (event) => {
      console.log("[RollbackStore] Error event:", event.payload);
      
      if (event.payload.ticket_id === this.ticketId) {
        this.state = "Error";
        this.queuePosition = null;
        
        const errorEvent: ProgressEvent = {
          timestamp: new Date().toISOString(),
          level: "error",
          kind: "error",
          message: event.payload.message || "Rollback failed",
          details: {},
        };
        
        this.events.push(errorEvent);
        this.notifyListeners();
      }
    });

    // Listen for cancellation events
    this.unlistenCancelled = await listen<any>("rollback-cancelled", (event) => {
      console.log("[RollbackStore] Cancelled event:", event.payload);
      
      if (event.payload.ticket_id === this.ticketId) {
        this.state = "Cancelled";
        this.queuePosition = null;
        
        const cancelEvent: ProgressEvent = {
          timestamp: new Date().toISOString(),
          level: "warn",
          kind: "cancellation",
          message: "Rollback was cancelled",
          details: {},
        };
        
        this.events.push(cancelEvent);
        this.notifyListeners();
      }
    });
  }

  /**
   * Infer event level from status string
   */
  private inferLevel(status: string): "info" | "warn" | "error" {
    if (status === "failed") return "error";
    if (status === "skipped") return "warn";
    return "info";
  }

  /**
   * Subscribe to store changes
   */
  public subscribe(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  /**
   * Notify all listeners of state changes
   */
  private notifyListeners() {
    this.listeners.forEach((listener) => listener());
  }

  /**
   * Start a new rollback operation
   */
  public async startRollback(sessionId?: string, resolvedOnly: boolean = true): Promise<void> {
    console.log("[RollbackStore] Starting rollback...");

    try {
      const response: StartRollbackResponse = await invoke("api_start_rollback", {
        request: {
          session_id: sessionId || null,
          resolved_only: resolvedOnly,
        },
      });

      console.log("[RollbackStore] Rollback started:", response);

      this.ticketId = response.ticket_id;
      this.state = response.state;
      this.queuePosition = response.queue_position;
      this.events = [];

      // Add initial event
      this.events.push({
        timestamp: response.timestamp,
        level: "info",
        kind: "start",
        message: response.message,
        details: { queue_position: response.queue_position },
      });

      this.notifyListeners();
    } catch (error) {
      console.error("[RollbackStore] Failed to start rollback:", error);
      throw error;
    }
  }

  /**
   * Get current status of the ticket
   */
  public async refreshStatus(): Promise<void> {
    if (!this.ticketId) {
      throw new Error("No active ticket");
    }

    console.log("[RollbackStore] Refreshing status for ticket:", this.ticketId);

    try {
      const response: TicketStatusResponse = await invoke("api_get_ticket_status", {
        ticketId: this.ticketId,
      });

      console.log("[RollbackStore] Status refreshed:", response);

      this.state = response.state;
      this.queuePosition = response.queue_position;

      this.notifyListeners();
    } catch (error) {
      console.error("[RollbackStore] Failed to refresh status:", error);
      throw error;
    }
  }

  /**
   * Fetch all events for the current ticket
   */
  public async fetchEvents(): Promise<void> {
    if (!this.ticketId) {
      throw new Error("No active ticket");
    }

    console.log("[RollbackStore] Fetching events for ticket:", this.ticketId);

    try {
      const response: TicketEventsResponse = await invoke("api_get_ticket_events", {
        ticketId: this.ticketId,
      });

      console.log("[RollbackStore] Events fetched:", response.events.length);

      this.events = response.events;

      this.notifyListeners();
    } catch (error) {
      console.error("[RollbackStore] Failed to fetch events:", error);
      throw error;
    }
  }

  /**
   * Cancel the current rollback operation
   */
  public async cancelRollback(): Promise<void> {
    if (!this.ticketId) {
      throw new Error("No active ticket");
    }

    console.log("[RollbackStore] Cancelling rollback:", this.ticketId);

    try {
      const response: CancelRollbackResponse = await invoke("api_cancel_rollback", {
        ticketId: this.ticketId,
      });

      console.log("[RollbackStore] Cancellation response:", response);

      this.state = response.state;
      
      // Add cancellation event
      this.events.push({
        timestamp: new Date().toISOString(),
        level: "warn",
        kind: "cancellation",
        message: response.message,
        details: {},
      });

      this.notifyListeners();
    } catch (error) {
      console.error("[RollbackStore] Failed to cancel rollback:", error);
      throw error;
    }
  }

  /**
   * Reset the store state
   */
  public reset() {
    this.ticketId = null;
    this.state = null;
    this.queuePosition = null;
    this.events = [];
    this.notifyListeners();
  }

  /**
   * Get current store state (for UI consumption)
   */
  public getState() {
    return {
      ticketId: this.ticketId,
      state: this.state,
      queuePosition: this.queuePosition,
      events: [...this.events],
      isActive: this.state === "Running" || this.state === "Queued",
      canCancel: this.state === "Running" || this.state === "Queued",
    };
  }

  /**
   * Cleanup event listeners
   */
  public dispose() {
    if (this.unlistenProgress) this.unlistenProgress();
    if (this.unlistenComplete) this.unlistenComplete();
    if (this.unlistenError) this.unlistenError();
    if (this.unlistenCancelled) this.unlistenCancelled();
    
    this.listeners.clear();
  }
}

// Export singleton instance
export const rollbackStore = new RollbackStore();
