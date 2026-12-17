import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { JoinMismatchCardComponent } from './join-mismatch-card.component';
import { JoinMismatch } from '../../code-insight.service';

function makeMismatch(overrides: Partial<JoinMismatch> = {}): JoinMismatch {
  return {
    id: 'f1',
    session_id: 's1',
    source_object: 'usp_GetSalesOrders',
    line_no: 12,
    raw_clause: 'JOIN Product p ON sod.ProductID = p.ProductModelID',
    from_table: 'SalesOrderDetail',
    left_column: 'ProductID',
    to_table: 'Product',
    right_column: 'ProductModelID',
    category: 'wrong_fk_target',
    severity: 'critical',
    display_class: 'actionable',
    fk_backing: 'FK SalesOrderDetail.ProductID -> Product.ProductID',
    suggestion: 'Product.ProductID',
    detail: 'The proc joins to the wrong column.',
    status: 'unreviewed',
    not_a_bug_reason: null,
    created_at: '2026-06-20T00:00:00Z',
    ...overrides,
  };
}

describe('JoinMismatchCardComponent', () => {
  let fixture: ComponentFixture<JoinMismatchCardComponent>;
  let component: JoinMismatchCardComponent;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [JoinMismatchCardComponent],
    }).compileComponents();

    fixture = TestBed.createComponent(JoinMismatchCardComponent);
    component = fixture.componentInstance;
  });

  it('renders a strikethrough on the wrong (right) column', () => {
    component.mismatch = makeMismatch();
    fixture.detectChanges();

    const strike: HTMLElement | null =
      fixture.nativeElement.querySelector('.strikethrough');
    expect(strike).not.toBeNull();
    expect(strike!.textContent).toContain('ProductModelID');
  });

  it('shows the Accept-fix button only when a suggestion exists', () => {
    component.mismatch = makeMismatch({ suggestion: 'Product.ProductID' });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.accept-btn')).not.toBeNull();
  });

  it('hides the Accept-fix button when there is no suggestion', () => {
    component.mismatch = makeMismatch({ suggestion: null, fk_backing: null });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.accept-btn')).toBeNull();
  });

  it('emits accept_fix when Accept fix is clicked', () => {
    component.mismatch = makeMismatch();
    fixture.detectChanges();

    let emitted: { decision: string; reason?: string } | undefined;
    component.decide.subscribe((e) => (emitted = e));

    fixture.nativeElement.querySelector('.accept-btn').click();
    expect(emitted).toEqual({ decision: 'accept_fix' });
  });

  it('emits not_a_bug with the selected reason', () => {
    component.mismatch = makeMismatch();
    fixture.detectChanges();

    let emitted: { decision: string; reason?: string } | undefined;
    component.decide.subscribe((e) => (emitted = e));

    component.notABugReason.set('legacy intentional');
    component.submitNotABug();
    expect(emitted).toEqual({ decision: 'not_a_bug', reason: 'legacy intentional' });
  });

  describe('Epic 9 Accessibility Specs', () => {
    it('asserts color+label pairing for critical severity', () => {
      component.mismatch = makeMismatch({ severity: 'critical' });
      fixture.detectChanges();

      const root: HTMLElement = fixture.nativeElement;
      const card = root.querySelector('.mismatch-card');
      expect(card?.classList.contains('mismatch-card--critical')).toBe(true);

      const label = root.querySelector('.severity-label');
      expect(label?.textContent?.trim()).toBe('CRITICAL');
      
      const marker = root.querySelector('.severity-marker');
      expect(marker?.textContent?.trim()).toBe('●');
    });

    it('asserts color+label pairing for warning severity', () => {
      component.mismatch = makeMismatch({ severity: 'warning' });
      fixture.detectChanges();

      const root: HTMLElement = fixture.nativeElement;
      const card = root.querySelector('.mismatch-card');
      expect(card?.classList.contains('mismatch-card--warning')).toBe(true);

      const label = root.querySelector('.severity-label');
      expect(label?.textContent?.trim()).toBe('WARNING');
    });
  });
});
