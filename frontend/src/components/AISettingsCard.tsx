import { Bot, Sparkles } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { toast } from "sonner";
import { api } from "../api/client";
import { useAIStats } from "../api/queries";
import type { AIProvider, AITestResult, AppSettings, ItemOut, ReasoningEffort } from "../api/types";
import { formatCostUsd, formatTokens, hostOf } from "../format";
import { Badge, Button, Card, Field, Input, Select, Switch } from "./ui";

const PROVIDERS: { value: AIProvider; label: string }[] = [
	{ value: "ollama", label: "Ollama" },
	{ value: "openai", label: "OpenAI" },
	{ value: "anthropic", label: "Anthropic" },
	{ value: "gemini", label: "Google Gemini" },
	{ value: "openrouter", label: "OpenRouter" },
];

export function AISettingsCard({
	settings,
	onSave,
	saving = false,
	items,
}: {
	settings: AppSettings;
	onSave: (changes: Partial<AppSettings>) => Promise<void> | void;
	saving?: boolean;
	items: ItemOut[];
}) {
	const { data: aiStats } = useAIStats();
	const [draft, setDraft] = useState(settings);
	const [testItemId, setTestItemId] = useState("");
	const [testing, setTesting] = useState(false);
	const [testResult, setTestResult] = useState<AITestResult | null>(null);
	const [testError, setTestError] = useState<string | null>(null);

	useEffect(() => {
		setDraft(settings);
	}, [settings]);

	useEffect(() => {
		if (!testItemId && items.length) setTestItemId(String(items[0].id));
	}, [items, testItemId]);

	const set = <K extends keyof AppSettings>(key: K, val: AppSettings[K]) =>
		setDraft((prev) => ({ ...prev, [key]: val }));

	const aiChanges = (): Partial<AppSettings> => ({
		ai_provider: draft.ai_provider,
		ai_model: draft.ai_model.trim(),
		ai_api_key: draft.ai_api_key,
		ai_api_base: draft.ai_api_base.trim(),
		ai_temperature: Number(draft.ai_temperature) || 0.1,
		ai_max_tokens: Number(draft.ai_max_tokens) || 1000,
		ai_timeout: Number(draft.ai_timeout) || 30,
		ai_thinking: draft.ai_thinking,
		ai_reasoning_effort: draft.ai_reasoning_effort,
	});

	async function handleSubmit(event: FormEvent) {
		event.preventDefault();
		await onSave(aiChanges());
	}

	async function handleTestAI() {
		if (!testItemId) return;
		setTesting(true);
		setTestResult(null);
		setTestError(null);
		try {
			setTestResult(await api.testAI({ item_id: Number(testItemId), settings: aiChanges() }));
		} catch (err) {
			const msg = err instanceof Error ? err.message : "Test AI failed";
			setTestError(msg);
			toast.error(msg);
		} finally {
			setTesting(false);
		}
	}

	return (
		<Card className="p-5 space-y-5">
			<div className="flex items-center gap-2.5">
				<div className="size-9 rounded-xl bg-accent/12 text-accent flex items-center justify-center">
					<Bot className="size-4" />
				</div>
				<div>
					<h2 className="text-base font-semibold text-fg">Vision AI Model & Usage</h2>
					<p className="text-xs text-muted">
						Used when fast HTTP/DOM structured extraction cannot read a page.
					</p>
				</div>
			</div>

			{aiStats && (
				<div className="space-y-3 rounded-xl border border-border bg-bg p-3.5">
					<div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
						<div>
							<div className="text-[11px] text-muted">AI calls</div>
							<div className="text-sm font-semibold tabular-nums text-fg">
								{aiStats.total_calls}
							</div>
						</div>
						<div>
							<div className="text-[11px] text-muted">HTTP fast-path</div>
							<div className="text-sm font-semibold tabular-nums text-emerald-600 dark:text-emerald-400">
								{aiStats.http_fast_path}
							</div>
						</div>
						<div>
							<div className="text-[11px] text-muted">Skipped unchanged</div>
							<div className="text-sm font-semibold tabular-nums text-fg">
								{aiStats.total_skips}
							</div>
						</div>
						<div>
							<div className="text-[11px] text-muted">Tokens (in / out)</div>
							<div className="text-sm font-semibold tabular-nums text-fg">
								{formatTokens(aiStats.input_tokens)} / {formatTokens(aiStats.output_tokens)}
							</div>
						</div>
						<div>
							<div className="text-[11px] text-muted">Estimated cost</div>
							<div className="text-sm font-semibold tabular-nums text-fg">
								{formatCostUsd(aiStats.total_cost_usd)}
							</div>
						</div>
					</div>
					{aiStats.by_model.length > 0 && (
						<div className="pt-2 border-t border-border space-y-1">
							{aiStats.by_model.map((entry) => (
								<div
									key={`${entry.provider}:${entry.model}`}
									className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted"
								>
									<span>
										<strong className="text-fg font-medium">{entry.provider}</strong> /{" "}
										{entry.model}
									</span>
									<span className="tabular-nums">
										{entry.calls} calls · {formatTokens(entry.input_tokens)} in ·{" "}
										{formatTokens(entry.output_tokens)} out · {formatCostUsd(entry.cost_usd)}
									</span>
								</div>
							))}
						</div>
					)}
				</div>
			)}

			<form onSubmit={handleSubmit} className="space-y-4">
				<div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
					<Field label="Provider">
						<Select
							value={draft.ai_provider}
							onChange={(e) => set("ai_provider", e.target.value as AIProvider)}
						>
							{PROVIDERS.map((p) => (
								<option key={p.value} value={p.value}>
									{p.label}
								</option>
							))}
						</Select>
					</Field>
					<Field label="Model">
						<Input
							required
							placeholder="gemma3:4b"
							value={draft.ai_model}
							onChange={(e) => set("ai_model", e.target.value)}
						/>
					</Field>
				</div>

				<div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
					<Field label="API key" hint="Stored encrypted; leave masked to keep">
						<Input
							type="password"
							placeholder="Not required for local Ollama"
							value={draft.ai_api_key}
							onChange={(e) => set("ai_api_key", e.target.value)}
						/>
					</Field>
					<Field label="Custom base URL" hint="Optional endpoint override">
						<Input
							placeholder={draft.ai_provider === "ollama" ? "http://localhost:11434" : "Default"}
							value={draft.ai_api_base}
							onChange={(e) => set("ai_api_base", e.target.value)}
						/>
					</Field>
				</div>

				<div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
					<Field label="Temperature">
						<Input
							type="number"
							min="0"
							max="2"
							step="0.05"
							value={draft.ai_temperature}
							onChange={(e) => set("ai_temperature", Number(e.target.value))}
						/>
					</Field>
					<Field label="Max tokens">
						<Input
							type="number"
							min="16"
							step="1"
							value={draft.ai_max_tokens}
							onChange={(e) => set("ai_max_tokens", Number(e.target.value))}
						/>
					</Field>
					<Field label="Timeout (seconds)">
						<Input
							type="number"
							min="1"
							step="1"
							value={draft.ai_timeout}
							onChange={(e) => set("ai_timeout", Number(e.target.value))}
						/>
					</Field>
				</div>

				<div className="flex flex-wrap items-center justify-between gap-4 pt-1">
					<Switch
						checked={draft.ai_thinking}
						onChange={(v) => set("ai_thinking", v)}
						label="Enable reasoning / thinking"
						description="Off by default for faster, cheaper price reads"
					/>
					{draft.ai_thinking && (
						<Field label="Reasoning effort" className="w-40">
							<Select
								value={draft.ai_reasoning_effort}
								onChange={(e) => set("ai_reasoning_effort", e.target.value as ReasoningEffort)}
							>
								<option value="low">Low</option>
								<option value="medium">Medium</option>
								<option value="high">High</option>
							</Select>
						</Field>
					)}
				</div>

				<div className="flex justify-end">
					<Button type="submit" variant="primary" busy={saving}>
						Save AI settings
					</Button>
				</div>
			</form>

			<div className="pt-4 border-t border-border space-y-3">
				<div className="flex flex-wrap items-end gap-3">
					<Field label="Test current AI draft on item" className="flex-1 min-w-[200px]">
						<Select
							value={testItemId}
							onChange={(e) => setTestItemId(e.target.value)}
							disabled={!items.length}
						>
							{items.length ? (
								items.map((i) => (
									<option key={i.id} value={i.id}>
										{i.name || hostOf(i.url)}
									</option>
								))
							) : (
								<option value="">Add an item first to test extraction</option>
							)}
						</Select>
					</Field>
					<Button onClick={handleTestAI} busy={testing} disabled={!testItemId || !items.length}>
						<Sparkles className="size-3.5" />
						Test AI
					</Button>
				</div>
				{testError && <p className="text-xs text-rose-600 dark:text-rose-400">{testError}</p>}
				{testResult && (
					<div className="rounded-xl border border-border bg-bg p-3 text-xs space-y-2">
						<div className="flex items-center justify-between">
							<span className="font-medium text-fg">Completed in {testResult.seconds}s</span>
							{testResult.error ? (
								<Badge tone="danger">Parse error</Badge>
							) : (
								<Badge tone="success">Valid JSON</Badge>
							)}
						</div>
						{testResult.error && (
							<p className="text-rose-600 dark:text-rose-400">{testResult.error}</p>
						)}
						<pre className="overflow-x-auto text-[11px] text-muted whitespace-pre-wrap">
							{testResult.extraction
								? JSON.stringify(testResult.extraction, null, 2)
								: testResult.reply}
						</pre>
					</div>
				)}
			</div>
		</Card>
	);
}
