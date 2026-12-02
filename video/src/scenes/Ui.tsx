import React from 'react';
import {
  AbsoluteFill,
  Img,
  OffthreadVideo,
  interpolate,
  staticFile,
  useCurrentFrame,
} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Words} from '../components/Words';
import {BrowserFrame} from '../components/BrowserFrame';
import {Counter} from '../components/Counter';
import {Pill} from '../components/ui';
import {palette} from '../theme';
import {ease, progress, rgba} from '../anim';

const phases = [
  {at: 0, tag: '01 · Обзор', note: 'очередь · доставка · инциденты'},
  {at: 410, tag: '02 · Карточка заявки', note: 'trace · попытки · аудит'},
  {at: 740, tag: '03 · Аналитика', note: 'период · динамика · ошибки'},
];

export const Ui: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();

  const videoOpacity = 1 - progress(frame, 400, 22);
  const leadOpacity =
    progress(frame, 396, 22) * (1 - progress(frame, 742, 22));
  const dashOpacity = progress(frame, 738, 22);
  const kpi = progress(frame, 790, 26);

  const leadScale = interpolate(frame, [400, 760], [1.02, 1.11], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: ease,
  });
  const dashScale = interpolate(frame, [740, 1020], [1.02, 1.1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: ease,
  });

  const phase = [...phases].reverse().find((p) => frame >= p.at) ?? phases[0];

  return (
    <SceneShell
      index="05"
      label="Интерфейс"
      duration={duration}
      accent={palette.accent}
      accent2={palette.cyan}
      glow={1.08}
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
            <Words text="Всё видно." start={8} stagger={4} />{' '}
            <Words
              text="Всё доказуемо."
              start={34}
              stagger={4}
              color={palette.accentLight}
            />
          </h2>
          <div style={{display: 'flex', alignItems: 'center', gap: 12}}>
            <Pill tone="green" dot style={{fontSize: 13}}>
              REAL UI · 7 ДНЕЙ
            </Pill>
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            top: 88,
            left: 0,
            right: 0,
            display: 'flex',
            justifyContent: 'center',
            opacity: progress(frame, 22, 26),
          }}
        >
          <BrowserFrame width={1450} height={672}>
            <div style={{position: 'absolute', inset: 0, background: '#f4f6fb'}}>
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  opacity: videoOpacity,
                }}
              >
                <OffthreadVideo
                  src={staticFile('assets/panel.mp4')}
                  muted
                  style={{
                    width: '100%',
                    height: '100%',
                    objectFit: 'cover',
                    objectPosition: '50% 0%',
                  }}
                />
              </div>

              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  opacity: leadOpacity,
                  overflow: 'hidden',
                }}
              >
                <Img
                  src={staticFile('assets/lead.png')}
                  style={{
                    width: '100%',
                    height: '100%',
                    objectFit: 'cover',
                    transform: `scale(${leadScale})`,
                    transformOrigin: '62% 32%',
                  }}
                />
              </div>

              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  opacity: dashOpacity,
                  overflow: 'hidden',
                }}
              >
                <Img
                  src={staticFile('assets/dashboard.png')}
                  style={{
                    width: '100%',
                    height: '100%',
                    objectFit: 'cover',
                    transform: `scale(${dashScale})`,
                    transformOrigin: '55% 30%',
                  }}
                />
              </div>

              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  background:
                    'linear-gradient(180deg, rgba(3,8,17,0.42) 0%, transparent 22%)',
                }}
              />
              <div
                style={{
                  position: 'absolute',
                  top: 16,
                  left: 18,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 10,
                  padding: '8px 14px',
                  borderRadius: 9,
                  background: 'rgba(7, 12, 22, 0.78)',
                  border: `1px solid ${rgba('#9db4dd', 0.22)}`,
                  backdropFilter: 'blur(10px)',
                }}
              >
                <span
                  style={{
                    width: 6,
                    height: 6,
                    borderRadius: 99,
                    background: palette.green,
                    boxShadow: `0 0 8px ${palette.green}`,
                  }}
                />
                <span
                  style={{
                    fontSize: 13,
                    fontWeight: 600,
                    color: palette.text,
                    letterSpacing: '0.04em',
                  }}
                >
                  {phase.tag}
                </span>
                <span style={{fontSize: 12, color: palette.muted}}>
                  {phase.note}
                </span>
              </div>
            </div>
          </BrowserFrame>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: 6,
            display: 'flex',
            alignItems: 'center',
            gap: 38,
            opacity: kpi,
            transform: `translateY(${(1 - kpi) * 14}px)`,
          }}
        >
          {[
            {value: 88, suffix: '', label: 'заявок за 7 дней'},
            {value: 68, suffix: '', label: 'доставлено'},
            {value: 77.3, suffix: '%', label: 'delivery rate', decimals: 1},
          ].map((item) => (
            <div
              key={item.label}
              style={{display: 'flex', alignItems: 'baseline', gap: 12}}
            >
              <Counter
                to={item.value}
                start={800}
                decimals={item.decimals ?? 0}
                duration={48}
                suffix={item.suffix}
                style={{
                  fontSize: 38,
                  fontWeight: 700,
                  letterSpacing: '-0.03em',
                  color: palette.text,
                }}
              />
              <span style={{fontSize: 15, color: palette.muted}}>
                {item.label}
              </span>
            </div>
          ))}
          <div style={{marginLeft: 'auto', display: 'flex', gap: 10}}>
            <Pill tone="green" style={{fontSize: 12}}>
              попытки
            </Pill>
            <Pill tone="accent" style={{fontSize: 12}}>
              trace
            </Pill>
            <Pill tone="amber" style={{fontSize: 12}}>
              инцидент
            </Pill>
          </div>
        </div>
      </AbsoluteFill>
    </SceneShell>
  );
};
