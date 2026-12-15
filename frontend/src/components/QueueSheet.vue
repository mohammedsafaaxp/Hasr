<template>
  <Sheet :open="open" :label="__('Waiting to be sent')" @update:open="$emit('update:open', $event)">
    <div class="space-y-3 pb-2">
      <div class="flex items-center justify-between">
        <h2 class="text-lg font-semibold">{{ __('Waiting to be sent') }}</h2>
        <IconButton :label="__('Close')" @click="$emit('update:open', false)">
          <LucideX class="size-5" />
        </IconButton>
      </div>
      <p class="text-[15px] text-hasr-secondary">{{ __('These stay on this phone and are sent in this order.') }}</p>
      <QueueNotice :queue="queue" />

      <ol v-if="entries.length" class="divide-y divide-hasr-line rounded-tile border border-hasr-line">
        <li v-for="(e, n) in entries" :key="e.key" class="space-y-0.5 px-3 py-2.5">
          <div class="flex items-start justify-between gap-2">
            <p class="min-w-0 flex-1 text-[15px] font-medium" dir="auto">{{ e.title }}</p>
            <span class="tabular shrink-0 text-[13px] text-hasr-muted">{{ waited(e.queuedAt) }}</span>
          </div>
          <p v-if="e.subtitle" class="truncate text-[13px] text-hasr-muted" dir="auto">{{ e.subtitle }}</p>
          <p v-if="n === 0 && e.lastError" class="text-[13px] text-hasr-warning">{{ __('Last try: {0}', [e.lastError]) }}</p>
        </li>
      </ol>
      <p v-else class="py-6 text-center text-[15px] text-hasr-muted">{{ __('Everything is sent.') }}</p>

      <button
        v-if="entries.length"
        type="button"
        class="flex h-12 w-full items-center justify-center gap-2 rounded-hasr bg-hasr-ink text-[16px] font-medium text-white"
        @click="sendNow"
      >
        <LucideRefreshCw class="size-5" />{{ __('Send now') }}
      </button>
    </div>
  </Sheet>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Sheet from './Sheet.vue'
import IconButton from './IconButton.vue'
import QueueNotice from './QueueNotice.vue'
import { __, formatNumber } from '../i18n'

// describe(entry) → { title, subtitle }: the page knows what a waiting entry is about
const props = defineProps({ open: Boolean, queue: { type: Object, default: null }, describe: { type: Function, required: true } })
defineEmits(['update:open'])

const now = ref(Date.now())
let ticker = null

const entries = computed(() =>
  (props.queue ? props.queue.pending.value : []).map((q, n) => {
    const local = q._local || {}
    return {
      key: q.client_uuid || n,
      ...props.describe(q),
      queuedAt: local.queued_at || Date.parse(q.scanned_at || q.args?.counted_at || '') || null,
      lastError: local.last_error || '',
    }
  }),
)

function waited(at) {
  if (!at) return ''
  const minutes = Math.floor((now.value - at) / 60000)
  if (minutes < 1) return __('just now')
  if (minutes < 60) return __('{0} min', [formatNumber(minutes)])
  return __('{0} h', [formatNumber(Math.floor(minutes / 60))])
}

function sendNow() {
  if (props.queue) props.queue.retryNow()
}

watch(
  () => props.open,
  (open) => {
    clearInterval(ticker)
    if (open) {
      now.value = Date.now()
      ticker = setInterval(() => (now.value = Date.now()), 30000)
    }
  },
)
onBeforeUnmount(() => clearInterval(ticker))
</script>
