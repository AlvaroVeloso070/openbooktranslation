<!--
	Read-only rendering of a text with placeholders: chips like the editor's, and the text inside
	a paired placeholder styled after its tag (italic for em/i, bold for strong/b, ...).
-->
<script lang="ts">
	import type { InlineSpan } from '#lib/api/types.ts';
	import { chipLabel, localName, tokenize } from '#lib/placeholders.ts';

	interface Props {
		text: string;
		spans: InlineSpan[];
	}

	let { text, spans }: Props = $props();

	type Node =
		| { type: 'text'; text: string }
		| { type: 'chip'; kind: 'open' | 'close' | 'void'; n: number }
		| { type: 'group'; n: number; tag: string; children: Node[] };

	const STYLED = new Set(['em', 'i', 'strong', 'b', 'u', 'sup', 'sub', 'small', 'a', 's', 'cite']);

	function build(source: string): Node[] {
		const root: Node[] = [];
		const stack: { n: number; children: Node[] }[] = [{ n: 0, children: root }];
		for (const token of tokenize(source).tokens) {
			const top = stack[stack.length - 1];
			if (token.kind === 'text') top.children.push({ type: 'text', text: token.text });
			else if (token.kind === 'void') top.children.push({ type: 'chip', kind: 'void', n: token.n });
			else if (token.kind === 'open') {
				top.children.push({ type: 'chip', kind: 'open', n: token.n });
				const span = spans.find((s) => s.n === token.n);
				const group: Node = {
					type: 'group',
					n: token.n,
					tag: span ? localName(span.tag) : '',
					children: []
				};
				top.children.push(group);
				stack.push(group);
			} else {
				if (stack.length > 1 && top.n === token.n) stack.pop();
				stack[stack.length - 1].children.push({ type: 'chip', kind: 'close', n: token.n });
			}
		}
		return root;
	}

	const nodes = $derived(build(text));
</script>

{#snippet render(list: Node[])}
	{#each list as node, i (i)}
		{#if node.type === 'text'}{node.text}{:else if node.type === 'chip'}{@const label = chipLabel(
				node.kind,
				node.n,
				spans
			)}<span class="chip chip-{node.kind}" title={label.title} aria-label={label.description}>
				{label.text}
			</span>{:else}<span class="fmt {STYLED.has(node.tag) ? `fmt-${node.tag}` : ''}">
				{@render render(node.children)}
			</span>{/if}
	{/each}
{/snippet}

<span class="marked">{@render render(nodes)}</span>
