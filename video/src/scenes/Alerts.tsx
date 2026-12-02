import React from 'react';
import {AbsoluteFill, Img, staticFile, useCurrentFrame} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Words} from '../components/Words';
import {Card, Pill, IconBadge} from '../components/ui';
import {Icon} from '../components/Icons';
import {palette} from '../theme';
import {progress, rgba, rise} from '../anim';

const Arrow: React.FC<{frame: number; start: number}> = ({frame, start}) => {
  const p = progress(frame, start, 18);
  const travel = ((frame - start) % 46) / 46;
  return (
    <div
      style={{
        position: 'relative',
        width: 46,
        height: 170,
        flex: 'none',
        opacity: p,
      }}
    >
      <div
        style={{
          position: 'absolute',
          top: 84,
          left: 0,
          right: 0,
          height: 1,
          background: rgba('#9db4dd', 0.28),
        }}
      />
      <span
        style={{
          position: 'absolute',
          top: 80,
          left: 4 + travel * 30,
          width: 7,
          height: 7,
          borderRadius: 99,
          background: palette.accentLight,
          boxShadow: `0 0 10px ${palette.accentLight}`,
          opacity: frame > start ? 0.9 : 0,
        }}
      />
      <span
        style={{
          position: 'absolute',
          right: 0,
          top: 78,
          width: 8,
          height: 8,
          borderTop: `1.5px solid ${rgba('#9db4dd', 0.55)}`,
          borderRight: `1.5px solid ${rgba('#9db4dd', 0.55)}`,
          transform: 'rotate(45deg)',
        }}
      />
    </div>
  );
};

const MiniNode: React.FC<{
  title: string;
  sub: string;
  icon: React.ReactNode;
  tone: 'red' | 'amber' | 'accent';
  opacity: number;
}> = ({title, sub, icon, tone, opacity}) => (
  <Card
    tone={tone}
    style={{
      width: 300,
      height: 170,
      padding: '22px 24px',
      opacity,
      transform: rise(opacity, 18),
      flex: 'none',
    }}
  >
    <IconBadge tone={tone} size={44}>
      {icon}
    </IconBadge>
    <div
      style={{
        marginTop: 16,
        fontSize: 22,
        fontWeight: 600,
        letterSpacing: '-0.02em',
      }}
    >
      {title}
    </div>
    <div style={{marginTop: 4, fontSize: 14, color: palette.muted}}>{sub}</div>
  </Card>
);

