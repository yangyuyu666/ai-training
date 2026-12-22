import React, { useEffect, useRef, useState } from 'react';
import { Download, Pause, Play, Volume2 } from 'lucide-react';

interface AudioPlayerProps {
  src: string | null | undefined;
  label?: string;
  compact?: boolean;
  preload?: 'none' | 'metadata' | 'auto';
  downloadName?: string;
}

function fmtTime(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return '0:00';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

export const AudioPlayer: React.FC<AudioPlayerProps> = ({
  src,
  label,
  compact = false,
  preload = 'metadata',
  downloadName,
}) => {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [rate, setRate] = useState(1);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setPlaying(false);
    setCurrentTime(0);
    setDuration(0);
    setErrorMsg(null);
    if (audioRef.current) {
      audioRef.current.pause();
      if (preload !== 'none') {
        audioRef.current.load();
      }
    }
  }, [src, preload]);

  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.playbackRate = rate;
    }
  }, [rate]);

  if (!src) {
    return (
      <div className="audio-bar" style={{ opacity: 0.72 }}>
        <Volume2 size={14} />
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          {label ? `${label}：` : ''}暂无可播放音频（缓存缺失或尚未生成）
        </span>
      </div>
    );
  }

  const togglePlay = async () => {
    const el = audioRef.current;
    if (!el) return;
    setErrorMsg(null);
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
        setErrorMsg(err instanceof Error ? err.message : '音频播放失败');
      }
    }
  };

  return (
    <div className="audio-bar" style={compact ? { padding: '5px 8px' } : undefined}>
      <audio
        ref={audioRef}
        src={src}
        preload={preload}
        onTimeUpdate={() => setCurrentTime(audioRef.current?.currentTime || 0)}
        onLoadedMetadata={() => setDuration(audioRef.current?.duration || 0)}
        onEnded={() => setPlaying(false)}
        onError={() => {
          setPlaying(false);
          setErrorMsg('音频加载失败（404/409 哈希校验失败或服务不可达）');
        }}
      />

      <button
        type="button"
        className="btn btn-sm btn-primary"
        onClick={() => void togglePlay()}
        aria-label={playing ? '暂停' : '播放'}
      >
        {playing ? <Pause size={13} /> : <Play size={13} />}
        {label && !compact && <span>{label}</span>}
      </button>

      <input
        type="range"
        className="audio-scrubber"
        min={0}
        max={duration || 1}
        step={0.05}
        value={Math.min(currentTime, duration || 1)}
        onChange={(e) => {
          const next = Number(e.target.value);
          if (audioRef.current) audioRef.current.currentTime = next;
          setCurrentTime(next);
        }}
        aria-label="播放进度"
      />

      <span className="mono" style={{ fontSize: 11, color: 'var(--text-secondary)' }}>
        {fmtTime(currentTime)} / {fmtTime(duration)}
      </span>

      <select
        className="select"
        style={{ width: 'auto', padding: '2px 6px', fontSize: 11 }}
        value={rate}
        onChange={(e) => setRate(Number(e.target.value))}
        title="仅改变浏览器试听倍速，不改动原音频文件"
        aria-label="试听倍速"
      >
        <option value={0.75}>0.75x</option>
        <option value={1}>1.0x</option>
        <option value={1.25}>1.25x</option>
        <option value={1.5}>1.5x</option>
      </select>

      {downloadName && (
        <a
          className="btn btn-sm"
          href={src}
          download={downloadName}
          title="下载音频"
        >
          <Download size={13} />
        </a>
      )}

      {errorMsg && (
        <span style={{ fontSize: 11, color: 'var(--danger)', width: '100%' }}>{errorMsg}</span>
      )}
    </div>
  );
};
