import type { CSSProperties } from "react";
import { Easing, interpolate, useCurrentFrame } from "remotion";
import { FONTS } from "./fonts";
import { Text } from "./Text";
import type { GraphicItem } from "./texts";

/** How a graphic looks. Give it the colors and the font of the design. */
export type GraphicLook = {
  /** The letters. */
  ink: string;
  /** What stands out: the line, the longest bar, the place on the map. */
  accent: string;
  /** The plate under it. */
  paper: string;
  /** The land of a map, and the shorter bars. */
  quiet: string;
  font?: string;
};

export const GRAPHIC_WIDTH = 760;
/** The height of each kind, to find a free place for it. */
export const graphicHeight = (item: GraphicItem): number =>
  ({
    date: item.items[0]?.name ? 210 : 150,
    timeline: 90 + item.items.length * 92,
    size: 50 + item.items.length * 106,
    map: 560,
  })[item.kind];

const COME = 6; // pictures
const GO = 5;

/**
 * Draws one graphic of the video: a date, a timeline, sizes or a map. The app computed its lengths
 * and its places from checked facts, so a design never draws these by itself. It has a width of
 * 760 pixels and the height of `graphicHeight`. `style` only places it.
 */
export const Graphic = ({
  item,
  look,
  style,
}: {
  item: GraphicItem;
  look: GraphicLook;
  style?: CSSProperties;
}) => {
  const frame = useCurrentFrame();
  if (frame < item.from || frame >= item.to) {
    return null;
  }
  const seen = interpolate(
    frame,
    [item.from, item.from + COME, item.to - GO, item.to],
    [0, 1, 1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
  );
  // The shapes take longer than the words, so that the eye can follow them.
  const drawn = interpolate(frame, [item.from + 2, item.from + 20], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const Kind = { date: DateOf, timeline: Timeline, size: Sizes, map: Place }[item.kind];
  return (
    <Text
      role="graphic"
      style={{
        position: "absolute",
        width: GRAPHIC_WIDTH,
        height: graphicHeight(item),
        borderRadius: 28,
        overflow: "hidden",
        backgroundColor: look.paper,
        color: look.ink,
        fontFamily: look.font ?? FONTS.plain,
        lineHeight: 1.1,
        opacity: seen,
        translate: `0 ${(1 - seen) * 14}px`,
        ...style,
      }}
    >
      <Kind item={item} look={look} drawn={drawn} />
    </Text>
  );
};

type Part = { item: GraphicItem; look: GraphicLook; drawn: number };

/** The size of letters with which a text stays on one line. */
const fits = (text: string, width: number, most: number, least = 34): number =>
  Math.max(least, Math.min(most, width / (text.length * 0.6)));

const DateOf = ({ item, look, drawn }: Part) => {
  const [one] = item.items;
  if (!one) {
    return null;
  }
  return (
    <div
      style={{
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        alignItems: "center",
        gap: 14,
      }}
    >
      <div style={{ fontWeight: 800, fontSize: fits(one.figure, 680, 92) }}>{one.figure}</div>
      <div style={{ width: 300 * drawn, height: 6, borderRadius: 3, backgroundColor: look.accent }} />
      {one.name ? <div style={{ fontSize: fits(one.name, 680, 42) }}>{one.name}</div> : null}
    </div>
  );
};

const Timeline = ({ item, look, drawn }: Part) => {
  const height = graphicHeight(item);
  const [top, long] = [60, height - 120];
  return (
    <>
      <div
        style={{
          position: "absolute",
          left: 48,
          top,
          width: 8,
          height: long * drawn,
          borderRadius: 4,
          backgroundColor: look.accent,
        }}
      />
      {item.items.map((one, place) => {
        const at = one.at ?? 0;
        return (
          <div
            key={one.figure}
            style={{
              position: "absolute",
              left: 92,
              right: 32,
              top: top + at * long - 40,
              height: 80,
              display: "flex",
              flexDirection: "column",
              justifyContent: "center",
            }}
          >
            <div
              style={{
                position: "absolute",
                left: -54,
                top: 26,
                width: 28,
                height: 28,
                borderRadius: 14,
                backgroundColor: place === item.items.length - 1 ? look.accent : look.ink,
                scale: drawn >= at - 0.01 ? 1 : 0,
              }}
            />
            <div style={{ fontWeight: 800, fontSize: fits(one.figure, 620, 42) }}>{one.figure}</div>
            <div style={{ fontSize: fits(one.name, 620, 36) }}>{one.name}</div>
          </div>
        );
      })}
    </>
  );
};

const Sizes = ({ item, look, drawn }: Part) => (
  <div style={{ padding: "26px 36px", display: "flex", flexDirection: "column", gap: 20 }}>
    {item.items.map((one) => (
      <div key={one.name} style={{ height: 86 }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "baseline",
            fontSize: fits(`${one.name} ${one.figure}`, 660, 42),
          }}
        >
          <span>{one.name}</span>
          <span style={{ fontWeight: 800 }}>{one.figure}</span>
        </div>
        <div
          style={{
            marginTop: 8,
            width: Math.max(4, 688 * (one.part ?? 0) * drawn),
            height: 26,
            borderRadius: 6,
            backgroundColor: one.part === 1 ? look.accent : look.quiet,
          }}
        />
      </div>
    ))}
  </div>
);

const Place = ({ item, look, drawn }: Part) => {
  const { map } = item;
  const name = item.items[0]?.name ?? "";
  if (!map) {
    return null;
  }
  const [x, y] = [map.width / 2, map.height / 2];
  return (
    <>
      <svg
        width={map.width}
        height={map.height}
        viewBox={`0 0 ${map.width} ${map.height}`}
        style={{ position: "absolute", inset: 0, scale: 1.12 - 0.12 * drawn }}
      >
        {map.shapes.map((shape) => (
          // The line hides thin gaps between two pieces of land. It is not a border.
          <path key={shape} d={shape} fill={look.quiet} stroke={look.quiet} strokeWidth={1.5} />
        ))}
        <circle cx={x} cy={y} r={16 + 34 * drawn} fill="none" stroke={look.accent} strokeWidth={6} />
        <circle cx={x} cy={y} r={16} fill={look.accent} />
      </svg>
      <div
        style={{
          position: "absolute",
          left: 24,
          bottom: 24,
          padding: "10px 24px",
          borderRadius: 16,
          backgroundColor: look.paper,
          fontWeight: 800,
          fontSize: fits(name, 640, 56),
        }}
      >
        {name}
      </div>
    </>
  );
};
