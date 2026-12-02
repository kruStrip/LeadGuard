// Inter is installed in the render environment (fontconfig) and shipped with the
// repo under public/assets for reference. We deliberately avoid @remotion/fonts:
// its delayRender() handle stalled under parallel headless rendering.
export const FONT = 'Inter';
