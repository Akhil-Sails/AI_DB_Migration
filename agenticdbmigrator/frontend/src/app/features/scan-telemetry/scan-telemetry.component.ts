import { Component, inject, OnInit, signal } from '@angular/core';
import { CommonModule, KeyValuePipe } from '@angular/common';
import { ReadinessScanService } from '../readiness-scan/readiness-scan.service';

@Component({
  selector: 'app-scan-telemetry',
  standalone: true,
  imports: [CommonModule, KeyValuePipe],
  template: `
    <div class="px-4 py-6 sm:px-0 max-w-7xl mx-auto">
      <h1 class="text-3xl font-extrabold text-gray-900 mb-6">Scan Flywheel Metrics</h1>
      <p class="text-lg text-gray-500 mb-8">Aggregate Step 9 leading indicators (privacy-safe)</p>

      <div *ngIf="loading()" class="text-center py-10">
        <div class="inline-block animate-spin rounded-full h-8 w-8 border-b-2 border-indigo-600"></div>
      </div>

      <div *ngIf="!loading() && metrics()" class="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
        
        <!-- Total Scans -->
        <div class="bg-white overflow-hidden shadow rounded-lg">
          <div class="px-4 py-5 sm:p-6">
            <dt class="text-sm font-medium text-gray-500 truncate">Total Scans</dt>
            <dd class="mt-1 text-3xl font-semibold text-gray-900">{{ metrics().total_scans }}</dd>
          </div>
        </div>

        <!-- Conversions -->
        <div class="bg-white overflow-hidden shadow rounded-lg">
          <div class="px-4 py-5 sm:p-6">
            <dt class="text-sm font-medium text-gray-500 truncate">Converted Scans</dt>
            <dd class="mt-1 text-3xl font-semibold text-gray-900">
              {{ metrics().converted_scans }} 
              <span class="text-sm text-gray-500 ml-2">({{ metrics().conversion_rate * 100 }}%)</span>
            </dd>
          </div>
        </div>

        <!-- Placeholder for third metric -->
        <div class="bg-white overflow-hidden shadow rounded-lg">
          <div class="px-4 py-5 sm:p-6">
            <dt class="text-sm font-medium text-gray-500 truncate">High Complexity Scans</dt>
            <dd class="mt-1 text-3xl font-semibold text-gray-900">
              {{ metrics().complexity_mix['high'] || 0 }}
            </dd>
          </div>
        </div>

      </div>

      <div *ngIf="!loading() && metrics()" class="mt-8 grid grid-cols-1 gap-5 sm:grid-cols-2">
        <!-- Complexity Mix -->
        <div class="bg-white shadow rounded-lg p-6">
          <h3 class="text-lg leading-6 font-medium text-gray-900 mb-4">Complexity Distribution</h3>
          <ul class="divide-y divide-gray-200">
            <li *ngFor="let item of metrics().complexity_mix | keyvalue" class="py-3 flex justify-between">
              <span class="text-sm font-medium text-gray-500">{{ $any(item.key) | titlecase }}</span>
              <span class="text-sm text-gray-900">{{ item.value }} scans</span>
            </li>
          </ul>
        </div>

        <!-- Risk Mix -->
        <div class="bg-white shadow rounded-lg p-6">
          <h3 class="text-lg leading-6 font-medium text-gray-900 mb-4">Risk Distribution</h3>
          <ul class="divide-y divide-gray-200">
            <li *ngFor="let item of metrics().risk_mix | keyvalue" class="py-3 flex justify-between">
              <span class="text-sm font-medium text-gray-500">{{ $any(item.key) | titlecase }}</span>
              <span class="text-sm text-gray-900">{{ item.value }} scans</span>
            </li>
          </ul>
        </div>

        <!-- Anti-Pattern Signatures -->
        <div class="bg-white shadow rounded-lg p-6 sm:col-span-2">
          <h3 class="text-lg leading-6 font-medium text-gray-900 mb-4">Anti-Pattern Signatures (Corpus Accumulation)</h3>
          <p class="text-sm text-gray-500 mb-4">Aggregate structural deviations discovered across all analyzed schemas. No identifiers, values, or SQL stored.</p>
          <ul class="divide-y divide-gray-200">
            <li *ngFor="let item of metrics().anti_pattern_signatures | keyvalue" class="py-3 flex justify-between">
              <span class="text-sm font-medium text-gray-700">{{ $any(item.key) }}</span>
              <span class="text-sm font-bold text-indigo-600">{{ item.value }} occurrences</span>
            </li>
            <li *ngIf="!metrics().anti_pattern_signatures || (metrics().anti_pattern_signatures | keyvalue)?.length === 0" class="py-3 text-sm text-gray-500 italic">
              No anti-patterns accumulated yet.
            </li>
          </ul>
        </div>
      </div>
    </div>
  `
})
export class ScanTelemetryComponent implements OnInit {
  private scanService = inject(ReadinessScanService);
  
  metrics = signal<any>(null);
  loading = signal<boolean>(true);

  ngOnInit() {
    this.scanService.getAggregateMetrics().subscribe({
      next: (res) => {
        this.metrics.set(res.data);
        this.loading.set(false);
      },
      error: (err) => {
        console.error('Failed to load telemetry', err);
        this.loading.set(false);
      }
    });
  }
}
