import { env } from "cloudflare:workers";

type Video = {
  id: string;
  title: string;
  publishedAt: string;
  privacyStatus: string;
};

type Metrics = {
  channelTitle: string;
  subscribers: number;
  publicUploads90Days: number;
  watchHours365Days: number;
  views30Days: number;
  subscribersGained30Days: number;
  revenueMonthToDateUsd: number | null;
  revenueDataAvailable: boolean;
  revenueNote: string;
  monetization: {
    earlyProgram: { subscribers: number; uploads: number; watchHours: number; complete: boolean };
    adRevenue: { subscribers: number; watchHours: number; complete: boolean };
  };
  updatedAt: string;
};

type GitHubArtifact = {
  id: number;
  name: string;
  size_in_bytes: number;
  created_at: string | null;
  expires_at: string | null;
  expired: boolean;
  workflow_run?: { id: number } | null;
};

const TZ = "Africa/Lagos";
const GOOD_POST_MULTIPLIER = 1.5;
const MAX_DAILY_POST_CHECKS = 1;
const AGENT_ROSTER = [
  { agent_name: "Topic Proposer", stage: "utility" },
  { agent_name: "Documentary Scriptwriter", stage: "youtube" },
  { agent_name: "Script Critic", stage: "youtube" },
  { agent_name: "Script Editor", stage: "youtube" },
  { agent_name: "Final Script Reviewer", stage: "youtube" },
  { agent_name: "Book Chapter Writer", stage: "book" },
  { agent_name: "Voice Producer", stage: "youtube" },
  { agent_name: "Visual Producer", stage: "youtube" },
  { agent_name: "Video Assembler", stage: "youtube" },
  { agent_name: "Video Ready Collector", stage: "youtube" },
  { agent_name: "YouTube Uploader", stage: "youtube" },
  { agent_name: "Book Typography Designer", stage: "book" },
  { agent_name: "Book Chapter Expander", stage: "book" },
  { agent_name: "Book Art Auditor", stage: "book" },
  { agent_name: "Book Layout Designer", stage: "book" },
  { agent_name: "Book PDF Compiler", stage: "book" },
] as const;

type AgentLog = {
  id: string;
  timestamp: string;
  agent_name: string;
  stage: "youtube" | "book" | "utility";
  current_topic: string;
  status: "running" | "passed" | "failed";
  message: string;
  error_detail: string;
  retry_passed: boolean;
};

type BossLesson = {
  id: string;
  target: string;
  message: string;
  timestamp: string;
  enabled: boolean;
};

const AGENT_LOG_PREFIX = "agent-run:";
const AGENT_LOG_LIMIT = 500;
const MAX_REPORT_MESSAGE = 2000;
const BOSS_LESSON_PREFIX = "boss-lesson:";
const MAX_BOSS_LESSON_MESSAGE = 4000;

function githubActionsToken(): string {
  return env.GITHUB_ACTIONS_TOKEN ?? "";
}

function jamesGithubToken(): string {
  return env.JAMES_OFFICE_GITHUB_TOKEN ?? "";
}

function dateOnly(date: Date): string {
  return date.toISOString().slice(0, 10);
}

function shiftDate(date: Date, days: number): Date {
  const moved = new Date(date);
  moved.setUTCDate(moved.getUTCDate() + days);
  return moved;
}

function monthParts(date: Date): { year: number; month: number; day: number } {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);
  return {
    year: Number(parts.find((p) => p.type === "year")?.value),
    month: Number(parts.find((p) => p.type === "month")?.value),
    day: Number(parts.find((p) => p.type === "day")?.value),
  };
}

function isLastDayOfMonth(date: Date): boolean {
  const { year, month, day } = monthParts(date);
  return day === new Date(Date.UTC(year, month, 0)).getUTCDate();
}

function configured(): boolean {
  const values = [
    env.GOOGLE_CLIENT_ID,
    env.GOOGLE_CLIENT_SECRET,
    env.GOOGLE_REFRESH_TOKEN,
    env.REPORT_EMAIL,
    env.DASHBOARD_TOKEN,
  ];
  return values.every((value) => Boolean(value) && value !== "pending-worker-setup");
}

async function sameSecret(provided: string, expected: string): Promise<boolean> {
  const encoder = new TextEncoder();
  const [left, right] = await Promise.all([
    crypto.subtle.digest("SHA-256", encoder.encode(provided)),
    crypto.subtle.digest("SHA-256", encoder.encode(expected)),
  ]);
  return crypto.subtle.timingSafeEqual(left, right);
}

async function authorized(request: Request): Promise<boolean> {
  const header = request.headers.get("Authorization") ?? "";
  const provided = header.startsWith("Bearer ") ? header.slice(7) : "";
  return Boolean(provided && env.DASHBOARD_TOKEN && (await sameSecret(provided, env.DASHBOARD_TOKEN)));
}

async function jamesAuthorized(request: Request): Promise<boolean> {
  const header = request.headers.get("Authorization") ?? "";
  const provided = header.startsWith("Bearer ") ? header.slice(7) : "";
  return Boolean(provided && env.JAMES_DASHBOARD_TOKEN && (await sameSecret(provided, env.JAMES_DASHBOARD_TOKEN)));
}

