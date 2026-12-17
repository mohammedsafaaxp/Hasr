<template>
  <div class="flex min-h-full flex-col">
    <header class="space-y-3 px-4 pt-4">
      <div class="flex items-start gap-3">
        <IconButton :label="__('Back')" @click="router.push({ name: 'ReviewList' })">
          <LucideChevronLeft class="size-5 rtl:-scale-x-100" />
        </IconButton>
        <div class="min-w-0 flex-1">
          <h1 class="truncate text-lg font-semibold" dir="auto">{{ r ? r.supplier_name : '' }}</h1>
          <p v-if="r" class="truncate text-[15px] text-hasr-muted">
            <span class="ltr-text">{{ r.purchase_order }}</span> · {{ __('shipment {0}', [r.shipment_no]) }}
          </p>
        </div>
        <Pill v-if="!online" theme="orange"><LucideCloudOff class="size-4" />{{ __('Offline') }}</Pill>
        <IconButton :label="__('Refresh')" @click="load"><LucideRefreshCw class="size-5" :class="loading ? 'animate-spin' : ''" /></IconButton>
      </div>

      <p v-if="loadError" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ loadError }}</p>
      <div v-if="!r && !loadError" class="space-y-3" role="status" :aria-label="__('Loading…')">
        <div class="h-12 animate-pulse rounded-hasr bg-hasr-surface2" />
        <div v-for="n in 4" :key="n" class="h-16 animate-pulse rounded-hasr bg-hasr-surface2" />
      </div>
    </header>

    <main v-if="r" class="flex-1 space-y-4 px-4 pb-4 pt-1">
      <!-- the actions need the server: without a connection they are not offered, never queued -->
      <div v-if="!online" class="flex items-start gap-2 rounded-hasr bg-hasr-warning-bg p-3 text-sm text-hasr-warning" role="status">
        <LucideCloudOff class="mt-0.5 size-5 shrink-0" />
        <span>{{ cachedAt ? __('Saved {0}. Approving and deciding need a connection.', [cachedAt]) : __('Approving and deciding need a connection.') }}</span>
      </div>
      <p v-if="actionError" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger" role="alert">{{ actionError }}</p>
      <p v-if="done" class="rounded-hasr bg-hasr-success-bg p-3 text-sm text-hasr-success" role="status">{{ done }}</p>

      <!-- summary -->
      <section class="space-y-2 rounded-tile border border-hasr-line p-3">
        <div class="flex flex-wrap items-center gap-2">
          <Pill v-if="r.status !== 'Pending Approval'" :theme="r.status === 'Approved' ? 'green' : 'gray'">{{ __(r.status) }}</Pill>
          <Pill v-else :theme="r.match_problems.length ? 'orange' : 'green'">
            {{ r.match_problems.length ? __('To check: {0}', [formatNumber(r.match_problems.length)]) : __('Matches the order') }}
          </Pill>
          <span class="text-[14px] text-hasr-secondary">{{ __('{0} of {1} lines complete', [completeLines, r.lines.length]) }}</span>
        </div>
        <ul v-if="r.match_problems.length" class="list-disc space-y-0.5 ps-5 text-[14px] text-hasr-secondary">
          <li v-for="(p, i) in r.match_problems" :key="i">{{ p }}</li>
        </ul>
        <dl class="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[14px]">
          <dt class="text-hasr-muted">{{ __('Received by') }}</dt>
          <dd class="truncate"><bdi>{{ r.received_by_name || r.received_by }}</bdi><template v-if="waiting"> · {{ waiting }}</template></dd>
          <dt class="text-hasr-muted">{{ __('Supplier invoice') }}</dt>
          <dd class="ltr-text truncate">{{ r.supplier_invoice_no || '—' }}</dd>
          <template v-if="r.supplier_delivery_note">
            <dt class="text-hasr-muted">{{ __('Supplier delivery note') }}</dt>
            <dd class="ltr-text truncate">{{ r.supplier_delivery_note }}</dd>
          </template>
          <template v-if="r.remaining_expected">
            <dt class="text-hasr-muted">{{ __('The rest of the order') }}</dt>
            <dd>{{ __(r.remaining_expected) }}</dd>
          </template>
          <template v-if="r.purchase_receipt">
            <dt class="text-hasr-muted">{{ __('Purchase Receipt') }}</dt>
            <dd class="ltr-text truncate">{{ r.purchase_receipt }}</dd>
          </template>
        </dl>
      </section>

      <!-- decisions -->
      <section v-if="actions.pending" class="space-y-2">
        <h2 class="text-[15px] font-semibold">{{ __('Needs your decision') }}</h2>
        <p v-if="!decisionCards" class="text-[14px] text-hasr-muted">{{ __('Nothing needs your decision.') }}</p>

        <div v-for="l in overLines" :key="l.po_item" class="space-y-3 rounded-tile border p-3" :class="l.over_allowance_state === 'Over' ? 'border-[#F5D5A8] bg-hasr-warning-bg' : 'border-hasr-line'">
          <div class="flex items-start gap-3">
            <button type="button" class="shrink-0" :aria-label="__('Photo')" @click="zoom(l.image)"><ItemThumb :src="l.image" :size="56" /></button>
            <div class="min-w-0 flex-1">
              <p class="text-[15px] font-medium" dir="auto">
                {{ __('{0}: received {1}, ordered {2}', [l.item_name, formatNumber(l.received_qty), formatNumber(l.pending_qty)]) }}
              </p>
              <p class="text-[14px] text-hasr-secondary">
                {{ l.over_allowance_state === 'Over'
                  ? __('{0} {1} over the {2}% over-receipt allowance', [formatNumber(overBy(l)), __(l.stock_uom), formatNumber(r.allowance[l.po_item] || 0)])
                  : __('Decision: {0}', [__(l.over_allowance_state)]) }}
              </p>
            </div>
          </div>
          <div v-if="actions.decide" class="grid grid-cols-2 gap-2">
            <button type="button" :class="btnSecondary" :disabled="busy || !online" @click="act('decide_line', { session: r.name, po_item: l.po_item, decision: 'Cap' })">
              {{ __('Accept {0}, return {1}', [formatNumber(capNumbers(l).keep), formatNumber(capNumbers(l).excess)]) }}
            </button>
            <button type="button" :class="btnPrimary" :disabled="busy || !online" @click="act('decide_line', { session: r.name, po_item: l.po_item, decision: 'Accept' })">
              {{ __('Accept all {0}', [formatNumber(l.received_qty)]) }}
            </button>
          </div>
        </div>

        <div v-for="m in openMismatches" :key="m.name" class="space-y-3 rounded-tile border border-[#F5D5A8] bg-hasr-warning-bg p-3">
          <div class="flex items-start gap-3">
            <button type="button" class="shrink-0" :aria-label="__('Photo')" @click="zoom(m.photo)"><ItemThumb :src="m.photo" :size="72" /></button>
            <div class="min-w-0 flex-1">
              <p class="text-[15px] font-medium" dir="auto">{{ __('Does not look like {0} · {1} units', [m.item_name || m.item_code, formatNumber(m.qty)]) }}</p>
              <p class="text-[14px] text-hasr-secondary">{{ m.note ? __('Note: {0}', [m.note]) : __('Compare the photo with the item.') }}</p>
              <button v-if="itemImage(m.po_item)" type="button" class="mt-1 inline-flex h-12 items-center gap-2 text-[14px] text-hasr-info" @click="zoom(itemImage(m.po_item))">
                <ItemThumb :src="itemImage(m.po_item)" :size="40" />{{ __('Photo of the ordered item') }}
              </button>
            </div>
          </div>
          <div v-if="actions.decide" class="grid grid-cols-2 gap-2">
            <button type="button" :class="btnSecondary" :disabled="busy || !online" @click="confirmWrong(m)">{{ __('Wrong item: remove it') }}</button>
            <button type="button" :class="btnPrimary" :disabled="busy || !online" @click="act('decide_mismatch', { name: m.name, decision: 'Correct' })">{{ __('It is the right item') }}</button>
          </div>
        </div>

        <div v-for="u in openUnknown" :key="u.name" class="space-y-3 rounded-tile border border-hasr-line p-3">
          <div class="flex items-start gap-3">
            <button type="button" class="shrink-0" :aria-label="__('Photo')" @click="zoom(u.photo || u.image)"><ItemThumb :src="u.photo || u.image" :size="72" /></button>
            <div class="min-w-0 flex-1">
              <p class="text-[15px] font-medium" dir="auto">
                {{ u.kind === 'Not on order'
                  ? __('{0} is not on the order · {1} units', [u.item_name || u.item_code, formatNumber(u.qty)])
                  : __('Unknown barcode {0} · {1} units', [u.barcode, formatNumber(u.qty)]) }}
              </p>
              <p v-if="u.note" class="text-[14px] text-hasr-secondary">{{ __('Note: {0}', [u.note]) }}</p>
              <p v-if="u.kind === 'Not on order'" class="text-[14px] text-hasr-secondary">{{ __('Return it, or add it to the purchase order if you want it.') }}</p>
            </div>
          </div>
          <div v-if="actions.decide" class="grid grid-cols-2 gap-2">
            <template v-if="u.kind === 'Not on order'">
              <button type="button" :class="btnSecondary" :disabled="busy || !online" @click="confirm = { kind: 'dismiss', u }">{{ __('Return to supplier') }}</button>
              <button type="button" :class="btnPrimary" :disabled="busy || !online" @click="openAdd(u)">{{ __('Add to the purchase order') }}</button>
            </template>
            <template v-else>
              <button type="button" :class="btnSecondary" :disabled="busy || !online" @click="confirm = { kind: 'dismiss', u }">{{ __('Dismiss') }}</button>
              <button type="button" :class="btnPrimary" :disabled="busy || !online" @click="openLink(u)">{{ __('Link to item') }}</button>
            </template>
          </div>
        </div>
      </section>

      <!-- supplier invoice -->
      <section class="space-y-2">
        <h2 class="text-[15px] font-semibold">{{ __('Supplier invoice') }}</h2>
        <p v-if="!r.invoices.length" class="text-[14px] text-hasr-muted">{{ __('No supplier invoice was attached.') }}</p>
        <template v-else>
          <p class="text-[14px] text-hasr-muted">{{ __('Check the received quantities against it. It is attached to the Purchase Receipt on approval.') }}</p>
          <div class="flex flex-wrap gap-2">
            <template v-for="f in r.invoices" :key="f.name">
              <a v-if="isPdf(f)" :href="f.file_url" target="_blank" rel="noopener" class="flex size-24 flex-col items-center justify-center gap-1 rounded-tile border border-hasr-line bg-hasr-surface2 text-hasr-secondary">
                <LucideFileText class="size-7" /><span class="text-[12px]">{{ __('PDF') }}</span>
              </a>
              <button v-else type="button" class="size-24 overflow-hidden rounded-tile border border-hasr-line bg-hasr-surface2" :aria-label="__('Supplier invoice')" @click="zoom(f.file_url)">
                <img :src="f.file_url" alt="" class="h-full w-full object-cover" />
              </button>
            </template>
          </div>
        </template>
      </section>

      <!-- lines -->
      <section class="space-y-2">
        <h2 class="text-[15px] font-semibold">{{ __('Lines') }}</h2>
        <ul class="divide-y divide-hasr-line rounded-tile border border-hasr-line">
          <li v-for="l in lines" :key="l.po_item" class="flex items-start gap-3 p-3">
            <button type="button" class="shrink-0" :aria-label="__('Photo')" @click="zoom(l.image)"><ItemThumb :src="l.image" :size="56" /></button>
            <div class="min-w-0 flex-1 space-y-1">
              <div class="flex items-start justify-between gap-2">
                <p class="text-[15px] leading-snug" dir="auto">{{ l.item_name }}</p>
                <Pill :theme="lineStatus(l).theme">{{ statusLabel(l) }}</Pill>
              </div>
              <p class="text-[14px] text-hasr-secondary">
                <span class="tabular ltr-text font-semibold" :class="paid(l) > l.pending_qty ? 'text-hasr-warning' : 'text-hasr-ink'">{{ formatNumber(l.received_qty) }}</span>
                <span class="text-hasr-muted"> / </span>
                <span class="tabular">{{ __('Ordered {0}', [orderedText(l)]) }}</span>
              </p>
              <p v-if="l.free_qty" class="text-[13px] text-hasr-success">{{ __('{0} free (offer)', [formatNumber(l.free_qty)]) }}</p>
              <div v-if="l.rejected_qty" class="flex flex-wrap items-center gap-x-2 text-[13px] text-hasr-danger">
                <span>{{ __('{0} rejected: {1}', [formatNumber(l.rejected_qty), __(l.rejected_reason || '')]) }}</span>
                <span v-if="l.rejected_note" dir="auto">· {{ l.rejected_note }}</span>
                <button v-if="l.rejected_photo" type="button" class="inline-flex h-12 items-center gap-1 font-medium underline" @click="zoom(l.rejected_photo)">
                  <LucideImage class="size-4" />{{ __('Photo') }}
                </button>
              </div>
              <p v-if="l.batches && l.batches.length" class="text-[13px] text-hasr-secondary">
                {{ __('Expiry dates') }}:
                <span v-for="(b, i) in l.batches" :key="i" class="ltr-text tabular whitespace-nowrap">{{ i ? ' · ' : ' ' }}{{ displayDate(b.expiry_date) }} × {{ formatNumber(b.qty) }}</span>
              </p>
            </div>
          </li>
        </ul>
      </section>

      <a :href="`/app/hasr-receiving-session/${encodeURIComponent(r.name)}`" class="flex h-12 items-center justify-center gap-2 rounded-hasr text-[14px] text-hasr-secondary">
        <LucideExternalLink class="size-4" />{{ __('Open Desk') }}
      </a>
    </main>

    <!-- approve / send back -->
    <footer v-if="r && actions.pending" class="sticky bottom-0 space-y-2 border-t border-hasr-line bg-white px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3">
      <p v-if="actions.blockReason" class="flex items-start gap-2 rounded-hasr bg-hasr-surface2 p-3 text-[14px] text-hasr-secondary" role="status">
        <LucideLock class="mt-0.5 size-4 shrink-0" />{{ actions.blockReason }}
      </p>
      <p v-else-if="actions.decisionsLeft" class="text-[14px] text-hasr-warning">{{ __('Decide on the {0} items above first.', [formatNumber(actions.decisionsLeft)]) }}</p>
      <div v-if="actions.decide" class="flex gap-2">
        <button type="button" :class="[btnSecondary, 'flex-1']" :disabled="busy || !online" @click="sendBackOpen = true">{{ __('Send back') }}</button>
        <button
          v-if="actions.approve"
          type="button"
          :class="[btnPrimary, 'flex-[2]']"
          :disabled="busy || !online || actions.decisionsLeft > 0"
          @click="approveOpen = true"
        >
          {{ __('Approve') }}
        </button>
      </div>
      <p v-if="!online && actions.decide" class="text-center text-[13px] text-hasr-muted">{{ __('Approving and deciding need a connection.') }}</p>
    </footer>

    <Sheet v-model:open="approveOpen" :label="__('Approve and create Purchase Receipt')">
      <div v-if="r" class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('Approve and create Purchase Receipt') }}</h2>
        <p class="text-[15px] text-hasr-secondary">{{ __('A draft Purchase Receipt is created from this session. Stock changes only when the receipt is submitted.') }}</p>
        <label v-if="actions.submitOption" class="flex min-h-12 items-center gap-3 rounded-hasr bg-hasr-surface2 px-3 py-2">
          <input v-model="approveSubmit" type="checkbox" class="size-5 rounded" />
          <span class="text-[15px]">{{ __('Submit the Purchase Receipt now') }}</span>
        </label>
        <label v-if="actions.closeRestOption" class="flex min-h-12 items-start gap-3 rounded-hasr bg-hasr-surface2 px-3 py-2">
          <input v-model="approveCloseRest" type="checkbox" class="mt-1 size-5 rounded" />
          <span class="space-y-0.5">
            <span class="block text-[15px]">{{ __('Close the rest of the purchase order') }}</span>
            <span class="block text-[13px] text-hasr-muted">{{ __('The worker said the supplier will not send the rest. The order is closed when the Purchase Receipt is submitted.') }}</span>
          </span>
        </label>
        <button type="button" :class="[btnPrimary, 'w-full']" :disabled="busy || !online" @click="approve">{{ __('Approve') }}</button>
        <button type="button" :class="[btnSecondary, 'w-full']" @click="approveOpen = false">{{ __('Cancel') }}</button>
      </div>
    </Sheet>

    <Sheet v-model:open="sendBackOpen" :label="__('Send back')">
      <div class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('Send back') }}</h2>
        <label class="block space-y-1.5">
          <span class="text-[15px]">{{ __('What should the counter fix?') }}</span>
          <textarea v-model="sendBackNote" rows="3" dir="auto" class="w-full rounded-hasr border-0 bg-hasr-surface2 p-3 text-[15px]" />
        </label>
        <button type="button" :class="[btnPrimary, 'w-full']" :disabled="busy || !online || !sendBackNote.trim()" @click="sendBack">{{ __('Send back') }}</button>
        <button type="button" :class="[btnSecondary, 'w-full']" @click="sendBackOpen = false">{{ __('Cancel') }}</button>
      </div>
    </Sheet>

    <Sheet :open="!!linking" :label="__('Link to item')" @update:open="!$event && (linking = null)">
      <div v-if="linking" class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('Link barcode {0} to an item', [linking.barcode]) }}</h2>
        <p class="text-[14px] text-hasr-muted">{{ __('Only an item on this order can be linked.') }}</p>
        <div class="max-h-72 space-y-1 overflow-y-auto" role="radiogroup" :aria-label="__('Item')">
          <button
            v-for="l in r.lines"
            :key="l.po_item"
            type="button"
            role="radio"
            :aria-checked="linkItem === l.item_code"
            class="flex min-h-12 w-full items-center gap-3 rounded-hasr px-2 py-1 text-start"
            :class="linkItem === l.item_code ? 'bg-hasr-ink text-white' : 'bg-hasr-surface2'"
            @click="pickLinkItem(l)"
          >
            <ItemThumb :src="l.image" :size="40" />
            <span class="min-w-0 flex-1 truncate text-[15px]" dir="auto">{{ l.item_name }}</span>
          </button>
        </div>
        <label v-if="linkUoms.length > 1" class="block space-y-1.5">
          <span class="text-[15px]">{{ __('Barcode unit') }}</span>
          <select v-model="linkUom" class="h-12 w-full rounded-hasr border-0 bg-hasr-surface2 text-[15px]">
            <option v-for="u in linkUoms" :key="u.uom" :value="u.uom">{{ __(u.uom) }}{{ u.conversion_factor !== 1 ? ` (${formatNumber(u.conversion_factor)})` : '' }}</option>
          </select>
          <span class="block text-[13px] text-hasr-muted">{{ __('Leave empty when the barcode is on a single unit.') }}</span>
        </label>
        <button type="button" :class="[btnPrimary, 'w-full']" :disabled="busy || !online || !linkItem" @click="link">{{ __('Link') }}</button>
      </div>
    </Sheet>

    <Sheet :open="!!adding" :label="__('Add to the purchase order')" @update:open="!$event && (adding = null)">
      <div v-if="adding" class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold" dir="auto">{{ __('Add {0} to purchase order {1}', [adding.item_name || adding.item_code, r.purchase_order]) }}</h2>
        <p class="flex items-start gap-2 rounded-hasr bg-hasr-warning-bg p-3 text-[14px] text-hasr-warning">
          <LucideTriangleAlert class="mt-0.5 size-4 shrink-0" />{{ __('After adding to the order, another approver has to approve this shipment.') }}
        </p>
        <label class="block space-y-1.5">
          <span class="text-[15px]">{{ __('Quantity ({0})', [__(adding.stock_uom || '')]) }}</span>
          <input v-model="addQty" type="text" inputmode="decimal" dir="ltr" class="tabular h-12 w-full rounded-hasr border-0 bg-hasr-surface2 text-center text-lg" />
        </label>
        <label class="block space-y-1.5">
          <span class="text-[15px]">{{ __('Rate per {0}', [__(adding.stock_uom || '')]) }}</span>
          <input v-model="addRate" type="text" inputmode="decimal" dir="ltr" class="tabular h-12 w-full rounded-hasr border-0 bg-hasr-surface2 text-center text-lg" />
          <span class="block text-[13px] text-hasr-muted">{{ __("From the supplier's price list or the last purchase rate. Check it against the invoice.") }}</span>
        </label>
        <label v-if="adding.has_batch_no" class="block space-y-1.5">
          <span class="text-[15px]">{{ __('Expiry date') }}</span>
          <input v-model="addExpiry" type="date" class="h-12 w-full rounded-hasr border-0 bg-hasr-surface2 text-[15px]" />
        </label>
        <button
          type="button"
          :class="[btnPrimary, 'w-full']"
          :disabled="busy || !online || !String(addQty).trim() || (adding.has_batch_no && !addExpiry)"
          @click="addToOrder"
        >
          {{ __('Add to the order and receive') }}
        </button>
      </div>
    </Sheet>

    <Sheet :open="!!confirm" :label="__('Are you sure?')" @update:open="!$event && (confirm = null)">
      <div v-if="confirm" class="space-y-4 pb-2">
        <p class="text-[16px]">
          {{ confirm.kind === 'wrong' ? __('Remove this quantity from the receipt? It will not be received.') : __('Dismiss this barcode? Its quantity is not received.') }}
        </p>
        <button type="button" class="h-12 w-full rounded-hasr bg-hasr-danger text-[16px] font-medium text-white disabled:opacity-50" :disabled="busy || !online" @click="runConfirm">
          {{ confirm.kind === 'wrong' ? __('Wrong item: remove it') : confirm.u.kind === 'Not on order' ? __('Return to supplier') : __('Dismiss') }}
        </button>
        <button type="button" :class="[btnSecondary, 'w-full']" @click="confirm = null">{{ __('Cancel') }}</button>
      </div>
    </Sheet>

    <ImageZoom v-model:open="zoomOpen" :src="zoomSrc" />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import IconButton from '../components/IconButton.vue'
