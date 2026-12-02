import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Words} from '../components/Words';
import {Card, Pill} from '../components/ui';
import {Icon} from '../components/Icons';
import {palette} from '../theme';
import {ease, progress, rgba, rise} from '../anim';

const centers = [128, 418, 708, 998, 1288, 1600];
const trackY = 240;

const stations = [
  {
    title: 'Источник',
    sub: 'подписанный webhook',
    icon: 'source' as const,
    at: 50,
  },
  {
    title: 'Ingest',
    sub: 'HMAC · окно · дедуп',
    icon: 'shield' as const,
    at: 300,
  },
  {
    title: 'PostgreSQL',
    sub: 'заявка + outbox',
    icon: 'database' as const,
    at: 520,
  },
  {
    title: 'Publisher',
    sub: 'доставка в очередь',
    icon: 'send' as const,
    at: 860,
  },
  {
    title: 'amoCRM',
    sub: 'сделка + note',
    icon: 'grid' as const,
    at: 1050,
  },
  {
    title: 'Сверка',
    sub: 'GET · подтверждение',
    icon: 'search' as const,
    at: 1290,
  },
];

const segments = [
  [180, 300, 0, 1],
  [420, 520, 1, 2],
  [760, 860, 2, 3],
  [950, 1050, 3, 4],
  [1180, 1290, 4, 5],
];

const packetX = (frame: number) => {
  for (const [from, to, a, b] of segments) {
    if (frame >= from && frame < to) {
      const t = interpolate(frame, [from, to], [0, 1], {
        easing: ease,
        extrapolateLeft: 'clamp',
        extrapolateRight: 'clamp',
      });
      return centers[a] + (centers[b] - centers[a]) * t;
    }
  }
  if (frame < segments[0][0]) return centers[0];
  return centers[5];
};

const statusFor = (frame: number) => {
  if (frame >= 1395) return {label: 'доставлено', tone: 'green' as const};
  if (frame >= 1290) return {label: 'сверка', tone: 'accent' as const};
  if (frame >= 1050) return {label: 'доставка в CRM', tone: 'accent' as const};
  if (frame >= 860) return {label: 'в очереди', tone: 'amber' as const};
  if (frame >= 520) return {label: 'зафиксировано', tone: 'accent' as const};
  return {label: 'принято', tone: 'accent' as const};
};

