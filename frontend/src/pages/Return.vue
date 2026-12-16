<template>
  <div class="flex min-h-full flex-col">
    <header class="space-y-4 px-4 pt-4">
      <div class="flex items-start gap-3">
        <IconButton :label="__('Back')" @click="router.push({ name: 'Home', query: { tab: 'return' } })">
          <LucideChevronLeft class="size-5 rtl:-scale-x-100" />
        </IconButton>
        <div class="min-w-0 flex-1">
          <h1 class="truncate text-lg font-semibold" dir="auto">{{ s ? s.supplier_name : '' }}</h1>
          <p v-if="s" class="truncate text-[15px] text-hasr-muted">
            <span class="ltr-text">{{ s.name }}</span> · {{ s.from_rejected_warehouse ? __('Rejected goods') : s.warehouse_name }}
          </p>
        </div>
        <button v-if="queue && queue.pending.value.length" type="button" class="flex h-11 shrink-0 items-center" :aria-label="__('Waiting to be sent')" @click="queueOpen = true">
          <Pill :theme="queue.offline.value || queue.paused.value || !online ? 'orange' : 'gray'">
            <LucideCloudOff v-if="queue.offline.value || queue.paused.value || !online" class="size-4" />
            <LucideLoader v-else class="size-4 animate-spin" />
            {{ __('{0} waiting', [queue.pending.value.length]) }}
          </Pill>
        </button>
        <Pill v-else-if="!online" theme="orange"><LucideCloudOff class="size-4" />{{ __('Offline') }}</Pill>
      </div>

      <p v-if="loadError" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ loadError }}</p>
      <QueueNotice :queue="queue" />
      <template v-if="s">
        <div v-if="s.status === 'Pending Approval'" class="flex items-center gap-2 rounded-hasr bg-hasr-info-bg p-3 text-sm text-hasr-info">
          <LucideCheck class="size-4" />{{ __('Sent for approval. The supervisor reviews it.') }}
        </div>
        <p v-if="s.review_note && s.editable" class="rounded-hasr bg-hasr-warning-bg p-3 text-[15px] text-hasr-warning" dir="auto">
          <b>{{ __('Sent back') }}</b>: {{ s.review_note }}
        </p>
        <ScanInput v-if="s.editable" :active="!sheetOpen" @scan="onScan" @camera="cameraOpen = true" @type="typeOpen = true" />
      </template>
    </header>

    <main v-if="s" class="flex-1 pb-4">
      <section v-for="g in groups" :key="g.type" class="mt-4">
        <h2 class="flex items-center justify-between px-4 pb-2 text-[15px] font-medium text-hasr-secondary">
          <span>{{ __('Suggested: {0}', [typeLabel(g.type)]) }}</span>
          <span class="tabular">{{ g.entries.length }}</span>
        </h2>
        <ul class="border-t border-hasr-line">
          <li v-for="c in g.entries" :key="lineKey(c.item_code, c.batch_no, c.return_type)">
            <button type="button" class="flex w-full items-center gap-3 border-b border-hasr-line px-4 py-3 text-start active:bg-hasr-surface2" @click="openCandidate(c)">
              <ItemThumb :src="itemOf(c.item_code)?.image" :size="48" />
              <span class="min-w-0 flex-1">
                <span class="block truncate text-[16px]" dir="auto">{{ itemOf(c.item_code)?.item_name || c.item_code }}</span>
                <span class="block truncate text-[13px] text-hasr-muted">
                  <template v-if="c.batch_no"><span class="ltr-text">{{ c.batch_no }}</span> · {{ __('Expires {0}', [displayDate(c.expiry_date)]) }}</template>
                  <template v-if="c.reason"> · {{ __(c.reason) }}</template>
                </span>
              </span>
              <span class="tabular text-[16px] font-semibold">{{ formatNumber(c.qty) }}</span>
            </button>
          </li>
        </ul>
      </section>

      <section class="mt-4">
        <h2 class="flex items-center justify-between px-4 pb-2 text-[15px] font-medium text-hasr-secondary">
          <span>{{ __('On the return') }}</span>
          <span class="tabular">{{ lines.length }}</span>
        </h2>
        <ul class="border-t border-hasr-line">
          <li v-for="l in lines" :key="l.key">
            <button type="button" class="flex w-full items-center gap-3 border-b border-hasr-line px-4 py-3 text-start active:bg-hasr-surface2" :disabled="!s.editable" @click="openLine(l)">
              <ItemThumb :src="itemOf(l.item_code)?.image" :size="48" />
              <span class="min-w-0 flex-1">
                <span class="block truncate text-[16px]" dir="auto">{{ l.item_name }}</span>
                <span class="block truncate text-[13px] text-hasr-muted">
                  {{ typeLabel(l.return_type) }}<template v-if="l.batch_no"> · <span class="ltr-text">{{ l.batch_no }}</span></template>
                  <template v-if="l.reason"> · {{ __(l.reason) }}</template>
                </span>
              </span>
              <LucideLoader v-if="l.waiting" class="size-4 animate-spin text-hasr-muted" />
              <span class="tabular text-[17px] font-semibold">{{ formatNumber(l.qty) }}</span>
            </button>
          </li>
          <li v-if="!lines.length" class="p-8 text-center text-[15px] text-hasr-muted">
            {{ s.from_rejected_warehouse ? __('Tap a suggestion, or scan what goes back.') : __('Tap a suggestion, or scan what is damaged or expired.') }}
          </li>
        </ul>
      </section>
    </main>

    <footer v-if="s && s.editable" class="sticky bottom-0 space-y-3 bg-white px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3">
      <ScanToast :toast="toast" @dismiss="toast = null" />
      <button type="button" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50" :disabled="!lines.length" @click="openFinish">
        {{ __('Hand over and send for approval') }}
      </button>
      <button type="button" class="h-11 w-full rounded-hasr bg-hasr-surface2 text-[15px] text-hasr-danger" @click="cancelOpen = true">{{ __('Cancel the return') }}</button>
    </footer>

    <ReturnSheet
      :item="activeItem"
      :entry="activeEntry"
      :lines="lines"
      :reasons="s ? s.damage_reasons : []"
      :from-rejected="!!(s && s.from_rejected_warehouse)"
      @close="activeItem = null"
      @save="onSave"
    />
    <CameraSheet v-model:open="cameraOpen" @scan="onScan" />
    <QueueSheet v-model:open="queueOpen" :queue="queue" :describe="describeEntry" />

    <Sheet v-model:open="typeOpen" :label="__('Type item code')">
      <form class="space-y-3 pb-2" @submit.prevent="typed">
        <h2 class="text-lg font-semibold">{{ __('Type item code') }}</h2>
        <input v-model="typedCode" type="text" autocapitalize="off" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" :placeholder="__('Item code or barcode')" />
        <button type="submit" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50" :disabled="!typedCode.trim()">{{ __('Find') }}</button>
      </form>
    </Sheet>

    <Sheet v-model:open="finishOpen" :label="__('Hand over and send for approval')">
      <div class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('Hand over to the supplier') }}</h2>
        <p class="text-[15px] text-hasr-secondary">{{ __('Who takes the goods? Photograph the paper the driver signed.') }}</p>
        <label class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('Driver') }}</span>
          <input v-model="driver" type="text" maxlength="140" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" dir="auto" />
        </label>
        <label class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('Vehicle plate') }}</span>
          <input v-model="plate" type="text" maxlength="40" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" dir="auto" />
        </label>
        <label class="flex h-14 cursor-pointer items-center gap-3 rounded-hasr bg-hasr-surface2 px-3 text-[15px]">
          <img v-if="paperPhoto" :src="paperPhoto" alt="" class="size-10 rounded object-cover" />
          <LucideCamera v-else class="size-5 text-hasr-secondary" />
          <span class="flex-1">{{ paperPhoto || s?.has_handover_photo ? __('Signed paper photographed') : __('Photograph the signed paper') }}</span>
          <input type="file" accept="image/*" capture="environment" class="sr-only" @change="pickPaper" />
        </label>
        <p v-if="finishError" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ finishError }}</p>
        <button
          type="button"
          class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50"
          :disabled="finishing || !driver.trim() || !(paperPhoto || (s && s.has_handover_photo))"
          @click="finish"
        >
          {{ __('Send for approval') }}
        </button>
      </div>
    </Sheet>

    <Sheet v-model:open="cancelOpen" :label="__('Cancel the return')">
      <div class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('Cancel this return?') }}</h2>
        <p class="text-[15px] text-hasr-secondary">{{ __('Nothing leaves the stock. The goods stay where they are.') }}</p>
        <button type="button" class="h-12 w-full rounded-hasr bg-hasr-danger text-[16px] font-medium text-white" @click="cancelReturn">{{ __('Cancel the return') }}</button>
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
import ReturnSheet from '../components/ReturnSheet.vue'
import Sheet from '../components/Sheet.vue'
import QueueNotice from '../components/QueueNotice.vue'
import QueueSheet from '../components/QueueSheet.vue'
import { api, errorMessage, isNetworkError, uuid4 } from '../api'
import { cachedApi, cacheWriter } from '../offline'
import { createScanQueue } from '../scanQueue'
import { displayDate } from '../expiry'
import { __, formatNumber } from '../i18n'
import { resizePhoto } from '../photo'
import { findItem, groupCandidates, lineKey, openCandidates, shownLines, typeLabel } from '../returns'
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
const paperPhoto = ref('')
const finishing = ref(false)
const finishError = ref('')
// items the phone learned from scans, beyond those of the return
const scanned = ref([])
let toastTimer = null

