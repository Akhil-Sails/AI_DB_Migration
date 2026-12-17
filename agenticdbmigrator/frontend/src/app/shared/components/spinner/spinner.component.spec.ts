import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { SpinnerComponent } from './spinner.component';
import { Component } from '@angular/core';

@Component({
  template: `<app-spinner [size]="size" />`,
  imports: [SpinnerComponent],
})
class HostComponent {
  size: 'sm' | 'md' | 'lg' = 'md';
}

describe('SpinnerComponent', () => {
  let fixture: ComponentFixture<SpinnerComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [SpinnerComponent],
    }).compileComponents();
    fixture = TestBed.createComponent(SpinnerComponent);
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(fixture.componentInstance).toBeTruthy();
  });

  it('should default size to md', () => {
    expect(fixture.componentInstance.size()).toBe('md');
  });

  it('should apply size class to host element', () => {
    fixture.componentRef.setInput('size', 'lg');
    fixture.detectChanges();
    const span: HTMLElement = fixture.nativeElement.querySelector('.spinner');
    expect(span.className).toContain('spinner--lg');
  });

  it('should render svg and static fallback elements', () => {
    const svg = fixture.nativeElement.querySelector('svg');
    const staticEl = fixture.nativeElement.querySelector('.spinner__static');
    expect(svg).toBeTruthy();
    expect(staticEl).toBeTruthy();
  });

  it('should have role="status" on the wrapper', () => {
    const span: HTMLElement = fixture.nativeElement.querySelector('[role="status"]');
    expect(span).toBeTruthy();
  });
});
