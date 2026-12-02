import React from 'react';
import {AbsoluteFill, useCurrentFrame} from 'remotion';
import {palette} from '../theme';
import {rgba} from '../anim';

type BackdropProps = {
  accent?: string;
  accent2?: string;
  grid?: boolean;
  glow?: number;
};

/**
 * Shared cinematic backdrop: deep navy, slow drifting light, a fine blueprint
 * grid and a soft vignette. Every scene reuses it so cuts feel continuous.
 */
export const Backdrop: React.FC<BackdropProps> = ({
  accent = palette.accent,
  accent2 = palette.cyan,
  grid = true,
  glow = 1,
}) => {
  const frame = useCurrentFrame();
  const x1 = Math.sin(frame / 210) * 70;
  const y1 = Math.cos(frame / 260) * 40;
  const x2 = Math.cos(frame / 300) * 90;
  const y2 = Math.sin(frame / 240) * 50;

  return (
    <AbsoluteFill style={{backgroundColor: palette.bg, overflow: 'hidden'}}>
      <AbsoluteFill
        style={{
          background: `radial-gradient(1200px 800px at 18% 8%, ${rgba(
            accent,
            0.16 * glow,
          )} 0%, transparent 62%)`,
        }}
      />
      <AbsoluteFill
        style={{
          background: `radial-gradient(1000px 700px at 88% 92%, ${rgba(
            accent2,
            0.1 * glow,
          )} 0%, transparent 60%)`,
        }}
      />
      <div
        style={{
          position: 'absolute',
          width: 900,
          height: 900,
          left: -180 + x1,
          top: -420 + y1,
          borderRadius: 999,
          background: `radial-gradient(circle, ${rgba(accent, 0.2)}, transparent 65%)`,
          filter: 'blur(90px)',
        }}
      />
      <div
        style={{
          position: 'absolute',
          width: 760,
          height: 760,
          right: -220 + x2,
          bottom: -380 + y2,
          borderRadius: 999,
          background: `radial-gradient(circle, ${rgba(accent2, 0.14)}, transparent 68%)`,
          filter: 'blur(100px)',
        }}
      />
      {grid ? (
        <AbsoluteFill
          style={{
            backgroundImage: `linear-gradient(${rgba(
              '#9db4dd',
              0.055,
            )} 1px, transparent 1px), linear-gradient(90deg, ${rgba(
              '#9db4dd',
              0.055,
            )} 1px, transparent 1px)`,
            backgroundSize: '80px 80px',
            maskImage:
              'radial-gradient(ellipse 85% 75% at 50% 42%, black 25%, transparent 100%)',
            WebkitMaskImage:
              'radial-gradient(ellipse 85% 75% at 50% 42%, black 25%, transparent 100%)',
          }}
        />
      ) : null}
      <AbsoluteFill
        style={{
          background:
            'radial-gradient(ellipse 100% 90% at 50% 45%, transparent 48%, rgba(2,5,11,0.72) 100%)',
        }}
      />
      <div
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          right: 0,
          height: 1,
          background: `linear-gradient(90deg, transparent, ${rgba(
            accent,
            0.55,
          )}, transparent)`,
          opacity: 0.6,
        }}
      />
    </AbsoluteFill>
  );
};
