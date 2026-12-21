import { inject, Component, OnInit, signal } from '@angular/core';
import { DestinationService } from '../../core/services/destination.service';
import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../environments/environment';

interface DataQualityIssue {
  id: string;
  message: string;
  technical_details: string;
  created_at: string;
  parsedDetails?: any;
}

@Component({
  selector: 'app-data-quality-triage',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './data-quality-triage.component.html',
  styleUrls: ['./data-quality-triage.component.scss']
})
export class DataQualityTriageComponent implements OnInit {
  readonly dest = inject(DestinationService);
  issues = signal<DataQualityIssue[]>([]);
  loading = signal(true);
  error = signal<string | null>(null);
  selectedIssue = signal<DataQualityIssue | null>(null);

  constructor(private http: HttpClient) {}

  ngOnInit() {
    this.loadIssues();
  }

  loadIssues() {
    this.loading.set(true);
    this.error.set(null);
    const sessionId = localStorage.getItem('spt_session_id') || 'dev-session';
    
    this.http.get<{data: DataQualityIssue[]}>(`${environment.apiUrl}/api/exceptions/data-quality`, {
      params: { session_id: sessionId }
    }).subscribe({
      next: (res) => {
        const parsed = res.data.map(issue => {
          try {
            return { ...issue, parsedDetails: JSON.parse(issue.technical_details) };
          } catch {
            return issue;
          }
        });
        this.issues.set(parsed);
        this.loading.set(false);
      },
      error: (err) => {
        console.error('Failed to load data quality issues:', err);
        this.error.set('Failed to load issues. Please try again.');
        this.loading.set(false);
      }
    });
  }

  selectIssue(issue: DataQualityIssue) {
    this.selectedIssue.set(issue);
  }
}
