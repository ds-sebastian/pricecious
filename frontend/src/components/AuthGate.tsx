import { useQueryClient } from "@tanstack/react-query";
import { KeyRound, Loader2, Lock } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { api } from "../api/client";
import { useAuthStatus } from "../api/queries";
import { Button, Card, Field, Input } from "./ui";

export function AuthGate({ children }: { children: ReactNode }) {
	const queryClient = useQueryClient();
	const { data: auth, isLoading } = useAuthStatus();
	const [password, setPassword] = useState("");
	const [error, setError] = useState<string | null>(null);
	const [submitting, setSubmitting] = useState(false);

	if (isLoading) {
		return (
			<div className="min-h-screen flex items-center justify-center bg-bg text-muted">
				<Loader2 className="size-6 animate-spin" aria-label="Checking session" />
			</div>
		);
	}

	if (!auth?.enabled || auth.authenticated) {
		return <>{children}</>;
	}

	async function handleSubmit(event: FormEvent) {
		event.preventDefault();
		if (!password.trim()) return;
		setError(null);
		setSubmitting(true);
		try {
			await api.login(password);
			setPassword("");
			await queryClient.invalidateQueries({ queryKey: ["auth"] });
		} catch (err) {
			setError(err instanceof Error ? err.message : "Sign in failed");
		} finally {
			setSubmitting(false);
		}
	}

	return (
		<div className="min-h-screen flex items-center justify-center bg-bg px-4">
			<Card className="w-full max-w-sm p-6 space-y-5">
				<div className="flex items-center gap-3">
					<div className="size-10 rounded-xl bg-accent/12 text-accent flex items-center justify-center">
						{auth.password_login ? <Lock className="size-5" /> : <KeyRound className="size-5" />}
					</div>
					<div>
						<h1 className="text-lg font-semibold text-fg">Pricecious</h1>
						<p className="text-xs text-muted">Authentication required</p>
					</div>
				</div>

				{auth.password_login ? (
					<form onSubmit={handleSubmit} className="space-y-4">
						<Field label="Password" error={error ?? undefined}>
							<Input
								type="password"
								autoFocus
								autoComplete="current-password"
								placeholder="Enter dashboard password"
								value={password}
								onChange={(event) => setPassword(event.target.value)}
							/>
						</Field>
						<Button
							type="submit"
							variant="primary"
							busy={submitting}
							disabled={!password.trim()}
							className="w-full"
						>
							Sign in
						</Button>
					</form>
				) : (
					<div className="text-sm text-muted space-y-2">
						<p>Access is protected by your reverse proxy header or API key configuration.</p>
						<p className="text-xs">
							Configure a trusted auth header in your proxy or provide{" "}
							<code className="text-fg">X-API-Key</code> / Bearer credentials.
						</p>
					</div>
				)}
			</Card>
		</div>
	);
}
