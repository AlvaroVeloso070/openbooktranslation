// Toast notifications: short messages in a live region (components/Toaster.svelte).

export type ToastKind = 'info' | 'success' | 'error';

export interface Toast {
	id: number;
	kind: ToastKind;
	message: string;
	/** Optional second line (e.g. what to do about an error). */
	detail?: string;
}

const DURATION: Record<ToastKind, number> = { info: 5000, success: 4000, error: 9000 };

let nextId = 1;

class Toasts {
	items = $state<Toast[]>([]);

	show(kind: ToastKind, message: string, detail?: string): number {
		const id = nextId++;
		this.items.push({ id, kind, message, detail });
		if (this.items.length > 4) this.items.shift();
		setTimeout(() => this.dismiss(id), DURATION[kind]);
		return id;
	}

	info(message: string, detail?: string) {
		return this.show('info', message, detail);
	}

	success(message: string, detail?: string) {
		return this.show('success', message, detail);
	}

	error(message: string, detail?: string) {
		return this.show('error', message, detail);
	}

	dismiss(id: number) {
		this.items = this.items.filter((toast) => toast.id !== id);
	}

	clear() {
		this.items = [];
	}
}

export const toasts = new Toasts();
