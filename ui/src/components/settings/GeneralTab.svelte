<script lang="ts">
	import { onMount } from 'svelte';
	import { patchConfig, postTestNotification } from '../../lib/api';
	import { getDesktopAutostart, isTauriApp, setDesktopAutostart } from '../../lib/runtime';
	import { assistantStore } from '../../lib/store.svelte';

	interface Props {
		configPath: string;
		notificationsEnabled: boolean;
		onNotificationsChanged: (enabled: boolean) => void;
		onOpenModels: () => void;
		onReplayWelcome?: () => void;
	}

	let {
		configPath,
		notificationsEnabled,
		onNotificationsChanged,
		onOpenModels,
		onReplayWelcome,
	}: Props = $props();

	const inDesktopApp = isTauriApp();

	let autostartEnabled = $state(false);
	let autostartBusy = $state(false);
	let autostartError = $state<string | null>(null);

	let notifBusy = $state(false);
	let notifNotice = $state<string | null>(null);

	onMount(async () => {
		if (inDesktopApp) {
			autostartEnabled = await getDesktopAutostart();
		}
	});

	async function toggleAutostart(): Promise<void> {
		if (!inDesktopApp || autostartBusy) return;
		autostartBusy = true;
		autostartError = null;
		const next = !autostartEnabled;
		const res = await setDesktopAutostart(next);
		autostartEnabled = res.enabled;
		autostartError = res.error;
		autostartBusy = false;
	}

	async function toggleNotifications(): Promise<void> {
		if (notifBusy) return;
		notifBusy = true;
		notifNotice = null;
		const next = !notificationsEnabled;
		try {
			await patchConfig({ notifications: { enabled: next } });
			onNotificationsChanged(next);
		} catch (e) {
			notifNotice = e instanceof Error ? e.message : String(e);
		} finally {
			notifBusy = false;
		}
	}

	async function sendTestNotification(): Promise<void> {
		if (notifBusy) return;
		notifBusy = true;
		notifNotice = null;
		try {
			const res = await postTestNotification();
			notifNotice = res.sent
				? 'Test notification sent!'
				: 'OS notification tool unavailable on this system.';
		} catch (e) {
			notifNotice = e instanceof Error ? e.message : String(e);
		} finally {
			notifBusy = false;
		}
	}
</script>

