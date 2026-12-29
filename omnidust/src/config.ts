// Config loader for the pipeline.
// Reads pipeline_config.yaml. Uses a minimal YAML parser to avoid adding dependencies.

import { readFileSync } from "fs";
import { join } from "path";
import type { PipelineConfig } from "./types.js";

// Minimal YAML parser for the flat/nested config we use.
function parseYaml(text: string): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  const stack: { indent: number; obj: Record<string, unknown> }[] = [
    { indent: -1, obj: result },
  ];
  const lines = text.split("\n");
  for (const rawLine of lines) {
    const line = rawLine.replace(/\r$/, "");
    if (!line.trim() || line.trim().startsWith("#")) continue;
    const indent = line.length - line.trimStart().length;
    const trimmed = line.trim();
    // pop stack to correct level
    while (stack.length > 1 && indent <= stack[stack.length - 1].indent) {
      stack.pop();
    }
    const parent = stack[stack.length - 1].obj;
    const colonIdx = trimmed.indexOf(":");
    if (colonIdx === -1) continue;
    const key = trimmed.slice(0, colonIdx).trim();
    const valRaw = trimmed.slice(colonIdx + 1).trim();
    // strip inline comments
    const val = stripComment(valRaw);
    if (val === "") {
      // nested object
      const child: Record<string, unknown> = {};
      parent[key] = child;
      stack.push({ indent, obj: child });
    } else if (val.startsWith("[") && val.endsWith("]")) {
      // array
      const inner = val.slice(1, -1).trim();
      if (inner === "") {
        parent[key] = [];
      } else {
        parent[key] = inner.split(",").map((s) => parseScalar(s.trim()));
      }
    } else {
      parent[key] = parseScalar(val);
    }
  }
  return result;
}

function stripComment(v: string): string {
  // remove trailing comment not inside quotes
  let inQuote = false;
  for (let i = 0; i < v.length; i++) {
    const c = v[i];
    if (c === '"' || c === "'") inQuote = !inQuote;
    if (c === "#" && !inQuote) {
      return v.slice(0, i).trim();
    }
  }
  return v.trim();
}

function parseScalar(v: string): unknown {
  if (v === "true") return true;
  if (v === "false") return false;
  if (v === "null") return null;
  if (/^-?\d+(\.\d+)?$/.test(v)) return Number(v);
  if ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'"))) {
    return v.slice(1, -1);
  }
  return v;
}

export function loadConfig(path?: string): PipelineConfig {
  if (path) {
    const text = readFileSync(path, "utf-8");
    const raw = parseYaml(text) as unknown as PipelineConfig;
    return raw;
  }
  // try a few candidate locations
  const candidates = [
    join(process.cwd(), "config", "pipeline_config.yaml"),
    join(process.cwd(), "omnidust", "config", "pipeline_config.yaml"),
    join(process.cwd(), "..", "omnidust", "config", "pipeline_config.yaml"),
  ];
  for (const c of candidates) {
    try {
      const text = readFileSync(c, "utf-8");
      const raw = parseYaml(text) as unknown as PipelineConfig;
      return raw;
    } catch {
      // try next
    }
  }
  throw new Error("pipeline_config.yaml not found");
}

export function saveConfig(cfg: PipelineConfig, path?: string): void {
  // not implemented: config is edited by hand
  void cfg;
  void path;
}