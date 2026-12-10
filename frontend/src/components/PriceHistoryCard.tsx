import { clsx } from "clsx";
import { useState } from "react";
import { useAnalytics } from "../api/queries";
import type { ItemOut } from "../api/types";
import { formatMoney, formatPercent, rangeDays } from "../format";
import { PriceChart } from "./PriceChart";
import { Card, Skeleton } from "./ui";

const RANGES = [
	{ id: "7d", label: "7D" },
	{ id: "30d", label: "30D" },
	{ id: "90d", label: "90D" },
	{ id: "1y", label: "1Y" },
	{ id: "all", label: "All" },
] as const;

export function PriceHistoryCard({ item }: { item: ItemOut }) {
	const [range, setRange] = useState<(typeof RANGES)[number]["id"]>("90d");
	const { data: analytics, isLoading } = useAnalytics(item.id, rangeDays(range));

	const stats = analytics?.stats;
	const insights = analytics?.sale_insights;

	return (
		<Card className="p-5 space-y-5">
			<div className="flex flex-wrap items-center justify-between gap-3">
				<div>
					<h2 className="text-base font-semibold text-fg">Price history & forecast</h2>
					<p className="text-xs text-muted">
						Drag horizontally to zoom in; shaded regions show out-of-stock periods.
					</p>
				</div>

				<div className="inline-flex rounded-lg border border-border bg-bg p-0.5">
					{RANGES.map((entry) => (
						<button
							key={entry.id}
							type="button"
							onClick={() => setRange(entry.id)}
							className={clsx(
								"px-2.5 py-1 text-xs font-medium rounded-md transition-colors cursor-pointer",
								range === entry.id ? "bg-surface text-fg shadow-xs" : "text-muted hover:text-fg",
							)}
						>
							{entry.label}
						</button>
					))}
				</div>
			</div>

			{isLoading ? (
				<div className="space-y-4">
					<div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
						<Skeleton className="h-14" />
						<Skeleton className="h-14" />
						<Skeleton className="h-14" />
						<Skeleton className="h-14" />
						<Skeleton className="h-14" />
					</div>
					<Skeleton className="h-[300px]" />
				</div>
			) : (
				<>
					{stats && (
						<div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
							<StatTile label="Latest" value={formatMoney(stats.latest, item.currency)} />
							<StatTile label="Lowest" value={formatMoney(stats.min, item.currency)} />
							<StatTile label="Highest" value={formatMoney(stats.max, item.currency)} />
							<StatTile label="Average" value={formatMoney(stats.avg, item.currency)} />
							<StatTile
								label="24h change"
								value={formatPercent(stats.change_24h, true)}
								tone={
									stats.change_24h != null && stats.change_24h < 0
										? "positive"
										: stats.change_24h != null && stats.change_24h > 0
											? "negative"
											: "neutral"
								}
							/>
						</div>
					)}

					<PriceChart
						currency={item.currency}
						height={300}
						history={analytics?.history ?? []}
						forecast={analytics?.forecast ?? []}
						annotations={analytics?.annotations ?? []}
						targetPrice={item.target_price}
					/>

					{insights && (
						<div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-2 border-t border-border">
							<StatTile
								label="Median baseline"
								value={formatMoney(insights.median_price, item.currency)}
							/>
							<StatTile
								label="Typical sale"
								value={
									insights.typical_sale_price != null
										? formatMoney(insights.typical_sale_price, item.currency)
										: "—"
								}
							/>
							<StatTile
								label="Sale cadence"
								value={
									insights.sale_frequency_days != null
										? `~${Math.round(insights.sale_frequency_days)}d`
										: "—"
								}
							/>
							<StatTile
								label="30d drop odds"
								value={
									insights.drop_probability_30d != null
										? `${Math.round(insights.drop_probability_30d * 100)}%`
										: "—"
								}
							/>
						</div>
					)}
				</>
			)}
		</Card>
	);
}

function StatTile({
	label,
	value,
	tone = "neutral",
}: {
	label: string;
	value: string;
	tone?: "neutral" | "positive" | "negative";
}) {
	return (
		<div className="rounded-xl border border-border bg-bg px-3 py-2.5">
			<div className="text-[11px] text-muted">{label}</div>
			<div
				className={clsx(
					"text-sm font-semibold tabular-nums mt-0.5",
					tone === "positive" && "text-emerald-600 dark:text-emerald-400",
					tone === "negative" && "text-rose-600 dark:text-rose-400",
					tone === "neutral" && "text-fg",
				)}
			>
				{value}
			</div>
		</div>
	);
}
