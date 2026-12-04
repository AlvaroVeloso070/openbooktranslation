<!--
	A progress bar: done (and optionally failed) out of total. Uses role="progressbar" with the
	value, so screen readers announce it.
-->
<script lang="ts">
	import { percent } from '#lib/run.ts';

	interface Props {
		done: number;
		total: number;
		failed?: number;
		label: string;
		size?: 'lg' | 'sm';
		showLabel?: boolean;
	}

	let { done, total, failed = 0, label, size = 'sm', showLabel = false }: Props = $props();
	const value = $derived(percent(done, total));
	const failedPct = $derived(percent(failed, total));
</script>

<div class="progress progress-{size}">
	{#if showLabel}
		<div class="progress-text">
			<span>{label}</span>
			<span class="num">{value}%</span>
		</div>
	{/if}
	<div
		class="progress-track"
		role="progressbar"
		aria-label={label}
		aria-valuemin={0}
		aria-valuemax={100}
		aria-valuenow={value}
		aria-valuetext="{value}% ({done} of {total}{failed ? `, ${failed} failed` : ''})"
	>
		<div class="progress-done" style:width="{value}%"></div>
		{#if failed > 0}<div class="progress-failed" style:width="{failedPct}%"></div>{/if}
	</div>
</div>