export const Flow: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();
  const status = statusFor(frame);
  const x = packetX(frame);
  const showPacket = frame >= 170 && frame <= 1305;
  const delivered = progress(frame, 1395, 26);
  const tx = progress(frame, 610, 26);

  return (
    <SceneShell
      index="03"
      label="Путь заявки"
      duration={duration}
      accent={palette.accent}
      accent2={palette.green}
      glow={1.05}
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
              fontSize: 56,
              fontWeight: 700,
              letterSpacing: '-0.04em',
              lineHeight: 1.04,
            }}
          >
            <Words text="Путь заявки" start={8} stagger={4} />{' '}
            <Words
              text="прозрачен"
              start={30}
              stagger={4}
              color={palette.accentLight}
            />
          </h2>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 14,
              marginTop: 6,
            }}
          >
            <span style={{fontSize: 13, color: palette.dim, letterSpacing: '0.16em'}}>
              СТАТУС
            </span>
            <Pill tone={status.tone} dot style={{minWidth: 210, justifyContent: 'center'}}>
              {status.label}
            </Pill>
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 112,
            height: 340,
            opacity: progress(frame, 20, 24),
          }}
        >
          <div
            style={{
              position: 'absolute',
              left: 60,
              right: 40,
              top: trackY - 1,
              height: 2,
              background: rgba('#9db4dd', 0.14),
              borderRadius: 2,
            }}
          />
          <div
            style={{
              position: 'absolute',
              left: 60,
              top: trackY - 1,
              width: Math.max(0, x - 60),
              height: 2,
              borderRadius: 2,
              background: `linear-gradient(90deg, ${rgba(
                palette.accent,
                0.35,
              )}, ${palette.accentLight})`,
              boxShadow: `0 0 18px ${rgba(palette.accent, 0.45)}`,
            }}
          />

          {stations.map((station, i) => {
            const reached = frame >= station.at;
            const done = frame >= station.at + 26;
            const active = reached && !done;
            const color = done
              ? palette.green
              : active
                ? palette.accentLight
                : rgba('#9db4dd', 0.42);
            return (
              <div
                key={station.title}
                style={{
                  position: 'absolute',
                  left: centers[i] - 130,
                  top: trackY - 48,
                  width: 260,
                  textAlign: 'center',
                }}
              >
                <div
                  style={{
                    margin: '0 auto',
                    width: 96,
                    height: 96,
                    borderRadius: 99,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    background: done
                      ? rgba(palette.green, 0.16)
                      : active
                        ? rgba(palette.accent, 0.18)
                        : 'rgba(10, 18, 32, 0.95)',
                    border: `1.5px solid ${rgba(color, done || active ? 0.75 : 0.22)}`,
                    boxShadow:
                      active || done
                        ? `0 0 38px ${rgba(color, 0.28)}`
                        : 'none',
                    transform: `scale(${active ? 1.06 : 1})`,
                  }}
                >
                  {done ? (
                    <Icon name="check" size={38} color={palette.green} strokeWidth={2.1} />
                  ) : (
                    <Icon
                      name={station.icon}
                      size={36}
                      color={color}
                      strokeWidth={1.6}
                    />
                  )}
                </div>
                <div
                  style={{
                    marginTop: 20,
                    fontSize: 26,
                    fontWeight: 600,
                    letterSpacing: '-0.02em',
                    color:
                      done || active ? palette.text : rgba(palette.text, 0.5),
                  }}
                >
                  {station.title}
                </div>
                <div
                  style={{
                    marginTop: 6,
                    fontSize: 17,
                    color: done || active ? palette.muted : rgba(palette.muted, 0.5),
                    letterSpacing: '0.01em',
                  }}
                >
                  {station.sub}
                </div>
              </div>
            );
          })}

          {showPacket
            ? [0, 1, 2, 3, 4, 5, 6].map((i) => (
                <span
                  key={i}
                  style={{
                    position: 'absolute',
                    left: x - i * 13,
                    top: trackY - (i === 0 ? 8 : 4.5),
                    width: i === 0 ? 16 : 9,
                    height: i === 0 ? 16 : 9,
                    marginLeft: i === 0 ? -8 : -4.5,
                    borderRadius: 99,
                    background: i === 0 ? '#ffffff' : palette.accentLight,
                    boxShadow:
                      i === 0
                        ? `0 0 26px ${palette.accentLight}`
                        : `0 0 10px ${rgba(palette.accentLight, 0.6)}`,
                    opacity: 1 - i * 0.13,
                  }}
                />
              ))
            : null}
        </div>

        <Card
          tone="accent"
          style={{
            position: 'absolute',
            left: 40,
            top: 560,
            width: 640,
            height: 150,
            padding: '24px 28px',
            opacity: tx,
            transform: rise(tx, 24),
          }}
        >
          <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
            <Icon name="database" size={22} color={palette.accentLight} />
            <span style={{fontSize: 20, fontWeight: 600}}>
              Одна транзакция
            </span>
            <Pill tone="accent" style={{marginLeft: 'auto', fontSize: 13}}>
              atomic commit
            </Pill>
          </div>
          <div
            style={{
              marginTop: 18,
              display: 'flex',
              gap: 14,
              alignItems: 'stretch',
            }}
          >
            {['заявка', 'outbox'].map((name) => (
              <div
                key={name}
                style={{
                  flex: 1,
                  borderRadius: 10,
                  border: `1px solid ${rgba(palette.green, 0.35)}`,
                  background: rgba(palette.green, 0.08),
                  padding: '12px 16px',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 10,
                }}
              >
                <Icon name="check" size={17} color={palette.green} strokeWidth={2.2} />
                <span
                  style={{
                    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
                    fontSize: 17,
                    color: rgba(palette.text, 0.82),
                  }}
                >
                  {name}
                </span>
              </div>
            ))}
          </div>
        </Card>

        <Card
          tone="green"
          glow
          style={{
            position: 'absolute',
            right: 40,
            top: 560,
            width: 640,
            height: 150,
            padding: '24px 30px',
            opacity: delivered,
            transform: rise(delivered, 26),
          }}
        >
          <div style={{display: 'flex', alignItems: 'center', gap: 18}}>
            <div
              style={{
                width: 62,
                height: 62,
                borderRadius: 99,
                background: rgba(palette.green, 0.16),
                border: `1px solid ${rgba(palette.green, 0.5)}`,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: palette.green,
                boxShadow: `0 0 34px ${rgba(palette.green, 0.3)}`,
              }}
            >
              <Icon name="check" size={30} strokeWidth={2.2} />
            </div>
            <div>
              <div
                style={{
                  fontSize: 13,
                  letterSpacing: '0.2em',
                  color: palette.dim,
                  textTransform: 'uppercase',
                }}
              >
                статус заявки
              </div>
              <div
                style={{
                  fontSize: 38,
                  fontWeight: 700,
                  letterSpacing: '-0.03em',
                  color: palette.green,
                  lineHeight: 1.15,
                }}
              >
                ДОСТАВЛЕНО
              </div>
              <div style={{fontSize: 17, color: palette.muted, marginTop: 2}}>
                подтверждено сверкой сделки и note
              </div>
            </div>
          </div>
        </Card>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: 764,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            opacity: progress(frame, 320, 30),
          }}
        >
          {[
            ['HMAC-SHA256', 'подпись запроса'],
            ['event_id', 'защита от дублей'],
            ['GET deal + note', 'доказательство доставки'],
          ].map(([value, caption]) => (
            <div
              key={value}
              style={{
                display: 'flex',
                alignItems: 'baseline',
                gap: 12,
              }}
            >
              <span
                style={{
                  fontFamily:
                    'ui-monospace, SFMono-Regular, Menlo, monospace',
                  fontSize: 17,
                  color: palette.accentLight,
                }}
              >
                {value}
              </span>
              <span style={{fontSize: 15, color: palette.dim}}>
                {caption}
              </span>
            </div>
          ))}
        </div>
      </AbsoluteFill>
    </SceneShell>
  );
};
