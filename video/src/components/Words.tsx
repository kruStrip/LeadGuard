import React from 'react';
import {useCurrentFrame} from 'remotion';
import {progress} from '../anim';

type WordsProps = {
  text: string;
  start?: number;
  stagger?: number;
  duration?: number;
  style?: React.CSSProperties;
  color?: string;
};

/**
 * Word-by-word kinetic reveal with a small rise and de-blur. Purely
 * frame-driven, so it is deterministic in renders.
 */
export const Words: React.FC<WordsProps> = ({
  text,
  start = 0,
  stagger = 3,
  duration = 18,
  style,
  color,
}) => {
  const frame = useCurrentFrame();
  const words = text.split(' ');
  return (
    <span style={{display: 'inline-block', color, ...style}}>
      {words.map((word, i) => {
        const p = progress(frame, start + i * stagger, duration);
        return (
          <span
            key={`${word}-${i}`}
            style={{
              display: 'inline-block',
              opacity: p,
              transform: `translateY(${(1 - p) * 0.32}em)`,
              filter: `blur(${(1 - p) * 7}px)`,
              whiteSpace: 'pre',
            }}
          >
            {word}
            {i < words.length - 1 ? ' ' : ''}
          </span>
        );
      })}
    </span>
  );
};
