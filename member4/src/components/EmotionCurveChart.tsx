import React, { useState } from 'react';
import type { TimelineSegment } from '../types/moduleB';
import {
  EMOTION_META,
  UNKNOWN_EMOTION_META,
  formatClockMs,
  getEmotionMeta,
  resolveSegmentRole,
} from '../utils/timeline';

interface EmotionCurveChartProps {
  segments: TimelineSegment[];
  totalDurationMs: number;
  currentTimeMs: number;
  activeIndex: number;
  roleLookup?: Record<string, string>;
  sfxPositions?: Set<number>;
  onSelectSegment: (segment: TimelineSegment) => void;
}

export const EmotionCurveChart: React.FC<EmotionCurveChartProps> = ({
  segments,
  totalDurationMs,
  currentTimeMs,
  activeIndex,
  roleLookup,
  sfxPositions,
  onSelectSegment,
}) => {
  const [hoveredPos, setHoveredPos] = useState<number | null>(null);

  if (!segments.length) {
    return <div className="empty-state">暂无可绘制的剧本情绪标注数据。</div>;
  }

  const width = 760;
  const height = 210;
  const padL = 44;
  const padR = 24;
  const padT = 22;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const maxMs = Math.max(totalDurationMs, segments[segments.length - 1].end_ms, 1);

  const xOfMs = (ms: number) => padL + (Math.max(0, Math.min(maxMs, ms)) / maxMs) * plotW;
  const yOfIntensity = (val: number) => {
    const clamped = Math.max(0, Math.min(1, val));
    return padT + (1 - clamped) * plotH;
  };

  // Build polyline segments, breaking cleanly when intensity is null/missing
  const polylines: string[][] = [];
  let currentPoly: string[] = [];
  for (const seg of segments) {
    if (seg.intensity !== null && seg.intensity !== undefined) {
      currentPoly.push(`${xOfMs(seg.start_ms)},${yOfIntensity(seg.intensity)}`);
    } else if (currentPoly.length > 0) {
      polylines.push(currentPoly);
      currentPoly = [];
    }
  }
  if (currentPoly.length > 0) {
    polylines.push(currentPoly);
  }

  const hoveredSeg =
    hoveredPos !== null
      ? segments.find((s) => s.position === hoveredPos) || null
      : activeIndex >= 0
        ? segments[activeIndex]
        : null;

  const usedEmotions = Array.from(
    new Set(
      segments.map((s) => (s.emotion ? s.emotion.trim().toLowerCase() : '__unknown__'))
    )
  );

  const playheadX = xOfMs(currentTimeMs);

  return (
    <div
      style={{
        padding: 12,
        borderRadius: 10,
        background: 'var(--bg-surface, #fff)',
        border: '1px solid var(--border-subtle)',
      }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 8,
          marginBottom: 8,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <strong style={{ fontSize: 13 }}>剧本情绪标注曲线</strong>
          <span className="badge">基于剧本标注（非音频实测）</span>
          <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>
            点击任意节点跳转至该句播放
          </span>
        </div>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', fontSize: 11 }}>
          {usedEmotions.map((key) => {
            const meta = key === '__unknown__' ? UNKNOWN_EMOTION_META : EMOTION_META[key] || getEmotionMeta(key);
            return (
              <span key={key} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: '50%',
                    background: meta.color,
                    display: 'inline-block',
                  }}
                />
                <span>{meta.label}</span>
              </span>
            );
          })}
        </div>
      </div>

      <div style={{ width: '100%', overflowX: 'auto' }}>
        <svg
          viewBox={`0 0 ${width} ${height}`}
          style={{ width: '100%', minWidth: 500, maxHeight: 220, display: 'block' }}
          role="img"
          aria-label="剧本情绪标注曲线（点击节点跳转播放）"
        >
          {/* Y-axis grid */}
          {[0, 0.25, 0.5, 0.75, 1.0].map((tick) => {
            const y = yOfIntensity(tick);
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
                <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="10" fill="#78828c">
                  {tick.toFixed(2)}
                </text>
              </g>
            );
          })}

          {/* X-axis time ticks */}
          {[0, 0.25, 0.5, 0.75, 1].map((ratio) => {
            const ms = Math.round(maxMs * ratio);
            const x = xOfMs(ms);
            return (
              <text
                key={ratio}
                x={x}
                y={height - 10}
                textAnchor={ratio === 0 ? 'start' : ratio === 1 ? 'end' : 'middle'}
                fontSize="10"
                fill="#78828c"
              >
                {formatClockMs(ms)}
              </text>
            );
          })}

          {/* Segment span bars along bottom */}
          {segments.map((seg, idx) => {
            const x1 = xOfMs(seg.start_ms);
            const x2 = xOfMs(seg.end_ms);
            const meta = getEmotionMeta(seg.emotion);
            const isAct = idx === activeIndex;
            return (
              <rect
                key={`bar-${seg.position}`}
                x={x1}
                y={height - padB + 2}
                width={Math.max(2, x2 - x1)}
                height={isAct ? 7 : 5}
                rx={2}
                fill={meta.color}
                opacity={isAct ? 0.95 : 0.4}
                style={{ cursor: 'pointer' }}
                onClick={() => onSelectSegment(seg)}
              />
            );
          })}

          {/* Polyline connecting annotated intensities */}
          {polylines.map((pts, i) =>
            pts.length >= 2 ? (
              <polyline
                key={i}
                fill="none"
                stroke="#475569"
                strokeWidth={2}
                points={pts.join(' ')}
              />
            ) : null
          )}

          {/* Live playhead vertical line */}
          <line
            x1={playheadX}
            x2={playheadX}
            y1={padT - 4}
            y2={height - padB + 8}
            stroke="#c84b31"
            strokeWidth={1.6}
            strokeDasharray="3 3"
          />

          {/* Interactive segment nodes */}
          {segments.map((seg, idx) => {
            const x = xOfMs(seg.start_ms);
            const hasIntensity = seg.intensity !== null && seg.intensity !== undefined;
            const y = hasIntensity ? yOfIntensity(seg.intensity!) : height - padB;
            const meta = getEmotionMeta(seg.emotion);
            const isAct = idx === activeIndex;
            const isHovered = hoveredPos === seg.position;

            return (
              <g
                key={seg.position}
                style={{ cursor: 'pointer' }}
                onClick={() => onSelectSegment(seg)}
                onMouseEnter={() => setHoveredPos(seg.position)}
                onMouseLeave={() => setHoveredPos(null)}
              >
                {(isAct || isHovered) && (
                  <circle
                    cx={x}
                    cy={y}
                    r={10}
                    fill="none"
                    stroke={isAct ? '#c84b31' : meta.color}
                    strokeWidth={2}
                  />
                )}
                <circle
                  cx={x}
                  cy={y}
                  r={hasIntensity ? 5.5 : 5}
                  fill={hasIntensity ? meta.color : '#fff'}
                  stroke={hasIntensity ? '#fff' : '#94a3b8'}
                  strokeWidth={2}
                  strokeDasharray={hasIntensity ? undefined : '2 2'}
                />
                <text
                  x={x}
                  y={Math.max(12, y - 10)}
                  textAnchor="middle"
                  fontSize="10"
                  fontWeight={isAct ? '700' : '500'}
                  fill={isAct ? '#c84b31' : '#475569'}
                >
                  #{seg.position + 1}
                  {sfxPositions?.has(seg.position) ? ' ♪' : ''}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {/* Hover / active detail strip */}
      <div
        style={{
          marginTop: 6,
          padding: '6px 10px',
          borderRadius: 6,
          background: 'var(--bg-canvas)',
          fontSize: 12,
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 10,
          flexWrap: 'wrap',
        }}
      >
        {hoveredSeg ? (
          <>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              <strong className="mono">#{hoveredSeg.position + 1}</strong>
              <span className="badge">{resolveSegmentRole(hoveredSeg, roleLookup)}</span>
              <span
                className="badge"
                style={{
                  color: getEmotionMeta(hoveredSeg.emotion).color,
                  background: getEmotionMeta(hoveredSeg.emotion).bg,
                }}
              >
                {getEmotionMeta(hoveredSeg.emotion).label}
              </span>
              <span>
                强度：
                <strong>
                  {hoveredSeg.intensity !== null && hoveredSeg.intensity !== undefined
                    ? hoveredSeg.intensity.toFixed(2)
                    : '未标注'}
                </strong>
              </span>
              <span style={{ color: 'var(--text-secondary)' }}>
                · 前置停顿 {hoveredSeg.gap_before_ms}ms（{hoveredSeg.gap_reason}）
              </span>
            </div>
            <div
              style={{
                color: 'var(--text-primary)',
                maxWidth: '100%',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              “{hoveredSeg.text}”
            </div>
          </>
        ) : (
          <span style={{ color: 'var(--text-muted)' }}>
            悬停或点击上方情绪节点可查看对应角色、剧本情绪强度与停顿原因并跳转试听。
          </span>
        )}
      </div>
    </div>
  );
};
