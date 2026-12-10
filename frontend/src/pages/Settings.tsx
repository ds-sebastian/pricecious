import {
	Activity,
	DatabaseBackup,
	Download,
	RefreshCw,
	Rss,
	SlidersHorizontal,
	Upload,
} from "lucide-react";
import { type ChangeEvent, type FormEvent, useEffect, useState } from "react";
import { toast } from "sonner";
import { api } from "../api/client";
import { useItems, useSettings, useSettingsMutations } from "../api/queries";
import type { AppSettings, ImportItemIn, ImportPayloadInput, ImportResult } from "../api/types";
import { AISettingsCard } from "../components/AISettingsCard";
import { NotificationLogCard } from "../components/NotificationLogCard";
import { NotificationProfilesCard } from "../components/NotificationProfilesCard";
import { Badge, Button, Card, Field, Input, Skeleton, Switch } from "../components/ui";

export function Settings() {
	const { data: settings, isLoading } = useSettings();
	const { data: items = [] } = useItems();
	const mut = useSettingsMutations();

	async function savePartial(changes: Partial<AppSettings>) {
		try {
			await mut.updateSettings.mutateAsync(changes);
			toast.success("Settings saved");
		} catch (err) {
			toast.error(err instanceof Error ? err.message : "Could not save settings");
		}
	}

	if (isLoading || !settings) {
		return (
			<div className="space-y-4">
				<Skeleton className="h-64" />
				<Skeleton className="h-48" />
			</div>
		);
	}

	return (
		<div className="space-y-6">
			<div>
				<h1 className="text-xl font-semibold text-fg">Settings</h1>
				<p className="text-xs text-muted">
					Configure Vision AI, alerts, scraper behavior, schedules, and backups.
				</p>
			</div>

			<AISettingsCard
				settings={settings}
				items={items}
				onSave={savePartial}
				saving={mut.updateSettings.isPending}
			/>
			<NotificationProfilesCard />
			<ScraperValidationCard
				settings={settings}
				onSave={savePartial}
				saving={mut.updateSettings.isPending}
			/>
			<BackupAndFeedsCard
				onImport={mut.importData.mutateAsync}
				importing={mut.importData.isPending}
			/>
			<NotificationLogCard />
		</div>
	);
}

