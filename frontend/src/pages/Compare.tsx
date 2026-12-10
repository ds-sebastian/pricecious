import { useQueries } from "@tanstack/react-query";
import { clsx } from "clsx";
import { ArrowRight } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { useFxRates, useItems, useProducts, useTags } from "../api/queries";
import { type CompareSeries, PriceChart } from "../components/PriceChart";
import { Badge, Card, EmptyState, Select } from "../components/ui";
import {
	convertFx,
	dealLabel,
	formatMoney,
	formatRelative,
	hostOf,
	rangeDays,
	splitTags,
} from "../format";

const COLORS = [
	"#6366f1",
	"#10b981",
	"#f59e0b",
	"#ec4899",
	"#06b6d4",
	"#8b5cf6",
	"#ef4444",
	"#84cc16",
];
const RANGES = ["30d", "90d", "1y", "all"] as const;

export function Compare() {
	const { data: items = [] } = useItems();
	const { data: tags = [] } = useTags();
	const { data: products = [] } = useProducts();
	const { data: fx } = useFxRates();

	const [mode, setMode] = useState<"tag" | "product">("tag");
	const [selectedTag, setSelectedTag] = useState("");
	const [selectedProductId, setSelectedProductId] = useState("");
	const [range, setRange] = useState<(typeof RANGES)[number]>("90d");
	const [displayCurrency, setDisplayCurrency] = useState("");

	useEffect(() => {
		if (mode === "tag" && !selectedTag && tags.length) setSelectedTag(tags[0].name);
		if (mode === "product" && !selectedProductId && products.length)
			setSelectedProductId(String(products[0].id));
	}, [mode, selectedTag, selectedProductId, tags, products]);

	const activeProduct = useMemo(
		() => products.find((p) => String(p.id) === selectedProductId) ?? null,
		[products, selectedProductId],
	);

	const matched = useMemo(() => {
		if (mode === "product") {
			if (!activeProduct) return [];
			const ids = new Set(activeProduct.item_ids);
			return items.filter((i) => ids.has(i.id));
		}
		return selectedTag ? items.filter((i) => splitTags(i.tags).includes(selectedTag)) : [];
	}, [items, mode, selectedTag, activeProduct]);

	const currenciesPresent = useMemo(
		() => Array.from(new Set(matched.map((i) => i.currency.toUpperCase()))),
		[matched],
	);
	const isMixedCurrency = currenciesPresent.length > 1;
	const targetCurrency =
		displayCurrency ||
		(mode === "product" && activeProduct?.currency
			? activeProduct.currency.toUpperCase()
			: currenciesPresent.length === 1
				? currenciesPresent[0]
				: "USD");
	const rates = fx?.rates ?? { USD: 1 };
	const days = rangeDays(range);

	const analyticsQueries = useQueries({
		queries: matched.map((item) => ({
			queryKey: ["item-analytics", item.id, days ?? "all", null],
			queryFn: () => api.analytics(item.id, days),
			enabled: matched.length > 0,
		})),
	});

	const series: CompareSeries[] = useMemo(
		() =>
			matched.map((item, idx) => ({
				id: item.id,
				label: item.name ? `${item.name} (${hostOf(item.url)})` : hostOf(item.url),
				color: COLORS[idx % COLORS.length],
				points: (analyticsQueries[idx]?.data?.history ?? []).map((pt) => ({
					timestamp: pt.timestamp,
					price: convertFx(pt.price, item.currency, targetCurrency, rates),
				})),
			})),
		[matched, analyticsQueries, targetCurrency, rates],
	);

	const ranked = useMemo(
		() =>
			[...matched]
				.map((item) => ({
					item,
					normalizedPrice:
						item.current_price != null
							? convertFx(item.current_price, item.currency, targetCurrency, rates)
							: null,
				}))
				.sort(
					(a, b) =>
						(a.normalizedPrice ?? Number.POSITIVE_INFINITY) -
						(b.normalizedPrice ?? Number.POSITIVE_INFINITY),
				),
		[matched, targetCurrency, rates],
	);

	const currencyChoices = useMemo(
		() =>
			Array.from(new Set(["USD", "EUR", "GBP", "CAD", "AUD", "JPY", ...currenciesPresent])).sort(),
		[currenciesPresent],
	);

	return (
		<div className="space-y-6">
			<div className="flex flex-wrap items-center justify-between gap-4">
				<div>
					<h1 className="text-xl font-semibold text-fg">Compare Stores</h1>
					<p className="text-xs text-muted">
						Overlay prices across sellers with automatic FX currency conversion.
					</p>
				</div>

				<div className="flex flex-wrap items-center gap-2">
					<div className="inline-flex rounded-lg border border-border bg-surface p-0.5">
						{(["tag", "product"] as const).map((m) => (
							<button
								key={m}
								type="button"
								onClick={() => setMode(m)}
								className={clsx(
									"px-3 py-1 text-xs font-medium rounded-md cursor-pointer",
									mode === m ? "bg-subtle text-fg" : "text-muted hover:text-fg",
								)}
							>
								{m === "tag" ? "By Tag" : "By Product Group"}
							</button>
						))}
					</div>

					{mode === "tag" ? (
						<Select
							aria-label="Compare by tag"
							className="w-44"
							value={selectedTag}
							onChange={(e) => setSelectedTag(e.target.value)}
						>
							{tags.length ? (
								tags.map((t) => (
									<option key={t.name} value={t.name}>
										{t.name} ({t.count})
									</option>
								))
							) : (
								<option value="">No tags yet</option>
							)}
						</Select>
					) : (
						<Select
							aria-label="Compare by product group"
							className="w-48"
							value={selectedProductId}
							onChange={(e) => setSelectedProductId(e.target.value)}
						>
							{products.length ? (
								products.map((p) => (
									<option key={p.id} value={p.id}>
										{p.name} ({p.item_ids.length})
									</option>
								))
							) : (
								<option value="">No groups yet</option>
							)}
						</Select>
					)}

					{(isMixedCurrency || matched.length > 0) && (
						<Select
							aria-label="Display currency"
							className="w-28"
							value={targetCurrency}
							onChange={(e) => setDisplayCurrency(e.target.value)}
						>
							{currencyChoices.map((code) => (
								<option key={code} value={code}>
									{code}
								</option>
							))}
						</Select>
					)}

					<div className="inline-flex rounded-lg border border-border bg-surface p-0.5">
						{RANGES.map((entry) => (
							<button
								key={entry}
								type="button"
								onClick={() => setRange(entry)}
								className={clsx(
									"px-2.5 py-1 text-xs font-medium rounded-md cursor-pointer uppercase",
									range === entry ? "bg-subtle text-fg" : "text-muted hover:text-fg",
								)}
							>
								{entry}
							</button>
						))}
					</div>
				</div>
			</div>

			{matched.length === 0 ? (
				<EmptyState
					title={
						mode === "tag"
							? "Select or tag multiple items to compare"
							: "Create a product group with multiple items"
					}
					description="Give two or more store listings the same tag or product group to overlay their historical prices."
				/>
			) : (
				<>
					<Card className="p-5 space-y-4">
						<div className="flex flex-wrap items-center justify-between gap-2">
							<div className="flex flex-wrap items-center gap-3 text-xs">
								{series.map((s) => (
									<span key={s.id} className="inline-flex items-center gap-1.5 text-fg">
										<span
											className="size-2.5 rounded-full shrink-0"
											style={{ backgroundColor: s.color }}
										/>
										{s.label}
									</span>
								))}
							</div>
							{isMixedCurrency && <Badge tone="accent">FX normalized to {targetCurrency}</Badge>}
						</div>
						<PriceChart currency={targetCurrency} height={340} series={series} />
					</Card>

					<Card className="p-5">
						<h2 className="text-base font-semibold text-fg mb-3">
							Store ranking ({targetCurrency})
						</h2>
						<div className="overflow-x-auto">
							<table className="w-full text-sm text-left">
								<thead>
									<tr className="border-b border-border text-xs text-muted">
										<th className="py-2 pr-4 font-medium">Listing</th>
										<th className="py-2 pr-4 font-medium">Converted ({targetCurrency})</th>
										{isMixedCurrency && <th className="py-2 pr-4 font-medium">Native price</th>}
										<th className="py-2 pr-4 font-medium">Stock</th>
										<th className="py-2 pr-4 font-medium">Checked</th>
										<th className="py-2 text-right font-medium" />
									</tr>
								</thead>
								<tbody className="divide-y divide-border">
									{ranked.map(({ item, normalizedPrice }, idx) => {
										const deal = dealLabel(item.deal);
										return (
											<tr key={item.id}>
												<td className="py-3 pr-4">
													<div className="flex items-center gap-2">
														{idx === 0 && normalizedPrice != null && (
															<Badge tone="success">Best</Badge>
														)}
														<div>
															<div className="font-medium text-fg">
																{item.name || hostOf(item.url)}
															</div>
															<div className="text-xs text-muted">{hostOf(item.url)}</div>
														</div>
													</div>
												</td>
												<td className="py-3 pr-4 font-semibold tabular-nums text-fg">
													{formatMoney(normalizedPrice, targetCurrency)}
													{deal && (
														<span className="ml-2">
															<Badge tone="success">{deal}</Badge>
														</span>
													)}
												</td>
												{isMixedCurrency && (
													<td className="py-3 pr-4 text-xs text-muted tabular-nums">
														{formatMoney(item.current_price, item.currency)}
													</td>
												)}
												<td className="py-3 pr-4">
													{item.in_stock === true ? (
														<Badge tone="success">In stock</Badge>
													) : item.in_stock === false ? (
														<Badge tone="danger">Out of stock</Badge>
													) : (
														<Badge tone="neutral">Unknown</Badge>
													)}
												</td>
												<td className="py-3 pr-4 text-xs text-muted">
													{formatRelative(item.last_checked)}
												</td>
												<td className="py-3 text-right">
													<Link
														to={`/items/${item.id}`}
														className="inline-flex items-center gap-1 text-xs text-accent hover:underline"
													>
														View
														<ArrowRight className="size-3.5" />
													</Link>
												</td>
											</tr>
										);
									})}
								</tbody>
							</table>
						</div>
					</Card>
				</>
			)}
		</div>
	);
}