import ImageZoom from '../components/ImageZoom.vue'
import ItemThumb from '../components/ItemThumb.vue'
import Pill from '../components/Pill.vue'
import Sheet from '../components/Sheet.vue'
import { api, errorMessage, isNetworkError } from '../api'
import { cachedApi } from '../offline'
import { __, formatNumber, formatTime } from '../i18n'
import { displayDate } from '../expiry'
import { paid } from '../lines'
import { orderedText } from '../uom'
import { session as me } from '../session'
import { feedbackError } from '../sound'
import { capNumbers, isOverLine, isPdf, lineStatus, openDecisions, overBy, reviewActions, sortedLines, waitingLabel, waitingMinutes } from '../review'

const props = defineProps({ session: { type: String, required: true } })
const router = useRouter()

const btnPrimary = 'min-h-12 rounded-hasr bg-hasr-ink px-3 py-2 text-[15px] font-medium text-white disabled:opacity-40'
const btnSecondary = 'min-h-12 rounded-hasr bg-hasr-surface2 px-3 py-2 text-[15px] font-medium disabled:opacity-40'

const r = ref(null)
const loading = ref(false)
const loadError = ref('')
const actionError = ref('')
const done = ref('')
const busy = ref(false)
const online = ref(navigator.onLine)
const cachedAt = ref('')

