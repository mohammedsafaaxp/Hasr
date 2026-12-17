<template>
  <div class="flex min-h-full flex-col">
    <header class="space-y-4 px-4 pt-4">
      <div class="flex items-start gap-3">
        <IconButton :label="__('Back')" @click="router.push({ name: 'Home' })">
          <LucideChevronLeft class="size-5 rtl:-scale-x-100" />
        </IconButton>
        <div class="min-w-0 flex-1">
          <h1 class="ltr-text truncate text-lg font-semibold">{{ s ? s.purchase_order : '' }}</h1>
          <p v-if="s" class="text-[15px] text-hasr-muted">
            <bdi>{{ s.supplier_name }}</bdi> · {{ __('shipment {0}', [s.shipment_no]) }}
          </p>
        </div>
        <button
          v-if="s && (s.editable || s.invoices.length)"
          type="button"
          class="relative inline-flex h-11 shrink-0 items-center gap-1.5 rounded-hasr bg-hasr-surface2 px-3 text-[14px]"
          :aria-label="__('Supplier invoice')"
          @click="invoiceOpen = true"
        >
          <LucideReceiptText class="size-5" />
          <span v-if="s.editable" class="hidden min-[400px]:inline">{{ __('Invoice') }}</span>
          <span v-if="s.invoices.length" class="tabular rounded-full bg-hasr-ink px-1.5 text-[12px] text-white">{{ s.invoices.length }}</span>
        </button>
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
      <div v-if="!s && !loadError" class="space-y-3" role="status" :aria-label="__('Loading…')">
        <div class="h-5 w-2/3 animate-pulse rounded bg-hasr-surface2" />
        <div class="h-1.5 animate-pulse rounded-full bg-hasr-surface2" />
        <div class="h-14 animate-pulse rounded-hasr bg-hasr-surface2" />
        <div v-for="n in 4" :key="n" class="flex items-center gap-3">
          <div class="size-[72px] shrink-0 animate-pulse rounded-tile bg-hasr-surface2" />
          <div class="h-10 flex-1 animate-pulse rounded bg-hasr-surface2" />
        </div>
      </div>

      <template v-if="s">
        <!-- sent back: what the supervisor wants fixed comes first -->
        <div
          v-if="s.status === 'Sent Back'"
          class="flex gap-2 rounded-hasr bg-hasr-danger-bg p-3 text-[15px] text-hasr-danger"
          role="alert"
        >
          <LucideUndo2 class="mt-0.5 size-5 shrink-0" />
          <div class="min-w-0 space-y-0.5">
            <p class="font-semibold">{{ __('Sent back by the supervisor') }}</p>
            <p v-if="s.review_note" class="whitespace-pre-line" dir="auto">{{ s.review_note }}</p>
          </div>
        </div>
        <div v-else-if="!s.editable" class="flex items-center gap-2 rounded-hasr bg-hasr-info-bg p-3 text-sm text-hasr-info">
          <Pill :theme="statusTheme">{{ __(s.status) }}</Pill>
          {{ s.status === 'Pending Approval' ? __('Sent for review. The supervisor will approve it.') : __('This shipment can no longer be changed.') }}
        </div>

        <div class="space-y-2">
          <div class="flex justify-between text-[15px] text-hasr-secondary">
            <span>{{ s.blind ? __('{0} of {1} items counted', [counts.done, lines.length]) : __('{0} of {1} items complete', [counts.done, lines.length]) }}</span>
            <span class="tabular">{{ formatNumber(percent, 0) }}%</span>
          </div>
          <div class="h-1.5 overflow-hidden rounded-full bg-hasr-line">
            <div class="h-full rounded-full bg-hasr-ink transition-all" :style="{ width: percent + '%' }" />
          </div>
        </div>

        <ScanInput
          v-if="s.editable"
          ref="scanInput"
          :active="!sheetOpen"
          @scan="onScanInput"
          @camera="cameraOpen = true"
          @type="openItemEntry()"
        />
        <div class="flex gap-1 rounded-hasr bg-hasr-surface2 p-1 text-[14px]" role="radiogroup" :aria-label="__('Scan mode')">
          <button
            v-for="m in scanModes"
            :key="m.value"
            type="button"
            role="radio"
            :aria-checked="scanMode === m.value"
            class="h-12 flex-1 rounded-[6px]"
            :class="scanMode === m.value ? 'bg-white font-medium shadow-sm' : 'text-hasr-secondary'"
            @click="setScanMode(m.value)"
          >
            {{ m.label }}
          </button>
        </div>

        <LastScanCard
          v-if="lastLine"
          :line="lastLine"
          :scan="lastScan"
          :editable="s.editable"
          @zoom="zoom"
          @mismatch="openMismatch(lastLine, lastScan.barcode, lastScan.conversion_factor)"
        />

        <div class="flex gap-2 overflow-x-auto pb-1">
          <button
            v-for="f in filters"
            :key="f.value"
            type="button"
            class="tabular h-12 shrink-0 rounded-full px-4 text-[15px]"
            :class="filterClass(f)"
            @click="filter = f.value"
          >
            {{ f.label }} {{ f.count }}
          </button>
        </div>
      </template>
    </header>

    <ul v-if="s" class="mt-2 flex-1 border-t border-hasr-line">
      <li
        v-for="l in shownLines"
        :key="l.po_item"
        :ref="(el) => (rowEls[l.po_item] = el)"
        class="flex items-start gap-3 border-b border-hasr-line px-4 py-3"
        :class="[isIssue(l) ? 'bg-hasr-warning-faint' : '', lastScan && lastScan.po_item === l.po_item ? 'outline outline-2 -outline-offset-2 outline-hasr-ink' : '']"
      >
        <button type="button" class="shrink-0" :aria-label="__('Photo')" @click="zoom(l.image)">
          <ItemThumb :src="l.image" :size="72" />
        </button>
        <button type="button" class="min-w-0 flex-1 space-y-0.5 text-start" @click="openLine(l)">
          <p class="text-[17px] leading-snug" dir="auto">{{ l.item_name }}</p>
          <p v-if="l.location" class="flex items-center gap-1 text-[13px] font-medium text-hasr-secondary">
            <LucideMapPin class="size-4 shrink-0" /><span class="ltr-text">{{ l.location }}</span>
          </p>
          <p v-for="b in barcodeRows(l).slice(0, 2)" :key="b.barcode" class="flex items-center gap-1.5 text-[15px]">
            <span class="ltr-text tabular font-medium">{{ b.barcode }}</span>
            <span class="whitespace-nowrap rounded bg-hasr-surface2 px-1.5 text-[12px] text-hasr-secondary">{{ b.unit }}</span>
          </p>
          <p v-if="!l.barcodes.length" class="ltr-text text-[15px] text-hasr-muted">{{ l.item_code }}</p>
          <p class="text-[13px] text-hasr-muted">
            <template v-if="!isBlind(l)">{{ __('Ordered {0}', [orderedText(l)]) }} · </template>{{ lineHint(l) }}
          </p>
          <p v-if="l.is_serial" class="flex items-center gap-1 text-[13px] font-medium text-hasr-warning">
            <LucideBan class="size-4 shrink-0" />{{ __('Has serial numbers — receive it in ERPNext') }}
          </p>
          <p v-else-if="l.rejected_qty" class="flex items-center gap-1 text-[13px] font-medium text-hasr-danger">
            <LucidePackageX class="size-4 shrink-0" />{{ rejectedText(l) }}<template v-if="l.rejected_reason"> · {{ __(l.rejected_reason) }}</template>
          </p>
        </button>
        <button type="button" class="tabular flex shrink-0 items-center gap-1.5 self-center text-[17px] font-semibold" :class="qtyClass(l)" @click="openLine(l)">
          <LucideTriangleAlert v-if="isIssue(l)" class="size-5" />
          <LucideCheck v-else-if="isDone(l)" class="size-5" />
          <span v-if="isBlind(l)" class="ltr-text">{{ formatNumber(l.received_qty) }}</span>
          <span v-else class="ltr-text">{{ formatNumber(paid(l)) }} / {{ formatNumber(l.pending_qty) }}</span>
        </button>
      </li>
      <li v-for="u in openUnknown" :key="u.name" class="flex items-center gap-3 border-b border-hasr-line bg-hasr-warning-faint px-4 py-3.5">
        <div class="flex size-12 shrink-0 items-center justify-center rounded-tile bg-hasr-warning-bg text-hasr-warning">
          <LucideScanBarcode class="size-6" />
        </div>
        <div class="min-w-0 flex-1">
          <p class="text-[17px]">{{ u.kind === 'Not on order' ? __('Not on this order') : __('Unknown barcode') }}</p>
          <p class="truncate text-[14px] text-hasr-muted">
            <span class="ltr-text">{{ u.kind === 'Not on order' ? u.item_code : u.barcode }}</span> · {{ __('waiting for the supervisor') }}
          </p>
        </div>
        <span class="tabular text-[17px] font-semibold text-hasr-warning">{{ formatNumber(u.qty) }}</span>
      </li>
    </ul>

    <footer v-if="s" class="sticky bottom-0 space-y-3 bg-white px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3">
      <ScanToast :toast="toast" @undo="undo" @dismiss="toast = null" />
      <button
        v-if="s.editable"
        type="button"
        class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white"
        @click="openFinish"
      >
        {{ __('Finish shipment and send for review') }}
      </button>
    </footer>

    <LineSheet
      :line="activeLine"
      :entry="lineEntry && activeLine && lineEntry.po_item === activeLine.po_item ? lineEntry : null"
      :session="s && s.name"
      :editable="s && s.editable"
      :expiry-warning-pct="s ? s.expiry_warning_pct : 0"
      :free-enabled="!!(s && s.free_qty_enabled)"
      :rejected-enabled="!!(s && s.rejected_enabled)"
      :rejection-reasons="(s && s.rejection_reasons) || []"
      @close="closeLine"
      @saved="onLineSaved"
      @updated="(session) => (s = session)"
      @queued="onLineQueued"
      @mismatch="(l, code) => openMismatch(l, code || (l.barcodes[0] && l.barcodes[0].barcode), 1)"
      @details="(code) => router.push({ name: 'ItemDetails', params: { itemCode: code } })"
    />
    <UnknownBarcodeSheet :barcode="unknownBarcode" :session="s && s.name" @close="unknownBarcode = ''" @sent="onUnknownSent" />
    <CameraSheet v-model:open="cameraOpen" @scan="onScanInput" />
    <NotOnOrderSheet :item="notOnOrder" @close="notOnOrder = null" @report="reportNotOnOrder" />
    <ItemEntrySheet v-model:open="itemEntryOpen" :lines="lines" :item-code="itemEntryCode" @confirm="onItemEntry" />
    <FinishSheet v-if="s" v-model:open="finishOpen" :session="s" @finished="onFinished" />
    <InvoiceSheet v-if="s" v-model:open="invoiceOpen" :session="s" />
    <ImageZoom v-model:open="zoomOpen" :src="zoomSrc" />
    <QueueSheet v-model:open="queueOpen" :queue="queue" :describe="describeEntry" />
    <MismatchSheet
      :line="mismatch.line"
      :session="s && s.name"
      :barcode="mismatch.barcode"
      :default-qty="mismatch.qty"
      @close="mismatch = {}"
      @sent="onMismatchSent"
    />
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import IconButton from '../components/IconButton.vue'
import Pill from '../components/Pill.vue'
import ItemThumb from '../components/ItemThumb.vue'
import ScanInput from '../components/ScanInput.vue'
import ScanToast from '../components/ScanToast.vue'
import LineSheet from '../components/LineSheet.vue'
import UnknownBarcodeSheet from '../components/UnknownBarcodeSheet.vue'
import CameraSheet from '../components/CameraSheet.vue'
import FinishSheet from '../components/FinishSheet.vue'
import InvoiceSheet from '../components/InvoiceSheet.vue'
import LastScanCard from '../components/LastScanCard.vue'
import MismatchSheet from '../components/MismatchSheet.vue'
import NotOnOrderSheet from '../components/NotOnOrderSheet.vue'
import ItemEntrySheet from '../components/ItemEntrySheet.vue'
import ImageZoom from '../components/ImageZoom.vue'
import QueueNotice from '../components/QueueNotice.vue'
import QueueSheet from '../components/QueueSheet.vue'
import { barcodeRows, orderedText } from '../uom'
import { api, deviceId, errorMessage, uuid4 } from '../api'
import { __, formatNumber } from '../i18n'
import { feedbackError, feedbackSuccess, feedbackWarning } from '../sound'
import { createScanQueue, queuedReceipts } from '../scanQueue'
import { applyQueuedCall, findLocal as findLine, isBlind, isDone, localScan, paid, rejectedText } from '../lines'
import { useWakeLock } from '../wakeLock'
import { cachedApi, cacheWriter } from '../offline'

