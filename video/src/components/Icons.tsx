import React from 'react';

type IconName =
  | 'clock'
  | 'key'
  | 'plug'
  | 'shield'
  | 'database'
  | 'send'
  | 'grid'
  | 'search'
  | 'cloud'
  | 'server'
  | 'lock'
  | 'box'
  | 'activity'
  | 'bell'
  | 'check'
  | 'x'
  | 'alert'
  | 'arrow'
  | 'source'
  | 'refresh'
  | 'chart'
  | 'bolt';

const paths: Record<IconName, React.ReactNode> = {
  clock: (
    <>
      <circle cx="12" cy="12" r="8.2" />
      <path d="M12 7.4v4.9l3.2 1.9" />
    </>
  ),
  key: (
    <>
      <circle cx="8" cy="8" r="3.6" />
      <path d="M10.7 10.7 20 20M16.4 16.4l-2 2M19 19l-2 2" />
    </>
  ),
  plug: (
    <>
      <path d="M9 3v5M15 3v5M7 8h10v3.4a5 5 0 0 1-10 0V8ZM12 16.4V21" />
    </>
  ),
  shield: (
    <>
      <path d="M12 3.2 19 6v5.6c0 4.4-2.9 7.6-7 9.2-4.1-1.6-7-4.8-7-9.2V6l7-2.8Z" />
      <path d="m9 12 2.1 2.1L15.4 10" />
    </>
  ),
  database: (
    <>
      <ellipse cx="12" cy="6" rx="7.2" ry="2.8" />
      <path d="M4.8 6v6c0 1.5 3.2 2.8 7.2 2.8s7.2-1.3 7.2-2.8V6" />
      <path d="M4.8 12v6c0 1.5 3.2 2.8 7.2 2.8s7.2-1.3 7.2-2.8v-6" />
    </>
  ),
  send: <path d="M21 3 10.4 13.6M21 3l-6.6 18-3.9-7.4L3 9.6 21 3Z" />,
  grid: (
    <>
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.4" />
      <rect x="13.5" y="3.5" width="7" height="7" rx="1.4" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.4" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="1.4" />
    </>
  ),
  search: (
    <>
      <circle cx="11" cy="11" r="6.5" />
      <path d="m16 16 4.5 4.5M8.6 11.2l1.8 1.8 3.4-3.6" />
    </>
  ),
  cloud: <path d="M7 18.5h10.2a4 4 0 0 0 .4-8 6.2 6.2 0 0 0-11.8-1.1A4.6 4.6 0 0 0 7 18.5Z" />,
  server: (
    <>
      <rect x="3.5" y="4" width="17" height="6.2" rx="1.6" />
      <rect x="3.5" y="13.8" width="17" height="6.2" rx="1.6" />
      <path d="M7 7.1h.01M7 16.9h.01" />
    </>
  ),
  lock: (
    <>
      <rect x="5" y="10.5" width="14" height="9.5" rx="2" />
      <path d="M8.2 10.5V8a3.8 3.8 0 0 1 7.6 0v2.5M12 14.6v1.9" />
    </>
  ),
  box: (
    <>
      <path d="M3.8 7.6 12 3.4l8.2 4.2v8.8L12 20.6l-8.2-4.2V7.6Z" />
      <path d="M3.8 7.6 12 11.8l8.2-4.2M12 11.8v8.8" />
    </>
  ),
  activity: <path d="M3 12h4l2.4-6 4.4 12 2.5-6H21" />,
  bell: (
    <>
      <path d="M18 15.5V10a6 6 0 1 0-12 0v5.5L4.5 18h15L18 15.5Z" />
      <path d="M10 20.5a2.3 2.3 0 0 0 4 0" />
    </>
  ),
  check: <path d="m5 12.5 4.4 4.4L19 7" />,
  x: <path d="M6 6l12 12M18 6 6 18" />,
  alert: (
    <>
      <path d="M12 4 21 20H3L12 4Z" />
      <path d="M12 10v4.2M12 17.1h.01" />
    </>
  ),
  arrow: <path d="M4 12h15M13.5 6.5 19 12l-5.5 5.5" />,
  source: (
    <>
      <path d="M4 5h16M4 5v9.5A4.5 4.5 0 0 0 8.5 19H12" />
      <path d="M15.5 15.5 18.5 19l-3 3.4" transform="translate(0,-3)" />
      <path d="M12 19h6.5" />
    </>
  ),
  refresh: (
    <>
      <path d="M20 12a8 8 0 1 1-2.4-5.7" />
      <path d="M20 4v4.4h-4.4" />
    </>
  ),
  chart: (
    <>
      <path d="M4 20V4M4 20h16" />
      <path d="M8 16v-4M12.5 16V8M17 16v-6.5" />
    </>
  ),
  bolt: <path d="M13 2 4.5 13.5H11l-1 8.5 9-12h-6.5L13 2Z" />,
};

type IconProps = {
  name: IconName;
  size?: number;
  color?: string;
  strokeWidth?: number;
  style?: React.CSSProperties;
};

export const Icon: React.FC<IconProps> = ({
  name,
  size = 28,
  color = 'currentColor',
  strokeWidth = 1.7,
  style,
}) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    stroke={color}
    strokeWidth={strokeWidth}
    strokeLinecap="round"
    strokeLinejoin="round"
    style={{display: 'block', flex: 'none', ...style}}
  >
    {paths[name]}
  </svg>
);
