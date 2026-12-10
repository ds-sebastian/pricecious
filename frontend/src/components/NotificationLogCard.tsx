import { History } from "lucide-react";
import { useNotifications } from "../api/queries";
import { formatRelative } from "../format";
import { Badge, Card } from "./ui";

export function NotificationLogCard() {
	const { data: logs = [], isLoading } = useNotifications(30);

	return (
		<Card className="p-5 space-y-4">
			<div className="flex items-center gap-2.5">
				<div className="size-9 rounded-xl bg-accent/12 text-accent flex items-center justify-center">
					<History className="size-4" />
				</div>
				<div>
					<h2 className="text-base font-semibold text-fg">Notification Delivery Log</h2>
					<p className="text-xs text-muted">
						Recent alert attempts, statuses, and delivery diagnostics.
					</p>
				</div>
			</div>

			{isLoading ? (
				<div className="text-sm text-muted py-4">Loading delivery log…</div>
			) : logs.length === 0 ? (
				<div className="rounded-xl border border-dashed border-border p-6 text-center text-sm text-muted">
					No notifications delivered yet.
				</div>
			) : (
				<div className="overflow-x-auto">
					<table className="w-full text-sm text-left">
						<thead>
							<tr className="border-b border-border text-xs text-muted">
								<th className="py-2 pr-4 font-medium">When</th>
								<th className="py-2 pr-4 font-medium">Status</th>
								<th className="py-2 pr-4 font-medium">Event</th>
								<th className="py-2 pr-4 font-medium">Message</th>
								<th className="py-2 font-medium">Attempts</th>
							</tr>
						</thead>
						<tbody className="divide-y divide-border">
							{logs.map((entry) => (
								<tr key={entry.id}>
									<td className="py-2.5 pr-4 whitespace-nowrap text-xs text-muted">
										{formatRelative(entry.created_at)}
									</td>
									<td className="py-2.5 pr-4 whitespace-nowrap">
										<Badge
											tone={
												entry.status === "sent"
													? "success"
													: entry.status === "failed"
														? "danger"
														: "neutral"
											}
										>
											{entry.status}
										</Badge>
									</td>
									<td className="py-2.5 pr-4 whitespace-nowrap text-xs text-muted">
										{entry.event_type}
									</td>
									<td className="py-2.5 pr-4">
										<div className="font-medium text-fg text-xs">{entry.title}</div>
										<div className="text-xs text-muted line-clamp-1">{entry.body}</div>
										{entry.error && (
											<div className="text-[11px] text-rose-600 dark:text-rose-400">
												{entry.error}
											</div>
										)}
									</td>
									<td className="py-2.5 text-xs tabular-nums text-muted">{entry.attempts}</td>
								</tr>
							))}
						</tbody>
					</table>
				</div>
			)}
		</Card>
	);
}
