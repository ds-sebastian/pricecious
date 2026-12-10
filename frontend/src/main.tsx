import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Toaster } from "sonner";
import { setUnauthorizedHandler } from "./api/client";
import { EventStreamProvider } from "./api/events";
import { useAuthStatus } from "./api/queries";
import { AuthGate } from "./components/AuthGate";
import { Layout } from "./components/Layout";
import { Skeleton } from "./components/ui";
import "./index.css";
import { Items } from "./pages/Items";

const ItemDetail = lazy(() =>
	import("./pages/ItemDetail").then((m) => ({ default: m.ItemDetail })),
);
const Compare = lazy(() => import("./pages/Compare").then((m) => ({ default: m.Compare })));
const Settings = lazy(() => import("./pages/Settings").then((m) => ({ default: m.Settings })));

const queryClient = new QueryClient({
	defaultOptions: { queries: { staleTime: 10_000, refetchOnWindowFocus: false } },
});

setUnauthorizedHandler(() => {
	void queryClient.invalidateQueries({ queryKey: ["auth"] });
});

function RouteFallback() {
	return (
		<div className="space-y-4">
			<Skeleton className="h-32" />
			<Skeleton className="h-64" />
		</div>
	);
}

function AppShell() {
	const { data: auth } = useAuthStatus();
	return (
		<AuthGate>
			<EventStreamProvider enabled={!auth?.enabled || auth.authenticated}>
				<BrowserRouter>
					<Layout>
						<Suspense fallback={<RouteFallback />}>
							<Routes>
								<Route path="/" element={<Items />} />
								<Route path="/items/:id" element={<ItemDetail />} />
								<Route path="/compare" element={<Compare />} />
								<Route path="/settings" element={<Settings />} />
								<Route path="*" element={<Navigate to="/" replace />} />
							</Routes>
						</Suspense>
					</Layout>
				</BrowserRouter>
			</EventStreamProvider>
		</AuthGate>
	);
}

const rootEl = document.getElementById("root");
if (rootEl) {
	createRoot(rootEl).render(
		<StrictMode>
			<QueryClientProvider client={queryClient}>
				<AppShell />
				<Toaster richColors position="bottom-right" />
			</QueryClientProvider>
		</StrictMode>,
	);
}
