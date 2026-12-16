<template>
  <div class="flex min-h-full flex-col">
    <header class="space-y-4 px-4 pt-4">
      <div class="flex items-start gap-3">
        <IconButton :label="__('Back')" @click="router.push({ name: 'Home', query: { tab: 'transfer' } })">
          <LucideChevronLeft class="size-5 rtl:-scale-x-100" />
        </IconButton>
        <div class="min-w-0 flex-1">
          <h1 class="truncate text-lg font-semibold" dir="auto">
            <template v-if="s">{{ s.stage === 'dispatch' ? __('To {0}', [s.to_warehouse_name]) : __('From {0}', [s.from_warehouse_name]) }}</template>
          </h1>
          <p v-if="s" class="truncate text-[15px] text-hasr-muted">
            <span class="ltr-text">{{ s.name }}</span><template v-if="s.material_request"> · <span class="ltr-text">{{ s.material_request }}</span></template>
          </p>
        </div>
        <button v-if="queue && queue.pending.value.length" type="button" class="flex h-11 shrink-0 items-center" :aria-label="__('Waiting to be sent')" @click="queueOpen = true">
          <Pill :theme="queue.offline.value || queue.paused.value || !online ? 'orange' : 'gray'">
            <LucideCloudOff v-if="queue.offline.value || queue.paused.value || !online" class="size-4" />
            <LucideLoader v-else class="size-4 animate-spin" />
            {{ __('{0} waiting', [queue.pending.value.length]) }}
          </Pill>
        </button>
        <Pill v-else-if="s" :theme="badge.theme">{{ badge.label }}</Pill>
      </div>

      <p v-if="loadError" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ loadError }}</p>
      <QueueNotice :queue="queue" />
      <template v-if="s">
        <div v-if="['Pending Approval', 'Pending Receipt Approval'].includes(s.status)" class="flex items-center gap-2 rounded-hasr bg-hasr-info-bg p-3 text-sm text-hasr-info">
          <LucideCheck class="size-4" />{{ __('Sent for approval. The supervisor reviews it.') }}
        </div>
        <div v-if="s.status === 'In Transit' && !s.can_start_receipt" class="flex items-center gap-2 rounded-hasr bg-hasr-info-bg p-3 text-sm text-hasr-info">
          <LucideTruck class="size-4" />{{ __('On the way to {0}. It is received there.', [s.to_warehouse_name]) }}
        </div>
        <p v-if="s.review_note && s.editable" class="rounded-hasr bg-hasr-warning-bg p-3 text-[15px] text-hasr-warning" dir="auto">
          <b>{{ __('Sent back') }}</b>: {{ s.review_note }}
        </p>
        <p v-if="s.stage === 'receipt' && s.editable" class="text-[15px] text-hasr-secondary">
          {{ __('Scan and count everything that arrived. Damaged units are counted apart.') }}
        </p>
        <ScanInput v-if="s.editable" :active="!sheetOpen" @scan="onScan" @camera="cameraOpen = true" @type="typeOpen = true" />
      </template>
    </header>

    <main v-if="s" class="flex-1 pb-4">
      <section v-if="s.stage === 'receipt' && (s.driver_name || s.vehicle_plate)" class="mx-4 mt-4 rounded-tile bg-hasr-surface2 p-3 text-[15px]">
        <p dir="auto">{{ __('Driver') }}: {{ s.driver_name || '-' }} · <span class="ltr-text">{{ s.vehicle_plate || '' }}</span></p>
      </section>

      <section v-if="requested.length" class="mt-4">
        <h2 class="flex items-center justify-between px-4 pb-2 text-[15px] font-medium text-hasr-secondary">
          <span>{{ __('Requested, still to load') }}</span>
          <span class="tabular">{{ requested.length }}</span>
        </h2>
        <ul class="border-t border-hasr-line">
          <li v-for="r in requested" :key="r.item_code">
            <button type="button" class="flex w-full items-center gap-3 border-b border-hasr-line px-4 py-3 text-start active:bg-hasr-surface2" :disabled="!s.editable" @click="openItem(r.item_code)">
              <ItemThumb :src="itemOf(r.item_code)?.image" :size="48" />
              <span class="min-w-0 flex-1 truncate text-[16px]" dir="auto">{{ itemOf(r.item_code)?.item_name || r.item_code }}</span>
              <span class="tabular text-[15px] text-hasr-muted">{{ __('{0} of {1}', [formatNumber(r.sent), formatNumber(r.expected)]) }}</span>
            </button>
          </li>
        </ul>
      </section>

      <section class="mt-4">
        <h2 class="flex items-center justify-between px-4 pb-2 text-[15px] font-medium text-hasr-secondary">
          <span>{{ s.stage === 'dispatch' ? __('On the truck') : __('Arrived') }}</span>
          <span class="tabular">{{ counted.length }}</span>
        </h2>
        <ul class="border-t border-hasr-line">
          <li v-for="l in counted" :key="l.key">
            <button type="button" class="flex w-full items-center gap-3 border-b border-hasr-line px-4 py-3 text-start active:bg-hasr-surface2" :disabled="!s.editable" @click="openLine(l)">
              <ItemThumb :src="itemOf(l.item_code)?.image" :size="48" />
              <span class="min-w-0 flex-1">
                <span class="block truncate text-[16px]" dir="auto">{{ l.item_name }}</span>
                <span class="block truncate text-[13px] text-hasr-muted">
                  <template v-if="l.batch_no"><span class="ltr-text">{{ l.batch_no }}</span></template>
                  <template v-if="s.stage !== 'dispatch' && l.damaged_qty > 0">
                    <template v-if="l.batch_no"> · </template><span class="text-hasr-danger">{{ __('{0} damaged', [formatNumber(l.damaged_qty)]) }}</span>
                  </template>
                </span>
              </span>
              <LucideLoader v-if="l.waiting" class="size-4 animate-spin text-hasr-muted" />
              <span class="tabular text-[17px] font-semibold">{{ formatNumber(s.stage === 'dispatch' ? l.dispatched_qty : l.received_qty) }}</span>
            </button>
          </li>
          <li v-if="!counted.length" class="p-8 text-center text-[15px] text-hasr-muted">
            {{ s.stage === 'dispatch' ? __('Scan what goes on the truck.') : s.editable ? __('Scan what arrived.') : __('Nothing counted yet.') }}
          </li>
        </ul>
      </section>
    </main>

    <footer v-if="s && (s.editable || s.can_start_receipt)" class="sticky bottom-0 space-y-3 bg-white px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3">
      <ScanToast :toast="toast" @dismiss="toast = null" />
      <template v-if="s.can_start_receipt && !s.editable">
        <button type="button" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50" :disabled="busy" @click="startReceipt">
          {{ __('It arrived: start receiving') }}
        </button>
      </template>
      <template v-else-if="s.stage === 'dispatch'">
        <button type="button" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50" :disabled="!counted.length" @click="openFinish">
          {{ __('Hand over and send for approval') }}
        </button>
        <button type="button" class="h-11 w-full rounded-hasr bg-hasr-surface2 text-[15px] text-hasr-danger" @click="cancelOpen = true">{{ __('Cancel the transfer') }}</button>
      </template>
      <button v-else type="button" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white" @click="openFinish">
        {{ __('Finish receiving and send for approval') }}
      </button>
    </footer>

    <TransferSheet :item="activeItem" :entry="activeEntry" :lines="lines" :stage="s ? s.stage : ''" :reasons="s ? s.damage_reasons : []" @close="activeItem = null" @save="onSave" />
    <CameraSheet v-model:open="cameraOpen" @scan="onScan" />
    <QueueSheet v-model:open="queueOpen" :queue="queue" :describe="describeEntry" />

    <Sheet v-model:open="typeOpen" :label="__('Type item code')">
      <form class="space-y-3 pb-2" @submit.prevent="typed">
        <h2 class="text-lg font-semibold">{{ __('Type item code') }}</h2>
        <input v-model="typedCode" type="text" autocapitalize="off" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" :placeholder="__('Item code or barcode')" />
        <button type="submit" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50" :disabled="!typedCode.trim()">{{ __('Find') }}</button>
      </form>
    </Sheet>

    <Sheet v-model:open="finishOpen" :label="s && s.stage === 'dispatch' ? __('Hand over to the driver') : __('Finish receiving')">
      <div v-if="s && s.stage === 'dispatch'" class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('Hand over to the driver') }}</h2>
        <label class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('Driver') }}</span>
          <input v-model="driver" type="text" maxlength="140" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" dir="auto" />
        </label>
        <label class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('Vehicle plate') }}</span>
          <input v-model="plate" type="text" maxlength="40" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" dir="auto" />
        </label>
        <label class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('Seal number (optional)') }}</span>
          <input v-model="seal" type="text" maxlength="60" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" dir="ltr" />
        </label>
        <label class="flex h-14 cursor-pointer items-center gap-3 rounded-hasr bg-hasr-surface2 px-3 text-[15px]">
          <img v-if="sealPhoto" :src="sealPhoto" alt="" class="size-10 rounded object-cover" />
          <LucideCamera v-else class="size-5 text-hasr-secondary" />
          <span class="flex-1">{{ sealPhoto || s.has_seal_photo ? __('Seal photographed') : __('Photograph the seal (optional)') }}</span>
          <input type="file" accept="image/*" capture="environment" class="sr-only" @change="pickSeal" />
        </label>
        <p v-if="finishError" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ finishError }}</p>
        <button type="button" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50" :disabled="busy || !driver.trim() || !plate.trim()" @click="finish">
          {{ __('Send for approval') }}
        </button>
      </div>
      <div v-else class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('Finish receiving') }}</h2>
        <p class="text-[15px] text-hasr-secondary">{{ __('Everything that arrived is counted? The supervisor compares it with what was sent.') }}</p>
        <label class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('Seal number on the truck (if there is one)') }}</span>
          <input v-model="seal" type="text" maxlength="60" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" dir="ltr" />
        </label>
        <label class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('Note (optional)') }}</span>
          <input v-model="receiptNote" type="text" maxlength="1000" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" dir="auto" />
        </label>
        <p v-if="!counted.length" class="rounded-hasr bg-hasr-warning-bg p-3 text-sm text-hasr-warning">{{ __('Nothing is counted: everything is reported as missing.') }}</p>
        <p v-if="finishError" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ finishError }}</p>
        <button type="button" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50" :disabled="busy" @click="finish">
          {{ __('Send for approval') }}
        </button>
      </div>
    </Sheet>

    <Sheet v-model:open="cancelOpen" :label="__('Cancel the transfer')">
      <div class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('Cancel this transfer?') }}</h2>
        <p class="text-[15px] text-hasr-secondary">{{ __('Nothing leaves the stock. The goods stay where they are.') }}</p>
        <button type="button" class="h-12 w-full rounded-hasr bg-hasr-danger text-[16px] font-medium text-white" @click="cancelTransfer">{{ __('Cancel the transfer') }}</button>
        <button type="button" class="h-11 w-full rounded-hasr bg-hasr-surface2 text-[15px]" @click="cancelOpen = false">{{ __('Keep it') }}</button>
      </div>
    </Sheet>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import IconButton from '../components/IconButton.vue'
