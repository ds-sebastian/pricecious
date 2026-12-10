import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Sparkline } from "../components/Sparkline";

describe("Sparkline", () => {
	it("renders nothing when fewer than 2 points exist", () => {
		const { container } = render(<Sparkline points={[42]} />);
		expect(container.firstChild).toBeNull();
	});

	it("renders green SVG polyline on price drop and rose on increase", () => {
		const { rerender } = render(<Sparkline points={[100, 95, 80]} />);
		const svgDrop = screen.getByRole("img", { name: "Price trend sparkline" });
		expect(svgDrop).toHaveClass("text-emerald-500");
		expect(svgDrop.querySelector("polyline")).not.toBeNull();

		rerender(<Sparkline points={[80, 90, 110]} />);
		const svgRise = screen.getByRole("img", { name: "Price trend sparkline" });
		expect(svgRise).toHaveClass("text-rose-500");
	});
});