const zoomOpen = ref(false)
const zoomSrc = ref('')
const approveOpen = ref(false)
const approveSubmit = ref(false)
const approveCloseRest = ref(false)
const sendBackOpen = ref(false)
const sendBackNote = ref('')
const linking = ref(null)
const linkItem = ref('')
const linkUom = ref('')
const linkUoms = ref([])
const adding = ref(null)
const addQty = ref('')
const addRate = ref('')
const addExpiry = ref('')
const confirm = ref(null)

const actions = computed(() => reviewActions(r.value, { online: online.value, canSubmitReceipt: me.canSubmitReceipt }))
const decisions = computed(() => openDecisions(r.value))
const overLines = computed(() => (r.value ? r.value.lines.filter(isOverLine) : []))
const openUnknown = computed(() => decisions.value.unknown)
const openMismatches = computed(() => decisions.value.mismatches)
const decisionCards = computed(() => overLines.value.length + openUnknown.value.length + openMismatches.value.length)
const lines = computed(() => (r.value ? sortedLines(r.value.lines) : []))
const completeLines = computed(() => (r.value ? r.value.lines.filter((l) => paid(l) >= l.pending_qty).length : 0))
const waiting = computed(() => (r.value && r.value.status === 'Pending Approval' ? waitingLabel(waitingMinutes(r.value.finished_at, new Date(), r.value.waiting_minutes)) : ''))