const sheetOpen = computed(() => !!(activeItem.value || cameraOpen.value || finishOpen.value || queueOpen.value || typeOpen.value || cancelOpen.value))
const lines = computed(() => shownLines(s.value?.lines, queue.value?.pending.value))
const groups = computed(() => (s.value && s.value.editable ? groupCandidates(openCandidates(s.value.candidates, lines.value)) : []))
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
    subtitle: `${typeLabel(a.return_type)} · ${formatNumber(a.qty)}${batch}`,
  }
}

async function load() {
  try {
    s.value = (await cachedApi(`return_${props.session}`, 'returns.get_session', { name: props.session })).data
    loadError.value = ''
    driver.value = driver.value || s.value.driver_name || ''
    plate.value = plate.value || s.value.vehicle_plate || ''
  } catch (e) {
    loadError.value = errorMessage(e)
  }
  if (!queue.value) {
    queue.value = createScanQueue(`return_${props.session}`, onQueueResult)
    queue.value.flush()
  }
}

function onQueueResult({ answer, error }, entry) {
  if (error) {
    feedbackError()
    showToast({ title: errorMessage(error), subtitle: __('Not on the return: {0}', [entry._local?.item_name || entry.args?.item_code]), error: true, sticky: true })
    load()
    return
  }
  if (answer && answer.status === 'applied' && answer.session) s.value = answer.session
  else if (answer && answer.status === 'duplicate' && !queue.value.pending.value.length) load()
}

