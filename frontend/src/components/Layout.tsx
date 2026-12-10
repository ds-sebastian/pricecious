import { useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { LogOut, Moon, Sun } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { api } from "../api/client";
import { useEventStreamConnected } from "../api/events";
import { useAuthStatus } from "../api/queries";
import { IconButton } from "./ui";

const NAV_LINKS = [
	{ to: "/", label: "Items" },
	{ to: "/compare", label: "Compare" },
	{ to: "/settings", label: "Settings" },
];

export function Layout({ children }: { children: ReactNode }) {
	const { pathname } = useLocation();
	const queryClient = useQueryClient();
	const { data: auth } = useAuthStatus();
	const sseConnected = useEventStreamConnected();
	const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));

	useEffect(() => {
		document.documentElement.classList.toggle("dark", dark);
		try {
			localStorage.setItem("theme", dark ? "dark" : "light");
		} catch {
			// Ignore storage access errors in restricted environments.
		}
	}, [dark]);

	async function handleLogout() {
		await api.logout();
		await queryClient.invalidateQueries({ queryKey: ["auth"] });
	}

	return (
		<div className="min-h-screen bg-bg text-fg flex flex-col">
			<header className="sticky top-0 z-30 border-b border-border bg-surface/90 backdrop-blur-md">
				<div className="mx-auto max-w-7xl px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
					<div className="flex items-center gap-6">
						<Link to="/" className="flex items-center gap-2 font-semibold text-fg">
							<img src="/logo.png" alt="" className="size-6 rounded-md" />
							<span>Pricecious</span>
						</Link>
						<nav className="flex items-center gap-1" aria-label="Main navigation">
							{NAV_LINKS.map((link) => {
								const active =
									link.to === "/"
										? pathname === "/" || pathname.startsWith("/items/")
										: pathname.startsWith(link.to);
								return (
									<Link
										key={link.to}
										to={link.to}
										className={clsx(
											"rounded-lg px-3 py-1.5 text-sm font-medium transition-colors",
											active ? "bg-subtle text-fg" : "text-muted hover:text-fg hover:bg-subtle/60",
										)}
									>
										{link.label}
									</Link>
								);
							})}
						</nav>
					</div>

					<div className="flex items-center gap-2">
						<span
							className="hidden sm:inline-flex items-center gap-1.5 text-xs text-muted px-2"
							title={
								sseConnected
									? "Live updates connected via Server-Sent Events"
									: "Live updates reconnecting"
							}
						>
							<span
								className={clsx(
									"size-2 rounded-full",
									sseConnected ? "bg-emerald-500" : "bg-amber-500/70",
								)}
							/>
							{sseConnected ? "Live" : "Polling"}
						</span>

						<IconButton
							aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
							title={dark ? "Light theme" : "Dark theme"}
							onClick={() => setDark((prev) => !prev)}
						>
							{dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
						</IconButton>

						{auth?.enabled && auth.password_login && auth.authenticated && (
							<IconButton aria-label="Sign out" title="Sign out" onClick={handleLogout}>
								<LogOut className="size-4" />
							</IconButton>
						)}
					</div>
				</div>
			</header>

			<main className="flex-1 mx-auto w-full max-w-7xl px-4 sm:px-6 py-6">{children}</main>
		</div>
	);
}
