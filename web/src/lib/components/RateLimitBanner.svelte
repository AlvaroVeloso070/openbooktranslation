<!--
	Shown while a job is paused by the engine's usage limit: a countdown to `resume_after` and
	an auto-resume toggle (kept per book in this browser). When the countdown ends with the
	toggle on, `onresume` is called once.
-->
<script lang="ts">
	import { formatTime } from '#lib/format.ts';
	import { formatCountdown, startCountdown } from '#lib/run.ts';
	import { untrack } from 'svelte';
	import Banner from './Banner.svelte';
	import Button from './Button.svelte';

	interface Props {
		resumeAfter: string | null;
		message?: string | null;
		autoResume: boolean;
		busy?: boolean;
		onresume: () => void;
		onautoresume: (on: boolean) => void;
	}

	let { resumeAfter, message = null, autoResume, busy = false, onresume, onautoresume }: Props = $props();

	let left = $state<number | null>(null);

	$effect(() => {
		const at = resumeAfter;
		if (!at) {
			left = null;
			return;
		}
		return startCountdown(
			at,
			(seconds) => (left = seconds),
			() => {
				if (untrack(() => autoResume)) onresume();
			}
		);
	});
</script>

<Banner tone="warn" title="Paused: the engine's usage limit was reached">
	<p>
		{#if resumeAfter && left !== null && left > 0}
			It can be used again at {formatTime(resumeAfter)}, in
			<strong class="num" aria-live="off">{formatCountdown(left)}</strong>.
		{:else if resumeAfter}
			The limit should be lifted now.
		{:else}
			The engine did not say when it can be used again. Try resuming in a while.
		{/if}
		{#if message}<span class="muted"> ({message})</span>{/if}
	</p>
	{#snippet actions()}
		{#if resumeAfter}
			<label class="check">
				<input
					type="checkbox"
					checked={autoResume}
					onchange={(event) => {
						const on = event.currentTarget.checked;
						onautoresume(on);
						if (on && left === 0) onresume();
					}}
				/>
				Resume automatically
			</label>
		{/if}
		<Button variant="primary" {busy} onclick={onresume}>Resume now</Button>
	{/snippet}
</Banner>

<p class="visually-hidden" aria-live="polite">
	{#if resumeAfter && left === 0}The usage limit should be lifted now.{/if}
</p>
