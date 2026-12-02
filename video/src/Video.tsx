import React from 'react';
import {
  AbsoluteFill,
  Audio,
  Sequence,
  interpolate,
  staticFile,
  useVideoConfig,
} from 'remotion';
import timeline from './timeline.json';
import {SceneRenderer} from './scenes';
import {palette} from './theme';
import './fonts';

const MUSIC_LEVEL = 0.13;

export const LeadGuardDemo: React.FC = () => {
  const {durationInFrames} = useVideoConfig();

  const musicVolume = (frame: number) => {
    const inLevel = interpolate(frame, [0, 150], [0, MUSIC_LEVEL], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
    const outLevel = interpolate(
      frame,
      [durationInFrames - 200, durationInFrames],
      [MUSIC_LEVEL, 0],
      {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'},
    );
    return Math.min(inLevel, outLevel);
  };

  return (
    <AbsoluteFill style={{backgroundColor: palette.bg}}>
      {timeline.scenes.map((scene) => (
        <Sequence
          key={scene.id}
          from={scene.startFrame}
          durationInFrames={scene.durationInFrames}
          name={scene.id}
        >
          <SceneRenderer id={scene.id} duration={scene.durationInFrames} />
          <Audio
            src={staticFile(scene.audio)}
            volume={(frame) =>
              interpolate(
                frame,
                [0, 6, scene.durationInFrames - 12, scene.durationInFrames],
                [0, 1, 1, 0],
                {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'},
              )
            }
          />
        </Sequence>
      ))}
      <Audio src={staticFile('audio/music.wav')} volume={musicVolume} />
    </AbsoluteFill>
  );
};
