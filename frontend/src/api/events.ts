import { useQueryClient } from "@tanstack/react-query";
import {
	createContext,
	createElement,
	type ReactNode,
	useContext,
	useEffect,
	useState,
} from "react";
import type { CheckStage } from "./types";

interface EventStreamState {
	connected: boolean;
	stages: Record<number, CheckStage>;
}

const EventStreamContext = createContext<EventStreamState>({
	connected: false,
	stages: {},
});

export function EventStreamProvider({
	enabled = true,
	children,
}: {
	enabled?: boolean;
	children: ReactNode;
}) {
	const queryClient = useQueryClient();
	const [connected, setConnected] = useState(false);
	const [stages, setStages] = useState<Record<number, CheckStage>>({});

	useEffect(() => {
		if (!enabled || typeof EventSource === "undefined") {
			setConnected(false);
			return;
		}

		const source = new EventSource("/api/events");

		const onConnected = () => setConnected(true);

		const onChecking = (event: MessageEvent<string>) => {
			try {
				const data = JSON.parse(event.data) as { id?: number; stage?: string };
				if (typeof data.id === "number" && data.stage) {
					const id = data.id;
					const stage = data.stage;
					setStages((prev) => ({ ...prev, [id]: stage }));
				}
			} catch {
				// Ignore malformed SSE payload.
			}
		};

		const invalidateItems = (id?: number, ids?: number[]) => {
			const clearIds = new Set<number>();
			if (typeof id === "number") clearIds.add(id);
			if (Array.isArray(ids)) {
				for (const entry of ids) clearIds.add(entry);
			}
			if (clearIds.size > 0) {
				setStages((prev) => {
					const next = { ...prev };
					for (const key of clearIds) {
						delete next[key];
					}
					return next;
				});
			}
			void queryClient.invalidateQueries({ queryKey: ["items"] });
			void queryClient.invalidateQueries({ queryKey: ["products"] });
			void queryClient.invalidateQueries({ queryKey: ["tags"] });
			void queryClient.invalidateQueries({ queryKey: ["ai-stats"] });
			void queryClient.invalidateQueries({ queryKey: ["notifications"] });
			if (typeof id === "number") {
				void queryClient.invalidateQueries({
					queryKey: ["item-analytics", id],
				});
				void queryClient.invalidateQueries({ queryKey: ["item-history", id] });
			} else {
				void queryClient.invalidateQueries({ queryKey: ["item-analytics"] });
				void queryClient.invalidateQueries({ queryKey: ["item-history"] });
			}
		};

		const onUpdated = (event: MessageEvent<string>) => {
			try {
				const data = JSON.parse(event.data) as { id?: number; ids?: number[] };
				invalidateItems(data.id, data.ids);
			} catch {
				invalidateItems();
			}
		};

		const onCreatedOrDeleted = (event: MessageEvent<string>) => {
			try {
				const data = JSON.parse(event.data) as { id?: number };
				invalidateItems(data.id);
			} catch {
				invalidateItems();
			}
		};

		const onError = () => {
			setConnected(false);
		};

		source.addEventListener("connected", onConnected as EventListener);
		source.addEventListener("item.checking", onChecking as EventListener);
		source.addEventListener("item.updated", onUpdated as EventListener);
		source.addEventListener("item.created", onCreatedOrDeleted as EventListener);
		source.addEventListener("item.deleted", onCreatedOrDeleted as EventListener);
		source.addEventListener("error", onError);

		return () => {
			setConnected(false);
			source.close();
		};
	}, [enabled, queryClient]);

	return createElement(EventStreamContext.Provider, { value: { connected, stages } }, children);
}

export function useCheckStages(): Record<number, CheckStage> {
	return useContext(EventStreamContext).stages;
}

export function useEventStreamConnected(): boolean {
	return useContext(EventStreamContext).connected;
}
