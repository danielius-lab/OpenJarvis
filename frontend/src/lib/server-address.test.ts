import { describe, expect, it } from 'vitest';
import { isServerAddress, withoutBadAddress } from './server-address';

describe('server address', () => {
  it('accepts web addresses only', () => {
    for (const good of ['http://localhost:8000', 'https://name-8000.app.github.dev/', ' http://10.0.0.2:1 ']) {
      expect(isServerAddress(good)).toBe(true);
    }
    for (const bad of ['', 'someone@example.com', 'jarvis', 'http', 'https://', undefined, 5]) {
      expect(isServerAddress(bad)).toBe(false);
    }
  });

  it('drops a filled-in login, but keeps real settings', () => {
    expect(withoutBadAddress({ apiUrl: 'someone@example.com', apiKey: 'secret', fontSize: 'large' }))
      .toEqual({ apiUrl: '', apiKey: '', fontSize: 'large' });
    const remote = { apiUrl: 'http://localhost:1234', apiKey: 'key' };
    expect(withoutBadAddress(remote)).toBe(remote);
    const keyOnly = { apiUrl: '', apiKey: 'key' };
    expect(withoutBadAddress(keyOnly)).toBe(keyOnly);
  });
});
