import { describe, expect, it } from 'vitest';
import {
  buildDemoTimeline,
  buildSrtFromTimeline,
  findActiveSegmentIndex,
  formatSrtTimestamp,
} from '../timeline';
import { getExportUrl, listJobs } from '../../api/moduleB';
import { DEFAULT_CONFIG, type ServiceConfig } from '../../api/config';
import { demoStore } from '../../api/demoStore';

describe('Timeline & SRT utilities', () => {
  it('formats SRT timestamps accurately across seconds, minutes, and hours', () => {
    expect(formatSrtTimestamp(0)).toBe('00:00:00,000');
    expect(formatSrtTimestamp(65432)).toBe('00:01:05,432');
    expect(formatSrtTimestamp(3661005)).toBe('01:01:01,005');
    expect(formatSrtTimestamp(-10)).toBe('00:00:00,000');
  });

  it('highlights active segment and returns -1 inside silence gaps', () => {
    const job = demoStore.getBJob('b_demo_chidao_v1_0001');
    const tl = buildDemoTimeline(job, 'fixed');
    expect(tl.segments.length).toBeGreaterThanOrEqual(2);
    const first = tl.segments[0];
    const second = tl.segments[1];
    expect(second.start_ms - first.end_ms).toBe(250);

    expect(findActiveSegmentIndex(tl.segments, first.start_ms)).toBe(0);
    expect(findActiveSegmentIndex(tl.segments, first.end_ms + 50)).toBe(-1);
    expect(findActiveSegmentIndex(tl.segments, second.start_ms)).toBe(1);
    expect(findActiveSegmentIndex(tl.segments, tl.total_duration_ms + 100)).toBe(-1);
  });

  it('builds distinct fixed vs dynamic timelines and valid UTF-8 SRT in Demo mode', () => {
    const fixed = demoStore.getBExportTimeline('b_demo_chidao_v1_0001', 'fixed');
    const dynamic = demoStore.getBExportTimeline('b_demo_chidao_v1_0001', 'dynamic');
    expect(fixed.total_duration_ms).not.toBe(dynamic.total_duration_ms);
    const srt = buildSrtFromTimeline(dynamic);
    expect(srt).toContain('1\n00:00:00,000 -->');
    expect(srt).toContain('【旁白】');

    const demoConfig: ServiceConfig = { ...DEFAULT_CONFIG, dataMode: 'demo' };
    const srtUrl = getExportUrl(demoConfig, 'b_demo_chidao_v1_0001', 'srt', 'dynamic');
    expect(srtUrl).not.toContain('audio/wav');
  });

  it('builds Live proxy URLs with backwards-compatible fixed default and dynamic pace param', () => {
    const liveConfig: ServiceConfig = {
      ...DEFAULT_CONFIG,
      dataMode: 'live',
      connectionMode: 'proxy',
    };
    expect(getExportUrl(liveConfig, 'job123', 'wav')).toBe('/proxy/b/jobs/job123/export/wav');
    expect(getExportUrl(liveConfig, 'job123', 'wav', 'fixed')).toBe('/proxy/b/jobs/job123/export/wav');
    expect(getExportUrl(liveConfig, 'job123', 'mp3', 'dynamic')).toBe(
      '/proxy/b/jobs/job123/export/mp3?pace=dynamic'
    );
    expect(getExportUrl(liveConfig, 'job123', 'srt', 'dynamic')).toBe(
      '/proxy/b/jobs/job123/export/srt?pace=dynamic'
    );
    expect(getExportUrl(liveConfig, 'job123', 'wav', 'dynamic', 'on')).toBe(
      '/proxy/b/jobs/job123/export/wav?pace=dynamic&sfx=on'
    );
    expect(getExportUrl(liveConfig, 'job123', 'mp3', 'fixed', 'on')).toBe(
      '/proxy/b/jobs/job123/export/mp3?sfx=on'
    );
    const demoSfx = demoStore.getBExportTimeline('b_demo_chidao_v1_0001', 'dynamic', 'on');
    expect(demoSfx.sfx?.enabled).toBe(true);
  });

  it('lists jobs in Demo mode with preview text and counts', async () => {
    const demoConfig: ServiceConfig = { ...DEFAULT_CONFIG, dataMode: 'demo' };
    const listed = await listJobs(demoConfig);
    expect(listed.items.length).toBeGreaterThanOrEqual(2);
    expect(listed.items[0].segment_count).toBeGreaterThan(0);
    expect(listed.items[0].preview_text.length).toBeGreaterThan(0);
  });
});
