import { useEffect, useState } from "react";
import { AbsoluteFill, Composition, useDelayRender } from "remotion";
import Design from "texts-design";
import { Checker } from "./Checker";
import { loadFonts } from "./kit/fonts";
import type { Texts } from "./kit/texts";

const PAGE = "texts-page";

const Video = ({ texts }: { texts: Texts }) => {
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
        <Design texts={texts} />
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
    defaultProps={{ texts: NOTHING }}
    calculateMetadata={({ props: { texts } }) => ({
      width: texts.width,
      height: texts.height,
      fps: texts.fps,
      durationInFrames: texts.frames,
    })}
  />
);
