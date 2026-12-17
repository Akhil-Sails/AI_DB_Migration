import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { ReviewExpiredComponent } from './review-expired.component';

describe('ReviewExpiredComponent', () => {
  let fixture: ComponentFixture<ReviewExpiredComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ReviewExpiredComponent],
    }).compileComponents();
    fixture = TestBed.createComponent(ReviewExpiredComponent);
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(fixture.componentInstance).toBeTruthy();
  });

  it('shows the expired link message', () => {
    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('This review link has expired');
    expect(text).toContain('open the dashboard and click Generate Review Link');
  });
});
