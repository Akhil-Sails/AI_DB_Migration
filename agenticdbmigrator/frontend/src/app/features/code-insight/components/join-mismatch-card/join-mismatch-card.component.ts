import { ChangeDetectionStrategy, Component, EventEmitter, Input, Output, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { JoinMismatch } from '../../code-insight.service';

@Component({
  selector: 'app-join-mismatch-card',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './join-mismatch-card.component.html',
  styleUrl: './join-mismatch-card.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class JoinMismatchCardComponent {
  @Input({ required: true }) mismatch!: JoinMismatch;

  @Output() decide = new EventEmitter<{ decision: 'accept_fix' | 'keep_as_is' | 'not_a_bug', reason?: string }>();

  readonly showSql = signal(false);
  readonly showNotABugReason = signal(false);
  readonly notABugReason = signal<string>('validator misread schema');

  toggleSql() {
    this.showSql.update(v => !v);
  }

  toggleNotABugReason() {
    this.showNotABugReason.update(v => !v);
  }

  acceptFix() {
    this.decide.emit({ decision: 'accept_fix' });
  }

  keepAsIs() {
    this.decide.emit({ decision: 'keep_as_is' });
  }

  submitNotABug() {
    this.decide.emit({ decision: 'not_a_bug', reason: this.notABugReason() });
    this.showNotABugReason.set(false);
  }
}
