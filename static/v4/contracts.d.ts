/**
 * VietSub Studio v4.0 — Frozen Frontend Contracts (1:1 parity with vietsub/v4/contracts/*.py).
 *
 * READ-ONLY for Agents 1–4. To propose any schema change, write a proposal in
 * docs/INTEGRATION_NOTES_<AGENT_NAME>.md per INTEGRATION_RULES.md.
 */

export type SchemaVersionV4 = '4.0';
export type OcrLang = 'ch' | 'en' | 'ja' | 'ko' | 'vi';
export type BlurMode = 'static' | 'dynamic' | 'time_gated';
export type MaskType = 'boxblur' | 'gaussian' | 'delogo' | 'solid_bar';
export type TtsStatus = 'pending' | 'synthesizing' | 'ready' | 'skipped' | 'error';
export type BorderStyle = 'auto' | 'outline' | 'box';
export type PopInAnimation = 'none' | 'fade' | 'word_pop' | 'karaoke_highlight' | 'bounce';
export type CaseMode = 'original' | 'upper' | 'lower' | 'sentence' | 'title';
export type AudioMode = 'original' | 'mute' | 'instrumental';
export type QcSeverity = 'info' | 'warning' | 'error' | 'critical';
export type RenderStatus = 'idle' | 'queued' | 'running' | 'success' | 'error' | 'cancelled';
export type CharacterGender = 'male' | 'female' | 'unknown';
export type PixelBBox = [number, number, number, number];

export type V4EventType =
  | 'v4.hello'
  | 'v4.project.updated'
  | 'v4.visual.progress'
  | 'v4.visual.completed'
  | 'v4.audio.progress'
  | 'v4.audio.completed'
  | 'v4.qc.completed'
  | 'v4.render.progress'
  | 'v4.render.completed'
  | 'v4.batch.progress'
  | 'v4.batch.completed'
  | 'v4.error';

export interface VideoMeta {
  width: number;
  height: number;
  fps: number;
  duration_ms: number;
  audio_sample_rate: number;
}

export interface OcrZone {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  label: string;
  lang: OcrLang;
  enabled: boolean;
  priority: number;
}

export interface BlurZone {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  mode: BlurMode;
  mask_type: MaskType;
  feather_px: number;
  padding_px: number;
  hysteresis_ms: number;
  fade_ms: number;
  blur_sigma: number;
  label: string;
  enabled: boolean;
  solid_color: string;
  solid_opacity: number;
}

export interface KeywordHighlight {
  word: string;
  style_tag: string;
  color: string | null;
  start_char: number | null;
  end_char: number | null;
}

export interface CueTtsState {
  audio_path: string;
  duration_ms: number;
  speed_ratio: number;
  lane_index: number;
  pitch_shift: number;
  status: TtsStatus;
  auto_shortened_count: number;
}

export interface CueV4 {
  id: string;
  index: number;
  start_ms: number;
  end_ms: number;
  raw_text: string;
  translated_text: string;
  formatted_lines: string[];
  keywords: KeywordHighlight[];
  ocr_bboxes: PixelBBox[];
  speaker_id: string | null;
  character_name: string | null;
  tts: CueTtsState;
  qc_flags: string[];
}

export interface VoiceCastEntry {
  voice_id: string;
  provider: string;
  pitch: number;
  rate: number;
  volume_db: number;
  clone_ref_audio_path: string;
}

export interface SafeZone {
  top_pct: number;
  bottom_pct: number;
  left_pct: number;
  right_pct: number;
}

export interface SubtitleStylePreset {
  preset_id: string;
  name: string;
  font: string;
  size: number;
  primary_color: string;
  secondary_color: string;
  outline_color: string;
  shadow_color: string;
  back_color: string;
  outline: number;
  shadow: number;
  border_style: BorderStyle;
  alignment: number;
  margin_l: number;
  margin_r: number;
  margin_v: number;
  highlight_color: string;
  pop_in_animation: PopInAnimation;
  safe_zone: SafeZone;
  case_mode: CaseMode;
  max_chars_per_line: number;
  max_lines: number;
  rounded_box_bg?: boolean;
}

export interface AudioConfig {
  vocal_isolation_enabled: boolean;
  model_name: string;
  hybrid_gating_enabled: boolean;
  gating_crossfade_ms: number;
  ducking_db: number;
  target_lufs: number;
  max_tts_speed: number;
  audio_mode: AudioMode;
  bgm_volume: number;
  tts_enabled: boolean;
  diarization_enabled: boolean;
  auto_shorten_enabled?: boolean;
}

export interface QcIssue {
  id: string;
  severity: QcSeverity;
  code: string;
  message: string;
  cue_id: string | null;
  timestamp_ms: number | null;
  auto_fixable: boolean;
}

