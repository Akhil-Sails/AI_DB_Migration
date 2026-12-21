import { Component, computed, input } from '@angular/core';

export type BadgeStatus =
  | 'analyzing'
  | 'proposed'
  | 'under_review'
  | 'approved'
  | 'migrating'
  | 'migrated'
  | 'validated'
  | 'flagged'
  | 'error'
  | 'eligible'
  | 'unanalyzed'
  | 'excluded';

interface BadgeConfig {
  label: string;
  colorVar: string;
}

const STATUS_MAP: Record<BadgeStatus, BadgeConfig> = {
  analyzing:    { label: 'Analyzing',    colorVar: 'var(--color-info)'    },
  proposed:     { label: 'Proposed',     colorVar: 'var(--color-accent)'  },
  under_review: { label: 'Under Review', colorVar: 'var(--color-warning)' },
  approved:     { label: 'Approved',     colorVar: 'var(--color-success)' },
  migrating:    { label: 'Migrating',    colorVar: 'var(--color-accent)'  },
  migrated:     { label: 'Migrated',     colorVar: 'var(--color-success)' },
  validated:    { label: 'Validated',    colorVar: 'var(--color-success)' },
  flagged:      { label: 'Flagged',      colorVar: 'var(--color-warning)' },
  error:        { label: 'Error',        colorVar: 'var(--color-danger)'  },
  eligible:     { label: 'Eligible',     colorVar: 'var(--color-info)'    },
  unanalyzed:   { label: 'Unanalyzed',   colorVar: 'var(--color-text-muted)' },
  excluded:     { label: 'Excluded',     colorVar: 'var(--color-text-muted)' },
};

@Component({
  selector: 'app-status-badge',
  templateUrl: './status-badge.component.html',
  styleUrl: './status-badge.component.scss',
})
export class StatusBadgeComponent {
  readonly status = input.required<BadgeStatus>();
  readonly progress = input<number | null>(null);

  readonly config = computed(() => STATUS_MAP[this.status()] ?? STATUS_MAP['error']);

  readonly label = computed(() => {
    const cfg = this.config();
    if (this.status() === 'migrating' && this.progress() !== null) {
      return `${cfg.label} · ${this.progress()}%`;
    }
    return cfg.label;
  });

  readonly colorVar = computed(() => this.config().colorVar);
}
