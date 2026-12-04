<script lang="ts">
	let { label = '' }: { label?: string } = $props();
</script>

<span
	class="spinner"
	role={label ? 'status' : undefined}
	aria-label={label || undefined}
	aria-hidden={label ? undefined : 'true'}
></span>
