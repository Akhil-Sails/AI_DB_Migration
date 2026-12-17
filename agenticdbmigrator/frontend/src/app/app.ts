import { Component, inject } from '@angular/core';
import { SocketService } from './core/services/socket.service';
import { AppShellComponent } from './layout/app-shell.component';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [AppShellComponent],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  private socket = inject(SocketService);

  constructor() {
    this.socket.connect();
  }
}
