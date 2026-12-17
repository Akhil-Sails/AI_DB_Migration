import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { ReportComponent } from './report.component';
import { ReadinessReport } from '../../readiness-scan.service';

function makeReport(overrides: Partial<ReadinessReport> = {}): ReadinessReport {
  return {
    score: {
      complexity: 'low',
      risk: 'green',
      headline: 'All good',
      signals: {
        tables_count: 5,
        fk_count: 5,
        implied_relationships_count: 0,
        orphaned_tables_count: 0,
        suspect_joins_count: 0,
        sp_count: 0,
        fk_density: 1.0,
      },
    },
    suspect_joins: [],
    orphaned_tables: [],
    hidden_relationships: [],
    ...overrides,
  };
}

describe('ReportComponent (Epic 9 A11y)', () => {
  let fixture: ComponentFixture<ReportComponent>;
  let component: ReportComponent;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ReportComponent],
    }).compileComponents();

    fixture = TestBed.createComponent(ReportComponent);
    component = fixture.componentInstance;
  });

  it('asserts color+label pairing for red risk', () => {
    component.report = makeReport({
      score: { ...makeReport().score, risk: 'red' },
    });
    fixture.detectChanges();
    let root = fixture.nativeElement as HTMLElement;
    let header = root.firstElementChild?.firstElementChild as HTMLElement;
    expect(header?.classList.contains('bg-red-50')).toBe(true);
    let badge = root.querySelector('.rounded-full.text-sm');
    expect(badge?.classList.contains('bg-red-100')).toBe(true);
    expect(badge?.textContent?.trim()).toContain('Risk: RED');
  });

  it('asserts color+label pairing for amber risk', () => {
    component.report = makeReport({
      score: { ...makeReport().score, risk: 'amber' },
    });
    fixture.detectChanges();
    const root = fixture.nativeElement as HTMLElement;
    const header = root.firstElementChild?.firstElementChild as HTMLElement;
    expect(header?.classList.contains('bg-amber-50')).toBe(true);
    const badge = root.querySelector('.rounded-full.text-sm');
    expect(badge?.classList.contains('bg-amber-100')).toBe(true);
    expect(badge?.textContent?.trim()).toContain('Risk: AMBER');
  });

  it('asserts color+label pairing for suspect joins', () => {
    component.report = makeReport({
      suspect_joins: [{ severity: 'warning', detail: 'test' }],
    });
    fixture.detectChanges();
    const root = fixture.nativeElement as HTMLElement;
    
    // Check the join warning badge
    const joinBadge = root.querySelector('.inline-flex.items-center.px-2');
    expect(joinBadge?.classList.contains('bg-amber-100')).toBe(true);
    expect(joinBadge?.textContent?.trim()).toContain('WARNING');
  });
});
