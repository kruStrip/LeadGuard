import React from 'react';
import {AbsoluteFill, useCurrentFrame} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Words} from '../components/Words';
import {Card, Pill, IconBadge} from '../components/ui';
import {Icon} from '../components/Icons';
import {palette} from '../theme';
import {progress, rgba, rise} from '../anim';

const failures = [
  {
    icon: 'clock' as const,
    title: 'Таймаут после создания',
    line: 'CRM уже создала сделку',
    status: 'ответ не получен',
    tone: 'red' as const,
  },
  {
    icon: 'key' as const,
    title: 'Просроченный токен',
    line: 'доступ к API потерян',
    status: 'запрос отклонён',
    tone: 'amber' as const,
  },
  {
    icon: 'plug' as const,
    title: 'Ошибка интеграции',
    line: 'соединение оборвалось',
    status: 'результат неизвестен',
    tone: 'red' as const,
  },
];

export const Problem: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();
  const panel = progress(frame, 500, 26);
  const leftState = progress(frame, 565, 22);
  const rightState = progress(frame, 690, 22);
  const dup = progress(frame, 800, 20);
  const report = progress(frame, 930, 20);

  return (
    <SceneShell
      index="01"
      label="Проблема"
      duration={duration}
      accent={palette.red}
      accent2={palette.amber}
      glow={0.9}
    >
      <AbsoluteFill>
        <h2
          style={{
            margin: 0,
            fontSize: 62,
            fontWeight: 700,
            letterSpacing: '-0.035em',
            lineHeight: 1.04,
            color: palette.text,
          }}
        >
          <Words text="Заявка теряется" start={14} stagger={4} />
          <br />
          <Words
            text="между системами"
            start={40}
            stagger={4}
            color={rgba(palette.red, 0.95)}
          />
        </h2>

        <div
          style={{
            position: 'absolute',
            top: 154,
            left: 0,
            right: 0,
            display: 'flex',
            gap: 22,
          }}
        >
          {failures.map((item, i) => {
            const p = progress(frame, 44 + i * 56, 24);
            const color =
              item.tone === 'red' ? palette.red : palette.amber;
            return (
              <Card
                key={item.title}
                tone={item.tone}
                style={{
                  width: 561,
                  height: 196,
                  padding: '26px 28px',
                  opacity: p,
                  transform: rise(p, 22),
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    justifyContent: 'space-between',
                  }}
                >
                  <IconBadge tone={item.tone} size={50}>
                    <Icon name={item.icon} size={25} color={color} />
                  </IconBadge>
                  <span
                    style={{
                      fontSize: 12,
                      fontWeight: 600,
                      letterSpacing: '0.2em',
                      color: rgba(color, 0.8),
                    }}
                  >
                    0{i + 1}
                  </span>
                </div>
                <div
                  style={{
                    marginTop: 18,
                    fontSize: 26,
                    fontWeight: 600,
                    letterSpacing: '-0.02em',
                  }}
                >
                  {item.title}
                </div>
                <div
                  style={{
                    marginTop: 6,
                    fontSize: 18,
                    color: palette.muted,
                  }}
                >
                  {item.line}
                </div>
                <div
                  style={{
                    marginTop: 14,
                    fontSize: 14,
                    letterSpacing: '0.12em',
                    textTransform: 'uppercase',
                    color: rgba(color, 0.85),
                  }}
                >
                  {item.status}
                </div>
              </Card>
            );
          })}
        </div>

        <Card
          tone="red"
          glow
          style={{
            position: 'absolute',
            top: 386,
            left: 0,
            right: 0,
            height: 242,
            opacity: panel,
            transform: rise(panel, 26),
            padding: '30px 44px',
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              height: '100%',
            }}
          >
            <div style={{flex: 1}}>
              <div
                style={{
                  fontSize: 12,
                  fontWeight: 600,
                  letterSpacing: '0.24em',
                  color: palette.dim,
                  textTransform: 'uppercase',
                }}
              >
                amoCRM
              </div>
              <div
                style={{
                  marginTop: 16,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 16,
                  opacity: leftState,
                }}
              >
                <IconBadge tone="green" size={54}>
                  <Icon name="check" size={26} color={palette.green} />
                </IconBadge>
                <div>
                  <div style={{fontSize: 30, fontWeight: 600}}>
                    Сделка создана
                  </div>
                  <div
                    style={{
                      fontSize: 17,
                      color: palette.muted,
                      marginTop: 4,
                    }}
                  >
                    сделка № 16828203
                  </div>
                </div>
              </div>
            </div>

            <div
              style={{
                width: 280,
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                gap: 12,
                opacity: Math.min(leftState, rightState),
              }}
            >
              <div
                style={{
                  width: '100%',
                  height: 1,
                  background: `repeating-linear-gradient(90deg, ${rgba(
                    palette.red,
                    0.6,
                  )} 0 8px, transparent 8px 16px)`,
                }}
              />
              <div
                style={{
                  width: 46,
                  height: 46,
                  borderRadius: 99,
                  background: rgba(palette.red, 0.16),
                  border: `1px solid ${rgba(palette.red, 0.5)}`,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: palette.red,
                  boxShadow: `0 0 30px ${rgba(palette.red, 0.25)}`,
                }}
              >
                <Icon name="x" size={22} />
              </div>
              <div
                style={{
                  fontSize: 13,
                  letterSpacing: '0.16em',
                  textTransform: 'uppercase',
                  color: rgba(palette.red, 0.8),
                }}
              >
                ответ потерян
              </div>
            </div>

            <div style={{flex: 1, textAlign: 'right'}}>
              <div
                style={{
                  fontSize: 12,
                  fontWeight: 600,
                  letterSpacing: '0.24em',
                  color: palette.dim,
                  textTransform: 'uppercase',
                }}
              >
                LeadGuard
              </div>
              <div
                style={{
                  marginTop: 16,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'flex-end',
                  gap: 16,
                  opacity: rightState,
                }}
              >
                <div style={{textAlign: 'right'}}>
                  <div
                    style={{
                      fontSize: 30,
                      fontWeight: 600,
                      color: palette.amber,
                    }}
                  >
                    Статус неизвестен
                  </div>
                  <div
                    style={{
                      fontSize: 17,
                      color: palette.muted,
                      marginTop: 4,
                    }}
                  >
                    система не знает результат
                  </div>
                </div>
                <IconBadge tone="amber" size={54}>
                  <span style={{fontSize: 28, fontWeight: 700}}>?</span>
                </IconBadge>
              </div>
            </div>
          </div>
        </Card>

        <div
          style={{
            position: 'absolute',
            top: 668,
            left: 0,
            right: 0,
            display: 'flex',
            flexDirection: 'column',
            gap: 16,
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 16,
              opacity: dup,
              transform: rise(dup, 14),
            }}
          >
            <Pill tone="red" dot>
              Слепой повтор
            </Pill>
            <span style={{fontSize: 26, color: rgba(palette.text, 0.9)}}>
              рождает дубли сделок
            </span>
          </div>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 16,
              opacity: report,
              transform: rise(report, 14),
            }}
          >
            <Pill tone="amber" dot>
              Отчёт
            </Pill>
            <span style={{fontSize: 26, color: rgba(palette.text, 0.9)}}>
              показывает успех там, где его нет
            </span>
          </div>
        </div>
      </AbsoluteFill>
    </SceneShell>
  );
};