const itemImage = (poItem) => (r.value.lines.find((l) => l.po_item === poItem) || {}).image

function statusLabel(l) {
  const s = lineStatus(l)
  return {
    over: __('Over limit'),
    expiry: __('Expiry date needed'),
    whole: __('Not a whole unit'),
    mismatch: __('Does not match?'),
    none: __('Not received'),
    short: __('{0} short', [formatNumber(s.short)]),
    complete: __('Complete'),
  }[s.key]
}

function zoom(src) {
  if (!src) return
  zoomSrc.value = src
  zoomOpen.value = true
}

async function load() {
  loading.value = true
  try {
    const res = await cachedApi(`review_${props.session}`, 'receiving.get_review', { session: props.session })
    r.value = res.data
    cachedAt.value = res.offline ? formatTime(new Date(res.at)) : ''
    if (res.offline) online.value = false
    loadError.value = ''
  } catch (e) {
    loadError.value = errorMessage(e)
  } finally {
    loading.value = false
  }
}

const needsConnection = () => __('This needs a connection. Connect and try again.')

/** Every decision goes straight to the server (never queued) and the review is read again. */
async function act(method, args, message) {
  actionError.value = ''
  done.value = ''
  if (!online.value) {
    actionError.value = needsConnection()
    return null
  }
  busy.value = true
  try {
    const out = await api(`receiving.${method}`, args)
    if (message) done.value = typeof message === 'function' ? message(out) : message
    await load()
    return out || true
  } catch (e) {
    feedbackError()
    if (isNetworkError(e)) {
      online.value = navigator.onLine
      actionError.value = needsConnection()
    } else {
      actionError.value = errorMessage(e)
      await load()
    }
    return null
  } finally {
    busy.value = false
  }
}

