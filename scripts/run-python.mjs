import { existsSync } from "node:fs";
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const rootDir = path.resolve(__dirname, "..");

export function resolveVenvPython(baseDir = rootDir) {
  return process.platform === "win32"
    ? path.join(baseDir, ".venv", "Scripts", "python.exe")
    : path.join(baseDir, ".venv", "bin", "python");
}

if (path.resolve(process.argv[1] || "") === __filename) {
  const pythonBin = resolveVenvPython();
  if (!existsSync(pythonBin)) {
    console.error(
      `[asama] Python virtual environment not found at: ${pythonBin}\n` +
        `Create it with Python 3.12+ (e.g., 'py -3.12 -m venv .venv') and install requirements.`
    );
    process.exit(1);
  }

  const args = process.argv.slice(2);
  const child = spawn(pythonBin, args, {
    cwd: rootDir,
    stdio: "inherit",
    env: process.env,
  });

  child.on("exit", (code, signal) => {
    if (signal) {
      process.kill(process.pid, signal);
      return;
    }
    process.exit(code ?? 0);
  });
}
