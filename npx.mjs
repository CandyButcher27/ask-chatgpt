#!/usr/bin/env node
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";

const { version } = JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8"));
const child = spawn("uvx", [`ask-chatgpt@${version}`, ...process.argv.slice(2)], { stdio: "inherit" });

// Ctrl+C reaches the child too; stay alive so its exit code and last output are not lost.
process.on("SIGINT", () => {});
child.on("error", (e) => {
  console.error(
    e.code === "ENOENT"
      ? "error: ask-chatgpt needs uv. Install it with: winget install --id=astral-sh.uv -e\nThen open a new terminal and try again."
      : `error: ${e.message}`,
  );
  process.exitCode = 1;
});
child.on("exit", (code) => {
  process.exitCode = code ?? 1;
});
