<template>
  <div class="flex min-h-full flex-col">
    <header class="flex items-center gap-3 px-4 pb-3 pt-4">
      <IconButton :label="__('Back')" @click="router.push({ name: 'Home' })">
        <LucideChevronLeft class="size-5 rtl:-scale-x-100" />
      </IconButton>
      <h1 class="min-w-0 flex-1 truncate text-lg font-semibold">{{ __('Shipments to review') }}</h1>
      <Pill v-if="offline" theme="orange"><LucideCloudOff class="size-4" />{{ __('Offline') }}</Pill>
      <IconButton :label="__('Refresh')" @click="load"><LucideRefreshCw class="size-5" :class="loading ? 'animate-spin' : ''" /></IconButton>
    </header>

    <p v-if="offline" class="mx-4 mb-3 rounded-hasr bg-hasr-warning-bg p-3 text-sm text-hasr-warning">
      {{ __('Saved {0}. Approving and deciding need a connection.', [savedAt]) }}
    </p>
    <p v-if="error" class="mx-4 mb-3 rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ error }}</p>
    <p v-else-if="loaded && !rows.length" class="p-8 text-center text-[15px] text-hasr-muted">{{ __('Nothing is waiting for approval.') }}</p>

    <ul class="border-t border-hasr-line">
      <li v-for="r in rows" :key="r.name">
        <button
          type="button"
          class="flex w-full items-center gap-3 border-b border-hasr-line px-4 py-4 text-start active:bg-hasr-surface2"
          @click="router.push({ name: 'Review', params: { session: r.name } })"
        >
          <div class="min-w-0 flex-1 space-y-1">
            <div class="flex items-center justify-between gap-2">
              <span class="truncate text-[17px] font-medium" dir="auto">{{ r.supplier }}</span>
              <Pill :theme="r.problemCount ? 'orange' : 'green'">
                {{ r.problemCount ? __('To check: {0}', [formatNumber(r.problemCount)]) : __('Matches the order') }}
              </Pill>
            </div>
            <p class="truncate text-[15px] text-hasr-muted">
              <span class="ltr-text">{{ r.purchase_order }}</span> · {{ __('shipment {0}', [r.shipment_no]) }}
            </p>
            <p class="truncate text-[14px] text-hasr-secondary">
              <bdi>{{ r.received_by_name || r.received_by }}</bdi>
              <template v-if="waitingLabel(r.waiting)"> · {{ waitingLabel(r.waiting) }}</template>
            </p>
            <p v-if="r.approval_block_reason" class="text-[13px] text-hasr-muted">{{ r.approval_block_reason }}</p>
          </div>
          <LucideChevronRight class="size-5 shrink-0 text-hasr-muted rtl:-scale-x-100" />
        </button>
      </li>
    </ul>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import IconButton from '../components/IconButton.vue'
import Pill from '../components/Pill.vue'
import { errorMessage } from '../api'
import { cachedApi } from '../offline'
import { __, formatNumber, formatTime } from '../i18n'
import { waitingLabel, waitingShipments } from '../review'

const router = useRouter()
const rows = ref([])
const loading = ref(false)
const loaded = ref(false)
const error = ref('')
const offline = ref(false)
const savedAt = ref('')

async function load() {
  loading.value = true
  try {
    const r = await cachedApi('review_queue', 'receiving.todays_shipments')
    rows.value = waitingShipments(r.data)
    offline.value = r.offline
    savedAt.value = r.offline ? formatTime(new Date(r.at)) : ''
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loading.value = false
    loaded.value = true
  }
}

const onOnline = () => load()
const onVisible = () => document.visibilityState === 'visible' && load()
onMounted(() => {
  load()
  window.addEventListener('online', onOnline)
  document.addEventListener('visibilitychange', onVisible)
})
onBeforeUnmount(() => {
  window.removeEventListener('online', onOnline)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>
