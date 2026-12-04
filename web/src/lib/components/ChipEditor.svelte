<!--
	Inline editor for a translation with placeholders. Placeholders render as non-editable chips
	(tooltip: the markup they stand for); text around them is edited freely. Chips move by drag
	and drop or by cut and paste; Backspace/Delete next to a chip removes the whole chip.
-->
<script lang="ts">
	import type { InlineSpan } from '#lib/api/types.ts';
	import {
		CHIP_MIME,
		deleteAdjacentChip,
		insertText,
		isChip,
		moveChip,
		rangeAtPoint,
		rangeText,
		readText,
		render
	} from '#lib/chipEditor.ts';
	import { toasts } from '#lib/stores/toasts.svelte.ts';

	interface Props {
		/** The encoded text (with placeholders) to start from. */
		value: string;
		spans: InlineSpan[];
		label: string;
		/** Id of an element describing the editor (e.g. the validation messages). */
		describedby?: string;
		invalid?: boolean;
		oninput?: (text: string) => void;
		onsubmit?: () => void;
		oncancel?: () => void;
	}

	let { value, spans, label, describedby, invalid = false, oninput, onsubmit, oncancel }: Props = $props();

	let el: HTMLDivElement;
	let current = '';
	let dragged: HTMLElement | null = null;

	/** Render `value` when it differs from what the editor holds (e.g. after Undo). */
	$effect(() => {
		const text = value;
		if (text !== current) {
			render(el, text, spans);
			current = readText(el);
		}
	});

	export function focus() {
		el.focus();
		const selection = el.ownerDocument.getSelection();
		if (selection) {
			const range = el.ownerDocument.createRange();
			range.selectNodeContents(el);
			range.collapse(false);
			selection.removeAllRanges();
			selection.addRange(range);
		}
	}

	function changed() {
		current = readText(el);
		oninput?.(current);
	}

	function onkeydown(event: KeyboardEvent) {
		if (event.key === 'Enter') {
			event.preventDefault();
			if (event.ctrlKey || event.metaKey) onsubmit?.();
			return;
		}
		if (event.key === 'Escape') {
			event.preventDefault();
			oncancel?.();
			return;
		}
		if ((event.key === 'Backspace' || event.key === 'Delete') && !event.altKey) {
			const direction = event.key === 'Backspace' ? 'backward' : 'forward';
			if (deleteAdjacentChip(el, el.ownerDocument.getSelection(), direction)) {
				event.preventDefault();
				changed();
			}
		}
	}

	function onbeforeinput(event: InputEvent) {
		// Plain text only: no bold/italic shortcuts, no new paragraphs.
		if (
			event.inputType.startsWith('format') ||
			event.inputType === 'insertParagraph' ||
			event.inputType === 'insertLineBreak'
		) {
			event.preventDefault();
		}
	}

	function selectionRange(): Range | null {
		const selection = el.ownerDocument.getSelection();
		if (!selection || selection.rangeCount === 0) return null;
		const range = selection.getRangeAt(0);
		return el.contains(range.commonAncestorContainer) ? range : null;
	}

	function oncopy(event: ClipboardEvent, cut = false) {
		const range = selectionRange();
		if (!range || range.collapsed || !event.clipboardData) return;
		event.preventDefault();
		const text = rangeText(el, range);
		event.clipboardData.setData('text/plain', text);
		event.clipboardData.setData(CHIP_MIME, text);
		if (cut) {
			insertText(el, range, '', spans);
			changed();
		}
	}

	function onpaste(event: ClipboardEvent) {
		const range = selectionRange();
		if (!range || !event.clipboardData) return;
		event.preventDefault();
		const text = event.clipboardData.getData(CHIP_MIME) || event.clipboardData.getData('text/plain');
		insertText(el, range, text, spans);
		const selection = el.ownerDocument.getSelection();
		selection?.removeAllRanges();
		selection?.addRange(range);
		changed();
	}

	function ondragstart(event: DragEvent) {
		const target = event.target as Node;
		if (!isChip(target)) {
			event.preventDefault();
			return;
		}
		dragged = target;
		target.classList.add('dragging');
		event.dataTransfer?.setData(CHIP_MIME, rangeTextOf(target));
		if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move';
	}

	function rangeTextOf(chip: HTMLElement): string {
		const range = el.ownerDocument.createRange();
		range.selectNode(chip);
		return rangeText(el, range);
	}

	function ondragover(event: DragEvent) {
		if (dragged) {
			event.preventDefault();
			if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
		}
	}

	function ondrop(event: DragEvent) {
		event.preventDefault();
		const chip = dragged;
		dragged = null;
		chip?.classList.remove('dragging');
		if (!chip) return;
		const target = rangeAtPoint(el.ownerDocument, event.clientX, event.clientY);
		if (!target) return;
		const result = moveChip(el, chip, target);
		if (result === 'rejected') {
			toasts.error('That move would make two formatting spans overlap, so it was undone.');
		} else if (result === 'moved') changed();
	}

	function ondragend() {
		dragged?.classList.remove('dragging');
		dragged = null;
	}
</script>

<div
	bind:this={el}
	class="chip-editor book-text"
	class:invalid
	contenteditable="true"
	role="textbox"
	tabindex="0"
	aria-multiline="false"
	aria-label={label}
	aria-describedby={describedby}
	aria-invalid={invalid}
	spellcheck="true"
	{onkeydown}
	{onbeforeinput}
	oninput={changed}
	oncopy={(e) => oncopy(e)}
	oncut={(e) => oncopy(e, true)}
	{onpaste}
	{ondragstart}
	{ondragover}
	{ondrop}
	{ondragend}
></div>
