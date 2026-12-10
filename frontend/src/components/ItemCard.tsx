import { clsx } from "clsx";
import { AlertTriangle, ExternalLink, Pause, Play, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";
import type { CheckStage, ItemOut } from "../api/types";
import {
	dealLabel,
	extractionMethodTier,
	formatMoney,
	formatRelative,
	hostOf,
	splitTags,
	stageLabel,
} from "../format";
import { Sparkline } from "./Sparkline";
import { Badge, Card, Checkbox, IconButton } from "./ui";

interface ItemCardProps {
	item: ItemOut;
	stage?: CheckStage;
	selectable?: boolean;
	selected?: boolean;
	onToggleSelect?: (id: number) => void;
	onCheck: (id: number) => void;
	onToggleActive: (item: ItemOut) => void;
	checking?: boolean;
}

export function ItemCard({
	item,
	stage,
	selectable = false,
	selected = false,
	onToggleSelect,
	onCheck,
	onToggleActive,
	checking = false,
}: ItemCardProps) {
	const thumb = item.thumbnail_url || item.screenshot_url;
	const deal = dealLabel(item.deal);
	const methodTier = extractionMethodTier(item.last_extraction_method);
	const isBusy = checking || item.is_refreshing || Boolean(stage);
	const tags = splitTags(item.tags).slice(0, 3);
	const hasSavings =
		item.regular_price != null &&
		item.current_price != null &&
		item.regular_price > item.current_price;

	return (
		<Card
			className={clsx(
				"p-4 flex flex-col justify-between gap-3 transition-shadow hover:shadow-md",
				selected && "ring-2 ring-accent/60 border-accent",
				!item.is_active && "opacity-75",
			)}
		>
			<div className="space-y-3">
				<div className="flex items-start gap-3">
					{selectable && onToggleSelect && (
						<div className="pt-0.5">
							<Checkbox
								checked={selected}
								onChange={() => onToggleSelect(item.id)}
								ariaLabel={`Select ${item.name || hostOf(item.url)}`}
							/>
						</div>
					)}

					{thumb && (
						<Link to={`/items/${item.id}`} className="shrink-0">
							<img
								src={thumb}
								alt={item.name || "Item preview"}
								loading="lazy"
								className="size-14 rounded-lg border border-border object-cover bg-bg"
							/>
						</Link>
					)}

					<div className="min-w-0 flex-1">
						<div className="flex items-start justify-between gap-2">
							<Link
								to={`/items/${item.id}`}
								className="font-medium text-fg hover:text-accent line-clamp-2 leading-snug"
							>
								{item.name || hostOf(item.url)}
							</Link>
							<a
								href={item.url}
								target="_blank"
								rel="noreferrer"
								className="text-muted hover:text-fg shrink-0 p-0.5"
								title="Open store page"
								aria-label="Open store page"
							>
								<ExternalLink className="size-3.5" />
							</a>
						</div>
						<div className="text-xs text-muted truncate mt-0.5">{hostOf(item.url)}</div>
					</div>
				</div>

				<div className="flex items-end justify-between gap-3">
					<div>
						<div className="text-xl font-semibold tracking-tight text-fg tabular-nums">
							{formatMoney(item.current_price, item.currency)}
						</div>
						{hasSavings && (
							<div className="text-xs text-muted line-through tabular-nums">
								{formatMoney(item.regular_price, item.currency)}
							</div>
						)}
						{item.target_price != null && (
							<div className="text-xs text-muted tabular-nums">
								Target {formatMoney(item.target_price, item.currency)}
							</div>
						)}
					</div>
					<Sparkline points={item.sparkline} />
				</div>

				<div className="flex flex-wrap items-center gap-1.5">
					{isBusy && <Badge tone="accent">{stageLabel(stage)}</Badge>}
					{deal && <Badge tone="success">{deal}</Badge>}
					{item.in_stock === true && <Badge tone="success">In stock</Badge>}
					{item.in_stock === false && <Badge tone="danger">Out of stock</Badge>}
					{!item.is_active && <Badge tone="warning">Paused</Badge>}
					{methodTier && <Badge tone="neutral">{methodTier}</Badge>}
					{item.last_error && (
						<Badge tone="danger">
							<AlertTriangle className="size-3" />
							Error
						</Badge>
					)}
					{tags.map((tag) => (
						<Badge key={tag} tone="neutral">
							{tag}
						</Badge>
					))}
				</div>
			</div>

			<div className="flex items-center justify-between pt-2 border-t border-border text-xs text-muted">
				<span title={item.last_checked ?? undefined}>
					Checked {formatRelative(item.last_checked)}
				</span>
				<div className="flex items-center gap-1">
					<IconButton
						aria-label={item.is_active ? "Pause checks" : "Resume checks"}
						title={item.is_active ? "Pause checks" : "Resume checks"}
						onClick={() => onToggleActive(item)}
					>
						{item.is_active ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
					</IconButton>
					<IconButton
						aria-label="Check now"
						title="Check now"
						busy={isBusy}
						onClick={() => onCheck(item.id)}
					>
						<RefreshCw className="size-3.5" />
					</IconButton>
				</div>
			</div>
		</Card>
	);
}
