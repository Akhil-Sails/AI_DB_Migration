import { describe, it, expect, beforeEach } from 'vitest';
import { IsoDatePipe } from './iso-date.pipe';

describe('IsoDatePipe', () => {
  let pipe: IsoDatePipe;

  beforeEach(() => {
    pipe = new IsoDatePipe();
  });

  it('should return empty string for null', () => {
    expect(pipe.transform(null)).toBe('');
  });

  it('should return empty string for undefined', () => {
    expect(pipe.transform(undefined)).toBe('');
  });

  it('should return the original value for an unparseable string', () => {
    expect(pipe.transform('not-a-date')).toBe('not-a-date');
  });

  it('should format a valid ISO 8601 string', () => {
    const result = pipe.transform('2026-06-09T14:30:00.000Z');
    // Result varies by locale/timezone in CI; just assert it's a non-empty string with expected shape
    expect(result).toBeTruthy();
    expect(result).toMatch(/Jun/i);
    expect(result).toMatch(/9/);
  });

  it('should include the time component', () => {
    const result = pipe.transform('2026-06-09T14:30:00.000Z');
    expect(result).toMatch(/\d+:\d{2}/);
  });
});
