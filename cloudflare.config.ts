import { bindings, defineConfig, triggers } from "cf/config";
import * as entrypoint from "./src/worker.ts" with { type: "cf-worker" };

export default defineConfig({
  worker: {
    name: "awakening-youtube-monitor",
    entrypoint,
    compatibilityDate: "2026-12-29",
    workersDev: true,
    assets: { runWorkerFirst: ["/api/*"] },
    env: {
      ASSETS: bindings.assets(),
      STATE: bindings.kv({ id: "653ec7dbaa3d4e3ab370777385022cc9" }),
      GOOGLE_CLIENT_ID: bindings.secret(),
      GOOGLE_CLIENT_SECRET: bindings.secret(),
      GOOGLE_REFRESH_TOKEN: bindings.secret(),
      REPORT_EMAIL: bindings.secret(),
      DASHBOARD_TOKEN: bindings.secret(),
      REPORT_API_SECRET: bindings.secret(),
      GITHUB_ACTIONS_TOKEN: bindings.secret(),
      JAMES_OFFICE_GITHUB_TOKEN: bindings.secret(),
      JAMES_DASHBOARD_TOKEN: bindings.secret(),
    },
    triggers: [triggers.scheduled({ schedule: "0 22 * * *" })],
    observability: {
      enabled: true,
      logs: { enabled: true, headSamplingRate: 1 },
      traces: { enabled: true, headSamplingRate: 0.1 },
    },
  },
});
