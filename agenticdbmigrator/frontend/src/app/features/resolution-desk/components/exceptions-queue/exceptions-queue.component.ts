import { Component, input, output } from '@angular/core';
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
              <span class="type-badge" [ngClass]="ex.type.toLowerCase()">{{ ex.type }}</span>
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
