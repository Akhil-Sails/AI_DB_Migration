import { Component, Input, Output, EventEmitter, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { ProjectCard } from '../portfolio.component';
import { environment } from '../../../../environments/environment';
import { SessionLogComponent } from '../../../layout/session-log.component';

interface ProjectConfig {
  name: string;
  source_engine: string;
  target_engine: string;
  created_at: string;
  config: Record<string, Record<string, unknown>> | null;
}

@Component({
  selector: 'app-portfolio-card',
  standalone: true,
  imports: [CommonModule, SessionLogComponent],
  templateUrl: './portfolio-card.component.html',
  styleUrls: ['./portfolio-card.component.scss']
})
export class PortfolioCardComponent {
  @Input({ required: true }) project!: ProjectCard;
  @Output() deleteProject = new EventEmitter<string>();

  private router = inject(Router);
  private http = inject(HttpClient);

  confirmingDelete = signal(false);
  viewing = signal(false);
  viewData = signal<ProjectConfig | null>(null);
  viewError = signal(false);

  // Sections in the order shown; keys inside each come from the snapshot saved at confirmation.
  readonly sections: { key: string; title: string }[] = [
    { key: 'source', title: 'Source database' },
    { key: 'destination', title: 'Destination database' },
    { key: 'llm', title: 'LLM' },
    { key: 'migration', title: 'Migration settings' },
    { key: 'code_insight', title: 'Code repository analysis' },
  ];

  goToCommandCenter() {
    if (this.project.active_session_id) {
      this.router.navigate(['/dashboard'], { queryParams: { session_id: this.project.active_session_id } });
    }
  }

  onViewClick(event: Event) {
    event.stopPropagation();
    this.viewing.set(true);
    this.viewError.set(false);
    this.http.get<{ data: ProjectConfig }>(`${environment.apiUrl}/api/projects/${this.project.id}/config`).subscribe({
      next: (res) => this.viewData.set(res.data),
      error: () => this.viewError.set(true),
    });
  }

  closeView(event?: Event) {
    event?.stopPropagation();
    this.viewing.set(false);
  }

  entries(section: Record<string, unknown> | undefined): { k: string; v: string }[] {
    return Object.entries(section ?? {}).map(([k, v]) => ({
      k: k.replace(/_/g, ' '),
      v: Array.isArray(v) ? v.join(', ') : v === '' || v == null ? '—' : String(v),
    }));
  }

  onDeleteClick(event: Event) {
    event.stopPropagation();
    this.confirmingDelete.set(true);
  }

  onDeleteConfirm(event: Event) {
    event.stopPropagation();
    this.deleteProject.emit(this.project.id);
    this.confirmingDelete.set(false);
  }

  onDeleteCancel(event: Event) {
    event.stopPropagation();
    this.confirmingDelete.set(false);
  }
}