const props = defineProps({ session: String, poItem: String })
const route = useRoute()
const router = useRouter()

const s = ref(null)
const loadError = ref('')
const filter = ref('all')
const toast = ref(null)
const unknownBarcode = ref('')
const cameraOpen = ref(false)
const finishOpen = ref(false)
const invoiceOpen = ref(false)
const zoomOpen = ref(false)
const zoomSrc = ref('')
const lastScan = ref(null)
const mismatch = ref({})
const queueOpen = ref(false)

function openMismatch(line, barcode, qty) {
  if (route.name === 'ReceiveLine') router.replace({ name: 'Receive', params: { session: props.session } })
  mismatch.value = { line, barcode, qty: qty || 1 }
}

function onMismatchSent(session) {
  s.value = session
  mismatch.value = {}
  showToast({ title: __('Sent to the supervisor') })
}
const rowEls = {}
const lastLine = computed(() => (lastScan.value ? lines.value.find((l) => l.po_item === lastScan.value.po_item) : null))

function zoom(src) {
  if (!src) return
  zoomSrc.value = src
  zoomOpen.value = true
}
const online = ref(navigator.onLine)
let toastTimer = null
// the screen stays on while the shipment can still be received
useWakeLock(() => !!(s.value && s.value.editable))

// the lines as the server last sent them, plus what the scans still waiting on the phone add: a scan shows at once
const lines = computed(() => {
  if (!s.value) return []
  const add = queue.value ? queuedReceipts(queue.value.pending.value) : {}
  return s.value.lines.map((l) => (add[l.po_item] ? { ...l, received_qty: l.received_qty + add[l.po_item] } : l))
})
const activeLine = computed(() => (props.poItem ? lines.value.find((l) => l.po_item === props.poItem) : null))
const sheetOpen = computed(
  () =>
    !!(activeLine.value || unknownBarcode.value || cameraOpen.value || queueOpen.value || finishOpen.value || invoiceOpen.value || zoomOpen.value || mismatch.value.line || notOnOrder.value || itemEntryOpen.value),
)
const openUnknown = computed(() => (s.value ? s.value.unknown_barcodes.filter((u) => u.status === 'Open') : []))

