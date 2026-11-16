import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type {
  AppSettings, CatalogEntry, DetectedModel, DoctorCheck, DownloadRow, EncodersReport, EnvInfo, Hardware, Job, JobEvent,
  ModelFolder, ProjectConfig, ProjectSummary, ScanStatus, StageModels, StoryDetail, StorySummary, SystemInfo, Template,
  FixAllResult, LlmDiscovery, ResourcesDetail, SanitizerEntry, ServiceStatus,
  Workflow,
} from "./types";

export const useSystemInfo = () => useQuery({ queryKey: ["system-info"], queryFn: () => api<SystemInfo>("/system/info"), staleTime: 60_000 });

export const useDoctor = () => useQuery({ queryKey: ["doctor"], queryFn: () => api<{ overall: string; checks: DoctorCheck[] }>("/system/doctor"), staleTime: 30_000 });

export const useSettings = () =>
  useQuery({ queryKey: ["settings"], queryFn: () => api<{ settings: AppSettings; env: EnvInfo }>("/settings") });

export function useSaveSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: Record<string, any>) => api<{ settings: AppSettings; env: EnvInfo }>("/settings", { method: "PUT", body: patch }),
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      qc.invalidateQueries({ queryKey: ["system-info"] });
      qc.invalidateQueries({ queryKey: ["stages"] });
    },
  });
}

export const useProjects = () =>
  useQuery({ queryKey: ["projects"], queryFn: () => api<{ projects: ProjectSummary[]; active: string | null }>("/projects") });

export const useProject = (slug: string | null | undefined) =>
  useQuery({
    queryKey: ["project", slug],
    enabled: !!slug,
    queryFn: () => api<{ project: ProjectSummary; config: ProjectConfig; stories: StorySummary[] }>(`/projects/${slug}`),
  });

export const useStory = (project?: string, story?: string) =>
  useQuery({
    queryKey: ["story", project, story],
    enabled: !!project && !!story,
    queryFn: () => api<StoryDetail>(`/projects/${project}/stories/${story}`),
  });

export const useRecent = () =>
  useQuery({ queryKey: ["recent"], queryFn: () => api<{ stories: StorySummary[]; reels: StorySummary[] }>("/recent?limit=12") });

export const useJobs = (status?: string) =>
  useQuery({ queryKey: ["jobs", status ?? "all"], queryFn: () => api<Job[]>(`/jobs?limit=30${status ? `&status=${status}` : ""}`) });

export const useJob = (id?: string | null) =>
  useQuery({ queryKey: ["job", id], enabled: !!id, queryFn: () => api<Job>(`/jobs/${id}`), refetchInterval: 4000 });

export const fetchJobEvents = (id: string, after = 0) => api<JobEvent[]>(`/jobs/${id}/events?after=${after}&limit=1000`);

export const useFolders = () => useQuery({ queryKey: ["folders"], queryFn: () => api<ModelFolder[]>("/models/folders") });

export const useModels = () =>
  useQuery({ queryKey: ["models"], queryFn: () => api<{ models: DetectedModel[]; hardware: Hardware; scan: ScanStatus }>("/models") });

export const useStages = () =>
  useQuery({
    queryKey: ["stages"],
    queryFn: () =>
      api<{ global: StageModels; model_map: Record<string, string | null>; project: string | null; project_overrides: Record<string, any>; effective: StageModels }>("/models/stages"),
  });

export const useTemplates = () =>
  useQuery({ queryKey: ["templates"], queryFn: () => api<{ templates: Template[]; comfyui_reachable: boolean }>("/models/comfyui/templates"), staleTime: 30_000 });

export const useVoices = () =>
  useQuery({ queryKey: ["voices"], queryFn: () => api<{ backend: string; voices: { id: string; name: string; language: string; gender: string }[]; default: string; error?: string }>("/models/tts/voices") });

export const useBackends = () =>
  useQuery({ queryKey: ["backends"], queryFn: () => api<Record<string, any>>("/models/backends"), staleTime: 10_000 });

export const useRecommendations = () =>
  useQuery({ queryKey: ["recommendations"], queryFn: () => api<{ hardware: Hardware; entries: CatalogEntry[] }>("/models/recommendations") });

export const useCatalog = () =>
  useQuery({
    queryKey: ["catalog"],
    queryFn: () => api<{ entries: CatalogEntry[]; allow_downloads: boolean; allow_third_party: boolean; offline: boolean; hf_token_set: boolean }>("/downloads/catalog"),
  });

export const useDownloads = (tick: number) =>
  useQuery({ queryKey: ["downloads", tick], queryFn: () => api<DownloadRow[]>("/downloads"), placeholderData: (p) => p });

export const usePresets = () => useQuery({ queryKey: ["presets"], queryFn: () => api<{ id: string; name: string; description: string; defaults: any }[]>("/presets"), staleTime: Infinity });

export const useTemplatesForBrief = (project?: string | null) =>
  useQuery({ queryKey: ["brief-templates", project], enabled: !!project, queryFn: () => api<{ name: string; brief: any }[]>(`/projects/${project}/brief-templates`) });

export const useWorkflow = () => useQuery({ queryKey: ["workflow"], queryFn: () => api<Workflow>("/models/workflow") });

export const useEncoders = () =>
  useQuery({ queryKey: ["encoders"], queryFn: () => api<EncodersReport>("/system/encoders"), staleTime: 15_000 });

export const useLlmModels = () => useQuery({ queryKey: ["llm-models"], queryFn: () => api<LlmDiscovery>("/llm/models"), staleTime: 5_000 });

export const useSanitizerReport = () =>
  useQuery({ queryKey: ["sanitizer-report"], queryFn: () => api<{ report: SanitizerEntry[] }>("/llm/sanitizer-report") });

export const useServices = (poll = false) =>
  useQuery({
    queryKey: ["services"],
    queryFn: () => api<{ services: ServiceStatus[]; healthy: boolean }>("/system/services"),
    refetchInterval: poll ? 1500 : false,
  });

export const useResourcesDetail = () =>
  useQuery({ queryKey: ["resources-detail"], queryFn: () => api<ResourcesDetail>("/system/resources/detail"), refetchInterval: 8000, placeholderData: (p) => p });

export type { FixAllResult };
