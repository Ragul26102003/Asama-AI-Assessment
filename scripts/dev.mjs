import { existsSync, readFileSync } from "node:fs";
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { resolveVenvPython } from "./run-python.mjs";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const rootDir = path.resolve(__dirname, "..");
const frontendDir = path.join(rootDir, "frontend");
const require = createRequire(import.meta.url);

function loadDotEnv(envPath) {
  if (!existsSync(envPath)) {
    return {};
  }
  const loaded = {};
  const raw = readFileSync(envPath, "utf8");
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) {
      continue;
    }
    const eqIndex = trimmed.indexOf("=");
    if (eqIndex <= 0) {
      continue;
    }
    const key = trimmed.slice(0, eqIndex).trim();
    let value = trimmed.slice(eqIndex + 1).trim();
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }
    loaded[key] = value;
  }
  return loaded;
}

function resolveViteEntrypoint() {
  const candidates = [
    path.join(rootDir, "node_modules", "vite", "bin", "vite.js"),
    path.join(frontendDir, "node_modules", "vite", "bin", "vite.js"),
  ];
  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      return candidate;
    }
  }
  try {
    const pkgPath = require.resolve("vite/package.json", { paths: [frontendDir, rootDir] });
    return path.join(path.dirname(pkgPath), "bin", "vite.js");
  } catch {
    return null;
  }
}

function terminateChild(child) {
  if (!child || child.exitCode !== null || child.killed) {
    return;
  }
  if (process.platform === "win32" && child.pid) {
    try {
      spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], {
        stdio: "ignore",
        windowsHide: true,
      });
      return;
    } catch {
      // Fallback to standard kill below.
    }
  }
  try {
    child.kill("SIGTERM");
  } catch {
    // Process already exited.
  }
}

const args = new Set(process.argv.slice(2));
const backendOnly = args.has("--backend-only");
const frontendOnly = args.has("--frontend-only");

const dotEnv = loadDotEnv(path.join(rootDir, ".env"));
const mergedEnv = { ...dotEnv, ...process.env };

const backendHost = mergedEnv.BACKEND_HOST || "127.0.0.1";
const backendPort = mergedEnv.BACKEND_PORT || "8000";

let frontendPort = "5173";
if (mergedEnv.FRONTEND_URL) {
  try {
    const parsed = new URL(mergedEnv.FRONTEND_URL);
    if (parsed.port) {
      frontendPort = parsed.port;
    }
  } catch {
    // Keep default port 5173 if FRONTEND_URL is malformed.
  }
}

const children = [];
let shuttingDown = false;

function shutdown(exitCode = 0) {
  if (shuttingDown) {
    return;
  }
  shuttingDown = true;
  for (const child of children) {
    terminateChild(child);
  }
  setTimeout(() => process.exit(exitCode), 150);
}

process.on("SIGINT", () => {
  console.log("\n[asama] Received SIGINT, shutting down services...");
  shutdown(0);
});

process.on("SIGTERM", () => {
  console.log("\n[asama] Received SIGTERM, shutting down services...");
  shutdown(0);
});

function isConfigured(val) {
  if (!val) return false;
  const lower = String(val).trim().toLowerCase();
  if (!lower) return false;
  return !["change-me", "your-", "<", "sk-your-", "replace-"].some((p) => lower.startsWith(p));
}

if (!frontendOnly) {
  const pythonBin = resolveVenvPython(rootDir);
  if (!existsSync(pythonBin)) {
    console.error(
      `[asama] Missing Python virtual environment at ${pythonBin}.\n` +
        `Run 'py -3.12 -m venv .venv' and '.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt'.`
    );
    process.exit(1);
  }

  console.log(`[asama] Starting FastAPI backend on http://${backendHost}:${backendPort}`);
  const backendProc = spawn(
    pythonBin,
    [
      "-m",
      "uvicorn",
      "backend.app.main:app",
      "--host",
      backendHost,
      "--port",
      String(backendPort),
      "--reload",
    ],
    {
      cwd: rootDir,
      stdio: "inherit",
      env: {
        ...mergedEnv,
        PYTHONUNBUFFERED: "1",
      },
    }
  );

  backendProc.on("error", (err) => {
    console.error(`[asama] Failed to start FastAPI backend: ${err.message}`);
    shutdown(1);
  });

  backendProc.on("exit", (code) => {
    if (!shuttingDown) {
      console.error(`[asama] Backend exited unexpectedly (code=${code ?? "null"}).`);
      shutdown(code ?? 1);
    }
  });

  children.push(backendProc);

  if (isConfigured(mergedEnv.DATABASE_URL) && isConfigured(mergedEnv.REDIS_URL)) {
    console.log("[asama] DATABASE_URL and REDIS_URL detected — starting Redis Streams worker...");
    const workerProc = spawn(
      pythonBin,
      ["-m", "backend.app.workers.runner"],
      {
        cwd: rootDir,
        stdio: "inherit",
        env: {
          ...mergedEnv,
          PYTHONUNBUFFERED: "1",
        },
      }
    );
    workerProc.on("error", (err) => {
      console.error(`[asama] Worker failed to start: ${err.message}`);
    });
    children.push(workerProc);
  } else {
    console.log(
      "[asama] Redis Streams worker paused (DATABASE_URL and REDIS_URL not both configured in .env)."
    );
  }
}

if (!backendOnly) {
  const viteEntry = resolveViteEntrypoint();
  if (!viteEntry) {
    console.error(
      "[asama] Vite is not installed. Run 'npm install' in the project root before running 'npm run dev'."
    );
    shutdown(1);
  } else {
    console.log(`[asama] Starting React + Vite frontend on http://localhost:${frontendPort}`);
    const frontendProc = spawn(
      process.execPath,
      [viteEntry, "--port", String(frontendPort), "--host", "127.0.0.1"],
      {
        cwd: frontendDir,
        stdio: "inherit",
        env: {
          ...mergedEnv,
          BACKEND_HOST: backendHost,
          BACKEND_PORT: String(backendPort),
          FRONTEND_PORT: String(frontendPort),
        },
      }
    );

    frontendProc.on("error", (err) => {
      console.error(`[asama] Failed to start Vite frontend: ${err.message}`);
      shutdown(1);
    });

    frontendProc.on("exit", (code) => {
      if (!shuttingDown) {
        console.error(`[asama] Frontend exited unexpectedly (code=${code ?? "null"}).`);
        shutdown(code ?? 1);
      }
    });

    children.push(frontendProc);
  }
}
