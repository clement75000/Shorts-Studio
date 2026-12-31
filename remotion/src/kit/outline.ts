const STEPS = 24;

/**
 * An outline around letters, as a `textShadow`. The browser's own text stroke draws thorns on
 * sharp letters. `below` is one more shadow, such as "0 6px 14px rgba(0, 0, 0, 0.45)".
 */
export const outline = (pixels: number, color: string, below?: string): string => {
  const rings = pixels > 4 ? [pixels, pixels / 2] : [pixels];
  const shadows = rings.flatMap((ring) =>
    Array.from({ length: STEPS }, (_, step) => {
      const angle = (step / STEPS) * Math.PI * 2;
      const [x, y] = [Math.cos(angle) * ring, Math.sin(angle) * ring];
      return `${x.toFixed(2)}px ${y.toFixed(2)}px 0 ${color}`;
    }),
  );
  return [...shadows, ...(below ? [below] : [])].join(", ");
};