import Pill from '../components/Pill.vue'
import ItemThumb from '../components/ItemThumb.vue'
import ScanInput from '../components/ScanInput.vue'
import ScanToast from '../components/ScanToast.vue'
import CameraSheet from '../components/CameraSheet.vue'
import TransferSheet from '../components/TransferSheet.vue'
import Sheet from '../components/Sheet.vue'
import QueueNotice from '../components/QueueNotice.vue'
import QueueSheet from '../components/QueueSheet.vue'
import { api, errorMessage, isNetworkError, uuid4 } from '../api'
import { cachedApi, cacheWriter } from '../offline'
import { createScanQueue } from '../scanQueue'
import { __, formatNumber } from '../i18n'
import { resizePhoto } from '../photo'
import { findItem } from '../returns'
import { requestProgress, shownLines, transferBadge } from '../transfers'
import { session } from '../session'
import { feedbackError, feedbackSuccess, feedbackWarning } from '../sound'

const props = defineProps({ session: String })
const router = useRouter()

const s = ref(null)
const loadError = ref('')
const online = ref(navigator.onLine)
const queue = shallowRef(null)
const cameraOpen = ref(false)
const queueOpen = ref(false)
const typeOpen = ref(false)
const typedCode = ref('')
const finishOpen = ref(false)
const cancelOpen = ref(false)
const activeItem = ref(null)
const activeEntry = ref(null)
const toast = ref(null)
const driver = ref('')
const plate = ref('')
const seal = ref('')
const sealPhoto = ref('')
const receiptNote = ref('')
const busy = ref(false)
const finishError = ref('')
// items the phone learned from scans, beyond those of the transfer
const scanned = ref([])
let toastTimer = null

