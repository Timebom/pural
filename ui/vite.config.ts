import { svelte } from '@sveltejs/vite-plugin-svelte';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

export default defineConfig({
	plugins: [tailwindcss(), svelte()],
	server: {
		host: '127.0.0.1',
		port: 5173,
		proxy: {
			'/api': {
				target: 'http://127.0.0.1:8765',
				changeOrigin: true,
			},
			'/ws': {
				target: 'ws://127.0.0.1:8765',
				ws: true,
			},
		},
	},
});
