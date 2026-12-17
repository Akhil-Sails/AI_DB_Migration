import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { JoinValidationService } from '../../join-validation.service';
import { JoinMismatchCardComponent } from '../join-mismatch-card/join-mismatch-card.component';
import { JoinMismatch } from '../../code-insight.service';

interface ProcGroup {
  name: string;
  mismatches: JoinMismatch[];
  expanded: boolean;
  worstSeverity: number;
}

@Component({
  selector: 'app-join-mismatch-section',
  standalone: true,
  imports: [CommonModule, JoinMismatchCardComponent],
  templateUrl: './join-mismatch-section.component.html',
  styleUrl: './join-mismatch-section.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class JoinMismatchSectionComponent {
  readonly joinValSvc = inject(JoinValidationService);

  readonly actionableCount = this.joinValSvc.totalActionable;
  readonly verifiedCount = this.joinValSvc.verifiedCount;

  // Story 15.5: unverified findings collapse behind one expandable line.
  readonly unverifiedValidations = this.joinValSvc.unverifiedValidations;
  readonly unverifiedCount = this.joinValSvc.unverifiedCount;
  readonly unverifiedExpanded = signal(false);

  readonly groups = computed(() => {
    const actionable = this.joinValSvc.actionableValidations();
    const map = new Map<string, JoinMismatch[]>();
    
    for (const m of actionable) {
      const arr = map.get(m.source_object) || [];
      arr.push(m);
      map.set(m.source_object, arr);
    }

    const severityScore = (sev: string) => sev === 'critical' ? 3 : sev === 'warning' ? 2 : 1;

    const result: ProcGroup[] = Array.from(map.entries()).map(([name, mismatches]) => ({
      name,
      mismatches,
      expanded: true,
      worstSeverity: Math.max(...mismatches.map(m => severityScore(m.severity)))
    }));

    result.sort((a, b) => b.worstSeverity - a.worstSeverity);
    
    // Auto-collapse non-criticals if there are criticals
    const hasCritical = result.some(g => g.worstSeverity === 3);
    if (hasCritical) {
      result.forEach(g => {
        if (g.worstSeverity < 3) g.expanded = false;
      });
    }

    return result;
  });

  readonly canAcceptAll = computed(() => {
    const criticals = this.joinValSvc.criticalValidations();
    const actionableWithSuggestion = criticals.filter(v => v.status === 'unreviewed' && !!v.suggestion);
    return actionableWithSuggestion.length > 0;
  });

  toggleGroup(group: ProcGroup) {
    group.expanded = !group.expanded;
  }

  toggleUnverified() {
    this.unverifiedExpanded.update(v => !v);
  }

  acceptAll() {
    this.joinValSvc.acceptAllSuggestedFixes();
  }

  onDecide(findingId: string, event: { decision: 'accept_fix' | 'keep_as_is' | 'not_a_bug', reason?: string }) {
    this.joinValSvc.decide(findingId, event.decision, event.reason);
  }
}
