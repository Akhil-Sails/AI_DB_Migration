import { Injectable } from '@angular/core';
import { environment } from '../../../environments/environment';

@Injectable({ providedIn: 'root' })
export class LoggerService {
  log(message: string, ...args: unknown[]): void {
    if (!environment.production) console.log(`[LOG] ${message}`, ...args);
  }

  warn(message: string, ...args: unknown[]): void {
    if (!environment.production) console.warn(`[WARN] ${message}`, ...args);
  }

  error(message: string, ...args: unknown[]): void {
    // Always log errors — but never expose raw stack traces to users
    console.error(`[ERROR] ${message}`, ...args);
  }
}
