import type { CSSProperties } from 'react';

export type OrbState = 'idle' | 'sleeping' | 'listening' | 'thinking' | 'speaking' | 'offline';

export const ORB_LABELS: Record<OrbState, string> = {
  idle: 'Ready',
  sleeping: 'Waiting for "Jarvis"',
  listening: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
  offline: 'Offline',
};

const TICKS = Array.from({ length: 72 }, (_, i) => i * 5);
const BEARINGS = [0, 90, 180, 270];

const SEGMENTS = Array.from({ length: 12 }, (_, i) => i * 30);

function arc(r: number, from: number, to: number): string {
  const p = (a: number) => {
    const rad = ((a - 90) * Math.PI) / 180;
    return `${(Math.cos(rad) * r).toFixed(2)} ${(Math.sin(rad) * r).toFixed(2)}`;
  };
  return `M ${p(from)} A ${r} ${r} 0 ${to - from > 180 ? 1 : 0} 1 ${p(to)}`;
}

function Reticle({ level, readouts }: { level: number; readouts?: { left?: string; right?: string } }) {
  const sweep = Math.min(level, 0.999) * 360;
  return (
    <svg className="vx-reticle" viewBox="-300 -300 600 600" aria-hidden="true">
      <circle r="132" className="vx-reticle__ring vx-reticle__ring--faint" />
      {SEGMENTS.map((a) => (
        <path key={a} d={arc(160, a + 4, a + (a % 90 === 0 ? 26 : 18))} className="vx-reticle__segment" />
      ))}
      <circle r="176" className="vx-reticle__ring vx-reticle__ring--faint" />
      {sweep > 1 && <path d={arc(176, 0, sweep)} className="vx-reticle__level" />}
      <g className="vx-reticle__ticks">
        {TICKS.map((a) => (
          <line key={a} y1={-196} y2={a % 30 === 0 ? -208 : -201} transform={`rotate(${a})`} className={a % 30 === 0 ? 'is-major' : undefined} />
        ))}
      </g>
      <circle r="196" className="vx-reticle__ring vx-reticle__ring--faint" />
      {BEARINGS.map((a) => {
        const r = 224;
        const rad = ((a - 90) * Math.PI) / 180;
        return (
          <text key={a} x={Math.cos(rad) * r} y={Math.sin(rad) * r} className="vx-reticle__label">
            {String(a).padStart(3, '0')}
          </text>
        );
      })}
      <path d="M -262 -60 A 268 268 0 0 0 -262 60" className="vx-reticle__arc" />
      <path d="M 262 -60 A 268 268 0 0 1 262 60" className="vx-reticle__arc" />
      {readouts?.left && (
        <text x={-282} y={-74} className="vx-reticle__readout" textAnchor="start">
          {readouts.left}
        </text>
      )}
      {readouts?.right && (
        <text x={282} y={-74} className="vx-reticle__readout" textAnchor="end">
          {readouts.right}
        </text>
      )}
      <line x1={-296} x2={-240} className="vx-reticle__cross" />
      <line x1={240} x2={296} className="vx-reticle__cross" />
      <line y1={-296} y2={-252} className="vx-reticle__cross" />
      <line y1={252} y2={296} className="vx-reticle__cross" />
    </svg>
  );
}

export function VoiceOrb({
  state,
  size = 220,
  level = 0,
  reticle = true,
  readouts,
}: {
  state: OrbState;
  size?: number;
  level?: number;
  reticle?: boolean;
  readouts?: { left?: string; right?: string };
}) {
  const live = state === 'listening' || state === 'speaking' ? Math.min(Math.max(level, 0), 1) : 0;
  const style = {
    width: size,
    height: size,
    '--orb-level': live.toFixed(3),
    '--orb-size': `${size}px`,
  } as CSSProperties;

  return (
    <div className={`vx-orb vx-orb--${state}${reticle ? ' has-reticle' : ''}`} style={style} role="img" aria-label={ORB_LABELS[state]}>
      {reticle && <Reticle level={live} readouts={readouts} />}
      <div className="vx-orb__halo" />
      <div className="vx-orb__core" />
    </div>
  );
}
