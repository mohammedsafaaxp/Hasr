<template>
  <div class="flex min-h-full flex-col">
    <header class="space-y-4 px-4 pt-4">
      <div class="flex items-start gap-3">
        <IconButton :label="__('Back')" @click="router.push({ name: 'Home', query: { tab: 'count' } })">
          <LucideChevronLeft class="size-5 rtl:-scale-x-100" />
        </IconButton>
        <div class="min-w-0 flex-1">
          <h1 class="truncate text-lg font-semibold">{{ __('Item missing from its shelf') }}</h1>
          <p class="text-[15px] text-hasr-muted">{{ __('The supervisor gets a quick count of this item only.') }}</p>
        </div>
      </div>

      <label class="flex h-11 items-center gap-2 rounded-hasr bg-hasr-surface2 px-3">
        <LucideWarehouse class="size-5 shrink-0 text-hasr-secondary" />
        <select v-model="warehouse" class="min-w-0 flex-1 border-0 bg-transparent p-0 pe-7 text-[15px] focus:ring-0" :aria-label="__('Warehouse')">
          <option value="" disabled>{{ __('Choose the warehouse') }}</option>
          <option v-for="w in warehouses" :key="w.name" :value="w.name">{{ w.warehouse_name }}</option>
        </select>
      </label>

      <ScanInput v-if="!item" :active="!cameraOpen" :disabled="!warehouse" @scan="onScan" @camera="cameraOpen = true" @type="typeOpen = !typeOpen" />
      <form v-if="!item && typeOpen" class="flex gap-2" @submit.prevent="onScan(typed)">
        <input
          v-model="typed"
          type="text"
          autocomplete="off"
          :placeholder="__('Item code')"
          class="h-11 min-w-0 flex-1 rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px] focus:ring-[1.5px] focus:ring-hasr-ink"
        />
        <button type="submit" class="h-11 rounded-hasr bg-hasr-ink px-4 text-[15px] font-medium text-white">{{ __('Find') }}</button>
      </form>
      <p v-if="!warehouse" class="text-sm text-hasr-muted">{{ __('Choose the warehouse first, then scan the item.') }}</p>
      <p v-if="error" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ error }}</p>
    </header>

    <section v-if="item" class="mt-4 space-y-4 px-4">
      <div class="flex items-center gap-3 rounded-tile border border-hasr-line p-3">
        <ItemThumb :src="item.image" :size="64" />
        <div class="min-w-0 flex-1">
          <p class="text-[17px] leading-snug" dir="auto">{{ item.item_name }}</p>
          <p class="ltr-text text-[14px] text-hasr-muted">{{ item.item_code }}</p>
          <p v-if="location" class="mt-0.5 flex items-center gap-1 text-[14px] font-medium text-hasr-secondary">
            <LucideMapPin class="size-4" /><span class="ltr-text">{{ location }}</span>
          </p>
        </div>
        <IconButton :label="__('Another item')" @click="reset"><LucideX class="size-5" /></IconButton>
      </div>
      <label class="block space-y-1.5">
        <span class="text-[13px] font-medium text-hasr-muted">{{ __('Note (optional)') }}</span>
        <textarea
          v-model="note"
          rows="3"
          maxlength="500"
          :placeholder="__('Where you looked, what is there instead')"
          class="w-full rounded-hasr border-0 bg-hasr-surface2 p-3 text-[15px] focus:ring-[1.5px] focus:ring-hasr-ink"
          dir="auto"
        />
      </label>
      <button type="button" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-60" :disabled="sending" @click="send">
        {{ __('Report it missing') }}
      </button>
    </section>

    <section class="mt-6 flex-1">
      <div class="flex items-center justify-between border-b border-hasr-line px-4 pb-3 text-[15px] text-hasr-secondary">
        <span>{{ __('Your reports') }}</span>
        <span class="tabular">{{ reports.length }}</span>
      </div>
      <p v-if="loaded && !reports.length" class="p-8 text-center text-[15px] text-hasr-muted">{{ __('You have not reported a missing item yet.') }}</p>
      <ul>
        <li v-for="r in reports" :key="r.name" class="flex items-center gap-3 border-b border-hasr-line px-4 py-3">
          <ItemThumb :src="r.image" :size="48" />
          <div class="min-w-0 flex-1 space-y-0.5">
            <div class="flex items-center justify-between gap-2">
              <span class="truncate text-[16px]" dir="auto">{{ r.item_name }}</span>
              <Pill :theme="badge(r).theme">{{ badge(r).label }}</Pill>
            </div>
            <p class="truncate text-[14px] text-hasr-muted">
              {{ r.warehouse_name }}<template v-if="r.location"> · <span class="ltr-text">{{ r.location }}</span></template>
              <template v-if="r.times_reported > 1"> · {{ __('reported {0} times', [r.times_reported]) }}</template>
            </p>
            <p v-if="r.resolution" class="text-[14px] text-hasr-secondary" dir="auto">{{ r.resolution }}</p>
          </div>
        </li>
      </ul>
    </section>

    <footer class="sticky bottom-0 bg-white px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3">
      <ScanToast :toast="toast" @dismiss="toast = null" />
    </footer>

    <CameraSheet v-model:open="cameraOpen" @scan="onScan" />
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import IconButton from '../components/IconButton.vue'
import Pill from '../components/Pill.vue'
import ItemThumb from '../components/ItemThumb.vue'
import ScanInput from '../components/ScanInput.vue'
import ScanToast from '../components/ScanToast.vue'
import CameraSheet from '../components/CameraSheet.vue'
import { api, errorMessage } from '../api'
import { cachedApi } from '../offline'
import { __ } from '../i18n'
import { feedbackError, feedbackSuccess } from '../sound'

