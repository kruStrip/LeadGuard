import React from 'react';
import {AbsoluteFill, Img, staticFile, useCurrentFrame} from 'remotion';
import {SceneShell} from '../components/SceneShell';
import {Words} from '../components/Words';
import {Card, Pill, IconBadge} from '../components/ui';
import {Icon} from '../components/Icons';
import {palette} from '../theme';
import {progress, rgba, rise} from '../anim';

const ServiceChip: React.FC<{
  title: string;
  sub: string;
  icon: React.ReactNode;
  tone: 'accent' | 'green' | 'amber';
  opacity: number;
  style: React.CSSProperties;
}> = ({title, sub, icon, tone, opacity, style}) => (
  <Card
    tone={tone}
    style={{
      position: 'absolute',
      width: 240,
      padding: '16px 18px',
      opacity,
      transform: rise(opacity, 18),
      ...style,
    }}
  >
    <div style={{display: 'flex', alignItems: 'center', gap: 11}}>
      <IconBadge tone={tone} size={34}>
        {icon}
      </IconBadge>
      <div style={{fontSize: 17, fontWeight: 600}}>{title}</div>
    </div>
    <div style={{marginTop: 8, fontSize: 13, color: palette.muted}}>{sub}</div>
  </Card>
);

const VmNode: React.FC<{
  title: string;
  sub: string;
  icon: React.ReactNode;
  tone: 'accent' | 'green' | 'amber';
  style: React.CSSProperties;
  delay: number;
  frame: number;
}> = ({title, sub, icon, tone, style, delay, frame}) => {
  const p = progress(frame, delay, 20);
  return (
    <Card
      tone={tone}
      style={{
        position: 'absolute',
        width: 250,
        height: 118,
        padding: '16px 18px',
        opacity: p,
        transform: rise(p, 16),
        background: 'rgba(13, 26, 45, 0.95)',
        ...style,
      }}
    >
      <div style={{display: 'flex', alignItems: 'center', gap: 10}}>
        <IconBadge tone={tone} size={32}>
          {icon}
        </IconBadge>
        <div style={{fontSize: 18, fontWeight: 600}}>{title}</div>
      </div>
      <div style={{marginTop: 10, fontSize: 13, color: palette.muted}}>
        {sub}
      </div>
    </Card>
  );
};

