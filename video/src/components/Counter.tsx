import React from 'react';
import {spring, useCurrentFrame, useVideoConfig} from 'remotion';

type CounterProps = {
  to: number;
  from?: number;
  start?: number;
  duration?: number;
  decimals?: number;
  suffix?: string;
  prefix?: string;
  style?: React.CSSProperties;
};

export const Counter: React.FC<CounterProps> = ({
  to,
  from = 0,
  start = 0,
  duration = 55,
  decimals = 0,
  suffix = '',
  prefix = '',
  style,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const s = spring({
    frame: frame - start,
    fps,
    config: {damping: 200, mass: 0.7, stiffness: 52},
    durationInFrames: duration,
  });
  const value = from + (to - from) * Math.min(1, Math.max(0, s));
  const text =
    decimals > 0
      ? value.toFixed(decimals).replace('.', ',')
      : Math.round(value).toLocaleString('ru-RU').replace(/\u00a0/g, ' ');

  return (
    <span style={{fontVariantNumeric: 'tabular-nums', ...style}}>
      {prefix}
      {text}
      {suffix}
    </span>
  );
};
