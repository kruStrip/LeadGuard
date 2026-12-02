import React from 'react';
import {AbsoluteFill, useCurrentFrame} from 'remotion';
import {Backdrop} from './Backdrop';
import {Logo, Wordmark} from './Logo';
import {palette} from '../theme';
import {progress, rgba} from '../anim';

type SceneShellProps = {
  index: string;
  label: string;
  duration: number;
  accent?: string;
  accent2?: string;
  children: React.ReactNode;
  footerRight?: string;
  glow?: number;
};

/**
 * Consistent frame for every scene: slim header with the section number,
 * generous canvas, quiet footer, and a soft dip-to-dark transition.
 */
export const SceneShell: React.FC<SceneShellProps> = ({
  index,
  label,
  duration,
  accent = palette.accent,
  accent2 = palette.cyan,
  children,
  footerRight = 'LEADGUARD · 2026',
  glow = 1,
}) => {
  const frame = useCurrentFrame();
  const inP = progress(frame, 0, 16);
  const outP = progress(frame, duration - 15, 15);
  const opacity = Math.max(0, Math.min(inP, 1 - outP));
  const shift = (1 - inP) * 22 + outP * 12;

  return (
    <AbsoluteFill style={{fontFamily: 'Inter', color: palette.text}}>
      <Backdrop accent={accent} accent2={accent2} glow={glow} />
      <AbsoluteFill style={{opacity, transform: `translateY(${shift}px)`}}>
        <div
          style={{
            position: 'absolute',
            inset: 0,
            padding: '50px 88px 36px',
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          <header
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              height: 42,
              flex: 'none',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', gap: 16}}>
              <Logo size={34} />
              <div
                style={{
                  width: 1,
                  height: 22,
                  background: rgba('#9db4dd', 0.22),
                }}
              />
              <span
                style={{
                  fontFamily: 'Inter',
                  fontSize: 13,
                  fontWeight: 600,
                  letterSpacing: '0.26em',
                  color: rgba(accent, 0.95),
                }}
              >
                {index}
              </span>
              <span
                style={{
                  fontSize: 13,
                  fontWeight: 500,
                  letterSpacing: '0.24em',
                  color: palette.muted,
                  textTransform: 'uppercase',
                }}
              >
                {label}
              </span>
            </div>
            <div style={{display: 'flex', alignItems: 'center', gap: 10}}>
              <span
                style={{
                  width: 6,
                  height: 6,
                  borderRadius: 99,
                  background: palette.green,
                  boxShadow: `0 0 12px ${palette.green}`,
                }}
              />
              <span
                style={{
                  fontSize: 12,
                  fontWeight: 500,
                  letterSpacing: '0.22em',
                  color: palette.dim,
                }}
              >
                PRODUCT DEMO / 2026
              </span>
            </div>
          </header>

          <main style={{flex: 1, position: 'relative', marginTop: 26}}>
            {children}
          </main>

          <footer
            style={{
              flex: 'none',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              borderTop: `1px solid ${rgba('#9db4dd', 0.1)}`,
              paddingTop: 13,
              height: 38,
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', gap: 10}}>
              <Wordmark size={13} color={rgba(palette.text, 0.65)} />
              <span
                style={{
                  fontSize: 12,
                  letterSpacing: '0.08em',
                  color: palette.dim,
                }}
              >
                контроль доставки заявок
              </span>
            </div>
            <span
              style={{
                fontSize: 11,
                fontWeight: 500,
                letterSpacing: '0.22em',
                color: rgba(palette.dim, 0.9),
              }}
            >
              {footerRight}
            </span>
          </footer>
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
