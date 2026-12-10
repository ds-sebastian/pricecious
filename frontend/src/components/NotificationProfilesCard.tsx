import { Bell, Pencil, Plus, Send, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import { api } from "../api/client";
import { useProfileMutations, useProfiles } from "../api/queries";
import type { ProfileInput, ProfileOut } from "../api/types";
import { Badge, Button, Card, Dialog, Field, IconButton, Input, Switch } from "./ui";

interface ProfileDraft {
	name: string;
	appriseUrl: string;
	dropPercent: string;
	interval: string;
	cooldown: string;
	belowMedian: string;
	onDrop: boolean;
	onTarget: boolean;
	onStock: boolean;
	onLow: boolean;
	onError: boolean;
	attachShot: boolean;
	isDefault: boolean;
}

const initProfile = (p: ProfileOut | null): ProfileDraft => ({
	name: p?.name ?? "",
	appriseUrl: p?.apprise_url ?? "",
	dropPercent: String(p?.price_drop_threshold_percent ?? 10),
	interval: String(p?.check_interval_minutes ?? 60),
	cooldown: String(p?.cooldown_minutes ?? 0),
	belowMedian: p?.notify_below_median_percent != null ? String(p.notify_below_median_percent) : "",
	onDrop: p?.notify_on_price_drop ?? true,
	onTarget: p?.notify_on_target_price ?? true,
	onStock: p?.notify_on_stock_change ?? true,
	onLow: p?.notify_on_new_low ?? true,
	onError: p?.notify_on_error ?? false,
	attachShot: p?.attach_screenshot ?? false,
	isDefault: p?.is_default ?? false,
});

export function NotificationProfilesCard() {
	const { data: profiles = [], isLoading } = useProfiles();
	const mut = useProfileMutations();
	const [editing, setEditing] = useState<ProfileOut | null>(null);
	const [modalOpen, setModalOpen] = useState(false);
	const [testingId, setTestingId] = useState<number | null>(null);
	const [error, setError] = useState<string | null>(null);

	async function handleTestSaved(id: number) {
		setTestingId(id);
		try {
			await api.testSavedProfile(id);
			toast.success("Test notification sent");
		} catch (err) {
			toast.error(err instanceof Error ? err.message : "Notification failed");
		} finally {
			setTestingId(null);
		}
	}

	async function handleSave(payload: ProfileInput) {
		setError(null);
		try {
			if (editing) {
				await mut.updateProfile.mutateAsync({ id: editing.id, data: payload });
				toast.success(`Updated "${payload.name}"`);
			} else {
				await mut.createProfile.mutateAsync(payload);
				toast.success(`Created "${payload.name}"`);
			}
			setModalOpen(false);
		} catch (err) {
			setError(err instanceof Error ? err.message : "Save failed");
		}
	}

	return (
		<Card className="p-5 space-y-4">
			<div className="flex flex-wrap items-center justify-between gap-3">
				<div className="flex items-center gap-2.5">
					<div className="size-9 rounded-xl bg-accent/12 text-accent flex items-center justify-center">
						<Bell className="size-4" />
					</div>
					<div>
						<h2 className="text-base font-semibold text-fg">Notification Profiles</h2>
						<p className="text-xs text-muted">
							Apprise endpoints, drop thresholds, cooldowns, and deal alerts.
						</p>
					</div>
				</div>
				<Button
					size="sm"
					variant="primary"
					onClick={() => {
						setEditing(null);
						setError(null);
						setModalOpen(true);
					}}
				>
					<Plus className="size-3.5" />
					Add profile
				</Button>
			</div>

			{isLoading ? (
				<div className="text-sm text-muted py-4">Loading profiles…</div>
			) : profiles.length === 0 ? (
				<div className="rounded-xl border border-dashed border-border p-6 text-center text-sm text-muted">
					No notification profiles configured yet.
				</div>
			) : (
				<div className="space-y-2.5">
					{profiles.map((p) => (
						<div
							key={p.id}
							className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-bg p-3.5"
						>
							<div className="space-y-1 min-w-0">
								<div className="flex flex-wrap items-center gap-2">
									<span className="font-medium text-sm text-fg">{p.name}</span>
									{p.is_default && <Badge tone="accent">Default</Badge>}
									{p.cooldown_minutes > 0 && (
										<Badge tone="neutral">{p.cooldown_minutes}m cooldown</Badge>
									)}
									{p.attach_screenshot && <Badge tone="neutral">Screenshot</Badge>}
								</div>
								<div className="text-xs text-muted truncate font-mono">{p.apprise_url}</div>
							</div>
							<div className="flex items-center gap-1">
								<Button size="sm" busy={testingId === p.id} onClick={() => handleTestSaved(p.id)}>
									<Send className="size-3.5" />
									Test
								</Button>
								<IconButton
									aria-label={`Edit profile ${p.name}`}
									onClick={() => {
										setEditing(p);
										setError(null);
										setModalOpen(true);
									}}
								>
									<Pencil className="size-3.5" />
								</IconButton>
								<IconButton
									aria-label={`Delete profile ${p.name}`}
									onClick={async () => {
										try {
											await mut.deleteProfile.mutateAsync(p.id);
											toast.success(`Deleted "${p.name}"`);
										} catch (err) {
											toast.error(err instanceof Error ? err.message : "Delete failed");
										}
									}}
								>
									<Trash2 className="size-3.5" />
								</IconButton>
							</div>
						</div>
					))}
				</div>
			)}

			<ProfileDialog
				key={editing ? `edit-${editing.id}` : `new-${modalOpen}`}
				open={modalOpen}
				onClose={() => setModalOpen(false)}
				profile={editing}
				onSave={handleSave}
				busy={mut.createProfile.isPending || mut.updateProfile.isPending}
				error={error}
			/>
		</Card>
	);
}

function ProfileDialog({
	open,
	onClose,
	profile,
	onSave,
	busy,
	error,
}: {
	open: boolean;
	onClose: () => void;
	profile: ProfileOut | null;
	onSave: (data: ProfileInput) => Promise<void>;
	busy: boolean;
	error: string | null;
}) {
	const [d, setD] = useState<ProfileDraft>(() => initProfile(profile));
	const [testingUrl, setTestingUrl] = useState(false);
	const set = <K extends keyof ProfileDraft>(key: K, val: ProfileDraft[K]) =>
		setD((prev) => ({ ...prev, [key]: val }));

	async function handleSubmit(event: FormEvent) {
		event.preventDefault();
		await onSave({
			name: d.name.trim(),
			apprise_url: d.appriseUrl.trim(),
			price_drop_threshold_percent: Number(d.dropPercent) || 10,
			check_interval_minutes: Number(d.interval) || 60,
			cooldown_minutes: Number(d.cooldown) || 0,
			notify_below_median_percent: d.belowMedian.trim() ? Number(d.belowMedian) : null,
			notify_on_price_drop: d.onDrop,
			notify_on_target_price: d.onTarget,
			notify_on_stock_change: d.onStock,
			notify_on_new_low: d.onLow,
			notify_on_error: d.onError,
			attach_screenshot: d.attachShot,
			is_default: d.isDefault,
		});
	}

	const toggles: [keyof ProfileDraft, string][] = [
		["onDrop", "Notify on price drop"],
		["onTarget", "Notify at target price"],
		["onStock", "Notify on restock / OOS"],
		["onLow", "Notify on new low"],
		["onError", "Notify on check errors"],
		["attachShot", "Attach screenshot"],
		["isDefault", "Default for new items"],
	];

	return (
		<Dialog
			open={open}
			onClose={onClose}
			title={profile ? "Edit notification profile" : "New notification profile"}
			maxWidth="max-w-xl"
		>
			<form onSubmit={handleSubmit} className="space-y-4">
				<div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
					<Field label="Profile name">
						<Input
							required
							placeholder="Discord Deals"
							value={d.name}
							onChange={(e) => set("name", e.target.value)}
						/>
					</Field>
					<Field label="Default check interval (min)">
						<Input
							type="number"
							min="5"
							value={d.interval}
							onChange={(e) => set("interval", e.target.value)}
						/>
					</Field>
				</div>

				<Field
					label="Apprise URL"
					hint="e.g. discord://webhook_id/token, ntfy://topic, tgram://bot_token/chat_id"
				>
					<div className="flex gap-2">
						<Input
							required
							placeholder="ntfy://ntfy.sh/my-topic"
							value={d.appriseUrl}
							onChange={(e) => set("appriseUrl", e.target.value)}
						/>
						{!profile && (
							<Button
								busy={testingUrl}
								disabled={!d.appriseUrl.trim()}
								onClick={async () => {
									setTestingUrl(true);
									try {
										await api.testProfile(d.appriseUrl.trim());
										toast.success("Test notification sent");
									} catch (err) {
										toast.error(err instanceof Error ? err.message : "Test failed");
									} finally {
										setTestingUrl(false);
									}
								}}
							>
								Test
							</Button>
						)}
					</div>
				</Field>

				<div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
					<Field label="Min drop %">
						<Input
							type="number"
							min="0.1"
							max="100"
							step="any"
							value={d.dropPercent}
							onChange={(e) => set("dropPercent", e.target.value)}
						/>
					</Field>
					<Field label="Cooldown (min)">
						<Input
							type="number"
							min="0"
							step="1"
							value={d.cooldown}
							onChange={(e) => set("cooldown", e.target.value)}
						/>
					</Field>
					<Field label="Below median %" hint="Optional">
						<Input
							type="number"
							min="1"
							max="99"
							step="any"
							placeholder="15"
							value={d.belowMedian}
							onChange={(e) => set("belowMedian", e.target.value)}
						/>
					</Field>
				</div>

				<div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
					{toggles.map(([key, label]) => (
						<Switch
							key={key}
							checked={Boolean(d[key])}
							onChange={(v) => set(key, v)}
							label={label}
						/>
					))}
				</div>

				{error && <p className="text-xs text-rose-600 dark:text-rose-400">{error}</p>}
				<div className="flex justify-end gap-2 pt-2">
					<Button onClick={onClose}>Cancel</Button>
					<Button type="submit" variant="primary" busy={busy}>
						Save profile
					</Button>
				</div>
			</form>
		</Dialog>
	);
}
