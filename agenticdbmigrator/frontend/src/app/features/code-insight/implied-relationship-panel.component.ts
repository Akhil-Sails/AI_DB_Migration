import { Component, EventEmitter, Input, Output, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ImpliedRelationship } from '../er-diagram/er-diagram.service';
import { CodeInsightService } from './code-insight.service';

@Component({
  selector: 'app-implied-relationship-panel',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="panel-backdrop" (click)="close.emit()"></div>
    <aside class="panel">
      <button class="panel-close" (click)="close.emit()">✕</button>
      <h2>Implied Relationship</h2>
      
      <div class="details">
        <div class="detail-row">
          <span>From</span>
          <strong>{{ relationship.from_table }}</strong>
        </div>
        <div class="detail-row">
          <span>To</span>
          <strong>{{ relationship.to_table }}</strong>
        </div>
        <div class="detail-row">
          <span>Join Column</span>
          <strong>{{ relationship.join_col }}</strong>
        </div>
        <div class="detail-row">
          <span>Confidence</span>
          <span class="badge" [class]="'badge--' + relationship.confidence_tier">
            {{ relationship.confidence_tier | uppercase }}
          </span>
        </div>
        @if (relationship.conflict) {
          <div class="detail-row conflict">
            <span>Conflict</span>
            <strong>{{ relationship.conflict }}</strong>
          </div>
        }
      </div>

      <div class="signals-section">
        <h3>Evidence Signals</h3>
        <pre>{{ relationship.signals_json }}</pre>
      </div>

      @if (relationship.conflict) {
        <div class="conflict-resolve">
          <p class="conflict-resolve__hint">
            Sources disagree on cardinality. Recommended:
            <strong>{{ recommendedLabel() }}</strong>.
          </p>
          <div class="actions">
            <button class="btn btn--primary" (click)="onAccept(relationship.recommended_cardinality)">
              Accept: {{ recommendedLabel() }}
            </button>
            <button class="btn btn--secondary" (click)="onAccept(otherCardinality())">
              Override: {{ otherLabel() }}
            </button>
          </div>
          <button class="btn btn--danger btn--full" (click)="onReject()">Skip</button>
        </div>
      } @else {
        <div class="actions">
          <button class="btn btn--danger" (click)="onReject()">Reject</button>
          <button class="btn btn--primary" (click)="onAccept()">Accept</button>
        </div>
      }
    </aside>
  `,
  styles: [`
    .panel-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(0, 0, 0, 0.4);
      z-index: 200;
    }
    .panel {
      position: fixed;
      right: 0;
      top: 0;
      bottom: 0;
      width: 380px;
      background: var(--glass-bg);
      backdrop-filter: blur(16px);
      border-left: 1px solid var(--color-border);
      z-index: 201;
      padding: 24px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 20px;
    }
    .panel-close {
      position: absolute;
      top: 12px;
      right: 12px;
      background: none;
      border: none;
      color: var(--color-text-muted);
      cursor: pointer;
      font-size: 1.2rem;
      &:hover { color: var(--color-text-primary); }
    }
    h2 {
      margin: 0;
      font-size: 1.2rem;
      color: var(--color-text-primary);
    }
    .details {
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .detail-row {
      display: flex;
      justify-content: space-between;
      span { color: var(--color-text-muted); font-size: 0.85rem; }
      strong { color: var(--color-text-primary); font-family: var(--font-mono); font-size: 0.9rem; }
      &.conflict strong { color: var(--color-error); }
    }
    .badge {
      padding: 2px 6px;
      border-radius: 4px;
      font-size: 0.75rem;
      font-weight: bold;
      &--high { background: rgba(16, 185, 129, 0.1); color: var(--color-success); }
      &--medium { background: rgba(245, 158, 11, 0.1); color: var(--color-warning); }
      &--low { background: rgba(239, 68, 68, 0.1); color: var(--color-error); }
    }
    .signals-section {
      pre {
        background: rgba(0,0,0,0.2);
        padding: 12px;
        border-radius: 6px;
        font-family: var(--font-mono);
        font-size: 0.8rem;
        color: var(--color-text-secondary);
        white-space: pre-wrap;
      }
    }
    .actions {
      display: flex;
      gap: 12px;
      margin-top: auto;
      .btn { flex: 1; }
    }
    .btn {
      padding: 10px;
      border-radius: 6px;
      border: none;
      cursor: pointer;
      font-weight: bold;
      &--primary { background: var(--color-accent); color: white; }
      &--secondary { background: rgba(245, 158, 11, 0.15); color: var(--color-warning); }
      &--danger { background: rgba(239, 68, 68, 0.1); color: var(--color-error); }
      &--full { width: 100%; }
    }
    .conflict-resolve {
      margin-top: auto;
      display: flex;
      flex-direction: column;
      gap: 10px;
      &__hint { margin: 0; font-size: 0.85rem; color: var(--color-text-secondary); }
    }
  `]
})
export class ImpliedRelationshipPanelComponent {
  @Input({ required: true }) relationship!: ImpliedRelationship;
  @Input({ required: true }) sessionId!: string;
  @Output() close = new EventEmitter<void>();
  @Output() statusChanged = new EventEmitter<void>();

  private service = inject(CodeInsightService);

  onAccept(cardinality?: string | null) {
    const card =
      cardinality === 'one_to_one' || cardinality === 'one_to_many' ? cardinality : undefined;
    this.service.acceptRelationship(this.sessionId, this.relationship.id, card).subscribe(() => {
      this.statusChanged.emit();
      this.close.emit();
    });
  }

  private _cardinalityLabel(c: string | null | undefined): string {
    return c === 'one_to_one' ? 'one-to-one (object)' : 'one-to-many (nested)';
  }

  recommendedLabel(): string {
    return this._cardinalityLabel(this.relationship.recommended_cardinality);
  }

  otherCardinality(): 'one_to_one' | 'one_to_many' {
    return this.relationship.recommended_cardinality === 'one_to_one'
      ? 'one_to_many'
      : 'one_to_one';
  }

  otherLabel(): string {
    return this._cardinalityLabel(this.otherCardinality());
  }

  onReject() {
    this.service.rejectRelationship(this.sessionId, this.relationship.id).subscribe(() => {
      this.statusChanged.emit();
      this.close.emit();
    });
  }
}