export const Infra: React.FC<{duration: number}> = ({duration}) => {
  const frame = useCurrentFrame();
  const cloud = progress(frame, 40, 28);
  const vm = progress(frame, 120, 26);
  const nodes = progress(frame, 180, 24);
  const lockbox = progress(frame, 370, 24);
  const storage = progress(frame, 520, 24);
  const dns = progress(frame, 600, 24);
  const proof = progress(frame, 690, 26);
  const shot = progress(frame, 760, 26);
  const limits = progress(frame, 980, 26);

  return (
    <SceneShell
      index="07"
      label="Инфраструктура"
      duration={duration}
      accent={palette.accent}
      accent2={palette.cyan}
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
            <Words text="Контур в" start={8} stagger={3} />{' '}
            <Words
              text="Yandex Cloud"
              start={22}
              stagger={3}
              color={palette.accentLight}
            />
          </h2>
          <div style={{display: 'flex', gap: 10, marginTop: 8}}>
            <Pill tone="accent" style={{fontSize: 13}}>
              PUBLIC HTTPS
            </Pill>
            <Pill tone="green" style={{fontSize: 13}} dot>
              1 VM
            </Pill>
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            left: 0,
            top: 118,
            width: 1060,
            height: 760,
          }}
        >
          <div
            style={{
              position: 'absolute',
              left: 150,
              top: 0,
              width: 910,
              height: 720,
              borderRadius: 26,
              border: `1.5px dashed ${rgba(palette.accentLight, 0.34)}`,
              background: 'rgba(9, 18, 34, 0.38)',
              opacity: cloud,
            }}
          >
            <div
              style={{
                position: 'absolute',
                top: 18,
                left: 24,
                display: 'flex',
                alignItems: 'center',
                gap: 10,
                fontSize: 12,
                letterSpacing: '0.22em',
                color: rgba(palette.accentLight, 0.8),
                textTransform: 'uppercase',
              }}
            >
              <Icon name="cloud" size={16} color={palette.accentLight} />
              Yandex Cloud · production
            </div>
          </div>

          <div
            style={{
              position: 'absolute',
              left: 190,
              top: 70,
              width: 610,
              height: 600,
              borderRadius: 20,
              border: `1px solid ${rgba(palette.accentLight, 0.4)}`,
              background:
                'linear-gradient(180deg, rgba(18, 35, 60, 0.9), rgba(11, 22, 39, 0.92))',
              boxShadow: `0 30px 80px rgba(2, 8, 18, 0.55), 0 0 50px ${rgba(
                palette.accent,
                0.12,
              )}`,
              opacity: vm,
            }}
          >
            <div
              style={{
                position: 'absolute',
                left: 30,
                top: 22,
                display: 'flex',
                alignItems: 'center',
                gap: 12,
              }}
            >
              <Icon name="server" size={20} color={palette.accentLight} />
              <span style={{fontSize: 17, fontWeight: 600}}>Ubuntu 24.04</span>
              <span
                style={{
                  fontSize: 12,
                  letterSpacing: '0.16em',
                  color: palette.dim,
                  textTransform: 'uppercase',
                }}
              >
                одна виртуальная машина
              </span>
            </div>
            <div
              style={{
                position: 'absolute',
                left: 30,
                right: 30,
                top: 58,
                height: 1,
                background: rgba('#9db4dd', 0.12),
              }}
            />
            <div
              style={{
                position: 'absolute',
                left: 30,
                bottom: 22,
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                fontSize: 12,
                letterSpacing: '0.16em',
                color: palette.dim,
                textTransform: 'uppercase',
              }}
            >
              <span
                style={{
                  width: 6,
                  height: 6,
                  borderRadius: 99,
                  background: palette.green,
                }}
              />
              private network · loopback
            </div>
          </div>

          <div
            style={{
              position: 'absolute',
              left: 0,
              top: 210,
              width: 130,
              opacity: progress(frame, 70, 22),
            }}
          >
            <div
              style={{
                padding: '14px 16px',
                borderRadius: 12,
                border: `1px solid ${rgba('#9db4dd', 0.24)}`,
                background: 'rgba(15, 25, 41, 0.8)',
                textAlign: 'center',
              }}
            >
              <Icon
                name="cloud"
                size={24}
                color={palette.muted}
                style={{margin: '0 auto'}}
              />
              <div style={{fontSize: 15, marginTop: 8, color: palette.muted}}>
                Интернет
              </div>
              <div style={{fontSize: 12, color: palette.dim, marginTop: 2}}>
                HTTPS 443
              </div>
            </div>
          </div>

          <div
            style={{
              position: 'absolute',
              left: 130,
              top: 263,
              width: 60,
              height: 1,
              background: `repeating-linear-gradient(90deg, ${rgba(
                palette.accentLight,
                0.55,
              )} 0 6px, transparent 6px 13px)`,
              opacity: progress(frame, 80, 20),
            }}
          />

          <VmNode
            title="Nginx"
            sub="TLS · публичный вход"
            icon={<Icon name="lock" size={16} color={palette.accentLight} />}
            tone="accent"
            delay={180}
            frame={frame}
            style={{left: 220, top: 140}}
          />
          <VmNode
            title="FastAPI"
            sub="API · loopback :8000"
            icon={<Icon name="bolt" size={16} color={palette.accentLight} />}
            tone="accent"
            delay={220}
            frame={frame}
            style={{left: 520, top: 140}}
          />
          <VmNode
            title="PostgreSQL"
            sub="заявки · outbox · аудит"
            icon={<Icon name="database" size={16} color={palette.green} />}
            tone="green"
            delay={260}
            frame={frame}
            style={{left: 220, top: 290}}
          />
          <VmNode
            title="Delivery"
            sub="publisher · worker · scheduler"
            icon={<Icon name="send" size={16} color={palette.amber} />}
            tone="amber"
            delay={300}
            frame={frame}
            style={{left: 520, top: 290}}
          />

          <ServiceChip
            title="Lockbox"
            sub="секреты и ключи отдельно от кода"
            icon={<Icon name="key" size={17} color={palette.amber} />}
            tone="amber"
            opacity={lockbox}
            style={{left: 800, top: 155}}
          />
          <ServiceChip
            title="Object Storage"
            sub="документы · backup · PITR"
            icon={<Icon name="box" size={17} color={palette.green} />}
            tone="green"
            opacity={storage}
            style={{left: 800, top: 322}}
          />
          <ServiceChip
            title="Cloud DNS"
            sub="публичный домен и TLS"
            icon={<Icon name="activity" size={17} color={palette.accentLight} />}
            tone="accent"
            opacity={dns}
            style={{left: 800, top: 500}}
          />

          <div
            style={{
              position: 'absolute',
              left: 800,
              top: 208,
              width: 20,
              height: 1,
              background: rgba(palette.amber, 0.5),
              opacity: lockbox,
            }}
          />
          <div
            style={{
              position: 'absolute',
              left: 800,
              top: 380,
              width: 20,
              height: 1,
              background: rgba(palette.green, 0.5),
              opacity: storage,
            }}
          />
          <div
            style={{
              position: 'absolute',
              left: 800,
              top: 560,
              width: 20,
              height: 1,
              background: rgba(palette.accentLight, 0.5),
              opacity: dns,
            }}
          />

          <div
            style={{
              position: 'absolute',
              left: 150,
              bottom: -2,
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              opacity: limits,
              fontSize: 14,
              color: palette.dim,
            }}
          >
            <Icon name="alert" size={15} color={palette.amber} />
            Границы MVP: одна VM, без HA; WAF и пентест — вне бюджета
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            right: 0,
            top: 118,
            width: 600,
          }}
        >
          {[
            {
              value: '219',
              label: 'автотестов',
              note: 'unit + integration',
              tone: 'green' as const,
            },
            {
              value: '0',
              label: 'новых ошибок',
              note: 'OWASP ZAP baseline',
              tone: 'accent' as const,
            },
            {
              value: '✓',
              label: 'restore проверен',
              note: 'backup + PITR',
              tone: 'green' as const,
            },
          ].map((item, i) => {
            const p = progress(frame, 690 + i * 70, 22);
            return (
              <Card
                key={item.label}
                tone={item.tone}
                style={{
                  height: 116,
                  marginBottom: 14,
                  padding: '20px 24px',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 20,
                  opacity: p,
                  transform: rise(p, 20),
                }}
              >
                <span
                  style={{
                    fontSize: item.value === '✓' ? 38 : 40,
                    fontWeight: 700,
                    letterSpacing: '-0.04em',
                    color:
                      item.tone === 'green' ? palette.green : palette.accentLight,
                    minWidth: 74,
                    lineHeight: 1,
                  }}
                >
                  {item.value}
                </span>
                <div>
                  <div style={{fontSize: 20, fontWeight: 600}}>{item.label}</div>
                  <div style={{fontSize: 13, color: palette.dim, marginTop: 3}}>
                    {item.note}
                  </div>
                </div>
              </Card>
            );
          })}

          <div
            style={{
              marginTop: 8,
              borderRadius: 16,
              overflow: 'hidden',
              border: `1px solid ${rgba('#9db4dd', 0.2)}`,
              boxShadow: '0 24px 60px rgba(2, 7, 18, 0.55)',
              opacity: shot,
              transform: rise(shot, 22),
            }}
          >
            <Img
              src={staticFile('assets/yc.png')}
              style={{
                width: '100%',
                height: 288,
                objectFit: 'cover',
                objectPosition: '38% 22%',
                display: 'block',
              }}
            />
          </div>
          <div
            style={{
              marginTop: 10,
              fontSize: 12,
              letterSpacing: '0.12em',
              color: palette.dim,
              textAlign: 'right',
              opacity: shot,
            }}
          >
            РЕАЛЬНАЯ КОНСОЛЬ · LEADGUARD-APP-A
          </div>
        </div>
      </AbsoluteFill>
    </SceneShell>
  );
};
