const METHOD_LABELS: Record<string, string> = {
	json_ld: "JSON-LD (HTTP)",
	opengraph: "OpenGraph (HTTP)",
	microdata: "Microdata (HTTP)",
	selector: "Selector (HTTP)",
	dom_json_ld: "JSON-LD (Browser)",
	dom_opengraph: "OpenGraph (Browser)",
	dom_microdata: "Microdata (Browser)",
	dom_selector: "Selector (Browser)",
	vision: "Vision AI",
	vision_html: "Vision + HTML",
	manual: "Manual",
	import: "Import",
};

const STAGE_LABELS: Record<string, string> = {
	fetching: "Fetching…",
	rendering: "Rendering…",
	extracting: "Reading price…",
};

const RANGE_DAYS: Record<string, number | undefined> = { "7d": 7, "30d": 30, "90d": 90, "1y": 365 };

export function formatMoney(amount: number | null | undefined, currency = "USD"): string {
	if (amount == null || Number.isNaN(amount)) return "—";
	const code = (currency || "USD").toUpperCase();
	try {
		return new Intl.NumberFormat(undefined, {
			style: "currency",
			currency: code,
			maximumFractionDigits: 2,
		}).format(amount);
	} catch {
		return `${code} ${amount.toFixed(2)}`;
	}
}

export function formatDate(iso: string | null | undefined): string {
	if (!iso) return "—";
	const d = new Date(iso);
	return Number.isNaN(d.getTime())
		? "—"
		: d.toLocaleString(undefined, {
				month: "short",
				day: "numeric",
				hour: "numeric",
				minute: "2-digit",
			});
}

export function formatShortDate(iso: string | null | undefined): string {
	if (!iso) return "—";
	const d = new Date(iso);
	return Number.isNaN(d.getTime())
		? "—"
		: d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export function formatRelative(iso: string | null | undefined): string {
	if (!iso) return "Never";
	const time = new Date(iso).getTime();
	if (Number.isNaN(time)) return "Never";
	const secs = Math.round((Date.now() - time) / 1000);
	if (secs < 60) return "Just now";
	const mins = Math.round(secs / 60);
	if (mins < 60) return `${mins}m ago`;
	const hrs = Math.round(mins / 60);
	if (hrs < 24) return `${hrs}h ago`;
	const days = Math.round(hrs / 24);
	return days < 7 ? `${days}d ago` : formatShortDate(iso);
}

export function formatInterval(minutes: number | null | undefined): string {
	if (!minutes || minutes <= 0) return "—";
	if (minutes < 60) return `${minutes}m`;
	if (minutes % 1440 === 0) return `${minutes / 1440}d`;
	const h = Math.floor(minutes / 60);
	const m = minutes % 60;
	return m ? `${h}h ${m}m` : `${h}h`;
}

export function formatPercent(value: number | null | undefined, signed = false): string {
	if (value == null || Number.isNaN(value)) return "—";
	return `${signed && value > 0 ? "+" : ""}${value.toFixed(1)}%`;
}

export function hostOf(url: string): string {
	try {
		return new URL(url).hostname.replace(/^www\./, "");
	} catch {
		return url;
	}
}

export function splitTags(tags: string | null | undefined): string[] {
	if (!tags) return [];
	return Array.from(
		new Set(
			tags
				.split(",")
				.map((s) => s.trim())
				.filter(Boolean),
		),
	);
}

export function dealLabel(deal: "lowest_seen" | "lowest_90d" | null | undefined): string | null {
	return deal === "lowest_seen" ? "All-time low" : deal === "lowest_90d" ? "90-day low" : null;
}

export function extractionMethodTier(
	method: string | null | undefined,
): "HTTP" | "DOM" | "Vision" | "Manual" | null {
	if (!method) return null;
	if (["json_ld", "opengraph", "microdata", "selector"].includes(method)) return "HTTP";
	if (method.startsWith("dom_")) return "DOM";
	if (method.startsWith("vision")) return "Vision";
	return method === "manual" || method === "import" ? "Manual" : null;
}

export const extractionMethodLabel = (method: string | null | undefined): string | null =>
	method ? (METHOD_LABELS[method] ?? method) : null;

export function extractSharedUrl(params: URLSearchParams): { url: string; title?: string } | null {
	const title = params.get("title")?.trim() || undefined;
	const raw =
		params.get("url")?.trim() ||
		(params.get("text") || "").match(/https?:\/\/[^\s<>"']+/i)?.[0]?.replace(/[.,);!?]+$/, "");
	if (!raw) return null;
	try {
		const parsed = new URL(raw);
		return parsed.protocol === "http:" || parsed.protocol === "https:"
			? { url: parsed.toString(), title }
			: null;
	} catch {
		return null;
	}
}

export function formatCostUsd(usd: number | null | undefined): string {
	if (!usd || Number.isNaN(usd) || usd <= 0) return "$0.00";
	return usd < 0.01 ? `$${usd.toFixed(4)}` : `$${usd.toFixed(2)}`;
}

export function formatTokens(n: number | null | undefined): string {
	if (!n || Number.isNaN(n)) return "0";
	if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
	return n >= 1_000 ? `${(n / 1_000).toFixed(1)}k` : String(Math.round(n));
}

export function convertFx(
	amount: number,
	from: string,
	to: string,
	rates: Record<string, number>,
): number {
	const [src, dst] = [from.toUpperCase(), to.toUpperCase()];
	if (src === dst) return amount;
	const [srcRate, dstRate] = [rates[src], rates[dst]];
	return srcRate && dstRate ? Number(((amount * srcRate) / dstRate).toFixed(2)) : amount;
}

export const stageLabel = (stage?: string | null): string =>
	(stage && STAGE_LABELS[stage]) || "Checking…";
export const rangeDays = (range: string): number | undefined => RANGE_DAYS[range];
