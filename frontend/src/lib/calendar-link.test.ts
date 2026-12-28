import { describe, expect, it } from 'vitest';
import { calendarPage, findCalendarLink } from './calendar-link';

const LINK = 'https://calendar.google.com/calendar/ical/me%40gmail.com/private-abc/basic.ics';

describe('calendarPage', () => {
  it('opens the settings of the main calendar of that account', () => {
    expect(calendarPage(' Me@gmail.com ')).toBe(
      'https://calendar.google.com/calendar/r/settings/calendar/bWVAZ21haWwuY29t?authuser=me%40gmail.com',
    );
  });

  it('leaves out the base64 padding', () => {
    expect(calendarPage('you@gmail.com')).toContain('/eW91QGdtYWlsLmNvbQ?');
  });

  it.each(['', 'me', 'me@gmail', 'my name@gmail.com', 'mė@gmail.com'])('refuses %j', (text) => {
    expect(calendarPage(text)).toBeNull();
  });
});

describe('findCalendarLink', () => {
  it('finds the link', () => {
    expect(findCalendarLink(` ${LINK}\n`)).toBe(LINK);
  });

  it.each(['', 'my password', 'https://calendar.google.com/calendar/embed?src=me', LINK.replace('calendar.google.com', 'evil.example')])(
    'ignores %j',
    (text) => expect(findCalendarLink(text)).toBeNull(),
  );
});
