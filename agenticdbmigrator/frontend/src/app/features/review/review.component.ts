import { ChangeDetectionStrategy, Component, ElementRef, QueryList, ViewChildren, computed, effect, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../environments/environment';
import { MappingCardComponent } from './components/mapping-card/mapping-card.component';
import { MappingFieldType, formatMappingName } from './review.model';
import { ReviewService } from './review.service';
import { ReviewSessionService } from './review-session.service';

@Component({
  selector: 'app-review',
  templateUrl: './review.component.html',
  styleUrl: './review.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [MappingCardComponent],
})
export class ReviewComponent {
  private http = inject(HttpClient);
  private reviewSession = inject(ReviewSessionService);
  readonly reviewService = inject(ReviewService);

  @ViewChildren('cardEl') private cardEls!: QueryList<ElementRef<HTMLElement>>;

  readonly mappings = this.reviewService.mappings;
  readonly pendingCount = this.reviewService.pendingCount;
  readonly approvedCount = this.reviewService.approvedCount;
  readonly rejectedCount = this.reviewService.rejectedCount;
  readonly waitingMappingIds = this.reviewService.waitingMappingIds;
  readonly canApproveAll = this.reviewService.canApproveAll;

  readonly showApproveAllConfirm = signal(false);

  readonly pendingMappings = computed(() =>
    this.mappings().filter((m) => m.status !== 'approved' && m.status !== 'rejected'),
  );
  readonly revisedPendingCount = computed(
    () => this.pendingMappings().filter((m) => m.versionNumber > 1).length,
  );
  readonly pendingMappingNames = computed(() =>
    this.pendingMappings().map((m) => formatMappingName(m.mappingId)),
  );

  constructor() {
    effect(() => {
      const sessionId = this.reviewSession.sessionId();
      if (sessionId) {
        this.reviewService.load(sessionId);
      }
    });
  }

  isWaiting(mappingId: string): boolean {
    return this.waitingMappingIds().has(mappingId);
  }

  onApprove(mappingId: string): void {
    const sessionId = this.reviewSession.sessionId();
    if (!sessionId) return;

    this.reviewService.approveMapping(mappingId, sessionId).subscribe(() => {
      queueMicrotask(() => this._scrollToNextPending());
    });
  }

  onSubmitFeedback(mappingId: string, text: string): void {
    const sessionId = this.reviewSession.sessionId();
    if (!sessionId) return;

    this.reviewService.submitFeedback(mappingId, sessionId, text).subscribe();
  }

  onReject(mappingId: string): void {
    const sessionId = this.reviewSession.sessionId();
    if (!sessionId) return;

    this.reviewService.rejectMapping(mappingId, sessionId).subscribe();
  }

  onApplyFields(mappingId: string, properties: Record<string, MappingFieldType>): void {
    const sessionId = this.reviewSession.sessionId();
    if (!sessionId) return;

    this.reviewService.updateFields(mappingId, sessionId, properties).subscribe();
  }

  openApproveAllConfirm(): void {
    if (!this.canApproveAll()) return;
    this.showApproveAllConfirm.set(true);
  }

  cancelApproveAll(): void {
    this.showApproveAllConfirm.set(false);
  }

  confirmApproveAll(): void {
    this.showApproveAllConfirm.set(false);
    const sessionId = this.reviewSession.sessionId();
    if (!sessionId) return;

    this.http
      .post(`${environment.apiUrl}/api/mappings/approve-all`, { session_id: sessionId })
      .subscribe(() => this.reviewService.load(sessionId));
  }

  private _scrollToNextPending(): void {
    const mappings = this.mappings();
    const nextIndex = mappings.findIndex((m) => m.status !== 'approved');
    if (nextIndex === -1) return;

    const el = this.cardEls?.get(nextIndex)?.nativeElement;
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
}
