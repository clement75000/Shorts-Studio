import { useLayoutEffect } from "react";
import { useCurrentFrame } from "remotion";
import { BUTTONS, SAFE, SMALLEST } from "./kit/layout";
import { boxAt } from "./kit/places";
import { at, type Role, type Texts } from "./kit/texts";

/** render.mjs looks for this word in what the page says. */
const MARK = "TEXTS-MISTAKE";
const MOVING = 7; // pictures in which a text may still arrive or leave
const LATE = 7; // pictures that a text may stay after its time
const CLEAR = 0.85; // the least opacity of a text that must be read
const SLACK = 3; // pixels
const MOST_OF_A_FACE = 0.2; // that a text may cover
const SMALLEST_FACE = 36; // pixels; a smaller one is far away
const LEAST_GAP = 0.12; // of the smaller text, before two texts cover each other

type Box = { left: number; top: number; right: number; bottom: number };
type Wanted = { text: string; settled: boolean };

const joined = (text: string) => text.replace(/\s+/g, "");

const isSettled = (item: { from: number; to: number }, frame: number) => {
  const moving = Math.min(MOVING, (item.to - item.from) / 4);
  return frame >= item.from + moving && frame < item.to - moving;
};

const wantedAt = (texts: Texts, frame: number): Partial<Record<Role, Wanted>> => {
  const wanted: Partial<Record<Role, Wanted>> = {};
  const caption = at(texts.captions, frame);
  if (caption) {
    const text = caption.words.map((word) => word.text).join(" ");
    wanted.caption = { text, settled: isSettled(caption, frame) };
  }
  const left = at(texts.countdown, frame);
  if (left) {
    wanted.countdown = { text: left.text, settled: isSettled(left, frame) };
  }
  const extra = at(texts.extras, frame);
  if (extra) {
    wanted.extra = { text: extra.text, settled: isSettled(extra, frame) };
  }
  const graphic = at(texts.graphics, frame);
  if (graphic) {
    wanted.graphic = { text: graphic.text, settled: isSettled(graphic, frame) };
  }
  if (texts.note) {
    wanted.note = { text: texts.note, settled: isSettled({ from: 0, to: texts.frames }, frame) };
  }
  return wanted;
};

/** Every text that may be seen in this picture, also one that is leaving. */
const allowedAt = (texts: Texts, frame: number): Record<Role, Set<string>> => {
  const near = <T extends { from: number; to: number }>(items: T[]) =>
    items.filter((item) => item.from <= frame && frame < item.to + LATE);
  return {
    caption: new Set(
      near(texts.captions).map((one) => joined(one.words.map((word) => word.text).join(""))),
    ),
    countdown: new Set(near(texts.countdown).map((one) => joined(one.text))),
    extra: new Set(near(texts.extras).map((one) => joined(one.text))),
    graphic: new Set(near(texts.graphics).map((one) => joined(one.text))),
    note: new Set([joined(texts.note)]),
  };
};

const seenThrough = (element: Element): number => {
  let seen = 1;
  for (let one: Element | null = element; one; one = one.parentElement) {
    const style = getComputedStyle(one);
    if (style.display === "none" || style.visibility === "hidden") {
      return 0;
    }
    seen *= Number(style.opacity);
  }
  return seen;
};

const textsIn = (element: Element): Text[] => {
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  const found: Text[] = [];
  while (walker.nextNode()) {
    if (walker.currentNode.textContent?.trim()) {
      found.push(walker.currentNode as Text);
    }
  }
  return found;
};

const boxOf = (nodes: Text[]): Box | null => {
  const boxes = nodes.flatMap((node) => {
    const range = document.createRange();
    range.selectNodeContents(node);
    return [...range.getClientRects()].filter((box) => box.width > 0 && box.height > 0);
  });
  if (boxes.length === 0) {
    return null;
  }
  return {
    left: Math.min(...boxes.map((box) => box.left)),
    top: Math.min(...boxes.map((box) => box.top)),
    right: Math.max(...boxes.map((box) => box.right)),
    bottom: Math.max(...boxes.map((box) => box.bottom)),
  };
};

/** The size of the letters as they are seen, after every `scale`. */
const letters = (node: Text): number => {
  let size = Number.parseFloat(getComputedStyle(node.parentElement as Element).fontSize);
  for (let one = node.parentElement; one; one = one.parentElement) {
    const { scale, transform } = getComputedStyle(one);
    if (scale !== "none") {
      size *= Math.min(...scale.split(" ").map(Number));
    }
    if (transform !== "none") {
      const matrix = new DOMMatrix(transform);
      size *= Math.hypot(matrix.c, matrix.d);
    }
  }
  return size;
};