<div class="space-y-5">
	<div class="border-retro-border border-b-2 pb-2.5">
		<h2 class="text-base font-bold tracking-wide">General Settings</h2>
		<p class="text-[11px] text-text-muted">
			Live session controls, background launch, and appearance — changes apply immediately
		</p>
	</div>

	<div class="space-y-3">
		<!-- Wake Word Live Toggle -->
		<div class="border-retro-border bg-secondary/50 flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 p-3.5">
			<div class="min-w-0 flex-1">
				<span class="block text-xs font-bold uppercase text-text-main">
					Always-Listening Wake Word
				</span>
				<span class="text-xs text-text-muted">
					{#if assistantStore.wakeAvailable}
						Listen continuously for "{assistantStore.wakePhrase}"
					{:else}
						Wake-word capture unavailable in this session
					{/if}
				</span>
			</div>
			<button
				type="button"
				class={`retro-btn-sm shrink-0 px-3.5 py-1.5 ${assistantStore.wakeEnabled ? 'bg-retro-green/45' : ''}`}
				disabled={!assistantStore.wakeAvailable}
				onclick={() => assistantStore.toggleWake()}
			>
				{assistantStore.wakeEnabled ? 'WAKE: ON' : 'WAKE: OFF'}
			</button>
		</div>

		<!-- Color Theme Toggle -->
		<div class="border-retro-border bg-secondary/50 flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 p-3.5">
			<div class="min-w-0 flex-1">
				<span class="block text-xs font-bold uppercase text-text-main">
					Color Theme
				</span>
				<span class="text-xs text-text-muted">
					Switch between Retro Light and Retro Dark palettes
				</span>
			</div>
			<div class="flex shrink-0 gap-1.5">
				<button
					type="button"
					class={`retro-btn-sm px-3.5 py-1.5 ${assistantStore.theme === 'light' ? 'bg-retro-purple/45' : ''}`}
					onclick={() => {
						if (assistantStore.theme !== 'light') assistantStore.toggleTheme();
					}}
				>
					LIGHT
				</button>
				<button
					type="button"
					class={`retro-btn-sm px-3.5 py-1.5 ${assistantStore.theme === 'dark' ? 'bg-retro-purple/45' : ''}`}
					onclick={() => {
						if (assistantStore.theme !== 'dark') assistantStore.toggleTheme();
					}}
				>
					DARK
				</button>
			</div>
		</div>

		<!-- Voice Speech Output Toggle -->
		<div class="border-retro-border bg-secondary/50 space-y-2.5 rounded-xl border-2 p-3.5">
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div class="min-w-0 flex-1">
					<span class="block text-xs font-bold uppercase text-text-main">
						Voice Speech Output (TTS)
					</span>
					<span class="text-xs text-text-muted">
						{#if !assistantStore.hasSpeaker && assistantStore.ttsProblem}
							Unavailable — configure or download models
						{:else if assistantStore.muted}
							Replies are text-only while muted
						{:else}
							Spoken replies enabled
						{/if}
					</span>
				</div>
				<button
					type="button"
					class={`retro-btn-sm shrink-0 px-3.5 py-1.5 ${!assistantStore.muted ? 'bg-retro-green/45' : ''}`}
					onclick={() => assistantStore.toggleMute()}
				>
					{assistantStore.muted ? 'SOUND: OFF' : 'SOUND: ON'}
				</button>
			</div>

			{#if !assistantStore.hasSpeaker && assistantStore.ttsProblem}
				<div class="border-retro-border/60 bg-retro-yellow/25 flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs">
					<span class="text-text-main min-w-0 flex-1 break-all">{assistantStore.ttsProblem}</span>
					<button
						type="button"
						class="retro-btn-sm bg-retro-purple/40 shrink-0 text-[11px]"
						onclick={onOpenModels}
					>
						OPEN MODELS
					</button>
				</div>
			{/if}
		</div>

		<!-- Desktop Notifications -->
		<div class="border-retro-border bg-secondary/50 space-y-2 rounded-xl border-2 p-3.5">
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div class="min-w-0 flex-1">
					<span class="block text-xs font-bold uppercase text-text-main">
						Desktop Notifications
					</span>
					<span class="text-xs text-text-muted">
						Pop native OS alerts for timers, alarms &amp; reminders (even when muted)
					</span>
				</div>
				<div class="flex shrink-0 items-center gap-1.5">
					<button
						type="button"
						class="retro-btn-sm px-2.5 py-1.5 text-[11px]"
						disabled={notifBusy}
						onclick={() => void sendTestNotification()}
					>
						TEST
					</button>
					<button
						type="button"
						class={`retro-btn-sm px-3.5 py-1.5 ${notificationsEnabled ? 'bg-retro-green/45' : ''}`}
						disabled={notifBusy}
						onclick={() => void toggleNotifications()}
					>
						{notificationsEnabled ? 'ALERTS: ON' : 'ALERTS: OFF'}
					</button>
				</div>
			</div>
			{#if notifNotice}
				<p class="text-xs text-text-muted">{notifNotice}</p>
			{/if}
		</div>

		<!-- Start on Login (Desktop App Only) -->
		{#if inDesktopApp}
			<div class="border-retro-border bg-secondary/50 space-y-2 rounded-xl border-2 p-3.5">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<div class="min-w-0 flex-1">
						<span class="block text-xs font-bold uppercase text-text-main">
							Start on Login (Minimized)
						</span>
						<span class="text-xs text-text-muted">
							Launch silently in the background on boot so your global hotkey is always ready
						</span>
					</div>
					<button
						type="button"
						class={`retro-btn-sm shrink-0 px-3.5 py-1.5 ${autostartEnabled ? 'bg-retro-green/45' : ''}`}
						disabled={autostartBusy}
						onclick={() => void toggleAutostart()}
					>
						{autostartBusy ? '...' : autostartEnabled ? 'AUTOSTART: ON' : 'AUTOSTART: OFF'}
					</button>
				</div>
				{#if autostartError}
					<p class="text-xs text-text-muted">[AUTOSTART] {autostartError}</p>
				{/if}
			</div>
		{/if}
	</div>

	{#if onReplayWelcome}
		<div class="border-retro-border bg-secondary/40 flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 p-3.5">
			<div class="min-w-0 flex-1">
				<span class="block text-xs font-bold uppercase text-text-main">
					First-Run Welcome Guide
				</span>
				<span class="text-xs text-text-muted">
					Reopen the 5-step setup wizard, voice tester, and tool guide anytime
				</span>
			</div>
			<button
				type="button"
				class="retro-btn-sm bg-retro-purple/40 shrink-0 px-3 py-1.5 text-xs"
				onclick={onReplayWelcome}
			>
				REPLAY GUIDE
			</button>
		</div>
	{/if}

	{#if configPath}
		<div class="border-retro-border/60 bg-secondary/25 rounded-lg border px-3 py-2.5 text-xs">
			<span class="block text-[10px] font-bold uppercase text-text-sub">Active Config File</span>
			<span class="mt-0.5 block break-all text-text-muted">{configPath}</span>
		</div>
	{/if}
</div>
