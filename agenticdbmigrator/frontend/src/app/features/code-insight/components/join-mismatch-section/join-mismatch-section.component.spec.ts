import { ComponentFixture, TestBed } from '@angular/core/testing';
import { signal, computed } from '@angular/core';
import { vi, describe, it, expect, beforeEach } from 'vitest';
import { JoinMismatchSectionComponent } from './join-mismatch-section.component';
import { JoinValidationService } from '../../join-validation.service';
import { JoinMismatch } from '../../code-insight.service';

function makeMismatch(overrides: Partial<JoinMismatch> = {}): JoinMismatch {
  return {
    id: 'f1',
    session_id: 's1',
    source_object: 'usp_A',
    line_no: 1,
    raw_clause: 'JOIN B ON a.x = b.y',
    from_table: 'A',
    left_column: 'x',
    to_table: 'B',
    right_column: 'y',
    category: 'wrong_fk_target',
    severity: 'critical',
    display_class: 'actionable',
    fk_backing: 'FK A.x -> B.x',
    suggestion: 'B.x',
    detail: 'wrong',
    status: 'unreviewed',
    not_a_bug_reason: null,
    created_at: '2026-06-20T00:00:00Z',
    ...overrides,
  };
}

/** Minimal stub mirroring the signals/methods the section consumes. */
function makeServiceStub() {
  const validations = signal<JoinMismatch[]>([]);
  const actionable = computed(() =>
    validations().filter((v) => v.status === 'unreviewed' && v.display_class === 'actionable'),
  );
  const unverified = computed(() => validations().filter((v) => v.display_class === 'unverified'));
  const criticals = computed(() => validations().filter((v) => v.severity === 'critical'));
  return {
    validations,
    actionableValidations: actionable,
    criticalValidations: criticals,
    totalActionable: computed(() => actionable().length),
    verifiedCount: computed(() => validations().filter((v) => v.status !== 'unreviewed').length),
    unverifiedValidations: unverified,
    unverifiedCount: computed(() => unverified().length),
    unverifiedSummary: computed(() => {
      const counts = new Map<string, number>();
      for (const v of unverified()) counts.set(v.category, (counts.get(v.category) ?? 0) + 1);
      return Array.from(counts.entries()).map(([category, count]) => ({ category, count }));
    }),
    acceptAllSuggestedFixes: vi.fn(),
    decide: vi.fn(),
  };
}

describe('JoinMismatchSectionComponent', () => {
  let fixture: ComponentFixture<JoinMismatchSectionComponent>;
  let component: JoinMismatchSectionComponent;
  let svc: ReturnType<typeof makeServiceStub>;

  beforeEach(async () => {
    svc = makeServiceStub();
    await TestBed.configureTestingModule({
      imports: [JoinMismatchSectionComponent],
      providers: [{ provide: JoinValidationService, useValue: svc }],
    }).compileComponents();

    fixture = TestBed.createComponent(JoinMismatchSectionComponent);
    component = fixture.componentInstance;
  });

  it('enables bulk Accept-all only for criticals that have a suggestion', () => {
    svc.validations.set([makeMismatch({ severity: 'critical', suggestion: 'B.x' })]);
    fixture.detectChanges();
    expect(component.canAcceptAll()).toBe(true);
    expect(fixture.nativeElement.querySelector('.bulk-accept-btn')).not.toBeNull();
  });

  it('does NOT enable bulk Accept-all for warning/info findings', () => {
    svc.validations.set([
      makeMismatch({ id: 'w', severity: 'warning', suggestion: null }),
      makeMismatch({ id: 'i', severity: 'info', suggestion: null }),
    ]);
    fixture.detectChanges();
    expect(component.canAcceptAll()).toBe(false);
    expect(fixture.nativeElement.querySelector('.bulk-accept-btn')).toBeNull();
  });

  it('does NOT enable bulk Accept-all for a critical with no suggestion', () => {
    svc.validations.set([makeMismatch({ severity: 'critical', suggestion: null })]);
    fixture.detectChanges();
    expect(component.canAcceptAll()).toBe(false);
  });

  it('delegates bulk accept to the service', () => {
    svc.validations.set([makeMismatch()]);
    fixture.detectChanges();
    component.acceptAll();
    expect(svc.acceptAllSuggestedFixes).toHaveBeenCalledOnce();
  });

  it('groups findings by proc and sorts worst-severity first', () => {
    svc.validations.set([
      makeMismatch({ id: 'a', source_object: 'usp_Minor', severity: 'info', suggestion: null }),
      makeMismatch({ id: 'b', source_object: 'usp_Bad', severity: 'critical' }),
    ]);
    fixture.detectChanges();
    const groups = component.groups();
    expect(groups[0].name).toBe('usp_Bad');
    expect(groups[0].worstSeverity).toBe(3);
  });

  describe('Story 15.5 — actionable-first, unverified collapsed', () => {
    it('keeps unverified findings out of the actionable worklist', () => {
      svc.validations.set([
        makeMismatch({ id: 'act', display_class: 'actionable' }),
        makeMismatch({ id: 'unv', source_object: 'usp_U', category: 'table_unresolved',
          severity: 'warning', display_class: 'unverified', suggestion: null }),
      ]);
      fixture.detectChanges();
      expect(component.actionableCount()).toBe(1);
      const names = component.groups().map((g) => g.name);
      expect(names).toEqual(['usp_A']);
      expect(names).not.toContain('usp_U');
    });

    it('shows a single collapsed unverified line with the count, hiding cards until expanded', () => {
      svc.validations.set([
        makeMismatch({ id: 'u1', category: 'table_unresolved', severity: 'warning',
          display_class: 'unverified', suggestion: null }),
        makeMismatch({ id: 'u2', category: 'no_fk_evidence', severity: 'info',
          display_class: 'unverified', suggestion: null }),
      ]);
      fixture.detectChanges();
      expect(component.unverifiedCount()).toBe(2);
      const toggle = fixture.nativeElement.querySelector('.unverified-toggle');
      expect(toggle).not.toBeNull();
      expect(fixture.nativeElement.querySelector('.unverified-content')).toBeNull();

      component.toggleUnverified();
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelectorAll('.unverified-content app-join-mismatch-card').length).toBe(2);
    });

    it('does not let unverified findings drive the gate (no actionable, no bulk-accept)', () => {
      svc.validations.set([
        makeMismatch({ id: 'u', category: 'no_fk_evidence', severity: 'info',
          display_class: 'unverified', suggestion: null }),
      ]);
      fixture.detectChanges();
      expect(component.actionableCount()).toBe(0);
      expect(component.canAcceptAll()).toBe(false);
    });
  });

  describe('Epic 9 Accessibility Specs', () => {
    it('asserts aria-live presence for status changes', () => {
      svc.validations.set([makeMismatch()]);
      fixture.detectChanges();
      const countsEl = fixture.nativeElement.querySelector('.summary-counts');
      expect(countsEl?.getAttribute('aria-live')).toBe('polite');
    });
  });
});
