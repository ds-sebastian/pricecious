interface SparklineProps {
	points: number[];
	width?: number;
	height?: number;
	className?: string;
}

export function Sparkline({ points, width = 88, height = 28, className = "" }: SparklineProps) {
	if (points.length < 2) {
		return null;
	}

	const min = Math.min(...points);
	const max = Math.max(...points);
	const span = max - min || 1;
	const padY = 3;
	const innerH = height - padY * 2;
	const stepX = width / (points.length - 1);

	const coords = points.map((value, index) => {
		const x = Number((index * stepX).toFixed(2));
		const y = Number((padY + innerH - ((value - min) / span) * innerH).toFixed(2));
		return { x, y };
	});

	const linePoints = coords.map((p) => `${p.x},${p.y}`).join(" ");
	const areaPoints = `0,${height} ${linePoints} ${width},${height}`;

	const first = points[0];
	const last = points[points.length - 1];
	const strokeClass =
		last < first ? "text-emerald-500" : last > first ? "text-rose-500" : "text-muted";

	return (
		<svg
			width={width}
			height={height}
			viewBox={`0 0 ${width} ${height}`}
			className={`overflow-visible shrink-0 ${strokeClass} ${className}`.trim()}
			role="img"
			aria-label="Price trend sparkline"
		>
			<polygon points={areaPoints} fill="currentColor" fillOpacity={0.12} />
			<polyline
				fill="none"
				stroke="currentColor"
				strokeWidth={1.75}
				strokeLinecap="round"
				strokeLinejoin="round"
				points={linePoints}
			/>
		</svg>
	);
}
