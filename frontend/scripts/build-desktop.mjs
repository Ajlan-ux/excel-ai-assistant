import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";

const frontendDirectory = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const result = spawnSync("npm", ["run", "build"], {
  cwd: frontendDirectory,
  env: {
    ...process.env,
    VITE_API_BASE_URL: process.env.VITE_API_BASE_URL || "http://127.0.0.1:8000",
  },
  stdio: "inherit",
  shell: process.platform === "win32",
});

if (result.error) {
  console.error("Could not start the desktop frontend build:", result.error.message);
  process.exit(1);
}
process.exit(result.status ?? 1);
