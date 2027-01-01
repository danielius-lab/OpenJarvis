/** Loose on purpose: "daddy's" is often misheard. The server has the same rule. */
const WAKE_LINE =
  /^\W*(?:(?:hey|ok|okay)\W+)?(?:jarvis\W+)?wake up\W+(?:[\w'\u2019]+\W+){1,3}home\W*$/i;

/** Said without asking the server, so his voice can be prepared in advance. */
export const WAKE_REPLY =
  'Welcome home, sir. I am awake and at your service. What shall we do first?';

/** What he says when somebody only calls him. */
export const CALL_REPLY = 'Yes, sir?';

/** His name, also the ways it is misheard. */
const NAME = "(?:d?j|ch)[ae]r?v[ie]s";
const CALLED = new RegExp(`\\b${NAME}\\b`, 'i');
const JUST_CALLED = new RegExp(`^\\W*(?:(?:hey|hi|hello|ok|okay)\\W+)?${NAME}\\W*$`, 'i');

const HUSH = new RegExp(
  `^\\W*(?:(?:hey|ok|okay)\\W+)?${NAME}\\W+(?:please\\W+)?`
  + '(?:mute(?:\\W+yourself)?|stop listening|be quiet|shut up|go to sleep)(?:\\W+(?:now|please))*\\W*$', 'i');

export const isWakeLine = (text: string) => WAKE_LINE.test(text);

/** Only his name, with nothing to answer yet. */
export const isJustCalled = (text: string) => JUST_CALLED.test(text);

/** "Jarvis, mute": he turns his own microphone off. */
export const isHush = (text: string) => HUSH.test(text);

/** Whether these words are meant for him, and not for somebody else nearby. */
export const isForJarvis = (text: string) => CALLED.test(text) || isWakeLine(text);
