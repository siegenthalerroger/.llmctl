// Load a generated Pi extension against a stand-in for Pi's ExtensionAPI and
// fire the events a scenario names, printing what each handler returned.
//
// Usage: node pi_extension_harness.mjs <extension.ts> <scenario.json>
//
// The scenario is {"cwd": "...", "steps": [{"event": "...", "payload": {...}}]}.
// Output is one JSON object: the servers registered, the notifications shown,
// whether a handler aborted the run, and one result per step.
// Node strips the extension's TypeScript types itself (22.18 and later).

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const [extensionPath, scenarioPath] = process.argv.slice(2);
const scenario = JSON.parse(readFileSync(scenarioPath, "utf8"));

const handlers = new Map();
const registered = {};
const notifications = [];
let aborted = false;

const pi = {
	on(event, handler) {
		if (!handlers.has(event)) handlers.set(event, []);
		handlers.get(event).push(handler);
	},
	registerMcpServer(name, config) {
		if (!/^[A-Za-z0-9_-]+$/.test(name)) throw new Error(`invalid server name ${name}`);
		registered[name] = config;
	},
};

const ctx = {
	cwd: scenario.cwd,
	hasUI: true,
	// `"aborted": true` in the scenario hands handlers a signal aborted before they run.
	signal: scenario.aborted ? AbortSignal.abort() : undefined,
	ui: {
		notify(message, level) {
			notifications.push({ message, level });
		},
		async confirm() {
			return scenario.confirm ?? false;
		},
	},
	sessionManager: {
		getSessionId: () => "session-1",
		getSessionFile: () => "/tmp/session.jsonl",
	},
	abort() {
		aborted = true;
	},
};

const module = await import(pathToFileURL(extensionPath).href);
await module.default(pi);

const results = [];
for (const step of scenario.steps) {
	const event = structuredClone(step.payload ?? {});
	if (step.event === "before_agent_start") event.systemPromptOptions = { sections: {} };
	let result;
	for (const handler of handlers.get(step.event) ?? []) result = (await handler(event, ctx)) ?? result;
	results.push(step.event === "before_agent_start" ? event.systemPromptOptions.sections : (result ?? null));
}

process.stdout.write(JSON.stringify({ registered, notifications, aborted, results }));
