export interface HealthC {
  status: string;
  jobs: number;
}

export type QualityJobMode = 'replay' | 'offline' | 'live' | string;

export interface QualityJob {
  job_id: string;
  base_url: string;
  state: string;
  mode: QualityJobMode;
  updated_at: string;
  segment_count: number;
  accepted_count: number;
  manual_count: number;
  attempt_count: number;
  retry_count: number;
}

export interface QualityJobsResponse {
  items: QualityJob[];
  limit: number;
  offset: number;
}

export interface QualitySegmentSummary {
  job_id: string;
  position: number;
  state: string;
  attempt: number;
  segment_id: string;
  character_id: string;
  issue: string | null;
  suggestion: string | null;
  assessed_at: string | null;
  self_similarity: number | null;
  margin: number | null;
  cer: number | null;
  text: string;
  reason: string | null;
  error: string | null;
  short_context_status?: string | null;
}

export interface QualitySegmentsResponse {
  total: number;
  items: QualitySegmentSummary[];
}

export interface ContentDifference {
  type: 'deletion' | 'insertion' | 'substitution';
  expected: string;
  recognized: string;
  ref_start: number;
  ref_end: number;
  hyp_start: number;
  hyp_end: number;
  possible_repeat?: boolean;
}

export interface ContentCheck {
  status: string;
  cer: number | null;
  counts?: {
    deletion: number;
    insertion: number;
    substitution: number;
  };
  differences?: ContentDifference[];
  edit_distance?: number;
  expected_text?: string;
  normalization?: string;
  normalized_expected?: string;
  normalized_transcript?: string;
  reference_length?: number;
  transcript?: string | null;
  diagnostic_only?: boolean;
  script_check?: Record<string, unknown>;
}

export interface IdentityCheck {
  status: string;
  self_similarity: number | null;
  margin: number | null;
  reasons?: string[];
  reference_scores?: Record<string, number>;
  role_confusion_checked?: boolean;
  strongest_other_character_id?: string | null;
  target_character_id?: string;
  threshold_source?: string;
  thresholds?: {
    margin_min?: number;
    self_min?: number;
  };
}

export interface ShortContextAnchor {
  position: number;
  attempt: number;
  segment_id: string;
  audio_sha256?: string;
}

export interface ShortContextCheck {
  status: string;
  diagnostic_only?: boolean;
  reference_similarity?: number | null;
  pooled_similarity?: number | null;
  reference_margin?: number | null;
  pooled_margin?: number | null;
  anchors?: ShortContextAnchor[];
}

export interface AudioCheck {
  clipping_ratio?: number;
  duration_seconds?: number;
  energy_active_seconds?: number;
  has_enough_audio?: boolean;
  original_channels?: number;
  original_sample_rate?: number;
  sample_rate?: number;
  peak?: number;
  rms?: number;
  warnings?: string[];
}

export interface AttemptRecord {
  attempt: number;
  position: number;
  audio_sha256?: string | null;
  audio_url: string | null;
  error?: string | null;
  candidate: {
    attempt: number;
    character_id: string;
    reference_sha256?: string;
    script_version?: number | string;
    segment_id?: string;
    synthesis_text?: string;
    text?: string;
    voice_id?: string;
    voice_profile_version?: number;
    speed?: number;
    instruction?: string;
    emotion?: string;
    cache_hit?: boolean;
  };
  decision: {
    attempt: number;
    issue: string | null;
    policy_version?: string;
    remaining_retries?: number;
    stop_reason?: string | null;
    payload?: {
      action?: string;
      reason?: string;
      instruction?: string;
      speed?: number;
      synthesis_text?: string;
    };
    comparison?: {
      best_passing_attempt?: number | null;
      candidates?: Array<{
        attempt: number;
        audio_sha256?: string;
        cer: number | null;
        identity?: string;
        issue?: string;
        margin: number | null;
        self_similarity: number | null;
      }>;
      flags?: string[];
    };
  };
  quality: {
    audio?: AudioCheck;
    character_id?: string;
    content_check?: ContentCheck;
    identity?: IdentityCheck;
    short_context?: ShortContextCheck;
    elapsed_seconds?: number;
    embedding_cache_hit?: boolean;
    expected_text?: string;
    generated_at?: string;
  };
}

export interface ReviewReceipt {
  attempt: number;
  job_id: string;
  position: number;
  status: string;
  source?: string;
  recorded_at?: string;
  payload: {
    action: string;
    reason?: string;
    instruction?: string;
    speed?: number;
    synthesis_text?: string;
    selected_attempt?: number;
  };
  response?: Record<string, unknown>;
}

export interface SegmentHistoryResponse {
  segment: QualitySegmentSummary;
  attempts: AttemptRecord[];
  reviews: ReviewReceipt[];
}

export interface CompareAttemptMetrics {
  attempt: number;
  audio_url: string | null;
  issue: string | null;
  self_similarity: number | null;
  margin: number | null;
  cer: number | null;
  transcript?: string | null;
  diagnostic_only?: boolean;
  identity_status?: string;
  short_context?: ShortContextCheck | null;
  differences?: ContentDifference[];
  error?: string | null;
}

export interface CompareResponse {
  segment: QualitySegmentSummary;
  before: CompareAttemptMetrics;
  after: CompareAttemptMetrics;
  delta: {
    self_similarity: number | null;
    margin: number | null;
    cer: number | null;
  };
  reviews: ReviewReceipt[];
}

export interface DriftLine {
  position: number;
  attempt: number;
  segment_id: string;
  reference_similarity: number | null;
  margin: number | null;
  baseline_similarity?: number | null;
  reference_drop?: number | null;
  status: string;
}

export interface DriftChapter {
  job_id: string;
  ordinal: number;
  chapter_id: string;
  script_version: number;
  mode: string;
  voice_id: string;
  voice_profile_version: number;
  reset_reason: string | null;
  lines: DriftLine[];
  usable: number;
  conflicts: number[];
  flagged: number[];
  median_reference: number | null;
  baseline_chapter_id: string;
  baseline_reference: number | null;
  shift_count: number;
  status: string;
  review_positions: number[];
}

export interface DriftTimelineResponse {
  project_id: string;
  character_id: string;
  chapters: DriftChapter[];
  note?: string;
}

export interface WorkbenchJobEntry {
  job_id: string;
  mode: string;
  state: string;
  project_id: string | null;
  chapter_id: string | null;
  ordinal: number | null;
  script_version: number | string | null;
  segment_count: number;
  candidate_count: number;
  attention_count: number;
  retry_count: number;
  group: string;
  name: string;
  title: string;
  experiment?: boolean;
}

export interface CastingProposalRole {
  character_id?: string;
  name?: string;
  kind?: string;
  voice_id?: string | null;
  status: 'proposal' | 'needs_profile' | 'needs_character_id' | 'unassigned' | string;
  local_role?: boolean;
  audition_sha256?: string;
  reference_sha256?: string;
  reason?: string;
  label?: string;
}

export interface CastingProposalFile {
  project_id?: string;
  exported_at?: string;
  roles: CastingProposalRole[];
}