function ScraperValidationCard({
	settings,
	onSave,
	saving,
}: {
	settings: AppSettings;
	onSave: (changes: Partial<AppSettings>) => Promise<void>;
	saving: boolean;
}) {
	const [draft, setDraft] = useState(settings);
	const [refreshingForecast, setRefreshingForecast] = useState(false);

	useEffect(() => {
		setDraft(settings);
	}, [settings]);

	const set = <K extends keyof AppSettings>(key: K, val: AppSettings[K]) =>
		setDraft((prev) => ({ ...prev, [key]: val }));

	const numericFields: {
		key: keyof AppSettings;
		label: string;
		min?: string;
		max?: string;
		step?: string;
	}[] = [
		{ key: "refresh_interval_minutes", label: "Default check interval (min)", min: "1" },
		{ key: "forecasting_interval_hours", label: "Forecast cadence (hours)", min: "1" },
		{ key: "scraper_timeout", label: "Browser timeout (ms)", min: "1000", step: "1000" },
		{ key: "max_consecutive_failures", label: "Max consecutive failures", min: "1" },
		{
			key: "confidence_threshold_price",
			label: "Min price confidence",
			min: "0",
			max: "1",
			step: "0.05",
		},
		{
			key: "confidence_threshold_stock",
			label: "Min stock confidence",
			min: "0",
			max: "1",
			step: "0.05",
		},
		{ key: "price_min_floor", label: "Price floor", min: "0", step: "any" },
		{ key: "price_max_ceiling", label: "Price ceiling", min: "1", step: "any" },
	];

	async function handleSubmit(event: FormEvent) {
		event.preventDefault();
		await onSave({
			confidence_threshold_price: Number(draft.confidence_threshold_price),
			confidence_threshold_stock: Number(draft.confidence_threshold_stock),
			price_outlier_threshold_enabled: draft.price_outlier_threshold_enabled,
			price_outlier_threshold_percent: Number(draft.price_outlier_threshold_percent),
			price_min_floor: Number(draft.price_min_floor),
			price_max_ceiling: Number(draft.price_max_ceiling),
			max_consecutive_failures: Number(draft.max_consecutive_failures),
			skip_unchanged_pages: draft.skip_unchanged_pages,
			smart_scroll_enabled: draft.smart_scroll_enabled,
			smart_scroll_pixels: Number(draft.smart_scroll_pixels),
			text_context_enabled: draft.text_context_enabled,
			text_context_length: Number(draft.text_context_length),
			scraper_timeout: Number(draft.scraper_timeout),
			refresh_interval_minutes: Number(draft.refresh_interval_minutes),
			forecasting_interval_hours: Number(draft.forecasting_interval_hours),
		});
	}

	return (
		<Card className="p-5 space-y-5">
			<div className="flex flex-wrap items-center justify-between gap-3">
				<div className="flex items-center gap-2.5">
					<div className="size-9 rounded-xl bg-accent/12 text-accent flex items-center justify-center">
						<SlidersHorizontal className="size-4" />
					</div>
					<div>
						<h2 className="text-base font-semibold text-fg">Scraping, Validation & Schedule</h2>
						<p className="text-xs text-muted">
							Guardrails against noisy readings and background scheduler intervals.
						</p>
					</div>
				</div>
				<Button
					size="sm"
					busy={refreshingForecast}
					onClick={async () => {
						setRefreshingForecast(true);
						try {
							const res = await api.refreshForecasts();
							toast.success(
								res.started
									? "Forecast recalculation started"
									: "Forecast recalculation already in progress",
							);
						} catch (err) {
							toast.error(err instanceof Error ? err.message : "Could not trigger forecasts");
						} finally {
							setRefreshingForecast(false);
						}
					}}
				>
					<RefreshCw className="size-3.5" />
					Refresh forecasts
				</Button>
			</div>

			<form onSubmit={handleSubmit} className="space-y-4">
				<div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
					{numericFields.map((f) => (
						<Field key={f.key} label={f.label}>
							<Input
								type="number"
								min={f.min}
								max={f.max}
								step={f.step}
								value={String(draft[f.key])}
								onChange={(e) => set(f.key, Number(e.target.value) as AppSettings[typeof f.key])}
							/>
						</Field>
					))}
				</div>

				<div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-1">
					<Switch
						checked={draft.skip_unchanged_pages}
						onChange={(v) => set("skip_unchanged_pages", v)}
						label="Skip AI on unchanged pages"
						description="Reuse last result when page fingerprint did not change"
					/>
					<div className="space-y-2">
						<Switch
							checked={draft.price_outlier_threshold_enabled}
							onChange={(v) => set("price_outlier_threshold_enabled", v)}
							label="Reject extreme price jumps"
							description="Flag large sudden jumps relative to previous reading"
						/>
						{draft.price_outlier_threshold_enabled && (
							<Field label="Outlier threshold (%)">
								<Input
									type="number"
									min="1"
									value={draft.price_outlier_threshold_percent}
									onChange={(e) => set("price_outlier_threshold_percent", Number(e.target.value))}
								/>
							</Field>
						)}
					</div>
					<div className="space-y-2">
						<Switch
							checked={draft.smart_scroll_enabled}
							onChange={(v) => set("smart_scroll_enabled", v)}
							label="Smart scroll before screenshot"
							description="Scroll down slightly to trigger lazy prices"
						/>
						{draft.smart_scroll_enabled && (
							<Field label="Scroll distance (px)">
								<Input
									type="number"
									min="0"
									value={draft.smart_scroll_pixels}
									onChange={(e) => set("smart_scroll_pixels", Number(e.target.value))}
								/>
							</Field>
						)}
					</div>
					<div className="space-y-2">
						<Switch
							checked={draft.text_context_enabled}
							onChange={(v) => set("text_context_enabled", v)}
							label="Include page text context for AI"
							description="Send extracted DOM text alongside screenshot"
						/>
						{draft.text_context_enabled && (
							<Field label="Max characters">
								<Input
									type="number"
									min="0"
									value={draft.text_context_length}
									onChange={(e) => set("text_context_length", Number(e.target.value))}
								/>
							</Field>
						)}
					</div>
				</div>

				<div className="flex justify-end">
					<Button type="submit" variant="primary" busy={saving}>
						Save scraper settings
					</Button>
				</div>
			</form>
		</Card>
	);
}

