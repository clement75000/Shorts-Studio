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

/**
 * Where a face or a thing is, during one shot. `boxes` has one box for each picture of the shot,
 * or only one if it was measured once. A picture without it has null.
 */
export type Track = {
  id: string;
  /** For a face, the number of the person in `captions`; 0 if they never speak. */
  speaker: number;
  from: number;
  to: number;
  boxes: (Box | null)[];
};

/** Left, top, right and bottom, in pixels. */
export type Box = [number, number, number, number];

/** A graphic from checked facts. Draw it with `Graphic`, which knows what each kind needs. */
export type GraphicItem = {
  id: string;
  kind: "date" | "timeline" | "size" | "map";
  from: number;
  to: number;
  /** All its words, in the order in which they are read. */
  text: string;
  items: { name: string; figure: string; at?: number; part?: number }[];
  map?: { shapes: string[]; width: number; height: number };
};

/** The settings of a design: numbers, colors and keys of FONTS. They are kept beside its code. */
export type Look = Record<string, any>;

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
  /** Dates, timelines, sizes and maps. Never at the same time as an extra text. */
  graphics: GraphicItem[];
  /** The pictures of each shot. A place may change with a cut, and should not between two cuts. */
  shots: { from: number; to: number }[];
  /** The faces, from the eyes to the mouth. No text may cover them. */
  faces: Track[];
  /** The other things that the story is about. */
  things: Track[];
};

export type Role = "caption" | "countdown" | "note" | "extra" | "graphic";

/** The one that belongs to this picture, if there is one. */
export const at = <T extends { from: number; to: number }>(
  items: readonly T[],
  frame: number,
): T | undefined => items.find((item) => item.from <= frame && frame < item.to);
