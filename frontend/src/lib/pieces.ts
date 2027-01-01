/** After this much talking, the next pause closes a piece. */
const PIECE_MS = 12_000;
/** Words worked out ahead of time: each try uses up one of the free recordings. */
const EARLY_TRIES = 2;
const EARLY_TRIES_LATER = 1;

type Transcribe = (sound: Blob) => Promise<string>;

/**
 * Records what somebody says in pieces, and turns each one into words during a
 * pause, while they go on talking. Sending everything again at every pause of a
 * long story used up the free hearing limit: he froze and the story was gone.
 */
export class PieceRecorder {
  private recorder: MediaRecorder;
  private chunks: Blob[] = [];
  private readonly finished: Promise<string>[] = [];
  /** When talking began in this piece. */
  private talkingSince: number | null = null;
  /** A piece was just closed and nothing has been said since. */
  private empty = false;
  private tries = 0;
  /** The words of this piece so far; null once there is more. */
  private early: Promise<string> | null = null;
  private earlyBusy = false;
  private over = false;

  constructor(
    private readonly stream: MediaStream,
    private readonly transcribe: Transcribe,
    /** Everything said so far, whenever it is known before the end. */
    private readonly onWords: (text: string) => void,
  ) {
    this.recorder = this.record();
  }

  private record(): MediaRecorder {
    const recorder = new MediaRecorder(this.stream);
    const chunks: Blob[] = [];
    recorder.ondataavailable = (e) => {
      if (e.data.size > 0) chunks.push(e.data);
    };
    this.chunks = chunks;
    recorder.start();
    return recorder;
  }

  private blob(chunks: Blob[], recorder: MediaRecorder): Blob {
    return new Blob(chunks, { type: recorder.mimeType || 'audio/webm' });
  }

  /** Stop the recorder and give all its sound. */
  private close(): Promise<Blob> {
    const { recorder, chunks } = this;
    if (recorder.state !== 'recording') return Promise.resolve(this.blob(chunks, recorder));
    return new Promise((resolve) => {
      recorder.onstop = () => resolve(this.blob(chunks, recorder));
      recorder.stop();
    });
  }

  /** What was said must not be lost because of one hiccup. */
  private async hear(sound: Blob): Promise<string> {
    try {
      return await this.transcribe(sound);
    } catch {
      return this.transcribe(sound);
    }
  }

  talking(now: number): void {
    this.talkingSince ??= now;
  }

  resumed(): void {
    this.empty = false;
    this.early = null;
  }

  paused(now: number): void {
    // A microphone that was unplugged has stopped by itself.
    if (this.over || this.empty || this.recorder.state !== 'recording') return;
    this.early = null;
    if (this.talkingSince !== null && now - this.talkingSince >= PIECE_MS) this.nextPiece();
    else this.tryEarly();
  }

  private nextPiece(): void {
    const words = this.close().then((sound) => this.hear(sound));
    words.catch(() => {}); // Handled at the end.
    this.finished.push(words);
    this.recorder = this.record();
    this.talkingSince = null;
    this.tries = 0;
    this.empty = true;
  }

  private tryEarly(): void {
    // One at a time: a slow computer would only fall further behind.
    const allowed = this.finished.length === 0 ? EARLY_TRIES : EARLY_TRIES_LATER;
    if (this.earlyBusy || this.tries >= allowed) return;
    const { recorder, chunks } = this;
    // Runs after the handler above has stored the newest sound.
    recorder.addEventListener('dataavailable', () => {
      if (this.over || recorder !== this.recorder) return;
      this.tries += 1;
      this.earlyBusy = true;
      const early = this.transcribe(this.blob(chunks, recorder));
      this.early = early;
      early
        .then((text) => {
          if (this.early === early && !this.over && this.finished.length === 0) this.onWords(text);
        })
        .catch(() => {}) // The whole piece is tried at the end.
        .finally(() => { this.earlyBusy = false; });
    }, { once: true });
    recorder.requestData();
  }

  /** Stop, and give everything that was said. */
  async finish(released: () => void): Promise<string> {
    this.over = true;
    const { early, empty } = this;
    const sound = await this.close();
    released();
    if (!empty) {
      this.finished.push((async () => (await early?.catch(() => null)) ?? this.hear(sound))());
    }
    const pieces = await Promise.allSettled(this.finished);
    const heard = pieces.flatMap((p) => (p.status === 'fulfilled' ? [p.value] : []));
    const failed = pieces.find((p) => p.status === 'rejected');
    // Most of a story is worth an answer; nothing at all is a failure.
    if (failed && heard.length === 0) throw failed.reason;
    return heard.filter(Boolean).join(' ');
  }

  /** Stop and forget it. */
  cancel(): void {
    this.over = true;
    if (this.recorder.state === 'recording') this.recorder.stop();
  }
}
