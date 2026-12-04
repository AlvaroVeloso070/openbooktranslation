<!-- The status of a block or a job, as a coloured badge with a word (never colour alone). -->
<script lang="ts">
	import Badge from './Badge.svelte';
	import { statusTone, statusText } from '#lib/format.ts';

	let { status }: { status: string } = $props();
</script>

<Badge tone={statusTone(status)}>{statusText(status)}</Badge>
