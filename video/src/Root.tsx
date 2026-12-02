import {Composition} from 'remotion';
import timeline from './timeline.json';
import {LeadGuardDemo} from './Video';

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="LeadGuardDemo"
      component={LeadGuardDemo}
      durationInFrames={timeline.totalFrames}
      fps={timeline.fps}
      width={1920}
      height={1080}
    />
  );
};
