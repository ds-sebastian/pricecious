import { clsx } from "clsx";
import {
	Download,
	FolderKanban,
	LayoutGrid,
	List,
	Pencil,
	Plus,
	RefreshCw,
	Search,
	Trash2,
} from "lucide-react";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { api } from "../api/client";
import { useCheckStages } from "../api/events";
import {
	useItemMutations,
	useItems,
	useProductMutations,
	useProducts,
	useProfiles,
	useTags,
} from "../api/queries";
import {
	type ItemBulk,
	type ItemInput,
	type ItemOut,
	itemToInput,
	type ProductIn,
	type ProductOut,
} from "../api/types";
import { ItemCard } from "../components/ItemCard";
import { ItemForm } from "../components/ItemForm";
import { Sparkline } from "../components/Sparkline";
import {
	Badge,
	Button,
	Card,
	Checkbox,
	Dialog,
	EmptyState,
	Field,
	IconButton,
	Input,
	Select,
	Skeleton,
} from "../components/ui";
import {
	dealLabel,
	extractionMethodTier,
	extractSharedUrl,
	formatMoney,
	formatRelative,
	hostOf,
	splitTags,
	stageLabel,
} from "../format";

type StockFilter = "all" | "in_stock" | "out_of_stock" | "deals" | "errors" | "paused";
type SortBy = "name" | "price_asc" | "price_desc" | "checked_desc" | "deals";

