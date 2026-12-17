import { Component, Input, Output, EventEmitter, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router } from '@angular/router';
import { ProjectCard } from '../portfolio.component';

@Component({
  selector: 'app-portfolio-card',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './portfolio-card.component.html',
  styleUrls: ['./portfolio-card.component.scss']
})
export class PortfolioCardComponent {
  @Input({ required: true }) project!: ProjectCard;
  @Output() deleteProject = new EventEmitter<string>();

  private router = inject(Router);

  confirmingDelete = signal(false);

  goToCommandCenter() {
    if (this.project.active_session_id) {
      this.router.navigate(['/dashboard'], { queryParams: { session_id: this.project.active_session_id } });
    }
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
