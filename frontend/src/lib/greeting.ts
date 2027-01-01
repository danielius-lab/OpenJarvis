import { apiFetch } from './api';
import { generateId, useAppStore } from './store';
import { timeZoneHeaders } from './timezone';
import { useTtsStore } from './tts';

/** Longer than the server waits for the calendar and the watch. */
const PATIENCE_MS = 10_000;

/** The day on which he is known to have greeted already, so claps stay quick. */
let greetedOn = '';
const today = () => new Date(Date.now() - 4 * 3600_000).toDateString();

const ask = (path: string, method: string) => apiFetch(`/v1/greeting${path}`, {
  method,
  headers: timeZoneHeaders(),
  signal: AbortSignal.timeout(PATIENCE_MS),
});

/** What he says on the first clap of the day; empty after that, or if it fails. */
export async function fetchGreeting(): Promise<string> {
  if (greetedOn === today()) return '';
  try {
    const res = await ask('', 'GET');
    if (!res.ok) return '';
    const { text } = await res.json();
    if (!text) greetedOn = today();
    return text || '';
  } catch {
    return '';
  }
}

/**
 * Once the greeting really sounds, it is done for today. It also joins the
 * conversation, so "remind me an hour before that" makes sense to him.
 */
export function onceHeard(text: string): void {
  const stop = useTtsStore.subscribe(({ state, speakingId }) => {
    if (speakingId === 'clap' && state === 'loading') return;
    stop();
    if (speakingId !== 'clap' || state !== 'speaking') return;
    greetedOn = today();
    ask('/said', 'POST').catch(() => {});
    const { activeId, createConversation, addMessage } = useAppStore.getState();
    addMessage(activeId ?? createConversation(), {
      id: generateId(), role: 'assistant', content: text, timestamp: Date.now(),
    });
  });
}