const isOver = (l) => ['Over', 'Accepted'].includes(l.over_allowance_state)
const isIssue = (l) => isOver(l) || l.needs_expiry || l.whole_unit_issue || l.mismatch_open
const counts = computed(() => {
  const all = lines.value
  const done = all.filter((l) => isDone(l) && !isIssue(l)).length
  const issues = all.filter(isIssue).length + openUnknown.value.length
  return { all: all.length, done, open: all.filter((l) => !isDone(l)).length, issues }
})
const percent = computed(() => (counts.value.all ? Math.round((counts.value.done / counts.value.all) * 100) : 0))
const filters = computed(() => {
  const list = [
    { value: 'all', label: __('All'), count: counts.value.all },
    { value: 'open', label: s.value && s.value.blind ? __('Not counted') : __('Open'), count: counts.value.open },
    { value: 'done', label: s.value && s.value.blind ? __('Counted') : __('Done'), count: counts.value.done },
  ]
  if (counts.value.issues) list.push({ value: 'issues', label: __('Issues'), count: counts.value.issues, warn: true })
  return list
})
const shownLines = computed(() => {
  const all = lines.value
  if (filter.value === 'open') return all.filter((l) => !isDone(l))
  if (filter.value === 'done') return all.filter((l) => isDone(l) && !isIssue(l))
  if (filter.value === 'issues') return all.filter(isIssue)
  // problems first, then lines still to do, then complete ones
  const rank = (l) => (isIssue(l) ? 0 : isDone(l) ? 2 : 1)
  return [...all].sort((a, b) => rank(a) - rank(b) || a.idx - b.idx)
})
const statusTheme = computed(() => ({ 'Pending Approval': 'orange', Approved: 'green', 'Sent Back': 'red' })[s.value.status] || 'gray')

