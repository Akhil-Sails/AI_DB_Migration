import { Component, computed, input, output, signal } from '@angular/core';
import { ExceptionResponse } from '../../exception.model';
import { DatePipe, NgClass, TitleCasePipe } from '@angular/common';

@Component({
  selector: 'app-exceptions-queue',
  standalone: true,
  imports: [DatePipe, NgClass, TitleCasePipe],
  template: `
    <div class="queue-container">
      <div class="queue-header">
        <h2>Exceptions</h2>
        <span class="badge count">{{ exceptions().length }}</span>
      </div>

      @if (mappingIds().length > 0) {
        <div class="bulk-bar">
          <label class="bulk-all">
            <input type="checkbox" [checked]="allChecked()" (change)="toggleAll()" />
            Select all {{ mappingIds().length }}
          </label>
          <button type="button" class="bulk-approve" [disabled]="chosen().length === 0" (click)="approveChosen()">
            Approve selected ({{ chosen().length }})
          </button>
        </div>
      }

      <div class="queue-list" aria-live="polite">
        @for (ex of exceptions(); track ex.id; let i = $index) {
          <div
            class="queue-item"
            tabindex="0"
            role="button"
            [attr.aria-label]="ex.title"
            [class.active]="selectedExceptionId() === ex.id"
            (click)="selectException.emit(ex.id)"
            (keydown)="onKeydown($event, i)"
          >
            <div class="item-meta">
              <span class="item-meta__left">
                @if (ex.source === 'mapping') {
                  <input
                    type="checkbox"
                    class="item-check"
                    [checked]="picked().has(ex.id)"
                    [attr.aria-label]="'Select ' + ex.title"
                    (click)="$event.stopPropagation()"
                    (keydown)="$event.stopPropagation()"
                    (change)="toggle(ex.id)"
                  />
                }
                <span class="type-badge" [ngClass]="ex.type.toLowerCase()">{{ ex.type }}</span>
              </span>
              <span class="severity-dot" [ngClass]="ex.severity"></span>
            </div>
            <div class="item-title">{{ ex.title }}</div>
            <div class="item-subtitle">{{ ex.source | titlecase }} &bull; {{ ex.created_at | date:'shortTime' }}</div>
          </div>
        } @empty {
          <div class="empty-state">
            <i class="ph ph-check-circle"></i>
            <p>Queue is clear.</p>
          </div>
        }
      </div>
    </div>
  `,
  styleUrls: ['./exceptions-queue.component.scss']
})
export class ExceptionsQueueComponent {
  exceptions = input.required<ExceptionResponse[]>();
  selectedExceptionId = input<string | null>(null);
  selectException = output<string>();
  /** Mapping ids to approve together. */
  approveMany = output<string[]>();

  protected readonly picked = signal<ReadonlySet<string>>(new Set());

  /** Only mapping exceptions can be bulk-approved. */
  protected readonly mappingIds = computed(() => this.exceptions().filter(e => e.source === 'mapping').map(e => e.id));
  /** The ticked ones that are still in the queue (resolved items drop out by themselves). */
  protected readonly chosen = computed(() => this.mappingIds().filter(id => this.picked().has(id)));
  protected readonly allChecked = computed(() => this.mappingIds().length > 0 && this.chosen().length === this.mappingIds().length);

  protected toggle(id: string) {
    this.picked.update(s => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  }

  protected toggleAll() {
    this.picked.set(this.allChecked() ? new Set() : new Set(this.mappingIds()));
  }

  protected approveChosen() {
    const byId = new Map(this.exceptions().map(e => [e.id, e.native_id]));
    this.approveMany.emit(this.chosen().map(id => byId.get(id)!)); // approved items leave the queue, so chosen() empties itself
  }

  onKeydown(event: KeyboardEvent, currentIndex: number) {
    let newIndex = currentIndex;
    if (event.key === 'ArrowDown') {
      newIndex = Math.min(currentIndex + 1, this.exceptions().length - 1);
      event.preventDefault();
    } else if (event.key === 'ArrowUp') {
      newIndex = Math.max(currentIndex - 1, 0);
      event.preventDefault();
    } else if (event.key === 'Enter' || event.key === ' ') {
      this.selectException.emit(this.exceptions()[currentIndex].id);
      event.preventDefault();
      return;
    }

    if (newIndex !== currentIndex) {
      this.selectException.emit(this.exceptions()[newIndex].id);
      // Wait for change detection, then focus the newly selected element
      setTimeout(() => {
        const elements = document.querySelectorAll('.queue-item');
        if (elements[newIndex]) {
          (elements[newIndex] as HTMLElement).focus();
        }
      });
    }
  }
}
