import React from 'react';
import type { ContentCheck } from '../types/moduleC';
import { buildDiffSpans, formatCer } from '../utils/text';

interface DiffViewerProps {
  contentCheck?: ContentCheck;
  fallbackExpected?: string;
}

export const DiffViewer: React.FC<DiffViewerProps> = ({ contentCheck, fallbackExpected }) => {
  if (!contentCheck) {
    return (
      <div className="diff-box">
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          本次质检未启用 ASR 内容核对（not_run）
        </span>
      </div>
    );
  }

  const normExp = contentCheck.normalized_expected ?? '';
  const normHyp = contentCheck.normalized_transcript ?? '';
  const diffs = contentCheck.differences ?? [];
  const { refSpans, hypSpans } = buildDiffSpans(normExp, normHyp, diffs);
  const hasRepeat = diffs.some((d) => d.possible_repeat);

  return (
    <div className="diff-box">
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <span className="badge">状态：{contentCheck.status}</span>
        <span className="badge badge-blue">CER：{formatCer(contentCheck.cer)}</span>
        {contentCheck.diagnostic_only && (
          <span className="badge badge-warn">诊断仅供参考 (diagnostic_only)</span>
        )}
        {hasRepeat && <span className="badge badge-danger">疑似相邻重复 (possible_repeat)</span>}
        {contentCheck.counts && (
          <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            替换 {contentCheck.counts.substitution} · 漏读 {contentCheck.counts.deletion} · 多读{' '}
            {contentCheck.counts.insertion}
          </span>
        )}
      </div>

      <div className="diff-line">
        <span className="diff-label">原剧本</span>
        <span>{contentCheck.expected_text || fallbackExpected || '—'}</span>
      </div>

      <div className="diff-line">
        <span className="diff-label">规范期待</span>
        <span>
          {refSpans.length ? (
            refSpans.map((span, idx) => {
              if (span.kind === 'deletion') {
                return (
                  <span key={idx} className="diff-del" title="疑似漏读">
                    {span.text}
                  </span>
                );
              }
              if (span.kind === 'substitution') {
                return (
                  <span key={idx} className="diff-sub" title="疑似错读">
                    {span.text}
                  </span>
                );
              }
              return <span key={idx}>{span.text}</span>;
            })
          ) : (
            <span style={{ color: 'var(--text-muted)' }}>—</span>
          )}
        </span>
      </div>

      <div className="diff-line">
        <span className="diff-label">转写识别</span>
        <span>
          {hypSpans.length ? (
            hypSpans.map((span, idx) => {
              if (span.kind === 'insertion') {
                return (
                  <span
                    key={idx}
                    className="diff-ins"
                    title={span.possibleRepeat ? '疑似重复' : '疑似多读'}
                  >
                    {span.text}
                  </span>
                );
              }
              if (span.kind === 'substitution') {
                return (
                  <span key={idx} className="diff-sub" title="疑似错读">
                    {span.text}
                  </span>
                );
              }
              return <span key={idx}>{span.text}</span>;
            })
          ) : (
            <span style={{ color: 'var(--text-muted)' }}>
              {contentCheck.transcript || '（无转写文本）'}
            </span>
          )}
        </span>
      </div>
    </div>
  );
};
