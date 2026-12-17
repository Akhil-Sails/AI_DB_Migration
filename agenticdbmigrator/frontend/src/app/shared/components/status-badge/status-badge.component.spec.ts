import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { BadgeStatus, StatusBadgeComponent } from './status-badge.component';

function render(status: BadgeStatus, progress?: number): ComponentFixture<StatusBadgeComponent> {
  const fixture = TestBed.createComponent(StatusBadgeComponent);
  fixture.componentRef.setInput('status', status);
  if (progress !== undefined) fixture.componentRef.setInput('progress', progress);
  fixture.detectChanges();
  return fixture;
}

describe('StatusBadgeComponent', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [StatusBadgeComponent],
    }).compileComponents();
  });

  const statusCases: Array<[BadgeStatus, string, string]> = [
    ['analyzing',    'Analyzing',    'var(--color-info)'],
    ['proposed',     'Proposed',     'var(--color-accent)'],
    ['under_review', 'Under Review', 'var(--color-warning)'],
    ['approved',     'Approved',     'var(--color-success)'],
    ['migrating',    'Migrating',    'var(--color-accent)'],
    ['migrated',     'Migrated',     'var(--color-success)'],
    ['validated',    'Validated',    'var(--color-success)'],
    ['flagged',      'Flagged',      'var(--color-warning)'],
    ['error',        'Error',        'var(--color-danger)'],
  ];

  for (const [status, expectedLabel, expectedColor] of statusCases) {
    it(`should render label "${expectedLabel}" for status "${status}"`, () => {
      const fixture = render(status);
      const badge: HTMLElement = fixture.nativeElement.querySelector('.badge');
      expect(badge.textContent?.trim()).toBe(expectedLabel);
    });

    it(`should apply correct color var for status "${status}"`, () => {
      const fixture = render(status);
      expect(fixture.componentInstance.colorVar()).toBe(expectedColor);
    });
  }

  it('should append progress percentage when status is migrating', () => {
    const fixture = render('migrating', 42);
    const badge: HTMLElement = fixture.nativeElement.querySelector('.badge');
    expect(badge.textContent?.trim()).toBe('Migrating · 42%');
  });

  it('should not append percentage when progress is null', () => {
    const fixture = render('migrating');
    const badge: HTMLElement = fixture.nativeElement.querySelector('.badge');
    expect(badge.textContent?.trim()).toBe('Migrating');
  });
});
