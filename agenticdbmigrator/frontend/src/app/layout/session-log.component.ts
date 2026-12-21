import { Component, ElementRef, inject, input, signal, viewChild } from '@angular/core';
import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../environments/environment';

interface LogEntry { ts: string; source: string; level: string; message: string; }

/** "Logs" button for one migration: its full, time-ordered record, readable and downloadable. */
@Component({
  selector: 'app-session-log',
  standalone: true,
  imports: [DatePipe],
  // Used inside clickable cards: keep clicks (including inside the dialog) from reaching them.
  host: { '(click)': '$event.stopPropagation()' },
  template: `
    @if (sessionId()) {
      <button class="btn-log" (click)="show()"><i class="ph ph-list-bullets"></i> Logs</button>
    }
    <!-- A native dialog renders in the top layer, so the header's blur effect can't shrink it. -->
    <dialog #dlg class="log-panel" aria-label="Migration logs" (click)="$event.target === dlg && dlg.close()" (close)="open.set(false)">
      <header>
        <h2>Migration logs <small>{{ entries().length }} entries</small></h2>
        <span>
          <button (click)="download()" [disabled]="!entries().length">Download</button>
          <button (click)="dlg.close()" aria-label="Close logs">✕</button>
        </span>
      </header>
      @if (error()) { <p class="log-msg">Could not load the logs.</p> }
      @else if (!entries().length) { <p class="log-msg">No log entries yet.</p> }
      <ol>
        @for (e of entries(); track $index) {
          <li [class]="'lv-' + e.level">
            <time>{{ e.ts | date: 'dd MMM HH:mm:ss' }}</time>
            <span class="src">{{ e.source }}</span>
            <span class="msg">{{ e.message }}</span>
          </li>
        }
      </ol>
    </dialog>
  `,
  styles: [`
    .btn-log { background: transparent; border: 1px solid var(--color-border, #d0d5dd); border-radius: 8px; padding: 8px 14px; cursor: pointer; font: inherit; }
    .log-panel { margin: 0 0 0 auto; padding: 0; border: 0; width: min(640px, 100%); height: 100vh; max-height: 100vh; background: #fff; box-shadow: -4px 0 24px rgba(0,0,0,.15); }
    .log-panel[open] { display: flex; flex-direction: column; }
    .log-panel::backdrop { background: rgba(0,0,0,.3); }
    header { display: flex; justify-content: space-between; align-items: center; padding: 16px 20px; border-bottom: 1px solid #e5e7eb; }
    h2 { margin: 0; font-size: 16px; } h2 small { color: #6b7280; font-weight: 400; margin-left: 8px; }
    header button { margin-left: 8px; padding: 6px 12px; border: 1px solid #d0d5dd; border-radius: 6px; background: #fff; cursor: pointer; }
    ol { list-style: none; margin: 0; padding: 0; overflow-y: auto; flex: 1; font-size: 13px; }
    li { display: grid; grid-template-columns: 110px 82px 1fr; gap: 10px; padding: 7px 20px; border-bottom: 1px solid #f3f4f6; }
    time, .src { color: #6b7280; } .lv-error .msg { color: #b42318; } .lv-warn .msg { color: #b54708; }
    .log-msg { padding: 20px; color: #6b7280; }
  `],
})
export class SessionLogComponent {
  readonly sessionId = input<string | null>(null);
  private http = inject(HttpClient);
  private dlg = viewChild.required<ElementRef<HTMLDialogElement>>('dlg');
  readonly open = signal(false);
  readonly entries = signal<LogEntry[]>([]);
  readonly error = signal(false);

  show(): void {
    this.open.set(true);
    this.dlg().nativeElement.showModal();
    this.error.set(false);
    this.http.get<{ data: LogEntry[] }>(`${environment.apiUrl}/api/session-log`, { params: { session_id: this.sessionId()! } })
      .subscribe({ next: (r) => this.entries.set(r.data), error: () => this.error.set(true) });
  }

  download(): void {
    const text = this.entries().map((e) => `${e.ts}\t${e.level.toUpperCase()}\t${e.source}\t${e.message}`).join('\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
    a.download = `migration-log-${this.sessionId()}.txt`;
    a.click();
    URL.revokeObjectURL(a.href);
  }
}
