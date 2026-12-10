import { describe, expect, it } from "vitest";
import {
	convertFx,
	dealLabel,
	extractSharedUrl,
	formatCostUsd,
	formatMoney,
	formatTokens,
	splitTags,
	stageLabel,
} from "../format";

describe("format utilities", () => {
	it("formats currency values and falls back on nulls", () => {
		expect(formatMoney(null)).toBe("—");
		expect(formatMoney(49.99, "USD")).toContain("49.99");
	});

	it("extracts shared URLs from url or text query parameters", () => {
		expect(
			extractSharedUrl(new URLSearchParams("url=https://shop.example/p/1&title=Widget")),
		).toEqual({ url: "https://shop.example/p/1", title: "Widget" });

		expect(
			extractSharedUrl(
				new URLSearchParams("text=Check this deal: https://example.com/item?x=1.&title=Deal"),
			),
		).toEqual({ url: "https://example.com/item?x=1", title: "Deal" });

		expect(extractSharedUrl(new URLSearchParams("text=no url here"))).toBeNull();
	});

	it("converts currencies through USD base rates", () => {
		const rates = { USD: 1.0, EUR: 1.1, GBP: 1.25 };
		expect(convertFx(100, "USD", "USD", rates)).toBe(100);
		// 100 EUR = 110 USD = 88 GBP
		expect(convertFx(100, "EUR", "GBP", rates)).toBe(88);
		expect(convertFx(50, "XYZ", "USD", rates)).toBe(50);
	});

	it("formats AI cost, token counts, deals, tags, and SSE check stages", () => {
		expect(formatCostUsd(0)).toBe("$0.00");
		expect(formatCostUsd(0.00234)).toBe("$0.0023");
		expect(formatCostUsd(1.25)).toBe("$1.25");

		expect(formatTokens(450)).toBe("450");
		expect(formatTokens(1500)).toBe("1.5k");
		expect(formatTokens(2_400_000)).toBe("2.4M");

		expect(dealLabel("lowest_seen")).toBe("All-time low");
		expect(dealLabel("lowest_90d")).toBe("90-day low");
		expect(splitTags("gpu, nvidia, gpu, gaming")).toEqual(["gpu", "nvidia", "gaming"]);

		expect(stageLabel("fetching")).toBe("Fetching…");
		expect(stageLabel("rendering")).toBe("Rendering…");
		expect(stageLabel("extracting")).toBe("Reading price…");
	});
});
