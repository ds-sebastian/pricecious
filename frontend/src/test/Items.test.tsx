import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { ItemOut } from "../api/types";
import { Items } from "../pages/Items";

function makeItem(overrides: Partial<ItemOut> & { id: number; name: string }): ItemOut {
	return {
		url: `https://store${overrides.id}.example.com/p/${overrides.id}`,
		currency: "USD",
		selector: null,
		target_price: null,
		check_interval_minutes: 60,
		tags: "tech",
		description: null,
		custom_prompt: null,
		notification_profile_id: null,
		product_id: null,
		extraction_mode: "auto",
		last_extraction_method: "json_ld",
		crop_box: null,
		current_price: 100,
		current_price_confidence: 1,
		price_high: null,
		regular_price: null,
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
		screenshot_url: null,
		thumbnail_url: null,
		deal: null,
		sparkline: [110, 100],
		ai_calls: 0,
		ai_skips: 0,
		ai_input_tokens: 0,
		ai_output_tokens: 0,
		ai_cost_usd: 0,
		...overrides,
	};
}

function renderItems(initialEntry = "/") {
	const client = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	return render(
		<QueryClientProvider client={client}>
			<MemoryRouter initialEntries={[initialEntry]}>
				<Items />
			</MemoryRouter>
		</QueryClientProvider>,
	);
}

describe("Items page", () => {
	beforeEach(() => {
		vi.restoreAllMocks();
		vi.spyOn(api, "items").mockResolvedValue([
			makeItem({
				id: 1,
				name: "Alpha Keyboard",
				current_price: 120,
				tags: "keyboards",
			}),
			makeItem({ id: 2, name: "Beta Mouse", current_price: 60, tags: "mice" }),
		]);
		vi.spyOn(api, "products").mockResolvedValue([]);
		vi.spyOn(api, "tags").mockResolvedValue([
			{ name: "keyboards", count: 1 },
			{ name: "mice", count: 1 },
		]);
		vi.spyOn(api, "profiles").mockResolvedValue([]);
	});

	it("filters by search, switches between grid and table, and runs bulk actions", async () => {
		const user = userEvent.setup();
		const bulkSpy = vi.spyOn(api, "bulkItems").mockResolvedValue({ count: 1 });

		renderItems();

		expect(await screen.findByText("Alpha Keyboard")).toBeInTheDocument();
		expect(screen.getByText("Beta Mouse")).toBeInTheDocument();

		await user.type(screen.getByLabelText("Search items"), "Beta");
		expect(screen.queryByText("Alpha Keyboard")).not.toBeInTheDocument();
		expect(screen.getByText("Beta Mouse")).toBeInTheDocument();

		await user.clear(screen.getByLabelText("Search items"));
		await user.click(screen.getByLabelText("Table view"));
		expect(screen.getByRole("table")).toBeInTheDocument();

		await user.click(screen.getByLabelText("Select Alpha Keyboard"));
		expect(screen.getByText("1 selected")).toBeInTheDocument();
		await user.click(screen.getByRole("button", { name: "Pause" }));

		await waitFor(() => {
			expect(bulkSpy).toHaveBeenCalledWith({
				action: "pause",
				ids: [1],
			});
		});
	});

	it("prefills Add Item dialog from Web Share Target URL query params", async () => {
		renderItems("/?text=Check+this+https://shop.example/p&title=Gadget");

		expect(await screen.findByText("Track a new item")).toBeInTheDocument();
		expect(screen.getByPlaceholderText("https://store.example.com/product/...")).toHaveValue(
			"https://shop.example/p",
		);
		expect(screen.getByPlaceholderText("e.g. Sony WH-1000XM5")).toHaveValue("Gadget");
	});
});
