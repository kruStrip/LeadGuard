import {Easing, interpolate, useCurrentFrame} from 'remotion';

export const ease = Easing.bezier(0.22, 1, 0.36, 1);
export const easeInOut = Easing.bezier(0.65, 0, 0.35, 1);

export const clamp01 = (value: number) => Math.min(1, Math.max(0, value));

/** 0 → 1 over `duration` frames, starting at `start`. */
export const progress = (
  frame: number,
  start: number,
  duration = 22,
  easing: (t: number) => number = ease,
) =>
  interpolate(frame, [start, start + duration], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing,
  });

/** Hook shortcut for the current frame. */
export const useProgress = (start: number, duration = 22, easing = ease) => {
  const frame = useCurrentFrame();
  return progress(frame, start, duration, easing);
};

/** Fade in at `inAt`, fade out at `outAt`. */
export const useWindow = (inAt: number, outAt: number, fade = 16) => {
  const frame = useCurrentFrame();
  const a = progress(frame, inAt, fade);
  const b = 1 - progress(frame, outAt, fade);
  return Math.min(a, b);
};

export const rise = (value: number, distance = 28) =>
  `translateY(${(1 - value) * distance}px)`;

export const blur = (value: number, amount = 10) =>
  `blur(${(1 - value) * amount}px)`;

export const rgba = (hex: string, alpha: number) => {
  const clean = hex.replace('#', '');
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
};

export const pad = (value: number) => String(value).padStart(2, '0');
