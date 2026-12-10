import { RotateCcw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import type { Annotation, ChartPoint, ForecastPoint } from "../api/types";
import { formatDate, formatMoney } from "../format";
import { Button } from "./ui";

export interface CompareSeries {
	id: number | string;
	label: string;
	color: string;
	points: { timestamp: string; price: number }[];
}

interface PriceChartProps {
	currency?: string;
	height?: number;
	history?: ChartPoint[];
	forecast?: ForecastPoint[];
	annotations?: Annotation[];
	targetPrice?: number | null;
	series?: CompareSeries[];
}

interface TooltipState {
	left: number;
	top: number;
	timestamp: string;
	rows: { label: string; color: string; value: string; carriedForward?: boolean }[];
}

const COMPARE_PALETTE = [
	"#6366f1",
	"#10b981",
	"#f59e0b",
	"#ec4899",
	"#06b6d4",
	"#8b5cf6",
	"#ef4444",
	"#84cc16",
];
const toUnix = (iso: string) => Math.floor(new Date(iso).getTime() / 1000);

function readThemeColors() {
	const styles = getComputedStyle(document.documentElement);
	const dark = document.documentElement.classList.contains("dark");
	const css = (name: string, fallback: string) => styles.getPropertyValue(name).trim() || fallback;
	return {
		muted: css("--muted", dark ? "#a1a1aa" : "#71717a"),
		border: css("--border", dark ? "#27272a" : "#e4e4e7"),
		accent: css("--accent", "#6366f1"),
		grid: dark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.06)",
		oosFill: dark ? "rgba(244,63,94,0.12)" : "rgba(244,63,94,0.08)",
		forecastBand: dark ? "rgba(99,102,241,0.18)" : "rgba(99,102,241,0.12)",
	};
}