const router = useRouter()
const route = useRoute()
const warehouses = ref([])
const warehouse = ref(route.query.warehouse || '')
const item = ref(null)
const location = ref('')
const note = ref('')
const typed = ref('')
const typeOpen = ref(false)
const cameraOpen = ref(false)
const sending = ref(false)
const error = ref('')
const toast = ref(null)
const reports = ref([])
const loaded = ref(false)

function badge(r) {
  if (r.status === 'Resolved') return { theme: 'green', label: __('Counted') }
  if (r.status === 'Dismissed') return { theme: 'gray', label: __('Dismissed') }
  if (r.status === 'Counting') return { theme: 'blue', label: __('Being counted') }
  return { theme: 'orange', label: __('Reported') }
}

function reset() {
  item.value = null
  location.value = ''
  note.value = ''
  typed.value = ''
  error.value = ''
}

async function onScan(code) {
  code = (code || '').trim()
  if (!code || !warehouse.value) return
  error.value = ''
  try {
    const r = await api('items.resolve_barcode', { code })
    const itemCode = r.found ? r.item_code : code
    const details = await api('items.get_item_details', { item_code: itemCode })
    item.value = { item_code: details.name, item_name: details.item_name, image: (details.images || [])[0] || details.image }
    const here = (details.locations || []).find((l) => l.warehouse === warehouse.value)
    location.value = here ? here.location : ''
    typeOpen.value = false
    feedbackSuccess()
  } catch (e) {
    feedbackError()
    error.value = e && e.exc_type === 'DoesNotExistError' ? __('No item has this barcode or code: {0}', [code]) : errorMessage(e)
  }
}

async function send() {
  if (!item.value) return
  sending.value = true
  try {
    const r = await api('missing.report', { item_code: item.value.item_code, warehouse: warehouse.value, note: note.value })
    toast.value = {
      title: r.times_reported > 1 ? __('Added to the open report of {0}', [r.item_name]) : __('Reported: {0}', [r.item_name]),
      subtitle: __('The supervisor will have it counted.'),
    }
    feedbackSuccess()
    reset()
    await loadReports()
  } catch (e) {
    feedbackError()
    error.value = errorMessage(e)
  } finally {
    sending.value = false
  }
}

async function loadReports() {
  try {
    reports.value = await api('missing.my_reports')
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loaded.value = true
  }
}

onMounted(async () => {
  try {
    warehouses.value = (await cachedApi('warehouses', 'receiving.list_warehouses')).data
    if (!warehouse.value && warehouses.value.length === 1) warehouse.value = warehouses.value[0].name
  } catch (e) {
    error.value = errorMessage(e)
  }
  loadReports()
})
</script>
