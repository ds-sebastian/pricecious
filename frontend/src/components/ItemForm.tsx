import { type FormEvent, useEffect, useState } from "react";
import { useProducts, useProfiles } from "../api/queries";
import type { ExtractionMode, ItemInput, ItemOut } from "../api/types";
import { Button, Dialog, Field, Input, Select, Switch, Textarea } from "./ui";

interface ItemDraft {
	url: string;
	name: string;
	currency: string;
	targetPrice: string;
	interval: string;
	tags: string;
	selector: string;
	customPrompt: string;
	description: string;
	profileId: string;
	productId: string;
	extractionMode: ExtractionMode;
	currentPrice: string;
	inStock: "" | "true" | "false";
	isActive: boolean;
}

const initDraft = (
	item: ItemOut | null,
	initialUrl: string,
	initialName: string,
	defaultProfileId?: number,
): ItemDraft =>
	item
		? {
				url: item.url,
				name: item.name ?? "",
				currency: item.currency ?? "",
				targetPrice: item.target_price != null ? String(item.target_price) : "",
				interval: item.check_interval_minutes != null ? String(item.check_interval_minutes) : "",
				tags: item.tags ?? "",
				selector: item.selector ?? "",
				customPrompt: item.custom_prompt ?? "",
				description: item.description ?? "",
				profileId: item.notification_profile_id != null ? String(item.notification_profile_id) : "",
				productId: item.product_id != null ? String(item.product_id) : "",
				extractionMode: item.extraction_mode ?? "auto",
				currentPrice: item.current_price != null ? String(item.current_price) : "",
				inStock: item.in_stock === true ? "true" : item.in_stock === false ? "false" : "",
				isActive: item.is_active,
			}
		: {
				url: initialUrl,
				name: initialName,
				currency: "",
				targetPrice: "",
				interval: "",
				tags: "",
				selector: "",
				customPrompt: "",
				description: "",
				profileId: defaultProfileId ? String(defaultProfileId) : "",
				productId: "",
				extractionMode: "auto",
				currentPrice: "",
				inStock: "",
				isActive: true,
			};

