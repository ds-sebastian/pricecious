import { Crop, ExternalLink, Trash2 } from "lucide-react";
import { type PointerEvent as ReactPointerEvent, useEffect, useRef, useState } from "react";
import { Button, Dialog } from "./ui";

interface NormalizedBox {
	x: number;
	y: number;
	w: number;
	h: number;
}

function parseCropBox(raw?: string | null): NormalizedBox | null {
	if (!raw) return null;
	const parts = raw.split(",").map((s) => Number.parseFloat(s.trim()));
	if (parts.length !== 4 || parts.some(Number.isNaN)) return null;
	const [x, y, w, h] = parts;
	return w > 0 && h > 0 ? { x, y, w, h } : null;
}

function serializeCropBox(box: NormalizedBox): string {
	const x = Math.max(0, Math.min(0.98, box.x));
	const y = Math.max(0, Math.min(0.98, box.y));
	const w = Math.max(0.02, Math.min(1 - x, box.w));
	const h = Math.max(0.02, Math.min(1 - y, box.h));
	return [x, y, w, h].map((n) => n.toFixed(4)).join(",");
}

export function ScreenshotDialog({
	open,
	onClose,
	url,
	title = "Page screenshot",
	subtitle,
	cropBox,
	onSaveCrop,
}: {
	open: boolean;
	onClose: () => void;
	url: string | null;
	title?: string;
	subtitle?: string;
	cropBox?: string | null;
	onSaveCrop?: (nextCropBox: string | null) => Promise<void> | void;
}) {
	const containerRef = useRef<HTMLDivElement>(null);
	const [selecting, setSelecting] = useState(false);
	const [saving, setSaving] = useState(false);
	const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null);
	const [draftBox, setDraftBox] = useState<NormalizedBox | null>(null);

	useEffect(() => {
		if (!open) {
			setSelecting(false);
			setDragStart(null);
			setDraftBox(null);
		}
	}, [open]);

	if (!url) return null;
	const activeBox = draftBox ?? parseCropBox(cropBox);

	const pointFromEvent = (e: ReactPointerEvent<HTMLDivElement>) => {
		const rect = containerRef.current?.getBoundingClientRect();
		if (!rect?.width || !rect.height) return { x: 0, y: 0 };
		return {
			x: Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
			y: Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height)),
		};
	};

	const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
		if (!selecting) return;
		e.preventDefault();
		e.currentTarget.setPointerCapture(e.pointerId);
		const pt = pointFromEvent(e);
		setDragStart(pt);
		setDraftBox({ ...pt, w: 0, h: 0 });
	};

	const onPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
		if (!selecting || !dragStart) return;
		const cur = pointFromEvent(e);
		setDraftBox({
			x: Math.min(dragStart.x, cur.x),
			y: Math.min(dragStart.y, cur.y),
			w: Math.abs(cur.x - dragStart.x),
			h: Math.abs(cur.y - dragStart.y),
		});
	};

	const onPointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
		if (!selecting || !dragStart) return;
		if (e.currentTarget.hasPointerCapture(e.pointerId))
			e.currentTarget.releasePointerCapture(e.pointerId);
		setDragStart(null);
		if (draftBox && (draftBox.w < 0.02 || draftBox.h < 0.02)) setDraftBox(null);
	};

	const saveCrop = async (next: string | null) => {
		if (!onSaveCrop) return;
		setSaving(true);
		try {
			await onSaveCrop(next);
			setSelecting(false);
			setDraftBox(null);
		} finally {
			setSaving(false);
		}
	};

	return (
		<Dialog open={open} onClose={onClose} title={title} description={subtitle} maxWidth="max-w-4xl">
			<div className="space-y-3">
				{onSaveCrop && (
					<div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-bg p-2.5 text-xs">
						<span className="text-muted">
							{selecting
								? "Drag a rectangle around the price and stock info to focus AI vision."
								: cropBox
									? "A price region crop box is active for Vision AI checks."
									: "Optionally select the price region to send smaller crops to Vision AI."}
						</span>
						<div className="flex items-center gap-2">
							{selecting ? (
								<>
									<Button
										size="sm"
										onClick={() => {
											setSelecting(false);
											setDraftBox(null);
											setDragStart(null);
										}}
									>
										Cancel
									</Button>
									<Button
										size="sm"
										variant="primary"
										busy={saving}
										disabled={!draftBox || draftBox.w < 0.02 || draftBox.h < 0.02}
										onClick={() => draftBox && saveCrop(serializeCropBox(draftBox))}
									>
										Save region
									</Button>
								</>
							) : (
								<>
									<Button size="sm" onClick={() => setSelecting(true)}>
										<Crop className="size-3.5" />
										{cropBox ? "Change region" : "Select price region"}
									</Button>
									{cropBox && (
										<Button size="sm" busy={saving} onClick={() => saveCrop(null)}>
											<Trash2 className="size-3.5" />
											Clear
										</Button>
									)}
								</>
							)}
						</div>
					</div>
				)}

				<div className="flex justify-center overflow-auto rounded-xl border border-border bg-bg p-2">
					<div
						ref={containerRef}
						onPointerDown={onPointerDown}
						onPointerMove={onPointerMove}
						onPointerUp={onPointerUp}
						className={`relative inline-block max-w-full ${selecting ? "cursor-crosshair select-none touch-none" : ""}`}
					>
						<img
							src={url}
							alt={title}
							draggable={false}
							className="max-h-[70vh] w-auto rounded-lg object-contain block"
						/>
						{activeBox && activeBox.w > 0 && activeBox.h > 0 && (
							<section
								aria-label="Selected price region"
								className="pointer-events-none absolute border-2 border-accent bg-accent/15 rounded-sm shadow-sm"
								style={{
									left: `${activeBox.x * 100}%`,
									top: `${activeBox.y * 100}%`,
									width: `${activeBox.w * 100}%`,
									height: `${activeBox.h * 100}%`,
								}}
							/>
						)}
					</div>
				</div>

				<div className="flex justify-end">
					<a
						href={url}
						target="_blank"
						rel="noreferrer"
						className="inline-flex items-center gap-1.5 text-xs text-muted hover:text-fg"
					>
						Open image in new tab
						<ExternalLink className="size-3.5" />
					</a>
				</div>
			</div>
		</Dialog>
	);
}
