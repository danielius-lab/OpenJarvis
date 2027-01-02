/**
 * Like setInterval, but on time in a minimized window too. Browsers slow a
 * hidden page's own timers down to once a second or even once a minute, and he
 * would miss most of what is said. Returns a function that stops it.
 */
export function steadily(tick: () => void, ms: number): () => void {
  if (typeof Worker === 'undefined') {
    const timer = setInterval(tick, ms);
    return () => clearInterval(timer);
  }
  let timer: ReturnType<typeof setInterval> | undefined;
  const worker = new Worker(new URL('./steady.worker.ts', import.meta.url), { type: 'module' });
  worker.onmessage = tick;
  worker.onerror = () => {
    timer ??= setInterval(tick, ms);
  };
  worker.postMessage(ms);
  return () => {
    worker.onmessage = null;
    worker.onerror = null;
    worker.terminate();
    clearInterval(timer);
  };
}
