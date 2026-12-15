<template>
  <!-- supervisors only: shipments waiting for their approval -->
  <button
    type="button"
    class="flex h-12 w-full items-center gap-3 rounded-hasr bg-hasr-surface2 px-3 text-start active:bg-hasr-line"
    @click="router.push({ name: 'ReviewList' })"
  >
    <LucideClipboardCheck class="size-5 shrink-0 text-hasr-secondary" />
    <span class="flex-1 truncate text-[15px] font-medium">{{ __('Shipments to review') }}</span>
    <Pill v-if="count !== null" :theme="count ? 'orange' : 'gray'">
      <span class="tabular">{{ formatNumber(count) }}</span>
    </Pill>
    <LucideChevronRight class="size-5 shrink-0 text-hasr-muted rtl:-scale-x-100" />
  </button>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Pill from './Pill.vue'
import { cachedApi } from '../offline'
import { formatNumber } from '../i18n'
import { waitingShipments } from '../review'

const router = useRouter()
const count = ref(null)

async function load() {
  try {
    const r = await cachedApi('review_queue', 'receiving.todays_shipments')
    count.value = waitingShipments(r.data).length
  } catch (e) {
    count.value = null
  }
}

onMounted(load)
defineExpose({ load })
</script>