const sheetOpen = computed(() => !!(activeItem.value || cameraOpen.value || finishOpen.value || queueOpen.value || typeOpen.value || cancelOpen.value))
const lines = computed(() => (s.value ? shownLines(s.value.lines, queue.value?.pending.value, s.value.stage) : []))
const counted = computed(() =>
  lines.value.filter((l) => (s.value.stage === 'dispatch' ? l.dispatched_qty > 0 : l.received_qty > 0 || l.damaged_qty > 0)),
)
const requested = computed(() => {
  if (!s.value || s.value.stage !== 'dispatch') return []
  const progress = requestProgress(lines.value)
  return Object.entries(progress)
    .filter(([, p]) => p.sent < p.expected - 1e-6)
    .map(([item_code, p]) => ({ item_code, ...p }))
})
const badge = computed(() => transferBadge(s.value || {}, session.user))
const items = computed(() => [...scanned.value, ...(s.value?.items || [])])
const itemOf = (code) => items.value.find((i) => i.item_code === code)

function showToast(t) {
  toast.value = t
  clearTimeout(toastTimer)
  if (!t.sticky) toastTimer = setTimeout(() => (toast.value = null), t.error ? 6000 : 4000)
}

function describeEntry(q) {
  const a = q.args || {}
  const batch = a.batch_no ? ` · ${a.batch_no}` : ''
  return {
    title: (q._local && q._local.item_name) || a.item_code || '',
    subtitle: `${a.kind === 'damaged' ? __('Damaged') + ' · ' : ''}${formatNumber(a.qty)}${batch}`,
  }
}

