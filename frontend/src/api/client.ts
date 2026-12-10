import type {
	AIStatsOut,
	AITest,
	AITestResult,
	Analytics,
	AppSettings,
	AuthStatusOut,
	BulkResult,
	FXRatesOut,
	HistoryBulk,
	HistoryPage,
	HistoryQueryParams,
	HistoryUpdate,
	ImportPayloadInput,
	ImportResult,
	ItemBulk,
	ItemInput,
	ItemOut,
	NotificationLogOut,
	ProductIn,
	ProductOut,
	ProfileInput,
	ProfileOut,
	TagOut,
} from "./types";

export class ApiError extends Error {
	status: number;
	constructor(status: number, message: string) {
		super(message);
		this.name = "ApiError";
		this.status = status;
	}
}

let unauthorizedHandler: (() => void) | null = null;
export function setUnauthorizedHandler(handler: (() => void) | null) {
	unauthorizedHandler = handler;
}

function formatErrorDetail(detail: unknown): string {
	if (typeof detail === "string") return detail;
	if (!Array.isArray(detail)) return "";
	return detail
		.map((entry) => {
			if (entry && typeof entry === "object" && "msg" in entry) {
				const item = entry as { loc?: unknown[]; msg: string };
				const loc = Array.isArray(item.loc)
					? item.loc.filter((part) => part !== "body").join(".")
					: "";
				return loc ? `${loc}: ${item.msg}` : item.msg;
			}
			return String(entry);
		})
		.join("; ");
}

async function request<T>(
	path: string,
	options: { method?: string; body?: unknown } = {},
): Promise<T> {
	let method = (options.method ?? "GET").toUpperCase();
	let url = path;
	if (method === "PUT" || method === "DELETE") {
		url = `${url}${url.includes("?") ? "&" : "?"}_method=${method}`;
		method = "POST";
	}

	const hasBody = options.body !== undefined;
	const response = await fetch(url, {
		method,
		headers: hasBody ? { "Content-Type": "application/json" } : undefined,
		body: hasBody ? JSON.stringify(options.body) : undefined,
		credentials: "same-origin",
	});

	if (!response.ok) {
		if (response.status === 401 && !path.startsWith("/api/auth/login")) unauthorizedHandler?.();
		let message = response.statusText || `HTTP ${response.status}`;
		try {
			const data = (await response.json()) as { detail?: unknown; error?: string };
			message = formatErrorDetail(data.detail) || data.error || message;
		} catch {
			// Ignore non-JSON error body.
		}
		throw new ApiError(response.status, message);
	}

	if (response.status === 204) return undefined as T;
	const text = await response.text();
	return text ? (JSON.parse(text) as T) : (undefined as T);
}

function qs(params: Record<string, unknown>): string {
	const search = new URLSearchParams();
	for (const [k, v] of Object.entries(params)) {
		if (v !== undefined && v !== null && v !== "") search.set(k, String(v));
	}
	const out = search.toString();
	return out ? `?${out}` : "";
}

const PROFILE_DEFAULTS = {
	notify_on_price_drop: true,
	notify_on_target_price: true,
	price_drop_threshold_percent: 10,
	notify_on_stock_change: true,
	notify_on_new_low: true,
	check_interval_minutes: 60,
	cooldown_minutes: 0,
	notify_on_error: false,
	attach_screenshot: false,
	is_default: false,
};

