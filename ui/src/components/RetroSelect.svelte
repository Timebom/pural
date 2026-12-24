<script lang="ts">
	export interface SelectOption {
		value: string;
		label: string;
	}

	interface Props {
		id?: string;
		value: string;
		options: SelectOption[];
		onchange?: (value: string) => void;
		placeholder?: string;
		disabled?: boolean;
	}

	let {
		id,
		value = $bindable(''),
		options,
		onchange,
		placeholder = 'Select...',
		disabled = false,
	}: Props = $props();

	let open = $state(false);
	let activeIndex = $state(-1);
	let rootEl = $state<HTMLDivElement | null>(null);
	const fallbackId = `retro-select-${Math.random().toString(36).slice(2, 9)}`;
	const listboxId = $derived(`${id ?? fallbackId}-listbox`);

	const selectedOption = $derived(options.find((opt) => opt.value === value) ?? null);
	const displayLabel = $derived(selectedOption ? selectedOption.label : placeholder);

	function toggle(): void {
		if (disabled) return;
		open = !open;
		if (open) {
			const idx = options.findIndex((opt) => opt.value === value);
			activeIndex = idx >= 0 ? idx : 0;
		}
	}

	function close(): void {
		open = false;
		activeIndex = -1;
	}

	function selectOption(opt: SelectOption): void {
		value = opt.value;
		onchange?.(opt.value);
		close();
	}

	function handleTriggerKeydown(event: KeyboardEvent): void {
		if (disabled) return;
		if (event.key === 'Escape' && open) {
			event.preventDefault();
			event.stopPropagation();
			close();
			return;
		}
		if (event.key === 'ArrowDown') {
			event.preventDefault();
			if (!open) {
				toggle();
			} else if (options.length > 0) {
				activeIndex = (activeIndex + 1) % options.length;
			}
			return;
		}
		if (event.key === 'ArrowUp') {
			event.preventDefault();
			if (!open) {
				toggle();
			} else if (options.length > 0) {
				activeIndex = (activeIndex - 1 + options.length) % options.length;
			}
			return;
		}
		if (event.key === 'Enter' || event.key === ' ') {
			event.preventDefault();
			if (!open) {
				toggle();
			} else if (activeIndex >= 0 && activeIndex < options.length) {
				selectOption(options[activeIndex]);
			}
		}
	}

	function handleWindowPointerDown(event: PointerEvent): void {
		if (!open || !rootEl) return;
		if (!rootEl.contains(event.target as Node)) {
			close();
		}
	}
</script>

<svelte:window onpointerdown={handleWindowPointerDown} />

<div bind:this={rootEl} class="relative w-full">
	<button
		{id}
		type="button"
		role="combobox"
		aria-controls={listboxId}
		aria-expanded={open}
		aria-haspopup="listbox"
		{disabled}
		class="retro-input flex cursor-pointer items-center justify-between gap-2 text-left disabled:cursor-not-allowed disabled:opacity-50"
		onclick={toggle}
		onkeydown={handleTriggerKeydown}
	>
		<span class={`min-w-0 flex-1 truncate ${selectedOption ? 'text-text-main' : 'text-text-muted'}`}>
			{displayLabel}
		</span>
		<svg
			class={`h-4 w-4 shrink-0 text-text-sub transition-transform duration-150 ${open ? 'rotate-180' : ''}`}
			viewBox="0 0 20 20"
			fill="none"
			stroke="currentColor"
			stroke-width="2.2"
			stroke-linecap="square"
			stroke-linejoin="miter"
			aria-hidden="true"
		>
			<path d="M5 7.5L10 12.5L15 7.5" />
		</svg>
	</button>

	{#if open}
		<div
			id={listboxId}
			role="listbox"
			class="border-retro-border bg-card absolute right-0 left-0 z-50 mt-1.5 max-h-56 overflow-y-auto rounded-lg border-2 p-1 shadow-[4px_4px_0_var(--shadow-color)]"
		>
			{#if options.length === 0}
				<div class="px-3 py-2 text-xs text-text-muted">No options available</div>
			{:else}
				{#each options as opt, index (opt.value)}
					<button
						type="button"
						role="option"
						aria-selected={opt.value === value}
						class={`flex w-full cursor-pointer items-center justify-between gap-2 rounded-md px-3 py-2 text-left text-sm transition-colors ${
							opt.value === value
								? 'bg-retro-purple/35 text-text-main font-bold'
								: index === activeIndex
									? 'bg-secondary text-text-main'
									: 'text-text-main hover:bg-secondary'
						}`}
						onmouseenter={() => (activeIndex = index)}
						onclick={() => selectOption(opt)}
					>
						<span class="min-w-0 flex-1 truncate">{opt.label}</span>
						{#if opt.value === value}
							<span class="shrink-0 text-xs font-bold text-text-sub">●</span>
						{/if}
					</button>
				{/each}
			{/if}
		</div>
	{/if}
</div>
