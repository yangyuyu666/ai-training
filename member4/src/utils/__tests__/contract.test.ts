import { describe, expect, it, vi } from 'vitest';
import {
  buildDiffSpans,
  formatCer,
  formatCosine,
  formatDeltaCer,
  sliceUnicode,
  validateRetryPayload,
} from '../text';
import { buildBJobSubmission } from '../export';
import { resolveQualityAudioUrl } from '../../api/moduleC';
import { DEFAULT_CONFIG, type ServiceConfig } from '../../api/config';
import { requestJson } from '../../api/client';
import type { ScriptResponse } from '../../types/moduleA';

describe('Module A Unicode slicing & B export contract', () => {
  it('slices text by Unicode code points instead of UTF-16 code units', () => {
    // '🚀' occupies 2 UTF-16 code units (surrogate pair), 1 Unicode code point
    const text = '第一章🚀“出发！”';
    expect(text.length).toBe(10); // UTF-16 length
    expect(sliceUnicode(text, 0, 4)).toBe('第一章🚀');
    expect(sliceUnicode(text, 4, 9)).toBe('“出发！”');
  });

  it('skips speakable=false segments and preserves ordinal order when building B job payload', () => {
    const script: ScriptResponse = {
      chapter_id: 'ch1',
      project_id: 'proj1',
      script_version: 2,
      status: 'ready',
      error: null,
      summary: '',
      analysis_meta: null,
      segments: [
        {
          id: 's2',
          chapter_id: 'ch1',
          ordinal: 2,
          start: 5,
          end: 10,
          raw_text: '“走了。”',
          text: '走了。',
          type: 'dialogue',
          character_id: 'c1',
          emotion: 'neutral',
          intensity: 0.5,
          instruction: '自然朗读',
          needs_review: false,
          review_reason: '',
          annotation_source: 'llm',
          version: 1,
          speakable: true,
        },
        {
          id: 's1',
          chapter_id: 'ch1',
          ordinal: 1,
          start: 0,
          end: 5,
          raw_text: '第一章\n',
          text: '',
          type: 'narration',
          character_id: 'narr',
          emotion: 'neutral',
          intensity: 0,
          instruction: '',
          needs_review: false,
          review_reason: '',
          annotation_source: 'human',
          version: 1,
          speakable: false,
        },
      ],
    };

    const { submission, skippedCount } = buildBJobSubmission(script, true);
    expect(skippedCount).toBe(1);
    expect(submission.segments).toHaveLength(1);
    expect(submission.segments[0].segment_id).toBe('s2');
    expect(submission.segments[0].delivery?.instruction).toBe('自然朗读');
  });
});

describe('Module B retry payload validation', () => {
  it('blocks retries when attempt >= 2', () => {
    const res = validateRetryPayload(
      { attempt: 2, speed: 1.0, instruction: '自然', synthesis_text: '你好' },
      { field: 'speed', speed: 0.9, instruction: '自然', synthesis_text: '你好', reason: 'test' }
    );
    expect(res.valid).toBe(false);
  });

  it('requires retry adjustment to actually change the chosen field', () => {
    const unchanged = validateRetryPayload(
      { attempt: 0, speed: 0.9, instruction: '自然', synthesis_text: '你好' },
      { field: 'speed', speed: 0.9, instruction: '自然', synthesis_text: '你好', reason: 'test' }
    );
    expect(unchanged.valid).toBe(false);

    const changed = validateRetryPayload(
      { attempt: 0, speed: 1.0, instruction: '自然', synthesis_text: '你好' },
      { field: 'speed', speed: 0.9, instruction: '自然', synthesis_text: '你好', reason: '降速' }
    );
    expect(changed.valid).toBe(true);
    if (changed.valid) {
      expect(changed.payload).toEqual({ action: 'retry', speed: 0.9, reason: '降速' });
    }
  });
});

describe('Module C formatting and diff spans', () => {
  it('formats CER, raw cosine similarity, and delta CER per spec', () => {
    expect(formatCer(null)).toBe('未测');
    expect(formatCer(0.2857142857)).toBe('28.57%');
    expect(formatCosine(0.78050822)).toBe('0.7805');
    expect(formatCosine(-0.659669)).toBe('-0.6597');
    expect(formatDeltaCer(-0.2857142857)).toBe('-28.57 pp');
  });

  it('builds deletion and possible_repeat insertion spans accurately', () => {
    const deletion = buildDiffSpans('你明明答应过我为什么还要骗我', '你明明答应过我为什么', [
      {
        type: 'deletion',
        expected: '还要骗我',
        recognized: '',
        ref_start: 10,
        ref_end: 14,
        hyp_start: 10,
        hyp_end: 10,
      },
    ]);
    expect(deletion.refSpans).toEqual([
      { text: '你明明答应过我为什么', kind: 'equal' },
      { text: '还要骗我', kind: 'deletion' },
    ]);

    const repeat = buildDiffSpans(
      '你明明答应过我为什么还要骗我',
      '你明明答应过我为什么还要骗我你明明答应过我为什么还要骗我',
      [
        {
          type: 'insertion',
          expected: '',
          recognized: '你明明答应过我为什么还要骗我',
          ref_start: 0,
          ref_end: 0,
          hyp_start: 0,
          hyp_end: 14,
          possible_repeat: true,
        },
      ]
    );
    expect(repeat.hypSpans[0]).toEqual({
      text: '你明明答应过我为什么还要骗我',
      kind: 'insertion',
      possibleRepeat: true,
    });
  });
});

describe('Live backend connectivity helpers', () => {
  it('rewrites live B audio URLs through /proxy/b and prefixes C replay paths with /proxy/c', () => {
    const liveProxyCfg: ServiceConfig = {
      ...DEFAULT_CONFIG,
      dataMode: 'live',
      connectionMode: 'proxy',
    };
    expect(
      resolveQualityAudioUrl(liveProxyCfg, 'http://127.0.0.1:8001/jobs/j1/segments/0/candidates/0')
    ).toBe('/proxy/b/jobs/j1/segments/0/candidates/0');

    expect(
      resolveQualityAudioUrl(liveProxyCfg, '/api/quality/jobs/j1/segments/0/candidates/0/audio')
    ).toBe('/proxy/c/api/quality/jobs/j1/segments/0/candidates/0/audio');

    const liveDirectCfg: ServiceConfig = {
      ...DEFAULT_CONFIG,
      dataMode: 'live',
      connectionMode: 'direct',
    };
    expect(
      resolveQualityAudioUrl(liveDirectCfg, 'http://127.0.0.1:8001/jobs/j1/segments/0/candidates/0')
    ).toBe('http://127.0.0.1:8001/jobs/j1/segments/0/candidates/0');
  });

  it('omits Content-Type on GET requests (avoiding CORS preflight) and sends it on JSON POST', async () => {
    const fetchSpy = vi.fn().mockImplementation(() =>
      Promise.resolve(
        new Response(JSON.stringify({ status: 'ok' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      )
    );
    vi.stubGlobal('fetch', fetchSpy);

    try {
      await requestJson('/proxy/c/health');
      const getCallHeaders = fetchSpy.mock.calls[0][1]?.headers as Record<string, string>;
      expect(getCallHeaders['Content-Type']).toBeUndefined();

      await requestJson('/proxy/a/projects/import', {
        method: 'POST',
        body: JSON.stringify({ title: 't', text: 'x' }),
      });
      const postCallHeaders = fetchSpy.mock.calls[1][1]?.headers as Record<string, string>;
      expect(postCallHeaders['Content-Type']).toBe('application/json');
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
