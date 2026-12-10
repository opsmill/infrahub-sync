import type { components } from "./types.generated";

type Schemas = components["schemas"];

export type Run = Schemas["PublicRunResource"];
export type RunResource = Schemas["RunResource"];
export type Orchestration = Schemas["OrchestrationSummary"];
export type Resume = Schemas["ResumeResource"];
export type AutomaticResume = Schemas["AutomaticResumeResource"];
export type ConfigurationSummary = Schemas["ConfigurationSummaryResource"];
export type VersionSummary = Schemas["ConfigurationVersionSummaryResource"];
export type RunReference = Schemas["RunReference"];
export type Plan = Schemas["PlanResource"];
export type PlanOperation = Schemas["PlanOperationResource"];
export type PlanLastChange = Schemas["PlanLastChangeResource"];
export type RunLogLine = Schemas["RunLogLine"];
/** A stored credential as the Sync API returns it: the names of its fields, never a value. */
export type Credential = Schemas["CredentialResource"];
/** One page of `GET /credentials`; `next_offset` is `null` on the last page. */
export type CredentialPage = Schemas["CredentialPage"];
/** One stored credential that a stage of a run read, with the revision it read. */
export type CredentialUsed = Schemas["CredentialUsedResource"];
export type ConfigurationCheck = Schemas["ConfigurationCheckResource"];
/** The answer `202` of a check that asked for the destination checks: a destination check job (spec 036). */
export type DestinationCheckQueued = Schemas["DestinationCheckQueuedResource"];
/** `GET /configs/checks/{check_id}`: the state of a destination check job, and its result when it is done. */
export type DestinationCheck = Schemas["DestinationCheckResource"];
export type ValidationFinding = Schemas["ValidationFindingResource"];
/**
 * The body of `POST /configs` and `POST /configs/{config_id}/versions`. The generated type marks
 * `registered_without_validation` as required because it has a default; the Sync API accepts the
 * body without it.
 */
export type ConfigMutationRequest = Schemas["ConfigMutationRequest"];
export type Schedule = Schemas["ScheduleResource"];
export type CreateScheduleRequest = Schemas["CreateScheduleRequest"];
export type ChangeScheduleRequest = Schemas["ChangeScheduleRequest"];
export type ScheduleNextStarts = Schemas["ScheduleNextStarts"];
export type Principal = Schemas["PrincipalResource"];
export type SyncEvent = Schemas["EventResource"];
/** The body of `GET /health`, for a 200 and for a 503 answer. */
export type HealthReport = Schemas["HealthResource"];

/** One adapter of `GET /adapters`: its active version, its kept versions and its configurations. */
export type Adapter = Schemas["AdapterResource"];
/** The active version of an adapter; `null` for an adapter with no active version. */
export type ActiveAdapterVersion = Schemas["ActiveAdapterVersionResource"];
/** Where the file of a version came from, as the history entry copied it. Never a token. */
export type AdapterOrigin = Schemas["AdapterSourceResource"];
/** A saved adapter source of `GET /adapter-sources`, for an administrator. Never the token. */
export type AdapterSource = Schemas["AdapterSourceItem"];
/** The answer of an install, a check or an activation of an adapter version. */
export type AdapterAnswer = Schemas["AdapterActionAnswer"];
/** One configuration of an answer that is not valid with the new version. */
export type AdapterNotValid = Schemas["AdapterActionConfiguration"];
/** A source or destination as a registered sync configuration declares it. */
export interface DeclaredAdapter {
  name: string;
  /** The name of the stored credential the block reads; a sync configuration never holds a value. */
  credential?: string | null;
  settings?: Record<string, unknown> | null;
}

/** One `schema_mapping` entry; the Sync API sends `null` for keys the sync configuration leaves out. */
export interface DeclaredMapping {
  name: string;
  mapping: string;
  identifiers?: string[] | null;
  fields?:
    | { name: string; mapping?: string | null; reference?: string | null; static?: unknown }[]
    | null;
  filters?: { field: string; operation: string; value?: unknown }[] | null;
  transforms?: { field: string; expression: string }[] | null;
}

export interface DeclaredConfiguration {
  name: string;
  source: DeclaredAdapter;
  destination: DeclaredAdapter;
  schema_mapping?: DeclaredMapping[];
  order?: string[] | null;
}

/** `GET /configs/{config_id}/versions/{registry_version}`; the OpenAPI document types it as `any`. */
export interface ConfigurationVersion {
  config_id: string;
  registry_version: number;
  configuration_checksum: string;
  created_at: string;
  declared_content: {
    format_version: number;
    configuration: DeclaredConfiguration;
  };
}

/** A sync configuration as the store keeps it: `ConfigurationCheck.declared_content`, typed as an open object. */
export type DeclaredContent = ConfigurationVersion["declared_content"];

/** `POST /configs/{config_id}/versions`; the OpenAPI document types its response as `unknown`. */
export interface RegisteredVersion {
  version: {
    config_id: string;
    registry_version: number;
    configuration_checksum: string;
    created_at: string;
    /** True when the version was registered while the destination could not be reached. */
    registered_without_validation: boolean;
  };
  /** False when the sync configuration is the same as an existing version, which is returned instead. */
  created: boolean;
}

/** `POST /configs`; the OpenAPI document types its response as `unknown`. */
export interface RegisteredConfiguration {
  configuration: ConfigurationSummary;
  version: RegisteredVersion["version"];
}

/** The error envelope every Sync API error uses. */
export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    status: number;
    run_id?: string | null;
    reason?: string | null;
    /**
     * Values the refusal names, such as the configuration of `configuration-name-in-use`, or the
     * configurations and schedules that name a credential on `credential-in-use`.
     */
    details?: Record<string, unknown> | null;
  };
}
