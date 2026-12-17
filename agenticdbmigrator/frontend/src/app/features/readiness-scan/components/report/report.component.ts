import { Component, Input, Output, EventEmitter } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ReadinessReport } from '../../readiness-scan.service';

@Component({
  selector: 'app-report',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="bg-white shadow overflow-hidden sm:rounded-lg mb-8">
      <!-- Header -->
      <div class="px-4 py-5 sm:px-6 border-b border-gray-200"
           [ngClass]="{
             'bg-red-50': report.score.risk === 'red',
             'bg-amber-50': report.score.risk === 'amber',
             'bg-green-50': report.score.risk === 'green'
           }">
        <div class="flex justify-between items-center">
          <h3 class="text-xl leading-6 font-bold text-gray-900">Migration Readiness Report</h3>
          <span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium"
                [ngClass]="{
                  'bg-red-100 text-red-800': report.score.risk === 'red',
                  'bg-amber-100 text-amber-800': report.score.risk === 'amber',
                  'bg-green-100 text-green-800': report.score.risk === 'green'
                }">
            Risk: {{ report.score.risk | uppercase }}
          </span>
        </div>
        <p class="mt-4 text-sm text-gray-800 font-medium">
          Complexity: {{ report.score.complexity | uppercase }}
          <span class="mx-2 text-gray-400">·</span>
          Tables: {{ report.score.signals.tables_count }}
          <span class="mx-2 text-gray-400">·</span>
          Real FKs: {{ report.score.signals.fk_count }}
          <span class="mx-2 text-gray-400">·</span>
          Hidden relationships: {{ report.score.signals.implied_relationships_count }}
        </p>
      </div>

      <!-- Headline -->
      <div class="px-4 py-5 sm:p-6 bg-gray-50 border-b border-gray-200">
        <h4 class="text-lg font-medium text-gray-900 mb-2">Headline</h4>
        <p class="text-gray-700">{{ report.score.headline }}</p>
      </div>

      <!-- Executive Summary -->
      <div *ngIf="report.score.executive_narrative" class="px-4 py-5 sm:p-6 bg-white border-b border-gray-200">
        <h4 class="text-lg font-bold text-gray-900 mb-2">Executive Summary</h4>
        <p class="text-gray-800 text-base leading-relaxed">{{ report.score.executive_narrative }}</p>
      </div>

      <!-- Findings -->
      <div class="px-4 py-5 sm:p-6 space-y-8">
        
        <!-- Suspect Joins -->
        <div *ngIf="report.suspect_joins.length > 0">
          <h4 class="text-lg font-medium text-gray-900 mb-4 flex items-center">
            <span class="text-amber-500 mr-2">⚠</span> 
            Suspect joins ({{ report.suspect_joins.length }})
          </h4>
          <ul class="space-y-4">
            <li *ngFor="let j of report.suspect_joins" class="bg-white border border-gray-200 rounded-md p-4">
              <div class="flex items-start">
                <span class="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium mr-3"
                      [ngClass]="{
                        'bg-red-100 text-red-800': j.severity === 'critical',
                        'bg-amber-100 text-amber-800': j.severity === 'warning',
                        'bg-blue-100 text-blue-800': j.severity === 'info'
                      }">
                  {{ j.severity | uppercase }}
                </span>
                <div>
                  <p class="text-sm font-medium text-gray-900">{{ j.detail }}</p>
                  <p *ngIf="j.suggestion" class="text-sm text-gray-500 mt-1">Suggestion: {{ j.suggestion }}</p>
                </div>
              </div>
            </li>
          </ul>
        </div>

        <!-- Orphaned Tables -->
        <div *ngIf="report.orphaned_tables.length > 0">
          <h4 class="text-lg font-medium text-gray-900 mb-4 flex items-center">
            <span class="text-gray-400 mr-2">◌</span> 
            Orphaned tables ({{ report.orphaned_tables.length }})
          </h4>
          <ul class="list-disc pl-5 space-y-1">
            <li *ngFor="let o of report.orphaned_tables" class="text-sm text-gray-700">
              <span class="font-medium">{{ o.aggregate_root }}</span> 
              <span class="text-gray-500 ml-2">({{ o.isolation_reason }})</span>
            </li>
          </ul>
        </div>

        <!-- Hidden Relationships -->
        <div *ngIf="report.hidden_relationships.length > 0">
          <h4 class="text-lg font-medium text-gray-900 mb-4 flex items-center">
            <span class="text-gray-400 mr-2">⛓</span> 
            Hidden (FK-less) relationships ({{ report.hidden_relationships.length }})
          </h4>
          <ul class="list-disc pl-5 space-y-1">
            <li *ngFor="let h of report.hidden_relationships" class="text-sm text-gray-700">
              {{ h.from }} <span class="text-gray-400 mx-1">→</span> {{ h.to }}
            </li>
          </ul>
        </div>

        <!-- Remediation Plan -->
        <div *ngIf="report.score.remediation_plan && report.score.remediation_plan.length > 0">
          <h4 class="text-lg font-medium text-gray-900 mb-4 mt-8 flex items-center border-t pt-8">
            <span class="text-indigo-500 mr-2">📋</span> 
            Prioritized Remediation Plan
          </h4>
          <ul class="space-y-4">
            <li *ngFor="let item of report.score.remediation_plan" class="bg-indigo-50 border border-indigo-100 rounded-md p-4">
              <div class="flex items-start">
                <span class="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-indigo-100 text-indigo-800 mr-3 mt-0.5">
                  Priority {{ item.priority }}
                </span>
                <div>
                  <h5 class="text-sm font-bold text-gray-900">{{ item.title }}</h5>
                  <p class="text-sm text-red-600 font-medium mt-1">Impact: {{ item.impact }}</p>
                  <p class="text-sm text-gray-700 mt-2">{{ item.rationale }}</p>
                </div>
              </div>
            </li>
          </ul>
        </div>

      </div>

      <!-- Actions CTA -->
      <div class="px-4 py-4 sm:px-6 bg-gray-50 border-t border-gray-200 flex flex-col sm:flex-row justify-between items-center gap-4">
        <div class="text-sm text-gray-500 max-w-lg">
          <strong>What this means:</strong> These are the modeling decisions and correctness risks a standard row-copy tool cannot see.
        </div>
        
        <div class="flex items-center space-x-3 w-full sm:w-auto">
          <button (click)="exportPdf.emit()" class="inline-flex items-center px-4 py-2 border border-gray-300 shadow-sm text-sm font-medium rounded-md text-gray-700 bg-white hover:bg-gray-50">
            Export PDF
          </button>
          
          <button *ngIf="!isSharedView" (click)="shareLink.emit()" class="inline-flex items-center px-4 py-2 border border-gray-300 shadow-sm text-sm font-medium rounded-md text-gray-700 bg-white hover:bg-gray-50">
            Share Link
          </button>
          
          <button *ngIf="!isSharedView" (click)="startMigration.emit()" class="inline-flex items-center px-4 py-2 border border-transparent shadow-sm text-sm font-medium rounded-md text-white bg-indigo-600 hover:bg-indigo-700">
            Start guided migration →
          </button>
        </div>
      </div>
    </div>
  `
})
export class ReportComponent {
  @Input() report!: ReadinessReport;
  @Input() isSharedView: boolean = false;
  
  @Output() exportPdf = new EventEmitter<void>();
  @Output() shareLink = new EventEmitter<void>();
  @Output() startMigration = new EventEmitter<void>();
}