export function ItemForm({
	open,
	onClose,
	onSubmit,
	item = null,
	initialUrl = "",
	initialName = "",
	busy = false,
	error = null,
}: {
	open: boolean;
	onClose: () => void;
	onSubmit: (data: ItemInput) => Promise<void> | void;
	item?: ItemOut | null;
	initialUrl?: string;
	initialName?: string;
	busy?: boolean;
	error?: string | null;
}) {
	const { data: profiles = [] } = useProfiles({ enabled: open });
	const { data: products = [] } = useProducts({ enabled: open });
	const defaultPid = profiles.find((p) => p.is_default)?.id;
	const [draft, setDraft] = useState<ItemDraft>(() =>
		initDraft(item, initialUrl, initialName, defaultPid),
	);

	useEffect(() => {
		if (open) setDraft(initDraft(item, initialUrl, initialName, defaultPid));
	}, [open, item, initialUrl, initialName, defaultPid]);

	const set = <K extends keyof ItemDraft>(key: K, val: ItemDraft[K]) =>
		setDraft((prev) => ({ ...prev, [key]: val }));

	async function handleSubmit(event: FormEvent) {
		event.preventDefault();
		await onSubmit({
			url: draft.url.trim(),
			name: draft.name.trim() || null,
			currency: draft.currency.trim().toUpperCase() || null,
			selector: draft.selector.trim() || null,
			target_price: draft.targetPrice.trim() ? Number(draft.targetPrice) : null,
			check_interval_minutes: draft.interval.trim() ? Number(draft.interval) : null,
			tags: draft.tags.trim() || null,
			description: draft.description.trim() || null,
			custom_prompt: draft.customPrompt.trim() || null,
			notification_profile_id: draft.profileId ? Number(draft.profileId) : null,
			product_id: draft.productId ? Number(draft.productId) : null,
			extraction_mode: draft.extractionMode,
			crop_box: item?.crop_box ?? null,
			current_price: draft.currentPrice.trim() ? Number(draft.currentPrice) : null,
			in_stock: draft.inStock === "true" ? true : draft.inStock === "false" ? false : null,
			is_active: draft.isActive,
		});
	}

	return (
		<Dialog
			open={open}
			onClose={onClose}
			title={item ? "Edit item" : "Track a new item"}
			description={
				item
					? "Update tracking rules, extraction strategy, or alert links."
					: "Enter a product URL; Pricecious discovers the name, currency, and price automatically."
			}
			maxWidth="max-w-2xl"
		>
			<form onSubmit={handleSubmit} className="space-y-4">
				<Field label="Product URL">
					<Input
						type="url"
						required
						placeholder="https://store.example.com/product/..."
						value={draft.url}
						onChange={(e) => set("url", e.target.value)}
					/>
				</Field>

				<div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
					<Field label="Name" className="sm:col-span-2" hint="Optional; filled from page title">
						<Input
							placeholder="e.g. Sony WH-1000XM5"
							value={draft.name}
							onChange={(e) => set("name", e.target.value)}
						/>
					</Field>
					<Field label="Currency" hint="3-letter ISO code">
						<Input
							maxLength={3}
							placeholder="USD"
							value={draft.currency}
							onChange={(e) => set("currency", e.target.value.toUpperCase())}
						/>
					</Field>
				</div>

				<div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
					<Field label="Extraction mode">
						<Select
							value={draft.extractionMode}
							onChange={(e) => set("extractionMode", e.target.value as ExtractionMode)}
						>
							<option value="auto">Auto (HTTP → Browser DOM → Vision)</option>
							<option value="http">HTTP structured data only (fastest)</option>
							<option value="browser">Browser DOM + Vision fallback</option>
							<option value="vision">Vision AI only</option>
						</Select>
					</Field>
					<Field label="Product group">
						<Select value={draft.productId} onChange={(e) => set("productId", e.target.value)}>
							<option value="">None</option>
							{products.map((p) => (
								<option key={p.id} value={p.id}>
									{p.name}
								</option>
							))}
						</Select>
					</Field>
				</div>

				<div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
					<Field label="Target price">
						<Input
							type="number"
							min="0"
							step="any"
							placeholder="199.99"
							value={draft.targetPrice}
							onChange={(e) => set("targetPrice", e.target.value)}
						/>
					</Field>
					<Field label="Check interval (min)" hint="Blank = global default">
						<Input
							type="number"
							min="5"
							step="1"
							placeholder="60"
							value={draft.interval}
							onChange={(e) => set("interval", e.target.value)}
						/>
					</Field>
					<Field label="Notification profile">
						<Select value={draft.profileId} onChange={(e) => set("profileId", e.target.value)}>
							<option value="">None</option>
							{profiles.map((p) => (
								<option key={p.id} value={p.id}>
									{p.name}
								</option>
							))}
						</Select>
					</Field>
				</div>

				<div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
					<Field label="Tags" hint="Comma-separated">
						<Input
							placeholder="headphones, electronics"
							value={draft.tags}
							onChange={(e) => set("tags", e.target.value)}
						/>
					</Field>
					<Field label="CSS selector" hint="Optional element to focus or crop">
						<Input
							placeholder=".price-box"
							value={draft.selector}
							onChange={(e) => set("selector", e.target.value)}
						/>
					</Field>
				</div>

				<Field label="Custom AI prompt" hint="Extra guidance for Vision AI extraction">
					<Textarea
						rows={2}
						placeholder="Ignore bundle accessories and read the standalone price."
						value={draft.customPrompt}
						onChange={(e) => set("customPrompt", e.target.value)}
					/>
				</Field>
				<Field label="Notes / description">
					<Textarea
						rows={2}
						placeholder="Optional notes"
						value={draft.description}
						onChange={(e) => set("description", e.target.value)}
					/>
				</Field>

				{item && (
					<div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1 border-t border-border">
						<Field label="Override current price">
							<Input
								type="number"
								min="0"
								step="any"
								value={draft.currentPrice}
								onChange={(e) => set("currentPrice", e.target.value)}
							/>
						</Field>
						<Field label="Override stock status">
							<Select
								value={draft.inStock}
								onChange={(e) => set("inStock", e.target.value as "" | "true" | "false")}
							>
								<option value="">Unknown</option>
								<option value="true">In stock</option>
								<option value="false">Out of stock</option>
							</Select>
						</Field>
						<div className="flex items-end pb-2">
							<Switch
								checked={draft.isActive}
								onChange={(v) => set("isActive", v)}
								label="Active"
							/>
						</div>
					</div>
				)}

				{error && <p className="text-xs text-rose-600 dark:text-rose-400">{error}</p>}

				<div className="flex justify-end gap-2 pt-2">
					<Button onClick={onClose}>Cancel</Button>
					<Button type="submit" variant="primary" busy={busy}>
						{item ? "Save changes" : "Add item"}
					</Button>
				</div>
			</form>
		</Dialog>
	);
}
