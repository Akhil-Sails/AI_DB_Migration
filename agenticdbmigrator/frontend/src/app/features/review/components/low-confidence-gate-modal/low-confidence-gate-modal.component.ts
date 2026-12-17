import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, ViewChild, computed, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

const FOCUSABLE_SELECTOR =
  'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

const CONFIRM_PHRASE = 'APPROVE';

@Component({
  selector: 'app-low-confidence-gate-modal',
  templateUrl: './low-confidence-gate-modal.component.html',
  styleUrl: './low-confidence-gate-modal.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [FormsModule],
})
export class LowConfidenceGateModalComponent implements AfterViewInit {
  readonly mappingName = input.required<string>();
  readonly reasoning = input<string>('');

  readonly confirm = output<void>();
  readonly cancel = output<void>();

  @ViewChild('dialog') private dialogRef!: ElementRef<HTMLElement>;

  readonly confirmPhrase = CONFIRM_PHRASE;
  readonly confirmText = signal('');
  readonly canConfirm = computed(() => this.confirmText().trim() === CONFIRM_PHRASE);

  ngAfterViewInit(): void {
    this.dialogRef.nativeElement.focus();
  }

  onConfirm(): void {
    if (!this.canConfirm()) return;
    this.confirm.emit();
  }

  onCancel(): void {
    this.cancel.emit();
  }

  onKeydown(event: KeyboardEvent): void {
    if (event.key === 'Escape') {
      event.preventDefault();
      return;
    }

    if (event.key !== 'Tab') return;

    const focusable = Array.from(
      this.dialogRef.nativeElement.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
    ).filter((el) => !el.hasAttribute('disabled'));
    if (focusable.length === 0) return;

    const first = focusable[0];
    const last = focusable[focusable.length - 1];

    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
}
