import { Component, ElementRef, ViewChild, computed, inject, input, effect, AfterViewChecked } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { CopilotService } from '../../services/copilot.service';
import { ResolutionDeskService } from '../../services/resolution-desk.service';
import { ExceptionResponse } from '../../exception.model';

@Component({
  selector: 'app-copilot-panel',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="copilot-container">
      <div class="copilot-header">
        <h3>AI Copilot</h3>
        <span class="badge" *ngIf="exception()">{{ exception()?.source }}</span>
      </div>
      
      <div class="copilot-messages" #messagesContainer>
        @if (!exception()) {
          <div class="empty-state">
            <i class="ph ph-robot"></i>
            <p>Select an exception to chat.</p>
          </div>
        } @else if (messages().length === 0) {
          <div class="empty-state">
            <i class="ph ph-robot"></i>
            <p>Ask a question about this exception.</p>
          </div>
        } @else {
          @for (msg of messages(); track $index) {
            <div class="message-wrapper" [class.user]="msg.role === 'user'" [class.assistant]="msg.role === 'assistant'">
              <div class="message-bubble" [attr.aria-label]="msg.role === 'assistant' ? 'Agent-generated content' : null">
                <!-- Simple regex mock to split and render action chips -->
                <ng-container *ngFor="let part of splitMessage(msg.content)">
                  <span *ngIf="part.type === 'text'" class="content">{{ part.text }}</span>
                  <button *ngIf="part.type === 'action'" class="action-chip" (click)="proposeAction(part.text)">
                    <i class="ph ph-lightning"></i> {{ part.text }}
                  </button>
                </ng-container>
                <span class="blinking-cursor" *ngIf="msg.streaming"></span>
              </div>
            </div>
          }
        }
      </div>

      <div class="copilot-composer">
        <textarea
          #messageInput
          [(ngModel)]="currentMessage"
          (keydown)="onKeydown($event)"
          placeholder="Ask about this exception..."
          [disabled]="!exception()"
          rows="2"
        ></textarea>
        <button class="btn-send" (click)="send()" [disabled]="!exception() || !currentMessage.trim()">
          <i class="ph ph-paper-plane-right"></i>
        </button>
      </div>
    </div>
  `,
  styles: [`
    .copilot-container {
      display: flex;
      flex-direction: column;
      height: 100%;
      background: var(--color-surface);
      border-left: 1px solid var(--color-border-subtle);
      width: 380px;
    }
    .copilot-header {
      padding: 1rem;
      border-bottom: 1px solid var(--color-border-subtle);
      display: flex;
      align-items: center;
      justify-content: space-between;
      h3 { margin: 0; font-size: 1rem; color: var(--color-text-primary); }
      .badge { font-size: 0.75rem; padding: 0.25rem 0.5rem; background: var(--color-background); border-radius: 4px; }
    }
    .copilot-messages {
      flex: 1;
      overflow-y: auto;
      padding: 1rem;
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }
    .empty-state {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      height: 100%;
      color: var(--color-text-muted);
      i { font-size: 2.5rem; margin-bottom: 1rem; opacity: 0.5; }
    }
    .message-wrapper {
      display: flex;
      &.user { justify-content: flex-end; }
      &.assistant { justify-content: flex-start; }
    }
    .message-bubble {
      max-width: 85%;
      padding: 0.75rem 1rem;
      border-radius: var(--radius-lg, 12px);
      line-height: 1.4;
      white-space: pre-wrap;
      word-wrap: break-word;
    }
    .user .message-bubble {
      background: var(--color-accent);
      color: white;
      border-bottom-right-radius: 4px;
    }
    .assistant .message-bubble {
      background: var(--color-background);
      color: var(--color-text-primary);
      border: 1px solid var(--color-border-subtle);
      border-bottom-left-radius: 4px;
    }
    .blinking-cursor {
      display: inline-block;
      width: 6px;
      height: 1em;
      background-color: currentColor;
      vertical-align: text-bottom;
      margin-left: 4px;
      animation: blink 1s step-end infinite;
    }
    @keyframes blink { 50% { opacity: 0; } }
    @media (prefers-reduced-motion: reduce) {
      .blinking-cursor { animation: none; opacity: 1; }
    }
    .copilot-composer {
      padding: 1rem;
      border-top: 1px solid var(--color-border-subtle);
      display: flex;
      gap: 0.5rem;
      align-items: flex-end;
      background: var(--color-surface);
      
      textarea {
        flex: 1;
        resize: none;
        padding: 0.75rem;
        border-radius: var(--radius-md, 8px);
        border: 1px solid var(--color-border-subtle);
        background: var(--color-background);
        color: var(--color-text-primary);
        font-family: inherit;
        &:focus { outline: 2px solid var(--color-accent); border-color: transparent; }
        &:disabled { opacity: 0.6; cursor: not-allowed; }
      }
      .btn-send {
        width: 40px;
        height: 40px;
        border-radius: 50%;
        border: none;
        background: var(--color-accent);
        color: white;
        cursor: pointer;
        display: flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
        margin-bottom: 4px;
        &:hover:not(:disabled) { filter: brightness(1.1); }
        &:disabled { opacity: 0.5; cursor: not-allowed; }
      }
    }
    .action-chip {
      display: inline-flex;
      align-items: center;
      gap: 0.5rem;
      margin: 0.25rem 0;
      padding: 0.5rem 0.75rem;
      background: var(--color-surface);
      border: 1px solid var(--color-border-subtle);
      border-radius: var(--radius-full, 9999px);
      color: var(--color-accent);
      font-size: 0.875rem;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.2s ease;
      &:hover {
        background: var(--color-accent);
        color: white;
        border-color: var(--color-accent);
      }
    }
  `]
})
export class CopilotPanelComponent implements AfterViewChecked {
  private copilotService = inject(CopilotService);

  exception = input<ExceptionResponse | null>(null);
  
  messages = this.copilotService.messages;
  currentMessage = '';

  @ViewChild('messagesContainer') private messagesContainer!: ElementRef;

  constructor() {
    effect(() => {
      const ex = this.exception();
      this.copilotService.setExceptionContext(ex?.id || null);
    });
  }

  ngAfterViewChecked() {
    this.scrollToBottom();
  }

  private scrollToBottom(): void {
    try {
      const el = this.messagesContainer.nativeElement;
      el.scrollTop = el.scrollHeight;
    } catch(err) { }
  }

  onKeydown(event: KeyboardEvent) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      this.send();
    }
  }

  send() {
    if (!this.currentMessage.trim() || !this.exception()) return;
    this.copilotService.sendMessage(this.exception()!.id, this.currentMessage.trim());
    this.currentMessage = '';
  }

  splitMessage(content: string): { type: 'text' | 'action', text: string }[] {
    // Matches [Action: Some action text]
    const parts = content.split(/(\[Action:\s*[^\]]+\])/);
    return parts.map((part): { type: 'text' | 'action', text: string } => {
      if (part.startsWith('[Action:') && part.endsWith(']')) {
        return { type: 'action', text: part.replace(/\[Action:\s*([^\]]+)\]/, '$1').trim() };
      }
      return { type: 'text', text: part };
    }).filter(part => part.text);
  }

  private resolutionDeskService = inject(ResolutionDeskService);

  proposeAction(action: string) {
    const ex = this.exception();
    if (!ex) return;

    // Normalize action name for mapping
    const actionLower = action.toLowerCase();
    let actionKey = '';
    
    if (actionLower.includes('action item') || actionLower.includes('queue')) {
      // Use the CopilotService to call POST /api/action_items instead of resolving the exception
      this.copilotService.createActionItem(`Action item generated by Copilot for ${ex.title}: ${action}`, ex);
      return;
    } else if (actionLower.includes('accept') || actionLower.includes('approve')) {
      if (ex.source === 'mapping') actionKey = 'mapping:approve';
      else if (ex.source === 'implied_relationship') actionKey = 'implied:accept';
      else if (ex.source === 'join_validation') actionKey = 'join:accept_fix';
    } else if (actionLower.includes('reject') || actionLower.includes('dismiss')) {
      if (ex.source === 'mapping') actionKey = 'mapping:reject';
      else if (ex.source === 'implied_relationship') actionKey = 'implied:reject';
      else if (ex.source === 'error') actionKey = 'error:dismiss';
    }

    if (actionKey) {
      // Trigger the human approval flow through the main service
      this.resolutionDeskService.resolveException(ex.id, actionKey)?.subscribe({
        next: () => console.log('Action dispatched from Copilot:', actionKey),
        error: (err: any) => console.error('Failed to dispatch Copilot action', err)
      });
    } else {
      console.log('Unmapped Copilot Action:', action);
    }
  }
}
