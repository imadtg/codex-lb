// Run only against a trusted local T3 checkout. No server, device or real thread.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = process.argv[2]!;
const effect = process.env.LAB_EFFECT ?? join(root, "apps/server/node_modules/effect");
const DateTime = await import(join(effect, "dist/DateTime.js"));
const Option = await import(join(effect, "dist/Option.js"));
const { classifyCodexManagedError } = await import(join(root, "apps/server/src/provider/CodexManagedErrors.ts"));
const load = (file: string) => readFileSync(join(root, file), "utf8");

// Use the real pure functions without initializing T3's server or React Native.
// Require exact function boundaries so a source change fails the probe loudly.
function section(file: string, start: string, end: string) {
  const source = load(file);
  const a = source.indexOf(start);
  const b = source.indexOf(end, a + start.length);
  assert(a >= 0 && b > a, file + " changed at " + start);
  return source.slice(a, b).replace(/^export /gm, "");
}
function compile(source: string, result: string, bindings: Record<string, unknown>) {
  const transpiler = new Bun.Transpiler({
    loader: "tsx",
    tsconfig: { compilerOptions: { jsx: "react", jsxFactory: "h", jsxFragmentFactory: "Fragment" } },
  });
  const js = transpiler.transformSync(source);
  return new Function(...Object.keys(bindings), js + "\nreturn " + result)(...Object.values(bindings));
}

const limits = "apps/server/src/provider/codexUsageLimits.ts";
const {mergeCodexRateLimits, failureResetAt, limitRecoveryOwnsSnooze, threadLimitNoticeResetAt} = compile([
  section("packages/provider-core/src/server/usageLimits.ts", "export function clampPercent", "function sortWindows"),
  section(limits, "const SESSION_MINS", "function codexResetCreditsToContract"),
  section(limits, "export function mergeCodexRateLimits", "\n}\n",) + "\n}",
  section("packages/shared/src/usageLimits.ts", "export function planUsageWindows", "const SCOPED_WINDOW_PREFIX"),
  section("packages/shared/src/orchestrationV2ThreadError.ts", "export function usageLimitNoticeResetAt", "export function usageLimitRunPresentedAsLatest"),
  section(limits, "export function activeCodexUsageLimit", "export function codexMessageResetAt"),
  section(limits, "export function codexMessageResetAt", "\n}\n") + "\n}",
  section("apps/server/src/orchestration-v2/Adapters/CodexAdapter.ts", "function failureResetAt", "interface ActiveCodexTurnContext"),
  section("packages/client-runtime/src/state/threadExecution.ts", "export function limitRecoveryOwnsSnooze", "export function threadRuntimeHasInterruptibleRun"),
].join("\n"), "{mergeCodexRateLimits, failureResetAt, limitRecoveryOwnsSnooze, threadLimitNoticeResetAt}", {DateTime, Option, classifyCodexManagedError});

const {snapshots = [], error = {}, projection, observedMs, case: scenario} = await Bun.stdin.json();
const snapshot = snapshots.reduce(mergeCodexRateLimits, undefined);
const failed = projection?.class === "usage_limit" || error.codexErrorInfo === "usageLimitExceeded";
assert.equal(failed, scenario !== "spare");
const failure = {code: error.codexErrorInfo, message: error.message ?? ""};
const now = observedMs ?? Date.now();
const at = projection ? projection.resetAt ?? null : failureResetAt(failure, snapshot, {failedAt: DateTime.makeUnsafe(now), zone: DateTime.zoneMakeNamed("UTC").value});
if (!projection) assert.equal(at !== null, failed);
if (failed && at) assert(Date.parse(at) > now && Date.parse(at) - now < 3700000);
const actions = new Map<string, () => void>();
const updates: any[] = [];
const card = compile(
  section("apps/mobile/src/features/threads/UsageLimitRecoveryCard.tsx", "export function UsageLimitRecoveryCard", "function RecoveryAction"),
  "UsageLimitRecoveryCard",
  {
    View: "View", Text: "Text", T: "T", Fragment: "Fragment", RecoveryAction: "Action",
    h: (type: string, props: any) => {
      if (type === "Action" && !props.disabled) actions.set(props.label, props.onPress);
      return type;
    },
    CHATGPT_USAGE_LIMIT_CODE: "sharing", CHATGPT_WORKSPACE_USAGE_LIMIT_CODE: "workspace",
    useMessages: () => ({}), useGT: () => (s: TemplateStringsArray) => s.join(""),
    useNowAfter: () => now, threadLimitNoticeResetAt, useState: (x: unknown) => [x, () => {}],
    useDeadlinePassed: (t: number | null) => t !== null && t <= now,
    threadEnvironment: {}, useAtomCommand: () => async (p: any) => updates.push(p.input.limitRecovery),
    AsyncResult: {isFailure: () => false}, limitRecoveryOwnsSnooze,
  },
);
function render(reset: string | null, recovery?: unknown) {
  actions.clear();
  return card({environmentId: "lab", thread: {
    id: "synthetic", latestRun: {runId: "r", completedAt: new Date(now).toISOString()},
    runtime: {status: failed ? "failed" : "completed", lastErrorClass: failed ? "usage_limit" : null, usageLimitResetAt: reset},
    limitRecovery: recovery,
  }});
}
if (projection && !at) {
  render(at);
  assert.equal(actions.size, 0);
  console.log("Mobile recovery unavailable", scenario);
  process.exit(0);
}
if (failed) {
  render(null);
  assert.equal(actions.size, 0);
  render(new Date(now - 1000).toISOString());
  assert.equal(actions.size, 0);
  render(at);
  assert(actions.has("Resume at reset"));
  actions.get("Resume at reset")!();
  assert.deepEqual(updates[0], {runId: "r", resetAt: at, autoResume: true});
  render(at, updates[0]);
  actions.get("Cancel auto-resume")!();
  assert.equal(updates[1].autoResume, false);
  const next = Math.floor(now / 1000) + 7200;
  const late = mergeCodexRateLimits(snapshot, {primary: {usedPercent: 100, resetsAt: next}});
  assert.equal(failureResetAt(failure, late), new Date(next * 1000).toISOString());
} else {
  assert.equal(render(at), null);
}
console.log("T3 reset extraction and mobile action checks passed", scenario);
