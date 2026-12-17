import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { ConfidenceBadgeComponent } from './confidence-badge.component';
import { MappingConfidence } from '../../review.model';

function render(confidence: MappingConfidence): ComponentFixture<ConfidenceBadgeComponent> {
  const fixture = TestBed.createComponent(ConfidenceBadgeComponent);
  fixture.componentRef.setInput('confidence', confidence);
  fixture.detectChanges();
  return fixture;
}

describe('ConfidenceBadgeComponent', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ConfidenceBadgeComponent],
    }).compileComponents();
  });

  it('renders "High" with no warning icon', () => {
    const fixture = render('high');
    const el = fixture.nativeElement as HTMLElement;
    expect(el.textContent?.trim()).toBe('High');
    expect(el.querySelector('.confidence-icon')).toBeNull();
  });

  it('renders "Medium" with no warning icon', () => {
    const fixture = render('medium');
    const el = fixture.nativeElement as HTMLElement;
    expect(el.textContent?.trim()).toBe('Medium');
    expect(el.querySelector('.confidence-icon')).toBeNull();
  });

  it('renders "Low" with a warning icon', () => {
    const fixture = render('low');
    const el = fixture.nativeElement as HTMLElement;
    expect(el.textContent?.trim()).toBe('⚠ Low');
    expect(el.querySelector('.confidence-icon')).toBeTruthy();
  });
});
