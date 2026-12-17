import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { HttpClient, HttpContext } from '@angular/common/http';
import { DatePipe } from '@angular/common';
import { SILENT_ERROR } from '../../../../core/interceptors/http-error.interceptor';
import { environment } from '../../../../../environments/environment';
import { SocketService } from '../../../../core/services/socket.service';
import { DashboardService } from '../../dashboard.service';

export type RelationshipType = 'one_to_many' | 'many_to_one' | 'one_to_one' | 'many_to_many';

export interface ClarifyQuestion {
  id: string;
  tableName: string;
  columnName: string;
  inferredTargetTable: string;
  inferredTargetColumn: string;
  reasoning: string;
  downstreamImpact: string;
  relationshipType: RelationshipType;
  status: 'pending' | 'confirmed';
}

interface DeveloperAnswerPayload {
  session_id: string;
  confirmed: boolean;
  relationship_type: string;
  source_table: string | null;
  source_column: string | null;
  target_table: string | null;
  target_column: string | null;
  notes: string;
}

@Component({
  selector: 'app-agent-questions',
  templateUrl: './agent-questions.component.html',
  styleUrl: './agent-questions.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [FormsModule, DatePipe],
})
export class AgentQuestionsComponent {
  readonly sessionId = input.required<string>();

  private http = inject(HttpClient);
  private socket = inject(SocketService);
  private dashboardSvc = inject(DashboardService);
  private destroyRef = inject(DestroyRef);

  readonly questions = signal<ClarifyQuestion[]>([]);
  readonly isLoading = signal(true);
  readonly isSubmitted = signal(false);
  readonly lastSavedAt = signal<Date | null>(null);

  readonly confirmedCount = computed(
    () => this.questions().filter((q) => q.status === 'confirmed').length,
  );
  readonly totalCount = computed(() => this.questions().length);
  readonly allConfirmed = computed(
    () => this.totalCount() > 0 && this.confirmedCount() === this.totalCount(),
  );

  readonly activeQuestion = computed(
    () => this.questions().find((q) => q.status === 'pending') ?? null,
  );
  readonly confirmedQuestions = computed(
    () => this.questions().filter((q) => q.status === 'confirmed'),
  );

  readonly availableTables = computed(
    () => (this.dashboardSvc.erGraph()?.nodes ?? []).map((n) => n.id),
  );

  // Edit-in-place state (active question)
  readonly editMode = signal<'none' | 'edit' | 'manual'>('none');
  readonly editRelType = signal<RelationshipType>('one_to_many');
  readonly manualSourceTable = signal('');
  readonly manualTargetTable = signal('');
  readonly manualRelType = signal<RelationshipType>('one_to_many');
  readonly manualNotes = signal('');

  // Collapsed/expanded state for confirmed questions
  private expandedIds = signal<Set<string>>(new Set());

  constructor() {
    // Load questions reactively whenever sessionId changes (also fires on init)
    effect(() => this._load(this.sessionId()));

    // Subscribe to new questions pushed by Socket.IO
    this.socket
      .on<{ question_id: string }>('pipeline:question_created')
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe(() => this._load(this.sessionId()));
  }

  isExpanded(id: string): boolean {
    return this.expandedIds().has(id);
  }

  toggleExpand(id: string): void {
    this.expandedIds.update((s) => {
      const next = new Set(s);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  }

  revise(questionId: string): void {
    this.questions.update((qs) =>
      qs.map((q) => (q.id === questionId ? { ...q, status: 'pending' } : q)),
    );
  }

  startEdit(): void {
    const q = this.activeQuestion();
    if (!q) return;
    this.editRelType.set(q.relationshipType);
    this.editMode.set('edit');
  }

  startManual(): void {
    const q = this.activeQuestion();
    if (!q) return;
    this.manualSourceTable.set(q.tableName);
    this.manualTargetTable.set(q.inferredTargetTable);
    this.manualRelType.set(q.relationshipType);
    this.manualNotes.set('');
    this.editMode.set('manual');
  }

  cancelEdit(): void {
    this.editMode.set('none');
  }

  confirm(): void {
    const q = this.activeQuestion();
    if (!q) return;
    this._submitAnswer({
      session_id: this.sessionId(),
      confirmed: true,
      relationship_type: q.relationshipType,
      source_table: q.tableName,
      source_column: q.columnName,
      target_table: q.inferredTargetTable,
      target_column: q.inferredTargetColumn,
      notes: '',
    }, q.id);
  }

  confirmWithEdit(): void {
    const q = this.activeQuestion();
    if (!q) return;
    this._submitAnswer({
      session_id: this.sessionId(),
      confirmed: true,
      relationship_type: this.editRelType(),
      source_table: q.tableName,
      source_column: q.columnName,
      target_table: q.inferredTargetTable,
      target_column: q.inferredTargetColumn,
      notes: '',
    }, q.id);
  }

  applyManual(): void {
    const q = this.activeQuestion();
    if (!q) return;
    this._submitAnswer({
      session_id: this.sessionId(),
      confirmed: true,
      relationship_type: this.manualRelType(),
      source_table: this.manualSourceTable() || null,
      source_column: q.columnName,
      target_table: this.manualTargetTable() || null,
      target_column: 'id',
      notes: this.manualNotes(),
    }, q.id);
  }

  submitAllAnswers(): void {
    this.isSubmitted.set(true);
  }

  private _submitAnswer(payload: DeveloperAnswerPayload, questionId: string): void {
    this.http
      .post<unknown>(
        `${environment.apiUrl}/api/clarify/questions/${questionId}/developer-answer`,
        payload,
      )
      .subscribe({
        next: () => {
          this.questions.update((qs) =>
            qs.map((q) => (q.id === questionId ? { ...q, status: 'confirmed' } : q)),
          );
          this.lastSavedAt.set(new Date());
          this.editMode.set('none');
        },
      });
  }

  private _load(sessionId: string): void {
    this.isLoading.set(true);
    this.http
      .get<{ data: { open: any[]; confirmed: any[] } }>(
        `${environment.apiUrl}/api/clarify/questions?session_id=${sessionId}`,
        { context: new HttpContext().set(SILENT_ERROR, true) },
      )
      .subscribe({
        next: (resp) => {
          const toQuestion = (raw: any, status: 'pending' | 'confirmed'): ClarifyQuestion => ({
            id: raw.id ?? raw.question_id,
            tableName: raw.table_name ?? raw.source_table ?? '',
            columnName: raw.column_name ?? raw.source_column ?? '',
            inferredTargetTable: raw.inferred_target_table ?? raw.target_table ?? '',
            inferredTargetColumn: raw.inferred_target_column ?? raw.target_column ?? 'id',
            reasoning: raw.reasoning ?? '',
            downstreamImpact: raw.downstream_impact ?? '',
            relationshipType: (raw.relationship_type ?? 'one_to_many') as RelationshipType,
            status,
          });
          const confirmed = (resp.data.confirmed ?? []).map((r) => toQuestion(r, 'confirmed'));
          const open = (resp.data.open ?? []).map((r) => toQuestion(r, 'pending'));
          this.questions.set([...confirmed, ...open]);
          this.isLoading.set(false);
        },
        error: () => {
          // Session may still be initialising (checkpoint not yet written).
          // Stop the spinner — the pipeline:question_created socket event will
          // trigger another _load() call once the state is ready.
          this.isLoading.set(false);
        },
      });
  }
}
