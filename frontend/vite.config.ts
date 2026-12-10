import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
	plugins: [react(), tailwindcss()],
	server: {
		proxy: {
			"/api": "http://localhost:8000",
			"/screenshots": "http://localhost:8000",
			"/health": "http://localhost:8000",
			"/metrics": "http://localhost:8000",
			"/feed.xml": "http://localhost:8000",
		},
	},
	test: {
		environment: "jsdom",
		pool: "vmThreads",
		globals: true,
		setupFiles: ["./src/test/setup.ts"],
		css: false,
	},
});
