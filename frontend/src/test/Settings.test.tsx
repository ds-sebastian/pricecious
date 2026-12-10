import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { Settings } from "../pages/Settings";

function renderSettings() {
	const client = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	return render(
		<QueryClientProvider client={client}>
			<Settings />
		</QueryClientProvider>,
	);
}

describe("Settings page", () => {
	beforeEach(() => {
		vi.restoreAllMocks();
		vi.spyOn(api, "settings").mockResolvedValue({
			ai_provider: "openai",
			ai_model: "gpt-4o-mini",
			ai_api_key: "********",
			ai_api_base: "",
			ai_temperature: 0.1,
			ai_max_tokens: 1000,
			ai_timeout: 30,
			ai_thinking: false,
			ai_reasoning_effort: "low",
			confidence_threshold_price: 0.5,
			confidence_threshold_stock: 0.5,
			price_outlier_threshold_enabled: false,
			price_outlier_threshold_percent: 500,
			price_min_floor: 0.01,
			price_max_ceiling: 100_000,
			max_consecutive_failures: 20,
			skip_unchanged_pages: true,
			smart_scroll_enabled: false,
			smart_scroll_pixels: 350,
			text_context_enabled: false,
			text_context_length: 5000,
			scraper_timeout: 90_000,
			refresh_interval_minutes: 60,
			forecasting_interval_hours: 24,
		});
		vi.spyOn(api, "items").mockResolvedValue([]);
		vi.spyOn(api, "aiStats").mockResolvedValue({
			total_calls: 12,
			total_skips: 40,
			http_fast_path: 25,
			input_tokens: 12_000,
			output_tokens: 600,
			total_cost_usd: 0.02,
			by_model: [
				{
					provider: "openai",
					model: "gpt-4o-mini",
					calls: 12,
					input_tokens: 12_000,
					output_tokens: 600,
					cost_usd: 0.02,
				},
			],
		});
		vi.spyOn(api, "profiles").mockResolvedValue([
			{
				id: 1,
				name: "Discord Alerts",
				apprise_url: "discord://****",
				notify_on_price_drop: true,
				notify_on_target_price: true,
				price_drop_threshold_percent: 10,
				notify_on_stock_change: true,
				notify_on_new_low: true,
				check_interval_minutes: 60,
				cooldown_minutes: 15,
				notify_on_error: false,
				notify_below_median_percent: 20,
				attach_screenshot: true,
				is_default: true,
			},
		]);
		vi.spyOn(api, "notifications").mockResolvedValue([
			{
				id: 9,
				item_id: 1,
				profile_id: 1,
				event_type: "price_drop",
				title: "Price drop: Keyboard",
				body: "Dropped 15%",
				status: "sent",
				error: null,
				attempts: 1,
				created_at: new Date().toISOString(),
			},
		]);
	});

	it("renders AI telemetry, notification profiles, delivery log, and backup controls", async () => {
		renderSettings();

		expect(await screen.findByText("Vision AI Model & Usage")).toBeInTheDocument();
		expect(await screen.findByText("$0.02")).toBeInTheDocument();
		expect(screen.getByText("12.0k / 600")).toBeInTheDocument();

		expect(await screen.findByText("Discord Alerts")).toBeInTheDocument();
		expect(screen.getByText("15m cooldown")).toBeInTheDocument();
		expect(screen.getByText("Default")).toBeInTheDocument();

		expect(await screen.findByText("Price drop: Keyboard")).toBeInTheDocument();
		expect(screen.getByText("Export JSON")).toBeInTheDocument();
		expect(screen.getByText("Atom Feed")).toBeInTheDocument();
	});
});
