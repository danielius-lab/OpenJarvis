/** Loose on purpose: "daddy's" is often misheard. The server has the same rule. */
const WAKE_LINE =
  /^\W*(?:(?:hey|ok|okay)\W+)?(?:jarvis\W+)?wake up\W+(?:[\w'\u2019]+\W+){1,3}home\W*$/i;

/** Said without asking the server, so his voice can be prepared in advance. */
export const WAKE_REPLY =
  'Welcome home, sir. I am awake and at your service. What shall we do first?';

export const isWakeLine = (text: string) => WAKE_LINE.test(text);