/** A suggestion opens with its batch and kind; the item is confirmed by scanning it when it is handed over. */
function openCandidate(c) {
  const item = itemOf(c.item_code)
  if (!item) return
  activeEntry.value = { batch_no: c.batch_no, return_type: c.return_type, max: candidateMax(c), scanned: false }
  activeItem.value = item
}

function candidateMax(c) {
  const all = s.value?.candidates || []
  const hit = all.find((x) => lineKey(x.item_code, x.batch_no, x.return_type) === lineKey(c.item_code, c.batch_no, c.return_type))
  return hit ? hit.qty : undefined
}

function openLine(l) {
  const item = itemOf(l.item_code)
  if (!item) return
  activeEntry.value = { batch_no: l.batch_no, return_type: l.return_type, max: candidateMax(l), scanned: l.scanned }
  activeItem.value = item
}

async function onScan(code) {
  code = (code || '').trim()
  cameraOpen.value = false
  typeOpen.value = false
  if (!code || !s.value || !s.value.editable) return
  let r
  try {
    r = await api('returns.identify', { session: s.value.name, code })
  } catch (e) {
    // offline: what the phone already knows of this return (its suggestions and lines)
    const hit = isNetworkError(e) ? findItem(s.value.items, code) : null
    if (!hit) {
      feedbackError()
      showToast({ title: isNetworkError(e) ? __('Not on this phone, and there is no connection to look it up.') : errorMessage(e), error: true })
      return
    }
    const sugg = (s.value.candidates || []).find((c) => c.item_code === hit.item.item_code && (!hit.batch_no || c.batch_no === hit.batch_no))
    feedbackSuccess()
    activeEntry.value = { batch_no: hit.batch_no, uom: hit.uom, return_type: sugg?.return_type, max: sugg ? candidateMax(sugg) : undefined, scanned: true }
    activeItem.value = hit.item
    return
  }
  if (r.status !== 'item') {
    feedbackError()
    showToast({ title: r.message, error: true })
    return
  }
  scanned.value = [r.item, ...scanned.value.filter((i) => i.item_code !== r.item_code)]
  if (r.last_bought_from) feedbackWarning()
  else feedbackSuccess()
  activeEntry.value = { batch_no: r.batch_no, uom: r.uom, scanned: true, last_bought_from: r.last_bought_from }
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
  queue.value.add({ method: 'returns.set_line', client_uuid, args: { session: s.value.name, ...args, client_uuid } }, { item_name })
  feedbackSuccess()
  showToast({ title: v.qty ? __('On the return: {0}', [item_name]) : __('Taken off: {0}', [item_name]), subtitle: v.qty ? `${formatNumber(v.qty)} · ${typeLabel(v.return_type)}` : '' })
}

function openFinish() {
  finishError.value = ''
  finishOpen.value = true
}

async function pickPaper(event) {
  const file = event.target.files && event.target.files[0]
  event.target.value = ''
  if (file) paperPhoto.value = await resizePhoto(file, 1600, 0.85)
}

async function finish() {
  if (queue.value.pending.value.length) {
    feedbackWarning()
    finishError.value = __('Connect to the network; the return can be sent once everything on this phone is sent.')
    if (navigator.onLine) queue.value.flush()
    return
  }
  finishing.value = true
  finishError.value = ''
  try {
    s.value = await api('returns.finish_session', {
      session: s.value.name,
      driver_name: driver.value,
      vehicle_plate: plate.value,
      handover_photo: paperPhoto.value || null,
    })
    finishOpen.value = false
    paperPhoto.value = ''
    showToast({ title: __('Sent for approval') })
  } catch (e) {
    finishError.value = errorMessage(e)
  } finally {
    finishing.value = false
  }
}

async function cancelReturn() {
  try {
    await api('returns.cancel_session', { session: s.value.name })
    router.push({ name: 'Home', query: { tab: 'return' } })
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
watch(s, (v) => v && cache.write(`return_${v.name}`, v), { deep: true })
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
