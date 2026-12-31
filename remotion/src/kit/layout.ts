import type { Role } from "./texts";

/**
 * Where texts may stand, in pixels of a picture of 1080 x 1920. YouTube puts its title at the
 * bottom, and its buttons on the right of the lower half.
 */
export const SAFE = { left: 60, right: 1020, top: 100, bottom: 1440 } as const;
export const BUTTONS = { left: 920, top: 860 } as const;

/** The smallest letters of each role, in pixels. */
export const SMALLEST: Record<Role, number> = { caption: 60, countdown: 64, note: 30, extra: 44, graphic: 34 };