async function load() {
  try {
    s.value = (await cachedApi(`transfer_${props.session}`, 'transfers.get_transfer', { name: props.session })).data
    loadError.value = ''
    driver.value = driver.value || s.value.driver_name || ''
    plate.value = plate.value || s.value.vehicle_plate || ''
  } catch (e) {
    loadError.value = errorMessage(e)
  }
  if (!queue.value) {
    queue.value = createScanQueue(`transfer_${props.session}`, onQueueResult)
    queue.value.flush()
  }
}

function onQueueResult({ answer, error }, entry) {
  if (error) {
    feedbackError()
    showToast({ title: errorMessage(error), subtitle: __('Not recorded: {0}', [entry._local?.item_name || entry.args?.item_code]), error: true, sticky: true })
    load()
    return
  }
  if (answer && answer.status === 'applied' && answer.session) s.value = answer.session
  else if (answer && answer.status === 'duplicate' && !queue.value.pending.value.length) load()
}

/** A requested item, or a line: the item sheet with what the server said of the item when it was scanned. */
function openItem(code, entry = {}) {
  const item = itemOf(code)
  if (!item) return
  activeEntry.value = { scanned: false, ...entry }
  activeItem.value = item
}

function openLine(l) {
  openItem(l.item_code, { batch_no: l.batch_no, kind: s.value.stage !== 'dispatch' && !(l.received_qty > 0) && l.damaged_qty > 0 ? 'damaged' : 'good' })
}

