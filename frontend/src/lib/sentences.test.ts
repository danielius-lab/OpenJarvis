import { describe, expect, it } from 'vitest';
import { takeSentences } from './sentences';

describe('takeSentences', () => {
  it('returns a sentence as soon as the next word begins', () => {
    expect(takeSentences('Hello there.', 0, false).sentences).toEqual([]);
    const { sentences, next } = takeSentences('Hello there. How', 0, false);
    expect(sentences).toEqual(['Hello there.']);
    expect(takeSentences('Hello there. How are you?', next, true).sentences).toEqual(['How are you?']);
  });

  it('does not split numbers, titles or list markers', () => {
    expect(takeSentences('It is 3.5 metres, Dr. Who. Yes', 0, false).sentences)
      .toEqual(['It is 3.5 metres, Dr. Who.']);
    expect(takeSentences('1. Eat bread. 2', 0, false).sentences).toEqual(['1. Eat bread.']);
  });

  it('waits for code blocks to close and keeps them whole', () => {
    expect(takeSentences('Look:\n```\na. b\n', 0, false).sentences).toEqual(['Look:']);
    expect(takeSentences('```\na. b\n```\nDone. ', 0, false).sentences)
      .toEqual(['```\na. b\n```', 'Done.']);
  });

  it('starts a long opening at a comma, but only the opening', () => {
    const text = 'Paris is a wonderful old city, full of art, food and';
    const first = takeSentences(text, 0, false);
    expect(first.sentences).toEqual(['Paris is a wonderful old city,']);
    expect(takeSentences(text, first.next, false).sentences).toEqual([]);
    expect(takeSentences('Well, yes, I', 0, false).sentences).toEqual([]);
  });

  it('never repeats or loses text while it grows', () => {
    const full = 'One is here. Two is here! Three is here? And the end';
    const spoken: string[] = [];
    let next = 0;
    for (let i = 1; i <= full.length; i++) {
      const step = takeSentences(full.slice(0, i), next, i === full.length);
      spoken.push(...step.sentences);
      next = step.next;
    }
    expect(spoken).toEqual(['One is here.', 'Two is here!', 'Three is here?', 'And the end']);
  });
});
