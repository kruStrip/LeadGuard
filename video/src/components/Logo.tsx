import React from 'react';
import {Img, staticFile} from 'remotion';
import {palette} from '../theme';

type LogoProps = {
  size?: number;
  radius?: number;
  style?: React.CSSProperties;
};

export const Logo: React.FC<LogoProps> = ({size = 44, radius, style}) => (
  <Img
    src={staticFile('assets/logo.png')}
    style={{
      width: size,
      height: size,
      borderRadius: radius ?? Math.round(size * 0.23),
      display: 'block',
      boxShadow: '0 10px 30px rgba(12, 40, 110, 0.45)',
      ...style,
    }}
  />
);

export const Wordmark: React.FC<{
  size?: number;
  color?: string;
  style?: React.CSSProperties;
}> = ({size = 24, color = palette.text, style}) => (
  <span
    style={{
      fontFamily: 'Inter',
      fontWeight: 700,
      fontSize: size,
      letterSpacing: '-0.03em',
      color,
      lineHeight: 1,
      ...style,
    }}
  >
    LeadGuard
  </span>
);