export const api = {
	authStatus: () => request<AuthStatusOut>("/api/auth/status"),
	login: (password: string) =>
		request<AuthStatusOut>("/api/auth/login", { method: "POST", body: { password } }),
	logout: () => request<void>("/api/auth/logout", { method: "POST" }),

	items: () => request<ItemOut[]>("/api/items"),
	createItem: (data: ItemInput) =>
		request<ItemOut>("/api/items", {
			method: "POST",
			body: { extraction_mode: "auto", is_active: true, ...data },
		}),
	updateItem: (id: number, data: ItemInput) =>
		request<ItemOut>(`/api/items/${id}`, {
			method: "PUT",
			body: { extraction_mode: "auto", is_active: true, ...data },
		}),
	deleteItem: (id: number) => request<void>(`/api/items/${id}`, { method: "DELETE" }),
	bulkItems: (data: ItemBulk) =>
		request<BulkResult>("/api/items/bulk", { method: "POST", body: data }),
	checkAll: () =>
		request<{ queued: number; recently_checked: number }>("/api/items/check-all", {
			method: "POST",
		}),
	checkItem: (id: number) =>
		request<{ queued: boolean }>(`/api/items/${id}/check`, { method: "POST" }),
	analytics: (id: number, days?: number, stdDevThreshold?: number) =>
		request<Analytics>(
			`/api/items/${id}/analytics${qs({ days, std_dev_threshold: stdDevThreshold })}`,
		),

	history: (id: number, params: HistoryQueryParams = {}) =>
		request<HistoryPage>(`/api/items/${id}/history${qs({ ...params })}`),
	bulkHistory: (id: number, data: HistoryBulk) =>
		request<BulkResult>(`/api/items/${id}/history/bulk`, { method: "POST", body: data }),
	updateHistory: (recordId: number, data: HistoryUpdate) =>
		request<{ ok: boolean }>(`/api/history/${recordId}`, { method: "PUT", body: data }),
	deleteHistory: (recordId: number) =>
		request<void>(`/api/history/${recordId}`, { method: "DELETE" }),

	products: () => request<ProductOut[]>("/api/products"),
	createProduct: (data: ProductIn) =>
		request<ProductOut>("/api/products", { method: "POST", body: data }),
	updateProduct: (id: number, data: ProductIn) =>
		request<ProductOut>(`/api/products/${id}`, { method: "PUT", body: data }),
	deleteProduct: (id: number) => request<void>(`/api/products/${id}`, { method: "DELETE" }),
	tags: () => request<TagOut[]>("/api/tags"),

	settings: () => request<AppSettings>("/api/settings"),
	updateSettings: (changes: Partial<AppSettings>) =>
		request<AppSettings>("/api/settings", { method: "PUT", body: changes }),
	testAI: (data: AITest) =>
		request<AITestResult>("/api/settings/test-ai", { method: "POST", body: data }),
	refreshForecasts: () =>
		request<{ started: boolean }>("/api/forecasts/refresh", { method: "POST" }),
	fxRates: () => request<FXRatesOut>("/api/fx-rates"),
	aiStats: () => request<AIStatsOut>("/api/stats/ai"),
	notifications: (limit = 50, itemId?: number) =>
		request<NotificationLogOut[]>(`/api/notifications${qs({ limit, item_id: itemId })}`),
	importData: (payload: ImportPayloadInput) =>
		request<ImportResult>("/api/import", {
			method: "POST",
			body: { items: payload.items ?? [], csv: payload.csv ?? null },
		}),
	exportUrl: (format: "json" | "csv" = "json") => `/api/export?format=${format}`,

	profiles: () => request<ProfileOut[]>("/api/notification-profiles"),
	createProfile: (data: ProfileInput) =>
		request<ProfileOut>("/api/notification-profiles", {
			method: "POST",
			body: { ...PROFILE_DEFAULTS, ...data },
		}),
	updateProfile: (id: number, data: ProfileInput) =>
		request<ProfileOut>(`/api/notification-profiles/${id}`, {
			method: "PUT",
			body: { ...PROFILE_DEFAULTS, ...data },
		}),
	deleteProfile: (id: number) =>
		request<void>(`/api/notification-profiles/${id}`, { method: "DELETE" }),
	testProfile: (appriseUrl: string) =>
		request<void>("/api/notification-profiles/test", {
			method: "POST",
			body: { apprise_url: appriseUrl },
		}),
	testSavedProfile: (id: number) =>
		request<void>(`/api/notification-profiles/${id}/test`, { method: "POST" }),
};
