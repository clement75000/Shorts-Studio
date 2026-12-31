/** What the app gives to a design. Every time is a picture number; `to` is the first one after. */

export type Word = { text: string; from: number; to: number };

export type Caption = {
  from: number;
  to: number;
  /** 0 for the narrator, then 1 and 2 for the characters who speak. */
  speaker: number;
  words: Word[];
};

export type Timed = { from: number; to: number; text: string };

export type Texts = {
  width: number;
  height: number;
  fps: number;
  frames: number;
  /** What the voice says, cut into short pieces. Never two at the same time. */
  captions: Caption[];
  /** The time that is left, such as "0:42". Empty if the concept has no countdown. */
  countdown: Timed[];
  /** Who tells this version of the story. It stays during the whole video. Can be empty. */
  note: string;
  /** Extra words on the screen, such as a place and a year. */
  extras: Timed[];
};

export type Role = "caption" | "countdown" | "note" | "extra";

/** The one that belongs to this picture, if there is one. */
export const at = <T extends { from: number; to: number }>(
  items: readonly T[],
  frame: number,
): T | undefined => items.find((item) => item.from <= frame && frame < item.to);
