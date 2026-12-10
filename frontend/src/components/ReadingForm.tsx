import { type FormEvent, useEffect, useState } from "react";
import type { HistoryOut, HistoryUpdate } from "../api/types";
import { formatDate } from "../format";
import { Button, Dialog, Field, Input, Select } from "./ui";

interface ReadingFormProps {
	open: boolean;
	onClose: () => void;
	onSubmit: (data: HistoryUpdate) => Promise<void> | void;
	record?: HistoryOut | null;
	bulkCount?: number;
	busy?: boolean;
	error?: string | null;
}

export function ReadingForm({
	open,
	onClose,
	onSubmit,
	record = null,
	bulkCount = 0,
	busy = false,
	error = null,
}: ReadingFormProps) {
	const bulk = bulkCount > 0;
	const [price, setPrice] = useState("");
	const [stock, setStock] = useState<"" | "unknown" | "true" | "false">("");

	useEffect(() => {
		if (!open) return;
		if (record && !bulk) {
			setPrice(String(record.price));
			setStock(record.in_stock === true ? "true" : record.in_stock === false ? "false" : "unknown");
		} else {
			setPrice("");
			setStock(bulk ? "" : "unknown");
		}
	}, [open, record, bulk]);

	const trimmedPrice = price.trim();
	const empty = bulk ? !trimmedPrice && stock === "" : !trimmedPrice;

	async function handleSubmit(event: FormEvent) {
		event.preventDefault();
		if (empty) return;
		const payload: HistoryUpdate = {};
		if (trimmedPrice) {
			payload.price = Number(trimmedPrice);
		}
		if (!bulk || stock !== "") {
			payload.in_stock = stock === "true" ? true : stock === "false" ? false : null;
		}
		await onSubmit(payload);
	}

	return (
		<Dialog
			open={open}
			onClose={onClose}
			title={bulk ? `Edit ${bulkCount} readings` : "Edit price reading"}
			description={!bulk && record ? `Recorded ${formatDate(record.timestamp)}` : undefined}
		>
			<form onSubmit={handleSubmit} className="space-y-4">
				<div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
					<Field label={bulk ? "Price (optional)" : "Price"}>
						<Input
							type="number"
							min="0"
							step="any"
							required={!bulk}
							placeholder={bulk ? "Leave unchanged" : "0.00"}
							value={price}
							onChange={(event) => setPrice(event.target.value)}
						/>
					</Field>

					<Field label="Stock status">
						<Select
							value={stock}
							onChange={(event) =>
								setStock(event.target.value as "" | "unknown" | "true" | "false")
							}
						>
							{bulk && <option value="">Leave as is</option>}
							<option value="unknown">Unknown</option>
							<option value="true">In stock</option>
							<option value="false">Out of stock</option>
						</Select>
					</Field>
				</div>

				<p className="text-xs text-muted">
					Corrected readings count as confirmed, so &quot;lowest price&quot; deals and alerts use
					them even if the AI was unsure.
				</p>

				{error && <p className="text-xs text-rose-600 dark:text-rose-400">{error}</p>}

				<div className="flex justify-end gap-2">
					<Button onClick={onClose}>Cancel</Button>
					<Button type="submit" variant="primary" busy={busy} disabled={empty}>
						Save
					</Button>
				</div>
			</form>
		</Dialog>
	);
}
