/**
 * The Export screen's target device and the `output.ereader` it stands for (E11).
 *
 * "Any reading app" turns the e-reader pass off; Kindle and Kobo turn it on, with the page-number
 * options. Both devices get the same EPUB today, so which one was picked is remembered in this
 * browser only, for the labels (a `device` field in `EreaderConfig` would be a backend change).
 */
import { localized } from '@/i18n'
import type { PipelineConfig } from '@/lib/api/types'

export type Device = 'generic' | 'kindle' | 'kobo'
export type Ereader = PipelineConfig['output']['ereader']

/** A device in a sentence ("Export for Kindle"), in the current language. */
export const DEVICE_NAME: Record<Device, string> = localized((t) => t.export.deviceName)

const DEVICE_KEY = 'obt.export.device'

/** The e-reader picked last in this browser (Kindle unless it was Kobo). */
export function savedDevice(): Device {
  try {
    return localStorage.getItem(DEVICE_KEY) === 'kobo' ? 'kobo' : 'kindle'
  } catch {
    return 'kindle'
  }
}

export function rememberDevice(device: Device): void {
  if (device === 'generic') return
  try {
    localStorage.setItem(DEVICE_KEY, device)
  } catch {
    // Only the label depends on it.
  }
}

/** The device a book's `output.ereader` stands for. */
export function deviceOf(ereader: Ereader): Device {
  return ereader.enabled ? savedDevice() : 'generic'
}

/** The `output.ereader` for a device. "Any reading app" keeps the page options as they were. */
export function ereaderFor(device: Device, current: Ereader, pageNumbers: boolean, charsPerPage: number): Ereader {
  if (device === 'generic') return { ...current, enabled: false }
  return { ...current, enabled: true, page_numbers: pageNumbers ? 'synthetic' : 'off', chars_per_page: charsPerPage }
}