export function Items() {
	const [searchParams] = useSearchParams();
	const navigate = useNavigate();

	const { data: items = [], isLoading } = useItems();
	const { data: products = [] } = useProducts();
	const { data: tags = [] } = useTags();
	const { data: profiles = [] } = useProfiles();
	const stages = useCheckStages();
	const itemMut = useItemMutations();
	const prodMut = useProductMutations();

	const [search, setSearch] = useState("");
	const [selectedTag, setSelectedTag] = useState<string | null>(null);
	const [selectedProductId, setSelectedProductId] = useState<number | null>(null);
	const [statusFilter, setStatusFilter] = useState<StockFilter>("all");
	const [sortBy, setSortBy] = useState<SortBy>("name");
	const [viewMode, setViewMode] = useState<"grid" | "table">("grid");
	const [showGroups, setShowGroups] = useState(false);

	const [addOpen, setAddOpen] = useState(false);
	const [shareSeed, setShareSeed] = useState<{ url: string; title?: string } | null>(null);
	const [formError, setFormError] = useState<string | null>(null);
	const [groupModal, setGroupModal] = useState<{ open: boolean; group: ProductOut | null }>({
		open: false,
		group: null,
	});
	const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
	const [bulkTagInput, setBulkTagInput] = useState("");

	useEffect(() => {
		const shared = extractSharedUrl(searchParams);
		if (shared) {
			setShareSeed(shared);
			setAddOpen(true);
			navigate("/", { replace: true });
		}
	}, [searchParams, navigate]);

	const filtered = useMemo(() => {
		const q = search.trim().toLowerCase();
		const list = items.filter((item) => {
			if (selectedTag && !splitTags(item.tags).includes(selectedTag)) return false;
			if (selectedProductId != null && item.product_id !== selectedProductId) return false;
			if (statusFilter === "in_stock" && item.in_stock !== true) return false;
			if (statusFilter === "out_of_stock" && item.in_stock !== false) return false;
			if (statusFilter === "deals" && !item.deal) return false;
			if (statusFilter === "errors" && !item.last_error) return false;
			if (statusFilter === "paused" && item.is_active) return false;
			if (
				q &&
				!`${item.name ?? ""} ${item.url} ${item.tags ?? ""} ${item.description ?? ""}`
					.toLowerCase()
					.includes(q)
			)
				return false;
			return true;
		});

		const label = (i: ItemOut) => i.name ?? hostOf(i.url);
		return [...list].sort((a, b) => {
			if (sortBy === "price_asc")
				return (
					(a.current_price ?? Number.POSITIVE_INFINITY) -
					(b.current_price ?? Number.POSITIVE_INFINITY)
				);
			if (sortBy === "price_desc") return (b.current_price ?? -1) - (a.current_price ?? -1);
			if (sortBy === "checked_desc")
				return (
					(b.last_checked ? new Date(b.last_checked).getTime() : 0) -
					(a.last_checked ? new Date(a.last_checked).getTime() : 0)
				);
			if (sortBy === "deals") {
				const score = (d: ItemOut["deal"]) =>
					d === "lowest_seen" ? 2 : d === "lowest_90d" ? 1 : 0;
				return score(b.deal) - score(a.deal) || label(a).localeCompare(label(b));
			}
			return label(a).localeCompare(label(b));
		});
	}, [items, search, selectedTag, selectedProductId, statusFilter, sortBy]);

	const visibleIds = useMemo(() => filtered.map((i) => i.id), [filtered]);
	const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedIds.has(id));
	const someSelected = visibleIds.some((id) => selectedIds.has(id)) && !allSelected;

	const toggleSelect = (id: number) =>
		setSelectedIds((prev) => {
			const next = new Set(prev);
			next.has(id) ? next.delete(id) : next.add(id);
			return next;
		});

	const toggleAll = (checked: boolean) =>
		setSelectedIds((prev) => {
			const next = new Set(prev);
			for (const id of visibleIds) checked ? next.add(id) : next.delete(id);
			return next;
		});

	async function handleAddItem(payload: ItemInput) {
		setFormError(null);
		try {
			await itemMut.createItem.mutateAsync(payload);
			setAddOpen(false);
			setShareSeed(null);
			toast.success("Item added");
		} catch (err) {
			setFormError(err instanceof Error ? err.message : "Could not add item");
		}
	}

	async function runBulk(action: ItemBulk["action"], extra: Partial<ItemBulk> = {}) {
		const ids = Array.from(selectedIds);
		if (!ids.length) return;
		try {
			const res = await itemMut.bulkItems.mutateAsync({ action, ids, ...extra });
			if (action === "delete") setSelectedIds(new Set());
			if (action === "tag" || action === "untag") setBulkTagInput("");
			toast.success(`Updated ${res.count} items`);
		} catch (err) {
			toast.error(err instanceof Error ? err.message : "Bulk update failed");
		}
	}

	return (
		<div className="space-y-5">
			<div className="flex flex-wrap items-center justify-between gap-3">
				<div>
					<h1 className="text-xl font-semibold text-fg">Tracked Items</h1>
					<p className="text-xs text-muted">
						{items.length} {items.length === 1 ? "item" : "items"} monitored
					</p>
				</div>
				<div className="flex flex-wrap items-center gap-2">
					<Button size="sm" onClick={() => setShowGroups((p) => !p)}>
						<FolderKanban className="size-3.5" />
						Groups ({products.length})
					</Button>
					<a href={api.exportUrl("json")} download>
						<Button size="sm">
							<Download className="size-3.5" />
							Export
						</Button>
					</a>
					<Button
						size="sm"
						busy={itemMut.checkAll.isPending}
						disabled={!items.length}
						onClick={async () => {
							try {
								const res = await itemMut.checkAll.mutateAsync();
								toast.success(
									`Queued ${res.queued} items (${res.recently_checked} recently checked skipped)`,
								);
							} catch (err) {
								toast.error(err instanceof Error ? err.message : "Check all failed");
							}
						}}
					>
						<RefreshCw className="size-3.5" />
						Check all
					</Button>
					<Button
						size="sm"
						variant="primary"
						onClick={() => {
							setShareSeed(null);
							setFormError(null);
							setAddOpen(true);
						}}
					>
						<Plus className="size-3.5" />
						Add item
					</Button>
				</div>
			</div>

			{showGroups && (
				<Card className="p-4 space-y-3">
					<div className="flex items-center justify-between gap-2">
						<div>
							<h2 className="text-sm font-semibold text-fg">Product Groups</h2>
							<p className="text-xs text-muted">
								Group listings across different stores for the same product.
							</p>
						</div>
						<Button size="sm" onClick={() => setGroupModal({ open: true, group: null })}>
							<Plus className="size-3.5" />
							New group
						</Button>
					</div>
					{products.length === 0 ? (
						<p className="text-xs text-muted py-2">
							No product groups yet. Create one to track multi-store best prices.
						</p>
					) : (
						<div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
							{products.map((g) => {
								const active = selectedProductId === g.id;
								return (
									<div
										key={g.id}
										className={clsx(
											"rounded-xl border p-3 bg-bg flex items-start justify-between gap-2",
											active ? "border-accent ring-1 ring-accent/40" : "border-border",
										)}
									>
										<button
											type="button"
											onClick={() => setSelectedProductId(active ? null : g.id)}
											className="text-left min-w-0 flex-1 cursor-pointer"
										>
											<div className="font-medium text-sm text-fg truncate">{g.name}</div>
											<div className="text-xs text-muted mt-0.5">
												{g.item_ids.length} stores · Best:{" "}
												<strong className="text-fg">
													{formatMoney(g.best_price, g.best_currency || g.currency || "USD")}
												</strong>
												{g.best_store ? ` (${g.best_store})` : ""}
											</div>
										</button>
										<div className="flex items-center gap-0.5 shrink-0">
											<IconButton
												aria-label={`Edit group ${g.name}`}
												onClick={() => setGroupModal({ open: true, group: g })}
											>
												<Pencil className="size-3.5" />
											</IconButton>
											<IconButton
												aria-label={`Delete group ${g.name}`}
												onClick={async () => {
													await prodMut.deleteProduct.mutateAsync(g.id);
													if (selectedProductId === g.id) setSelectedProductId(null);
													toast.success(`Deleted "${g.name}"`);
												}}
											>
												<Trash2 className="size-3.5" />
											</IconButton>
										</div>
									</div>
								);
							})}
						</div>
					)}
				</Card>
			)}

			<div className="flex flex-wrap items-center gap-3">
				<div className="relative flex-1 min-w-[200px]">
					<Search className="size-4 text-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
					<Input
						type="search"
						placeholder="Search items, stores, or tags…"
						aria-label="Search items"
						className="pl-9"
						value={search}
						onChange={(e) => setSearch(e.target.value)}
					/>
				</div>
				<Select
					aria-label="Filter by status"
					className="w-36"
					value={statusFilter}
					onChange={(e) => setStatusFilter(e.target.value as StockFilter)}
				>
					<option value="all">All status</option>
					<option value="in_stock">In stock</option>
					<option value="out_of_stock">Out of stock</option>
					<option value="deals">Deals only</option>
					<option value="errors">Errors</option>
					<option value="paused">Paused</option>
				</Select>
				<Select
					aria-label="Sort items"
					className="w-44"
					value={sortBy}
					onChange={(e) => setSortBy(e.target.value as SortBy)}
				>
					<option value="name">Sort: Name</option>
					<option value="price_asc">Price: Low to high</option>
					<option value="price_desc">Price: High to low</option>
					<option value="checked_desc">Recently checked</option>
					<option value="deals">Deals first</option>
				</Select>
				<div className="inline-flex rounded-lg border border-border bg-surface p-0.5">
					<IconButton
						aria-label="Grid view"
						title="Grid view"
						onClick={() => setViewMode("grid")}
						className={clsx(viewMode === "grid" && "bg-subtle text-fg")}
					>
						<LayoutGrid className="size-4" />
					</IconButton>
					<IconButton
						aria-label="Table view"
						title="Table view"
						onClick={() => setViewMode("table")}
						className={clsx(viewMode === "table" && "bg-subtle text-fg")}
					>
						<List className="size-4" />
					</IconButton>
				</div>
			</div>

			{tags.length > 0 && (
				<div className="flex flex-wrap items-center gap-1.5">
					<button
						type="button"
						onClick={() => setSelectedTag(null)}
						className={clsx(
							"rounded-full px-3 py-1 text-xs font-medium border transition-colors cursor-pointer",
							selectedTag === null
								? "bg-accent text-white border-accent"
								: "bg-surface text-muted border-border hover:text-fg",
						)}
					>
						All ({items.length})
					</button>
					{tags.map((t) => (
						<button
							key={t.name}
							type="button"
							onClick={() => setSelectedTag(selectedTag === t.name ? null : t.name)}
							className={clsx(
								"rounded-full px-3 py-1 text-xs font-medium border transition-colors cursor-pointer",
								selectedTag === t.name
									? "bg-accent text-white border-accent"
									: "bg-surface text-muted border-border hover:text-fg",
							)}
						>
							{t.name} ({t.count})
						</button>
					))}
				</div>
			)}

			{selectedIds.size > 0 && (
				<Card className="p-3 flex flex-wrap items-center justify-between gap-3 bg-surface">
					<div className="flex items-center gap-2 text-xs font-medium text-fg">
						<span>{selectedIds.size} selected</span>
						<Button size="sm" variant="ghost" onClick={() => setSelectedIds(new Set())}>
							Clear
						</Button>
					</div>
					<div className="flex flex-wrap items-center gap-2">
						<Button size="sm" onClick={() => runBulk("pause")}>
							Pause
						</Button>
						<Button size="sm" onClick={() => runBulk("resume")}>
							Resume
						</Button>
						<div className="flex items-center gap-1">
							<Input
								placeholder="Tag…"
								aria-label="Bulk tag name"
								className="w-28 py-1 text-xs"
								value={bulkTagInput}
								onChange={(e) => setBulkTagInput(e.target.value)}
							/>
							<Button
								size="sm"
								disabled={!bulkTagInput.trim()}
								onClick={() => runBulk("tag", { tag: bulkTagInput.trim() })}
							>
								+Tag
							</Button>
							<Button
								size="sm"
								disabled={!bulkTagInput.trim()}
								onClick={() => runBulk("untag", { tag: bulkTagInput.trim() })}
							>
								-Tag
							</Button>
						</div>
						{profiles.length > 0 && (
							<Select
								aria-label="Bulk assign notification profile"
								className="w-36 py-1 text-xs"
								value=""
								onChange={(e) => {
									const v = e.target.value;
									if (v)
										void runBulk("set_profile", {
											notification_profile_id: v === "none" ? null : Number(v),
										});
								}}
							>
								<option value="">Assign profile…</option>
								<option value="none">Clear profile</option>
								{profiles.map((p) => (
									<option key={p.id} value={p.id}>
										{p.name}
									</option>
								))}
							</Select>
						)}
						<Button size="sm" variant="danger" onClick={() => runBulk("delete")}>
							Delete
						</Button>
					</div>
				</Card>
			)}

			{isLoading ? (
				<div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
					<Skeleton className="h-44" />
					<Skeleton className="h-44" />
					<Skeleton className="h-44" />
				</div>
			) : filtered.length === 0 ? (
				<EmptyState
					title={items.length === 0 ? "No items tracked yet" : "No matching items"}
					description={
						items.length === 0
							? "Add any product URL to begin tracking prices automatically."
							: "Try clearing one of your search, tag, or status filters."
					}
					action={
						items.length === 0 ? (
							<Button
								variant="primary"
								onClick={() => {
									setFormError(null);
									setAddOpen(true);
								}}
							>
								<Plus className="size-4" />
								Add your first item
							</Button>
						) : undefined
					}
				/>
			) : viewMode === "grid" ? (
				<div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
					{filtered.map((item) => (
						<ItemCard
							key={item.id}
							item={item}
							stage={stages[item.id]}
							selectable
							selected={selectedIds.has(item.id)}
							onToggleSelect={toggleSelect}
							onCheck={(id) =>
								void itemMut.checkItem.mutateAsync(id).catch((e: Error) => toast.error(e.message))
							}
							onToggleActive={(it) =>
								void itemMut.updateItem
									.mutateAsync({ id: it.id, data: itemToInput(it, { is_active: !it.is_active }) })
									.then(() => toast.success(it.is_active ? "Item paused" : "Item resumed"))
									.catch((e: Error) => toast.error(e.message))
							}
						/>
					))}
				</div>
			) : (
				<Card className="overflow-x-auto">
					<table className="w-full text-sm text-left">
						<thead>
							<tr className="border-b border-border text-xs text-muted">
								<th className="py-3 pl-4 pr-2 w-8">
									<Checkbox
										checked={allSelected}
										indeterminate={someSelected}
										onChange={toggleAll}
										ariaLabel="Select all visible items"
									/>
								</th>
								<th className="py-3 pr-4 font-medium">Item</th>
								<th className="py-3 pr-4 font-medium">Price</th>
								<th className="py-3 pr-4 font-medium">Trend</th>
								<th className="py-3 pr-4 font-medium">Status</th>
								<th className="py-3 pr-4 font-medium">Source</th>
								<th className="py-3 pr-4 font-medium">Checked</th>
								<th className="py-3 pr-4 text-right font-medium">Actions</th>
							</tr>
						</thead>
						<tbody className="divide-y divide-border">
							{filtered.map((item) => {
								const deal = dealLabel(item.deal);
								const stage = stages[item.id];
								const isBusy = item.is_refreshing || Boolean(stage);
								const tier = extractionMethodTier(item.last_extraction_method);
								return (
									<tr key={item.id} className="hover:bg-subtle/40">
										<td className="py-3 pl-4 pr-2">
											<Checkbox
												checked={selectedIds.has(item.id)}
												onChange={() => toggleSelect(item.id)}
												ariaLabel={`Select ${item.name || hostOf(item.url)}`}
											/>
										</td>
										<td className="py-3 pr-4 max-w-[260px]">
											<Link
												to={`/items/${item.id}`}
												className="font-medium text-fg hover:text-accent block truncate"
											>
												{item.name || hostOf(item.url)}
											</Link>
											<span className="text-xs text-muted truncate block">{hostOf(item.url)}</span>
										</td>
										<td className="py-3 pr-4 tabular-nums">
											<div className="font-semibold text-fg">
												{formatMoney(item.current_price, item.currency)}
											</div>
											{deal && <Badge tone="success">{deal}</Badge>}
										</td>
										<td className="py-3 pr-4">
											<Sparkline points={item.sparkline} width={72} height={24} />
										</td>
										<td className="py-3 pr-4">
											{isBusy ? (
												<Badge tone="accent">{stageLabel(stage)}</Badge>
											) : item.in_stock === true ? (
												<Badge tone="success">In stock</Badge>
											) : item.in_stock === false ? (
												<Badge tone="danger">Out of stock</Badge>
											) : (
												<Badge tone="neutral">Unknown</Badge>
											)}
										</td>
										<td className="py-3 pr-4 text-xs">
											{tier ? <Badge tone="neutral">{tier}</Badge> : "—"}
										</td>
										<td className="py-3 pr-4 text-xs text-muted whitespace-nowrap">
											{formatRelative(item.last_checked)}
										</td>
										<td className="py-3 pr-4 text-right whitespace-nowrap">
											<IconButton
												aria-label={`Check ${item.name || hostOf(item.url)}`}
												busy={isBusy}
												onClick={() => void itemMut.checkItem.mutateAsync(item.id)}
											>
												<RefreshCw className="size-3.5" />
											</IconButton>
										</td>
									</tr>
								);
							})}
						</tbody>
					</table>
				</Card>
			)}

			<ItemForm
				open={addOpen}
				onClose={() => {
					setAddOpen(false);
					setShareSeed(null);
				}}
				onSubmit={handleAddItem}
				initialUrl={shareSeed?.url}
				initialName={shareSeed?.title}
				busy={itemMut.createItem.isPending}
				error={formError}
			/>
			<ProductGroupDialog
				key={groupModal.group ? `group-${groupModal.group.id}` : `group-new-${groupModal.open}`}
				open={groupModal.open}
				onClose={() => setGroupModal({ open: false, group: null })}
				group={groupModal.group}
				busy={prodMut.createProduct.isPending || prodMut.updateProduct.isPending}
				onSave={async (data) => {
					try {
						if (groupModal.group) {
							await prodMut.updateProduct.mutateAsync({ id: groupModal.group.id, data });
							toast.success(`Updated group "${data.name}"`);
						} else {
							await prodMut.createProduct.mutateAsync(data);
							toast.success(`Created group "${data.name}"`);
						}
						setGroupModal({ open: false, group: null });
					} catch (err) {
						toast.error(err instanceof Error ? err.message : "Group save failed");
					}
				}}
			/>
		</div>
	);
}

