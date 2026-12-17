import type { AxeResults } from 'axe-core';

declare module '@vitest/expect' {
  interface Matchers<T> {
    toHaveNoViolations(): T extends AxeResults ? void : never;
  }
}
