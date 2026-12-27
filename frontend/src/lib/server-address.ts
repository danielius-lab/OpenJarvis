/** Browsers may fill a saved login into the address field; that is no address. */
export const isServerAddress = (value: unknown): value is string =>
  typeof value === 'string' && /^https?:\/\/[^/\s@]+/i.test(value.trim());

/**
 * Drop a server address that cannot be one, together with the key next to it:
 * a login filled in by the browser puts the password there.
 */
export function withoutBadAddress<T extends { apiUrl: string; apiKey: string }>(settings: T): T {
  if (!settings.apiUrl || isServerAddress(settings.apiUrl)) return settings;
  return { ...settings, apiUrl: '', apiKey: '' };
}
