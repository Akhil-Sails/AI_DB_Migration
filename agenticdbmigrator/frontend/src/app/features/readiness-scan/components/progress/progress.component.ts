import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';

@Component({
  selector: 'app-progress',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="text-center py-16">
      <div class="inline-block animate-spin rounded-full h-12 w-12 border-b-2 border-indigo-600 mb-4"></div>
      <h2 class="text-2xl font-bold text-gray-900 mb-2">Scanning...</h2>
      
      <div aria-live="polite" class="mt-4">
        <p class="text-lg text-indigo-600 font-medium">{{ progressStage | titlecase }}</p>
        <p class="text-sm text-gray-500 mt-1">{{ progressMessage }}</p>
      </div>
    </div>
  `
})
export class ProgressComponent {
  @Input() progressStage: string = '';
  @Input() progressMessage: string = '';
}
