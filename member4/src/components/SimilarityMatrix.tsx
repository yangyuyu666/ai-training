import React from 'react';
import type { IdentityCheck } from '../types/moduleC';
import { formatCosine } from '../utils/text';

interface SimilarityMatrixProps {
  identity?: IdentityCheck;
  characterNames?: Record<string, string>;
}

export const SimilarityMatrix: React.FC<SimilarityMatrixProps> = ({
  identity,
  characterNames = {},
}) => {
  if (!identity) {
    return (
      <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>暂无声纹相似度数据</div>
    );
  }

  const scores = identity.reference_scores;
  const entries = scores
    ? Object.entries(scores).sort((a, b) => b[1] - a[1])
    : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <span className="badge">身份判定：{identity.status}</span>
        <span className="badge">目标相似度：{formatCosine(identity.self_similarity)}</span>
        <span
          className={`badge ${
            identity.margin !== null && identity.margin !== undefined && identity.margin < 0
              ? 'badge-danger'
              : 'badge-ok'
          }`}
        >
          角色区分余量 (margin)：{formatCosine(identity.margin)}
        </span>
      </div>

      {identity.margin !== null && identity.margin !== undefined && identity.margin < 0 && (
        <div className="alert alert-warn" style={{ padding: '7px 10px', fontSize: 12 }}>
          <span>
            注意：目标相似度低于竞争角色
            {identity.strongest_other_character_id
              ? ` (${characterNames[identity.strongest_other_character_id] || identity.strongest_other_character_id})`
              : ''}
            ，请优先核对剧本说话人归属或声音绑定。
          </span>
        </div>
      )}

      {entries.length > 0 ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {entries.map(([cid, score]) => {
            const isTarget = cid === identity.target_character_id;
            const isCompetitorWinning =
              !isTarget &&
              identity.self_similarity !== null &&
              identity.self_similarity !== undefined &&
              score >= identity.self_similarity;
            const widthPct = Math.max(4, Math.min(100, Math.round(((score + 0.2) / 1.2) * 100)));
            const barColor = isTarget
              ? 'var(--ok)'
              : isCompetitorWinning
                ? 'var(--warn)'
                : '#94a3b8';

            return (
              <div
                key={cid}
                style={{
                  display: 'grid',
                  gridTemplateColumns: '130px 1fr 68px',
                  alignItems: 'center',
                  gap: 10,
                  padding: '4px 8px',
                  borderRadius: 6,
                  border: isTarget
                    ? '1px solid #86efac'
                    : isCompetitorWinning
                      ? '1px solid #fcd34d'
                      : '1px solid transparent',
                  background: isTarget
                    ? '#f0fdf4'
                    : isCompetitorWinning
                      ? '#fffbeb'
                      : 'transparent',
                }}
              >
                <div style={{ fontSize: 12, fontWeight: isTarget ? 700 : 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {characterNames[cid] || cid}
                  {isTarget ? ' (目标)' : ''}
                </div>
                <div style={{ height: 8, background: 'var(--bg-subtle)', borderRadius: 999, overflow: 'hidden' }}>
                  <div style={{ width: `${widthPct}%`, height: '100%', background: barColor }} />
                </div>
                <div className="mono" style={{ fontSize: 12, textAlign: 'right' }}>
                  {formatCosine(score)}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          当前无角色对照分数矩阵（可能因音频证据不足留空）。
        </div>
      )}
    </div>
  );
};
