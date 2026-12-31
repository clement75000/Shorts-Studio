import { SAFE } from "./layout";
import { at, type Box, type Texts, type Track } from "./texts";

/** Where a face or a thing is in this picture. Null if it is not seen. */
export const boxAt = (track: Track, frame: number): Box | null =>
  frame < track.from || frame >= track.to
    ? null
    : (track.boxes[Math.min(frame - track.from, track.boxes.length - 1)] ?? null);

/** The face of a speaker in this picture, to put a label or a bubble beside it. */
export const faceOf = (texts: Texts, speaker: number, frame: number): Box | null => {
  for (const track of texts.faces) {
    const box = track.speaker === speaker ? boxAt(track, frame) : null;
    if (box) {
      return box;
    }
  }
  return null;
};

/**
 * The first of these heights at which a text covers no face, or the one that covers the least.
 * It looks at the whole shot in which the text arrives, so that texts of one shot stay together.
 */
export const clearTop = (
  texts: Texts,
  item: { from: number; to: number },
  size: { height: number; left?: number; right?: number },
  tops: readonly number[],
): number => {
  const shot = at(texts.shots, item.from) ?? item;
  const [from, to] = [Math.min(shot.from, item.from), Math.max(shot.to, item.to)];
  const [left, right] = [size.left ?? SAFE.left, size.right ?? SAFE.right];
  const covered = (top: number): number => {
    let sum = 0;
    for (const track of texts.faces) {
      for (let frame = Math.max(from, track.from); frame < Math.min(to, track.to); frame++) {
        const box = boxAt(track, frame);
        if (box) {
          const across = Math.min(right, box[2]) - Math.max(left, box[0]);
          const down = Math.min(top + size.height, box[3]) - Math.max(top, box[1]);
          sum += Math.max(0, across) * Math.max(0, down);
        }
      }
    }
    return sum;
  };
  let best = tops[0] ?? SAFE.top;
  let least = Number.POSITIVE_INFINITY;
  for (const top of tops) {
    const now = covered(top);
    if (now < least) {
      [best, least] = [top, now];
    }
  }
  return best;
};
