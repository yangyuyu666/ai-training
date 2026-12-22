export interface HealthB {
  database: string;
  worker: boolean;
  inference_pid: number | null;
  idle_seconds: number | null;
  model_files: boolean;
  ffmpeg: boolean;
}

export interface VoiceProfile {
  voice_id: string;
  version: number;
  gender?: string;
  label?: string;
}

export type BindingsMap = Record<string, string>;

export interface JobDelivery {
  instruction: string;
}

export interface JobSegmentInput {
  segment_id: string;
  character_id: string;
  text: string;
  emotion?: string | null;
  intensity?: number | null;
  delivery?: JobDelivery | null;
}

export interface JobSubmission {
  project_id: string;
  script_version: number | string;
  segments: JobSegmentInput[];
  require_review?: boolean;
}

export interface JobSubmitResponse {
  job_id: string;
}

export type ReviewAction = 'accept' | 'retry' | 'manual';

export interface ReviewDecisionPayload {
  action: ReviewAction;
  reason?: string;
  instruction?: string;
  synthesis_text?: string;
  speed?: number;
  selected_attempt?: number;
}

export interface CandidateRecord {
  attempt: number;
  url: string;
  text: string;
  synthesis_text: string;
  character_id: string;
  voice_id: string;
  voice_profile_version?: number;
  reference_sha256?: string;
  script_version: number | string;
  project_id?: string;
  intensity?: number | null;
  speed?: number;
  cache_hit: boolean;
  elapsed_seconds: number;
  duration_seconds: number;
  model_load_seconds?: number | null;
  peak_cuda_mib?: number | null;
  review: ReviewDecisionPayload | null;
  review_history: ReviewDecisionPayload[];
}

export type JobSegmentState = 'pending' | 'review' | 'accepted' | 'manual';

export interface JobSegmentStatus {
  position: number;
  state: JobSegmentState;
  attempt: number;
  input: JobSegmentInput & {
    voice_id?: string;
    voice_snapshot?: unknown;
  };
  candidates: CandidateRecord[];
}

export interface JobMetrics {
  generated_candidates: number;
  cache_hits: number;
  synthesis_seconds: number;
  generated_audio_seconds: number;
  rtf: number | null;
  retry_synthesis_seconds: number;
  peak_cuda_mib: number | null;
}

export type JobState =
  | 'queued'
  | 'running'
  | 'awaiting_review'
  | 'manual_review'
  | 'completed'
  | 'cancelled'
  | 'failed';

export interface JobStatusResponse {
  job_id: string;
  state: JobState;
  cancel_requested: boolean;
  project_id: string;
  chapter_id: string | null;
  script_version: number | string;
  error: string | null;
  segments: JobSegmentStatus[];
  metrics: JobMetrics;
}

export interface JobSummaryItem {
  job_id: string;
  state: JobState;
  project_id: string;
  chapter_id: string | null;
  script_version: number | string;
  segment_count: number;
  accepted_count: number;
  preview_text: string;
}

export interface JobListResponse {
  items: JobSummaryItem[];
}

export type ExportPace = 'fixed' | 'dynamic';
export type ExportSfxMode = 'off' | 'on';
export type ExportFormat = 'wav' | 'mp3' | 'srt' | 'timeline';

export interface TimelineSfxEvent {
  position: number;
  segment_id: string;
  effect_id: string;
  label_zh: string;
  source: 'rule_match' | 'explicit';
  matched_keyword: string;
  offset_ms: number;
  start_ms: number;
  duration_ms: number;
  gain_db: number;
  reason: string;
  asset_sha256: string;
}

export interface TimelineSfxSuppressed {
  position: number;
  segment_id: string;
  effect_id: string;
  keyword: string;
  negation: string;
  reason: string;
}

export interface TimelineSfxSummary {
  enabled: boolean;
  mode: string;
  rule_version: string;
  catalog_count: number;
  events: TimelineSfxEvent[];
  suppressed: TimelineSfxSuppressed[];
  warnings: string[];
}

export interface TimelineSegment {
  position: number;
  segment_id: string;
  attempt: number;
  character_id: string;
  voice_id: string;
  role: string;
  text: string;
  synthesis_text: string;
  emotion: string | null;
  intensity: number | null;
  instruction: string;
  gap_before_ms: number;
  target_gap_ms: number;
  gap_rule: string;
  gap_reason: string;
  gap_compensated: boolean;
  leading_silence_ms: number;
  trailing_silence_ms: number;
  duration_ms: number;
  start_ms: number;
  end_ms: number;
}

export interface ExportTimelineResponse {
  schema_version: number;
  rule_version: string;
  job_id: string;
  project_id: string;
  chapter_id: string | null;
  script_version: number | string;
  pace: ExportPace;
  sample_rate: number;
  total_frames: number;
  total_duration_ms: number;
  segments: TimelineSegment[];
  sfx?: TimelineSfxSummary;
}
