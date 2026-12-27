import { useAppStore } from './store';
import { useTalkStore } from './talk';

/** Address of the voice-only page, keeping the model chosen here. */
export function liveUrl(model: string): string {
  return model ? `/live?model=${encodeURIComponent(model)}` : '/live';
}

/** Open Jarvis in his own window. False when the browser blocked it. */
export function openLiveWindow(): boolean {
  // Two windows listening at once would both answer.
  const talk = useTalkStore.getState();
  if (talk.live) talk.toggle?.();
  talk.interrupt?.();
  const url = liveUrl(useAppStore.getState().selectedModel);
  const opened = window.open(url, 'jarvis-live', 'popup,width=560,height=700');
  opened?.focus();
  return opened !== null;
}
