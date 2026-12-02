import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Logo} from '../components/Logo';
import {Words} from '../components/Words';
import {palette} from '../theme';
import {ease, progress, rgba} from '../anim';

export const Intro: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();

  const logoIn = spring({
    frame,
    fps,
    config: {damping: 200, mass: 0.6, stiffness: 90},
    durationInFrames: 34,
  });

  // A single lead travelling to the right and dying out: the story in one line.
  const travel = interpolate(frame, [10, 470], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: ease,
  });
  const trailX = 210 + travel * 1250;
  const trailOpacity =
    progress(frame, 10, 20) * (1 - progress(frame, 380, 90));

  return (
    <SceneShell
      index="00"
      label="Пролог"
      duration={duration}
      accent={palette.accent}
      glow={1.15}
    >
      <AbsoluteFill>
        <div
          style={{
            position: 'absolute',
            top: 26,
            left: 0,
            right: 0,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 26,
            opacity: logoIn,
            transform: `scale(${0.84 + logoIn * 0.16})`,
          }}
        >
          <Logo size={84} radius={20} />
          <div
            style={{
              fontSize: 13,
              fontWeight: 600,
              letterSpacing: '0.34em',
              color: rgba(palette.accentLight, 0.9),
              textTransform: 'uppercase',
            }}
          >
            LeadGuard · Product Demo
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            top: 232,
            left: 0,
            right: 0,
            textAlign: 'center',
            fontFamily: 'Inter',
            fontWeight: 700,
            fontSize: 104,
            lineHeight: 1.08,
            letterSpacing: '-0.045em',
          }}
        >
          <div>
            <Words text="Заявка уходит." start={44} stagger={5} />
          </div>
          <div style={{color: rgba(palette.text, 0.52), marginTop: 6}}>
            <Words text="Ответ приходит не всегда." start={140} stagger={4} />
          </div>
          <div
            style={{
              marginTop: 10,
              color: palette.accentLight,
              textShadow: `0 0 60px ${rgba(palette.accent, 0.55)}`,
            }}
          >
            <Words
              text="Здесь бизнес теряет деньги."
              start={292}
              stagger={5}
            />
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 690,
            height: 40,
            opacity: trailOpacity,
          }}
        >
          <div
            style={{
              position: 'absolute',
              left: 210,
              right: 208,
              top: 20,
              height: 1,
              background: `repeating-linear-gradient(90deg, ${rgba(
                '#9db4dd',
                0.28,
              )} 0 8px, transparent 8px 18px)`,
            }}
          />
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <span
              key={i}
              style={{
                position: 'absolute',
                left: trailX - i * 17,
                top: 15,
                width: i === 0 ? 11 : 7,
                height: i === 0 ? 11 : 7,
                borderRadius: 99,
                background:
                  i === 0 ? palette.accentLight : rgba(palette.accent, 0.5),
                boxShadow:
                  i === 0 ? `0 0 22px ${palette.accentLight}` : 'none',
                opacity: 1 - i * 0.16,
              }}
            />
          ))}
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 760,
            textAlign: 'center',
            opacity: progress(frame, 392, 26),
            transform: `translateY(${(1 - progress(frame, 392, 26)) * 14}px)`,
          }}
        >
          <span
            style={{
              fontSize: 15,
              fontWeight: 500,
              letterSpacing: '0.28em',
              color: palette.dim,
              textTransform: 'uppercase',
            }}
          >
            контроль доставки заявок · измеримо · доказуемо
          </span>
        </div>
      </AbsoluteFill>
    </SceneShell>
  );
};
