<script lang="ts">
	import type { WeatherCardData } from '../lib/types';

	interface Props {
		card: WeatherCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	const hasTemp = $derived(card.temperature !== null);
	const hasHiLo = $derived(card.high !== null && card.low !== null);
	const isNight = $derived(card.scene === 'clear_night' || card.scene === 'partly_cloudy_night');
	const hasSun = $derived(card.scene === 'clear_day' || card.scene === 'partly_cloudy_day');
	const hasClouds = $derived(
		card.scene === 'partly_cloudy_day' ||
			card.scene === 'partly_cloudy_night' ||
			card.scene === 'cloudy' ||
			card.scene === 'rain' ||
			card.scene === 'thunderstorm' ||
			card.scene === 'snow',
	);
	const isDarkCloud = $derived(card.scene === 'rain' || card.scene === 'thunderstorm');
	const isRain = $derived(card.scene === 'rain' || card.scene === 'thunderstorm');
	const isStorm = $derived(card.scene === 'thunderstorm');
	const isSnow = $derived(card.scene === 'snow');
	const isFog = $derived(card.scene === 'fog');

	const palette = $derived.by(() => {
		switch (card.scene) {
			case 'clear_day':
				return { s1: '#3b73b9', s2: '#5d93d1', s3: '#8db8e2', s4: '#d9d3b8', h1: '#4d7c5b', h2: '#375c43' };
			case 'partly_cloudy_day':
				return { s1: '#4a78ad', s2: '#6b94c2', s3: '#95b6d6', s4: '#c8d6df', h1: '#4e745c', h2: '#385745' };
			case 'clear_night':
			case 'partly_cloudy_night':
				return { s1: '#171c36', s2: '#23294d', s3: '#313764', s4: '#424778', h1: '#1d243b', h2: '#131829' };
			case 'cloudy':
				return { s1: '#4f5d70', s2: '#667588', s3: '#8190a1', s4: '#9eabba', h1: '#3f4d57', h2: '#2f3a42' };
			case 'fog':
				return { s1: '#6e7b82', s2: '#87949b', s3: '#a3afb5', s4: '#bdc7cc', h1: '#59666d', h2: '#465258' };
			case 'rain':
				return { s1: '#2b384f', s2: '#394963', s3: '#4a5c78', s4: '#5d708c', h1: '#233042', h2: '#192330' };
			case 'thunderstorm':
				return { s1: '#1d2033', s2: '#2a2e47', s3: '#383d59', s4: '#4a4f6e', h1: '#181b2b', h2: '#10121f' };
			case 'snow':
				return { s1: '#4b6485', s2: '#6882a3', s3: '#8da6c4', s4: '#b9cde0', h1: '#cad9e6', h2: '#aebfd1' };
		}
	});

	const shortCondition = $derived(
		card.condition
			.replace(/\bskies\b/i, '')
			.trim()
			.replace(/^./, (c) => c.toUpperCase()),
	);
</script>

<article
	aria-label={spokenText || `Weather in ${card.location}`}
	class="border-retro-border relative w-full max-w-[400px] min-h-[150px] overflow-hidden rounded-2xl border-2 shadow-[4px_4px_0_var(--shadow-color)] select-none"
>
	<!-- Animated 8-bit Pixel-Art Weather Background -->
	<svg
		class="pointer-events-none absolute inset-0 h-full w-full"
		viewBox="0 0 80 34"
		preserveAspectRatio="xMidYMid slice"
		shape-rendering="crispEdges"
		aria-hidden="true"
	>
		<!-- Retro banded pixel sky -->
		<rect x="0" y="0" width="80" height="9" fill={palette.s1} />
		<rect x="0" y="9" width="80" height="8" fill={palette.s2} />
		<rect x="0" y="17" width="80" height="8" fill={palette.s3} />
		<rect x="0" y="25" width="80" height="9" fill={palette.s4} />

		<!-- Thunderstorm sky flash -->
		{#if isStorm}
			<rect class="px-flash" x="0" y="0" width="80" height="34" fill="#fff7cc" />
		{/if}

		<!-- Pixel Stars & Crescent Moon (Night scenes) -->
		{#if isNight}
			<g class="px-twinkle-a" fill="#f7f0e1">
				<rect x="14" y="4" width="1" height="1" />
				<rect x="33" y="6" width="1" height="1" />
				<rect x="46" y="3" width="1" height="1" />
				<rect x="72" y="7" width="1" height="1" />
				<rect x="24" y="11" width="1" height="1" />
			</g>
			<g class="px-twinkle-b" fill="#ddc78f">
				<rect x="40" y="9" width="1" height="1" />
				<rect x="52" y="12" width="1" height="1" />
				<rect x="75" y="13" width="1" height="1" />
				<rect x="19" y="7" width="1" height="1" />
			</g>
			<!-- Pixel Crescent Moon -->
			<g transform="translate(58, 4)">
				<rect x="2" y="0" width="5" height="1" fill="#f5e7b2" />
				<rect x="1" y="1" width="4" height="1" fill="#f5e7b2" />
				<rect x="0" y="2" width="4" height="1" fill="#f5e7b2" />
				<rect x="0" y="3" width="3" height="2" fill="#f5e7b2" />
				<rect x="0" y="5" width="4" height="1" fill="#f5e7b2" />
				<rect x="1" y="6" width="5" height="1" fill="#f5e7b2" />
				<rect x="2" y="7" width="5" height="1" fill="#f5e7b2" />
			</g>
		{/if}

		<!-- Pixel Sun with alternating stepped rays (Clear & Partly Cloudy Day) -->
		{#if hasSun}
			<g transform="translate(59, 4)">
				<g class="px-sun-rays" fill="#ffe07d">
					<rect x="3" y="-2" width="2" height="1" />
					<rect x="3" y="9" width="2" height="1" />
					<rect x="-2" y="3" width="1" height="2" />
					<rect x="9" y="3" width="1" height="2" />
					<rect x="-1" y="-1" width="1" height="1" />
					<rect x="8" y="-1" width="1" height="1" />
					<rect x="-1" y="8" width="1" height="1" />
					<rect x="8" y="8" width="1" height="1" />
				</g>
				<!-- Sun body -->
				<rect x="2" y="0" width="4" height="8" fill="#f6c453" />
				<rect x="0" y="2" width="8" height="4" fill="#f6c453" />
				<rect x="1" y="1" width="6" height="6" fill="#ffdc73" />
				<rect x="2" y="2" width="4" height="4" fill="#fff0a6" />
			</g>
		{/if}

		<!-- Pixel Rolling Hills Silhouette along bottom -->
		<g fill={palette.h1}>
			<rect x="0" y="28" width="22" height="6" />
			<rect x="4" y="27" width="14" height="1" />
			<rect x="22" y="29" width="20" height="5" />
			<rect x="40" y="27" width="24" height="7" />
			<rect x="45" y="26" width="14" height="1" />
			<rect x="62" y="28" width="18" height="6" />
		</g>
		<g fill={palette.h2}>
			<rect x="0" y="31" width="80" height="3" />
			<rect x="12" y="30" width="18" height="1" />
			<rect x="48" y="30" width="22" height="1" />
		</g>

		<!-- Drifting Pixel Clouds -->
		{#if hasClouds || card.scene === 'clear_day'}
			<g class="px-cloud-slow" opacity={card.scene === 'clear_day' ? 0.72 : 0.95}>
				<g transform="translate(46, 8)">
					<rect x="3" y="0" width="7" height="2" fill={isDarkCloud ? '#465266' : '#f7f0e1'} />
					<rect x="1" y="2" width="12" height="2" fill={isDarkCloud ? '#3c4759' : '#efe6d4'} />
					<rect x="0" y="4" width="15" height="2" fill={isDarkCloud ? '#2f3847' : '#d9d1c3'} />
				</g>
			</g>
		{/if}
		{#if hasClouds}
			<g class="px-cloud-fast" opacity="0.95">
				<g transform="translate(61, 13)">
					<rect x="2" y="0" width="6" height="2" fill={isDarkCloud ? '#525f75' : '#ffffff'} />
					<rect x="0" y="2" width="11" height="2" fill={isDarkCloud ? '#3f4a5e' : '#f2ece1'} />
					<rect x="1" y="4" width="9" height="1" fill={isDarkCloud ? '#313a4a' : '#d5cec2'} />
				</g>
			</g>
		{/if}
		{#if card.scene === 'cloudy' || isRain}
			<g class="px-cloud-mid" opacity="0.9">
				<g transform="translate(28, 5)">
					<rect x="2" y="0" width="8" height="2" fill={isDarkCloud ? '#4a566b' : '#ebe4d6'} />
					<rect x="0" y="2" width="13" height="2" fill={isDarkCloud ? '#384254' : '#d9d2c5'} />
					<rect x="1" y="4" width="11" height="1" fill={isDarkCloud ? '#2b3342' : '#c4bdb0'} />
				</g>
			</g>
		{/if}

		<!-- Animated Pixel Rain Streaks -->
		{#if isRain}
			<g class="px-rain-a" fill="#9bc2f0">
				<rect x="34" y="10" width="1" height="3" />
				<rect x="44" y="14" width="1" height="3" />
				<rect x="52" y="11" width="1" height="3" />
				<rect x="60" y="16" width="1" height="3" />
				<rect x="68" y="12" width="1" height="3" />
				<rect x="74" y="18" width="1" height="3" />
				<rect x="39" y="20" width="1" height="3" />
				<rect x="56" y="22" width="1" height="3" />
			</g>
			<g class="px-rain-b" fill="#c7e0ff">
				<rect x="31" y="16" width="1" height="3" />
				<rect x="48" y="18" width="1" height="3" />
				<rect x="64" y="14" width="1" height="3" />
				<rect x="71" y="21" width="1" height="3" />
				<rect x="42" y="24" width="1" height="3" />
				<rect x="58" y="11" width="1" height="3" />
			</g>
		{/if}

		<!-- Pixel Lightning Bolt -->
		{#if isStorm}
			<g class="px-bolt" fill="#ffe869">
				<rect x="56" y="13" width="2" height="2" />
				<rect x="55" y="15" width="2" height="2" />
				<rect x="54" y="17" width="4" height="2" />
				<rect x="56" y="19" width="2" height="2" />
				<rect x="55" y="21" width="2" height="2" />
				<rect x="54" y="23" width="1" height="2" />
			</g>
		{/if}

		<!-- Animated Pixel Snowflakes -->
		{#if isSnow}
			<g class="px-snow-a" fill="#ffffff">
				<rect x="36" y="8" width="1" height="1" />
				<rect x="45" y="13" width="1" height="1" />
				<rect x="54" y="9" width="1" height="1" />
				<rect x="63" y="15" width="1" height="1" />
				<rect x="72" y="11" width="1" height="1" />
				<rect x="41" y="20" width="1" height="1" />
				<rect x="59" y="22" width="1" height="1" />
				<rect x="69" y="19" width="1" height="1" />
			</g>
			<g class="px-snow-b" fill="#e1edf7">
				<rect x="32" y="14" width="1" height="1" />
				<rect x="49" y="18" width="1" height="1" />
				<rect x="57" y="12" width="1" height="1" />
				<rect x="66" y="21" width="1" height="1" />
				<rect x="75" y="16" width="1" height="1" />
			</g>
		{/if}

		<!-- Layered Drifting Pixel Fog Bands -->
		{#if isFog}
			<g class="px-fog-a" fill="#eef3f5" opacity="0.55">
				<rect x="26" y="11" width="24" height="2" />
				<rect x="42" y="18" width="30" height="2" />
				<rect x="18" y="24" width="28" height="2" />
			</g>
			<g class="px-fog-b" fill="#dce4e8" opacity="0.5">
				<rect x="48" y="14" width="26" height="2" />
				<rect x="30" y="21" width="32" height="2" />
			</g>
		{/if}
	</svg>

	<!-- Subtle readability scrim on left/bottom while keeping pixel art vivid on the right -->
	<div
		class="pointer-events-none absolute inset-0 bg-gradient-to-r from-black/55 via-black/30 to-black/15"
		aria-hidden="true"
	></div>

	<!-- Foreground Layout (matches reference sketch) -->
	<div class="weather-text relative z-10 flex min-h-[150px] flex-col justify-between px-5 py-4 text-[#f7f0e1]">
		<!-- Top Row: Big Temperature (left) + compact sky pill (right) -->
		<div class="flex items-start justify-between gap-3">
			{#if hasTemp}
				<div class="text-4xl font-bold leading-none tracking-tight sm:text-5xl">
					{card.temperature}°
				</div>
			{:else if hasHiLo}
				<div class="text-2xl font-bold leading-none tracking-tight sm:text-3xl">
					↑{card.high}° / ↓{card.low}°
				</div>
			{:else}
				<div class="text-2xl font-bold leading-none">{shortCondition}</div>
			{/if}

			<span class="border-[#f7f0e1]/40 rounded-md border bg-black/35 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider">
				{card.day === 'tomorrow' ? `Tomorrow · ${shortCondition}` : shortCondition}
			</span>
		</div>

		<!-- Middle Row: High / Low -->
		<div class="mt-3 text-sm font-bold tracking-wide">
			{#if hasTemp && hasHiLo}
				<span>↑{card.high}° / ↓{card.low}°</span>
			{:else if card.day === 'tomorrow'}
				<span>Tomorrow's forecast</span>
			{/if}
		</div>

		<!-- Bottom Row: Feels like (left) + City Name (right) -->
		<div class="mt-2 flex items-end justify-between gap-3">
			<div class="text-xs font-bold sm:text-sm">
				{#if card.feels_like !== null}
					Feels like {card.feels_like}°
				{:else}
					{shortCondition}
				{/if}
			</div>

			<div class="text-right text-lg font-bold leading-none tracking-wide sm:text-xl">
				{card.location}
			</div>
		</div>
	</div>
</article>

<style>
	.weather-text {
		text-shadow: 2px 2px 0 rgba(0, 0, 0, 0.72);
	}

	@keyframes px-sun-rays {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.45;
		}
	}

	@keyframes px-twinkle {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.2;
		}
	}

	@keyframes px-cloud-drift {
		0%,
		100% {
			transform: translateX(0px);
		}
		50% {
			transform: translateX(-6px);
		}
	}

	@keyframes px-rain-fall {
		0% {
			transform: translate(0px, -6px);
			opacity: 0.9;
		}
		100% {
			transform: translate(-3px, 12px);
			opacity: 0.25;
		}
	}

	@keyframes px-snow-fall {
		0% {
			transform: translate(0px, -4px);
			opacity: 0.95;
		}
		50% {
			transform: translate(-2px, 5px);
			opacity: 0.85;
		}
		100% {
			transform: translate(1px, 12px);
			opacity: 0.2;
		}
	}

	@keyframes px-lightning {
		0%,
		78%,
		84%,
		90%,
		100% {
			opacity: 0;
		}
		80%,
		87% {
			opacity: 1;
		}
	}

	@keyframes px-sky-flash {
		0%,
		78%,
		84%,
		90%,
		100% {
			opacity: 0;
		}
		80%,
		87% {
			opacity: 0.25;
		}
	}

	@keyframes px-fog-drift {
		0%,
		100% {
			transform: translateX(0px);
		}
		50% {
			transform: translateX(-8px);
		}
	}

	.px-sun-rays {
		animation: px-sun-rays 1.8s steps(2, end) infinite;
	}
	.px-twinkle-a {
		animation: px-twinkle 2.2s steps(2, end) infinite;
	}
	.px-twinkle-b {
		animation: px-twinkle 2.8s steps(2, end) 0.9s infinite;
	}
	.px-cloud-slow {
		animation: px-cloud-drift 9s steps(6, end) infinite;
	}
	.px-cloud-mid {
		animation: px-cloud-drift 7s steps(6, end) 1.5s infinite;
	}
	.px-cloud-fast {
		animation: px-cloud-drift 5.5s steps(6, end) 0.5s infinite;
	}
	.px-rain-a {
		animation: px-rain-fall 0.85s steps(5, end) infinite;
	}
	.px-rain-b {
		animation: px-rain-fall 0.85s steps(5, end) 0.42s infinite;
	}
	.px-snow-a {
		animation: px-snow-fall 3.2s steps(8, end) infinite;
	}
	.px-snow-b {
		animation: px-snow-fall 3.6s steps(8, end) 1.6s infinite;
	}
	.px-bolt {
		animation: px-lightning 4.2s steps(2, end) infinite;
	}
	.px-flash {
		animation: px-sky-flash 4.2s steps(2, end) infinite;
	}
	.px-fog-a {
		animation: px-fog-drift 8s steps(6, end) infinite;
	}
	.px-fog-b {
		animation: px-fog-drift 10s steps(6, end) 2s infinite;
	}
</style>
