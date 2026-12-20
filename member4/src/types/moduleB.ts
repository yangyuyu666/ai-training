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
