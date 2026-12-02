import React from 'react';
import {palette} from '../theme';
import {rgba} from '../anim';

type Tone = 'accent' | 'green' | 'red' | 'amber' | 'muted';

const toneColor: Record<Tone, string> = {
  accent: palette.accentLight,
  green: palette.green,
  red: palette.red,
  amber: palette.amber,
  muted: palette.muted,
};

export const Card: React.FC<{
  children: React.ReactNode;
  style?: React.CSSProperties;
  tone?: Tone;
  glow?: boolean;
}> = ({children, style, tone = 'muted', glow = false}) => (
  <div
    style={{
      background:
        'linear-gradient(180deg, rgba(19, 31, 52, 0.92), rgba(12, 21, 37, 0.92))',
      border: `1px solid ${rgba(toneColor[tone], glow ? 0.42 : 0.16)}`,
      borderRadius: 18,
      boxShadow: glow
        ? `0 30px 70px rgba(2, 7, 18, 0.6), 0 0 42px ${rgba(
            toneColor[tone],
            0.14,
          )}`
        : '0 24px 60px rgba(2, 7, 18, 0.5)',
      ...style,
    }}
  >
    {children}
  </div>
);

export const Pill: React.FC<{
  children: React.ReactNode;
  tone?: Tone;
  style?: React.CSSProperties;
  dot?: boolean;
}> = ({children, tone = 'muted', style, dot = false}) => {
  const color = toneColor[tone];
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 9,
        padding: '8px 14px',
        borderRadius: 999,
        background: rgba(color, 0.12),
        border: `1px solid ${rgba(color, 0.34)}`,
        color,
        fontFamily: 'Inter',
        fontSize: 15,
        fontWeight: 600,
        letterSpacing: '0.02em',
        whiteSpace: 'nowrap',
        ...style,
      }}
    >
      {dot ? (
        <span
          style={{
            width: 7,
            height: 7,
            borderRadius: 99,
            background: color,
            boxShadow: `0 0 10px ${color}`,
          }}
        />
      ) : null}
      {children}
    </span>
  );
};

export const Eyebrow: React.FC<{
  children: React.ReactNode;
  color?: string;
  style?: React.CSSProperties;
}> = ({children, color = palette.muted, style}) => (
  <div
    style={{
      fontSize: 14,
      fontWeight: 600,
      letterSpacing: '0.24em',
      textTransform: 'uppercase',
      color,
      ...style,
    }}
  >
    {children}
  </div>
);

export const IconBadge: React.FC<{
  children: React.ReactNode;
  tone?: Tone;
  size?: number;
  style?: React.CSSProperties;
}> = ({children, tone = 'accent', size = 54, style}) => (
  <div
    style={{
      width: size,
      height: size,
      borderRadius: size * 0.28,
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      background: rgba(toneColor[tone], 0.14),
      border: `1px solid ${rgba(toneColor[tone], 0.3)}`,
      color: toneColor[tone],
      boxShadow: `0 0 30px ${rgba(toneColor[tone], 0.18)}`,
      ...style,
    }}
  >
    {children}
  </div>
);
