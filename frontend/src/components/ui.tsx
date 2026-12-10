import { clsx } from "clsx";
import { Loader2, X } from "lucide-react";
import {
	type ButtonHTMLAttributes,
	type HTMLAttributes,
	type InputHTMLAttributes,
	type ReactNode,
	type SelectHTMLAttributes,
	type TextareaHTMLAttributes,
	useEffect,
	useId,
	useRef,
} from "react";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
	variant?: "default" | "primary" | "danger" | "ghost";
	size?: "sm" | "md";
	busy?: boolean;
}

const BUTTON_VARIANTS = {
	primary: "bg-accent text-white hover:opacity-90",
	default: "bg-surface text-fg border border-border hover:bg-subtle",
	danger: "bg-rose-600 text-white hover:bg-rose-700 dark:bg-rose-500 dark:hover:bg-rose-600",
	ghost: "text-muted hover:text-fg hover:bg-subtle",
};

export function Button({
	variant = "default",
	size = "md",
	busy = false,
	type = "button",
	disabled,
	className,
	children,
	...props
}: ButtonProps) {
	return (
		<button
			type={type}
			disabled={disabled || busy}
			className={clsx(
				"inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed",
				size === "sm" ? "px-2.5 py-1.5 text-xs" : "px-3.5 py-2 text-sm",
				BUTTON_VARIANTS[variant],
				className,
			)}
			{...props}
		>
			{busy && <Loader2 className="size-3.5 animate-spin" />}
			{children}
		</button>
	);
}

