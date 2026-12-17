import { ChangeDetectionStrategy, Component } from '@angular/core';

@Component({
  selector: 'app-review-expired',
  templateUrl: './review-expired.component.html',
  styleUrl: './review-expired.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
})
export class ReviewExpiredComponent {}