function filterClass(f) {
  if (filter.value === f.value) return 'bg-hasr-ink text-white'
  return f.warn ? 'bg-hasr-warning-bg text-hasr-warning' : 'bg-hasr-surface2 text-hasr-secondary'
}

function lineHint(l) {
  if (isOver(l)) {
    const over = l.already_received_qty + paid(l) - l.allowed_qty
    return __('{0} over the limit', [formatNumber(Math.ceil(over))])
  }
  if (l.mismatch_open) return __('reported: does not match')
  if (l.whole_unit_issue) return __('whole {0} only', [__(l.uom)])
  if (l.needs_expiry) return __('expiry date needed')
  if (isBlind(l)) return l.received_qty ? __('counted') : __('not counted yet')
  if (!l.received_qty) return __('not scanned')
  const left = l.pending_qty - paid(l)
  const status = left > 0 ? __('{0} to go', [formatNumber(left)]) : __('complete')
  return l.free_qty ? `${status} · ${__('{0} free', [formatNumber(l.free_qty)])}` : status
}

function qtyClass(l) {
  if (isIssue(l)) return 'text-hasr-warning'
  if (isDone(l)) return 'text-hasr-success'
  return l.received_qty ? 'text-hasr-ink' : 'text-hasr-muted'
}

async function load() {
  try {
    const r = await cachedApi(`session_${props.session}`, 'receiving.get_session', { name: props.session })
    s.value = r.data
    loadError.value = ''
  } catch (e) {
    loadError.value = errorMessage(e)
  }
  if (!queue.value || queue.value.session !== props.session) {
    if (queue.value) queue.value.stop()
    queue.value = { ...createScanQueue(props.session, onQueueResult), session: props.session }
    queue.value.flush() // scans saved on this phone before a reload or a lost connection
  }
}