export function PriceChart({
	currency = "USD",
	height = 300,
	history = [],
	forecast = [],
	annotations = [],
	targetPrice = null,
	series,
}: PriceChartProps) {
	const hostRef = useRef<HTMLDivElement>(null);
	const chartRef = useRef<uPlot | null>(null);
	const [themeVersion, setThemeVersion] = useState(0);
	const [isZoomed, setIsZoomed] = useState(false);
	const [tooltip, setTooltip] = useState<TooltipState | null>(null);
	const isCompare = Boolean(series?.length);

	useEffect(() => {
		const obs = new MutationObserver(() => setThemeVersion((v) => v + 1));
		obs.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
		return () => obs.disconnect();
	}, []);

	const prepared = useMemo(() => {
		if (isCompare && series) {
			const tsSet = new Set<number>();
			const maps = series.map((entry) => {
				const byTs = new Map<number, number>();
				for (const pt of entry.points) {
					const ts = toUnix(pt.timestamp);
					if (!Number.isNaN(ts)) {
						tsSet.add(ts);
						byTs.set(ts, pt.price);
					}
				}
				return byTs;
			});
			const xs = Array.from(tsSet).sort((a, b) => a - b);
			return {
				xs,
				data: [
					xs,
					...maps.map((byTs) => xs.map((ts) => byTs.get(ts) ?? null)),
				] as uPlot.AlignedData,
				oosIntervals: [] as [number, number][],
				hasForecast: false,
			};
		}

		const histMap = new Map<number, ChartPoint>();
		for (const pt of history) {
			const ts = toUnix(pt.timestamp);
			if (!Number.isNaN(ts)) histMap.set(ts, pt);
		}
		const fcMap = new Map<number, ForecastPoint>();
		for (const pt of forecast) {
			const ts = toUnix(pt.timestamp);
			if (!Number.isNaN(ts)) fcMap.set(ts, pt);
		}

		const xs = Array.from(new Set([...histMap.keys(), ...fcMap.keys()])).sort((a, b) => a - b);
		const sortedHist = Array.from(histMap.keys()).sort((a, b) => a - b);
		const lastTs = sortedHist[sortedHist.length - 1];
		const lastPrice = lastTs != null ? (histMap.get(lastTs)?.price ?? null) : null;

		const prices: (number | null)[] = [];
		const fcMid: (number | null)[] = [];
		const fcHi: (number | null)[] = [];
		const fcLo: (number | null)[] = [];
		for (const ts of xs) {
			prices.push(histMap.get(ts)?.price ?? null);
			const f = fcMap.get(ts);
			if (f) {
				fcMid.push(f.price);
				fcHi.push(f.upper);
				fcLo.push(f.lower);
			} else if (ts === lastTs && fcMap.size > 0 && lastPrice != null) {
				fcMid.push(lastPrice);
				fcHi.push(lastPrice);
				fcLo.push(lastPrice);
			} else {
				fcMid.push(null);
				fcHi.push(null);
				fcLo.push(null);
			}
		}

		const oosIntervals: [number, number][] = [];
		let start: number | null = null;
		for (const ts of sortedHist) {
			if (histMap.get(ts)?.in_stock === false) {
				start ??= ts;
			} else if (start != null) {
				oosIntervals.push([start, ts]);
				start = null;
			}
		}
		if (start != null && sortedHist.length) {
			const end = sortedHist[sortedHist.length - 1];
			oosIntervals.push([start, end === start ? end + 3600 : end]);
		}

		const hasForecast = fcMap.size > 0;
		const data: uPlot.AlignedData = hasForecast ? [xs, prices, fcMid, fcHi, fcLo] : [xs, prices];
		return { xs, data, oosIntervals, hasForecast };
	}, [history, forecast, series, isCompare]);

	const xBounds = useMemo(() => {
		if (!prepared.xs.length) return null;
		const min = prepared.xs[0];
		const max = prepared.xs.length === 1 ? min + 3600 : prepared.xs[prepared.xs.length - 1];
		return { min, max };
	}, [prepared.xs]);

	useEffect(() => {
		const container = hostRef.current;
		if (!container || !xBounds) {
			chartRef.current?.destroy();
			chartRef.current = null;
			setTooltip(null);
			return;
		}

		const theme = readThemeColors();
		void themeVersion;
		const stepped = uPlot.paths.stepped?.({ align: 1 });
		const meta: { label: string; color: string; carry: boolean }[] = [];
		const uSeries: uPlot.Series[] = [{ label: "Time" }];

		if (isCompare && series) {
			series.forEach((entry, idx) => {
				const color = entry.color || COMPARE_PALETTE[idx % COMPARE_PALETTE.length];
				meta.push({ label: entry.label, color, carry: true });
				uSeries.push({
					label: entry.label,
					stroke: color,
					width: 2,
					spanGaps: true,
					paths: stepped,
					points: { size: 5, fill: color },
				});
			});
		} else {
			meta.push({ label: "Price", color: theme.accent, carry: false });
			uSeries.push({
				label: "Price",
				stroke: theme.accent,
				fill: `${theme.accent}1a`,
				width: 2.25,
				spanGaps: true,
				paths: stepped,
				points: { size: 5, fill: theme.accent },
			});
			if (prepared.hasForecast) {
				meta.push({ label: "Forecast", color: "#818cf8", carry: false });
				uSeries.push({
					label: "Forecast",
					stroke: "#818cf8",
					width: 2,
					dash: [6, 4],
					spanGaps: true,
					points: { show: false },
				});
				uSeries.push({
					label: "Upper",
					stroke: "transparent",
					width: 0,
					spanGaps: true,
					points: { show: false },
				});
				uSeries.push({
					label: "Lower",
					stroke: "transparent",
					width: 0,
					spanGaps: true,
					points: { show: false },
				});
			}
		}

		const opts: uPlot.Options = {
			width: Math.max(container.clientWidth || 600, 260),
			height,
			data: prepared.data,
			series: uSeries,
			bands: prepared.hasForecast ? [{ series: [3, 4], fill: theme.forecastBand }] : undefined,
			legend: { show: false },
			cursor: { drag: { x: true, y: false, setScale: true }, points: { size: 7 } },
			scales: {
				x: { time: true, min: xBounds.min, max: xBounds.max },
				y: {
					auto: true,
					range: (_u, dMin, dMax) => {
						const low = targetPrice != null && targetPrice > 0 ? Math.min(dMin, targetPrice) : dMin;
						const high =
							targetPrice != null && targetPrice > 0 ? Math.max(dMax, targetPrice) : dMax;
						if (!Number.isFinite(low) || !Number.isFinite(high)) return [0, 100];
						const pad = Math.max((high - low) * 0.12, low * 0.05, 1);
						return [Math.max(0, low - pad), high + pad];
					},
				},
			},
			axes: [
				{
					stroke: theme.muted,
					grid: { stroke: theme.grid, width: 1 },
					ticks: { stroke: theme.border, width: 1 },
					font: "11px system-ui, sans-serif",
				},
				{
					stroke: theme.muted,
					grid: { stroke: theme.grid, width: 1 },
					ticks: { stroke: theme.border, width: 1 },
					size: 64,
					font: "11px system-ui, sans-serif",
					values: (_u, splits) => splits.map((v) => (v == null ? "" : formatMoney(v, currency))),
				},
			],
			hooks: {
				setScale: [
					(u) =>
						setIsZoomed(
							(u.scales.x.min ?? xBounds.min) > xBounds.min + 1 ||
								(u.scales.x.max ?? xBounds.max) < xBounds.max - 1,
						),
				],
				draw: [
					(u) => {
						if (isCompare) return;
						const {
							ctx,
							bbox: { left, top, width: plotW, height: plotH },
						} = u;
						ctx.save();
						ctx.beginPath();
						ctx.rect(left, top, plotW, plotH);
						ctx.clip();

						if (prepared.oosIntervals.length) {
							ctx.fillStyle = theme.oosFill;
							for (const [s, e] of prepared.oosIntervals) {
								const x1 = u.valToPos(s, "x", true);
								ctx.fillRect(x1, top, Math.max(x1 + 4, u.valToPos(e, "x", true)) - x1, plotH);
							}
						}
						if (targetPrice != null && targetPrice > 0) {
							const yT = u.valToPos(targetPrice, "y", true);
							if (yT >= top && yT <= top + plotH) {
								ctx.strokeStyle = "rgba(16, 185, 129, 0.85)";
								ctx.lineWidth = 1.5;
								ctx.setLineDash([5, 4]);
								ctx.beginPath();
								ctx.moveTo(left, yT);
								ctx.lineTo(left + plotW, yT);
								ctx.stroke();
								ctx.setLineDash([]);
							}
						}
						for (const ann of annotations) {
							const x = u.valToPos(toUnix(ann.timestamp), "x", true);
							const y = u.valToPos(ann.price, "y", true);
							if (x >= left && x <= left + plotW && y >= top && y <= top + plotH) {
								ctx.fillStyle = ann.type === "min" ? "#10b981" : "#f59e0b";
								ctx.beginPath();
								ctx.arc(x, y, 4.5, 0, Math.PI * 2);
								ctx.fill();
								ctx.strokeStyle = "#ffffff";
								ctx.lineWidth = 1.5;
								ctx.stroke();
							}
						}
						ctx.restore();
					},
				],
				setCursor: [
					(u) => {
						const idx = u.cursor.idx;
						if (idx == null || u.cursor.left == null || u.cursor.top == null || u.cursor.left < 0)
							return setTooltip(null);
						const xVal = u.data[0][idx];
						if (xVal == null) return setTooltip(null);

						const rows = meta.flatMap((m, i) => {
							const arr = u.data[i + 1];
							if (!arr) return [];
							let val = arr[idx];
							let carriedForward = false;
							if (val == null && m.carry) {
								for (let j = idx - 1; j >= 0; j--) {
									if (arr[j] != null) {
										val = arr[j];
										carriedForward = true;
										break;
									}
								}
							}
							return val != null
								? [
										{
											label: m.label,
											color: m.color,
											value: formatMoney(val, currency),
											carriedForward,
										},
									]
								: [];
						});
						if (!rows.length) return setTooltip(null);
						setTooltip({
							left: u.cursor.left,
							top: Math.max(8, u.cursor.top - 12),
							timestamp: formatDate(new Date(xVal * 1000).toISOString()),
							rows,
						});
					},
				],
			},
		};

		chartRef.current?.destroy();
		const chart = new uPlot(opts, prepared.data, container);
		chartRef.current = chart;
		setIsZoomed(false);

		const ro = new ResizeObserver((entries) => {
			for (const entry of entries) {
				const w = Math.floor(entry.contentRect.width);
				if (w > 0 && chartRef.current) chartRef.current.setSize({ width: w, height });
			}
		});
		ro.observe(container);
		const onLeave = () => setTooltip(null);
		container.addEventListener("mouseleave", onLeave);

		return () => {
			container.removeEventListener("mouseleave", onLeave);
			ro.disconnect();
			chart.destroy();
			if (chartRef.current === chart) chartRef.current = null;
		};
	}, [
		annotations,
		currency,
		height,
		isCompare,
		prepared,
		series,
		targetPrice,
		themeVersion,
		xBounds,
	]);

	if (!xBounds) {
		return (
			<div
				className="flex items-center justify-center rounded-xl border border-dashed border-border text-sm text-muted"
				style={{ height }}
			>
				No price readings yet
			</div>
		);
	}

	return (
		<div className="relative select-none">
			{isZoomed && (
				<div className="absolute right-2 top-2 z-10">
					<Button
						size="sm"
						onClick={() => {
							chartRef.current?.setScale("x", xBounds);
							setIsZoomed(false);
						}}
					>
						<RotateCcw className="size-3" />
						Reset zoom
					</Button>
				</div>
			)}

			<div ref={hostRef} className="w-full overflow-hidden" />

			{tooltip && (
				<div
					className="pointer-events-none absolute z-20 rounded-xl border border-border bg-surface/95 px-3 py-2 text-xs shadow-lg backdrop-blur-xs"
					style={{
						left: Math.min(
							tooltip.left + 14,
							Math.max(20, (hostRef.current?.clientWidth ?? 400) - 210),
						),
						top: tooltip.top,
					}}
				>
					<div className="font-medium text-muted mb-1">{tooltip.timestamp}</div>
					<div className="space-y-1">
						{tooltip.rows.map((row) => (
							<div key={row.label} className="flex items-center justify-between gap-4">
								<span className="inline-flex items-center gap-1.5 text-fg">
									<span
										className="size-2 rounded-full shrink-0"
										style={{ backgroundColor: row.color }}
									/>
									{row.label}
								</span>
								<span className="font-semibold text-fg tabular-nums">
									{row.value}
									{row.carriedForward ? " *" : ""}
								</span>
							</div>
						))}
					</div>
				</div>
			)}
		</div>
	);
}
