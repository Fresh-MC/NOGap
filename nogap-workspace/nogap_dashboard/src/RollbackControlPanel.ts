/**
 * Stage 7 Rollback Control Panel Component
 * 
 * UI component for controlling rollback operations:
 * - Run Rollback button
 * - Cancel button
 * - Status display (Running, Queued #n, Completed)
 */

import { rollbackStore } from "./rollbackStore";

export class RollbackControlPanel {
  private container: HTMLElement;
  private runButton: HTMLButtonElement;
  private cancelButton: HTMLButtonElement;
  private statusDisplay: HTMLElement;
  private unsubscribe: (() => void) | null = null;

  constructor(containerId: string) {
    const container = document.getElementById(containerId);
    if (!container) {
      throw new Error(`Container element #${containerId} not found`);
    }
    this.container = container;

    this.render();
    this.attachEventListeners();
    this.subscribeToStore();
  }

  private render() {
    this.container.innerHTML = `
      <div class="rollback-control-panel">
        <div class="rollback-header">
          <h3>Rollback Operations</h3>
          <div class="rollback-status" id="rollback-status">
            <span class="status-badge status-idle">Idle</span>
          </div>
        </div>
        
        <div class="rollback-actions">
          <button id="run-rollback-btn" class="btn btn-primary">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
              <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm0 13A6 6 0 1 1 8 2a6 6 0 0 1 0 12z"/>
              <path d="M6.5 5.5a.5.5 0 0 0-1 0v5a.5.5 0 0 0 .8.4l4-2.5a.5.5 0 0 0 0-.8l-4-2.5a.5.5 0 0 0-.3-.1z"/>
            </svg>
            Run Rollback
          </button>
          
          <button id="cancel-rollback-btn" class="btn btn-danger" disabled>
            <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
              <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zM5.5 5.5L8 8l2.5-2.5.7.7L8.7 8.7l2.5 2.5-.7.7L8 9.3l-2.5 2.5-.7-.7L7.3 8.7 4.8 6.2l.7-.7z"/>
            </svg>
            Cancel
          </button>
          
          <button id="refresh-status-btn" class="btn btn-secondary">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
              <path d="M11.5 1.5a.5.5 0 0 1 .5.5v4a.5.5 0 0 1-.5.5h-4a.5.5 0 0 1 0-1h2.8A5.5 5.5 0 1 0 13.5 8a.5.5 0 0 1 1 0 6.5 6.5 0 1 1-3.2-5.6V2a.5.5 0 0 1 .5-.5z"/>
            </svg>
            Refresh Status
          </button>
        </div>
        
        <div class="rollback-info">
          <p id="rollback-message" class="info-message"></p>
        </div>
      </div>
    `;

    this.runButton = document.getElementById("run-rollback-btn") as HTMLButtonElement;
    this.cancelButton = document.getElementById("cancel-rollback-btn") as HTMLButtonElement;
    this.statusDisplay = document.getElementById("rollback-status") as HTMLElement;
  }