export const Alerts: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();
  const checks = progress(frame, 30, 24);
  const prom = progress(frame, 360, 24);
  const am = progress(frame, 500, 24);
  const tg = progress(frame, 640, 24);
  const shot = progress(frame, 720, 26);
  const watchdog = progress(frame, 700, 28);

  return (
    <SceneShell
      index="06"
      label="Мониторинг"
      duration={duration}
      accent={palette.amber}
      accent2={palette.red}
      glow={0.95}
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
            <Words text="Сбой не остаётся" start={8} stagger={3} />{' '}
            <Words
              text="незамеченным"
              start={28}
              stagger={3}
              color={palette.amber}
            />
          </h2>
          <Pill tone="amber" dot style={{marginTop: 8, fontSize: 13}}>
            FIRING → RESOLVED
          </Pill>
        </div>

        <div
          style={{
            position: 'absolute',
            top: 124,
            left: 0,
            right: 0,
            display: 'flex',
            alignItems: 'center',
          }}
        >
          <Card
            tone="green"
            style={{
              width: 540,
              height: 170,
              padding: '20px 26px',
              opacity: checks,
              transform: rise(checks, 18),
              flex: 'none',
            }}
          >
            <div
              style={{
                fontSize: 12,
                letterSpacing: '0.22em',
                color: palette.dim,
                textTransform: 'uppercase',
              }}
            >
              проверки
            </div>
            <div
              style={{
                marginTop: 12,
                display: 'flex',
                flexDirection: 'column',
                gap: 9,
              }}
            >
              {[
                'свежесть данных',
                'heartbeat виртуальной машины',
                'неизвестные доставки',
              ].map((item, i) => (
                <div
                  key={item}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    fontSize: 16,
                    color: palette.muted,
                    opacity: progress(frame, 60 + i * 26, 16),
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
                  {item}
                </div>
              ))}
            </div>
          </Card>

          <Arrow frame={frame} start={330} />
          <MiniNode
            title="Prometheus"
            sub="правило срабатывает"
            icon={<Icon name="activity" size={22} color={palette.red} />}
            tone="red"
            opacity={prom}
          />
          <Arrow frame={frame} start={470} />
          <MiniNode
            title="Alertmanager"
            sub="маршрутизация алерта"
            icon={<Icon name="bell" size={22} color={palette.amber} />}
            tone="amber"
            opacity={am}
          />
          <Arrow frame={frame} start={610} />
          <MiniNode
            title="Telegram"
            sub="срабатывание и восстановление"
            icon={<Icon name="send" size={22} color={palette.accentLight} />}
            tone="accent"
            opacity={tg}
          />
        </div>

        <Card
          tone="accent"
          glow
          style={{
            position: 'absolute',
            left: 0,
            top: 344,
            width: 1080,
            height: 500,
            padding: '30px 34px',
            opacity: watchdog,
            transform: rise(watchdog, 26),
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
              <IconBadge tone="accent" size={48}>
                <Icon name="cloud" size={24} color={palette.accentLight} />
              </IconBadge>
              <div>
                <div
                  style={{
                    fontSize: 12,
                    letterSpacing: '0.2em',
                    color: palette.dim,
                    textTransform: 'uppercase',
                  }}
                >
                  независимая проверка
                </div>
                <div
                  style={{
                    fontSize: 30,
                    fontWeight: 600,
                    letterSpacing: '-0.025em',
                  }}
                >
                  Внешний watchdog
                </div>
              </div>
            </div>
            <Pill tone="accent" style={{fontSize: 13}}>
              Yandex Cloud
            </Pill>
          </div>

          <div
            style={{
              marginTop: 24,
              fontSize: 19,
              lineHeight: 1.55,
              color: palette.muted,
              maxWidth: 900,
            }}
          >
            Cloud Function по расписанию проверяет публичный HTTPS стенда
            извне. Полный отказ виртуальной машины виден даже тогда, когда
            Prometheus на ней молчит.
          </div>

          <div
            style={{
              position: 'absolute',
              left: 34,
              right: 34,
              bottom: 34,
              height: 190,
              borderRadius: 14,
              border: `1px dashed ${rgba(palette.accentLight, 0.28)}`,
              background: 'rgba(9, 19, 36, 0.6)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '0 30px',
            }}
          >
            <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
              <IconBadge tone="accent" size={50}>
                <Icon name="bolt" size={23} color={palette.accentLight} />
              </IconBadge>
              <div>
                <div style={{fontSize: 19, fontWeight: 600}}>Cloud Function</div>
                <div style={{fontSize: 14, color: palette.muted}}>
                  таймер · внешний контур
                </div>
              </div>
            </div>

            <div style={{flex: 1, margin: '0 24px', position: 'relative'}}>
              <div
                style={{
                  height: 1,
                  background: `repeating-linear-gradient(90deg, ${rgba(
                    palette.accentLight,
                    0.5,
                  )} 0 7px, transparent 7px 15px)`,
                }}
              />
              <span
                style={{
                  position: 'absolute',
                  left: `${((frame - 760) % 90) / 90 * 100}%`,
                  top: -4,
                  width: 9,
                  height: 9,
                  borderRadius: 99,
                  background: palette.accentLight,
                  boxShadow: `0 0 14px ${palette.accentLight}`,
                  opacity: frame > 730 ? 1 : 0,
                }}
              />
              <div
                style={{
                  position: 'absolute',
                  top: 16,
                  left: '50%',
                  transform: 'translateX(-50%)',
                  fontSize: 12,
                  letterSpacing: '0.14em',
                  color: palette.dim,
                  textTransform: 'uppercase',
                  whiteSpace: 'nowrap',
                }}
              >
                проверка каждую минуту
              </div>
            </div>

            <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
              <div style={{textAlign: 'right'}}>
                <div style={{fontSize: 19, fontWeight: 600}}>HTTPS стенд</div>
                <div style={{fontSize: 14, color: palette.muted}}>
                  снаружи, без доступа к VM
                </div>
              </div>
              <IconBadge tone="green" size={50}>
                <Icon name="shield" size={23} color={palette.green} />
              </IconBadge>
            </div>
          </div>
        </Card>

        <Card
          tone="green"
          style={{
            position: 'absolute',
            right: 0,
            top: 344,
            width: 600,
            height: 500,
            overflow: 'hidden',
            opacity: shot,
            transform: rise(shot, 26),
          }}
        >
          <div
            style={{
              height: 50,
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              padding: '0 20px',
              borderBottom: `1px solid ${rgba('#9db4dd', 0.12)}`,
              background: 'rgba(10, 18, 32, 0.9)',
            }}
          >
            <Icon name="send" size={17} color={palette.accentLight} />
            <span style={{fontSize: 15, fontWeight: 600}}>
              LeadGuard · Telegram
            </span>
            <Pill tone="green" dot style={{marginLeft: 'auto', fontSize: 11}}>
              LIVE
            </Pill>
          </div>
          <div style={{position: 'relative', height: 450, overflow: 'hidden'}}>
            <Img
              src={staticFile('assets/telegram.png')}
              style={{
                width: '100%',
                height: '100%',
                objectFit: 'cover',
                objectPosition: '52% 52%',
              }}
            />
            <div
              style={{
                position: 'absolute',
                inset: 0,
                background:
                  'linear-gradient(180deg, rgba(3,8,17,0.12), transparent 18%, transparent 78%, rgba(3,8,17,0.3))',
              }}
            />
          </div>
        </Card>
      </AbsoluteFill>
    </SceneShell>
  );
};
