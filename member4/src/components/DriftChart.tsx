import React from 'react';
import type { DriftChapter } from '../types/moduleC';
import { formatCosine } from '../utils/text';

interface DriftChartProps {
  chapters: DriftChapter[];
  selectedChapterId: string | null;
  onSelectChapter: (chapter: DriftChapter) => void;
}

const STATUS_COLORS: Record<string, string> = {
  baseline: '#2563eb',
  stable: '#15803d',
  recovered: '#15803d',
  watch: '#d97706',
  persistent_drift: '#dc2626',
};

export const DriftChart: React.FC<DriftChartProps> = ({
  chapters,
  selectedChapterId,
  onSelectChapter,
}) => {
  if (!chapters.length) {
    return <div className="empty-state">暂无章节声纹数据</div>;
  }

  const width = 720;
  const height = 240;
  const padL = 48;
  const padR = 24;
  const padT = 22;
  const padB = 42;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const sorted = [...chapters].sort((a, b) => a.ordinal - b.ordinal);
  const count = sorted.length;

  const xOf = (idx: number) =>
    count === 1 ? padL + plotW / 2 : padL + (idx / (count - 1)) * plotW;
  const yOf = (val: number) => {
    const clamped = Math.max(0, Math.min(1, val));
    return padT + (1 - clamped) * plotH;
  };

  // Split curve segments whenever reset_reason is non-null or median_reference is null
  const polylines: string[][] = [];
  let currentPoly: string[] = [];

  sorted.forEach((ch, idx) => {
    if (ch.reset_reason && currentPoly.length > 0) {
      polylines.push(currentPoly);
      currentPoly = [];
    }
    if (ch.median_reference !== null && ch.median_reference !== undefined) {
      currentPoly.push(`${xOf(idx)},${yOf(ch.median_reference)}`);
    } else if (currentPoly.length > 0) {
      polylines.push(currentPoly);
      currentPoly = [];
    }
  });
  if (currentPoly.length > 0) {
    polylines.push(currentPoly);
  }

  return (
    <div style={{ width: '100%', overflowX: 'auto' }}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        style={{ width: '100%', minWidth: 520, maxHeight: 270, display: 'block' }}
        role="img"
        aria-label="跨章节声纹中位数趋势图"
      >
        {[0, 0.25, 0.5, 0.75, 1.0].map((tick) => {
          const y = yOf(tick);
          return (
            <g key={tick}>
              <line
                x1={padL}
                x2={width - padR}
                y1={y}
                y2={y}
                stroke="#e5dfd2"
                strokeDasharray={tick === 0 ? undefined : '4 4'}
              />
              <text
                x={padL - 8}
                y={y + 4}
                textAnchor="end"
                fontSize="11"
                fill="#78828c"
              >
                {tick.toFixed(2)}
              </text>
            </g>
          );
        })}

        {/* Reset vertical markers */}
        {sorted.map((ch, idx) => {
          if (!ch.reset_reason) return null;
          const x = xOf(idx);
          return (
            <g key={`reset-${ch.chapter_id}`}>
              <line
                x1={x}
                x2={x}
                y1={padT}
                y2={height - padB}
                stroke="#c84b31"
                strokeWidth={1.5}
                strokeDasharray="5 3"
              />
              <text x={x} y={padT - 6} textAnchor="middle" fontSize="10" fill="#c84b31">
                换声/重置 ({ch.reset_reason})
              </text>
            </g>
          );
        })}

        {/* Disconnected polyline segments */}
        {polylines.map((pts, i) =>
          pts.length >= 2 ? (
            <polyline
              key={i}
              fill="none"
              stroke="#334155"
              strokeWidth={2.2}
              points={pts.join(' ')}
            />
          ) : null
        )}

        {/* Chapter nodes */}
        {sorted.map((ch, idx) => {
          const x = xOf(idx);
          const hasVal = ch.median_reference !== null && ch.median_reference !== undefined;
          const y = hasVal ? yOf(ch.median_reference!) : height - padB;
          const color = STATUS_COLORS[ch.status] || '#64748b';
          const isSelected = ch.chapter_id === selectedChapterId;

          return (
            <g
              key={ch.chapter_id}
              style={{ cursor: 'pointer' }}
              onClick={() => onSelectChapter(ch)}
            >
              {hasVal && (
                <>
                  {isSelected && (
                    <circle cx={x} cy={y} r={10} fill="none" stroke="#c84b31" strokeWidth={2} />
                  )}
                  <circle cx={x} cy={y} r={6} fill={color} stroke="#fff" strokeWidth={2} />
                  <text
                    x={x}
                    y={y - 11}
                    textAnchor="middle"
                    fontSize="11"
                    fontWeight="600"
                    fill="#1a2027"
                  >
                    {formatCosine(ch.median_reference, 3)}
                  </text>
                </>
              )}
              <text
                x={x}
                y={height - 18}
                textAnchor="middle"
                fontSize="11"
                fontWeight={isSelected ? '700' : '500'}
                fill={isSelected ? '#c84b31' : '#515b66'}
              >
                第 {ch.ordinal} 章
              </text>
              <text
                x={x}
                y={height - 5}
                textAnchor="middle"
                fontSize="10"
                fill="#78828c"
              >
                {ch.voice_id}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};
