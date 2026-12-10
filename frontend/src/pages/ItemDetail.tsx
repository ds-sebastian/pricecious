import {
	AlertTriangle,
	ArrowLeft,
	Crop,
	ExternalLink,
	Pause,
	Pencil,
	Play,
	RefreshCw,
	Trash2,
} from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { useCheckStages } from "../api/events";
import { useItemMutations, useItems, useProducts, useSettings } from "../api/queries";
import { itemToInput } from "../api/types";
import { HistoryTable } from "../components/HistoryTable";
import { ItemForm } from "../components/ItemForm";
import { PriceHistoryCard } from "../components/PriceHistoryCard";
import { ScreenshotDialog } from "../components/ScreenshotDialog";
import { Badge, Button, Card, EmptyState, Skeleton } from "../components/ui";
import {
	dealLabel,
	extractionMethodLabel,
	formatCostUsd,
	formatInterval,
	formatMoney,
	formatRelative,
	formatTokens,
	hostOf,
	splitTags,
	stageLabel,
} from "../format";

export function ItemDetail() {
	const { id } = useParams<{ id: string }>();
	const navigate = useNavigate();
	const { data: items = [], isLoading } = useItems();
	const { data: products = [] } = useProducts();
	const { data: settings } = useSettings();
	const stages = useCheckStages();
	const mut = useItemMutations();

	const item = items.find((entry) => entry.id === Number(id));
	const product = products.find((p) => p.id === item?.product_id);

	const [editOpen, setEditOpen] = useState(false);
	const [editError, setEditError] = useState<string | null>(null);
	const [shotOpen, setShotOpen] = useState(false);
	const [historyShot, setHistoryShot] = useState<{ url: string; sub?: string } | null>(null);
	const [confirmDelete, setConfirmDelete] = useState(false);

	if (isLoading)
		return (
			<div className="space-y-4">
				<Skeleton className="h-32" />
				<Skeleton className="h-80" />
			</div>
		);
	if (!item) {
		return (
			<EmptyState
				title="Item not found"
				description="This item may have been deleted."
				action={
					<Link to="/">
						<Button>
							<ArrowLeft className="size-4" />
							Back to items
						</Button>
					</Link>
				}
			/>
		);
	}

	const stage = stages[item.id];
	const isBusy = item.is_refreshing || Boolean(stage) || mut.checkItem.isPending;
	const deal = dealLabel(item.deal);
	const methodLabel = extractionMethodLabel(item.last_extraction_method);
	const fullShot = item.screenshot_url;
	const thumbShot = item.thumbnail_url || item.screenshot_url;

	return (
		<div className="space-y-6">
			<div className="flex flex-wrap items-center justify-between gap-3">
				<Link to="/" className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-fg">
					<ArrowLeft className="size-4" />
					All items
				</Link>
				<div className="flex flex-wrap items-center gap-2">
					<Button
						size="sm"
						busy={isBusy}
						onClick={() =>
							void mut.checkItem
								.mutateAsync(item.id)
								.then(() => toast.success("Check queued"))
								.catch((e: Error) => toast.error(e.message))
						}
					>
						<RefreshCw className="size-3.5" />
						{isBusy ? stageLabel(stage) : "Check now"}
					</Button>
					<Button
						size="sm"
						onClick={() =>
							void mut.updateItem
								.mutateAsync({
									id: item.id,
									data: itemToInput(item, { is_active: !item.is_active }),
								})
								.then(() => toast.success(item.is_active ? "Checks paused" : "Checks resumed"))
								.catch((e: Error) => toast.error(e.message))
						}
					>
						{item.is_active ? (
							<>
								<Pause className="size-3.5" />
								Pause
							</>
						) : (
							<>
								<Play className="size-3.5" />
								Resume
							</>
						)}
					</Button>
					<Button
						size="sm"
						onClick={() => {
							setEditError(null);
							setEditOpen(true);
						}}
					>
						<Pencil className="size-3.5" />
						Edit
					</Button>
					{confirmDelete ? (
						<Button
							size="sm"
							variant="danger"
							busy={mut.deleteItem.isPending}
							onClick={() =>
								void mut.deleteItem
									.mutateAsync(item.id)
									.then(() => {
										toast.success("Item deleted");
										navigate("/");
									})
									.catch((e: Error) => toast.error(e.message))
							}
						>
							Confirm delete
						</Button>
					) : (
						<Button size="sm" onClick={() => setConfirmDelete(true)}>
							<Trash2 className="size-3.5" />
							Delete
						</Button>
					)}
				</div>
			</div>

			<Card className="p-5">
				<div className="flex flex-col md:flex-row gap-5 justify-between">
					<div className="space-y-3 min-w-0 flex-1">
						<div>
							<h1 className="text-xl font-semibold text-fg">{item.name || hostOf(item.url)}</h1>
							<a
								href={item.url}
								target="_blank"
								rel="noreferrer"
								className="inline-flex items-center gap-1 text-xs text-muted hover:text-accent break-all mt-0.5"
							>
								{item.url}
								<ExternalLink className="size-3 shrink-0" />
							</a>
						</div>

						<div className="flex flex-wrap items-baseline gap-3">
							<span className="text-3xl font-bold tracking-tight tabular-nums text-fg">
								{formatMoney(item.current_price, item.currency)}
							</span>
							{item.regular_price != null &&
								item.current_price != null &&
								item.regular_price > item.current_price && (
									<span className="text-sm text-muted line-through tabular-nums">
										{formatMoney(item.regular_price, item.currency)}
									</span>
								)}
							{item.target_price != null && (
								<span className="text-xs text-muted tabular-nums">
									Target {formatMoney(item.target_price, item.currency)}
								</span>
							)}
						</div>

						<div className="flex flex-wrap items-center gap-1.5">
							{deal && <Badge tone="success">{deal}</Badge>}
							{item.in_stock === true && <Badge tone="success">In stock</Badge>}
							{item.in_stock === false && <Badge tone="danger">Out of stock</Badge>}
							{!item.is_active && <Badge tone="warning">Paused</Badge>}
							{product && <Badge tone="accent">Group: {product.name}</Badge>}
							{methodLabel && <Badge tone="neutral">{methodLabel}</Badge>}
							{item.crop_box && (
								<Badge tone="accent">
									<Crop className="size-3" />
									Crop box active
								</Badge>
							)}
							{splitTags(item.tags).map((tag) => (
								<Badge key={tag} tone="neutral">
									{tag}
								</Badge>
							))}
						</div>

						{item.last_error && (
							<div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-300">
								<AlertTriangle className="size-4 shrink-0 mt-0.5" />
								<div>
									<div className="font-medium">Last check failed</div>
									<div>{item.last_error}</div>
								</div>
							</div>
						)}

						<div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted pt-1">
							<span>Interval: {formatInterval(item.interval)}</span>
							<span>Last check: {formatRelative(item.last_checked)}</span>
							<span>
								AI: {item.ai_calls} calls · {item.ai_skips} skipped ·{" "}
								{formatTokens(item.ai_input_tokens + item.ai_output_tokens)} tokens ·{" "}
								{formatCostUsd(item.ai_cost_usd)}
							</span>
						</div>
					</div>

					{thumbShot && fullShot && (
						<button
							type="button"
							onClick={() => setShotOpen(true)}
							className="group relative shrink-0 self-start rounded-xl border border-border overflow-hidden bg-bg cursor-pointer"
							title="Inspect screenshot or select price crop region"
						>
							<img
								src={thumbShot}
								alt={item.name || "Latest capture"}
								className="w-44 h-32 object-cover"
							/>
							<span className="absolute inset-x-0 bottom-0 bg-black/65 text-white text-[11px] py-1 px-2 text-center opacity-90 group-hover:opacity-100">
								Inspect & set crop box
							</span>
						</button>
					)}
				</div>
			</Card>

			<PriceHistoryCard item={item} />
			<HistoryTable
				itemId={item.id}
				currency={item.currency}
				confidenceThreshold={settings?.confidence_threshold_price ?? 0.5}
				onPreviewScreenshot={(url, sub) => setHistoryShot({ url, sub })}
			/>

			<ItemForm
				open={editOpen}
				onClose={() => setEditOpen(false)}
				item={item}
				busy={mut.updateItem.isPending}
				error={editError}
				onSubmit={async (data) => {
					setEditError(null);
					try {
						await mut.updateItem.mutateAsync({ id: item.id, data });
						setEditOpen(false);
						toast.success("Item saved");
					} catch (err) {
						setEditError(err instanceof Error ? err.message : "Update failed");
					}
				}}
			/>

			<ScreenshotDialog
				open={shotOpen}
				onClose={() => setShotOpen(false)}
				url={fullShot}
				title={item.name || hostOf(item.url)}
				subtitle={`Latest capture (${formatRelative(item.last_checked)})`}
				cropBox={item.crop_box}
				onSaveCrop={async (cropBox) => {
					await mut.updateItem.mutateAsync({
						id: item.id,
						data: itemToInput(item, { crop_box: cropBox }),
					});
					toast.success(cropBox ? "Price region saved" : "Price region cleared");
				}}
			/>

			<ScreenshotDialog
				open={historyShot !== null}
				onClose={() => setHistoryShot(null)}
				url={historyShot?.url ?? null}
				title={item.name || hostOf(item.url)}
				subtitle={historyShot?.sub}
			/>
		</div>
	);
}
