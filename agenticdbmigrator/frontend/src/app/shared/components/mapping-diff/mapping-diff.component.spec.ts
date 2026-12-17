import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { MappingDiffComponent, MappingDiffField } from './mapping-diff.component';

function render(
  previous: Record<string, MappingDiffField> | null,
  current: Record<string, MappingDiffField>,
  versionNumber = 2,
  createdAt = '2026-06-11T00:00:00Z',
): ComponentFixture<MappingDiffComponent> {
  const fixture = TestBed.createComponent(MappingDiffComponent);
  fixture.componentRef.setInput('previousProperties', previous);
  fixture.componentRef.setInput('currentProperties', current);
  fixture.componentRef.setInput('versionNumber', versionNumber);
  fixture.componentRef.setInput('createdAt', createdAt);
  fixture.detectChanges();
  return fixture;
}

describe('MappingDiffComponent', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [MappingDiffComponent],
    }).compileComponents();
  });

  it('shows an added field as Created', () => {
    const fixture = render({ order_id: { type: 'keyword' } }, {
      order_id: { type: 'keyword' },
      customer_name: { type: 'text' },
    });

    const row = fixture.nativeElement.querySelector('.diff-created');
    expect(row).toBeTruthy();
    expect(row.querySelector('.diff-name').textContent.trim()).toBe('customer_name');
    expect(row.querySelector('.diff-type').textContent.trim()).toBe('text');
  });

  it('shows a removed field as Removed', () => {
    const fixture = render(
      { order_id: { type: 'keyword' }, billing_address: { type: 'keyword' } },
      { order_id: { type: 'keyword' } },
    );

    const row = fixture.nativeElement.querySelector('.diff-removed');
    expect(row).toBeTruthy();
    expect(row.querySelector('.diff-name').textContent.trim()).toBe('billing_address');
    expect(row.querySelector('.diff-type').textContent.trim()).toBe('keyword');
  });

  it('shows a changed field type as Updated with old -> new', () => {
    const fixture = render(
      { total_amount: { type: 'integer' } },
      { total_amount: { type: 'double' } },
    );

    const row = fixture.nativeElement.querySelector('.diff-updated');
    expect(row).toBeTruthy();
    expect(row.querySelector('.type-change').textContent.trim()).toBe('integer → double');
  });

  it('does not highlight unchanged fields', () => {
    const fixture = render(
      { order_id: { type: 'keyword' } },
      { order_id: { type: 'keyword' } },
    );

    expect(fixture.nativeElement.querySelector('.diff-created')).toBeFalsy();
    expect(fixture.nativeElement.querySelector('.diff-removed')).toBeFalsy();
    expect(fixture.nativeElement.querySelector('.diff-updated')).toBeFalsy();

    const row = fixture.nativeElement.querySelector('.diff-row');
    expect(row.querySelector('.diff-name').textContent.trim()).toBe('order_id');
    expect(row.querySelector('.diff-type').textContent.trim()).toBe('keyword');
  });

  it('toggles to the full field table view', () => {
    const fixture = render(
      { order_id: { type: 'keyword' } },
      { order_id: { type: 'keyword' }, customer_name: { type: 'text' } },
    );

    expect(fixture.nativeElement.querySelectorAll('.diff-row').length).toBe(2);

    const toggle: HTMLButtonElement = fixture.nativeElement.querySelector('.diff-toggle');
    toggle.click();
    fixture.detectChanges();

    const rows = fixture.nativeElement.querySelectorAll('.diff-row');
    expect(rows.length).toBe(2);
    expect([...rows].some((r: HTMLElement) => r.className.includes('diff-created'))).toBe(false);
  });

  it('shows the version number and created_at in the header', () => {
    const fixture = render(null, { order_id: { type: 'keyword' } }, 3, '2026-06-11T12:00:00Z');

    expect(fixture.nativeElement.querySelector('.diff-version').textContent.trim()).toBe('Version 3');
    expect(fixture.nativeElement.querySelector('.diff-timestamp').textContent.trim()).toBe(
      '2026-06-11T12:00:00Z',
    );
  });

  it('shows nested sub-fields under their parent in the full field view', () => {
    const fixture = render(null, {
      customer: {
        type: 'object',
        properties: { name: { type: 'keyword' }, email: { type: 'text' } },
      },
    });

    const toggle: HTMLButtonElement = fixture.nativeElement.querySelector('.diff-toggle');
    toggle.click();
    fixture.detectChanges();

    const rows: NodeListOf<HTMLElement> = fixture.nativeElement.querySelectorAll('.diff-row');
    expect(rows.length).toBe(3); // customer + name + email
    expect(rows[0].querySelector('.diff-name')!.textContent!.trim()).toBe('customer');
    expect(rows[1].querySelector('.diff-name')!.textContent!.trim()).toBe('name');
    expect(rows[2].querySelector('.diff-name')!.textContent!.trim()).toBe('email');
  });
});
