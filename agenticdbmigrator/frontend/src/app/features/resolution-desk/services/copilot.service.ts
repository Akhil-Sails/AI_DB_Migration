import { Injectable, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../../environments/environment';
import { SocketService } from '../../../core/services/socket.service';
import { ReviewSessionService } from '../../review/review-session.service';
import { SESSION_ID_STORAGE_KEY } from '../../dashboard/dashboard.service';
import { ExceptionResponse } from '../exception.model';

export interface CopilotMessage {
  id?: string;
  role: 'user' | 'assistant';
  content: string;
  streaming?: boolean;
}

@Injectable({
  providedIn: 'root'
})
export class CopilotService {
  private http = inject(HttpClient);
  private socketService = inject(SocketService);
  private reviewSession = inject(ReviewSessionService);

  private messagesSignal = signal<CopilotMessage[]>([]);
  public readonly messages = this.messagesSignal.asReadonly();
  
  private activeExceptionId: string | null = null;
  private streamingMessage = signal<string>('');

  constructor() {
    this.setupSocketListeners();
  }

  private activeSessionId(): string | null {
    const techLeadSession = this.reviewSession.sessionId();
    if (techLeadSession) return techLeadSession;
    if (typeof localStorage !== 'undefined') {
      return localStorage.getItem(SESSION_ID_STORAGE_KEY);
    }
    return null;
  }

  private setupSocketListeners() {
    this.socketService.on<{ exception_id: string; chunk: string }>('copilot:token').subscribe(data => {
      if (data.exception_id === this.activeExceptionId) {
        this.streamingMessage.update(prev => prev + data.chunk);
        this.updateStreamingMessageInList();
      }
    });

    this.socketService.on<{ exception_id: string }>('copilot:done').subscribe(data => {
      if (data.exception_id === this.activeExceptionId) {
        // Finalize the streaming message
        this.messagesSignal.update(msgs => {
          const last = msgs[msgs.length - 1];
          if (last && last.role === 'assistant' && last.streaming) {
            return [...msgs.slice(0, -1), { role: 'assistant', content: this.streamingMessage(), streaming: false }];
          }
          return msgs;
        });
        this.streamingMessage.set('');
      }
    });
  }

  private updateStreamingMessageInList() {
    this.messagesSignal.update(msgs => {
      const last = msgs[msgs.length - 1];
      if (last && last.role === 'assistant' && last.streaming) {
        // Update in place
        return [...msgs.slice(0, -1), { role: 'assistant', content: this.streamingMessage(), streaming: true }];
      } else {
        // Add new streaming message
        return [...msgs, { role: 'assistant', content: this.streamingMessage(), streaming: true }];
      }
    });
  }

  public setExceptionContext(exceptionId: string | null) {
    if (this.activeExceptionId !== exceptionId) {
      this.activeExceptionId = exceptionId;
      this.messagesSignal.set([]); // Clear messages initially
      this.streamingMessage.set('');
      
      const sessionId = this.activeSessionId();
      if (exceptionId && sessionId) {
        // Fetch thread history
        const url = `${environment.apiUrl}/api/copilot/chat/${encodeURIComponent(exceptionId)}`;
        this.http.get<CopilotMessage[]>(url, { params: { session_id: sessionId } }).subscribe({
          next: history => {
            this.messagesSignal.set(history);
          },
          error: err => {
            console.error('Failed to load copilot history', err);
          }
        });
      }
    }
  }

  public createActionItem(description: string, exception: ExceptionResponse) {
    const sessionId = this.activeSessionId();
    if (!sessionId) return;

    const url = `${environment.apiUrl}/api/action_items`;
    const body = {
      session_id: sessionId,
      status: 'open',
      role: 'developer', // Copilot operates on behalf of developer
      description: description,
      stage: 'resolution_desk'
    };

    const token = this.reviewSession.token();
    const params: Record<string, string> = { session_id: sessionId };
    if (token) params['review_token'] = token;

    this.http.post(url, body, { params }).subscribe({
      next: () => console.log('Action item created via Copilot'),
      error: err => console.error('Failed to create action item', err)
    });
  }

  public sendMessage(exceptionId: string, message: string) {
    const sessionId = this.activeSessionId();
    if (!sessionId) return;

    // Optimistically add user message
    this.messagesSignal.update(msgs => [...msgs, { role: 'user', content: message }]);

    const url = `${environment.apiUrl}/api/copilot/chat`;
    const body = {
      session_id: sessionId,
      exception_id: exceptionId,
      message: message
    };

    // The backend handles saving and streaming the response
    this.http.post(url, body).subscribe({
      error: err => {
        console.error('Copilot send message failed', err);
        // Could remove the optimistic message or show error
      }
    });
  }
}
