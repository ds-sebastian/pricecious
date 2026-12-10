import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { AuthGate } from "../components/AuthGate";

function renderGate() {
	const client = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	return render(
		<QueryClientProvider client={client}>
			<AuthGate>
				<div>Dashboard Content</div>
			</AuthGate>
		</QueryClientProvider>,
	);
}

describe("AuthGate", () => {
	beforeEach(() => {
		vi.restoreAllMocks();
	});

	it("renders children directly when auth is disabled", async () => {
		vi.spyOn(api, "authStatus").mockResolvedValue({
			enabled: false,
			authenticated: true,
			password_login: false,
			user: null,
		});

		renderGate();
		expect(await screen.findByText("Dashboard Content")).toBeInTheDocument();
	});

	it("prompts for password login and unlocks upon success", async () => {
		const user = userEvent.setup();
		const statusSpy = vi
			.spyOn(api, "authStatus")
			.mockResolvedValueOnce({
				enabled: true,
				authenticated: false,
				password_login: true,
				user: null,
			})
			.mockResolvedValueOnce({
				enabled: true,
				authenticated: true,
				password_login: true,
				user: "admin",
			});

		const loginSpy = vi.spyOn(api, "login").mockResolvedValue({
			enabled: true,
			authenticated: true,
			password_login: true,
			user: "admin",
		});

		renderGate();
		const input = await screen.findByPlaceholderText("Enter dashboard password");
		await user.type(input, "secret123");
		await user.click(screen.getByRole("button", { name: "Sign in" }));

		await waitFor(() => {
			expect(loginSpy).toHaveBeenCalledWith("secret123");
			expect(statusSpy).toHaveBeenCalledTimes(2);
		});
		expect(await screen.findByText("Dashboard Content")).toBeInTheDocument();
	});

	it("shows reverse-proxy notice when password login is disabled", async () => {
		vi.spyOn(api, "authStatus").mockResolvedValue({
			enabled: true,
			authenticated: false,
			password_login: false,
			user: null,
		});

		renderGate();
		expect(await screen.findByText("Authentication required")).toBeInTheDocument();
		expect(screen.getByText(/reverse proxy header/i)).toBeInTheDocument();
	});
});
