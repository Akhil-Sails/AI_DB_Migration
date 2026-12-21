import { inject, ChangeDetectionStrategy, Component, computed, effect, input, output, signal } from '@angular/core';
import { DestinationService } from '../../../../core/services/destination.service';
import { FormsModule } from '@angular/forms';
import { MappingDiffComponent } from '../../../../shared/components/mapping-diff/mapping-diff.component';
import { MappingFieldType, MappingProposal, formatMappingName } from '../../review.model';
import { ConfidenceBadgeComponent } from '../confidence-badge/confidence-badge.component';

function flattenPropsForDisplay(
  props: Record<string, MappingFieldType>,
  depth = 0,
  parentPath = '',
): Array<{ path: string; name: string; type: string; depth: number; evidence?: any }> {
  const rows: Array<{ path: string; name: string; type: string; depth: number; evidence?: any }> = [];
  for (const [name, def] of Object.entries(props)) {
    const path = parentPath ? `${parentPath}.${name}` : name;
    rows.push({ path, name, type: def?.type ?? 'object', depth, evidence: def?.evidence });
    if (def?.properties) {
      rows.push(...flattenPropsForDisplay(def.properties, depth + 1, path));
    }
  }
  return rows;
}
import { FieldEditorComponent } from '../field-editor/field-editor.component';
import { LowConfidenceGateModalComponent } from '../low-confidence-gate-modal/low-confidence-gate-modal.component';

const STATUS_LABELS: Record<MappingProposal['status'], string> = {
  pending_review: 'Pending Review',
  changes_requested: 'Changes Requested',
  approved: 'Approved',
  rejected: 'Rejected',
};

@Component({
  selector: 'app-mapping-card',
  templateUrl: './mapping-card.component.html',
  styleUrl: './mapping-card.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [
    FormsModule,
    MappingDiffComponent,
    ConfidenceBadgeComponent,
    FieldEditorComponent,
    LowConfidenceGateModalComponent,
  ],
})
export class MappingCardComponent {
  readonly dest = inject(DestinationService);
  readonly mapping = input.required<MappingProposal>();
  readonly waiting = input<boolean>(false);

  readonly approve = output<void>();
  readonly reject = output<void>();
  readonly submitFeedback = output<string>();
  readonly applyFields = output<Record<string, MappingFieldType>>();

  readonly expanded = signal(true);
  readonly feedbackText = signal('');
  readonly editingFields = signal(false);
  readonly showLowConfidenceGate = signal(false);
  readonly showRejectConfirm = signal(false);

  readonly statusLabel = computed(() => STATUS_LABELS[this.mapping().status]);

  readonly confidence = computed(() => this.mapping().content.confidence ?? 'medium');

  readonly isLowConfidence = computed(() => this.confidence() === 'low');

  readonly indexName = computed(() => formatMappingName(this.mapping().mappingId));

  readonly fields = computed(() =>
    flattenPropsForDisplay(this.mapping().content.mapping?.properties ?? {}),
  );

  readonly currentProperties = computed(() => this.mapping().content.mapping?.properties ?? {});

  readonly previousProperties = computed(() => this.mapping().previousContent?.mapping?.properties ?? null);

  readonly showDiff = computed(() => this.mapping().versionNumber > 1);

  constructor() {
    effect(() => {
      if (this.mapping().status === 'approved' || this.mapping().status === 'rejected') {
        this.expanded.set(false);
      }
    });
  }

  toggleExpanded(): void {
    this.expanded.update((value) => !value);
  }

  onApprove(): void {
    if (this.isLowConfidence()) {
      this.showLowConfidenceGate.set(true);
      return;
    }
    this.approve.emit();
  }

  onSubmitFeedback(): void {
    const text = this.feedbackText().trim();
    if (!text) return;
    this.submitFeedback.emit(text);
    this.feedbackText.set('');
  }

  toggleFieldEditor(): void {
    this.editingFields.update((value) => !value);
  }

  onApplyFields(properties: Record<string, MappingFieldType>): void {
    this.applyFields.emit(properties);
    this.editingFields.set(false);
  }

  onCancelFieldEditor(): void {
    this.editingFields.set(false);
  }

  onReject(): void {
    this.showRejectConfirm.set(true);
  }

  onRejectConfirm(): void {
    this.showRejectConfirm.set(false);
    this.reject.emit();
  }

  onRejectCancel(): void {
    this.showRejectConfirm.set(false);
  }

  onGateConfirm(): void {
    this.showLowConfidenceGate.set(false);
    this.approve.emit();
  }

  onGateCancel(): void {
    this.showLowConfidenceGate.set(false);
  }
}
