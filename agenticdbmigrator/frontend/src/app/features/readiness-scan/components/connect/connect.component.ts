import { Component, Output, EventEmitter } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ScanConnectionConfig } from '../../readiness-scan.service';

@Component({
  selector: 'app-connect',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="bg-white shadow sm:rounded-lg max-w-2xl mx-auto p-6">
      <div class="px-4 py-5 sm:p-6">
        <h3 class="text-lg leading-6 font-medium text-gray-900">Connect to SQL Server</h3>
        <div class="mt-2 max-w-xl text-sm text-gray-500">
          <p>We only need read access. The scan must succeed with a DB login that has only VIEW DEFINITION and SELECT permissions. It will never attempt a write.</p>
        </div>
        
        <form class="mt-5 space-y-4" (ngSubmit)="onSubmit()">
          <div class="grid grid-cols-6 gap-4">
            <div class="col-span-6 sm:col-span-4">
              <label for="host" class="block text-sm font-medium text-gray-700">Host</label>
              <input type="text" id="host" name="host" [(ngModel)]="config.host" required
                class="mt-1 block w-full shadow-sm sm:text-sm focus:ring-indigo-500 focus:border-indigo-500 border-gray-300 rounded-md">
            </div>

            <div class="col-span-6 sm:col-span-2">
              <label for="port" class="block text-sm font-medium text-gray-700">Port</label>
              <input type="number" id="port" name="port" [(ngModel)]="config.port" required
                class="mt-1 block w-full shadow-sm sm:text-sm focus:ring-indigo-500 focus:border-indigo-500 border-gray-300 rounded-md">
            </div>

            <div class="col-span-6">
              <label for="database" class="block text-sm font-medium text-gray-700">Database</label>
              <input type="text" id="database" name="database" [(ngModel)]="config.database" required
                class="mt-1 block w-full shadow-sm sm:text-sm focus:ring-indigo-500 focus:border-indigo-500 border-gray-300 rounded-md">
            </div>

            <div class="col-span-6 sm:col-span-3">
              <label for="username" class="block text-sm font-medium text-gray-700">Username</label>
              <input type="text" id="username" name="username" [(ngModel)]="config.username"
                class="mt-1 block w-full shadow-sm sm:text-sm focus:ring-indigo-500 focus:border-indigo-500 border-gray-300 rounded-md">
            </div>

            <div class="col-span-6 sm:col-span-3">
              <label for="password" class="block text-sm font-medium text-gray-700">Password</label>
              <input type="password" id="password" name="password" [(ngModel)]="config.password"
                class="mt-1 block w-full shadow-sm sm:text-sm focus:ring-indigo-500 focus:border-indigo-500 border-gray-300 rounded-md">
            </div>
          </div>

          <div class="mt-6 flex justify-between">
            <button type="button" (click)="backClicked.emit()"
              class="bg-white py-2 px-4 border border-gray-300 rounded-md shadow-sm text-sm font-medium text-gray-700 hover:bg-gray-50">
              Back
            </button>
            <button type="submit" [disabled]="!config.host || !config.database"
              class="inline-flex justify-center py-2 px-4 border border-transparent shadow-sm text-sm font-medium rounded-md text-white bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50">
              Start Scan
            </button>
          </div>
        </form>
      </div>
    </div>
  `
})
export class ConnectComponent {
  @Output() connectSubmitted = new EventEmitter<ScanConnectionConfig>();
  @Output() backClicked = new EventEmitter<void>();

  config: ScanConnectionConfig = {
    host: '',
    port: 1433,
    database: '',
    username: '',
    password: ''
  };

  onSubmit() {
    if (this.config.host && this.config.database) {
      this.connectSubmitted.emit(this.config);
    }
  }
}
