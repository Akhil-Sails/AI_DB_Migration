import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { MappingCardComponent } from './mapping-card.component';
import { MappingProposal } from '../../review.model';

function makeMapping(overrides: Partial<MappingProposal> = {}): MappingProposal {
  return {
    id: 'v1',
    mappingId: 'mapping-12345678',
    sessionId: 'sess-1',
    versionNumber: 1,
    content: {
      reasoning: 'I propose embedding order_items as a nested array.',
      confidence: 'high',
      mapping: { properties: { order_id: { type: 'keyword' }, total_amount: { type: 'double' } } },
    },
    previousContent: null,
    diffFromPrevious: null,
    status: 'pending_review',
    feedback: null,
    createdAt: '2026-06-11T00:00:00Z',
    ...overrides,
  };
}

describe('MappingCardComponent', () => {
  let fixture: ComponentFixture<MappingCardComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [MappingCardComponent],
    }).compileComponents();
    fixture = TestBed.createComponent(MappingCardComponent);
  });

  function setInput(mapping: MappingProposal, waiting = false): void {
    fixture.componentRef.setInput('mapping', mapping);
    fixture.componentRef.setInput('waiting', waiting);
    fixture.detectChanges();
  }

  it('renders agent reasoning with the required aria-label', () => {
    setInput(makeMapping());
    const el = fixture.nativeElement as HTMLElement;
    const marker = el.querySelector('[aria-label="Agent-generated content"]');
    expect(marker).toBeTruthy();
    expect(marker?.textContent).toContain('I propose embedding order_items');
  });

  it('renders the field table from mapping properties', () => {
    setInput(makeMapping());
    const el = fixture.nativeElement as HTMLElement;
    const text = el.textContent ?? '';
    expect(text).toContain('order_id');
    expect(text).toContain('keyword');
    expect(text).toContain('total_amount');
    expect(text).toContain('double');
  });

  it('shows the waiting state with no feedback textarea when waiting is true', () => {
    setInput(makeMapping({ status: 'changes_requested' }), true);
    const el = fixture.nativeElement as HTMLElement;
    expect(el.textContent).toContain('Waiting for agent revision');
    expect(el.querySelector('.feedback-input')).toBeNull();
  });

  it('emits submitFeedback with the textarea content', () => {
    setInput(makeMapping());
    const component = fixture.componentInstance;
    let emitted: string | undefined;
    component.submitFeedback.subscribe((text) => (emitted = text));

    component.feedbackText.set('Move address columns into a nested object');
    component.onSubmitFeedback();

    expect(emitted).toBe('Move address columns into a nested object');
    expect(component.feedbackText()).toBe('');
  });

  it('emits approve when "Approve Mapping" is clicked', () => {
    setInput(makeMapping());
    const component = fixture.componentInstance;
    let approved = false;
    component.approve.subscribe(() => (approved = true));

    component.onApprove();

    expect(approved).toBe(true);
  });

  it('collapses to a summary row when status is approved', () => {
    setInput(makeMapping({ status: 'approved' }));
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('.summary-row')).toBeTruthy();
    expect(el.querySelector('.mapping-card')).toBeNull();
  });

  it('re-expands an approved card when the summary row is clicked', () => {
    setInput(makeMapping({ status: 'approved' }));
    const el = fixture.nativeElement as HTMLElement;
    (el.querySelector('.summary-row') as HTMLButtonElement).click();
    fixture.detectChanges();

    expect(el.querySelector('.mapping-card')).toBeTruthy();
  });

  it('shows the mapping diff component for revised mappings (version > 1)', () => {
    setInput(
      makeMapping({
        versionNumber: 2,
        previousContent: {
          mapping: { properties: { order_id: { type: 'keyword' }, total_amount: { type: 'integer' } } },
        },
      }),
    );
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('app-mapping-diff')).toBeTruthy();
    expect(el.querySelector('.field-table')).toBeNull();
    expect(el.textContent).toContain('integer → double');
  });

  it('shows the field table (no diff) for the first version', () => {
    setInput(makeMapping({ versionNumber: 1 }));
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('app-mapping-diff')).toBeNull();
    expect(el.querySelector('.field-table')).toBeTruthy();
  });

  it('renders a confidence badge for the mapping confidence', () => {
    setInput(makeMapping({ content: { confidence: 'low', mapping: { properties: {} } } }));
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('app-confidence-badge')).toBeTruthy();
  });

  it('toggles the field editor and hides the field table while editing', () => {
    setInput(makeMapping());
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('app-field-editor')).toBeNull();

    fixture.componentInstance.toggleFieldEditor();
    fixture.detectChanges();

    expect(el.querySelector('app-field-editor')).toBeTruthy();
    expect(el.querySelector('.field-table')).toBeNull();
  });

  it('emits applyFields and closes the editor on apply', () => {
    setInput(makeMapping());
    const component = fixture.componentInstance;
    let emitted: Record<string, { type: string }> | undefined;
    component.applyFields.subscribe((properties) => (emitted = properties));

    component.toggleFieldEditor();
    const newProperties = { order_id: { type: 'keyword' }, customer_name: { type: 'text' } };
    component.onApplyFields(newProperties);

    expect(emitted).toEqual(newProperties);
    expect(component.editingFields()).toBe(false);
  });

  it('opens the low confidence gate modal instead of approving directly when confidence is low', () => {
    setInput(makeMapping({ content: { confidence: 'low', reasoning: 'Uncertain about this table.', mapping: { properties: {} } } }));
    const component = fixture.componentInstance;
    let approved = false;
    component.approve.subscribe(() => (approved = true));

    component.onApprove();
    fixture.detectChanges();

    expect(approved).toBe(false);
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('app-low-confidence-gate-modal')).toBeTruthy();
  });

  it('emits approve and closes the gate modal when the gate is confirmed', () => {
    setInput(makeMapping({ content: { confidence: 'low', mapping: { properties: {} } } }));
    const component = fixture.componentInstance;
    let approved = false;
    component.approve.subscribe(() => (approved = true));

    component.onApprove();
    component.onGateConfirm();
    fixture.detectChanges();

    expect(approved).toBe(true);
    expect(component.showLowConfidenceGate()).toBe(false);
  });

  it('shows inline reject-confirm when "Reject Mapping" is clicked', () => {
    setInput(makeMapping());
    const el = fixture.nativeElement as HTMLElement;

    const rejectBtn = Array.from(el.querySelectorAll('button')).find(
      (b) => b.textContent?.trim() === 'Reject Mapping',
    ) as HTMLButtonElement;
    expect(rejectBtn).toBeTruthy();
    rejectBtn.click();
    fixture.detectChanges();

    expect(el.querySelector('.reject-confirm')).toBeTruthy();
    expect(el.textContent).toContain('Confirm Reject');
    expect(el.textContent).toContain('Exclude from migration?');
  });

  it('emits reject and hides confirm UI when "Confirm Reject" is clicked', () => {
    setInput(makeMapping());
    const component = fixture.componentInstance;
    let rejected = false;
    component.reject.subscribe(() => (rejected = true));

    component.onReject();
    fixture.detectChanges();
    component.onRejectConfirm();
    fixture.detectChanges();

    expect(rejected).toBe(true);
    expect(component.showRejectConfirm()).toBe(false);
  });

  it('cancels reject confirm without emitting', () => {
    setInput(makeMapping());
    const component = fixture.componentInstance;
    let rejected = false;
    component.reject.subscribe(() => (rejected = true));

    component.onReject();
    component.onRejectCancel();

    expect(rejected).toBe(false);
    expect(component.showRejectConfirm()).toBe(false);
  });

  it('collapses to a rejected summary row when status is rejected', () => {
    setInput(makeMapping({ status: 'rejected' }));
    const el = fixture.nativeElement as HTMLElement;
    const summaryRow = el.querySelector('.summary-row');
    expect(summaryRow).toBeTruthy();
    expect(summaryRow?.classList.contains('summary-row--rejected')).toBe(true);
    expect(summaryRow?.textContent).toContain('Rejected');
    expect(el.querySelector('.mapping-card')).toBeNull();
  });
});
