import { Component, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, Router } from '@angular/router';
import { LandingComponent } from './components/landing/landing.component';
import { ConnectComponent } from './components/connect/connect.component';
import { ProgressComponent } from './components/progress/progress.component';
import { ReportComponent } from './components/report/report.component';
import { ReadinessScanService, ScanConnectionConfig, ReadinessReport } from './readiness-scan.service';
import { DashboardService } from '../dashboard/dashboard.service';
import { SocketService } from '../../core/services/socket.service';
import { io, Socket } from 'socket.io-client';
import { environment } from '../../../environments/environment';

type ScanStage = 'landing' | 'connect' | 'progress' | 'report';

@Component({
  selector: 'app-readiness-scan',
  standalone: true,
  imports: [CommonModule, LandingComponent, ConnectComponent, ProgressComponent, ReportComponent],
  template: `
    <div class="min-h-screen bg-gray-50 flex flex-col items-center py-12 px-4 sm:px-6 lg:px-8">
      <div class="w-full max-w-4xl">
        <app-landing 
          *ngIf="stage() === 'landing'" 
          (startClicked)="stage.set('connect')">
        </app-landing>

        <app-connect 
          *ngIf="stage() === 'connect'" 
          (connectSubmitted)="onConnect($event)"
          (backClicked)="stage.set('landing')">
        </app-connect>

        <app-progress 
          *ngIf="stage() === 'progress'"
          [progressStage]="progressStage()"
          [progressMessage]="progressMessage()">
        </app-progress>

        <app-report 
          *ngIf="stage() === 'report' && report()" 
          [report]="report()!"
          [isSharedView]="isSharedView()"
          (exportPdf)="onExportPdf()"
          (shareLink)="onShareLink()"
          (startMigration)="onStartMigration()">
        </app-report>
      </div>
    </div>
  `
})
export class ReadinessScanComponent {
  private scanService = inject(ReadinessScanService);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private dashboardSvc = inject(DashboardService);
  private socketSvc = inject(SocketService);

  stage = signal<ScanStage>('landing');
  report = signal<ReadinessReport | null>(null);
  // The connection the prospect entered — kept in memory (incl. password) so the
  // "Start guided migration" handoff can seed it server-side. Never persisted. (13.1)
  private lastConfig = signal<ScanConnectionConfig | null>(null);
  
  progressStage = signal<string>('');
  progressMessage = signal<string>('');
  
  isSharedView = signal<boolean>(false);
  
  private socket: Socket | null = null;

  constructor() {
    this.route.paramMap.subscribe(params => {
      const token = params.get('token');
      if (token) {
        this.isSharedView.set(true);
        this.loadSharedReport(token);
      }
    });
  }

  private loadSharedReport(token: string) {
    this.stage.set('progress');
    this.progressMessage.set('Loading shared report...');
    this.scanService.getSharedReport(token).subscribe({
      next: (res) => {
        this.report.set(res.data);
        this.stage.set('report');
      },
      error: (err) => {
        console.error('Failed to load shared report', err);
        alert('This shared report link is invalid or has expired.');
        this.router.navigate(['/scan']);
      }
    });
  }

  onConnect(config: ScanConnectionConfig) {
    this.lastConfig.set(config);
    this.stage.set('progress');
    this.progressStage.set('connecting');
    this.progressMessage.set('Connecting to SQL Server...');

    // The scan now runs asynchronously: POST returns a scan_id, the scan streams progress
    // to the per-scan room, and the report arrives via 'scan:complete' (or the GET poll
    // fallback below). (Epic 13.3)
    let scanId: string | null = null;
    let done = false;

    this.socket = io(environment.apiUrl.replace('/api', ''), { transports: ['websocket'] });

    const joinIfReady = () => {
      // The join handler expects the room as a plain string (not an object).
      if (scanId && this.socket?.connected) this.socket.emit('join', `scan:${scanId}`);
    };
    this.socket.on('connect', joinIfReady);

    this.socket.on('scan:progress', (data: { stage: string; message?: string }) => {
      this.progressStage.set(data.stage);
      if (data.message) this.progressMessage.set(data.message);
    });

    const showReport = (report: ReadinessReport) => {
      if (done) return;
      done = true;
      this.report.set(report);
      this.stage.set('report');
      this.socket?.disconnect();
    };

    this.socket.on('scan:complete', (data: ReadinessReport) => showReport(data));

    this.socket.on('scan:error', (data: { message: string }) => {
      if (done) return;
      done = true;
      this.socket?.disconnect();
      this.stage.set('connect');
      alert(`Scan failed: ${data.message}`);
    });

    this.scanService.runScan(config).subscribe({
      next: (res) => {
        scanId = res.data.scan_id;
        joinIfReady();
        this.pollScanResult(scanId, () => done, showReport);
      },
      error: (err) => {
        console.error(err);
        this.socket?.disconnect();
        this.stage.set('connect');
        alert('Failed to start readiness scan. Check console for details.');
      },
    });
  }

  /** Poll the persisted scan result until complete — reliable even if the socket event
   * is missed (e.g. a fast scan that finishes before the room join lands). */
  private pollScanResult(
    scanId: string,
    isDone: () => boolean,
    onComplete: (r: ReadinessReport) => void,
  ) {
    const tick = () => {
      if (isDone()) return;
      this.scanService.getScan(scanId).subscribe({
        next: (res) => {
          if (isDone()) return;
          if (res.data?.status === 'complete') onComplete(res.data);
          else setTimeout(tick, 2000);
        },
        error: () => {
          if (!isDone()) setTimeout(tick, 3000);
        },
      });
    };
    setTimeout(tick, 2000);
  }

  onExportPdf() {
    const currentReport = this.report();
    if (!currentReport) return;
    
    this.scanService.exportPdf(currentReport).subscribe((blob) => {
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'readiness-report.pdf';
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    });
  }

  onShareLink() {
    const currentReport = this.report();
    if (!currentReport) return;

    this.scanService.shareReport(currentReport).subscribe((res) => {
      const shareUrl = `${window.location.origin}/scan/shared/${res.data.token}`;
      navigator.clipboard.writeText(shareUrl).then(() => {
        alert(`Share link copied to clipboard!\n${shareUrl}`);
      });
    });
  }

  onStartMigration() {
    const cfg = this.lastConfig();
    const currentReport = this.report();
    // A shared-view visitor has no connection in memory — they can't convert; send them
    // to the app entry to connect their own database.
    if (!cfg) {
      this.router.navigate(['/']);
      return;
    }

    this.progressStage.set('starting');
    this.progressMessage.set('Starting your guided migration...');
    this.stage.set('progress');

    this.scanService
      .convertToMigration(cfg, currentReport?.scan_id, currentReport?.telemetry_id)
      .subscribe({
        next: ({ data }) => {
          const sessionId = data.session_id;
          // Standard session handoff — mirrors settings.component.ts.
          this.dashboardSvc.resetSession();
          this.socketSvc.joinRoom(`session:${sessionId}`);
          this.dashboardSvc.sessionId.set(sessionId);
          this.router.navigate(['/dashboard']);
        },
        error: (err) => {
          console.error('Failed to start guided migration', err);
          this.stage.set('report');
          alert('Could not start the guided migration. Please try again.');
        },
      });
  }
}