async function reportAuthorized(request: Request): Promise<boolean> {
  const header = request.headers.get("Authorization") ?? "";
  const provided = header.startsWith("Bearer ") ? header.slice(7) : "";
  return Boolean(provided && env.REPORT_API_SECRET && (await sameSecret(provided, env.REPORT_API_SECRET)));
}

function validBossLessonTarget(target: string): boolean {
  return target === "all" || AGENT_ROSTER.some((agent) => agent.agent_name === target);
}

function isBossLesson(value: unknown): value is BossLesson {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const lesson = value as Record<string, unknown>;
  return typeof lesson.id === "string"
    && typeof lesson.target === "string"
    && validBossLessonTarget(lesson.target)
    && typeof lesson.message === "string"
    && typeof lesson.timestamp === "string"
    && typeof lesson.enabled === "boolean";
}

async function listBossLessons(): Promise<BossLesson[]> {
  const keys: string[] = [];
  let cursor: string | undefined;
  do {
    const page = await env.STATE.list({
      prefix: BOSS_LESSON_PREFIX,
      limit: 1000,
      ...(cursor ? { cursor } : {}),
    });
    keys.push(...page.keys.map((key) => key.name));
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);

  const values = await Promise.all(keys.map((key) => env.STATE.get<unknown>(key, "json")));
  return values.filter(isBossLesson).sort((left, right) => right.timestamp.localeCompare(left.timestamp));
}

