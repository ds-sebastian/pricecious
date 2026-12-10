import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { ItemOut } from "../api/types";
import { ItemCard } from "../components/ItemCard";

const SAMPLE_ITEM: ItemOut = {
	id: 1,
	url: "https://shop.example.com/headphones",
	name: "Studio Headphones",
	currency: "USD",
	selector: null,
	target_price: 180,
	check_interval_minutes: 60,
	tags: "audio, studio",
	description: null,
	custom_prompt: null,
	notification_profile_id: null,
	product_id: null,
	extraction_mode: "auto",
	last_extraction_method: "json_ld",
	crop_box: null,
	current_price: 199.99,
	current_price_confidence: 1,
	price_high: null,
	regular_price: 249.99,
	promotion: null,
	in_stock: true,
	in_stock_confidence: 1,
	is_active: true,
	is_refreshing: false,
	last_checked: new Date().toISOString(),
	last_error: null,
	error_type: null,
	consecutive_failures: 0,
	interval: 60,
	next_check: null,
	screenshot_url: "/screenshots/1.webp?v=1",
	thumbnail_url: "/screenshots/1_thumb.webp?v=1",
	deal: "lowest_seen",
	sparkline: [249.99, 219.99, 199.99],
	ai_calls: 1,
	ai_skips: 3,
	ai_input_tokens: 100,
	ai_output_tokens: 20,
	ai_cost_usd: 0.001,
};

describe("ItemCard", () => {
	it("renders price, deal badge, sparkline, HTTP tier, and SSE stage", async () => {
		const user = userEvent.setup();
		const onCheck = vi.fn();
		const onToggleActive = vi.fn();
		const onToggleSelect = vi.fn();

		render(
			<MemoryRouter>
				<ItemCard
					item={SAMPLE_ITEM}
					stage="extracting"
					selectable
					selected={false}
					onToggleSelect={onToggleSelect}
					onCheck={onCheck}
					onToggleActive={onToggleActive}
				/>
			</MemoryRouter>,
		);

		expect(screen.getByText("Studio Headphones")).toBeInTheDocument();
		expect(screen.getByText("All-time low")).toBeInTheDocument();
		expect(screen.getByText("Reading price…")).toBeInTheDocument();
		expect(screen.getByText("HTTP")).toBeInTheDocument();
		expect(screen.getByRole("img", { name: "Price trend sparkline" })).toBeInTheDocument();

		await user.click(screen.getByLabelText("Select Studio Headphones"));
		expect(onToggleSelect).toHaveBeenCalledWith(1);

		await user.click(screen.getByLabelText("Pause checks"));
		expect(onToggleActive).toHaveBeenCalledWith(SAMPLE_ITEM);
	});
});
