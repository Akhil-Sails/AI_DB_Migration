import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';
import { describe, it, expect, beforeEach, vi } from 'vitest';

import { ActionItemsComponent } from './action-items.component';
import { ActionItemsService } from './action-items.service';
import { ActionItem } from '../../shared/models/action-item.model';
import { SocketService } from '../../core/services/socket.service';

function buildSocketMock() {
  return {
    on: vi.fn(() => new Subject().asObservable()),
    isReconnecting: { set: vi.fn() },
    resync$: new Subject().asObservable(),
    connect: vi.fn(),
  };
}

function makeItem(partial: Partial<ActionItem> = {}): ActionItem {
  return {
    id: 'item-1',
    sessionId: 'sess-1',
    status: 'pending_approval',
    role: 'developer',
    description: 'Test item',
    stage: 'CLARIFY',
    createdAt: new Date().toISOString(),
    updatedAt: new Date().toISOString(),
    ...partial,
  };
}

describe('ActionItemsComponent', () => {
  let fixture: ComponentFixture<ActionItemsComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ActionItemsComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SocketService, useFactory: buildSocketMock },
      ],
    }).compileComponents();
    fixture = TestBed.createComponent(ActionItemsComponent);
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(fixture.componentInstance).toBeTruthy();
  });

  it('should show empty state when no items', () => {
    const svc = TestBed.inject(ActionItemsService);
    svc.actionItems.set([]);
    fixture.detectChanges();
    const empty = fixture.nativeElement.querySelector('.ai__empty');
    expect(empty).toBeTruthy();
  });

  it('should render active items', () => {
    const svc = TestBed.inject(ActionItemsService);
    svc.actionItems.set([makeItem({ status: 'pending_approval' })]);
    fixture.detectChanges();
    const items = fixture.nativeElement.querySelectorAll('.ai__item');
    expect(items.length).toBe(1);
  });

  it('should not render resolved items in main list', () => {
    const svc = TestBed.inject(ActionItemsService);
    svc.actionItems.set([makeItem({ status: 'resolved' })]);
    fixture.detectChanges();
    const mainList = fixture.nativeElement.querySelector('.ai__list:not(.ai__list--resolved)');
    expect(mainList?.querySelectorAll('.ai__item').length ?? 0).toBe(0);
  });

  it('should show resolved section toggle when resolved items exist', () => {
    const svc = TestBed.inject(ActionItemsService);
    svc.actionItems.set([makeItem({ id: 'r1', status: 'resolved' })]);
    fixture.detectChanges();
    const toggle = fixture.nativeElement.querySelector('.ai__resolved-toggle');
    expect(toggle).toBeTruthy();
    expect(toggle.textContent).toContain('1 resolved item');
  });

  it('should toggle resolved section visibility', () => {
    const svc = TestBed.inject(ActionItemsService);
    svc.actionItems.set([makeItem({ id: 'r1', status: 'resolved' })]);
    fixture.detectChanges();
    expect(fixture.componentInstance.showResolved()).toBe(false);
    const toggle = fixture.nativeElement.querySelector('.ai__resolved-toggle');
    toggle.click();
    fixture.detectChanges();
    expect(fixture.componentInstance.showResolved()).toBe(true);
  });

  it('pendingCount should count pending_approval and changes_requested', () => {
    const svc = TestBed.inject(ActionItemsService);
    svc.actionItems.set([
      makeItem({ id: '1', status: 'pending_approval' }),
      makeItem({ id: '2', status: 'changes_requested' }),
      makeItem({ id: '3', status: 'confirmed' }),
    ]);
    expect(svc.pendingCount()).toBe(2);
  });

  it('setRole should update role signal', () => {
    fixture.componentInstance.setRole('tech_lead');
    expect(fixture.componentInstance.role()).toBe('tech_lead');
  });

  it('statusLabel should return human-readable labels', () => {
    const comp = fixture.componentInstance;
    expect(comp.statusLabel('pending_approval')).toBe('Pending');
    expect(comp.statusLabel('confirmed')).toBe('Confirmed');
    expect(comp.statusLabel('resolved')).toBe('Resolved');
  });
});
