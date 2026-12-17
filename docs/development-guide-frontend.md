# Development Guide — Frontend

## Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Node.js | 22+ | LTS recommended |
| npm | 11.13.0 | Specified in `package.json` as `packageManager` |
| Angular CLI | 22.x | Installed as dev dependency (`@angular/cli`) |

## Initial Setup

```bash
cd agenticdbmigrator/frontend

# Install dependencies
npm install
```

## Running the Development Server

```bash
npm start
# or
npx ng serve
```

The frontend is available at `http://localhost:4200`. Hot module replacement is enabled — changes to `.ts`, `.html`, and `.scss` files rebuild automatically.

## Backend Requirement

The frontend requires the backend API to be running at `http://localhost:8000`. Start the backend first (see [Development Guide — Backend](./development-guide-backend.md)).

## Build for Production

```bash
npm run build
```

Output goes to `dist/` and is served by Nginx in the Docker production image.

## Running Tests

```bash
npm test
# or
npx ng test
```

Tests use **Vitest** (not Karma). Accessibility tests use **vitest-axe**.

Test files are co-located with components: `*.spec.ts`.

## Environment Configuration

| File | Purpose |
|---|---|
| `src/environments/environment.ts` | Development: `apiUrl = 'http://localhost:8000'` |
| `src/environments/environment.prod.ts` | Production: same values (override at Docker build if needed) |

The `apiUrl` is used by all services for HTTP requests. The `socketUrl` (same as `apiUrl`) is used by `SocketService` for Socket.IO connections.

## Project Structure

See [Source Tree Analysis](./source-tree-analysis.md#frontend-agenticdbmigratorffrontend) for the full directory layout.

## Angular Conventions

This project uses **Angular 22 standalone component patterns**:

### Components

All components are standalone (`standalone: true` in `@Component`). There are no NgModules.

```typescript
@Component({
  selector: 'app-my-feature',
  standalone: true,
  imports: [CommonModule, RouterLink, /* other standalone components */],
  templateUrl: './my-feature.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MyFeatureComponent { ... }
```

### Signals (State Management)

The project uses Angular signals API — not RxJS subjects or BehaviorSubjects for local state:

```typescript
// In a service
readonly count = signal(0);
readonly doubled = computed(() => this.count() * 2);

// In a component
constructor() {
  effect(() => {
    console.log('count changed:', this.count());
  });
}
```

### Inputs / Outputs

Use the newer signal-based forms:
```typescript
// Input
readonly items = input<Item[]>([]);

// Output
readonly itemSelected = output<Item>();
```

### Dependency Injection

Use `inject()` instead of constructor injection:
```typescript
export class MyComponent {
  private service = inject(MyService);
}
```

### HTTP Calls

Use `HttpClient` via `inject()`:
```typescript
private http = inject(HttpClient);

getData() {
  return this.http.get<MyType>(`${environment.apiUrl}/api/my-endpoint`);
}
```

## Adding a New Feature

1. Create a directory in `src/app/features/my-feature/`
2. Create `my-feature.component.ts` as a standalone component
3. Add a lazy-loaded route in `app.routes.ts`:
   ```typescript
   {
     path: 'my-feature',
     loadComponent: () =>
       import('./features/my-feature/my-feature.component').then(m => m.MyFeatureComponent),
   }
   ```
4. Add navigation link in `layout/app-shell.component.ts`
5. Create a service if the feature needs backend data: `my-feature.service.ts`

## Adding a New Socket.IO Event Listener

In your service, inject `SocketService` and subscribe to events:

```typescript
private socket = inject(SocketService);

constructor() {
  this.socket
    .on<MyEventPayload>('my:event_name')
    .pipe(takeUntilDestroyed())
    .subscribe((payload) => {
      // Update a signal
      this.mySignal.set(payload.data);
    });
}
```

## Styling Conventions

- **Global CSS variables**: Defined in `src/styles.scss` as CSS custom properties (`--color-text-primary`, `--glass-bg`, etc.)
- **Component styles**: SCSS files using BEM naming with `&` nesting for modifiers
- **Tailwind**: Available but primarily used for utility classes in templates
- **D3 styles**: Use `::ng-deep` in the component's SCSS for elements D3 appends to the DOM (these are outside Angular's view encapsulation)

Example BEM pattern:
```scss
.my-feature {
  &__header { ... }
  &__body { ... }
  &__item {
    &--active { ... }
    &--disabled { ... }
  }
}
```

## Type Checking

```bash
# Check TypeScript types without building
npx ng build --configuration development --no-progress 2>&1 | head -50

# Or just run tsc
npx tsc --noEmit
```

## Common Development Tasks

### Clear session state
The app stores `session_id` in `localStorage`. To reset:
```javascript
// In browser console
localStorage.removeItem('agenticdbmigrator_session_id')
```

### Inspect Socket.IO events
Open browser DevTools → Network → WS → select the Socket.IO connection → look at Frames tab for real-time events.

### Check Angular component tree
Install Angular DevTools browser extension for signal inspection and component tree visualization.

### Check bundle size
```bash
npm run build -- --stats-json
npx webpack-bundle-analyzer dist/stats.json
```

## Code Style

- **Prettier** is configured (`.prettierrc` or `package.json`). Run `npx prettier --write src/` to format.
- **No comments** in code unless the why is non-obvious
- **No barrel files** (`index.ts`) — import directly from source files
- **OnPush change detection** on all components for performance