import React from 'react';
import {Intro} from './Intro';
import {Problem} from './Problem';
import {Value} from './Value';
import {Flow} from './Flow';
import {Timeout} from './Timeout';
import {Ui} from './Ui';
import {Alerts} from './Alerts';
import {Infra} from './Infra';
import {Bi} from './Bi';
import {Outro} from './Outro';

const scenes: Record<string, React.FC<{duration: number}>> = {
  intro: Intro,
  problem: Problem,
  value: Value,
  flow: Flow,
  timeout: Timeout,
  ui: Ui,
  alerts: Alerts,
  infra: Infra,
  bi: Bi,
  outro: Outro,
};

export const SceneRenderer: React.FC<{id: string; duration: number}> = ({
  id,
  duration,
}) => {
  const Scene = scenes[id];
  if (!Scene) {
    throw new Error(`Unknown scene: ${id}`);
  }
  return <Scene duration={duration} />;
};
