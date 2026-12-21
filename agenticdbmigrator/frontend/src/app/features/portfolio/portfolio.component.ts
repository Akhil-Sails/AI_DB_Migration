import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { environment } from '../../../environments/environment';
import { PortfolioCardComponent } from './portfolio-card/portfolio-card.component';
import { FormsModule } from '@angular/forms';

export interface ProjectCard {
  id: string;
  name: string;
  source_engine: string;
  target_engine: string;
  status: string;
  progress: number;
  pending_items: number;
  last_deployed_at: string | null;
  active_run_id: string | null;
  active_session_id: string | null;
}

@Component({
  selector: 'app-portfolio',
  standalone: true,
  imports: [CommonModule, PortfolioCardComponent, FormsModule],
  templateUrl: './portfolio.component.html',
  styleUrls: ['./portfolio.component.scss']
})
export class PortfolioComponent implements OnInit {
  projects = signal<ProjectCard[]>([]);
  filteredProjects = signal<ProjectCard[]>([]);
  loading = signal(true);
  searchTerm = '';

  private http = inject(HttpClient);
  private router = inject(Router);

  ngOnInit() {
    this.http.get<{data: ProjectCard[]}>(`${environment.apiUrl}/api/projects`).subscribe({
      next: (res: any) => {
        const data = Array.isArray(res) ? res : (res.data || []);
        this.projects.set(data);
        this.filteredProjects.set(data);
        this.loading.set(false);
      },
      error: () => this.loading.set(false)
    });
  }

  onSearch() {
    if (!this.searchTerm) {
      this.filteredProjects.set(this.projects());
      return;
    }
    const lower = this.searchTerm.toLowerCase();
    this.filteredProjects.set(this.projects().filter(p =>
      p.name.toLowerCase().includes(lower) ||
      p.source_engine.toLowerCase().includes(lower) ||
      p.target_engine.toLowerCase().includes(lower)
    ));
  }

  /** Opens Settings to name and configure the migration; the project is created only when the user confirms there. */
  createNewMigration() {
    this.router.navigate(['/settings']);
  }

  newReadinessScan() {
    this.router.navigate(['/scan']);
  }

  onDeleteProject(projectId: string) {
    this.http.delete(`${environment.apiUrl}/api/projects/${projectId}`).subscribe({
      next: () => {
        this.projects.update(list => list.filter(p => p.id !== projectId));
        this.filteredProjects.update(list => list.filter(p => p.id !== projectId));
      },
    });
  }
}