function mergeLines(lines) {
  if (!s.value || !lines) return
  const byItem = Object.fromEntries(lines.map((l) => [l.po_item, l]))
  s.value.lines = s.value.lines.map((l) => byItem[l.po_item] || l)
}

// t.sticky: stays until the worker taps it (a scan the server refused)
function showToast(t) {
  toast.value = t
  clearTimeout(toastTimer)
  if (!t.sticky) toastTimer = setTimeout(() => (toast.value = null), t.error ? 6000 : 8000)
}

const queue = shallowRef(null)

function scanBase() {
  return { client_uuid: uuid4(), session: s.value.name, session_type: 'Receiving', device_id: deviceId(), scanned_at: new Date().toISOString() }
}

const notOnOrder = ref(null)
const lineEntry = ref(null)
const itemEntryOpen = ref(false)
const itemEntryCode = ref('')
const scanMode = ref(readScanMode())
const scanModes = computed(() => [
  { value: 'qty', label: __('Scan, then quantity') },
  { value: 'each', label: __('Each scan = 1') },
])

// "scan, then quantity" is the default: the scan opens the item and the worker types how many
const SCAN_MODE_KEY = 'hasr_scan_mode_v2'

function readScanMode() {
  try {
    return localStorage.getItem(SCAN_MODE_KEY) || 'qty'
  } catch (e) {
    return 'qty'
  }
}

function setScanMode(mode) {
  scanMode.value = mode
  try {
    localStorage.setItem(SCAN_MODE_KEY, mode)
  } catch (e) {
    /* not remembered */
  }
}

function onScanInput(code) {
  if (scanMode.value === 'qty') {
    cameraOpen.value = false
    openScanned(code)
  } else {
    onScan(code)
  }
}

/** The line a code belongs to, from what the phone already has: a barcode (with its unit) or the item code. */
function findLocal(code) {
  return findLine(lines.value, code)
}

// an item with serial numbers is never counted here: say so at once, with the error buzz
function refuseSerial(message) {
  feedbackError()
  showToast({ title: message, error: true, sticky: true })
}

