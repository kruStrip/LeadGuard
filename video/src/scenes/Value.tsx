import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Words} from '../components/Words';
import {Card, Eyebrow} from '../components/ui';
import {Icon} from '../components/Icons';
import {Logo} from '../components/Logo';
import {palette} from '../theme';
import {progress, rgba, rise} from '../anim';

const pillars = [
  {
    num: '01',
    title: 'Идемпотентный приём',
    text: 'подпись · окно времени · дедупликация',
    start: 292,
  },
  {
    num: '02',
    title: 'Факты в PostgreSQL',
    text: 'заявка и outbox — одна транзакция',
    start: 438,
  },
  {
    num: '03',
    title: 'Подтверждение сверкой',
    text: '2xx — ещё не доказательство',
    start: 596,
  },
];

const activeIndex = (frame: number) => {
  if (frame >= 596) return 2;
  if (frame >= 438) return 1;
  if (frame >= 292) return 0;
  return -1;
};

export const Value: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();
  const active = activeIndex(frame);
  const ring = interpolate(frame, [0, duration], [0, 120], {
    extrapolateRight: 'clamp',
  });

  return (
    <SceneShell
      index="02"
      label="Ценность"
      duration={duration}
      accent={palette.green}
      accent2={palette.accent}
      glow={1.05}
    >
      <AbsoluteFill>
        <div style={{position: 'absolute', left: 0, top: 12, width: 1080}}>
          <Eyebrow color={rgba(palette.green, 0.9)}>
            LeadGuard · ядро продукта
          </Eyebrow>
          <div
            style={{
              marginTop: 24,
              fontSize: 96,
              fontWeight: 700,
              letterSpacing: '-0.045em',
              lineHeight: 1.02,
            }}
          >
            <div>
              <Words
                text="Доказуемая"
                start={12}
                stagger={4}
                color={palette.green}
              />
            </div>
            <div>
              <Words text="доставка заявок" start={54} stagger={3} />
            </div>
          </div>
          <div
            style={{
              marginTop: 30,
              fontSize: 28,
              lineHeight: 1.4,
              color: palette.muted,
              maxWidth: 720,
              opacity: progress(frame, 120, 26),
              transform: rise(progress(frame, 120, 26), 12),
            }}
          >
            между источниками заявок и CRM: факты зафиксированы, результат
            проверяем
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            right: 0,
            top: 0,
            width: 540,
            height: 410,
            opacity: progress(frame, 40, 28),
          }}
        >
          <div
            style={{
              position: 'absolute',
              left: '50%',
              top: 0,
              transform: 'translateX(-50%)',
              width: 330,
              padding: '14px 20px',
              borderRadius: 14,
              border: `1px solid ${rgba('#9db4dd', 0.18)}`,
              background: 'rgba(15, 25, 41, 0.72)',
              display: 'flex',
              alignItems: 'center',
              gap: 12,
            }}
          >
            <Icon name="source" size={22} color={palette.muted} />
            <span style={{fontSize: 17, color: palette.muted}}>
              источники заявок
            </span>
          </div>

          <div
            style={{
              position: 'absolute',
              left: '50%',
              top: 92,
              transform: 'translateX(-50%)',
              width: 150,
              height: 150,
              borderRadius: 999,
              background: `conic-gradient(from ${ring}deg, ${rgba(
                palette.green,
                0.9,
              )}, ${rgba(palette.accent, 0.35)}, ${rgba(
                palette.green,
                0.9,
              )})`,
              padding: 1.5,
              boxShadow: `0 0 70px ${rgba(palette.green, 0.25)}`,
            }}
          >
            <div
              style={{
                width: '100%',
                height: '100%',
                borderRadius: 999,
                background: '#0a1322',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <Logo size={84} radius={22} />
            </div>
          </div>

          <div
            style={{
              position: 'absolute',
              left: '50%',
              top: 268,
              transform: 'translateX(-50%)',
              width: 330,
              padding: '14px 20px',
              borderRadius: 14,
              border: `1px solid ${rgba('#9db4dd', 0.18)}`,
              background: 'rgba(15, 25, 41, 0.72)',
              display: 'flex',
              alignItems: 'center',
              gap: 12,
              justifyContent: 'center',
            }}
          >
            <Icon name="grid" size={22} color={palette.muted} />
            <span style={{fontSize: 17, color: palette.muted}}>
              CRM · amoCRM
            </span>
          </div>

          {[0, 1, 2].map((i) => {
            const offset = ((frame * 2.2 + i * 45) % 130) / 130;
            return (
              <span
                key={i}
                style={{
                  position: 'absolute',
                  left: '50%',
                  top: 56 + offset * 36,
                  width: 7,
                  height: 7,
                  marginLeft: -3.5,
                  borderRadius: 99,
                  background: palette.green,
                  boxShadow: `0 0 12px ${palette.green}`,
                  opacity: 0.25 + offset * 0.6,
                }}
              />
            );
          })}
          {[0, 1, 2].map((i) => {
            const offset = ((frame * 2.2 + i * 45) % 130) / 130;
            return (
              <span
                key={`b-${i}`}
                style={{
                  position: 'absolute',
                  left: '50%',
                  top: 306 + offset * 34,
                  width: 7,
                  height: 7,
                  marginLeft: -3.5,
                  borderRadius: 99,
                  background: palette.accentLight,
                  boxShadow: `0 0 12px ${palette.accentLight}`,
                  opacity: 0.25 + offset * 0.6,
                }}
              />
            );
          })}
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 512,
            display: 'flex',
            gap: 22,
          }}
        >
          {pillars.map((pillar, i) => {
            const p = progress(frame, pillar.start, 26);
            const isActive = active === i;
            return (
              <Card
                key={pillar.num}
                tone={isActive ? 'green' : 'muted'}
                glow={isActive}
                style={{
                  width: 561,
                  height: 250,
                  padding: '28px 30px',
                  opacity: p,
                  transform: rise(p, 26),
                  background: isActive
                    ? 'linear-gradient(180deg, rgba(20, 48, 48, 0.95), rgba(11, 26, 33, 0.95))'
                    : undefined,
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                  }}
                >
                  <span
                    style={{
                      fontSize: 42,
                      fontWeight: 700,
                      letterSpacing: '-0.04em',
                      color: isActive
                        ? palette.green
                        : rgba(palette.text, 0.18),
                    }}
                  >
                    {pillar.num}
                  </span>
                  <span
                    style={{
                      width: 34,
                      height: 2,
                      background: isActive
                        ? palette.green
                        : rgba('#9db4dd', 0.2),
                    }}
                  />
                </div>
                <div
                  style={{
                    marginTop: 26,
                    fontSize: 30,
                    fontWeight: 600,
                    letterSpacing: '-0.025em',
                  }}
                >
                  {pillar.title}
                </div>
                <div
                  style={{
                    marginTop: 10,
                    fontSize: 18,
                    lineHeight: 1.45,
                    color: isActive ? rgba(palette.text, 0.72) : palette.muted,
                  }}
                >
                  {pillar.text}
                </div>
              </Card>
            );
          })}
        </div>
      </AbsoluteFill>
    </SceneShell>
  );
};
