import { Component, input, output, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ExceptionResponse } from '../../exception.model';

@Component({
  selector: 'app-action-header',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="header-container">
      <div class="header-info">
        <span class="type-badge" [ngClass]="exception().type.toLowerCase()">{{ exception().type }}</span>
        <h2>{{ exception().title }}</h2>
      </div>
      <div class="header-actions">
        @for (act of exception().actions; track act.key) {
          <button
            class="btn"
            [ngClass]="'btn-' + act.intent"
            [class.active]="activeKey() === act.key"
            (click)="onButton(act.key, act.needs)"
          >
            {{ act.label }}
          </button>
        }
      </div>
    </div>

    @if (activeNeeds()) {
      <div class="inline-panel">
        @if (activeNeeds() === 'text') {
          <label>Details</label>
          <textarea
            rows="3"
            [value]="textValue()"
            (input)="textValue.set($any($event.target).value)"
            placeholder="Explain your decision…"
          ></textarea>
        } @else {
          <label>Fields (JSON object)</label>
          <textarea
            rows="8"
            class="mono"
            [value]="fieldsValue()"
            (input)="fieldsValue.set($any($event.target).value)"
          ></textarea>
        }
        @if (validationError()) {
          <p class="validation-error">{{ validationError() }}</p>
        }
        <div class="panel-actions">
          <button class="btn btn-neutral" (click)="cancel()">Cancel</button>
          <button class="btn btn-primary" (click)="confirm()">Submit</button>
        </div>
      </div>
    }
  `,
  styles: [`
    .header-container {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 1rem 1.5rem;
      background: var(--color-surface);
      border-bottom: 1px solid var(--color-border-subtle);
    }
    .header-info {
      display: flex;
      align-items: center;
      gap: 1rem;

      h2 {
        margin: 0;
        font-size: 1.125rem;
        font-weight: 600;
      }
    }
    .type-badge {
      font-size: 0.75rem;
      font-weight: 700;
      padding: 0.25rem 0.5rem;
      border-radius: 4px;
      text-transform: uppercase;

      &.schema { background: var(--color-accent-subtle); color: var(--color-accent-text); }
      &.code { background: var(--color-warning-subtle); color: var(--color-warning); }
      &.validation { background: var(--color-danger-subtle); color: var(--color-danger); }
    }
    .header-actions {
      display: flex;
      gap: 0.5rem;
    }
    .btn {
      padding: 0.5rem 1rem;
      border-radius: 4px;
      font-size: 0.875rem;
      font-weight: 500;
      cursor: pointer;
      border: 1px solid transparent;

      &.btn-primary {
        background: var(--color-accent);
        color: white;
      }
      &.btn-danger {
        background: var(--color-danger);
        color: white;
      }
      &.btn-neutral {
        background: transparent;
        border-color: var(--color-border-subtle);
        color: var(--color-text-primary);
      }
      &.active {
        outline: 2px solid var(--color-accent);
        outline-offset: 1px;
      }
      &:hover {
        filter: brightness(0.9);
      }
    }
    .inline-panel {
      padding: 1rem 1.5rem;
      background: var(--color-surface);
      border-bottom: 1px solid var(--color-border-subtle);
      display: flex;
      flex-direction: column;
      gap: 0.5rem;

      label {
        font-size: 0.8125rem;
        font-weight: 600;
        color: var(--color-text-secondary);
      }
      textarea {
        width: 100%;
        box-sizing: border-box;
        padding: 0.625rem 0.75rem;
        border: 1px solid var(--color-border-subtle);
        border-radius: var(--radius-md, 8px);
        background: var(--color-background);
        color: var(--color-text-primary);
        font-family: inherit;
        font-size: 0.875rem;
        resize: vertical;

        &.mono {
          font-family: var(--font-mono, monospace);
          font-size: 0.8125rem;
        }
        &:focus {
          outline: none;
          border-color: var(--color-accent);
        }
      }
    }
    .validation-error {
      margin: 0;
      color: var(--color-danger);
      font-size: 0.8125rem;
    }
    .panel-actions {
      display: flex;
      justify-content: flex-end;
      gap: 0.5rem;
    }
  `]
})
export class ActionHeaderComponent {
  exception = input.required<ExceptionResponse>();
  action = output<{ actionKey: string, payload?: any }>();

  readonly activeKey = signal<string | null>(null);
  readonly activeNeeds = signal<'text' | 'fields' | null>(null);
  readonly textValue = signal('');
  readonly fieldsValue = signal('');
  readonly validationError = signal<string | null>(null);

  onButton(key: string, needs: string) {
    if (needs === 'text') {
      this.openPanel(key, 'text');
    } else if (needs === 'fields') {
      this.fieldsValue.set(this.prefillFields());
      this.openPanel(key, 'fields');
    } else {
      this.action.emit({ actionKey: key });
    }
  }

  cancel() {
    this.activeKey.set(null);
    this.activeNeeds.set(null);
    this.validationError.set(null);
  }

  confirm() {
    const key = this.activeKey();
    const needs = this.activeNeeds();
    if (!key) return;

    if (needs === 'text') {
      const text = this.textValue().trim();
      if (!text) {
        this.validationError.set('Please enter some details before submitting.');
        return;
      }
      this.action.emit({ actionKey: key, payload: { reason: text, feedback: text } });
    } else if (needs === 'fields') {
      let parsed: unknown;
      try {
        parsed = JSON.parse(this.fieldsValue());
      } catch {
        this.validationError.set('Invalid JSON.');
        return;
      }
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        this.validationError.set('Fields must be a JSON object.');
        return;
      }
      this.action.emit({ actionKey: key, payload: { properties: parsed } });
    }
    this.cancel();
  }

  private openPanel(key: string, needs: 'text' | 'fields') {
    this.activeKey.set(key);
    this.activeNeeds.set(needs);
    this.validationError.set(null);
    if (needs === 'text') {
      this.textValue.set('');
    }
  }

  private prefillFields(): string {
    try {
      const detail = JSON.parse(this.exception().detail);
      if (detail && typeof detail === 'object' && detail.properties) {
        return JSON.stringify(detail.properties, null, 2);
      }
    } catch {
      // fall through to empty template
    }
    return '{\n  \n}';
  }
}
