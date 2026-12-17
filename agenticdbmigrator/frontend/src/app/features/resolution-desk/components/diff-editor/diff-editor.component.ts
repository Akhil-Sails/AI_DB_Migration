import { Component, computed, input, output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ExceptionResponse } from '../../exception.model';
import { ActionHeaderComponent } from './action-header.component';
import { CodeDiffComponent } from './code-diff.component';
import { MappingDiffComponent } from '../../../../shared/components/mapping-diff/mapping-diff.component';

@Component({
  selector: 'app-diff-editor',
  standalone: true,
  imports: [CommonModule, ActionHeaderComponent, CodeDiffComponent, MappingDiffComponent],
  template: `
    <div class="editor-container">
      <app-action-header
        [exception]="exception()"
        (action)="action.emit($event)"
      ></app-action-header>

      <div class="editor-content">
        @if (exception().editor_kind === 'code_diff') {
          <app-code-diff [exception]="exception()"></app-code-diff>
        } @else if (exception().editor_kind === 'mapping_diff') {
          <div class="mapping-container">
            <h3>Mapping Reasoning</h3>
            <p>{{ parsedMappingDetail().reasoning }}</p>
            <app-mapping-diff
              [previousProperties]="parsedMappingDetail().previous_properties ?? null"
              [currentProperties]="parsedMappingDetail().properties"
            ></app-mapping-diff>
          </div>
        } @else {
          <div class="text-detail">
            <h3>{{ exception().title }}</h3>
            <pre>{{ exception().detail }}</pre>
          </div>
        }
      </div>
    </div>
  `,
  styles: [`
    :host {
    display: flex;
    flex-direction: column;
    flex: 1;
    min-height: 0;
    overflow: hidden;
    }
    .editor-container {
      display: flex;
      flex-direction: column;
      height: 100%;
    }
    .editor-content {
      flex: 1;
      padding: 1.5rem;
      overflow-y: auto;
    }
    .mapping-container {
      background: var(--color-surface);
      padding: 1.5rem;
      border-radius: 8px;
      border: 1px solid var(--color-border-subtle);

      h3 {
        margin-top: 0;
        font-weight: 600;
        font-size: 1.125rem;
      }
      p {
        margin-bottom: 1.5rem;
      }
    }
    .text-detail {
      background: var(--color-surface);
      padding: 1.5rem;
      border-radius: 8px;
      border: 1px solid var(--color-border-subtle);
      
      h3 {
        margin-top: 0;
        font-weight: 600;
      }
      pre {
        background: var(--color-background);
        padding: 1rem;
        border-radius: 4px;
        overflow-x: auto;
        white-space: pre-wrap;
      }
    }
  `]
})
export class DiffEditorComponent {
  exception = input.required<ExceptionResponse>();
  action = output<{ actionKey: string, payload?: any }>();

  parsedMappingDetail = computed(() => {
    try {
      return JSON.parse(this.exception().detail);
    } catch {
      return { reasoning: this.exception().detail, properties: {} };
    }
  });
}