export function IconButton({
	busy = false,
	type = "button",
	disabled,
	className,
	children,
	...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { busy?: boolean }) {
	return (
		<button
			type={type}
			disabled={disabled || busy}
			className={clsx(
				"inline-flex items-center justify-center size-8 rounded-lg text-muted hover:text-fg hover:bg-subtle transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed",
				className,
			)}
			{...props}
		>
			{busy ? <Loader2 className="size-4 animate-spin" /> : children}
		</button>
	);
}

export type BadgeTone = "neutral" | "success" | "warning" | "danger" | "accent";

const BADGE_TONES: Record<BadgeTone, string> = {
	neutral: "bg-subtle text-muted",
	success: "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300",
	warning: "bg-amber-500/12 text-amber-700 dark:text-amber-300",
	danger: "bg-rose-500/12 text-rose-700 dark:text-rose-300",
	accent: "bg-accent/12 text-accent",
};

export function Badge({
	tone = "neutral",
	className,
	children,
}: {
	tone?: BadgeTone;
	className?: string;
	children: ReactNode;
}) {
	return (
		<span
			className={clsx(
				"inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium",
				BADGE_TONES[tone],
				className,
			)}
		>
			{children}
		</span>
	);
}

export function Card({ className, children, ...props }: HTMLAttributes<HTMLDivElement>) {
	return (
		<div
			className={clsx("rounded-xl border border-border bg-surface shadow-xs", className)}
			{...props}
		>
			{children}
		</div>
	);
}

export function Dialog({
	open,
	onClose,
	title,
	description,
	maxWidth = "max-w-lg",
	children,
}: {
	open: boolean;
	onClose: () => void;
	title: string;
	description?: string;
	maxWidth?: string;
	children: ReactNode;
}) {
	useEffect(() => {
		if (!open) return;
		const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
		window.addEventListener("keydown", onKey);
		return () => window.removeEventListener("keydown", onKey);
	}, [open, onClose]);

	if (!open) return null;
	return (
		<div
			className="fixed inset-0 z-50 flex items-center justify-center p-4"
			role="dialog"
			aria-modal="true"
			aria-label={title}
		>
			<button
				type="button"
				tabIndex={-1}
				aria-label="Close dialog"
				onClick={onClose}
				className="fixed inset-0 bg-black/55 backdrop-blur-xs cursor-default"
			/>
			<div
				className={clsx(
					"relative z-10 w-full rounded-2xl border border-border bg-surface p-5 shadow-xl max-h-[90vh] overflow-y-auto",
					maxWidth,
				)}
			>
				<div className="flex items-start justify-between gap-4 mb-4">
					<div>
						<h2 className="text-base font-semibold text-fg">{title}</h2>
						{description && <p className="text-xs text-muted mt-0.5">{description}</p>}
					</div>
					<IconButton aria-label="Close" onClick={onClose}>
						<X className="size-4" />
					</IconButton>
				</div>
				{children}
			</div>
		</div>
	);
}

export function Field({
	label,
	hint,
	error,
	className,
	children,
}: {
	label: string;
	hint?: string;
	error?: string;
	className?: string;
	children: ReactNode;
}) {
	return (
		<div className={clsx("block space-y-1.5", className)}>
			<span className="block text-xs font-medium text-fg">{label}</span>
			{children}
			{hint && !error && <span className="block text-xs text-muted">{hint}</span>}
			{error && <span className="block text-xs text-rose-600 dark:text-rose-400">{error}</span>}
		</div>
	);
}

const INPUT_BASE =
	"rounded-lg border border-border bg-bg px-3 py-2 text-sm text-fg placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-accent/40 disabled:opacity-50";
const inputClass = (className?: string) =>
	clsx(INPUT_BASE, (!className || !/(^|\s)w-/.test(className)) && "w-full", className);

export const Input = ({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) => (
	<input className={inputClass(className)} {...props} />
);

export const Textarea = ({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) => (
	<textarea className={inputClass(className)} {...props} />
);

export const Select = ({
	className,
	children,
	...props
}: SelectHTMLAttributes<HTMLSelectElement>) => (
	<select className={inputClass(className)} {...props}>
		{children}
	</select>
);

export function Switch({
	checked,
	onChange,
	label,
	description,
	disabled = false,
	className,
}: {
	checked: boolean;
	onChange: (checked: boolean) => void;
	label?: string;
	description?: string;
	disabled?: boolean;
	className?: string;
}) {
	const id = useId();
	return (
		<div className={clsx("flex items-center justify-between gap-3", className)}>
			{(label || description) && (
				<label htmlFor={id} className="cursor-pointer select-none">
					{label && <span className="block text-sm font-medium text-fg">{label}</span>}
					{description && <span className="block text-xs text-muted">{description}</span>}
				</label>
			)}
			<button
				id={id}
				type="button"
				role="switch"
				aria-checked={checked}
				aria-label={label || "Toggle"}
				disabled={disabled}
				onClick={() => onChange(!checked)}
				className={clsx(
					"relative inline-flex h-5 w-9 shrink-0 rounded-full border-2 border-transparent transition-colors cursor-pointer disabled:opacity-50",
					checked ? "bg-accent" : "bg-border",
				)}
			>
				<span
					className={clsx(
						"pointer-events-none inline-block size-4 rounded-full bg-white shadow transition-transform",
						checked ? "translate-x-4" : "translate-x-0",
					)}
				/>
			</button>
		</div>
	);
}

export function Checkbox({
	checked,
	indeterminate = false,
	onChange,
	label,
	disabled = false,
	className,
	ariaLabel,
}: {
	checked: boolean;
	indeterminate?: boolean;
	onChange: (checked: boolean) => void;
	label?: string;
	disabled?: boolean;
	className?: string;
	ariaLabel?: string;
}) {
	const ref = useRef<HTMLInputElement>(null);
	useEffect(() => {
		if (ref.current) ref.current.indeterminate = indeterminate;
	}, [indeterminate]);

	return (
		<label className={clsx("inline-flex items-center gap-2 cursor-pointer select-none", className)}>
			<input
				ref={ref}
				type="checkbox"
				checked={checked}
				disabled={disabled}
				aria-label={ariaLabel || label}
				onChange={(e) => onChange(e.target.checked)}
				className="size-4 rounded border-border accent-accent cursor-pointer"
			/>
			{label && <span className="text-sm text-fg">{label}</span>}
		</label>
	);
}

export function EmptyState({
	icon,
	title,
	description,
	action,
}: {
	icon?: ReactNode;
	title: string;
	description?: string;
	action?: ReactNode;
}) {
	return (
		<Card className="p-10 text-center flex flex-col items-center justify-center gap-2">
			{icon && <div className="text-muted mb-1">{icon}</div>}
			<h3 className="text-base font-semibold text-fg">{title}</h3>
			{description && <p className="text-sm text-muted max-w-md">{description}</p>}
			{action && <div className="mt-3">{action}</div>}
		</Card>
	);
}

export const Skeleton = ({ className }: { className?: string }) => (
	<div className={clsx("animate-pulse rounded-lg bg-subtle", className)} aria-hidden="true" />
);