function ProductGroupDialog({
	open,
	onClose,
	group,
	busy,
	onSave,
}: {
	open: boolean;
	onClose: () => void;
	group: ProductOut | null;
	busy: boolean;
	onSave: (data: ProductIn) => Promise<void>;
}) {
	const [name, setName] = useState(group?.name ?? "");
	const [currency, setCurrency] = useState(group?.currency ?? "USD");
	const [targetPrice, setTargetPrice] = useState(
		group?.target_price != null ? String(group.target_price) : "",
	);
	const [description, setDescription] = useState(group?.description ?? "");

	async function handleSubmit(event: FormEvent) {
		event.preventDefault();
		await onSave({
			name: name.trim(),
			currency: currency.trim().toUpperCase() || null,
			target_price: targetPrice.trim() ? Number(targetPrice) : null,
			description: description.trim() || null,
		});
	}

	return (
		<Dialog
			open={open}
			onClose={onClose}
			title={group ? "Edit product group" : "New product group"}
		>
			<form onSubmit={handleSubmit} className="space-y-4">
				<Field label="Product name">
					<Input
						required
						placeholder="e.g. Nintendo Switch 2"
						value={name}
						onChange={(e) => setName(e.target.value)}
					/>
				</Field>
				<div className="grid grid-cols-2 gap-3">
					<Field label="Display currency">
						<Input
							maxLength={3}
							placeholder="USD"
							value={currency}
							onChange={(e) => setCurrency(e.target.value.toUpperCase())}
						/>
					</Field>
					<Field label="Target price">
						<Input
							type="number"
							min="0"
							step="any"
							value={targetPrice}
							onChange={(e) => setTargetPrice(e.target.value)}
						/>
					</Field>
				</div>
				<Field label="Description">
					<Input
						placeholder="Optional notes"
						value={description}
						onChange={(e) => setDescription(e.target.value)}
					/>
				</Field>
				<div className="flex justify-end gap-2">
					<Button onClick={onClose}>Cancel</Button>
					<Button type="submit" variant="primary" busy={busy}>
						Save group
					</Button>
				</div>
			</form>
		</Dialog>
	);
}