export interface QcReport {
  score: number;
  passed: boolean;
  measured_lufs: number | null;
  true_peak_dbtp?: number | null;
  issues: QcIssue[];
  checked_at: string;
}

export interface RenderState {
  status: RenderStatus;
  progress_pct: number;
  output_path: string;
  error: string;
  phase: string;
  task_id: string;
  encoder: string;
}

/** Single Source of Truth for one Project Tab (`project.vss.json`). */
export interface ProjectV4 {
  project_id: string;
  version: SchemaVersionV4;
  series_profile_id: string | null;
  episode_number: number | null;
  source_video_path: string;
  video_meta: VideoMeta;
  ocr_zones: OcrZone[];
  blur_zones: BlurZone[];
  cues: CueV4[];
  voice_cast: Record<string, VoiceCastEntry>;
  subtitle_style_preset: SubtitleStylePreset;
  audio_config: AudioConfig;
  qc_report: QcReport;
  render_state: RenderState;
  project_name: string;
  source_url: string;
  legacy_v3_manifest_path: string;
  created_at: string;
  updated_at: string;
}

export interface GlossaryTerm {
  source: string;
  target: string;
  note: string;
  category: string;
}

export interface CharacterProfile {
  character_id: string;
  name: string;
  aliases: string[];
  gender: CharacterGender;
  speaker_id: string | null;
  role_note: string;
}

export interface PronounRule {
  speaker: string;
  listener: string;
  self_pronoun: string;
  address_pronoun: string;
  tone_note: string;
}

export interface EpisodeSummary {
  episode_number: number;
  title: string;
  summary: string;
  key_events: string[];
  updated_at: string;
}

export interface ContinuityMemory {
  characters: CharacterProfile[];
  pronoun_matrix: PronounRule[];
  /** Rolling window of at most 10 most recent episodes. */
  episode_summaries: EpisodeSummary[];
}

/** Shared cross-episode series configuration (`series_profile.json`). */
export interface SeriesProfileV4 {
  profile_id: string;
  series_name: string;
  version: SchemaVersionV4;
  output_name_template: string;
  ocr_zones: OcrZone[];
  blur_zones: BlurZone[];
  subtitle_style_preset: SubtitleStylePreset;
  glossary: GlossaryTerm[];
  voice_cast: Record<string, VoiceCastEntry>;
  audio_config: AudioConfig;
  continuity_memory: ContinuityMemory;
  style_note: string;
  created_at: string;
  updated_at: string;
}

/** Portable subtitle preset import/export file (`style_preset.json`). */
export interface StylePresetFileV4 {
  format: 'vietsub-style-preset';
  version: SchemaVersionV4;
  preset_id: string;
  name: string;
  description: string;
  author: string;
  tags: string[];
  preview_sample_text: string;
  style: SubtitleStylePreset;
  blur_zone_template: BlurZone[];
  exported_at: string;
}

/** Unified real-time event envelope streamed over `GET /api/v4/events`. */
export interface V4Event<TPayload extends Record<string, unknown> = Record<string, unknown>> {
  seq: number;
  event_type: V4EventType;
  project_id: string;
  task_id: string;
  stage: string;
  progress_pct: number;
  message: string;
  payload: TPayload;
  timestamp: string;
}

export interface ProjectSummaryV4 {
  project_id: string;
  project_name: string;
  version: SchemaVersionV4;
  series_profile_id: string | null;
  episode_number: number | null;
  cue_count: number;
  qc_score: number;
  qc_passed: boolean;
  render_status: RenderStatus;
  updated_at: string;
}

export interface MaskPreviewResponseV4 {
  project_id: string;
  filtergraph: string;
  active_zone_count: number;
  dynamic_zone_count: number;
  warnings: string[];
}

export interface ValidationIssueV4 {
  field: string;
  message: string;
}

export interface ValidationResultV4 {
  ok: boolean;
  errors: ValidationIssueV4[];
}

/** Native pywebview bridge methods (v3 preserved + v4 planned for Agent 5). */
export interface DesktopApiV4 {
  get_api_token(): Promise<string>;
  select_output_directory(initialDirectory?: string): Promise<string>;
  select_videocr_directory(initialDirectory?: string): Promise<string>;
  choose_local_video(): Promise<Record<string, unknown> | null>;
  choose_cookies_file(): Promise<string>;
  choose_browser_executable(): Promise<string>;
  choose_clone_ref_audio?(): Promise<string>;
  choose_style_preset_file?(): Promise<string>;
  save_style_preset_file?(suggestedName: string, content: string): Promise<string>;
  choose_vss_project_file?(): Promise<string>;
}
