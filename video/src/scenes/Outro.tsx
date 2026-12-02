import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Logo} from '../components/Logo';
import {Words} from '../components/Words';
import {Pill} from '../components/ui';
import {palette} from '../theme';
import {progress, rgba} from '../anim';

export const Outro: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const logoIn = spring({
    frame,
    fps,
    config: {damping: 200, mass: 0.7, stiffness: 70},
    durationInFrames: 40,
  });
  const chips = progress(frame, 330, 26);
  const url = progress(frame, 430, 26);
  const black = progress(frame, duration - 58, 50);

  return (
    <SceneShell
      index="09"
      label="Финал"
      duration={duration}
      accent={palette.green}
      accent2={palette.accent}
      glow={1.1}
      footerRight="LEADGUARD · 2026"
    >
      <AbsoluteFill>
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 76,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
          }}
        >
          <div
            style={{
              position: 'relative',
              width: 190,
              height: 190,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              opacity: logoIn,
              transform: `scale(${0.8 + logoIn * 0.2})`,
            }}
          >
            <div
              style={{
                position: 'absolute',
                inset: -34,
                borderRadius: 999,
                border: `1px solid ${rgba(palette.green, 0.22)}`,
              }}
            />
            <div
              style={{
                position: 'absolute',
                inset: -68,
                borderRadius: 999,
                border: `1px solid ${rgba(palette.accent, 0.14)}`,
              }}
            />
            <Logo size={142} radius={34} />
          </div>

          <div
            style={{
              marginTop: 22,
              fontSize: 64,
              fontWeight: 700,
              letterSpacing: '-0.04em',
              opacity: logoIn,
            }}
          >
            LeadGuard
          </div>
          <div
            style={{
              marginTop: 4,
              fontSize: 13,
              fontWeight: 500,
              letterSpacing: '0.3em',
              color: palette.dim,
              textTransform: 'uppercase',
              opacity: logoIn,
            }}
          >
            контроль доставки заявок
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 430,
            textAlign: 'center',
            fontSize: 58,
            fontWeight: 700,
            letterSpacing: '-0.04em',
            lineHeight: 1.15,
          }}
        >
          <Words text="Надёжность, которую" start={160} stagger={3} />
          <br />
          <Words
            text="можно доказать."
            start={210}
            stagger={3}
            color={palette.green}
          />
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 648,
            display: 'flex',
            justifyContent: 'center',
            gap: 14,
            opacity: chips,
            transform: `translateY(${(1 - chips) * 14}px)`,
          }}
        >
          <Pill tone="accent" dot style={{fontSize: 15, padding: '10px 18px'}}>
            публичный стенд
          </Pill>
          <Pill tone="green" dot style={{fontSize: 15, padding: '10px 18px'}}>
            реальная amoCRM
          </Pill>
          <Pill tone="amber" dot style={{fontSize: 15, padding: '10px 18px'}}>
            измеримые границы
          </Pill>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 726,
            textAlign: 'center',
            opacity: url,
          }}
        >
          <span
            style={{
              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
              fontSize: 19,
              letterSpacing: '0.02em',
              color: rgba(palette.text, 0.72),
            }}
          >
            leadguard.kotelnikova-ek.ru
          </span>
        </div>

        <AbsoluteFill
          style={{
            background: '#000',
            opacity: black,
            pointerEvents: 'none',
          }}
        />
      </AbsoluteFill>
    </SceneShell>
  );
};
