import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Download, Pause, Play, Subtitles, Volume2 } from 'lucide-react';
import type { ServiceConfig } from '../api/config';
import { ApiError } from '../api/client';
import { getExportTimeline, getExportUrl } from '../api/moduleB';
import type {
  ExportPace,
  ExportSfxMode,
  ExportTimelineResponse,
  TimelineSegment,
  TimelineSfxEvent,
} from '../types/moduleB';
import {
  findActiveSegmentIndex,
  formatClockMs,
  getEmotionMeta,
  resolveSegmentRole,
} from '../utils/timeline';
import { EmotionCurveChart } from './EmotionCurveChart';

interface AudiobookSyncPlayerProps {
  config: ServiceConfig;
  jobId: string;
  roleLookup?: Record<string, string>;
}

export const AudiobookSyncPlayer: React.FC<AudiobookSyncPlayerProps> = ({
  config,
  jobId,
  roleLookup,
}) => {
  const [pace, setPace] = useState<ExportPace>('dynamic');
  const [sfx, setSfx] = useState<ExportSfxMode>('off');
  const [timeline, setTimeline] = useState<ExportTimelineResponse | null>(null);
  const [timelineLoading, setTimelineLoading] = useState(false);
  const [timelineError, setTimelineError] = useState<string | null>(null);

  const [playing, setPlaying] = useState(false);
  const [currentTimeMs, setCurrentTimeMs] = useState(0);
  const [durationMs, setDurationMs] = useState(0);
  const [rate, setRate] = useState(1);
  const [followAlong, setFollowAlong] = useState(true);
  const [audioError, setAudioError] = useState<string | null>(null);

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const cueRefs = useRef<Record<number, HTMLButtonElement | null>>({});
  const requestSeqRef = useRef(0);
  const pendingSeekMsRef = useRef<number | null>(null);
  const pendingAutoPlayRef = useRef(false);
  const lastActivePositionRef = useRef<number | null>(null);
  const prevJobIdRef = useRef<string>(jobId);

  // Use WAV for synced playback (frame-exact with timeline), while still offering MP3 download.
  const playbackPace: ExportPace = timelineError ? 'fixed' : pace;
  const playbackSfx: ExportSfxMode = timelineError ? 'off' : sfx;
  const audioSrc = useMemo(
    () => getExportUrl(config, jobId, 'wav', playbackPace, playbackSfx),
    [config, jobId, playbackPace, playbackSfx]
  );
  const mp3Url = useMemo(
    () => getExportUrl(config, jobId, 'mp3', playbackPace, playbackSfx),
    [config, jobId, playbackPace, playbackSfx]
  );
  const srtUrl = useMemo(
    () => getExportUrl(config, jobId, 'srt', playbackPace, 'off'),
    [config, jobId, playbackPace]
  );

  // Load timeline for current (jobId, pace, sfx) with AbortController + sequence guard
  useEffect(() => {
    const seq = ++requestSeqRef.current;
    const controller = new AbortController();
    const sameJob = prevJobIdRef.current === jobId;
    prevJobIdRef.current = jobId;

    const positionToRestore = sameJob ? lastActivePositionRef.current : null;
    if (!sameJob) {
      lastActivePositionRef.current = null;
      pendingSeekMsRef.current = null;
      pendingAutoPlayRef.current = false;
      setCurrentTimeMs(0);
      setDurationMs(0);
      setPlaying(false);
    }

    setTimelineLoading(true);
    setTimelineError(null);

    getExportTimeline(config, jobId, pace, controller.signal, sfx)
      .then((data) => {
        if (seq !== requestSeqRef.current) return;
        setTimeline(data);
        setTimelineError(null);
        setDurationMs(data.total_duration_ms);
        if (positionToRestore !== null) {
          const matched = data.segments.find((s) => s.position === positionToRestore);
          if (matched) {
            setCurrentTimeMs(matched.start_ms);
            const el = audioRef.current;
            if (el && el.readyState >= 1) {
              el.currentTime = matched.start_ms / 1000;
              pendingSeekMsRef.current = null;
              if (pendingAutoPlayRef.current) {
                pendingAutoPlayRef.current = false;
                void el
                  .play()
                  .then(() => setPlaying(true))
                  .catch(() => setPlaying(false));
              }
            } else {
              pendingSeekMsRef.current = matched.start_ms;
            }
          }
        }
      })
      .catch((err) => {
        if (seq !== requestSeqRef.current) return;
        if (err instanceof ApiError && err.code === 'ABORTED') return;
        setTimeline(null);
        setTimelineError(
          err instanceof Error
            ? `后端暂不支持动态节奏/时间轴扩展（${err.message}），已回退至基础播放器`
            : '后端暂不支持动态节奏/时间轴扩展，已回退至基础播放器'
        );
      })
      .finally(() => {
        if (seq === requestSeqRef.current) {
          setTimelineLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [config, jobId, pace, sfx]);

  // Reload audio element when src changes, preserving pending seek/play across pace toggle
  useEffect(() => {
    const el = audioRef.current;
    setAudioError(null);
    if (!el) return;
    el.pause();
    setPlaying(false);
    el.load();
  }, [audioSrc]);

  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.playbackRate = rate;
    }
  }, [rate]);

  const activeIndex = useMemo(
    () => (timeline ? findActiveSegmentIndex(timeline.segments, currentTimeMs) : -1),
    [timeline, currentTimeMs]
  );

  const activeSegment = activeIndex >= 0 && timeline ? timeline.segments[activeIndex] : null;

  useEffect(() => {
    if (activeSegment) {
      lastActivePositionRef.current = activeSegment.position;
    }
  }, [activeSegment]);

  // Smooth auto-scroll when follow-along is enabled
  useEffect(() => {
    if (!followAlong || !activeSegment) return;
    const node = cueRefs.current[activeSegment.position];
    if (node && typeof node.scrollIntoView === 'function') {
      node.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [followAlong, activeSegment]);

  const handlePaceChange = (nextPace: ExportPace) => {
    if (nextPace === pace) return;
    if (activeSegment) {
      lastActivePositionRef.current = activeSegment.position;
    }
    pendingAutoPlayRef.current = playing;
    setPace(nextPace);
  };

  const handleSfxChange = (nextSfx: ExportSfxMode) => {
    if (nextSfx === sfx) return;
    if (activeSegment) {
      lastActivePositionRef.current = activeSegment.position;
    }
    pendingAutoPlayRef.current = playing;
    setSfx(nextSfx);
  };

  const sfxEventByPos = useMemo(() => {
    const map = new Map<number, TimelineSfxEvent>();
    for (const ev of timeline?.sfx?.events || []) {
      map.set(ev.position, ev);
    }
    return map;
  }, [timeline]);

  const sfxPositions = useMemo(() => new Set(sfxEventByPos.keys()), [sfxEventByPos]);

  const seekToMs = async (targetMs: number, shouldPlay = true) => {
    const el = audioRef.current;
    const clampedMs = Math.max(0, targetMs);
    setCurrentTimeMs(clampedMs);
    setAudioError(null);
    if (!el) return;
    if (el.readyState >= 1) {
      el.currentTime = clampedMs / 1000;
      if (shouldPlay) {
        try {
          await el.play();
          setPlaying(true);
        } catch (err) {
          setPlaying(false);
          setAudioError(err instanceof Error ? err.message : '音频播放失败');
        }
      }
    } else {
      pendingSeekMsRef.current = clampedMs;
      pendingAutoPlayRef.current = shouldPlay;
      el.load();
    }
  };

  const handleSelectSegment = (seg: TimelineSegment) => {
    lastActivePositionRef.current = seg.position;
    void seekToMs(seg.start_ms, true);
  };

  const togglePlay = async () => {
    const el = audioRef.current;
    if (!el) return;
    setAudioError(null);
    if (playing) {
      el.pause();
      setPlaying(false);
    } else {
      try {
        if (el.error || el.readyState === 0) {
          el.load();
        }
        await el.play();
        setPlaying(true);
      } catch (err) {
        setPlaying(false);
        setAudioError(err instanceof Error ? err.message : '音频播放失败');
      }
    }
  };

  const handleDownloadTimelineJson = () => {
    if (!timeline) return;
    const blob = new Blob([JSON.stringify(timeline, null, 2)], {
      type: 'application/json;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `timeline-${jobId.slice(0, 8)}-${timeline.pace}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const totalGapMs = useMemo(
    () => (timeline ? timeline.segments.reduce((acc, s) => acc + s.gap_before_ms, 0) : 0),
    [timeline]
  );

  const effectiveDurationMs = durationMs || timeline?.total_duration_ms || 1;

  return (
    <div
      className="alert alert-ok"
      style={{ marginBottom: 16, flexDirection: 'column', gap: 12, alignItems: 'stretch' }}
    >
      {/* Header + Pace Switch + Downloads */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          width: '100%',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 8,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <strong>整章有声书同步播放器（句级同步）</strong>
          <div className="mode-switch" role="group" aria-label="停顿节奏模式">
            <button
              type="button"
              className={pace === 'fixed' ? 'active' : ''}
              onClick={() => handlePaceChange('fixed')}
              disabled={Boolean(timelineError)}
            >
              固定节奏 (250ms)
            </button>
            <button
              type="button"
              className={pace === 'dynamic' ? 'active' : ''}
              onClick={() => handlePaceChange('dynamic')}
              disabled={Boolean(timelineError)}
            >
              剧情动态停顿
            </button>
          </div>
          <div className="mode-switch" role="group" aria-label="场景音效开关">
            <button
              type="button"
              className={sfx === 'off' ? 'active' : ''}
              onClick={() => handleSfxChange('off')}
              disabled={Boolean(timelineError)}
            >
              纯人声 (干声)
            </button>
            <button
              type="button"
              className={sfx === 'on' ? 'active' : ''}
              onClick={() => handleSfxChange('on')}
              disabled={Boolean(timelineError)}
            >
              场景音效 (规则匹配)
            </button>
          </div>
          {timeline && (
            <span className="badge badge-brand">
              总长 {formatClockMs(timeline.total_duration_ms)} · 停顿合计 {totalGapMs}ms
            </span>
          )}
        </div>

        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <a
            className="btn btn-sm"
            href={audioSrc}
            download={`audiobook-${jobId.slice(0, 8)}-${playbackPace}${playbackSfx === 'on' ? '-sfx' : ''}.wav`}
          >
            <Download size={13} />
            <span>WAV</span>
          </a>
          <a
            className="btn btn-sm btn-primary"
            href={mp3Url}
            download={`audiobook-${jobId.slice(0, 8)}-${playbackPace}${playbackSfx === 'on' ? '-sfx' : ''}.mp3`}
          >
            <Download size={13} />
            <span>MP3</span>
          </a>
          {!timelineError && (
            <>
              <a
                className="btn btn-sm"
                href={srtUrl}
                download={`audiobook-${jobId.slice(0, 8)}-${playbackPace}.srt`}
              >
                <Subtitles size={13} />
                <span>下载 SRT</span>
              </a>
              <button
                type="button"
                className="btn btn-sm"
                disabled={!timeline}
                onClick={handleDownloadTimelineJson}
              >
                <Download size={13} />
                <span>时间轴 JSON</span>
              </button>
            </>
          )}
        </div>
      </div>

      {timelineError && (
        <div style={{ fontSize: 12, color: 'var(--warn, #b45309)' }}>{timelineError}</div>
      )}

      {sfx === 'on' && timeline?.sfx && !timelineError && (
        <div
          style={{
            padding: '6px 10px',
            borderRadius: 8,
            background: '#fffbeb',
            border: '1px solid #fde68a',
            fontSize: 12,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 8,
          }}
        >
          <span>
            <strong>场景音效（规则匹配 · CC0 本地白名单）：</strong>
            命中 <strong>{timeline.sfx.events.length}</strong> 处叠加，否定词拦截{' '}
            <strong>{timeline.sfx.suppressed.length}</strong> 处（不延长时间轴，C 仍质检纯人声）
          </span>
          {timeline.sfx.suppressed.length > 0 && (
            <span style={{ fontSize: 11, color: '#92400e' }}>
              已拦截：
              {timeline.sfx.suppressed
                .map((s) => `#${s.position + 1}「${s.negation}…${s.keyword}」`)
                .join('、')}
            </span>
          )}
        </div>
      )}

      {/* Main synced audio bar */}
      <div
        className="audio-bar"
        style={{
          width: '100%',
          background: 'var(--bg-surface, #fff)',
          border: '1px solid var(--border-subtle)',
          borderRadius: 8,
          padding: '8px 10px',
        }}
      >
        <audio
          ref={audioRef}
          src={audioSrc}
          preload="metadata"
          onLoadedMetadata={() => {
            const el = audioRef.current;
            if (!el) return;
            if (Number.isFinite(el.duration) && el.duration > 0) {
              setDurationMs(Math.round(el.duration * 1000));
            }
            el.playbackRate = rate;
            if (pendingSeekMsRef.current !== null) {
              el.currentTime = pendingSeekMsRef.current / 1000;
              setCurrentTimeMs(pendingSeekMsRef.current);
              pendingSeekMsRef.current = null;
            }
            if (pendingAutoPlayRef.current) {
              pendingAutoPlayRef.current = false;
              void el
                .play()
                .then(() => setPlaying(true))
                .catch(() => setPlaying(false));
            }
          }}
          onTimeUpdate={() => {
            if (audioRef.current) {
              setCurrentTimeMs(Math.round(audioRef.current.currentTime * 1000));
            }
          }}
          onEnded={() => setPlaying(false)}
          onPause={() => setPlaying(false)}
          onPlay={() => setPlaying(true)}
          onError={() => {
            setPlaying(false);
            setAudioError('整章音频加载失败，请确认 B 后端在线且任务已完成。');
          }}
        />

        <button
          type="button"
          className="btn btn-sm btn-primary"
          onClick={() => void togglePlay()}
          aria-label={playing ? '暂停整章' : '播放整章'}
        >
          {playing ? <Pause size={13} /> : <Play size={13} />}
          <span>{playing ? '暂停' : '播放整章'}</span>
        </button>

        <input
          type="range"
          className="audio-scrubber"
          min={0}
          max={effectiveDurationMs}
          step={20}
          value={Math.min(currentTimeMs, effectiveDurationMs)}
          onChange={(e) => {
            const nextMs = Number(e.target.value);
            setCurrentTimeMs(nextMs);
            if (audioRef.current) {
              audioRef.current.currentTime = nextMs / 1000;
            }
          }}
          aria-label="整章播放进度"
        />

        <span className="mono" style={{ fontSize: 11, color: 'var(--text-secondary)' }}>
          {formatClockMs(currentTimeMs)} / {formatClockMs(effectiveDurationMs)}
        </span>

        <select
          className="select"
          style={{ width: 'auto', padding: '2px 6px', fontSize: 11 }}
          value={rate}
          onChange={(e) => setRate(Number(e.target.value))}
          aria-label="试听倍速"
        >
          <option value={0.75}>0.75x</option>
          <option value={1}>1.0x</option>
          <option value={1.25}>1.25x</option>
          <option value={1.5}>1.5x</option>
        </select>

        <label
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 4,
            fontSize: 12,
            cursor: 'pointer',
            marginLeft: 4,
          }}
        >
          <input
            type="checkbox"
            checked={followAlong}
            onChange={(e) => setFollowAlong(e.target.checked)}
          />
          <span>自动跟读</span>
        </label>

        <span
          className={`badge ${activeSegment ? 'badge-brand' : ''}`}
          style={{ marginLeft: 'auto' }}
        >
          <Volume2 size={11} style={{ marginRight: 3, verticalAlign: 'middle' }} />
          {activeSegment
            ? `当前：${resolveSegmentRole(activeSegment, roleLookup)} (#${activeSegment.position + 1})`
            : playing
              ? '静音停顿中'
              : '未在朗读区'}
        </span>
      </div>

      {audioError && <div style={{ fontSize: 12, color: 'var(--danger)' }}>{audioError}</div>}

      {/* Synchronized sentence-level subtitle list */}
      {timeline && !timelineError && (
        <div
          style={{
            padding: 10,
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
              marginBottom: 8,
              flexWrap: 'wrap',
              gap: 6,
            }}
          >
            <strong style={{ fontSize: 13 }}>
              句级同步字幕（{timeline.segments.length} 句 · 点击任意句跳转）
            </strong>
            <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>
              {timelineLoading ? '正在切换节奏时间轴…' : '试听采用 24kHz WAV 以与时间轴帧级对齐'}
            </span>
          </div>

          <div
            style={{
              maxHeight: 230,
              overflowY: 'auto',
              display: 'flex',
              flexDirection: 'column',
              gap: 6,
              paddingRight: 2,
            }}
          >
            {timeline.segments.map((seg, idx) => {
              const isAct = idx === activeIndex;
              const emo = getEmotionMeta(seg.emotion);
              const roleName = resolveSegmentRole(seg, roleLookup);
              const sfxEv = sfx === 'on' ? sfxEventByPos.get(seg.position) : undefined;
              return (
                <button
                  key={seg.position}
                  ref={(el) => {
                    cueRefs.current[seg.position] = el;
                  }}
                  type="button"
                  onClick={() => handleSelectSegment(seg)}
                  style={{
                    textAlign: 'left',
                    padding: '8px 10px',
                    borderRadius: 8,
                    border: isAct
                      ? '1.5px solid var(--brand)'
                      : '1px solid var(--border-subtle)',
                    background: isAct ? '#fff7f5' : 'var(--bg-canvas)',
                    cursor: 'pointer',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 4,
                    transition: 'background 0.15s, border-color 0.15s',
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      flexWrap: 'wrap',
                      gap: 6,
                      fontSize: 11,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      <span className="mono" style={{ fontWeight: 700, color: isAct ? 'var(--brand)' : undefined }}>
                        #{seg.position + 1}
                      </span>
                      <span className="mono" style={{ color: 'var(--text-muted)' }}>
                        {formatClockMs(seg.start_ms)} – {formatClockMs(seg.end_ms)}
                      </span>
                      <span className="badge">{roleName}</span>
                      <span
                        className="badge"
                        style={{ color: emo.color, background: emo.bg }}
                      >
                        {emo.label}
                        {seg.intensity !== null && seg.intensity !== undefined
                          ? ` ${seg.intensity.toFixed(2)}`
                          : ''}
                      </span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexWrap: 'wrap' }}>
                      {sfxEv && (
                        <span
                          className="badge"
                          title={sfxEv.reason}
                          style={{ fontSize: 10, background: '#fef3c7', color: '#92400e' }}
                        >
                          ♪ 规则匹配：{sfxEv.label_zh} ({sfxEv.offset_ms >= 0 ? '+' : ''}
                          {sfxEv.offset_ms}ms)
                        </span>
                      )}
                      <span
                        className="badge"
                        title={seg.gap_reason}
                        style={{ fontSize: 10 }}
                      >
                        句前 +{seg.gap_before_ms}ms · {seg.gap_rule}
                      </span>
                    </div>
                  </div>
                  <div
                    style={{
                      fontSize: 13,
                      fontWeight: isAct ? 700 : 500,
                      color: 'var(--text-primary)',
                    }}
                  >
                    {seg.text}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Interactive Emotion Curve */}
      {timeline && !timelineError && (
        <EmotionCurveChart
          segments={timeline.segments}
          totalDurationMs={timeline.total_duration_ms}
          currentTimeMs={currentTimeMs}
          activeIndex={activeIndex}
          roleLookup={roleLookup}
          sfxPositions={sfx === 'on' ? sfxPositions : undefined}
          onSelectSegment={handleSelectSegment}
        />
      )}
    </div>
  );
};