function confirmWrong(m) {
  confirm.value = { kind: 'wrong', m }
}

async function runConfirm() {
  const c = confirm.value
  confirm.value = null
  if (c.kind === 'wrong') await act('decide_mismatch', { name: c.m.name, decision: 'Wrong' })
  else await act('dismiss_unknown_barcode', { name: c.u.name })
}

function openLink(u) {
  linking.value = u
  linkItem.value = ''
  linkUom.value = ''
  linkUoms.value = []
}

function pickLinkItem(l) {
  linkItem.value = l.item_code
  linkUoms.value = l.uoms || []
  linkUom.value = l.stock_uom
}

async function link() {
  const u = linking.value
  const line = r.value.lines.find((l) => l.item_code === linkItem.value)
  // the stock unit is "a single unit": sent empty, as in Desk
  const uom = line && linkUom.value !== line.stock_uom ? linkUom.value : null
  linking.value = null
  await act('link_unknown_barcode', { name: u.name, item_code: linkItem.value, uom }, __('Barcode linked'))
}

function openAdd(u) {
  adding.value = u
  addQty.value = String(u.qty || '')
  addRate.value = u.suggested_rate !== undefined && u.suggested_rate !== null ? String(u.suggested_rate) : ''
  addExpiry.value = ''
}

async function addToOrder() {
  const u = adding.value
  const ok = await act(
    'add_to_order',
    { name: u.name, qty: addQty.value, rate: addRate.value === '' ? null : addRate.value, expiry_date: addExpiry.value || null },
    __('Added to the purchase order'),
  )
  if (ok) adding.value = null
}

