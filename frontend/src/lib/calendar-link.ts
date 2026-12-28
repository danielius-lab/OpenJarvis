/** Google's settings page of one person's own calendar, or null if *email* is not an address. */
export function calendarPage(email: string): string | null {
  const address = email.trim().toLowerCase();
  if (!/^[\x21-\x7e]+@[\w-]+(\.[\w-]+)+$/.test(address)) return null;
  // Google names the page after the calendar's id in base64. The id of the main
  // calendar is the email address. authuser makes Google sign in that account.
  const id = btoa(address).replace(/=+$/, '');
  return `https://calendar.google.com/calendar/r/settings/calendar/${encodeURIComponent(id)}?authuser=${encodeURIComponent(address)}`;
}

/**
 * The secret calendar link in *text*, or null. Anything else on the clipboard
 * may be private, so it must not be shown or sent anywhere.
 */
export function findCalendarLink(text: string): string | null {
  return text.match(/https:\/\/calendar\.google\.com\/calendar\/ical\/[^\s/]+\/[^\s/]+\/basic\.ics/)?.[0] ?? null;
}
