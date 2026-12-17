import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { MappingConfidence } from '../../review.model';

interface ConfidenceConfig {
  label: string;
  colorVar: string;
  icon: string | null;
}

const CONFIDENCE_MAP: Record<MappingConfidence, ConfidenceConfig> = {
  high: { label: 'High', colorVar: 'var(--color-confidence-high)', icon: null },
  medium: { label: 'Medium', colorVar: 'var(--color-confidence-med)', icon: null },
  low: { label: 'Low', colorVar: 'var(--color-confidence-low)', icon: '⚠' },
};

@Component({
  selector: 'app-confidence-badge',
  templateUrl: './confidence-badge.component.html',
  styleUrl: './confidence-badge.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
})
export class ConfidenceBadgeComponent {
  readonly confidence = input.required<MappingConfidence>();

  readonly config = computed(() => CONFIDENCE_MAP[this.confidence()]);
}