// Scan, then quantity: open the item so the worker sees it and types how many; a wrong item is refused clearly.
async function openScanned(code) {
  code = (code || '').trim()
  if (!code || !s.value || !s.value.editable) return
  let hit = findLocal(code)
  if (!hit) {
    let r
    try {
      r = await api('receiving.identify', { session: s.value.name, code })
    } catch (e) {
      feedbackError()
      showToast({ title: errorMessage(e), error: true })
      return
    }
    if (r.status === 'line') hit = { line: lines.value.find((l) => l.po_item === r.po_item), uom: r.uom, expiry: r.expiry_date }
    else if (r.status === 'not_on_order') {
      feedbackError()
      notOnOrder.value = { ...r, qty: 1 }
      return
    } else if (r.status === 'unknown') {
      feedbackError()
      unknownBarcode.value = code
      return
    } else {
      feedbackError()
      showToast({ title: r.message, error: true })
      return
    }
  }
  if (!hit || !hit.line) return
  const seen = localScan(hit)
  if (seen.refused) return refuseSerial(seen.refused)
  feedbackSuccess()
  openLine(hit.line, { checked: true, uom: hit.uom, expiry: hit.expiry || null })
}

function reportNotOnOrder(qty) {
  const n = notOnOrder.value
  notOnOrder.value = null
  if (!n || !queue.value) return
  const which = n.barcode ? { barcode: n.barcode } : { barcode: null, item_code: n.item_code, uom: n.uom }
  queue.value.add({ ...scanBase(), ...which, qty, report_not_on_order: 1 })
}

function openItemEntry(code = '') {
  itemEntryCode.value = code
  itemEntryOpen.value = true
}

function onItemEntry({ item_code, uom, qty }) {
  itemEntryOpen.value = false
  if (s.value && s.value.editable && queue.value) queue.value.add({ ...scanBase(), barcode: null, item_code, uom, qty })
}

// Every scan goes into the queue at once: none is dropped while another is being sent.
// A barcode the phone knows counts on screen right away, offline too; if the server refuses it later, the count
// goes back and a message stays until the worker taps it.
function onScan(code, qty = 1, extra = {}) {
  if (!s.value || !s.value.editable || !queue.value) return
  const local = {}
  const hit = code ? findLocal(String(code).trim()) : null
  const seen = localScan(hit, qty)
  // the server refuses it too: not sent, not counted
  if (seen.refused) return refuseSerial(seen.refused)
  if (seen.optimistic) {
    local.optimistic = seen.optimistic
    lastScan.value = { po_item: hit.line.po_item, barcode: code, uom: hit.uom, conversion_factor: seen.conversion_factor }
    feedbackSuccess()
  }
  queue.value.add({ ...scanBase(), barcode: code, qty, ...extra }, local)
}

/** One waiting entry in words, for the waiting list. */
function describeEntry(q) {
  const line = (id) => lines.value.find((l) => l.po_item === id)
  if (q.method === 'receiving.set_line') {
    const l = line(q.args.po_item)
    return { title: l ? l.item_name : q.args.po_item, subtitle: __('Quantity typed: {0}', [formatNumber(q.args.received_qty)]) }
  }
  if (q.method === 'receiving.set_rejected') {
    const l = line(q.args.po_item)
    return { title: l ? l.item_name : q.args.po_item, subtitle: q.args.qty ? __('Damaged or rejected: {0}', [formatNumber(q.args.qty)]) : __('Damaged or rejected: none') }
  }
  if (q.undo_of) return { title: __('Undo a scan'), subtitle: '' }
  const o = q._local && q._local.optimistic
  const title = o ? o.item_name : q.item_code || q.barcode || ''
  const what = q.report_not_on_order ? __('Not on this order') : __('Scan')
  return { title, subtitle: `${what} · ${q.barcode || q.item_code || ''} × ${formatNumber(q.qty || 1)}` }
}

function undo(t) {
  if (queue.value) queue.value.add({ ...scanBase(), undo_of: t.undo })
}