  private attachEventListeners() {
    this.runButton.addEventListener("click", () => this.handleRunRollback());
    this.cancelButton.addEventListener("click", () => this.handleCancelRollback());

    const refreshBtn = document.getElementById("refresh-status-btn");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", () => this.handleRefreshStatus());
    }
  }

  private subscribeToStore() {
    this.unsubscribe = rollbackStore.subscribe(() => {
      this.updateUI();
    });
    this.updateUI(); // Initial update
  }

  private updateUI() {
    const state = rollbackStore.getState();

    // Update status display
    this.updateStatusDisplay(state.state, state.queuePosition);

    // Update button states
    this.runButton.disabled = state.isActive;
    this.cancelButton.disabled = !state.canCancel;

    // Update message
    const messageEl = document.getElementById("rollback-message");
    if (messageEl) {
      if (state.state === "Queued" && state.queuePosition !== null) {
        messageEl.textContent = `Rollback queued at position ${state.queuePosition}. Will auto-start when ready.`;
        messageEl.className = "info-message info";
      } else if (state.state === "Running") {
        messageEl.textContent = "Rollback in progress. Monitor the progress timeline below.";
        messageEl.className = "info-message info";
      } else if (state.state === "Completed") {
        // Get latest completion event for detailed message
        const events = state.events || [];
        const lastEvent = events.length > 0 ? events[events.length - 1] : null;
        if (lastEvent && lastEvent.kind === "completion" && lastEvent.details) {
          const details = lastEvent.details;
          if (details.total === 0) {
            messageEl.textContent = "No changes available to rollback";
            messageEl.className = "info-message warning";
          } else {
            messageEl.textContent = lastEvent.message || "Rollback completed successfully.";
            messageEl.className = details.failed > 0 ? "info-message warning" : "info-message success";
          }
        } else {
          messageEl.textContent = "Rollback completed successfully.";
          messageEl.className = "info-message success";
        }
      } else if (state.state === "Cancelled") {
        messageEl.textContent = "Rollback was cancelled.";
        messageEl.className = "info-message warning";
      } else if (state.state === "Error") {
        messageEl.textContent = "Rollback encountered an error.";
        messageEl.className = "info-message error";
      } else {
        messageEl.textContent = "Click 'Run Rollback' to start a new rollback operation.";
        messageEl.className = "info-message";
      }
    }
  }

  private updateStatusDisplay(state: string | null, queuePosition: number | null) {
    let badgeClass = "status-badge status-idle";
    let statusText = "Idle";

    if (state === "Queued") {
      badgeClass = "status-badge status-queued";
      statusText = queuePosition !== null ? `Queued #${queuePosition}` : "Queued";
    } else if (state === "Running") {
      badgeClass = "status-badge status-running";
      statusText = "Running";
    } else if (state === "Completed") {
      badgeClass = "status-badge status-completed";
      statusText = "Completed";
    } else if (state === "Cancelled") {
      badgeClass = "status-badge status-cancelled";
      statusText = "Cancelled";
    } else if (state === "Error") {
      badgeClass = "status-badge status-error";
      statusText = "Error";
    }

    this.statusDisplay.innerHTML = `<span class="${badgeClass}">${statusText}</span>`;
  }

  private async handleRunRollback() {
    try {
      this.runButton.disabled = true;
      this.setMessage("Starting rollback...", "info");

      await rollbackStore.startRollback(undefined, true);
    } catch (error) {
      console.error("Failed to start rollback:", error);
      this.setMessage(`Failed to start rollback: ${error}`, "error");
      this.runButton.disabled = false;
    }
  }

  private async handleCancelRollback() {
    if (!confirm("Are you sure you want to cancel this rollback operation?")) {
      return;
    }

    try {
      this.cancelButton.disabled = true;
      this.setMessage("Cancelling rollback...", "info");

      await rollbackStore.cancelRollback();
    } catch (error) {
      console.error("Failed to cancel rollback:", error);
      this.setMessage(`Failed to cancel rollback: ${error}`, "error");
      this.cancelButton.disabled = false;
    }
  }

  private async handleRefreshStatus() {
    try {
      this.setMessage("Refreshing status...", "info");
      await rollbackStore.refreshStatus();
      this.setMessage("Status refreshed", "success");

      // Clear message after 2 seconds
      setTimeout(() => {
        this.setMessage("", "");
      }, 2000);
    } catch (error) {
      console.error("Failed to refresh status:", error);
      this.setMessage(`Failed to refresh status: ${error}`, "error");
    }
  }

  private setMessage(text: string, type: string) {
    const messageEl = document.getElementById("rollback-message");
    if (messageEl) {
      messageEl.textContent = text;
      messageEl.className = `info-message ${type}`;
    }
  }

  public dispose() {
    if (this.unsubscribe) {
      this.unsubscribe();
    }
  }
}
