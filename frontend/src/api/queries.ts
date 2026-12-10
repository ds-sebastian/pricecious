import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import { useEventStreamConnected } from "./events";
import type {
	AppSettings,
	HistoryBulk,
	HistoryQueryParams,
	HistoryUpdate,
	ImportPayloadInput,
	ItemBulk,
	ItemInput,
	ProductIn,
	ProfileInput,
} from "./types";

export function useAuthStatus() {
	return useQuery({ queryKey: ["auth"], queryFn: api.authStatus, staleTime: 30_000, retry: false });
}

export function useItems(options: { enabled?: boolean } = {}) {
	const sseConnected = useEventStreamConnected();
	return useQuery({
		queryKey: ["items"],
		queryFn: api.items,
		enabled: options.enabled ?? true,
		refetchInterval: (query) => {
			const refreshing = query.state.data?.some((item) => item.is_refreshing);
			return !sseConnected ? (refreshing ? 2500 : 30_000) : refreshing ? 15_000 : false;
		},
	});
}

export const useProducts = (options: { enabled?: boolean } = {}) =>
	useQuery({ queryKey: ["products"], queryFn: api.products, enabled: options.enabled ?? true });

export const useTags = (options: { enabled?: boolean } = {}) =>
	useQuery({ queryKey: ["tags"], queryFn: api.tags, enabled: options.enabled ?? true });

export function useAnalytics(itemId: number, days?: number, stdDevThreshold?: number) {
	return useQuery({
		queryKey: ["item-analytics", itemId, days ?? "all", stdDevThreshold ?? null],
		queryFn: () => api.analytics(itemId, days, stdDevThreshold),
		enabled: Number.isFinite(itemId) && itemId > 0,
		placeholderData: keepPreviousData,
	});
}

export function useHistory(
	itemId: number,
	params: HistoryQueryParams,
	options: { enabled?: boolean } = {},
) {
	return useQuery({
		queryKey: ["item-history", itemId, params],
		queryFn: () => api.history(itemId, params),
		enabled: (options.enabled ?? true) && Number.isFinite(itemId) && itemId > 0,
		placeholderData: keepPreviousData,
	});
}

export const useSettings = () => useQuery({ queryKey: ["settings"], queryFn: api.settings });

export const useProfiles = (options: { enabled?: boolean } = {}) =>
	useQuery({ queryKey: ["profiles"], queryFn: api.profiles, enabled: options.enabled ?? true });

export const useNotifications = (limit = 50, itemId?: number) =>
	useQuery({
		queryKey: ["notifications", limit, itemId ?? null],
		queryFn: () => api.notifications(limit, itemId),
	});

export const useAIStats = () => useQuery({ queryKey: ["ai-stats"], queryFn: api.aiStats });

export const useFxRates = (options: { enabled?: boolean } = {}) =>
	useQuery({
		queryKey: ["fx-rates"],
		queryFn: api.fxRates,
		staleTime: 60 * 60 * 1000,
		enabled: options.enabled ?? true,
	});

function useInvalidator(...keys: readonly unknown[][]) {
	const qc = useQueryClient();
	return () => {
		for (const queryKey of keys) void qc.invalidateQueries({ queryKey });
	};
}

export function useItemMutations() {
	const qc = useQueryClient();
	const invalidateAll = useInvalidator(["items"], ["products"], ["tags"], ["ai-stats"]);
	return {
		createItem: useMutation({
			mutationFn: (data: ItemInput) => api.createItem(data),
			onSuccess: invalidateAll,
		}),
		updateItem: useMutation({
			mutationFn: ({ id, data }: { id: number; data: ItemInput }) => api.updateItem(id, data),
			onSuccess: (_res, { id }) => {
				invalidateAll();
				void qc.invalidateQueries({ queryKey: ["item-analytics", id] });
				void qc.invalidateQueries({ queryKey: ["item-history", id] });
			},
		}),
		deleteItem: useMutation({
			mutationFn: (id: number) => api.deleteItem(id),
			onSuccess: invalidateAll,
		}),
		bulkItems: useMutation({
			mutationFn: (data: ItemBulk) => api.bulkItems(data),
			onSuccess: invalidateAll,
		}),
		checkItem: useMutation({
			mutationFn: (id: number) => api.checkItem(id),
			onSuccess: invalidateAll,
		}),
		checkAll: useMutation({ mutationFn: () => api.checkAll(), onSuccess: invalidateAll }),
	};
}

export function useProductMutations() {
	const invalidate = useInvalidator(["products"], ["items"]);
	return {
		createProduct: useMutation({
			mutationFn: (data: ProductIn) => api.createProduct(data),
			onSuccess: invalidate,
		}),
		updateProduct: useMutation({
			mutationFn: ({ id, data }: { id: number; data: ProductIn }) => api.updateProduct(id, data),
			onSuccess: invalidate,
		}),
		deleteProduct: useMutation({
			mutationFn: (id: number) => api.deleteProduct(id),
			onSuccess: invalidate,
		}),
	};
}

export function useHistoryMutations(itemId: number) {
	const invalidate = useInvalidator(
		["items"],
		["item-history", itemId],
		["item-analytics", itemId],
	);
	return {
		updateHistory: useMutation({
			mutationFn: ({ recordId, data }: { recordId: number; data: HistoryUpdate }) =>
				api.updateHistory(recordId, data),
			onSuccess: invalidate,
		}),
		deleteHistory: useMutation({
			mutationFn: (recordId: number) => api.deleteHistory(recordId),
			onSuccess: invalidate,
		}),
		bulkHistory: useMutation({
			mutationFn: (data: HistoryBulk) => api.bulkHistory(itemId, data),
			onSuccess: invalidate,
		}),
	};
}

export function useSettingsMutations() {
	const qc = useQueryClient();
	const invalidateImported = useInvalidator(["items"], ["products"], ["tags"]);
	return {
		updateSettings: useMutation({
			mutationFn: (changes: Partial<AppSettings>) => api.updateSettings(changes),
			onSuccess: (updated) => {
				qc.setQueryData(["settings"], updated);
				void qc.invalidateQueries({ queryKey: ["items"] });
			},
		}),
		importData: useMutation({
			mutationFn: (payload: ImportPayloadInput) => api.importData(payload),
			onSuccess: invalidateImported,
		}),
	};
}

export function useProfileMutations() {
	const invalidate = useInvalidator(["profiles"], ["items"]);
	return {
		createProfile: useMutation({
			mutationFn: (data: ProfileInput) => api.createProfile(data),
			onSuccess: invalidate,
		}),
		updateProfile: useMutation({
			mutationFn: ({ id, data }: { id: number; data: ProfileInput }) => api.updateProfile(id, data),
			onSuccess: invalidate,
		}),
		deleteProfile: useMutation({
			mutationFn: (id: number) => api.deleteProfile(id),
			onSuccess: invalidate,
		}),
	};
}
