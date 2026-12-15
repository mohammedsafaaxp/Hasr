<template>
  <Sheet :open="open" :label="__('Scan with camera')" @update:open="$emit('update:open', $event)">
    <div class="space-y-3 pb-2">
      <div class="flex items-center justify-between">
        <h2 class="text-lg font-semibold">{{ __('Scan with camera') }}</h2>
        <IconButton :label="__('Close')" @click="$emit('update:open', false)">
          <LucideX class="size-5" />
        </IconButton>
      </div>
      <div class="relative aspect-[3/4] w-full overflow-hidden rounded-tile bg-black">
        <video ref="video" class="h-full w-full object-cover" muted playsinline />
        <div class="pointer-events-none absolute inset-x-8 top-1/2 h-0.5 -translate-y-1/2 bg-hasr-yellow/80" />
        <div v-if="error" class="absolute inset-0 flex items-center justify-center p-6 text-center text-sm text-white">
          {{ error }}
        </div>
        <button
          v-else-if="idle"
          type="button"
          class="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/70 p-6 text-center text-[15px] text-white"
          @click="resume"
        >
          <LucideCamera class="size-8" />
          {{ __('The camera stopped after a minute without a scan. Tap to start it again.') }}
        </button>
        <button
          v-if="torchSupported && !idle && !error"
          type="button"
          class="absolute bottom-3 end-3 flex size-12 items-center justify-center rounded-full"
          :class="torchOn ? 'bg-hasr-yellow text-hasr-ink' : 'bg-black/60 text-white'"
          :aria-label="torchOn ? __('Turn the light off') : __('Turn the light on')"
          :aria-pressed="torchOn"
          @click="toggleTorch"
        >
          <LucideFlashlight v-if="!torchOn" class="size-6" />
          <LucideFlashlightOff v-else class="size-6" />
        </button>
      </div>
      <p class="text-center text-sm text-hasr-muted">{{ last ? __('Scanned {0}', [last]) : __('Point the camera at a barcode') }}
        <span v-if="count" class="tabular block text-[13px]">{{ __('{0} scans. Move the item out of view before scanning the next one.', [count]) }}</span></p>
      <button type="button" class="h-11 w-full rounded-hasr bg-hasr-surface2 text-[15px] font-medium" @click="$emit('update:open', false)">
        {{ __('Close') }}
      </button>
    </div>
  </Sheet>
</template>

<script setup>
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import Sheet from './Sheet.vue'
import IconButton from './IconButton.vue'
import { __ } from '../i18n'

// `single`: close after the first barcode (checking one item, not counting cartons)
const props = defineProps({ open: Boolean, single: Boolean })
const emit = defineEmits(['update:open', 'scan'])
const video = ref(null)
const error = ref('')
const last = ref('')
let controls = null
let lastCode = ''
let lastAt = 0
const GONE_AFTER_MS = 1200
const count = ref(0)
const torchSupported = ref(false)
const torchOn = ref(false)
const idle = ref(false)
let idleTimer = null
// the camera is stopped after this long without a scan, to save the battery; a tap starts it again
const IDLE_AFTER_MS = 60000

// only the codes found on goods and their cartons: fewer formats decode faster and misread less
async function readerHints() {
  const { BarcodeFormat, DecodeHintType } = await import('@zxing/library')
  const formats = ['EAN_13', 'EAN_8', 'UPC_A', 'UPC_E', 'CODE_128', 'DATA_MATRIX', 'QR_CODE'].map((f) => BarcodeFormat[f])
  return new Map([[DecodeHintType.POSSIBLE_FORMATS, formats]])
}

function videoTrack() {
  const stream = video.value && video.value.srcObject
  return stream && stream.getVideoTracks ? stream.getVideoTracks()[0] : null
}

function detectTorch() {
  const track = videoTrack()
  try {
    torchSupported.value = !!(track && typeof track.getCapabilities === 'function' && track.getCapabilities().torch)
  } catch (e) {
    torchSupported.value = false
  }
}

async function toggleTorch() {
  const track = videoTrack()
  if (!track) return
  try {
    await track.applyConstraints({ advanced: [{ torch: !torchOn.value }] })
    torchOn.value = !torchOn.value
  } catch (e) {
    torchSupported.value = false
  }
}

function armIdle() {
  clearTimeout(idleTimer)
  idleTimer = setTimeout(() => {
    stop()
    idle.value = true
  }, IDLE_AFTER_MS)
}

function resume() {
  start({ keepCount: true })
}

async function start({ keepCount = false } = {}) {
  error.value = ''
  idle.value = false
  torchOn.value = false
  if (!keepCount) {
    last.value = ''
    count.value = 0
  }
  lastCode = ''
  if (!window.isSecureContext || !navigator.mediaDevices) {
    error.value = __('The camera needs a secure (HTTPS) connection. Use a hardware scanner or type the barcode.')
    return
  }
  await nextTick()
  try {
    const { BrowserMultiFormatReader } = await import('@zxing/browser')
    const reader = new BrowserMultiFormatReader(await readerHints())
    controls = await reader.decodeFromConstraints(
      { video: { facingMode: { ideal: 'environment' } } },
      video.value,
      (result) => {
        if (!result) return
        const code = result.getText()
        const now = Date.now()
        // The camera reads a barcode many times a second while it is in view. Count it once,
        // and only again after it has been out of view for a moment (the next carton).
        const sameCartonStillInView = code === lastCode && now - lastAt < GONE_AFTER_MS
        lastCode = code
        lastAt = now
        if (sameCartonStillInView) return
        count.value += 1
        last.value = code
        armIdle()
        emit('scan', code)
        if (props.single) emit('update:open', false)
      },
    )
    detectTorch()
    armIdle()
  } catch (e) {
    error.value = __('Could not open the camera. Check the browser permission.')
  }
}

function stop() {
  clearTimeout(idleTimer)
  if (controls) controls.stop()
  controls = null
  torchOn.value = false
  torchSupported.value = false
}

watch(
  () => props.open,
  (open) => {
    if (open) start()
    else {
      stop()
      idle.value = false
    }
  },
)
onBeforeUnmount(stop)
</script>
