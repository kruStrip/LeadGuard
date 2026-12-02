import React from 'react';
import {palette} from '../theme';
import {rgba} from '../anim';

type BrowserFrameProps = {
  width: number;
  height: number;
  url?: string;
  children: React.ReactNode;
  style?: React.CSSProperties;
  accent?: string;
  chrome?: boolean;
};

/** Dark browser chrome used to present real screenshots and screen capture. */
export const BrowserFrame: React.FC<BrowserFrameProps> = ({
  width,
  height,
  url = 'leadguard.kotelnikova-ek.ru/app',
  children,
  style,
  accent = palette.accent,
  chrome = true,
}) => {
  const bar = chrome ? 46 : 0;
  return (
    <div
      style={{
        width,
        height,
        borderRadius: 16,
        overflow: 'hidden',
        background: '#0b1322',
        border: `1px solid ${rgba('#9db4dd', 0.24)}`,
        boxShadow:
          '0 50px 120px rgba(1, 5, 14, 0.72), 0 0 0 1px rgba(255,255,255,0.03) inset',
        ...style,
      }}
    >
      {chrome ? (
        <div
          style={{
            height: bar,
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            padding: '0 16px',
            background: 'linear-gradient(180deg, #111b2d, #0c1524)',
            borderBottom: `1px solid ${rgba('#9db4dd', 0.12)}`,
          }}
        >
          <div style={{display: 'flex', gap: 7}}>
            {['#ff5f57', '#febc2e', '#28c840'].map((c) => (
              <span
                key={c}
                style={{
                  width: 10,
                  height: 10,
                  borderRadius: 99,
                  background: c,
                  opacity: 0.75,
                }}
              />
            ))}
          </div>
          <div
            style={{
              flex: 1,
              height: 26,
              marginLeft: 10,
              borderRadius: 7,
              background: 'rgba(6, 12, 22, 0.72)',
              border: `1px solid ${rgba('#9db4dd', 0.1)}`,
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              padding: '0 12px',
              maxWidth: 520,
            }}
          >
            <span
              style={{
                width: 6,
                height: 6,
                borderRadius: 99,
                background: palette.green,
                boxShadow: `0 0 8px ${rgba(palette.green, 0.8)}`,
              }}
            />
            <span
              style={{
                fontSize: 11.5,
                color: palette.muted,
                letterSpacing: '0.03em',
                whiteSpace: 'nowrap',
              }}
            >
              {url}
            </span>
          </div>
          <div style={{display: 'flex', gap: 6, marginLeft: 'auto'}}>
            {[0, 1, 2].map((i) => (
              <span
                key={i}
                style={{
                  width: 3,
                  height: 3,
                  borderRadius: 99,
                  background: rgba('#9db4dd', 0.5),
                }}
              />
            ))}
          </div>
        </div>
      ) : null}
      <div
        style={{
          position: 'relative',
          width: '100%',
          height: height - bar,
          overflow: 'hidden',
          background: '#f4f6fb',
        }}
      >
        {children}
        <div
          style={{
            position: 'absolute',
            inset: 0,
            pointerEvents: 'none',
            boxShadow: `0 0 80px ${rgba(accent, 0.08)} inset`,
          }}
        />
      </div>
    </div>
  );
};
