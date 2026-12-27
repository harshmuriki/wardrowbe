import { cn } from '@/lib/utils';

interface SparklineProps {
  values: number[];
  label: string;
  className?: string;
}

const W = 120;
const H = 40;
const PAD = 4;

/** A small trend line: Coffee Blue stroke over a faint fill, with the latest point in tangerine. */
export function Sparkline({ values, label, className }: SparklineProps) {
  if (values.length < 2) return null;
  const max = Math.max(...values);
  const min = Math.min(...values);
  const span = max - min || 1;
  const points = values.map((v, i) => {
    const x = PAD + (i * (W - PAD * 2)) / (values.length - 1);
    // A flat series sits mid-height rather than on the floor.
    const y = max === min ? H / 2 : H - PAD - ((v - min) / span) * (H - PAD * 2);
    return [x, y] as const;
  });
  const line = points.map(([x, y]) => `${x},${y}`).join(' ');
  const area = `${PAD},${H} ${line} ${W - PAD},${H}`;
  const [lastX, lastY] = points[points.length - 1];

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={label}
      className={cn('h-10 w-32 overflow-visible', className)}
    >
      <polygon points={area} className="fill-brand/10" />
      <polyline
        points={line}
        fill="none"
        className="stroke-brand"
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
      />
      <circle cx={lastX} cy={lastY} r={3.5} className="fill-highlight stroke-card" strokeWidth={1.5} />
    </svg>
  );
}
