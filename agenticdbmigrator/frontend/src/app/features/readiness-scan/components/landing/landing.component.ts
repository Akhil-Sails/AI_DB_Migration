import { Component, Output, EventEmitter } from '@angular/core';

@Component({
  selector: 'app-landing',
  standalone: true,
  template: `
    <div class="text-center py-16">
      <h1 class="text-4xl font-extrabold text-gray-900 tracking-tight sm:text-5xl">
        See what a migration would get wrong
      </h1>
      <p class="mt-4 text-xl text-gray-500 max-w-2xl mx-auto">
        Free, read-only, in minutes. Discover hidden relationships, orphaned tables, and suspect joins before you commit to migrating.
      </p>
      <div class="mt-10 flex justify-center">
        <button 
          (click)="startClicked.emit()"
          class="px-8 py-3 border border-transparent text-base font-medium rounded-md shadow-sm text-white bg-indigo-600 hover:bg-indigo-700">
          Run Free Readiness Scan
        </button>
      </div>
    </div>
  `
})
export class LandingComponent {
  @Output() startClicked = new EventEmitter<void>();
}
