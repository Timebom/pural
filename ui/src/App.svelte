<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import AssistantPanel from './components/AssistantPanel.svelte';
	import DiagnosticsPanel from './components/DiagnosticsPanel.svelte';
	import SettingsPanel from './components/SettingsPanel.svelte';
	import { assistantStore } from './lib/store.svelte';

	type Tab = 'console' | 'config' | 'status';

	let activeTab = $state<Tab>('console');

	onMount(() => {
		assistantStore.connect();
	});

	onDestroy(() => {
		assistantStore.disconnect();
	});

	const connBadge = $derived(
		assistantStore.connection === 'open'
			? { label: 'ONLINE', cls: 'bg-retro-green/45' }
			: assistantStore.connection === 'connecting'
				? { label: 'SYNCING', cls: 'bg-retro-yellow/45' }
				: { label: 'OFFLINE', cls: 'bg-retro-red/45' },
	);
</script>

<div class="mx-auto flex min-h-screen max-w-4xl flex-col px-4 py-6 sm:px-6">
	<!-- Retro Arcade Header -->
	<header class="retro-panel mb-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
		<div class="flex items-center gap-3">
			<div class="border-retro-border bg-retro-blue/40 flex h-10 w-10 items-center justify-center rounded-lg border-2 text-lg font-bold shadow-[2px_2px_0_var(--shadow-color)]">
				P
			</div>
			<div>
				<div class="flex items-center gap-2">
					<h1 class="text-lg tracking-wider">PURAL</h1>
					<span class={`retro-badge ${connBadge.cls}`}>{connBadge.label}</span>
				</div>
				<p class="text-[11px] uppercase tracking-wider">Local Voice Assistant // 127.0.0.1</p>
			</div>
		</div>

		<nav class="flex flex-wrap items-center gap-2" aria-label="Primary">
			<button
				type="button"
				class={`retro-btn-sm ${activeTab === 'console' ? 'bg-retro-blue/45' : ''}`}
				onclick={() => (activeTab = 'console')}
			>
				CONSOLE
			</button>
			<button
				type="button"
				class={`retro-btn-sm ${activeTab === 'config' ? 'bg-retro-purple/45' : ''}`}
				onclick={() => (activeTab = 'config')}
			>
				CONFIG
			</button>
			<button
				type="button"
				class={`retro-btn-sm ${activeTab === 'status' ? 'bg-retro-green/45' : ''}`}
				onclick={() => (activeTab = 'status')}
			>
				STATUS
			</button>
			<button
				type="button"
				class="retro-btn-sm ml-1"
				onclick={() => assistantStore.toggleTheme()}
				title="Toggle Light / Dark retro palette"
			>
				{assistantStore.theme === 'dark' ? 'LIGHT' : 'DARK'}
			</button>
		</nav>
	</header>

	<main class="flex-1">
		{#if activeTab === 'console'}
			<AssistantPanel onOpenSettings={() => (activeTab = 'config')} />
		{:else if activeTab === 'config'}
			<SettingsPanel />
		{:else}
			<DiagnosticsPanel />
		{/if}
	</main>

	<footer class="text-text-muted mt-6 text-center text-[11px] uppercase tracking-wider">
		PURAL LOCAL-FIRST ENGINE // ZERO CLOUD CORE // SVELTE 5 + PYTHON
	</footer>
</div>
