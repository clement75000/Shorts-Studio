import { type ComponentType, useEffect, useState } from "react";
import { AbsoluteFill, Composition, useDelayRender } from "remotion";
import Design from "texts-design";
import { Checker } from "./Checker";
import { loadFonts } from "./kit/fonts";
import type { Look, Texts } from "./kit/texts";

type Props = { texts: Texts; look: Look };

const PAGE = "texts-page";

const Page = Design as ComponentType<Props>;

const Video = ({ texts, look }: Props) => {
  const { delayRender, continueRender, cancelRender } = useDelayRender();
  const [waits] = useState(() => delayRender("Loading the fonts"));
  const [isReady, setReady] = useState(false);
  useEffect(() => {
    loadFonts().then(
      () => setReady(true),
      (error) => cancelRender(error),
    );
  }, [cancelRender]);
  useEffect(() => {
    if (isReady) {
      continueRender(waits); // the design is on the page now
    }
  }, [isReady, continueRender, waits]);
  if (!isReady) {
    return null;
  }
  return (
    <>
      <AbsoluteFill id={PAGE}>
        <Page texts={texts} look={look} />
      </AbsoluteFill>
      <Checker page={PAGE} texts={texts} />
    </>
  );
};

const NOTHING: Texts = {
  width: 1080,
  height: 1920,
  fps: 24,
  frames: 24,
  captions: [],
  countdown: [],
  note: "",
  extras: [],
  graphics: [],
  shots: [],
  faces: [],
  things: [],
};

export const Root = () => (
  <Composition
    id="texts"
    component={Video}
    width={NOTHING.width}
    height={NOTHING.height}
    fps={NOTHING.fps}
    durationInFrames={NOTHING.frames}
    defaultProps={{ texts: NOTHING, look: {} }}
    calculateMetadata={({ props: { texts } }) => ({
      width: texts.width,
      height: texts.height,
      fps: texts.fps,
      durationInFrames: texts.frames,
    })}
  />
);
