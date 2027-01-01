import { describe, expect, it, vi } from 'vitest';
import worker from '../../public/sw.js?raw';
import { codePicture, isPhone } from './phone';

const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) Safari/604.1';
const WINDOWS = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140.0';

/** Runs sw.js and returns how it answers a page load; undefined: not touched. */
async function load(agent: string, path: string, answer: () => Promise<Response>) {
  const handlers: Record<string, (event: unknown) => void> = {};
  const self = {
    navigator: { userAgent: agent },
    location: { hostname: 'my-space-8000.app.github.dev' },
    addEventListener: (name: string, handler: (event: unknown) => void) => (handlers[name] = handler),
  };
  new Function('self', 'fetch', worker)(self, answer);
  let given: Promise<Response> | undefined;
  handlers.fetch({
    request: { url: `https://my-space-8000.app.github.dev${path}`, mode: 'navigate', method: 'GET' },
    respondWith: (response: Promise<Response>) => (given = response),
  });
  return (await given)?.text();
}

describe('the page for when Jarvis is off', () => {
  const gone = async () => new Response('not found', { status: 404 });

  it('shows on a phone when he does not answer', async () => {
    for (const answer of [gone, () => Promise.reject(new Error('no network'))]) {
      expect(await load(IPHONE, '/', answer)).toContain('href="https://my-space.github.dev"');
    }
  });

  it('stays away when he answers', async () => {
    expect(await load(IPHONE, '/', async () => new Response('Jarvis'))).toBe('Jarvis');
  });

  it('leaves computers and "Open him now" alone', async () => {
    const fetch = vi.fn(gone);
    expect(await load(WINDOWS, '/', fetch)).toBeUndefined();
    expect(await load(IPHONE, '/?now', fetch)).toBeUndefined();
    expect(fetch).not.toHaveBeenCalled();
  });
});

it('knows a phone and asks for its picture', () => {
  expect([isPhone(IPHONE), isPhone(WINDOWS)]).toEqual([true, false]);
  expect(codePicture('https://a.dev')).toBe('/v1/phone/code.svg?address=https%3A%2F%2Fa.dev');
});