const outside = (box: Box): string | null => {
  if (box.left < SAFE.left - SLACK) return "too far left";
  if (box.right > SAFE.right + SLACK) return "too far right";
  if (box.top < SAFE.top - SLACK) return "too high";
  if (box.bottom > SAFE.bottom + SLACK) return "too low";
  if (box.bottom > BUTTONS.top && box.right > BUTTONS.left + SLACK) {
    return "under YouTube's buttons on the right";
  }
  return null;
};

const cover = (one: Box, two: Box): boolean => {
  const width = Math.min(one.right, two.right) - Math.max(one.left, two.left);
  const height = Math.min(one.bottom, two.bottom) - Math.max(one.top, two.top);
  const smaller = Math.min(one.bottom - one.top, two.bottom - two.top);
  return width > SLACK && height > smaller * LEAST_GAP;
};

/** The first face of which a text covers too much. */
const coveredFace = (box: Box, texts: Texts, frame: number): string | null => {
  for (const track of texts.faces) {
    const [left, top, right, bottom] = boxAt(track, frame) ?? [0, 0, 0, 0];
    if (bottom - top >= SMALLEST_FACE) {
      const width = Math.min(box.right, right) - Math.max(box.left, left);
      const height = Math.min(box.bottom, bottom) - Math.max(box.top, top);
      const part = (Math.max(0, width) * Math.max(0, height)) / ((right - left) * (bottom - top));
      if (part > MOST_OF_A_FACE) {
        return track.id;
      }
    }
  }
  return null;
};

const mistakesIn = (page: Element, texts: Texts, frame: number): [string, string][] => {
  const found: [string, string][] = [];
  const wanted = wantedAt(texts, frame);
  const allowed = allowedAt(texts, frame);
  const settled: { role: Role; box: Box }[] = [];
  const shown = new Set<Role>();

  for (const node of textsIn(page)) {
    if (!node.parentElement?.closest("[data-text]")) {
      found.push(["unmarked", `"${node.textContent?.trim()}" is not inside a <Text> of the kit`]);
    }
  }
  for (const element of page.querySelectorAll("[data-text]")) {
    const role = element.getAttribute("data-text") as Role;
    const nodes = textsIn(element);
    const said = joined(nodes.map((node) => node.textContent).join(""));
    if (!said) {
      continue;
    }
    if (!allowed[role]?.has(said)) {
      found.push([`${role} words`, `the ${role} shows "${said}", which is not its text now`]);
      continue;
    }
    const due = wanted[role];
    if (!due?.settled || said !== joined(due.text)) {
      continue; // it still arrives or leaves
    }
    // A graphic is more than its words: its plate counts too.
    const box = role === "graphic" ? element.getBoundingClientRect() : boxOf(nodes);
    const seen = Math.min(...nodes.map((node) => seenThrough(node.parentElement as Element)));
    if (!box || seen < CLEAR) {
      continue; // reported below, unless another copy is clear
    }
    shown.add(role);
    const place = outside(box);
    if (place) {
      found.push([`${role} place`, `the ${role} "${due.text}" is ${place}`]);
    }
    const face = coveredFace(box, texts, frame);
    if (face) {
      const where = `from ${Math.round(box.top)} to ${Math.round(box.bottom)} pixels`;
      found.push([`${role} face`, `the ${role} "${due.text}", ${where}, covers the face of ${face}`]);
    }
    const size = Math.min(...nodes.map(letters));
    if (size < SMALLEST[role] - 0.5) {
      found.push([
        `${role} size`,
        `the ${role} "${due.text}" has letters of ${Math.round(size)} pixels; the least is ` +
          `${SMALLEST[role]}`,
      ]);
    }
    for (const other of settled) {
      if (other.role !== role && cover(box, other.box)) {
        found.push([`${role} on ${other.role}`, `the ${role} covers the ${other.role}`]);
      }
    }
    settled.push({ role, box });
  }
  for (const [role, due] of Object.entries(wanted)) {
    if (due.settled && !shown.has(role as Role)) {
      found.push([`${role} missing`, `the ${role} "${due.text}" cannot be read`]);
    }
  }
  return found;
};

/** Measures the page of every picture, and says what a viewer could not read. */
export const Checker = ({ page, texts }: { page: string; texts: Texts }) => {
  const frame = useCurrentFrame();
  useLayoutEffect(() => {
    const element = document.getElementById(page);
    if (!element) {
      return;
    }
    for (const [kind, text] of mistakesIn(element, texts, frame)) {
      console.log(`${MARK} ${JSON.stringify({ frame, kind, text })}`);
    }
  }, [frame, page, texts]);
  return null;
};
