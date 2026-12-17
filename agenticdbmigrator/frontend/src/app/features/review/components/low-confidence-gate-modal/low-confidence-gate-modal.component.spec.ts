import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { LowConfidenceGateModalComponent } from './low-confidence-gate-modal.component';

function render(): ComponentFixture<LowConfidenceGateModalComponent> {
  const fixture = TestBed.createComponent(LowConfidenceGateModalComponent);
  fixture.componentRef.setInput('mappingName', 'Mapping abcd1234');
  fixture.componentRef.setInput('reasoning', 'Uncertain about the customer relationship.');
  fixture.detectChanges();
  return fixture;
}

describe('LowConfidenceGateModalComponent', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [LowConfidenceGateModalComponent],
    }).compileComponents();
  });

  it('renders as an accessible dialog', () => {
    const fixture = render();
    const dialog: HTMLElement = fixture.nativeElement.querySelector('[role="dialog"]');
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect(dialog.getAttribute('aria-labelledby')).toBeTruthy();
  });

  it('disables Confirm until APPROVE is typed exactly', () => {
    const fixture = render();
    const confirmBtn: HTMLButtonElement = fixture.nativeElement.querySelector('.btn-danger');
    expect(confirmBtn.disabled).toBe(true);

    fixture.componentInstance.confirmText.set('approve');
    fixture.detectChanges();
    expect(confirmBtn.disabled).toBe(true);

    fixture.componentInstance.confirmText.set('APPROVE');
    fixture.detectChanges();
    expect(confirmBtn.disabled).toBe(false);
  });

  it('emits confirm only when the typed phrase matches', () => {
    const fixture = render();
    let confirmed = false;
    fixture.componentInstance.confirm.subscribe(() => (confirmed = true));

    fixture.componentInstance.onConfirm();
    expect(confirmed).toBe(false);

    fixture.componentInstance.confirmText.set('APPROVE');
    fixture.componentInstance.onConfirm();
    expect(confirmed).toBe(true);
  });

  it('emits cancel when Cancel is clicked', () => {
    const fixture = render();
    let cancelled = false;
    fixture.componentInstance.cancel.subscribe(() => (cancelled = true));

    const cancelBtn: HTMLButtonElement = fixture.nativeElement.querySelector('.btn-secondary');
    cancelBtn.click();

    expect(cancelled).toBe(true);
  });

  it('ignores the Escape key (not dismissable)', () => {
    const fixture = render();
    let cancelled = false;
    fixture.componentInstance.cancel.subscribe(() => (cancelled = true));

    const dialog: HTMLElement = fixture.nativeElement.querySelector('[role="dialog"]');
    const event = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true });
    dialog.dispatchEvent(event);

    expect(cancelled).toBe(false);
    expect(event.defaultPrevented).toBe(true);
  });

  it('traps Tab focus within the dialog', () => {
    const fixture = render();
    document.body.appendChild(fixture.nativeElement);
    const dialog: HTMLElement = fixture.nativeElement.querySelector('[role="dialog"]');
    const focusable = Array.from(
      dialog.querySelectorAll<HTMLElement>('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'),
    ).filter((el) => !el.hasAttribute('disabled'));
    const first = focusable[0];
    const last = focusable[focusable.length - 1];

    last.focus();
    const tabEvent = new KeyboardEvent('keydown', { key: 'Tab', cancelable: true });
    dialog.dispatchEvent(tabEvent);
    expect(tabEvent.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(first);

    first.focus();
    const shiftTabEvent = new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, cancelable: true });
    dialog.dispatchEvent(shiftTabEvent);
    expect(shiftTabEvent.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(last);

    fixture.nativeElement.remove();
  });
});