async function onQueueResult({ result: r, lines: serverLines, answer, error }, scan) {
  if (error) {
    feedbackError()
    const o = scan._local && scan._local.optimistic
    showToast({ title: errorMessage(error), subtitle: o ? __('Not counted: {0}', [o.item_name]) : '', error: true, sticky: true })
    if (scan.method) load() // the server refused the line typed offline: show what it has
    return
  }
  if (scan.method) {
    s.value = answer
    return
  }
  mergeLines(serverLines)
  if (r.status === 'duplicate') return // a retry of a scan the server already counted
  if (scan.undo_of) {
    showToast({ title: r.status === 'applied' ? __('Scan undone') : r.message, error: r.status !== 'applied', sticky: r.status !== 'applied' })
    return
  }
  if (r.status === 'applied') {
    const line = lines.value.find((l) => l.po_item === r.po_item)
    if (line && isIssue(line)) feedbackWarning()
    else if (!scan._local?.optimistic) feedbackSuccess() // a scan shown at once has beeped already
    const isCase = r.conversion_factor !== 1
    showToast({
      title: isCase ? __('Added {0} {1} of {2}', [formatNumber(r.qty), __(r.uom), r.item_name]) : __('Added {0}', [r.item_name]),
      subtitle: isCase
        ? __('1 {0} = {1} {2}', [__(r.uom), formatNumber(r.conversion_factor), __(line ? line.stock_uom : '')])
        : !line || isBlind(line)
          ? __('Counted {0}', [formatNumber(r.received_qty)])
          : __('{0} of {1}', [formatNumber(r.received_qty), formatNumber(line.pending_qty)]),
      undo: r.client_uuid,
    })
    lastScan.value = { po_item: r.po_item, barcode: scan.barcode || scan.item_code, uom: r.uom, conversion_factor: r.conversion_factor }
    await nextTick()
    rowEls[r.po_item]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  } else if (r.status === 'exception') {
    showToast({ title: __('Sent to the supervisor'), subtitle: r.message })
    load() // show the exception in the list
  } else if (r.code === 'not_on_order') {
    feedbackError()
    notOnOrder.value = { ...r, qty: scan.qty || 1 }
  } else if (r.code === 'use_item_entry') {
    feedbackWarning()
    openItemEntry(r.item_code)
  } else if (r.code === 'unknown_barcode') {
    feedbackError()
    unknownBarcode.value = scan.barcode
  } else {
    feedbackError()
    const o = scan._local && scan._local.optimistic
    showToast({ title: r.message, subtitle: o ? __('Not counted: {0}', [o.item_name]) : '', error: true, sticky: true })
  }
}

function openLine(l, entry = null) {
  lineEntry.value = entry ? { po_item: l.po_item, ...entry } : null
  router.push({ name: 'ReceiveLine', params: { session: props.session, poItem: l.po_item } })
}

function closeLine() {
  if (route.name === 'ReceiveLine') router.replace({ name: 'Receive', params: { session: props.session } })
}

// saved on the phone without a connection: shown at once, sent in order when the connection is back
// calls: [{ method, args }]; photoLeft: a photo of damaged goods that was not kept (it needs a connection)
function onLineQueued(calls, { photoLeft = false } = {}) {
  if (!queue.value) return
  for (const c of calls) {
    queue.value.add({ method: c.method, client_uuid: uuid4(), args: c.args })
    const line = s.value.lines.find((l) => l.po_item === c.args.po_item)
    if (line) applyQueuedCall(line, c)
  }
  if (photoLeft) feedbackWarning()
  else feedbackSuccess()
  showToast({
    title: __('Saved on this phone'),
    subtitle: photoLeft
      ? __('It is sent when the connection is back. The photo needs a connection: add it again then.')
      : __('It is sent when the connection is back.'),
    sticky: photoLeft,
  })
  closeLine()
}

function onLineSaved(session) {
  s.value = session
  feedbackSuccess()
  closeLine()
}

async function onUnknownSent() {
  unknownBarcode.value = ''
  showToast({ title: __('Sent to the supervisor') })
  await load()
}

function openFinish() {
  if (queue.value && queue.value.pending.value.length) {
    feedbackWarning()
    showToast({ title: __('Not everything is sent yet'), subtitle: __('Connect to the network; the shipment can be finished once all scans are sent.'), error: true })
    if (navigator.onLine) queue.value.flush()
    return
  }
  finishOpen.value = true
}

function onFinished(session) {
  s.value = session
  finishOpen.value = false
  showToast({ title: __('Sent for review') })
}

const setOnline = () => {
  online.value = navigator.onLine
  if (online.value && queue.value) queue.value.flush()
}
watch(() => props.session, load)
// the whole shipment is saved for offline use at most once a second, not on every change
const cache = cacheWriter()
watch(s, (v) => v && cache.write(`session_${v.name}`, v), { deep: true })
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
