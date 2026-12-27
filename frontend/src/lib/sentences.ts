/** Shortest opening worth saying before its sentence is complete. */
const MIN_OPENING = 24;

/** Words whose full stop does not end a sentence. */
const NOT_AN_END = /(?:^|[\s(])(?:\d+|mr|mrs|ms|dr|st|prof|vs|etc|e\.g|i\.e|[a-z])\.$/i;

/**
 * Take the finished sentences from a reply that is still being written.
 * Returns them with the position to continue from. With `final`, whatever is
 * left counts as finished. The very first piece may end at a comma, so that
 * a long opening sentence does not delay his voice.
 */
export function takeSentences(
  text: string,
  from: number,
  final: boolean,
): { sentences: string[]; next: number } {
  // Hide the inside of code blocks and thinking, without moving any position.
  const masked = text
    .slice(from)
    .replace(/```[\s\S]*?```|<think>[\s\S]*?<\/think>/g, (m) => 'x'.repeat(m.length));
  const open = masked.search(/```|<think>/);
  const ready = open === -1 ? masked : masked.slice(0, open);

  const sentences: string[] = [];
  let start = 0;
  for (const match of ready.matchAll(/[.!?]["')\]*_]*(?=\s)|\n+/g)) {
    const end = match.index + match[0].length;
    if (NOT_AN_END.test(ready.slice(start, match.index + 1))) continue;
    const sentence = text.slice(from + start, from + end).trim();
    if (sentence) sentences.push(sentence);
    start = end;
  }
  if (final) {
    const rest = text.slice(from + start).trim();
    if (rest) sentences.push(rest);
    return { sentences, next: text.length };
  }
  if (from === 0 && sentences.length === 0) {
    for (const match of ready.matchAll(/[,;:](?=\s)/g)) {
      const end = match.index + 1;
      if (end >= MIN_OPENING) return { sentences: [text.slice(0, end).trim()], next: end };
    }
  }
  return { sentences, next: from + start };
}
