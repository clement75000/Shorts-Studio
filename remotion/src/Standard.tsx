import { fitText } from "@remotion/layout-utils";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame } from "remotion";
import {
  at,
  clearTop,
  FONTS,
  Graphic,
  graphicHeight,
  outline,
  Text,
  type Texts,
} from "texts-kit";

/** The app's own design. It is used when a video has no design by Claude that passes the checks. */

const SPEAKERS = ["#ffffff", "#a0d9ff", "#ffb9d9"];
const SPOKEN_NOW = "#ffc83c";
const EDGE = "#0a0c10";
const LINES = 190; // pixels: two lines of a caption

const edge = (pixels: number) => ({
  textShadow: outline(pixels, EDGE, "0 8px 16px rgba(0, 0, 0, 0.45)"),
});

const Caption = ({ texts }: { texts: Texts }) => {
  const frame = useCurrentFrame();
  const caption = at(texts.captions, frame);
  if (!caption) {
    return null;
  }
  // A graphic stands higher, so the caption cannot go up while there is one.
  const under = texts.graphics.some((one) => one.from < caption.to && caption.from < one.to);
  const tops = under ? [1360 - LINES, 1430 - LINES] : [1360 - LINES, 960, 760, 540];
  const top = clearTop(texts, caption, { height: LINES }, tops);
  // The longest word stays on one line, also when it grows.
  const font = { fontFamily: FONTS.plain, fontWeight: 800 };
  const sizes = caption.words.map(
    (word) => fitText({ ...font, text: word.text, withinWidth: 820 / 1.06 }).fontSize,
  );
  const color = SPEAKERS[caption.speaker] ?? SPEAKERS[0];
  const enters = interpolate(frame, [caption.from, caption.from + 4], [0, 1], {
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  return (
    <Text
      role="caption"
      style={{
        position: "absolute",
        left: 80,
        width: 820,
        top,
        height: LINES,
        display: "flex",
        flexWrap: "wrap",
        alignContent: "flex-end",
        justifyContent: "center",
        columnGap: 22,
        fontFamily: FONTS.plain,
        fontWeight: 800,
        fontSize: Math.min(82, ...sizes),
        lineHeight: 1.15,
        opacity: enters,
        translate: `0 ${(1 - enters) * 18}px`,
        ...edge(7),
      }}
    >
      {caption.words.map((word, place) => {
        const said = frame >= word.from && frame < (caption.words[place + 1]?.from ?? caption.to);
        const grows = interpolate(frame, [word.from, word.from + 3], [1, 1.06], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        });
        return (
          <span key={word.from} style={{ color: said ? SPOKEN_NOW : color, scale: said ? grows : 1 }}>
            {word.text}
          </span>
        );
      })}
    </Text>
  );
};

const Countdown = ({ texts }: { texts: Texts }) => {
  const frame = useCurrentFrame();
  const left = at(texts.countdown, frame);
  if (!left) {
    return null;
  }
  const number = texts.countdown.indexOf(left);
  const isNearTheEnd = texts.countdown.length - number <= 11;
  return (
    <Text
      role="countdown"
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        top: 120,
        textAlign: "center",
        fontFamily: FONTS.plain,
        fontWeight: 800,
        fontSize: 108,
        lineHeight: 1,
        fontVariantNumeric: "tabular-nums",
        color: isNearTheEnd ? SPOKEN_NOW : "#ffffff",
        ...edge(6),
      }}
    >
      {left.text}
    </Text>
  );
};

const Extra = ({ texts }: { texts: Texts }) => {
  const frame = useCurrentFrame();
  const extra = at(texts.extras, frame);
  if (!extra) {
    return null;
  }
  const seen = interpolate(
    frame,
    [extra.from, extra.from + 6, extra.to - 5, extra.to],
    [0, 1, 1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
  );
  return (
    <Text
      role="extra"
      style={{
        position: "absolute",
        left: 110,
        right: 110,
        top: 330,
        textAlign: "center",
        fontFamily: FONTS.plain,
        fontWeight: 800,
        fontSize: 54,
        lineHeight: 1.2,
        color: "#ffe6b4",
        opacity: seen,
        translate: `0 ${(1 - seen) * -14}px`,
        ...edge(5),
      }}
    >
      {extra.text}
    </Text>
  );
};

const LOOK = { ink: "#ffffff", accent: SPOKEN_NOW, paper: "rgba(10, 12, 16, 0.82)", quiet: "#8a94a6" };

const Graphics = ({ texts }: { texts: Texts }) => {
  const item = at(texts.graphics, useCurrentFrame());
  if (!item) {
    return null;
  }
  const top = clearTop(texts, item, { height: graphicHeight(item) }, [330, 560]);
  return <Graphic item={item} look={LOOK} style={{ left: 160, top }} />;
};

export default function Design({ texts }: { texts: Texts }) {
  return (
    <AbsoluteFill>
      <Countdown texts={texts} />
      {texts.note ? (
        <Text
          role="note"
          style={{
            position: "absolute",
            left: 140,
            right: 140,
            top: 250,
            textAlign: "center",
            fontFamily: FONTS.plain,
            fontWeight: 500,
            fontSize: 34,
            lineHeight: 1.2,
            color: "#f0f0f0",
            ...edge(3),
          }}
        >
          {texts.note}
        </Text>
      ) : null}
      <Extra texts={texts} />
      <Graphics texts={texts} />
      <Caption texts={texts} />
    </AbsoluteFill>
  );
}
