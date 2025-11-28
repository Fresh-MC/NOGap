/**
 * Stage 7 Queue View Component (Optional)
 * 
 * Displays running ticket and up to 3 queued tickets with positions.
 */

import { rollbackStore } from "./rollbackStore";

interface QueueTicket {
  ticketId: string;
  position: number;
  state: string;
}

export class QueueView {
  private container: HTMLElement;
  private unsubscribe: (() => void) | null = null;

  constructor(containerId: string) {
    const container = document.getElementById(containerId);
    if (!container) {
      throw new Error(`Container element #${containerId} not found`);
    }
    this.container = container;

    this.render();
    this.subscribeToStore();
  }

  private render() {
    this.container.innerHTML = `
      <div class="queue-view">
        <div class="queue-header">
          <h4>Rollback Queue</h4>
          <span class="queue-info">Max 1 running + 3 queued</span>
        </div>
        
        <div class="queue-content" id="queue-content">
          <div class="queue-empty">
            <p>No active rollback operations.</p>
          </div>
        </div>
      </div>
    `;
  }

  private subscribeToStore() {
    this.unsubscribe = rollbackStore.subscribe(() => {
      this.updateQueue();
    });
    this.updateQueue(); // Initial update
  }

  private updateQueue() {
    const state = rollbackStore.getState();
    const queueContent = document.getElementById("queue-content");
    
    if (!queueContent) return;

    // Build queue display
    if (!state.ticketId || state.state === null) {
      queueContent.innerHTML = `
        <div class="queue-empty">
          <p>No active rollback operations.</p>
        </div>
      `;
      return;
    }

    let html = "";

    // Show running ticket
    if (state.state === "Running") {
      html += this.renderQueueItem({
        ticketId: state.ticketId,
        position: 0,
        state: "Running",
      }, true);
    }

    // Show queued ticket
    if (state.state === "Queued" && state.queuePosition !== null) {
      html += this.renderQueueItem({
        ticketId: state.ticketId,
        position: state.queuePosition,
        state: "Queued",
      }, false);
    }

    // Show completed/cancelled/error state
    if (state.state === "Completed" || state.state === "Cancelled" || state.state === "Error") {
      html += this.renderQueueItem({
        ticketId: state.ticketId,
        position: 0,
        state: state.state,
      }, false);
    }

    queueContent.innerHTML = `<div class="queue-list">${html}</div>`;
  }

  private renderQueueItem(ticket: QueueTicket, isRunning: boolean): string {
    const stateClass = `queue-item-${ticket.state.toLowerCase()}`;
    const positionLabel = isRunning
      ? '<span class="queue-position running">Active</span>'
      : `<span class="queue-position">Position: ${ticket.position}</span>`;

    const icon = this.getIconForState(ticket.state);

    return `
      <div class="queue-item ${stateClass}">
        <div class="queue-item-icon">${icon}</div>
        <div class="queue-item-content">
          <div class="queue-item-header">
            <span class="queue-item-id">${this.formatTicketId(ticket.ticketId)}</span>
            ${positionLabel}
          </div>
          <div class="queue-item-state">${ticket.state}</div>
        </div>
      </div>
    `;
  }

  private getIconForState(state: string): string {
    switch (state) {
      case "Running":
        return `<svg width="24" height="24" viewBox="0 0 16 16" fill="currentColor" class="spinner">
          <path d="M8 1.5a.5.5 0 0 1 .5.5v2a.5.5 0 0 1-1 0V2a.5.5 0 0 1 .5-.5zM8 12.5a.5.5 0 0 1 .5.5v2a.5.5 0 0 1-1 0v-2a.5.5 0 0 1 .5-.5zM14 8a.5.5 0 0 1-.5.5h-2a.5.5 0 0 1 0-1h2a.5.5 0 0 1 .5.5zM4.5 8a.5.5 0 0 1-.5.5H2a.5.5 0 0 1 0-1h2a.5.5 0 0 1 .5.5z"/>
        </svg>`;
      case "Queued":
        return `<svg width="24" height="24" viewBox="0 0 16 16" fill="currentColor">
          <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zM8 14A6 6 0 1 1 8 2a6 6 0 0 1 0 12z"/>
          <path d="M8 4a.5.5 0 0 1 .5.5v3.3l2.4 1.4a.5.5 0 1 1-.5.8l-2.5-1.5A.5.5 0 0 1 7.5 8V4.5A.5.5 0 0 1 8 4z"/>
        </svg>`;
      case "Completed":
        return `<svg width="24" height="24" viewBox="0 0 16 16" fill="currentColor">
          <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm3.5 5.5l-4 4a.5.5 0 0 1-.7 0l-2-2a.5.5 0 1 1 .7-.7L7 9.3l3.6-3.6a.5.5 0 1 1 .7.7z"/>
        </svg>`;
      case "Cancelled":
        return `<svg width="24" height="24" viewBox="0 0 16 16" fill="currentColor">
          <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm2.5 4.5L8 8l2.5 2.5-.7.7L7.3 8.7 4.8 11.2l-.7-.7L6.6 8 4.1 5.5l.7-.7L7.3 7.3l2.5-2.5.7.7z"/>
        </svg>`;
      case "Error":
        return `<svg width="24" height="24" viewBox="0 0 16 16" fill="currentColor">
          <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zM8 5a.5.5 0 0 1 .5.5v3a.5.5 0 0 1-1 0v-3A.5.5 0 0 1 8 5zm0 5.5a.8.8 0 1 1 0 1.6.8.8 0 0 1 0-1.6z"/>
        </svg>`;
      default:
        return "";
    }
  }

  private formatTicketId(ticketId: string): string {
    // Shorten ticket ID for display (e.g., "rollback-1234567890" -> "rollback-...7890")
    if (ticketId.length > 20) {
      return ticketId.substring(0, 12) + "..." + ticketId.substring(ticketId.length - 4);
    }
    return ticketId;
  }

  public dispose() {
    if (this.unsubscribe) {
      this.unsubscribe();
    }
  }
}