async function approve() {
  const submit = actions.value.submitOption && approveSubmit.value
  const out = await act(
    'approve',
    { session: r.value.name, submit: submit ? 1 : 0, close_rest: actions.value.closeRestOption && approveCloseRest.value ? 1 : 0 },
    (res) => (submit ? __('Purchase Receipt {0} submitted', [res.purchase_receipt]) : __('Purchase Receipt {0} created', [res.purchase_receipt])),
  )
  approveOpen.value = false
  if (out) cacheDrop()
}

async function sendBack() {
  const out = await act('send_back', { session: r.value.name, note: sendBackNote.value.trim() }, __('Sent back'))
  sendBackOpen.value = false
  if (out) {
    sendBackNote.value = ''
    cacheDrop()
  }
}

// the list on Home and the review list read again; this shipment no longer waits
function cacheDrop() {
  try {
    localStorage.removeItem('hasr_cache_review_queue')
  } catch (e) {
    /* nothing stored */
  }
}

watch(approveOpen, (open) => {
  if (!open || !r.value) return
  approveSubmit.value = false
  approveCloseRest.value = r.value.remaining_expected === 'Supplier will not send'
})

const setOnline = () => {
  online.value = navigator.onLine
  if (online.value) load()
}
onMounted(() => {
  window.addEventListener('online', setOnline)
  window.addEventListener('offline', setOnline)
  load()
})
onBeforeUnmount(() => {
  window.removeEventListener('online', setOnline)
  window.removeEventListener('offline', setOnline)
})
</script>
