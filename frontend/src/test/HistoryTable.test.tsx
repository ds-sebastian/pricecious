import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { HistoryPage } from "../api/types";
import { HistoryTable } from "../components/HistoryTable";

function renderTable(onPreviewScreenshot = vi.fn()) {
	const client = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	return render(
		<QueryClientProvider client={client}>
			<HistoryTable itemId={5} currency="USD" onPreviewScreenshot={onPreviewScreenshot} />
		</QueryClientProvider>,
	);
}

describe("HistoryTable", () => {
	beforeEach(() => {
		vi.restoreAllMocks();
	});

	it("renders method badges, triggers screenshot preview, and clamps pagination safely", async () => {
		const user = userEvent.setup();
		const previewSpy = vi.fn();

		const page1Data: HistoryPage = {
			total: 30,
			page: 1,
			size: 25,
			items: [
				{
					id: 101,
					timestamp: "2026-01-05T10:00:00Z",
					price: 89.5,
					price_confidence: 1,
					price_high: null,
					regular_price: null,
					promotion: null,
					in_stock: true,
					in_stock_confidence: 1,
					extraction_method: "json_ld",
					screenshot_url: "/screenshots/history/5_1.webp",
				},
			],
		};

		const page2Data: HistoryPage = {
			total: 30,
			page: 2,
			size: 25,
			items: [
				{
					id: 102,
					timestamp: "2026-01-01T10:00:00Z",
					price: 95,
					price_confidence: 0.4,
					price_high: null,
					regular_price: null,
					promotion: null,
					in_stock: false,
					in_stock_confidence: 0.9,
					extraction_method: "vision",
					screenshot_url: null,
				},
			],
		};

		vi.spyOn(api, "history").mockImplementation(async (_id, params) => {
			if (params?.stock === "out") {
				return {
					total: 1,
					page: 1,
					size: 25,
					items: page2Data.items,
				};
			}
			return params?.page === 2 ? page2Data : page1Data;
		});

		renderTable(previewSpy);

		expect(await screen.findByText("JSON-LD (HTTP)")).toBeInTheDocument();
		await user.click(screen.getByLabelText("View screenshot for reading 101"));
		expect(previewSpy).toHaveBeenCalledWith(
			"/screenshots/history/5_1.webp",
			expect.stringContaining("Captured"),
		);

		// Move to page 2, then apply a filter whose total shrinks to 1.
		await user.click(screen.getByRole("button", { name: "Next" }));
		expect(await screen.findByText("Vision AI")).toBeInTheDocument();

		await user.selectOptions(screen.getByLabelText("Filter stock status"), "out");
		await waitFor(() => {
			expect(screen.getByText("1 reading recorded")).toBeInTheDocument();
		});
		expect(screen.getByText("Vision AI")).toBeInTheDocument();
	});
});
