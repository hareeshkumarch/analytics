import { defineConfig } from "@playwright/test";

const api = process.env.JOURNEY_API_PORT ?? "8000";
const web = process.env.JOURNEY_WEB_PORT ?? "8080";
const folder = process.env.JOURNEY_FOLDER ?? "/tmp/stitch-journey";

export default defineConfig({
  testDir: "./journey",
  timeout: 240_000,
  expect: { timeout: 30_000 },
  workers: 1,
  outputDir: "test-results/journey-runs",
  use: { baseURL: `http://127.0.0.1:${web}`, headless: true, screenshot: "only-on-failure", acceptDownloads: true },
  webServer: [
    {
      command: `rm -rf ${folder} && mkdir -p ${folder} && cd ../backend && python -m app.evaluation.serve --port ${api} --warehouse ${folder}/trap_warehouse.duckdb --artifacts ${folder}/artifacts`,
      url: `http://127.0.0.1:${api}/api/v1/auth/status`,
      env: { SIGN_IN: "required", DATABASE_URL: `sqlite:///${folder}/stitch.sqlite` },
      reuseExistingServer: false,
      timeout: 180_000,
    },
    {
      command: `npx next start -p ${web} -H 127.0.0.1`,
      url: `http://127.0.0.1:${web}/signin`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
