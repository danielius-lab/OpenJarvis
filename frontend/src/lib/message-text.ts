/** Text helpers shared between the message renderer and voice output. */

/** Remove <think> reasoning blocks so they are neither shown nor spoken. */
export function stripThinkTags(text: string): string {
  let cleaned = text.replace(/<think>[\s\S]*?<\/think>\s*/gi, '');
  cleaned = cleaned.replace(/^[\s\S]*?<\/think>\s*/i, '');
  return cleaned.trim();
}

const UNITS: Array<[string, string, string]> = [
  ['km\\/h|kph|kmh', 'kilometer per hour', 'kilometers per hour'],
  ['m\\/s', 'meter per second', 'meters per second'],
  ['mph', 'mile per hour', 'miles per hour'],
  ['km', 'kilometer', 'kilometers'],
  ['cm', 'centimeter', 'centimeters'],
  ['mm', 'millimeter', 'millimeters'],
  ['kg', 'kilogram', 'kilograms'],
  ['ml', 'milliliter', 'milliliters'],
  ['kWh', 'kilowatt hour', 'kilowatt hours'],
  ['GB', 'gigabyte', 'gigabytes'],
  ['MB', 'megabyte', 'megabytes'],
  ['TB', 'terabyte', 'terabytes'],
  ['°\\s?C|℃', 'degree Celsius', 'degrees Celsius'],
  ['°\\s?F|℉', 'degree Fahrenheit', 'degrees Fahrenheit'],
  ["C(?!['’+#])", 'degree Celsius', 'degrees Celsius'],
  ['°', 'degree', 'degrees'],
  ['%', 'percent', 'percent'],
];
const MONEY: Record<string, string> = { $: 'dollars', '€': 'euros', '£': 'pounds' };
const LARGE: Record<string, string> = { k: 'thousand', m: 'million', bn: 'billion' };

/** Write units and symbols as the words a person would say: "12°C" becomes "12 degrees Celsius". */
export function sayUnits(text: string): string {
  let t = text.replace(/[−–](?=\d)/g, (sign, at: number) => (/\d\s?$/.test(text.slice(0, at)) ? sign : '-'));
  t = t.replace(
    /([$€£])\s?(\d+(?:[.,]\d+)*)(?:\s?(k|m|bn|thousand|million|billion)\b)?/gi,
    (_all, sign: string, amount: string, size?: string) =>
      [amount, size && (LARGE[size.toLowerCase()] ?? size), MONEY[sign]].filter(Boolean).join(' '),
  );
  t = t.replace(/(\d)\s?[–—]\s?(\d)/g, '$1 to $2');
  // "10-15°C" is a range; "555-1234" is not.
  t = t.replace(/(\d°?C?)-(-?\d+(?:\.\d+)?\s?(?:°|%|km|cm|mm|kg|C\b))/g, '$1 to $2');
  t = t.replace(/(^|[\s(])-(?=\d)/g, '$1minus ');
  for (const [unit, one, many] of UNITS) {
    const end = /[a-z)\]]$/i.test(unit) ? '(?![\\p{L}\\p{N}])' : '';
    t = t.replace(
      new RegExp(`(?<![\\p{L}\\d.,])(\\d+(?:[.,]\\d+)*)\\s?(?:${unit})${end}`, 'gu'),
      (_all, amount: string) => `${amount} ${amount === '1' ? one : many}`,
    );
  }
  return t
    .replace(/°\s?C\b|℃/g, ' degrees Celsius')
    .replace(/°\s?F\b|℉/g, ' degrees Fahrenheit')
    .replace(/~\s?(?=\d)/g, 'about ')
    .replace(/\s&\s/g, ' and ')
    .replace(/\be\.g\.,?/gi, 'for example')
    .replace(/\bi\.e\.,?/gi, 'that is')
    .replace(/\bvs\b\.?/gi, 'versus');
}

/**
 * Turn a (usually markdown) answer into text that sounds right when read aloud: no emphasis
 * markers, heading hashes, list bullets, link syntax, bare URLs or emoji, code blocks replaced
 * by a short note, and a pause after lines that lack final punctuation.
 */
export function toSpeakableText(text: string): string {
  let t = stripThinkTags(text);
  t = t.replace(/```[\s\S]*?```/g, ' (code block omitted). ');
  t = t.replace(/`([^`]*)`/g, '$1');
  t = t.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1');
  t = t.replace(/https?:\/\/\S+/g, '');
  t = t.replace(/^\s{0,3}#{1,6}\s*/gm, '');
  t = t.replace(/^\s*(?:[-*•]|\d+[.)])\s+/gm, '');
  t = t.replace(/\*{1,3}|~~/g, '');
  t = t.replace(/(?<![\p{L}\p{N}])_+|_+(?![\p{L}\p{N}])/gu, '');
  t = t.replace(/[\p{Extended_Pictographic}️‍]/gu, '');
  const lines = t
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  // Only separate multiple lines; a single line is spoken as written.
  const sentences =
    lines.length > 1 ? lines.map((l) => (/[.!?:;]$/.test(l) ? l : `${l}.`)) : lines;
  return sayUnits(sentences.join(' ')).replace(/\s{2,}/g, ' ').trim();
}