function BackupAndFeedsCard({
	onImport,
	importing,
}: {
	onImport: (payload: ImportPayloadInput) => Promise<ImportResult>;
	importing: boolean;
}) {
	const [importResult, setImportResult] = useState<ImportResult | null>(null);

	async function handleFile(event: ChangeEvent<HTMLInputElement>) {
		const file = event.target.files?.[0];
		if (!file) return;
		try {
			const content = await file.text();
			const res = file.name.toLowerCase().endsWith(".csv")
				? await onImport({ csv: content })
				: await onImport({
						items: (() => {
							const parsed = JSON.parse(content) as ImportItemIn[] | { items?: ImportItemIn[] };
							return Array.isArray(parsed) ? parsed : (parsed.items ?? []);
						})(),
					});
			setImportResult(res);
			toast.success(`Imported ${res.created} items (${res.skipped} skipped)`);
		} catch (err) {
			toast.error(err instanceof Error ? err.message : "Import failed");
		} finally {
			event.target.value = "";
		}
	}

	return (
		<Card className="p-5 space-y-4">
			<div className="flex items-center gap-2.5">
				<div className="size-9 rounded-xl bg-accent/12 text-accent flex items-center justify-center">
					<DatabaseBackup className="size-4" />
				</div>
				<div>
					<h2 className="text-base font-semibold text-fg">Backup, Import & Feeds</h2>
					<p className="text-xs text-muted">
						Export full history, import JSON/CSV backups, or subscribe via RSS/Prometheus.
					</p>
				</div>
			</div>

			<div className="flex flex-wrap items-center gap-2.5">
				<a href={api.exportUrl("json")} download>
					<Button size="sm">
						<Download className="size-3.5" />
						Export JSON
					</Button>
				</a>
				<a href={api.exportUrl("csv")} download>
					<Button size="sm">
						<Download className="size-3.5" />
						Export CSV
					</Button>
				</a>
				<label className="inline-flex items-center">
					<input
						type="file"
						accept=".json,.csv,application/json,text/csv"
						onChange={handleFile}
						className="hidden"
					/>
					<span className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs font-medium text-fg hover:bg-subtle cursor-pointer">
						<Upload className="size-3.5" />
						{importing ? "Importing…" : "Import JSON / CSV"}
					</span>
				</label>
				<a href="/feed.xml" target="_blank" rel="noreferrer">
					<Button size="sm" variant="ghost">
						<Rss className="size-3.5" />
						Atom Feed
					</Button>
				</a>
				<a href="/metrics" target="_blank" rel="noreferrer">
					<Button size="sm" variant="ghost">
						<Activity className="size-3.5" />
						Prometheus Metrics
					</Button>
				</a>
			</div>

			{importResult && (
				<div className="rounded-xl border border-border bg-bg p-3 text-xs space-y-1">
					<div className="flex items-center gap-2">
						<Badge tone="success">Created: {importResult.created}</Badge>
						<Badge tone="neutral">Skipped: {importResult.skipped}</Badge>
						{importResult.errors.length > 0 && (
							<Badge tone="danger">Errors: {importResult.errors.length}</Badge>
						)}
					</div>
					{importResult.errors.map((errMsg) => (
						<div key={errMsg} className="text-rose-600 dark:text-rose-400">
							{errMsg}
						</div>
					))}
				</div>
			)}
		</Card>
	);
}