async function onScan(code) {
  code = (code || '').trim()
  cameraOpen.value = false
  typeOpen.value = false
  if (!code || !s.value || !s.value.editable) return
  let r
  try {
    r = await api('transfers.identify', { session: s.value.name, code })
  } catch (e) {
    // offline: what the phone already knows of this transfer's items
    const hit = isNetworkError(e) ? findItem(items.value, code) : null
    if (!hit) {
      feedbackError()
      showToast({ title: isNetworkError(e) ? __('Not on this phone, and there is no connection to look it up.') : errorMessage(e), error: true })
      return
    }
    feedbackSuccess()
    activeEntry.value = { batch_no: hit.batch_no, uom: hit.uom, scanned: true }
    activeItem.value = hit.item
    return
  }
  if (r.status !== 'item') {
    feedbackError()
    showToast({ title: r.message, error: true })
    return
  }
  scanned.value = [r.item, ...scanned.value.filter((i) => i.item_code !== r.item_code)]
  feedbackSuccess()
  activeEntry.value = { batch_no: r.batch_no, uom: r.uom, scanned: true }
  activeItem.value = r.item
}

function typed() {
  onScan(typedCode.value)
  typedCode.value = ''
}

function onSave(v) {
  activeItem.value = null
  const client_uuid = uuid4()
  const { item_name, ...args } = v
  queue.value.add({ method: 'transfers.set_line', client_uuid, args: { session: s.value.name, ...args, client_uuid } }, { item_name })
  feedbackSuccess()
  const title = !v.qty ? __('Cleared: {0}', [item_name]) : s.value.stage === 'dispatch' ? __('On the truck: {0}', [item_name]) : __('Counted: {0}', [item_name])
  showToast({ title, subtitle: v.qty ? `${formatNumber(v.qty)}${v.kind === 'damaged' ? ' · ' + __('Damaged') : ''}` : '' })
}

function openFinish() {
  finishError.value = ''
  seal.value = s.value.stage === 'dispatch' ? seal.value || s.value.seal_no || '' : seal.value || s.value.arrival_seal_no || ''
  finishOpen.value = true
}

async function pickSeal(event) {
  const file = event.target.files && event.target.files[0]
  event.target.value = ''
  if (file) sealPhoto.value = await resizePhoto(file, 1600, 0.85)
}

async function startReceipt() {
  busy.value = true
  try {
    s.value = await api('transfers.start_receipt', { session: s.value.name })
  } catch (e) {
    feedbackError()
    showToast({ title: errorMessage(e), error: true })
  } finally {
    busy.value = false
  }
}

async function finish() {
  if (queue.value.pending.value.length) {
    feedbackWarning()
    finishError.value = __('Connect to the network; it can be sent once everything on this phone is sent.')
    if (navigator.onLine) queue.value.flush()
    return
  }
  busy.value = true
  finishError.value = ''
  try {
    s.value =
      s.value.stage === 'dispatch'
        ? await api('transfers.finish_dispatch', {
            session: s.value.name,
            driver_name: driver.value,
            vehicle_plate: plate.value,
            seal_no: seal.value,
            seal_photo: sealPhoto.value || null,
          })
        : await api('transfers.finish_receipt', { session: s.value.name, arrival_seal_no: seal.value, note: receiptNote.value })
    finishOpen.value = false
    sealPhoto.value = ''
    showToast({ title: __('Sent for approval') })
  } catch (e) {
    finishError.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}

async function cancelTransfer() {
  try {
    await api('transfers.cancel_transfer', { session: s.value.name })
    router.push({ name: 'Home', query: { tab: 'transfer' } })
  } catch (e) {
    cancelOpen.value = false
    feedbackError()
    showToast({ title: errorMessage(e), error: true })
  }
}

const setOnline = () => {
  online.value = navigator.onLine
  if (online.value && queue.value) queue.value.flush()
}
const cache = cacheWriter()
watch(s, (v) => v && cache.write(`transfer_${v.name}`, v), { deep: true })
onMounted(() => {
  window.addEventListener('online', setOnline)
  window.addEventListener('offline', setOnline)
  load()
})
onBeforeUnmount(() => {
  window.removeEventListener('online', setOnline)
  window.removeEventListener('offline', setOnline)
  clearTimeout(toastTimer)
  cache.flush()
  if (queue.value) queue.value.stop()
})
</script>
