import type { ImportItemIn, ItemIn, ItemOut, ProfileIn } from "./schema";

export type {
	AIModelStats,
	AIStatsOut,
	AITest,
	AITestResult,
	Analytics,
	Annotation,
	AuthStatusOut,
	BulkResult,
	ChartPoint,
	ForecastPoint,
	FXRatesOut,
	HistoryBulk,
	HistoryFilters,
	HistoryOut,
	HistoryPage,
	HistoryUpdate,
	ImportItemIn,
	ImportPayload,
	ImportResult,
	ItemBulk,
	ItemIn,
	ItemOut,
	NotificationLogOut,
	ProductIn,
	ProductOut,
	ProfileIn,
	ProfileOut,
	SaleInsights,
	Stats,
	TagOut,
} from "./schema";

export type ExtractionMode = "auto" | "http" | "browser" | "vision";
export type CheckStage = "fetching" | "rendering" | "extracting" | string;
export type AIProvider = "ollama" | "openai" | "anthropic" | "gemini" | "openrouter";
export type ReasoningEffort = "low" | "medium" | "high";

export type ItemInput = Omit<ItemIn, "extraction_mode" | "is_active"> &
	Partial<Pick<ItemIn, "extraction_mode" | "is_active">>;
export type ProfileInput = Pick<ProfileIn, "name" | "apprise_url"> & Partial<ProfileIn>;
export type ImportPayloadInput = { items?: ImportItemIn[]; csv?: string | null };
export interface HistoryQueryParams extends Partial<import("./schema").HistoryFilters> {
	page?: number;
	size?: number;
}

export interface AppSettings {
	ai_provider: AIProvider;
	ai_model: string;
	ai_api_key: string;
	ai_api_base: string;
	ai_temperature: number;
	ai_max_tokens: number;
	ai_timeout: number;
	ai_thinking: boolean;
	ai_reasoning_effort: ReasoningEffort;
	confidence_threshold_price: number;
	confidence_threshold_stock: number;
	price_outlier_threshold_enabled: boolean;
	price_outlier_threshold_percent: number;
	price_min_floor: number;
	price_max_ceiling: number;
	max_consecutive_failures: number;
	skip_unchanged_pages: boolean;
	smart_scroll_enabled: boolean;
	smart_scroll_pixels: number;
	text_context_enabled: boolean;
	text_context_length: number;
	scraper_timeout: number;
	refresh_interval_minutes: number;
	forecasting_interval_hours: number;
}

export function itemToInput(item: ItemOut, overrides: Partial<ItemIn> = {}): ItemIn {
	return {
		url: item.url,
		name: item.name,
		currency: item.currency,
		selector: item.selector,
		target_price: item.target_price,
		check_interval_minutes: item.check_interval_minutes,
		tags: item.tags,
		description: item.description,
		custom_prompt: item.custom_prompt,
		notification_profile_id: item.notification_profile_id,
		product_id: item.product_id ?? null,
		extraction_mode: item.extraction_mode ?? "auto",
		crop_box: item.crop_box ?? null,
		current_price: item.current_price,
		in_stock: item.in_stock,
		is_active: item.is_active,
		...overrides,
	};
}