async function bossLessonsEndpoint(request: Request, url: URL): Promise<Response> {
  if (!(await authorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
  const basePath = "/api/boss/lessons";

  if (url.pathname === `${basePath}/prompt`) {
    if (request.method !== "GET") return Response.json({ error: "Method not allowed" }, { status: 405 });
    const agent = url.searchParams.get("agent") ?? "";
    if (!AGENT_ROSTER.some((entry) => entry.agent_name === agent)) {
      return Response.json({ error: "Choose a listed pipeline agent." }, { status: 400 });
    }
    const lessons = (await listBossLessons())
      .filter((lesson) => lesson.enabled && (lesson.target === "all" || lesson.target === agent))
      .reverse();
    const globalRules = lessons.filter((lesson) => lesson.target === "all");
    const agentRules = lessons.filter((lesson) => lesson.target === agent);
    const sections = [
      globalRules.length ? `GLOBAL RULES:\n${globalRules.map((lesson) => `- ${lesson.message}`).join("\n")}` : "",
      agentRules.length ? `RULES FOR ${agent}:\n${agentRules.map((lesson) => `- ${lesson.message}`).join("\n")}` : "",
    ].filter(Boolean);
    return new Response(sections.join("\n\n"), {
      headers: { "Cache-Control": "no-store", "Content-Type": "text/plain; charset=utf-8" },
    });
  }

  if (url.pathname === basePath) {
    if (request.method === "GET") {
      return Response.json({ lessons: await listBossLessons() }, { headers: { "Cache-Control": "no-store" } });
    }
    if (request.method !== "POST") return Response.json({ error: "Method not allowed" }, { status: 405 });

    let data: unknown;
    try {
      data = await request.json();
    } catch {
      return Response.json({ error: "Expected a JSON lesson" }, { status: 400 });
    }
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      return Response.json({ error: "Expected a JSON lesson" }, { status: 400 });
    }
    const input = data as Record<string, unknown>;
    const target = typeof input.target === "string" ? input.target : "";
    const message = typeof input.message === "string" ? input.message.trim() : "";
    if (!validBossLessonTarget(target)) {
      return Response.json({ error: "Choose a listed pipeline agent or all." }, { status: 400 });
    }
    if (!message || message.length > MAX_BOSS_LESSON_MESSAGE) {
      return Response.json({ error: `Instruction must contain 1-${MAX_BOSS_LESSON_MESSAGE} characters.` }, { status: 400 });
    }

    const lesson: BossLesson = {
      id: crypto.randomUUID(),
      target,
      message,
      timestamp: new Date().toISOString(),
      enabled: true,
    };
    await env.STATE.put(`${BOSS_LESSON_PREFIX}${lesson.id}`, JSON.stringify(lesson));
    return Response.json({ lesson }, { status: 201, headers: { "Cache-Control": "no-store" } });
  }

  const match = url.pathname.match(/^\/api\/boss\/lessons\/([0-9a-f-]{36})$/i);
  if (!match) return Response.json({ error: "Not found" }, { status: 404 });
  const key = `${BOSS_LESSON_PREFIX}${match[1]}`;
  if (request.method === "DELETE") {
    const lesson = await env.STATE.get<unknown>(key, "json");
    if (!isBossLesson(lesson)) return Response.json({ error: "Lesson not found" }, { status: 404 });
    await env.STATE.delete(key);
    return Response.json({ deleted: true, id: lesson.id }, { headers: { "Cache-Control": "no-store" } });
  }
  if (request.method === "PATCH") {
    let data: unknown;
    try {
      data = await request.json();
    } catch {
      return Response.json({ error: "Expected a JSON lesson update" }, { status: 400 });
    }
    if (!data || typeof data !== "object" || Array.isArray(data) || typeof (data as Record<string, unknown>).enabled !== "boolean") {
      return Response.json({ error: "enabled must be a boolean" }, { status: 400 });
    }
    const lesson = await env.STATE.get<unknown>(key, "json");
    if (!isBossLesson(lesson)) return Response.json({ error: "Lesson not found" }, { status: 404 });
    const updated = { ...lesson, enabled: (data as Record<string, boolean>).enabled };
    await env.STATE.put(key, JSON.stringify(updated));
    return Response.json({ lesson: updated }, { headers: { "Cache-Control": "no-store" } });
  }
  return Response.json({ error: "Method not allowed" }, { status: 405 });
}

function agentLogKey(timestamp: string, id: string): string {
  return `${AGENT_LOG_PREFIX}${Date.parse(timestamp).toString().padStart(13, "0")}:${id}`;
}

async function listAgentLogs(limit = AGENT_LOG_LIMIT): Promise<AgentLog[]> {
  const listing = await env.STATE.list({ prefix: AGENT_LOG_PREFIX, limit: AGENT_LOG_LIMIT });
  const keys = listing.keys.slice(-limit).reverse();
  const entries = await Promise.all(keys.map((key) => env.STATE.get<AgentLog>(key.name, "json")));
  return entries.filter((entry): entry is AgentLog => entry !== null);
}

async function saveAgentReport(request: Request): Promise<Response> {
  if (!env.REPORT_API_SECRET) return Response.json({ error: "Report endpoint is not configured" }, { status: 503 });
  if (!(await reportAuthorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
  let data: Record<string, unknown>;
  try {
    data = (await request.json()) as Record<string, unknown>;
  } catch {
    return Response.json({ error: "Expected a JSON report" }, { status: 400 });
  }
  const agentName = typeof data.agent_name === "string" ? data.agent_name.trim().slice(0, 80) : "";
  const stage = data.stage;
  const status = data.status;
  if (!agentName || !["youtube", "book", "utility"].includes(String(stage)) || !["running", "passed", "failed"].includes(String(status))) {
    return Response.json({ error: "agent_name, stage, or status is invalid" }, { status: 400 });
  }
  const topic = typeof data.current_topic === "string" ? data.current_topic.slice(0, 300) : "";
  const message = typeof data.message === "string" ? data.message.slice(0, MAX_REPORT_MESSAGE) : "";
  const timestamp = new Date().toISOString();
  const log: AgentLog = {
    id: crypto.randomUUID(),
    timestamp,
    agent_name: agentName,
    stage: stage as AgentLog["stage"],
    current_topic: topic,
    status: status as AgentLog["status"],
    message,
    error_detail: status === "failed" ? message : "",
    retry_passed: false,
  };
  const key = agentLogKey(timestamp, log.id);
  await env.STATE.put(key, JSON.stringify(log));
  await env.STATE.put(`agent-latest:${encodeURIComponent(agentName)}`, JSON.stringify(log));

  if (log.status === "passed" && topic) {
    const previous = await env.STATE.list({ prefix: AGENT_LOG_PREFIX, limit: AGENT_LOG_LIMIT });
    const candidates = previous.keys.slice(-100).filter((item) => item.name !== key);
    const priorLogs = await Promise.all(candidates.map((item) => env.STATE.get<AgentLog>(item.name, "json")));
    const recovered = priorLogs.filter((item): item is AgentLog => Boolean(
      item && item.status === "failed" && !item.retry_passed && item.agent_name === agentName && item.current_topic === topic && item.timestamp < timestamp,
    ));
    await Promise.all(recovered.map((item) => env.STATE.put(agentLogKey(item.timestamp, item.id), JSON.stringify({ ...item, retry_passed: true }))));
  }

  const all = await env.STATE.list({ prefix: AGENT_LOG_PREFIX, limit: 1000 });
  if (all.keys.length > AGENT_LOG_LIMIT) {
    await Promise.all(all.keys.slice(0, all.keys.length - AGENT_LOG_LIMIT).map((item) => env.STATE.delete(item.name)));
  }
  return Response.json({ accepted: true, id: log.id }, { status: 202, headers: { "Cache-Control": "no-store" } });
}

async function dashboardAgentStatus(includeStartNow = true): Promise<Response> {
  const roster = await Promise.all(AGENT_ROSTER.map(async (agent) => {
    const latest = await env.STATE.get<AgentLog>(`agent-latest:${encodeURIComponent(agent.agent_name)}`, "json");
    const staleRunning = latest?.status === "running" && Date.now() - Date.parse(latest.timestamp) > 24 * 60 * 60 * 1000;
    return { ...agent, status: staleRunning ? "idle" : latest?.status ?? "idle", current_topic: latest?.current_topic ?? "", timestamp: latest?.timestamp ?? null, message: latest?.message ?? "", retry_passed: latest?.retry_passed ?? false };
  }));
  const logs = await listAgentLogs(100);
  const active = roster
    .filter((agent) => agent.status === "running" && agent.current_topic)
    .sort((left, right) => Date.parse(right.timestamp ?? "") - Date.parse(left.timestamp ?? ""))[0];
  const recentFailures = logs.filter((entry) => entry.status === "failed").slice(0, 20).map((entry) => ({
    ...entry,
    later_passed: entry.retry_passed,
  }));
  const relayState = await env.STATE.get<Record<string, unknown>>("relay-state", "json");
  const relayControl = await env.STATE.get<Record<string, unknown>>("relay-control", "json");
  return Response.json({
    current_active_topic: active?.current_topic ?? null,
    agent_roster: roster,
    recent_failures: recentFailures,
    run_history: logs.slice(0, 50),
    relay_state: relayState,
    relay_control: relayControl,
    start_now_configured: includeStartNow && Boolean(githubActionsToken()),
  }, { headers: { "Cache-Control": "private, max-age=20" } });
}

async function readyVideoArtifacts(request: Request): Promise<Response> {
  if (!(await authorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
  const token = githubActionsToken();
  if (!token) return Response.json({ error: "Video review needs the existing GITHUB_ACTIONS_TOKEN Worker secret." }, { status: 503 });

  let response: Response;
  try {
    response = await fetch("https://api.github.com/repos/Turnjoy/youtubeautomation/actions/artifacts?per_page=100", {
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Awakening-Video-Review",
      },
    });
  } catch (error) {
    console.error(JSON.stringify({ event: "video_artifacts_network_failed", error: error instanceof Error ? error.message : String(error) }));
    return Response.json({ error: "Could not reach GitHub Actions to load ready videos." }, { status: 502 });
  }
  if (!response.ok) {
    console.error(JSON.stringify({ event: "video_artifacts_fetch_failed", status: response.status }));
    return Response.json({ error: `GitHub could not list video artifacts (HTTP ${response.status}).` }, { status: 502 });
  }

  let data: { artifacts?: GitHubArtifact[] } | null;
  try {
    data = await response.json() as { artifacts?: GitHubArtifact[] };
  } catch {
    return Response.json({ error: "GitHub returned an unreadable artifact list." }, { status: 502 });
  }
  if (!data || !Array.isArray(data.artifacts)) {
    return Response.json({ error: "GitHub returned an invalid artifact list." }, { status: 502 });
  }
  const videos = data.artifacts
    .filter((artifact): artifact is GitHubArtifact & { created_at: string; workflow_run: { id: number } } => (
      artifact.name.startsWith("ready-video-")
      && !artifact.expired
      && typeof artifact.created_at === "string"
      && Boolean(artifact.workflow_run)
      && Number.isSafeInteger(artifact.workflow_run?.id)
    ))
    .sort((left, right) => Date.parse(right.created_at) - Date.parse(left.created_at))
    .slice(0, 20)
    .map((artifact) => ({
      id: artifact.id,
      name: artifact.name,
      created_at: artifact.created_at,
      expires_at: artifact.expires_at,
      size_bytes: artifact.size_in_bytes,
      run_id: artifact.workflow_run.id,
    }));
  return Response.json({ videos }, { headers: { "Cache-Control": "private, no-store" } });
}

async function jamesOfficeStatus(): Promise<Response> {
  const token = jamesGithubToken();
  if (!token) {
    return Response.json({ error: "James Office needs its read-only JAMES_OFFICE_GITHUB_TOKEN Worker secret." }, { status: 503 });
  }
  const response = await fetch("https://api.github.com/repos/Turnjoy/youtubeautomation/actions/runs?per_page=20", {
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "Awakening-James-Office",
    },
  });
  if (!response.ok) {
    const detail = (await response.text()).slice(0, 1000);
    return Response.json({
      error: `Could not read GitHub Actions history (HTTP ${response.status}).`,
      github_error: detail || response.statusText,
    }, { status: 502 });
  }
  const data = await response.json() as {
    workflow_runs?: Array<{
      id: number;
      name: string;
      display_title: string;
      event: string;
      status: string;
      conclusion: string | null;
      run_attempt: number;
      run_number: number;
      head_branch: string;
      head_sha: string;
      html_url: string;
      created_at: string;
      updated_at: string;
    }>;
  };
  const runs = (data.workflow_runs ?? []).map((run) => ({
    id: run.id,
    name: run.name,
    title: run.display_title,
    event: run.event,
    status: run.status,
    conclusion: run.conclusion,
    attempt: run.run_attempt,
    run_number: run.run_number,
    branch: run.head_branch,
    commit: run.head_sha.slice(0, 8),
    url: run.html_url,
    created_at: run.created_at,
    updated_at: run.updated_at,
  }));
  const healthResponse = await dashboardAgentStatus(false);
  const health = await healthResponse.json() as {
    current_active_topic: string | null;
    agent_roster: unknown[];
    recent_failures: unknown[];
    run_history: unknown[];
    relay_state: Record<string, unknown> | null;
  };
  const latestSupervisorRun = runs.find((run) => run.name === "James Senior Tech Engineer");
  return Response.json({
    supervisor: { name: "James", role: "Senior Tech Engineer" },
    supervisor_status: latestSupervisorRun?.status === "in_progress"
      ? "running"
      : latestSupervisorRun?.conclusion === "success"
        ? "passed"
        : latestSupervisorRun?.conclusion === "failure"
          ? "failed"
          : "idle",
    current_active_topic: health.current_active_topic,
    agent_roster: health.agent_roster,
    recent_failures: health.recent_failures,
    run_history: health.run_history,
    relay_state: health.relay_state,
    runs,
    updated_at: new Date().toISOString(),
  }, { headers: { "Cache-Control": "private, max-age=15" } });
}

async function relayEndpoint(request: Request, url: URL): Promise<Response> {
  if (url.pathname === "/api/relay" && request.method === "GET") {
    if (!(await authorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
    const [relayState, control] = await Promise.all([
      env.STATE.get<Record<string, unknown>>("relay-state", "json"),
      env.STATE.get<Record<string, unknown>>("relay-control", "json"),
    ]);
    const lastDispatch = await env.STATE.get<Record<string, unknown>>("boss-last-dispatch", "json");
    return Response.json({ relay_state: relayState, control, start_now_configured: Boolean(githubActionsToken()), last_dispatch: lastDispatch }, { headers: { "Cache-Control": "no-store" } });
  }
  if (url.pathname === "/api/relay/start" && request.method === "POST") {
    if (!(await authorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
    const actionsToken = githubActionsToken();
    if (!actionsToken) {
      return Response.json({ error: "Start now needs the GITHUB_ACTIONS_TOKEN Worker secret. See the Boss Office setup instructions." }, { status: 503 });
    }
    let data: Record<string, unknown>;
    try { data = (await request.json()) as Record<string, unknown>; }
    catch { return Response.json({ error: "Expected a JSON start request" }, { status: 400 }); }
    const agent = typeof data.agent === "string" ? data.agent : "";
    const rosterEntry = AGENT_ROSTER.find((entry) => entry.agent_name === agent);
    if (agent !== "all" && !rosterEntry) return Response.json({ error: "Choose one of the listed agents, or all agents." }, { status: 400 });
    const stage = agent === "all" ? "all" : agent === "Book Chapter Writer" ? "youtube" : rosterEntry!.stage;
    const topic = typeof data.topic === "string" ? data.topic.trim().slice(0, 300) : "";
    let response: Response;
    try {
      response = await fetch("https://api.github.com/repos/Turnjoy/youtubeautomation/actions/workflows/daily-relay.yml/dispatches", {
        method: "POST",
        headers: {
          Authorization: `Bearer ${actionsToken}`,
          Accept: "application/vnd.github+json",
          "X-GitHub-Api-Version": "2022-11-28",
          "Content-Type": "application/json",
          "User-Agent": "Awakening-Boss-Office",
        },
        body: JSON.stringify({ ref: "main", inputs: { agent, stage, topic } }),
      });
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      console.error(JSON.stringify({ event: "boss_dispatch_network_failed", message: detail }));
      return Response.json({ error: "Could not reach the GitHub Actions API.", github_error: detail }, { status: 502 });
    }
    if (!response.ok) {
      const githubError = await response.text();
      console.error(JSON.stringify({ event: "boss_dispatch_failed", status: response.status }));
      return Response.json({
        error: `GitHub rejected the workflow_dispatch request (HTTP ${response.status}).`,
        github_status: response.status,
        github_error: githubError || response.statusText,
      }, { status: 502 });
    }
    const prior = await env.STATE.get<Record<string, unknown>>("relay-control", "json");
    const control: Record<string, unknown> = {
      action: agent === "all" ? "resume" : "retry_role",
      revision: Number(prior?.revision ?? 0) + 1,
      updated_at: new Date().toISOString(),
    };
    if (agent !== "all") control.role = agent;
    await env.STATE.put("relay-control", JSON.stringify(control));
    const dispatch = { agent, stage, topic, dispatched_at: new Date().toISOString() };
    await env.STATE.put("boss-last-dispatch", JSON.stringify(dispatch));
    return Response.json({ accepted: true, dispatch }, { status: 202, headers: { "Cache-Control": "no-store" } });
  }
  if (url.pathname === "/api/relay/state" && request.method === "POST") {
    if (!env.REPORT_API_SECRET) return Response.json({ error: "Report endpoint is not configured" }, { status: 503 });
    if (!(await reportAuthorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
    let data: Record<string, unknown>;
    try { data = (await request.json()) as Record<string, unknown>; }
    catch { return Response.json({ error: "Expected a JSON relay state" }, { status: 400 }); }
    if (!data.relay_state || typeof data.relay_state !== "object" || Array.isArray(data.relay_state)) {
      return Response.json({ error: "relay_state is required" }, { status: 400 });
    }
    await env.STATE.put("relay-state", JSON.stringify(data.relay_state));
    return Response.json({ accepted: true }, { status: 202, headers: { "Cache-Control": "no-store" } });
  }
  if (url.pathname === "/api/relay/control" && request.method === "POST") {
    if (!(await authorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
    let data: Record<string, unknown>;
    try { data = (await request.json()) as Record<string, unknown>; }
    catch { return Response.json({ error: "Expected a JSON control action" }, { status: 400 }); }
    const action = data.action;
    if (!["pause", "resume", "retry_role", "set_topic", "clear_failure"].includes(String(action))) {
      return Response.json({ error: "Unknown relay action" }, { status: 400 });
    }
    const prior = await env.STATE.get<Record<string, unknown>>("relay-control", "json");
    const revision = Number(prior?.revision ?? 0) + 1;
    const next: Record<string, unknown> = { action, revision, updated_at: new Date().toISOString() };
    if (action === "retry_role") {
      const role = typeof data.role === "string" ? data.role : "";
      if (!AGENT_ROSTER.some((agent) => agent.agent_name === role)) return Response.json({ error: "Unknown role" }, { status: 400 });
      next.role = role;
    }
    if (action === "set_topic") {
      const topic = typeof data.topic === "string" ? data.topic.trim().slice(0, 300) : "";
      if (!topic) return Response.json({ error: "A topic is required" }, { status: 400 });
      next.topic = topic;
    }
    await env.STATE.put("relay-control", JSON.stringify(next));
    return Response.json({ accepted: true, control: next }, { headers: { "Cache-Control": "no-store" } });
  }
  return Response.json({ error: "Not found" }, { status: 404 });
}

async function accessToken(): Promise<string> {
  const form = new URLSearchParams({
    client_id: env.GOOGLE_CLIENT_ID,
    client_secret: env.GOOGLE_CLIENT_SECRET,
    refresh_token: env.GOOGLE_REFRESH_TOKEN,
    grant_type: "refresh_token",
  });
  const response = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form,
  });
  if (!response.ok) throw new Error(`Google token refresh failed (${response.status})`);
  const data = (await response.json()) as { access_token?: string };
  if (!data.access_token) throw new Error("Google did not return an access token");
  return data.access_token;
}

async function googleJson<T>(url: string, token: string): Promise<T> {
  const response = await fetch(url, { headers: { Authorization: `Bearer ${token}` } });
  if (!response.ok) {
    const detail = (await response.text()).slice(0, 300);
    throw new Error(`Google API request failed (${response.status}): ${detail}`);
  }
  return (await response.json()) as T;
}

function queryUrl(base: string, values: Record<string, string>): string {
  const url = new URL(base);
  for (const [key, value] of Object.entries(values)) url.searchParams.set(key, value);
  return url.toString();
}

async function analyticsRow(
  token: string,
  startDate: string,
  endDate: string,
  metrics: string,
  extra: Record<string, string> = {},
): Promise<Record<string, number>> {
  const data = await googleJson<{
    columnHeaders?: Array<{ name: string }>;
    rows?: Array<Array<string | number>>;
  }>(
    queryUrl("https://youtubeanalytics.googleapis.com/v2/reports", {
      ids: "channel==MINE",
      startDate,
      endDate,
      metrics,
      ...extra,
    }),
    token,
  );
  const row = data.rows?.[0] ?? [];
  return Object.fromEntries((data.columnHeaders ?? []).map((h, i) => [h.name, Number(row[i] ?? 0)]));
}

async function channelVideos(token: string): Promise<Video[]> {
  const channel = await googleJson<{
    items?: Array<{ contentDetails?: { relatedPlaylists?: { uploads?: string } } }>;
  }>(queryUrl("https://youtube.googleapis.com/youtube/v3/channels", { part: "contentDetails", mine: "true" }), token);
  const uploads = channel.items?.[0]?.contentDetails?.relatedPlaylists?.uploads;
  if (!uploads) return [];

  const ids: string[] = [];
  let pageToken = "";
  for (let page = 0; page < 4; page++) {
    const data = await googleJson<{
      nextPageToken?: string;
      items?: Array<{ contentDetails?: { videoId?: string } }>;
    }>(
      queryUrl("https://youtube.googleapis.com/youtube/v3/playlistItems", {
        part: "contentDetails",
        playlistId: uploads,
        maxResults: "50",
        ...(pageToken ? { pageToken } : {}),
      }),
      token,
    );
    ids.push(...(data.items ?? []).map((item) => item.contentDetails?.videoId ?? "").filter(Boolean));
    pageToken = data.nextPageToken ?? "";
    if (!pageToken) break;
  }
  const videos: Video[] = [];
  for (let i = 0; i < ids.length; i += 50) {
    const data = await googleJson<{
      items?: Array<{ id: string; snippet?: { title?: string; publishedAt?: string }; status?: { privacyStatus?: string } }>;
    }>(
      queryUrl("https://youtube.googleapis.com/youtube/v3/videos", {
        part: "snippet,status",
        id: ids.slice(i, i + 50).join(","),
      }),
      token,
    );
    videos.push(
      ...(data.items ?? []).map((video) => ({
        id: video.id,
        title: video.snippet?.title ?? "Untitled video",
        publishedAt: video.snippet?.publishedAt ?? "",
        privacyStatus: video.status?.privacyStatus ?? "private",
      })),
    );
  }
  return videos;
}

async function readMetrics(token: string): Promise<Metrics> {
  const channelData = await googleJson<{
    items?: Array<{ snippet?: { title?: string }; statistics?: { subscriberCount?: string } }>;
  }>(
    queryUrl("https://youtube.googleapis.com/youtube/v3/channels", {
      part: "snippet,statistics",
      mine: "true",
    }),
    token,
  );
  const channel = channelData.items?.[0];
  if (!channel) throw new Error("No YouTube channel is available for the authenticated Google account");

  const now = new Date();
  const dataEnd = shiftDate(now, -2);
  const yearStart = shiftDate(dataEnd, -364);
  const month = monthParts(now);
  const monthStart = new Date(Date.UTC(month.year, month.month - 1, 1));
  const videos = await channelVideos(token);
  const publicUploads90Days = videos.filter(
    (video) => video.privacyStatus === "public" && Date.parse(video.publishedAt) >= now.getTime() - 90 * 86400000,
  ).length;

  const rolling = await analyticsRow(token, dateOnly(yearStart), dateOnly(dataEnd), "estimatedMinutesWatched");
  const recent = await analyticsRow(token, dateOnly(shiftDate(now, -29)), dateOnly(dataEnd), "views,subscribersGained");
  let revenueMonthToDateUsd: number | null = null;
  let revenueNote = "Revenue data is unavailable. It appears only when YouTube provides monetization data to this account.";
  try {
    const revenue = await analyticsRow(token, dateOnly(monthStart), dateOnly(dataEnd), "estimatedRevenue", { currency: "USD" });
    revenueMonthToDateUsd = revenue.estimatedRevenue ?? 0;
    revenueNote = "YouTube estimate in USD; subject to later month-end adjustment.";
  } catch {
    revenueNote = "Revenue scope or monetization data is not available for this account yet.";
  }

  const subscribers = Number(channel.statistics?.subscriberCount ?? 0);
  const watchHours365Days = (rolling.estimatedMinutesWatched ?? 0) / 60;
  return {
    channelTitle: channel.snippet?.title ?? "Awakening",
    subscribers,
    publicUploads90Days,
    watchHours365Days,
    views30Days: recent.views ?? 0,
    subscribersGained30Days: recent.subscribersGained ?? 0,
    revenueMonthToDateUsd,
    revenueDataAvailable: revenueMonthToDateUsd !== null,
    revenueNote,
    monetization: {
      earlyProgram: {
        subscribers: Math.min(100, (subscribers / 500) * 100),
        uploads: Math.min(100, (publicUploads90Days / 3) * 100),
        watchHours: Math.min(100, (watchHours365Days / 3000) * 100),
        complete: subscribers >= 500 && publicUploads90Days >= 3 && watchHours365Days >= 3000,
      },
      adRevenue: {
        subscribers: Math.min(100, subscribers / 10),
        watchHours: Math.min(100, (watchHours365Days / 4000) * 100),
        complete: subscribers >= 1000 && watchHours365Days >= 4000,
      },
    },
    updatedAt: now.toISOString(),
  };
}

async function sendEmail(subject: string, text: string): Promise<void> {
  const safeSubject = subject.replace(/[\r\n]+/g, " ");
  const message = `To: ${env.REPORT_EMAIL}\r\nSubject: ${safeSubject}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n${text}`;
  const bytes = new TextEncoder().encode(message);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  const raw = btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const token = await accessToken();
  const response = await fetch("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ raw }),
  });
  if (!response.ok) throw new Error(`Gmail send failed (${response.status}): ${(await response.text()).slice(0, 300)}`);
}

function percent(value: number): string {
  return `${value.toFixed(1)}%`;
}

function metricsReport(metrics: Metrics, heading: string): string {
  const revenue = metrics.revenueMonthToDateUsd === null ? "Not available" : `$${metrics.revenueMonthToDateUsd.toFixed(2)} USD`;
  return [
    heading,
    "",
    `Channel: ${metrics.channelTitle}`,
    `Subscribers: ${metrics.subscribers.toLocaleString()}`,
    `Public uploads in the last 90 days: ${metrics.publicUploads90Days}`,
    `Estimated watch hours in the last 365 days: ${metrics.watchHours365Days.toFixed(1)}`,
    `Views in the last 30 days: ${metrics.views30Days.toLocaleString()}`,
    `Subscribers gained in the last 30 days: ${metrics.subscribersGained30Days.toLocaleString()}`,
    `Early YPP progress (500 subscribers, 3 public uploads, 3,000 watch hours): ${percent(Math.min(metrics.monetization.earlyProgram.subscribers, metrics.monetization.earlyProgram.uploads, metrics.monetization.earlyProgram.watchHours))}`,
    `Watch-page ads progress (1,000 subscribers and 4,000 watch hours): ${percent(Math.min(metrics.monetization.adRevenue.subscribers, metrics.monetization.adRevenue.watchHours))}`,
    `Estimated revenue this month: ${revenue}`,
    metrics.revenueNote,
    "",
    "Eligibility values are estimates from the available API metrics. YouTube Studio's Earn tab is authoritative for eligible public watch hours, Shorts views, country and policy requirements.",
  ].join("\n");
}

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

async function scoreOneMatureVideo(token: string, videos: Video[]): Promise<void> {
  const now = Date.now();
  const candidates = videos
    .filter((video) => {
      const age = now - Date.parse(video.publishedAt);
      return video.privacyStatus === "public" && age >= 9 * 86400000 && age <= 90 * 86400000;
    })
    .sort((a, b) => Date.parse(a.publishedAt) - Date.parse(b.publishedAt));
  const scores = await env.STATE.list({ prefix: "score:" });
  const scoredIds = new Set(scores.keys.map((key) => key.name.slice("score:".length)));
  const video = candidates.find((candidate) => !scoredIds.has(candidate.id));
  if (!video) return;

  const published = new Date(video.publishedAt);
  const row = await analyticsRow(token, dateOnly(published), dateOnly(shiftDate(published, 6)), "views", {
    dimensions: "video",
    filters: `video==${video.id}`,
  });
  const views = row.views ?? 0;
  const previous = await Promise.all(scores.keys.map((key) => env.STATE.get<{ views: number; title: string; id: string; publishedAt: string }>(key.name, "json")));
  const baseline = previous
    .filter((item): item is { views: number; title: string; id: string; publishedAt: string } => item !== null)
    .filter((item) => item.publishedAt < video.publishedAt)
    .sort((a, b) => Date.parse(a.publishedAt) - Date.parse(b.publishedAt))
    .slice(-5)
    .map((item) => item.views);
  const record = { id: video.id, title: video.title, views, publishedAt: video.publishedAt, baselineMedian: baseline.length >= 3 ? median(baseline) : null };
  await env.STATE.put(`score:${video.id}`, JSON.stringify(record));

  if (record.baselineMedian !== null && views >= Math.max(1, record.baselineMedian * GOOD_POST_MULTIPLIER)) {
    const alertKey = `alert:${video.id}`;
    if (!(await env.STATE.get(alertKey))) {
      const metrics = await readMetrics(token);
      await sendEmail(
        `Awakening post is outperforming its recent baseline: ${video.title}`,
        [`A post passed the good-performance check.`, `Video: ${video.title}`, `First-seven-day views: ${views.toLocaleString()}`, `Recent-video median: ${record.baselineMedian.toFixed(0)}`, `Threshold: ${GOOD_POST_MULTIPLIER}x the median`, "", metricsReport(metrics, "Current channel snapshot")].join("\n"),
      );
      await env.STATE.put(alertKey, new Date().toISOString());
    }
  }
}

async function runMonitor(now = new Date()): Promise<void> {
  if (!configured()) {
    console.log(JSON.stringify({ event: "monitor_skipped", reason: "required secrets are not configured" }));
    return;
  }
  const token = await accessToken();
  const metrics = await readMetrics(token);
  const videos = await channelVideos(token);
  await scoreOneMatureVideo(token, videos);

  if (isLastDayOfMonth(now)) {
    const { year, month } = monthParts(now);
    const key = `month-report:${year}-${String(month).padStart(2, "0")}`;
    if (!(await env.STATE.get(key))) {
      await sendEmail(`Awakening month-end YouTube report — ${year}-${String(month).padStart(2, "0")}`, metricsReport(metrics, "Month-end channel report"));
      await env.STATE.put(key, now.toISOString());
    }
  }
  console.log(JSON.stringify({ event: "monitor_complete", subscribers: metrics.subscribers, watchHours365Days: metrics.watchHours365Days }));
}

export default {
  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname === "/api/health") {
      return Response.json({ service: "awakening-youtube-monitor", connected: configured() });
    }
    if (url.pathname === "/api/report" && request.method === "POST") {
      return saveAgentReport(request);
    }
    if (url.pathname === "/api/dashboard-status" && request.method === "GET") {
      if (!(await authorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
      try {
        return await dashboardAgentStatus();
      } catch (error) {
        console.error(JSON.stringify({ event: "agent_dashboard_failed", error: error instanceof Error ? error.message : String(error) }));
        return Response.json({ error: "Could not load agent status" }, { status: 502 });
      }
    }
    if (url.pathname === "/api/videos" && request.method === "GET") {
      return readyVideoArtifacts(request);
    }
    if (url.pathname === "/api/james/status" && request.method === "GET") {
      if (!(await jamesAuthorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
      try {
        return await jamesOfficeStatus();
      } catch (error) {
        console.error(JSON.stringify({ event: "james_status_failed", error: error instanceof Error ? error.message : String(error) }));
        return Response.json({ error: "Could not load James Office status." }, { status: 502 });
      }
    }
    if (url.pathname === "/api/boss/lessons" || url.pathname.startsWith("/api/boss/lessons/")) {
      return bossLessonsEndpoint(request, url);
    }
    if (url.pathname.startsWith("/api/relay")) return relayEndpoint(request, url);
    if (url.pathname === "/api/status") {
      if (!configured()) return Response.json({ connected: false, setupRequired: true }, { status: 503 });
      if (!(await authorized(request))) return Response.json({ error: "Unauthorized" }, { status: 401 });
      try {
        const metrics = await readMetrics(await accessToken());
        return Response.json(metrics, { headers: { "Cache-Control": "no-store" } });
      } catch (error) {
        console.error(JSON.stringify({ event: "status_failed", error: error instanceof Error ? error.message : String(error) }));
        return Response.json({ error: "Could not read YouTube analytics. Check OAuth scopes and channel authorization." }, { status: 502 });
      }
    }
    if (url.pathname.startsWith("/api/")) return Response.json({ error: "Not found" }, { status: 404 });
    return env.ASSETS.fetch(request);
  },
  async scheduled(controller: ScheduledController, _bindings: unknown, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(runMonitor(new Date(controller.scheduledTime)));
  },
} satisfies ExportedHandler;
