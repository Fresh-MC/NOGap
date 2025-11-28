/**
 * Stage 7 Progress Timeline Component
 * 
 * Real-time event display showing rollback progress with timestamps and severity levels.
 */

import { rollbackStore } from "./rollbackStore";
import type { ProgressEvent } from "./rollbackStore";

export class ProgressTimeline {
  private container: HTMLElement;
  private timelineContent: HTMLElement;
  private unsubscribe: (() => void) | null = null;
  private autoScroll: boolean = true;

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
      <div class="progress-timeline">
        <div class="timeline-header">
          <h4>Progress Timeline</h4>
          <div class="timeline-controls">
            <label>
              <input type="checkbox" id="auto-scroll-toggle" checked>
              Auto-scroll
            </label>
            <button id="clear-timeline-btn" class="btn btn-sm btn-secondary">Clear</button>
          </div>
        </div>
        
        <div class="timeline-content" id="timeline-content">
          <div class="timeline-empty">
            <p>No events yet. Start a rollback to see progress updates.</p>
          </div>
        </div>
      </div>
    `;

    this.timelineContent = document.getElementById("timeline-content") as HTMLElement;

    // Attach control event listeners
    const autoScrollToggle = document.getElementById("auto-scroll-toggle") as HTMLInputElement;
    if (autoScrollToggle) {
      autoScrollToggle.addEventListener("change", (e) => {
        this.autoScroll = (e.target as HTMLInputElement).checked;
      });
    }

    const clearBtn = document.getElementById("clear-timeline-btn");
    if (clearBtn) {
      clearBtn.addEventListener("click", () => this.handleClear());
    }
  }

  private subscribeToStore() {
    this.unsubscribe = rollbackStore.subscribe(() => {
      this.updateTimeline();
    });
    this.updateTimeline(); // Initial update
  }

  private updateTimeline() {
    const state = rollbackStore.getState();
    const events = state.events;

    if (events.length === 0) {
      this.timelineContent.innerHTML = `
        <div class="timeline-empty">
          <p>No events yet. Start a rollback to see progress updates.</p>
        </div>
      `;
      return;
    }

    // Build timeline HTML
    const eventsHtml = events.map((event, index) => this.renderEvent(event, index)).join("");

    this.timelineContent.innerHTML = `
      <div class="timeline-list">
        ${eventsHtml}
      </div>
    `;

    // Auto-scroll to bottom if enabled
    if (this.autoScroll) {
      this.timelineContent.scrollTop = this.timelineContent.scrollHeight;
    }
  }

  private renderEvent(event: ProgressEvent, index: number): string {
    const levelClass = `event-${event.level}`;
    const timestamp = this.formatTimestamp(event.timestamp);
    const icon = this.getIconForLevel(event.level);

    // Format details for display
    const detailsHtml = Object.keys(event.details).length > 0
      ? `<div class="event-details">${this.formatDetails(event.details)}</div>`
      : "";

    return `
      <div class="timeline-event ${levelClass}" data-index="${index}">
        <div class="event-indicator">
          <span class="event-icon">${icon}</span>
          <div class="event-line"></div>
        </div>
        <div class="event-content">
          <div class="event-header">
            <span class="event-time">${timestamp}</span>
            <span class="event-kind">${event.kind}</span>
          </div>
          <div class="event-message">${this.escapeHtml(event.message)}</div>
          ${detailsHtml}
        </div>
      </div>
    `;
  }

  private getIconForLevel(level: string): string {
    switch (level) {
      case "info":
        return `<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
          <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm.5 3.5a.5.5 0 1 1-1 0 .5.5 0 0 1 1 0zm-.5 2a.5.5 0 0 1 .5.5v4a.5.5 0 0 1-1 0v-4a.5.5 0 0 1 .5-.5z"/>
        </svg>`;
      case "warn":
        return `<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
          <path d="M8.5 1a.5.5 0 0 0-.9 0L.9 13.6a.5.5 0 0 0 .4.9h13.4a.5.5 0 0 0 .4-.9L8.5 1zM8 5a.5.5 0 0 1 .5.5v3a.5.5 0 0 1-1 0v-3A.5.5 0 0 1 8 5zm0 5.5a.8.8 0 1 1 0 1.6.8.8 0 0 1 0-1.6z"/>
        </svg>`;
      case "error":
        return `<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
          <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zM5.5 5.5L8 8l2.5-2.5.7.7L8.7 8.7l2.5 2.5-.7.7L8 9.3l-2.5 2.5-.7-.7L7.3 8.7 4.8 6.2l.7-.7z"/>
        </svg>`;
      default:
        return "•";
    }
  }

  private formatTimestamp(timestamp: string): string {
    try {
      const date = new Date(timestamp);
      const hours = String(date.getHours()).padStart(2, "0");
      const minutes = String(date.getMinutes()).padStart(2, "0");
      const seconds = String(date.getSeconds()).padStart(2, "0");
      return `${hours}:${minutes}:${seconds}`;
    } catch {
      return timestamp;
    }
  }

  private formatDetails(details: Record<string, any>): string {
    return Object.entries(details)
      .map(([key, value]) => {
        const formattedKey = key.replace(/_/g, " ");
        const formattedValue = typeof value === "object" ? JSON.stringify(value) : String(value);
        return `<span class="detail-item"><strong>${this.escapeHtml(formattedKey)}:</strong> ${this.escapeHtml(formattedValue)}</span>`;
      })
      .join(" ");
  }

  private escapeHtml(text: string): string {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  private handleClear() {
    if (!confirm("Clear all events from the timeline?")) {
      return;
    }

    rollbackStore.reset();
  }

  public dispose() {
    if (this.unsubscribe) {
      this.unsubscribe();
    }
  }
}
