import React from "react";
import {Composition} from "remotion";
import {ClipmuseMotion, defaultProps, type ClipmuseProps} from "./ClipmuseMotion";

export const Root: React.FC = () => (
  <Composition
    id="ClipmuseMotion"
    component={ClipmuseMotion}
    durationInFrames={30 * 36}
    fps={30}
    width={1080}
    height={1920}
    defaultProps={defaultProps}
    calculateMetadata={({props}: {props: ClipmuseProps & {durationInFrames?: number}}) => ({
      durationInFrames: props.durationInFrames ?? 30 * 36,
    })}
  />
);
