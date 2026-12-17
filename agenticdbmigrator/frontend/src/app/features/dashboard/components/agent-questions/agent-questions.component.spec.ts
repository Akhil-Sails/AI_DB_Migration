import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';
import { describe, it, expect, beforeEach, vi } from 'vitest';

import { AgentQuestionsComponent, ClarifyQuestion } from './agent-questions.component';
import { SocketService } from '../../../../core/services/socket.service';

function buildSocketMock() {
  return {
    on: vi.fn(() => new Subject().asObservable()),
    isReconnecting: { set: vi.fn() },
    resync$: new Subject().asObservable(),
    connect: vi.fn(),
  };
}

describe('AgentQuestionsComponent', () => {
  let fixture: ComponentFixture<AgentQuestionsComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [AgentQuestionsComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SocketService, useFactory: buildSocketMock },
      ],
    }).compileComponents();
    fixture = TestBed.createComponent(AgentQuestionsComponent);
    fixture.componentRef.setInput('sessionId', 'sess-1');
    fixture.detectChanges();
  });

  it('should create', () => {
    expect(fixture.componentInstance).toBeTruthy();
  });

  it('should start in loading state', () => {
    expect(fixture.componentInstance.isLoading()).toBe(true);
  });

  it('should show skeleton while loading', () => {
    const skeleton = fixture.nativeElement.querySelector('.aq__skeleton');
    expect(skeleton).toBeTruthy();
  });

  it('should show empty state when 0 questions and not loading', () => {
    const comp = fixture.componentInstance;
    comp.isLoading.set(false);
    comp.questions.set([]);
    fixture.detectChanges();
    const empty = fixture.nativeElement.querySelector('.aq__empty');
    expect(empty).toBeTruthy();
    expect(empty.textContent).toContain('No relationship clarification needed');
  });

  it('should show panel header when questions exist', () => {
    const comp = fixture.componentInstance;
    comp.isLoading.set(false);
    comp.questions.set([
      {
        id: 'q1', tableName: 'order_items', columnName: 'order_id',
        inferredTargetTable: 'orders', inferredTargetColumn: 'id',
        reasoning: 'Inferred relationship', downstreamImpact: 'impact',
        relationshipType: 'one_to_many', status: 'pending',
      } satisfies ClarifyQuestion,
    ]);
    fixture.detectChanges();
    const header = fixture.nativeElement.querySelector('.aq__header');
    expect(header).toBeTruthy();
    expect(header.textContent).toContain('0 of 1');
  });

  it('confirmedCount should reflect confirmed questions', () => {
    const comp = fixture.componentInstance;
    comp.isLoading.set(false);
    comp.questions.set([
      {
        id: 'q1', tableName: 'a', columnName: 'b_id',
        inferredTargetTable: 'b', inferredTargetColumn: 'id',
        reasoning: '', downstreamImpact: '', relationshipType: 'one_to_many', status: 'confirmed',
      } satisfies ClarifyQuestion,
      {
        id: 'q2', tableName: 'c', columnName: 'd_id',
        inferredTargetTable: 'd', inferredTargetColumn: 'id',
        reasoning: '', downstreamImpact: '', relationshipType: 'one_to_many', status: 'pending',
      } satisfies ClarifyQuestion,
    ]);
    expect(comp.confirmedCount()).toBe(1);
    expect(comp.totalCount()).toBe(2);
    expect(comp.allConfirmed()).toBe(false);
  });

  it('allConfirmed should be true when all confirmed', () => {
    const comp = fixture.componentInstance;
    comp.questions.set([
      {
        id: 'q1', tableName: 'a', columnName: 'b_id',
        inferredTargetTable: 'b', inferredTargetColumn: 'id',
        reasoning: '', downstreamImpact: '', relationshipType: 'one_to_many', status: 'confirmed',
      } satisfies ClarifyQuestion,
    ]);
    expect(comp.allConfirmed()).toBe(true);
  });

  it('should show submitted message when isSubmitted is true', () => {
    const comp = fixture.componentInstance;
    comp.isLoading.set(false);
    comp.isSubmitted.set(true);
    fixture.detectChanges();
    const msg = fixture.nativeElement.querySelector('.aq__submitted');
    expect(msg).toBeTruthy();
    expect(msg.textContent).toContain('Tech Lead');
  });

  it('startEdit should set editMode to edit', () => {
    const comp = fixture.componentInstance;
    comp.isLoading.set(false);
    comp.questions.set([
      {
        id: 'q1', tableName: 'order_items', columnName: 'order_id',
        inferredTargetTable: 'orders', inferredTargetColumn: 'id',
        reasoning: '', downstreamImpact: '', relationshipType: 'one_to_many', status: 'pending',
      } satisfies ClarifyQuestion,
    ]);
    comp.startEdit();
    expect(comp.editMode()).toBe('edit');
  });

  it('startManual should set editMode to manual', () => {
    const comp = fixture.componentInstance;
    comp.isLoading.set(false);
    comp.questions.set([
      {
        id: 'q1', tableName: 'order_items', columnName: 'order_id',
        inferredTargetTable: 'orders', inferredTargetColumn: 'id',
        reasoning: '', downstreamImpact: '', relationshipType: 'one_to_many', status: 'pending',
      } satisfies ClarifyQuestion,
    ]);
    comp.startManual();
    expect(comp.editMode()).toBe('manual');
    expect(comp.manualSourceTable()).toBe('order_items');
  });

  it('cancelEdit should reset editMode to none', () => {
    const comp = fixture.componentInstance;
    comp.editMode.set('edit');
    comp.cancelEdit();
    expect(comp.editMode()).toBe('none');
  });

  it('submitAllAnswers should set isSubmitted', () => {
    const comp = fixture.componentInstance;
    comp.submitAllAnswers();
    expect(comp.isSubmitted()).toBe(true);
  });
});
