import React from 'react';
import {AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Words} from '../components/Words';
import {BrowserFrame} from '../components/BrowserFrame';
import {Card, Pill} from '../components/ui';
import {Counter} from '../components/Counter';
import {palette} from '../theme';
import {ease, progress, rgba, rise} from '../anim';

const kpis = [
  {value: 394, label: 'заявки', tone: 'accent' as const, at: 240},
  {value: 306, label: 'доставлено', tone: 'green' as const, at: 430},
  {value: 22, label: 'ошибки', tone: 'red' as const, at: 570},
  {value: 56, label: 'неизвестно', tone: 'amber' as const, at: 680},
];

const toneColor = {
  accent: palette.text,
  green: palette.green,
  red: palette.red,
  amber: palette.amber,
};

const SIZE = 190;
const STROKE = 16;
const R = (SIZE - STROKE) / 2;
const C = 2 * Math.PI * R;

export const Bi: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();
  const shot = progress(frame, 60, 28);
  const rate = progress(frame, 760, 28);
  const donut = interpolate(frame, [790, 900], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: ease,
  });
  const zoom = interpolate(frame, [0, duration], [1.02, 1.07], {
    extrapolateRight: 'clamp',
  });

  return (
    <SceneShell
      index="08"
      label="BI и метрики"
      duration={duration}
      accent={palette.green}
      accent2={palette.accent}
      glow={1}
    >
      <AbsoluteFill>
        <div
          style={{
            display: 'flex',
            alignItems: 'flex-start',
            justifyContent: 'space-between',
          }}
        >
          <h2
            style={{
              margin: 0,
              fontSize: 54,
              fontWeight: 700,
              letterSpacing: '-0.04em',
              lineHeight: 1.04,
            }}
          >
            <Words text="Картина," start={8} stagger={3} />{' '}
            <Words
              text="которой можно верить"
              start={24}
              stagger={3}
              color={palette.green}
            />
          </h2>
          <Pill tone="green" style={{marginTop: 8, fontSize: 13}}>
            DATALENS · 02.12.2026
          </Pill>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            top: 118,
            width: 700,
            display: 'flex',
            flexWrap: 'wrap',
            gap: 18,
          }}
        >
          {kpis.map((kpi) => {
            const p = progress(frame, kpi.at - 60, 24);
            return (
              <Card
                key={kpi.label}
                tone={kpi.tone}
                style={{
                  width: 341,
                  height: 160,
                  padding: '22px 26px',
                  opacity: p,
                  transform: rise(p, 22),
                }}
              >
                <div
                  style={{
                    fontSize: 12,
                    letterSpacing: '0.2em',
                    color: palette.dim,
                    textTransform: 'uppercase',
                  }}
                >
                  {kpi.label}
                </div>
                <Counter
                  to={kpi.value}
                  start={kpi.at}
                  duration={48}
                  style={{
                    display: 'block',
                    marginTop: 14,
                    fontSize: 58,
                    fontWeight: 700,
                    letterSpacing: '-0.045em',
                    lineHeight: 1,
                    color: toneColor[kpi.tone],
                  }}
                />
              </Card>
            );
          })}
        </div>

        <Card
          tone="green"
          glow
          style={{
            position: 'absolute',
            left: 0,
            top: 478,
            width: 700,
            height: 336,
            padding: '28px 32px',
            opacity: rate,
            transform: rise(rate, 24),
          }}
        >
          <div
            style={{
              fontSize: 12,
              letterSpacing: '0.2em',
              color: palette.dim,
              textTransform: 'uppercase',
            }}
          >
            delivery rate · подтверждено
          </div>
          <div
            style={{
              marginTop: 18,
              display: 'flex',
              alignItems: 'center',
              gap: 34,
            }}
          >
            <div style={{position: 'relative', width: SIZE, height: SIZE}}>
              <svg width={SIZE} height={SIZE} style={{transform: 'rotate(-90deg)'}}>
                <circle
                  cx={SIZE / 2}
                  cy={SIZE / 2}
                  r={R}
                  fill="none"
                  stroke={rgba('#9db4dd', 0.14)}
                  strokeWidth={STROKE}
                />
                <circle
                  cx={SIZE / 2}
                  cy={SIZE / 2}
                  r={R}
                  fill="none"
                  stroke={palette.green}
                  strokeWidth={STROKE}
                  strokeLinecap="round"
                  strokeDasharray={C}
                  strokeDashoffset={C * (1 - 0.777 * donut)}
                  style={{filter: `drop-shadow(0 0 10px ${rgba(palette.green, 0.5)})`}}
                />
              </svg>
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  flexDirection: 'column',
                }}
              >
                <Counter
                  to={77.7}
                  start={790}
                  decimals={1}
                  suffix="%"
                  duration={48}
                  style={{
                    fontSize: 46,
                    fontWeight: 700,
                    letterSpacing: '-0.04em',
                    color: palette.text,
                    lineHeight: 1,
                  }}
                />
              </div>
            </div>
            <div style={{flex: 1}}>
              <div style={{fontSize: 25, fontWeight: 600, lineHeight: 1.35}}>
                306 из 394 заявок
                <br />
                подтверждены сверкой
              </div>
              <div
                style={{
                  marginTop: 14,
                  fontSize: 16,
                  lineHeight: 1.5,
                  color: palette.muted,
                }}
              >
                P95 доставки — 175 с. В расчёт идут только подтверждённые
                факты, а не коды ответов.
              </div>
              <div
                style={{
                  marginTop: 20,
                  height: 6,
                  borderRadius: 99,
                  background: rgba('#9db4dd', 0.14),
                  overflow: 'hidden',
                }}
              >
                <div
                  style={{
                    width: `${77.7 * donut}%`,
                    height: '100%',
                    borderRadius: 99,
                    background: `linear-gradient(90deg, ${palette.green}, ${palette.cyan})`,
                  }}
                />
              </div>
            </div>
          </div>
        </Card>

        <div
          style={{
            position: 'absolute',
            right: 0,
            top: 118,
            width: 940,
            opacity: shot,
            transform: rise(shot, 24),
          }}
        >
          <BrowserFrame
            width={940}
            height={488}
            url="datalens.yandex.ru · LeadGuard BI"
          >
            <div style={{position: 'absolute', inset: 0, overflow: 'hidden'}}>
              <Img
                src={staticFile('assets/datalens.png')}
                style={{
                  width: '100%',
                  height: '100%',
                  objectFit: 'cover',
                  objectPosition: '0% 42%',
                  transform: `scale(${zoom})`,
                  transformOrigin: '0% 50%',
                }}
              />
            </div>
          </BrowserFrame>

          <Card
            tone="muted"
            style={{
              marginTop: 18,
              height: 188,
              padding: '22px 26px',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
            }}
          >
            {[
              ['снимок', '02.12.2026 · 08:32 UTC'],
              ['период', '02.11 — 02.12.2026'],
              ['под риском', '162 800 ₽'],
            ].map(([label, value], i) => (
              <div
                key={label}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  borderTop:
                    i === 0 ? 'none' : `1px solid ${rgba('#9db4dd', 0.1)}`,
                  paddingTop: i === 0 ? 0 : 11,
                  paddingBottom: i === 2 ? 0 : 11,
                }}
              >
                <span
                  style={{
                    fontSize: 12,
                    letterSpacing: '0.18em',
                    color: palette.dim,
                    textTransform: 'uppercase',
                  }}
                >
                  {label}
                </span>
                <span
                  style={{
                    fontSize: 17,
                    color:
                      i === 2 ? palette.amber : rgba(palette.text, 0.85),
                    fontFamily:
                      i === 1
                        ? 'ui-monospace, SFMono-Regular, Menlo, monospace'
                        : 'Inter',
                  }}
                >
                  {value}
                </span>
              </div>
            ))}
          </Card>
        </div>
      </AbsoluteFill>
    </SceneShell>
  );
};
