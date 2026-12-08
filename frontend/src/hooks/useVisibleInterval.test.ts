import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { startVisibleInterval } from './useVisibleInterval';

class FakeDocument extends EventTarget {
  hidden = false;

  setHidden(hidden: boolean) {
    this.hidden = hidden;
    this.dispatchEvent(new Event('visibilitychange'));
  }
}

describe('startVisibleInterval', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('runs immediately and on every tick while visible', () => {
    const fn = vi.fn();
    startVisibleInterval(fn, 1000, new FakeDocument());
    expect(fn).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(3000);
    expect(fn).toHaveBeenCalledTimes(4);
  });

  it('pauses while hidden and refreshes on return', () => {
    const fn = vi.fn();
    const doc = new FakeDocument();
    startVisibleInterval(fn, 1000, doc);
    doc.setHidden(true);
    vi.advanceTimersByTime(5000);
    expect(fn).toHaveBeenCalledTimes(1);
    doc.setHidden(false);
    expect(fn).toHaveBeenCalledTimes(2);
  });

  it('waits for the page to show when it starts hidden', () => {
    const fn = vi.fn();
    const doc = new FakeDocument();
    doc.hidden = true;
    startVisibleInterval(fn, 1000, doc);
    vi.advanceTimersByTime(3000);
    expect(fn).not.toHaveBeenCalled();
    doc.setHidden(false);
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('stops for good once cleaned up', () => {
    const fn = vi.fn();
    const doc = new FakeDocument();
    const stop = startVisibleInterval(fn, 1000, doc);
    stop();
    doc.setHidden(true);
    doc.setHidden(false);
    vi.advanceTimersByTime(3000);
    expect(fn).toHaveBeenCalledTimes(1);
  });
});
