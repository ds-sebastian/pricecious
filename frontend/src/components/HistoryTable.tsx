import { Image, Pencil, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { useHistory, useHistoryMutations } from "../api/queries";
import type { HistoryFilters, HistoryOut, HistoryUpdate } from "../api/types";
import { extractionMethodLabel, formatDate, formatMoney } from "../format";
import { ReadingForm } from "./ReadingForm";
import { Badge, Button, Card, Checkbox, IconButton, Input, Select } from "./ui";

const PAGE_SIZE = 25;

export function HistoryTable({
	itemId,
	currency,
	confidenceThreshold = 0.5,
	onPreviewScreenshot,
}: {
	itemId: number;
	currency: string;
	confidenceThreshold?: number;
	onPreviewScreenshot?: (url: string, subtitle?: string) => void;
}) {
	const [page, setPage] = useState(1);
	const [minPrice, setMinPrice] = useState("");
	const [maxPrice, setMaxPrice] = useState("");
	const [stockFilter, setStockFilter] = useState<"" | "in" | "out" | "unknown">("");
	const [lowConfOnly, setLowConfOnly] = useState(false);

	const filters = useMemo<HistoryFilters>(() => {
		const out: HistoryFilters = {};
		if (minPrice.trim()) out.min_price = Number(minPrice);
		if (maxPrice.trim()) out.max_price = Number(maxPrice);
		if (stockFilter) out.stock = stockFilter;
		if (lowConfOnly) out.confidence_below = confidenceThreshold;
		return out;
	}, [minPrice, maxPrice, stockFilter, lowConfOnly, confidenceThreshold]);

	const query = useHistory(itemId, { ...filters, page, size: PAGE_SIZE });
	const total = query.data?.total ?? 0;
	const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
	const clampedPage = Math.min(page, totalPages);
	const clampedQuery = useHistory(
		itemId,
		{ ...filters, page: clampedPage, size: PAGE_SIZE },
		{ enabled: clampedPage !== page },
	);
	const rows = (clampedPage !== page ? clampedQuery.data?.items : query.data?.items) ?? [];
	const mutations = useHistoryMutations(itemId);

	const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
	const [editing, setEditing] = useState<HistoryOut | null>(null);
	const [bulkEditing, setBulkEditing] = useState(false);
	const [formError, setFormError] = useState<string | null>(null);

	const visibleIds = useMemo(() => rows.map((r) => r.id), [rows]);
	const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedIds.has(id));
	const someSelected = visibleIds.some((id) => selectedIds.has(id)) && !allSelected;

	const toggleRow = (id: number) =>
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

	async function handleSingleSave(data: HistoryUpdate) {
		if (!editing) return;
		setFormError(null);
		try {
			await mutations.updateHistory.mutateAsync({ recordId: editing.id, data });
			setEditing(null);
			toast.success("Reading updated");
		} catch (err) {
			setFormError(err instanceof Error ? err.message : "Update failed");
		}
	}

	async function handleBulkSave(data: HistoryUpdate) {
		const ids = Array.from(selectedIds);
		if (!ids.length) return;
		setFormError(null);
		try {
			await mutations.bulkHistory.mutateAsync({ action: "update", ids, exclude_ids: [], ...data });
			setBulkEditing(false);
			setSelectedIds(new Set());
			toast.success(`Updated ${ids.length} readings`);
		} catch (err) {
			setFormError(err instanceof Error ? err.message : "Bulk update failed");
		}
	}

	async function handleBulkDelete() {
		const ids = Array.from(selectedIds);
		if (!ids.length) return;
		try {
			await mutations.bulkHistory.mutateAsync({ action: "delete", ids, exclude_ids: [] });
			setSelectedIds(new Set());
			toast.success(`Deleted ${ids.length} readings`);
		} catch (err) {
			toast.error(err instanceof Error ? err.message : "Bulk delete failed");
		}
	}

	async function handleSingleDelete(recordId: number) {
		try {
			await mutations.deleteHistory.mutateAsync(recordId);
			setSelectedIds((prev) => {
				const next = new Set(prev);
				next.delete(recordId);
				return next;
			});
			toast.success("Reading deleted");
		} catch (err) {
			toast.error(err instanceof Error ? err.message : "Delete failed");
		}
	}

	return (
		<Card className="p-5 space-y-4">
			<div className="flex flex-wrap items-center justify-between gap-3">
				<div>
					<h2 className="text-base font-semibold text-fg">Readings log</h2>
					<p className="text-xs text-muted">
						{total} {total === 1 ? "reading" : "readings"} recorded
					</p>
				</div>

				<div className="flex flex-wrap items-center gap-2">
					<Input
						type="number"
						min="0"
						step="any"
						placeholder="Min price"
						aria-label="Filter minimum price"
						className="w-28 py-1.5 text-xs"
						value={minPrice}
						onChange={(e) => {
							setMinPrice(e.target.value);
							setPage(1);
						}}
					/>
					<Input
						type="number"
						min="0"
						step="any"
						placeholder="Max price"
						aria-label="Filter maximum price"
						className="w-28 py-1.5 text-xs"
						value={maxPrice}
						onChange={(e) => {
							setMaxPrice(e.target.value);
							setPage(1);
						}}
					/>
					<Select
						aria-label="Filter stock status"
						className="w-32 py-1.5 text-xs"
						value={stockFilter}
						onChange={(e) => {
							setStockFilter(e.target.value as "" | "in" | "out" | "unknown");
							setPage(1);
						}}
					>
						<option value="">All stock</option>
						<option value="in">In stock</option>
						<option value="out">Out of stock</option>
						<option value="unknown">Unknown</option>
					</Select>
					<Checkbox
						checked={lowConfOnly}
						onChange={(c) => {
							setLowConfOnly(c);
							setPage(1);
						}}
						label="Low confidence"
						className="text-xs"
					/>
				</div>
			</div>

			{selectedIds.size > 0 && (
				<div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-bg px-3 py-2 text-xs">
					<span className="font-medium text-fg">{selectedIds.size} selected</span>
					<div className="flex items-center gap-2">
						<Button
							size="sm"
							onClick={() => {
								setFormError(null);
								setBulkEditing(true);
							}}
						>
							Edit selected
						</Button>
						<Button
							size="sm"
							variant="danger"
							busy={mutations.bulkHistory.isPending}
							onClick={handleBulkDelete}
						>
							Delete selected
						</Button>
						<Button size="sm" variant="ghost" onClick={() => setSelectedIds(new Set())}>
							Clear
						</Button>
					</div>
				</div>
			)}

			<div className="overflow-x-auto">
				<table className="w-full text-sm text-left">
					<thead>
						<tr className="border-b border-border text-xs text-muted">
							<th className="py-2 pr-2 w-8">
								<Checkbox
									checked={allSelected}
									indeterminate={someSelected}
									onChange={toggleAll}
									ariaLabel="Select all visible readings"
								/>
							</th>
							<th className="py-2 pr-4 font-medium">When</th>
							<th className="py-2 pr-4 font-medium">Price</th>
							<th className="py-2 pr-4 font-medium">Stock</th>
							<th className="py-2 pr-4 font-medium">Source</th>
							<th className="py-2 pr-4 font-medium">Confidence</th>
							<th className="py-2 text-right font-medium">Actions</th>
						</tr>
					</thead>
					<tbody className="divide-y divide-border">
						{rows.length === 0 ? (
							<tr>
								<td colSpan={7} className="py-8 text-center text-muted text-sm">
									No readings match the current filters.
								</td>
							</tr>
						) : (
							rows.map((row) => {
								const lowConf =
									row.price_confidence != null && row.price_confidence < confidenceThreshold;
								const method = extractionMethodLabel(row.extraction_method);
								const shotUrl = row.screenshot_url;
								return (
									<tr key={row.id} className="hover:bg-subtle/40">
										<td className="py-2.5 pr-2">
											<Checkbox
												checked={selectedIds.has(row.id)}
												onChange={() => toggleRow(row.id)}
												ariaLabel={`Select reading ${row.id}`}
											/>
										</td>
										<td className="py-2.5 pr-4 whitespace-nowrap text-xs text-muted">
											{formatDate(row.timestamp)}
										</td>
										<td className="py-2.5 pr-4 font-medium tabular-nums text-fg">
											<div>{formatMoney(row.price, currency)}</div>
											{row.promotion && (
												<div className="text-[11px] text-accent font-normal">{row.promotion}</div>
											)}
										</td>
										<td className="py-2.5 pr-4">
											{row.in_stock === true ? (
												<Badge tone="success">In stock</Badge>
											) : row.in_stock === false ? (
												<Badge tone="danger">Out of stock</Badge>
											) : (
												<Badge tone="neutral">Unknown</Badge>
											)}
										</td>
										<td className="py-2.5 pr-4 text-xs">
											{method ? (
												<Badge tone="neutral">{method}</Badge>
											) : (
												<span className="text-muted">—</span>
											)}
										</td>
										<td className="py-2.5 pr-4 text-xs">
											{row.price_confidence == null ? (
												<Badge tone="success">Confirmed</Badge>
											) : (
												<Badge tone={lowConf ? "warning" : "neutral"}>
													{Math.round(row.price_confidence * 100)}%
												</Badge>
											)}
										</td>
										<td className="py-2.5 text-right whitespace-nowrap">
											<div className="inline-flex items-center gap-1">
												{shotUrl && onPreviewScreenshot && (
													<IconButton
														aria-label={`View screenshot for reading ${row.id}`}
														title="View captured screenshot"
														onClick={() =>
															onPreviewScreenshot(shotUrl, `Captured ${formatDate(row.timestamp)}`)
														}
													>
														<Image className="size-3.5" />
													</IconButton>
												)}
												<IconButton
													aria-label={`Edit reading ${row.id}`}
													title="Edit reading"
													onClick={() => {
														setFormError(null);
														setEditing(row);
													}}
												>
													<Pencil className="size-3.5" />
												</IconButton>
												<IconButton
													aria-label={`Delete reading ${row.id}`}
													title="Delete reading"
													onClick={() => handleSingleDelete(row.id)}
												>
													<Trash2 className="size-3.5" />
												</IconButton>
											</div>
										</td>
									</tr>
								);
							})
						)}
					</tbody>
				</table>
			</div>

			{totalPages > 1 && (
				<div className="flex items-center justify-between pt-2 text-xs text-muted">
					<span>
						Page {clampedPage} of {totalPages}
					</span>
					<div className="flex items-center gap-2">
						<Button
							size="sm"
							disabled={clampedPage <= 1}
							onClick={() => setPage(Math.max(1, clampedPage - 1))}
						>
							Previous
						</Button>
						<Button
							size="sm"
							disabled={clampedPage >= totalPages}
							onClick={() => setPage(Math.min(totalPages, clampedPage + 1))}
						>
							Next
						</Button>
					</div>
				</div>
			)}

			<ReadingForm
				open={editing !== null}
				onClose={() => setEditing(null)}
				onSubmit={handleSingleSave}
				record={editing}
				busy={mutations.updateHistory.isPending}
				error={formError}
			/>
			<ReadingForm
				open={bulkEditing}
				onClose={() => setBulkEditing(false)}
				onSubmit={handleBulkSave}
				bulkCount={selectedIds.size}
				busy={mutations.bulkHistory.isPending}
				error={formError}
			/>
		</Card>
	);
}
