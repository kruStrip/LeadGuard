import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Words} from '../components/Words';
import {Card, Pill, IconBadge} from '../components/ui';
import {Icon} from '../components/Icons';
import {Logo} from '../components/Logo';
import {palette} from '../theme';
import {ease, progress, rgba, rise} from '../anim';

export const Timeout: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();
  const request = progress(frame, 30, 24);
  const spinner = frame > 70 && frame < 210;
  const timedOut = progress(frame, 210, 18);
  const unknown = progress(frame, 280, 26);
  const blind = progress(frame, 440, 24);
  const search = progress(frame, 650, 26);
  const found = progress(frame, 920, 20);
  const notFound = progress(frame, 1020, 20);
  const conclusion = progress(frame, 1000, 24);
  const scan = interpolate(frame, [650, 980], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: ease,
  });
  const dot = interpolate(frame, [70, 210], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: ease,
  });

  return (
    <SceneShell
      index="04"
      label="Сбой и восстановление"
      duration={duration}
      accent={palette.amber}
      accent2={palette.red}
      glow={0.95}
    >
      <AbsoluteFill>
        <div style={{position: 'absolute', inset: 0}}>
          <div style={{opacity: 1 - conclusion}}>
            <h2
              style={{
                margin: 0,
                fontSize: 60,
                fontWeight: 700,
                letterSpacing: '-0.04em',
                lineHeight: 1.04,
              }}
            >
              Таймаут после создания
            </h2>
            <div
              style={{
                marginTop: 10,
                fontSize: 22,
                color: palette.muted,
              }}
            >
              ответа нет — значит, результата тоже ещё нет
            </div>
          </div>
          <div
            style={{
              position: 'absolute',
              top: -6,
              left: 0,
              right: 0,
              opacity: conclusion,
              transform: rise(conclusion, 16),
            }}
          >
            <div
              style={{
                fontSize: 64,
                fontWeight: 700,
                letterSpacing: '-0.045em',
                lineHeight: 1.05,
              }}
            >
              <Words
                text="Неизвестно — это"
                start={1000}
                stagger={3}
                color={palette.text}
              />{' '}
              <Words
                text="не успех."
                start={1040}
                stagger={4}
                color={palette.amber}
              />
            </div>
          </div>
        </div>

        <Card
          tone={frame > 210 ? 'red' : 'accent'}
          style={{
            position: 'absolute',
            top: 136,
            left: 0,
            right: 0,
            height: 160,
            padding: '0 36px',
            opacity: request,
            transform: rise(request, 22),
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              height: '100%',
              gap: 26,
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
              <Logo size={46} radius={12} />
              <div>
                <div style={{fontSize: 22, fontWeight: 600}}>LeadGuard</div>
                <div style={{fontSize: 15, color: palette.muted}}>
                  отправил запрос
                </div>
              </div>
            </div>

            <div style={{flex: 1, position: 'relative', height: 70}}>
              <div
                style={{
                  position: 'absolute',
                  left: 0,
                  right: 0,
                  top: 36,
                  height: 1,
                  background: `repeating-linear-gradient(90deg, ${rgba(
                    palette.accentLight,
                    0.55,
                  )} 0 9px, transparent 9px 18px)`,
                }}
              />
              <div
                style={{
                  position: 'absolute',
                  left: '50%',
                  top: 8,
                  transform: 'translateX(-50%)',
                  fontFamily:
                    'ui-monospace, SFMono-Regular, Menlo, monospace',
                  fontSize: 15,
                  letterSpacing: '0.03em',
                  color: palette.muted,
                  background: '#0d1728',
                  padding: '2px 12px',
                  borderRadius: 6,
                }}
              >
                POST /api/v1/leads
              </div>
              {frame < 210 ? (
                <div
                  style={{
                    position: 'absolute',
                    left: `${8 + dot * 84}%`,
                    top: 29,
                    width: 15,
                    height: 15,
                    marginLeft: -7,
                    borderRadius: 99,
                    background: '#fff',
                    boxShadow: `0 0 22px ${palette.accentLight}`,
                    opacity: progress(frame, 60, 12),
                  }}
                />
              ) : null}
              {spinner ? (
                <div
                  style={{
                    position: 'absolute',
                    left: '50%',
                    top: 22,
                    width: 28,
                    height: 28,
                    marginLeft: -14,
                    borderRadius: 99,
                    border: `2px solid ${rgba(palette.accentLight, 0.25)}`,
                    borderTopColor: palette.accentLight,
                    transform: `rotate(${frame * 14}deg)`,
                    background: '#0d1728',
                  }}
                />
              ) : null}
              <div
                style={{
                  position: 'absolute',
                  right: 0,
                  top: 18,
                  opacity: timedOut,
                  transform: `scale(${0.85 + timedOut * 0.15})`,
                }}
              >
                <Pill tone="red" dot style={{fontSize: 15}}>
                  TIMEOUT · 30 s
                </Pill>
              </div>
            </div>

            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 14,
                opacity: 0.9,
              }}
            >
              <div>
                <div style={{fontSize: 22, fontWeight: 600, textAlign: 'right'}}>
                  amoCRM
                </div>
                <div
                  style={{
                    fontSize: 15,
                    color: palette.muted,
                    textAlign: 'right',
                  }}
                >
                  сделка могла быть создана
                </div>
              </div>
              <IconBadge tone="muted" size={46}>
                <Icon name="grid" size={23} color={palette.muted} />
              </IconBadge>
            </div>
          </div>
        </Card>

        <Card
          tone="amber"
          glow
          style={{
            position: 'absolute',
            top: 338,
            left: 0,
            width: 668,
            height: 360,
            padding: '30px 34px',
            opacity: unknown,
            transform: rise(unknown, 26),
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
            }}
          >
            <div
              style={{
                fontSize: 13,
                letterSpacing: '0.22em',
                color: palette.dim,
                textTransform: 'uppercase',
              }}
            >
              состояние заявки
            </div>
            <Pill tone="amber" style={{fontSize: 13}}>
              требует сверки
            </Pill>
          </div>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 26,
              marginTop: 30,
            }}
          >
            <div
              style={{
                width: 104,
                height: 104,
                borderRadius: 99,
                border: `2px solid ${rgba(palette.amber, 0.55)}`,
                background: rgba(palette.amber, 0.1),
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: 58,
                fontWeight: 700,
                color: palette.amber,
                boxShadow: `0 0 46px ${rgba(palette.amber, 0.2)}`,
              }}
            >
              ?
            </div>
            <div>
              <div
                style={{
                  fontSize: 42,
                  fontWeight: 700,
                  letterSpacing: '-0.03em',
                  color: palette.amber,
                  lineHeight: 1.1,
                }}
              >
                НЕИЗВЕСТНО
              </div>
              <div
                style={{
                  fontSize: 19,
                  color: palette.muted,
                  marginTop: 8,
                  maxWidth: 380,
                }}
              >
                сделка могла быть создана, но ответ потерян
              </div>
            </div>
          </div>
          <div
            style={{
              marginTop: 28,
              paddingTop: 20,
              borderTop: `1px solid ${rgba('#9db4dd', 0.12)}`,
              fontSize: 17,
              color: rgba(palette.amber, 0.85),
              letterSpacing: '0.02em',
            }}
          >
            это не успех и не ошибка — это факт, который надо проверить
          </div>
        </Card>

        <Card
          tone="red"
          style={{
            position: 'absolute',
            top: 338,
            right: 522,
            width: 500,
            height: 360,
            padding: '30px 30px',
            opacity: blind * 0.9,
            transform: rise(blind, 26),
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
            }}
          >
            <IconBadge tone="red" size={48}>
              <Icon name="refresh" size={23} color={palette.red} />
            </IconBadge>
            <span
              style={{
                fontSize: 12,
                letterSpacing: '0.2em',
                color: rgba(palette.red, 0.8),
              }}
            >
              ANTI-PATTERN
            </span>
          </div>
          <div
            style={{
              marginTop: 24,
              fontSize: 28,
              fontWeight: 600,
              letterSpacing: '-0.02em',
              color: rgba(palette.text, 0.55),
              textDecoration: 'line-through',
              textDecorationColor: rgba(palette.red, 0.8),
            }}
          >
            Повтор вслепую
          </div>
          <div
            style={{
              marginTop: 12,
              fontSize: 18,
              lineHeight: 1.5,
              color: palette.muted,
            }}
          >
            если сделка уже создана, повтор породит дубль и новый источник
            расхождений
          </div>
          <div
            style={{
              position: 'absolute',
              left: 30,
              right: 30,
              bottom: 26,
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              fontSize: 15,
              color: rgba(palette.red, 0.75),
            }}
          >
            <Icon name="x" size={15} color={palette.red} />
            не доказательство, а новая ошибка
          </div>
        </Card>

        <Card
          tone="accent"
          glow
          style={{
            position: 'absolute',
            top: 338,
            right: 0,
            width: 500,
            height: 360,
            padding: '30px 30px',
            opacity: search,
            transform: rise(search, 26),
          }}
        >
          <div style={{display: 'flex', alignItems: 'center', gap: 16}}>
            <IconBadge tone="accent" size={48}>
              <Icon name="search" size={23} color={palette.accentLight} />
            </IconBadge>
            <div
              style={{
                fontSize: 28,
                fontWeight: 600,
                letterSpacing: '-0.02em',
              }}
            >
              Поиск по ключу
            </div>
          </div>
          <div
            style={{
              marginTop: 22,
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
              fontSize: 15,
              color: palette.accentLight,
            }}
          >
            <span style={{color: palette.dim}}>external_id</span>
            <span style={{color: rgba(palette.text, 0.55)}}>=</span>
            <span>16828203</span>
          </div>
          <div
            style={{
              position: 'relative',
              marginTop: 14,
              height: 3,
              borderRadius: 3,
              background: rgba(palette.accent, 0.18),
              overflow: 'hidden',
            }}
          >
            <div
              style={{
                position: 'absolute',
                left: `${scan * 100 - 18}%`,
                top: 0,
                width: '22%',
                height: '100%',
                background: palette.accentLight,
                boxShadow: `0 0 14px ${palette.accentLight}`,
                opacity: frame > 650 && frame < 990 ? 1 : 0,
              }}
            />
          </div>
          <div style={{marginTop: 20, display: 'flex', flexDirection: 'column', gap: 10}}>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 10,
                fontSize: 16,
                color: palette.muted,
                opacity: found,
              }}
            >
              <span
                style={{
                  width: 20,
                  height: 20,
                  borderRadius: 99,
                  background: rgba(palette.green, 0.16),
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <Icon name="check" size={12} color={palette.green} strokeWidth={2.4} />
              </span>
              найдено → доставка подтверждена
            </div>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 10,
                fontSize: 16,
                color: palette.muted,
                opacity: notFound,
              }}
            >
              <span
                style={{
                  width: 20,
                  height: 20,
                  borderRadius: 99,
                  background: rgba(palette.amber, 0.16),
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <Icon name="alert" size={12} color={palette.amber} strokeWidth={2.4} />
              </span>
              не найдено → ручная проверка
            </div>
          </div>
        </Card>

        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            opacity: progress(frame, 300, 30),
          }}
        >
          <span style={{fontSize: 16, color: palette.dim}}>
            решение принимается по факту, а не по коду ответа
          </span>
          <div style={{display: 'flex', gap: 10}}>
            <Pill tone="amber" style={{fontSize: 13}}>
              неизвестно ≠ доставлено
            </Pill>
            <Pill tone="accent" style={{fontSize: 13}}>
              2xx ≠ доказательство
            </Pill>
          </div>
        </div>
      </AbsoluteFill>
    </SceneShell>
  );
};
