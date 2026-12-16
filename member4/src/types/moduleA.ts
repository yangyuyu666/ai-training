export type Emotion =
  | 'neutral'
  | 'happy'
  | 'sad'
  | 'angry'
  | 'fearful'
  | 'surprised';

export type CharacterKind = 'narrator' | 'person' | 'unknown';

export type ChapterStatus = 'pending' | 'analyzing' | 'ready' | 'failed';

export type SegmentType = 'narration' | 'dialogue';

export interface HealthA {
  status: string;
  llm_configured: boolean;
  llm_model: string;
  version: string;
}

export interface ProjectSummary {
  id: string;
  title: string;
  created_at: string;
  source_encoding: string;
  character_count: number;
}

export interface ProjectDetail {
  id: string;
  title: string;
  source_text: string;
  source_encoding: string;
  created_at: string;
}

export interface Chapter {
  id: string;
  project_id: string;
  ordinal: number;
  title: string;
  start: number;
  end: number;
  status: ChapterStatus;
  error: string | null;
  script_version: number;
  summary: string;
}

export interface ChapterDetail extends Chapter {
  text: string;
}

export interface ImportProjectResponse {
  id: string;
  title: string;
  source_encoding: string;
  character_count: number;
  chapters: Chapter[];
}

export interface Segment {
  id: string;
  chapter_id: string;
  ordinal: number;
  start: number;
  end: number;
  raw_text: string;
  text: string;
  type: SegmentType;
  character_id: string;
  emotion: Emotion;
  intensity: number;
  instruction: string;
  needs_review: boolean;
  review_reason: string;
  annotation_source: string;
  version: number;
  speakable: boolean;
}

export interface AnalysisMeta {
  model?: string;
  prompt_version?: string;
  batch_count?: number;
  response_format?: string | null;
  enable_thinking?: boolean | null;
  requests?: number;
  usage?: Record<string, unknown>;
  quoted_terms_for_review?: number;
  context_conflicts?: number;
  mixed_speaker_ids?: string[];
  elapsed_seconds?: number;
}

export interface ScriptResponse {
  chapter_id: string;
  project_id: string;
  script_version: number;
  status: ChapterStatus;
  error: string | null;
  summary: string;
  analysis_meta: AnalysisMeta | null;
  segments: Segment[];
}

export interface SegmentPatchPayload {
  expected_script_version: number;
  text?: string;
  type?: SegmentType;
  character_id?: string;
  emotion?: Emotion;
  intensity?: number;
  instruction?: string;
  needs_review?: boolean;
  review_reason?: string;
}

export interface SegmentPatchResponse {
  script_version: number;
  changed_segment_ids: string[];
  segment: Segment;
}

export interface Character {
  id: string;
  project_id: string;
  name: string;
  description: string;
  kind: CharacterKind;
  aliases: string[];
  version: number;
}

export interface CharacterCreatePayload {
  name: string;
  description: string;
  aliases: string[];
}

export interface CharacterPatchPayload {
  expected_version: number;
  name?: string;
  description?: string;
  aliases?: string[];
}

export interface ChapterChanges {
  chapter_id: string;
  script_version: number;
  changed_segment_ids: string[];
  invalidated_segment_ids: string[];
}

export interface ChapterRevision {
  id: number | string;
  script_version: number;
  action: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  changed_segment_ids: string[];
  invalidated_segment_ids: string[];
  created_at: string;
}
