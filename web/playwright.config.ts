import { defineConfig, devices } from "@playwright/test";
import { FIRST_PORT, NOON, serverAddress } from "./tests/journeys/day";

/**
 * Browser journeys: complete tasks of the owner against the real backend.
 * The server uses a temporary data directory and the built client, so a run
 * never reads or writes an installation database, and every run happens on the
 * day of `tests/journeys/day.ts`. Each worker has its own server and database.
 */
const WORKERS = 4;

export default defineConfig({
  testDir: "tests/journeys",
  outputDir: "var/journeys/results",
  reporter: [["list"], ["html", { outputFolder: "var/journeys/report", open: "never" }]],
  fullyParallel: true,
  workers: WORKERS,
  retries: 0,
  use: {
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `bash tests/journeys/serve.sh ${FIRST_PORT} ${WORKERS} ${NOON}`,
    url: `${serverAddress(WORKERS - 1)}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
    // The script then removes its temporary databases.
    gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 },
  },
});
