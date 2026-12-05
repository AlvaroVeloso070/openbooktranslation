// Short names for the generated API types (schema.d.ts is generated from openapi.json).
import type { components } from './schema'

type S = components['schemas']

export type AnalyzeOut = S['AnalyzeOut']
export type BlockOut = S['BlockOut']
export type BlockPage = S['BlockPage']
export type CoverOut = S['CoverOut']
export type DocumentOut = S['DocumentOut']
export type EngineHealthOut = S['EngineHealthOut']
export type EngineOut = S['EngineOut']
export type ErrorInfo = S['ErrorInfo']
export type ExportFileOut = S['ExportFileOut']
export type ExportOut = S['ExportOut']
export type FieldError = S['FieldError']
export type FindingOut = S['FindingOut']
export type FindingPage = S['FindingPage']
export type FindingSummary = S['FindingSummary']
export type GlossaryEntry = S['GlossaryEntry']
export type HealthOut = S['HealthOut']
export type HealthStatus = S['HealthStatus']
export type InlineSpan = S['InlineSpan']
export type JobEvent = S['JobEvent']
export type JobOut = S['JobOut']
export type JobProgressCounts = S['JobProgressCounts']
export type JobSnapshot = S['JobSnapshot']
export type JobStatus = S['JobStatus']
export type OutputFormat = S['OutputConfig']['format']
export type PipelineConfig = S['PipelineConfig']
export type PlaceholderProblem = S['PlaceholderProblem']
export type PresetOut = S['PresetOut']
export type QAOut = S['QAOut']
export type RevisionOut = S['RevisionOut']
export type ProjectOut = S['ProjectOut']
export type ProjectSummaryOut = S['ProjectSummaryOut']
export type StatusCounts = S['StatusCounts']
export type TranslationStatus = S['TranslationStatus']
export type UsageSummary = S['UsageSummary']
export type EventType = JobEvent['type']
export type CheckName = FindingOut['check']
export type Severity = FindingOut['severity']
/** The block listing's `check` filter: one check, or `any` finding. */
export type CheckFilter = CheckName | 'any'
export type BookFormat = ProjectSummaryOut['source_format']

/**
 * A book as the library shows it. E12-4 adds `cover_url` and `chapters` to `ProjectSummaryOut`;
 * until the schema has them they are optional here. Once `pnpm gen:api` brings them in, the
 * generated fields win and nothing else has to change.
 */
export type LibraryBook = ProjectSummaryOut & { cover_url?: string | null; chapters?: number | null }
