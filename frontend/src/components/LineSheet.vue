<template>
  <Sheet :open="!!line" :label="line ? line.item_name : ''" @update:open="!$event && $emit('close')">
    <div v-if="line" class="space-y-4 pb-2">
      <!-- the item, large while checking it: similar products look alike -->
      <div v-if="big" class="space-y-3">
        <div class="relative">
          <button
            type="button"
            class="flex h-52 w-full items-center justify-center overflow-hidden rounded-tile bg-hasr-surface2 text-hasr-muted"
            :aria-label="__('Enlarge photo')"
            :disabled="!line.image || imageFailed"
            @click="zoomOpen = true"
          >
            <img v-if="line.image && !imageFailed" :src="line.image" alt="" class="h-full w-full object-contain" @error="imageFailed = true" />
            <span v-else class="flex flex-col items-center gap-1 text-sm"><LucidePackage class="size-10" />{{ __('No photo') }}</span>
          </button>
          <span v-if="line.image && !imageFailed" class="pointer-events-none absolute bottom-2 end-2 flex size-9 items-center justify-center rounded-full bg-hasr-ink text-white">
            <LucideMaximize2 class="size-4" />
          </span>
          <IconButton class="absolute end-2 top-2 bg-white/90" :label="__('Close')" @click="$emit('close')"><LucideX class="size-5" /></IconButton>
        </div>
        <div class="space-y-1">
          <h2 class="text-xl font-semibold leading-tight" dir="auto">{{ line.item_name }}</h2>
          <p class="text-[13px] text-hasr-muted">
            <template v-if="line.brand">{{ line.brand }} · </template><span class="ltr-text">{{ line.item_code }}</span>
          </p>
          <p v-if="line.description" class="text-[15px] text-hasr-secondary" dir="auto">{{ line.description }}</p>
          <div class="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1">
            <span v-if="!blind" class="rounded-hasr bg-hasr-surface2 px-2.5 py-1 text-[15px] font-semibold">{{ __('Ordered {0}', [orderedText(line)]) }}</span>
            <button type="button" class="text-[13px] text-hasr-info" @click="$emit('details', line.item_code)">{{ __('Item details') }}</button>
          </div>
        </div>
      </div>
      <div v-else class="flex items-start gap-3">
        <button type="button" class="relative shrink-0" :aria-label="__('Enlarge photo')" @click="zoomOpen = !!line.image">
          <ItemThumb :src="line.image" :size="80" />
          <span v-if="line.image" class="absolute -bottom-1 -end-1 flex size-6 items-center justify-center rounded-full bg-hasr-ink text-white">
            <LucideMaximize2 class="size-3" />
          </span>
        </button>
        <div class="min-w-0 flex-1">
          <h2 class="text-[17px] font-semibold leading-tight" dir="auto">{{ line.item_name }}</h2>
          <p v-if="line.description" class="line-clamp-2 text-[13px] text-hasr-muted" dir="auto">{{ line.description }}</p>
          <p v-if="!blind" class="text-sm font-medium">{{ __('Ordered {0}', [orderedText(line)]) }}</p>
        </div>
        <IconButton :label="__('Close')" @click="$emit('close')"><LucideX class="size-5" /></IconButton>
      </div>

      <!-- read only once sent for review -->
      <div v-if="!editable" class="space-y-1 rounded-tile border border-hasr-line p-3 text-[15px]">
        <p>{{ __('Received quantity') }}: <span class="tabular font-semibold">{{ formatNumber(line.received_qty) }} {{ __(line.stock_uom) }}</span></p>
        <p v-if="line.rejected_qty" class="text-hasr-danger">
          {{ __('Rejected quantity') }}: <span class="tabular font-semibold">{{ formatNumber(line.rejected_qty) }} {{ __(line.stock_uom) }}</span>
          <template v-if="line.rejected_reason"> · {{ __(line.rejected_reason) }}</template>
        </p>
        <p v-for="b in line.batches" :key="b.expiry_date" class="text-sm text-hasr-muted">
          <span class="ltr-text tabular">{{ displayDate(b.expiry_date) }}</span> · {{ formatNumber(b.qty) }}
        </p>
      </div>

      <!-- hasr does not take serial numbers: no quantity step, the way to receive it instead -->
      <div v-else-if="line.is_serial" class="flex gap-3 rounded-tile bg-hasr-warning-bg p-4 text-hasr-warning" role="alert">
        <LucideBan class="mt-0.5 size-5 shrink-0" />
        <div class="space-y-1">
          <p class="font-semibold">{{ __('Has serial numbers — receive it in ERPNext') }}</p>
          <p class="text-sm">{{ serialMessage(line) }}</p>
        </div>
      </div>

      <template v-else>
        <div class="flex items-center gap-3">
          <button v-if="stepIndex > 0" type="button" class="text-sm text-hasr-secondary" @click="back">{{ __('Back') }}</button>
          <div class="flex flex-1 gap-1.5" aria-hidden="true">
            <span v-for="(s, i) in steps" :key="s" class="h-1 flex-1 rounded-full" :class="i <= stepIndex ? 'bg-hasr-ink' : 'bg-hasr-line'" />
          </div>
        </div>

        <!-- 1. check the item -->
        <div v-if="step === 'check'" class="space-y-3">
          <template v-if="!check">
            <p class="text-center text-[15px] text-hasr-secondary">{{ __('Scan the carton or the item to check it') }}</p>
            <button
              type="button"
              class="flex h-32 w-full flex-col items-center justify-center gap-2 rounded-tile border-2 border-dashed border-hasr-line bg-hasr-surface2 text-[16px] font-semibold"
              @click="cameraOpen = true"
            >
              <LucideScanBarcode class="size-9" />{{ __('Tap to scan') }}
            </button>
            <form class="space-y-1.5" @submit.prevent="checkBarcode(typed)">
              <label for="hasr-check-code" class="text-[13px] text-hasr-muted">{{ __('Or enter the barcode or item code') }}</label>
              <div class="flex gap-2">
                <!-- inputmode none until tapped: a hardware scanner types here without opening the phone keyboard -->
                <input
                  id="hasr-check-code"
                  ref="scanField"
                  v-model="typed"
                  type="text"
                  :inputmode="typing ? 'text' : 'none'"
                  autocomplete="off"
                  autocapitalize="off"
                  spellcheck="false"
                  enterkeyhint="go"
                  class="ltr-text h-12 min-w-0 flex-1 rounded-hasr border-0 bg-hasr-surface2 px-3 text-[16px]"
                  @pointerdown="startTyping"
                />
                <button type="submit" class="h-12 shrink-0 rounded-hasr bg-hasr-surface2 px-4 text-[15px] font-medium">{{ __('Check') }}</button>
              </div>
            </form>
          </template>
          <div v-else-if="check.ok" class="py-6 text-center text-hasr-success" role="status">
            <LucideCircleCheck class="mx-auto size-10" />
            <p class="mt-2 text-lg font-semibold">{{ __('Matches this item') }}</p>
            <p class="text-sm"><span class="ltr-text tabular">{{ check.barcode }}</span><template v-if="check.unit"> · {{ check.unit }}</template></p>
          </div>
          <div v-else class="space-y-3 rounded-tile bg-hasr-danger-bg p-4 text-hasr-danger" role="alert">
            <div class="flex items-start gap-2">
              <LucideCircleX class="mt-0.5 size-5 shrink-0" />
              <div>
                <p class="font-semibold">{{ __('This barcode is not for this item') }}</p>
                <p class="ltr-text tabular text-sm">{{ check.barcode }}</p>
              </div>
            </div>
            <div class="flex gap-2">
              <button type="button" class="h-11 flex-1 rounded-hasr bg-hasr-danger text-[15px] font-medium text-white" @click="$emit('mismatch', line, check.barcode)">
                {{ __('Report to the supervisor') }}
              </button>
              <button type="button" class="h-11 rounded-hasr bg-white px-4 text-[15px] font-medium text-hasr-ink" @click="resetCheck">{{ __('Scan again') }}</button>
            </div>
          </div>
        </div>

        <!-- 2. quantity -->
        <div v-else-if="step === 'qty'" class="space-y-3">
          <p class="text-center text-[15px] text-hasr-secondary">{{ __('How many did you receive?') }}</p>
          <p v-if="line.received_qty" class="-mt-2 text-center text-[13px] text-hasr-muted">
            {{ __('Counted so far: {0} {1}. Type the total.', [formatNumber(line.received_qty), __(line.stock_uom)]) }}
          </p>
          <div v-if="freeEnabled" class="grid grid-cols-2 gap-2">
            <button
              v-for="t in qtyTiles"
              :key="t.key"
              type="button"
              class="rounded-tile border-[1.5px] p-2 text-center"
              :class="target === t.key ? 'border-hasr-ink' : 'border-hasr-line'"
              :aria-pressed="target === t.key"
              @click="setTarget(t.key)"
            >
              <span class="block text-[13px] text-hasr-muted">{{ t.label }}</span>
              <span class="tabular block text-[34px] font-semibold leading-tight" dir="ltr">{{ t.value || '0' }}</span>
            </button>
          </div>
          <p v-else class="tabular text-center text-[44px] font-semibold leading-tight" dir="ltr">{{ qtyText || '0' }}</p>
          <div v-if="line.uoms.length > 1" class="flex justify-center">
            <div class="inline-flex gap-0.5 rounded-hasr bg-hasr-surface2 p-1" role="radiogroup" :aria-label="__('Unit')">
              <button
                v-for="u in line.uoms"
                :key="u.uom"
                type="button"
                role="radio"
                :aria-checked="u.uom === uom"
                class="rounded-[8px] px-3 py-1.5 text-[15px]"
                :class="u.uom === uom ? 'bg-white font-semibold shadow-sm' : ''"
                @click="setUom(u.uom)"
              >
                {{ __(u.uom) }}
              </button>
            </div>
          </div>
          <p class="min-h-5 text-center text-sm text-hasr-muted">
            <template v-if="cf !== 1">= {{ formatNumber(receivedStock) }} {{ __(line.stock_uom) }}</template>
            <template v-if="freeStock > 0 && freeStock <= receivedStock">
              {{ cf !== 1 ? ' · ' : '' }}{{ __('Paid: {0} {1}, free: {2}', [formatNumber(receivedStock - freeStock), __(line.stock_uom), formatNumber(freeStock)]) }}
            </template>
          </p>
          <p v-if="freeStock > receivedStock" class="text-center text-sm text-hasr-danger" role="alert">
            {{ __('The free quantity cannot be more than what was received.') }}
          </p>
          <button
            v-if="rejectedEnabled && (receivedStock - freeStock > 0 || rejectedStock > 0)"
            type="button"
            class="flex min-h-12 w-full items-center gap-2 rounded-hasr border px-3 py-2 text-start text-[15px]"
            :class="rejectedStock > 0 ? 'border-hasr-danger bg-hasr-danger-bg text-hasr-danger' : 'border-hasr-line'"
            @click="openRejected"
          >
            <LucidePackageX class="size-5 shrink-0" />
            <span class="min-w-0 flex-1">
              <span class="block font-medium">{{ __('Damaged or rejected') }}</span>
              <span v-if="rejectedStock > 0" class="block text-[13px]">
                {{ formatNumber(rejectedStock) }} {{ __(line.stock_uom) }}<template v-if="rejReason"> · {{ __(rejReason) }}</template>
              </span>
            </span>
            <LucideChevronRight class="size-5 shrink-0 rtl:-scale-x-100" />
          </button>
          <p v-if="rejectedError" class="text-center text-sm text-hasr-danger" role="alert">{{ rejectedError }}</p>
          <div v-if="wholeWarning" class="flex gap-2 rounded-hasr bg-hasr-warning-bg p-3 text-sm text-hasr-warning" role="alert">
            <LucideTriangleAlert class="mt-0.5 size-4 shrink-0" />
            <span>{{ wholeWarning }}</span>
          </div>
          <p v-if="overBy > 0" class="flex items-center justify-center gap-1.5 text-sm text-hasr-warning">
            <LucideTriangleAlert class="size-4" />
            {{ __('{0} over the limit. The supervisor will decide.', [formatNumber(overBy)]) }}
          </p>
          <Keypad decimal @key="onQtyKey" />
          <button
            v-if="line.has_batch_no && receivedStock > 0"
            type="button"
            class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50"
            :disabled="freeStock > receivedStock || !!rejectedError"
            @click="go('expiry')"
          >
            {{ __('Next') }}
          </button>
          <button
            v-else
            type="button"
            class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50"
            :disabled="saving || freeStock > receivedStock || !!rejectedError"
            @click="save"
          >
            {{ saving ? __('Saving…') : __('Save line') }}
          </button>
        </div>

        <!-- of what arrived, how much is damaged or refused: quantity, why, a note and a photo -->
        <div v-else-if="step === 'rejected'" class="space-y-3">
          <p class="text-center text-[15px] text-hasr-secondary">{{ __('How many are damaged or rejected?') }}</p>
          <p class="-mt-2 text-center text-[13px] text-hasr-muted">
            {{ __('Of {0} {1} received. They go to the rejected goods warehouse.', [formatNumber(round(receivedStock - freeStock)), __(line.stock_uom)]) }}
          </p>
          <p class="tabular text-center text-[44px] font-semibold leading-tight" dir="ltr">
            {{ rejText || '0' }} <span class="text-[20px] font-medium text-hasr-muted">{{ __(uom) }}</span>
          </p>
          <p v-if="cf !== 1" class="-mt-2 min-h-5 text-center text-sm text-hasr-muted">= {{ formatNumber(rejectedStock) }} {{ __(line.stock_uom) }}</p>
          <div class="flex flex-wrap justify-center gap-2" role="radiogroup" :aria-label="__('Why?')">
            <button
              v-for="r in rejectionReasons"
              :key="r"
              type="button"
              role="radio"
              :aria-checked="rejReason === r"
              class="h-12 rounded-full border px-4 text-[15px]"
              :class="rejReason === r ? 'border-hasr-ink bg-hasr-ink text-white' : 'border-hasr-line'"
              @click="rejReason = r"
            >
              {{ __(r) }}
            </button>
          </div>
          <div class="flex gap-3">
            <label class="min-w-0 flex-1 space-y-1">
              <span class="text-sm text-hasr-secondary">{{ __('Note (optional)') }}</span>
              <input v-model="rejNote" type="text" maxlength="140" class="h-12 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[16px]" dir="auto" />
            </label>
            <label class="flex size-[76px] shrink-0 cursor-pointer flex-col items-center justify-center gap-0.5 self-end overflow-hidden rounded-tile border border-dashed border-hasr-line bg-hasr-surface2 text-center">
              <img v-if="rejPhotoShown" :src="rejPhotoShown" alt="" class="h-full w-full object-cover" />
              <template v-else>
                <LucideCamera class="size-6 text-hasr-secondary" />
                <span class="text-[12px]">{{ __('Photo') }}</span>
              </template>
              <input type="file" accept="image/*" capture="environment" class="sr-only" :aria-label="__('Take a photo of the damage')" @change="pickRejectedPhoto" />
            </label>
          </div>
          <p v-if="rejectedError" class="text-center text-sm text-hasr-danger" role="alert">{{ rejectedError }}</p>
          <Keypad decimal @key="onRejectedKey" />
          <div class="flex gap-2">
            <button v-if="rejectedStock > 0 || line.rejected_qty" type="button" class="h-12 rounded-hasr bg-hasr-surface2 px-4 text-[15px] font-medium" @click="clearRejected">
              {{ __('None rejected') }}
            </button>
            <button
              type="button"
              class="h-12 flex-1 rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50"
              :disabled="!!rejectedError"
              @click="go('qty')"
            >
              {{ __('Confirm') }}
            </button>
          </div>
        </div>

        <!-- 3. expiry date -->
        <div v-else-if="step === 'expiry'" class="space-y-3">
          <p class="text-center text-[15px] text-hasr-secondary">{{ __('Expiry date') }}</p>
          <div class="mx-auto w-fit" dir="ltr">
            <p class="tabular flex items-center justify-center gap-2 text-[36px] font-semibold leading-tight">
              <template v-for="(p, i) in slots" :key="i">
                <span v-if="i" class="text-hasr-muted">/</span>
                <span class="inline-block w-[2ch] text-center" :class="p.includes('_') ? 'text-hasr-line' : ''">{{ p }}</span>
              </template>
            </p>
            <p class="flex justify-around text-[12px] text-hasr-muted">
              <span v-if="!monthOnly">{{ __('Day') }}</span><span>{{ __('Month') }}</span><span>{{ __('Year') }}</span>
            </p>
          </div>
          <p class="min-h-5 text-center text-sm" :class="dateStatus.cls" aria-live="polite">
            <template v-if="dateStatus.text">{{ dateStatus.text }}</template>
            <template v-else>
              {{ __('Type the digits on the pack, for example') }}
              <span class="ltr-text tabular font-semibold">{{ monthOnly ? '0327' : '150327' }}</span>
              = <span class="ltr-text tabular">{{ monthOnly ? '03/2027' : '15/03/2027' }}</span>
            </template>
          </p>
          <div class="flex flex-wrap justify-center gap-2">
            <button v-if="lastExpiry" type="button" class="h-12 rounded-full border border-hasr-line px-3 text-sm" @click="useLastExpiry">
              <span class="ltr-text tabular">{{ displayDate(lastExpiry) }}</span> {{ __('last date') }}
            </button>
            <button
              type="button"
              class="h-12 rounded-full border px-3 text-sm"
              :class="monthOnly ? 'border-hasr-ink bg-hasr-ink text-white' : 'border-hasr-line'"
              :aria-pressed="monthOnly"
              @click="toggleMonthOnly"
            >
              {{ __('Month and year only') }}
            </button>
          </div>

          <div v-if="dates.length" class="space-y-1.5">
            <div v-for="(b, i) in dates" :key="i" class="flex items-center gap-2 rounded-hasr bg-hasr-surface2 px-3 py-1.5 text-sm">
              <span class="ltr-text tabular flex-1">{{ displayDate(b.expiry_date) }}</span>
              <input
                v-model.number="b.qty"
                type="number"
                min="0"
                inputmode="decimal"
                class="tabular h-12 w-20 rounded-hasr border-0 bg-white text-center"
                :aria-label="__('Qty')"
              />
              <span class="text-hasr-muted">{{ __(line.stock_uom) }}</span>
              <IconButton :label="__('Remove')" @click="dates.splice(i, 1)"><LucideTrash2 class="size-4" /></IconButton>
            </div>
            <p class="text-sm text-hasr-muted">
              {{ __('The date above takes the rest: {0} {1}', [formatNumber(rest), __(line.stock_uom)]) }}
            </p>
          </div>

          <Keypad @key="onDateKey" />
          <p v-if="error" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ error }}</p>
          <div class="flex gap-2">
            <button type="button" class="h-12 rounded-hasr bg-hasr-surface2 px-3 text-[14px] font-medium disabled:opacity-50" :disabled="!entryIso" @click="addDate">
              {{ __('+ Another date') }}
            </button>
            <button
              type="button"
              class="h-12 flex-1 rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50"
              :disabled="saving || !canSaveDates || !!rejectedError"
              @click="save"
            >
              {{ saving ? __('Saving…') : __('Save line') }}
            </button>
          </div>
        </div>

        <p v-if="error && step !== 'expiry'" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ error }}</p>
      </template>
    </div>
    <ImageZoom v-model:open="zoomOpen" :src="line && line.image" />
    <CameraSheet v-model:open="cameraOpen" single @scan="checkBarcode" />
  </Sheet>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Sheet from './Sheet.vue'
import IconButton from './IconButton.vue'
import ItemThumb from './ItemThumb.vue'
import ImageZoom from './ImageZoom.vue'
import CameraSheet from './CameraSheet.vue'
import Keypad from './Keypad.vue'
import { api, errorMessage, isNetworkError } from '../api'
import { __, formatNumber, lang as langRef } from '../i18n'
import { barcodeRows, orderedText } from '../uom'
import { feedbackError, feedbackSuccess } from '../sound'
import { daysUntil, digitsToIso, displayDate, isoToDigits, slotParts } from '../expiry'
import { gtinCandidates, parseGs1 } from '../gs1'
import { isBlind, rejectedProblem, serialMessage } from '../lines'

// entry: how the line was opened from a scan ({ checked, uom }): the scan already checked the item and tells the unit
const props = defineProps({
  line: Object,
  entry: Object,
  session: String,
  editable: Boolean,
  expiryWarningPct: Number,
  freeEnabled: Boolean,
  rejectedEnabled: Boolean,
  rejectionReasons: { type: Array, default: () => [] },
})
const emit = defineEmits(['close', 'saved', 'updated', 'queued', 'details', 'mismatch'])

const step = ref('check')
const qtyText = ref('')
const freshQty = ref(true)
// with supplier offers on, the keypad types either the received total or the free part of it
const target = ref('qty')
const freeText = ref('')
const freshFree = ref(true)
// damaged or rejected: typed in the sheet's unit like the received quantity, sent in the stock unit
const rejText = ref('')
const freshRej = ref(true)
const rejReason = ref('')
const rejNote = ref('')
const rejPhoto = ref('') // a new photo (data URL); the one saved before is line.rejected_photo
const uom = ref('')
const dates = ref([])
const entry = ref('')
const freshEntry = ref(false)
const monthOnly = ref(false)
const saving = ref(false)
const error = ref('')
const zoomOpen = ref(false)
const cameraOpen = ref(false)
const check = ref(null)
const typed = ref('')
const typing = ref(false)
const scanField = ref(null)
const lastExpiry = ref('')
const imageFailed = ref(false)

// large item card while checking it (and once sent for review), compact next to the keypad
const big = computed(() => !props.editable || step.value === 'check' || !!props.line?.is_serial)
const steps = computed(() => (props.line?.has_batch_no ? ['check', 'qty', 'expiry'] : ['check', 'qty']))
const stepIndex = computed(() => steps.value.indexOf(step.value === 'rejected' ? 'qty' : step.value))
const cf = computed(() => props.line?.uoms.find((u) => u.uom === uom.value)?.conversion_factor || 1)
const qty = computed(() => Number(qtyText.value) || 0)
const receivedStock = computed(() => round(qty.value * cf.value))
const freeStock = computed(() => (props.freeEnabled ? round((Number(freeText.value) || 0) * cf.value) : 0))
const rejectedStock = computed(() => (props.rejectedEnabled ? round((Number(rejText.value) || 0) * cf.value) : 0))
const rejectedError = computed(() =>
  props.rejectedEnabled ? rejectedProblem({ rejected: rejectedStock.value, received: receivedStock.value, free: freeStock.value, reason: rejReason.value }) : '',
)
const rejPhotoShown = computed(() => rejPhoto.value || (props.line && props.line.rejected_photo) || '')
const rejectedChanged = computed(() => {
  const l = props.line
  if (!props.rejectedEnabled || !l) return false
  if (rejPhoto.value) return true
  if (Math.abs(rejectedStock.value - (l.rejected_qty || 0)) > 1e-6) return true
  if (!rejectedStock.value) return false
  return rejReason.value !== (l.rejected_reason || '') || rejNote.value.trim() !== (l.rejected_note || '')
})
const qtyTiles = computed(() => [
  { key: 'qty', label: __('Received (total)'), value: qtyText.value },
  { key: 'free', label: __('Of which free (offer)'), value: freeText.value },
])
// blind receiving: the worker is not told about going over the order; the supervisor sees it
const blind = computed(() => !!props.line && isBlind(props.line))
const overBy = computed(() => {
  if (!props.line || blind.value) return 0
  return round(props.line.already_received_qty + receivedStock.value - freeStock.value - props.line.allowed_qty)
})

// The Purchase Receipt stays in the order's unit, so a box line takes whole boxes only.
const wholeWarning = computed(() => {
  const l = props.line
  if (!l || !l.uom_must_be_whole) return ''
  const poCf = l.conversion_factor || 1
  const paid = receivedStock.value - freeStock.value
  if (Math.abs(paid / poCf - Math.round(paid / poCf)) < 1e-6) return ''
  const examples = [1, 2, 3].map((n) => formatNumber(n * poCf)).join(langRef.value === 'ar' ? '، ' : ', ')
  return __('This order is in {0} (1 {0} = {1} {2}). Enter whole {0} only: {3}… You cannot finish the shipment until this is fixed.', [
    __(l.uom),
    formatNumber(poCf),
    __(l.stock_uom),
    examples,
  ])
})

const slots = computed(() => slotParts(entry.value, monthOnly.value))
const entryIso = computed(() => digitsToIso(entry.value, monthOnly.value) || '')
const committed = computed(() => round(dates.value.reduce((sum, b) => sum + (Number(b.qty) || 0), 0)))
const rest = computed(() => round(receivedStock.value - committed.value))
const dateStatus = computed(() => {
  const iso = digitsToIso(entry.value, monthOnly.value)
  if (iso === null) return { cls: 'text-hasr-danger', text: __('This date does not exist.') }
  if (!iso) return { cls: '', text: '' }
  const left = daysUntil(iso)
  if (left < 0) return { cls: 'text-hasr-danger', text: __('Expired. Do not receive it.') }
  const life = props.line.shelf_life_in_days
  if (life && props.expiryWarningPct && left < (life * props.expiryWarningPct) / 100) {
    return { cls: 'text-hasr-warning', text: __('Short shelf life: {0} days left', [left]) }
  }
  return { cls: 'text-hasr-success', text: __('{0} days left', [left]) }
})
const entryUsable = computed(() => entryIso.value && daysUntil(entryIso.value) >= 0)
const canSaveDates = computed(() => {
  if (entry.value) return entryUsable.value && (!dates.value.length || rest.value > 0)
  return dates.value.length > 0 && Math.abs(rest.value) < 1e-6
})

function round(n) {
  return Math.round(n * 1000) / 1000
}

function checkedKey() {
  return `hasr_checked_${props.session}_${props.line.po_item}`
}

function remember(key, value) {
  try {
    localStorage.setItem(key, value)
  } catch (e) {
    /* not remembered */
  }
}

function recall(key) {
  try {
    return localStorage.getItem(key) || ''
  } catch (e) {
    return ''
  }
}

watch(
  () => props.line,
  (line, prev) => {
    if (!line) return
    if (prev && prev.po_item === line.po_item) return
    // open in the order's unit when the quantity fits it (boxes), otherwise in the stock unit
    const poCf = line.conversion_factor || 1
    const inPoUnit = line.uom && line.uom !== line.stock_uom && Math.abs(line.received_qty / poCf - Math.round(line.received_qty / poCf)) < 1e-6
    uom.value = inPoUnit && line.uoms.some((u) => u.uom === line.uom) ? line.uom : line.stock_uom
    const scannedUom = props.entry?.uom
    if (scannedUom && line.uoms.some((u) => u.uom === scannedUom)) uom.value = scannedUom
    qtyText.value = line.received_qty ? String(round(line.received_qty / cf.value)) : ''
    freshQty.value = true
    freeText.value = line.free_qty ? String(round(line.free_qty / cf.value)) : ''
    freshFree.value = true
    target.value = 'qty'
    rejText.value = line.rejected_qty ? String(round(line.rejected_qty / cf.value)) : ''
    freshRej.value = true
    rejReason.value = line.rejected_reason || ''
    rejNote.value = line.rejected_note || ''
    rejPhoto.value = ''
    const saved = line.batches || []
    dates.value = saved.slice(0, -1).map((b) => ({ ...b }))
    entry.value = saved.length ? isoToDigits(saved[saved.length - 1].expiry_date) : ''
    // a GS1 scan read the date from the carton: a new date goes in as a further row
    const scanned = props.entry?.expiry
    if (scanned && line.has_batch_no && daysUntil(scanned) >= 0 && !saved.some((b) => b.expiry_date === scanned)) {
      if (saved.length) dates.value.push({ ...saved[saved.length - 1] })
      entry.value = isoToDigits(scanned)
    }
    freshEntry.value = !!entry.value
    monthOnly.value = false
    lastExpiry.value = recall(`hasr_last_expiry_${line.item_code}`)
    if (lastExpiry.value && daysUntil(lastExpiry.value) < 0) lastExpiry.value = ''
    error.value = ''
    imageFailed.value = false
    check.value = null
    if (props.entry?.checked) remember(checkedKey(), '1')
    step.value = props.entry?.checked || recall(checkedKey()) ? 'qty' : 'check'
    if (line.is_serial) step.value = 'qty' // nothing to check: the sheet shows why it cannot be received here
    else if (step.value === 'check') focusScanField()
  },
  { immediate: true },
)

function go(next) {
  error.value = ''
  step.value = next
}

function back() {
  if (step.value === 'rejected') return go('qty')
  go(steps.value[stepIndex.value - 1])
  if (step.value === 'check') resetCheck()
}

// 1. check: the carton or the item must be this line's product
function checkBarcode(code) {
  code = (code || '').trim()
  typed.value = ''
  if (!code || !props.line) return
  const gs1 = parseGs1(code)
  const codes = gs1 && gs1.gtin ? gtinCandidates(gs1.gtin) : [code]
  const row = barcodeRows(props.line).find((b) => codes.includes(b.barcode))
  const ok = !!row || code.toUpperCase() === props.line.item_code.toUpperCase()
  if (ok && gs1 && gs1.expiry && props.line.has_batch_no && !entry.value && daysUntil(gs1.expiry) >= 0) entry.value = isoToDigits(gs1.expiry)
  check.value = { ok, barcode: code, unit: row ? row.unit : '' }
  if (!ok) return feedbackError()
  feedbackSuccess()
  remember(checkedKey(), '1')
  setTimeout(() => step.value === 'check' && check.value?.ok && go('qty'), 700)
}

function resetCheck() {
  check.value = null
  typed.value = ''
  typing.value = false
  focusScanField()
}

function focusScanField() {
  // after the sheet has taken focus itself, so a hardware scanner types into the field
  setTimeout(() => scanField.value?.focus({ preventScroll: true }), 100)
}

function startTyping() {
  if (typing.value) return
  typing.value = true
  scanField.value?.blur()
  setTimeout(() => scanField.value?.focus(), 0)
}

// 2. quantity
function typeDigit(text, k) {
  if (k === 'del') return text.slice(0, -1)
  if (k === '.') return text.includes('.') ? text : (text || '0') + '.'
  return ((text === '0' ? '' : text) + k).slice(0, 7)
}

function onQtyKey(k) {
  if (target.value === 'free') {
    freeText.value = typeDigit(freshFree.value ? '' : freeText.value, k)
    freshFree.value = false
    return
  }
  qtyText.value = typeDigit(freshQty.value ? '' : qtyText.value, k)
  freshQty.value = false
}

function setTarget(next) {
  target.value = next
  // the first digit replaces what is shown, like a calculator
  if (next === 'free') freshFree.value = true
  else freshQty.value = true
}

function setUom(next) {
  if (next === uom.value) return
  const stock = receivedStock.value
  const free = freeStock.value
  const rejected = rejectedStock.value
  uom.value = next
  qtyText.value = stock ? String(round(stock / cf.value)) : ''
  freeText.value = free ? String(round(free / cf.value)) : ''
  rejText.value = rejected ? String(round(rejected / cf.value)) : ''
  freshRej.value = true
  freshQty.value = true
  freshFree.value = true
}

// damaged or rejected
function openRejected() {
  freshRej.value = true
  go('rejected')
}

function onRejectedKey(k) {
  rejText.value = typeDigit(freshRej.value ? '' : rejText.value, k)
  freshRej.value = false
}

function clearRejected() {
  rejText.value = ''
  rejReason.value = ''
  rejNote.value = ''
  rejPhoto.value = ''
  go('qty')
}

function pickRejectedPhoto(event) {
  const file = event.target.files && event.target.files[0]
  event.target.value = ''
  if (!file) return
  const img = new Image()
  img.onload = () => {
    const scale = Math.min(1, 1600 / Math.max(img.width, img.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(img.width * scale)
    canvas.height = Math.round(img.height * scale)
    canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height)
    rejPhoto.value = canvas.toDataURL('image/jpeg', 0.85)
    URL.revokeObjectURL(img.src)
  }
  img.src = URL.createObjectURL(file)
}

function rejectedArgs() {
  const args = { session: props.session, po_item: props.line.po_item, qty: rejectedStock.value, reason: rejectedStock.value ? rejReason.value : null }
  if (rejectedStock.value) {
    args.note = rejNote.value.trim() || null
    if (rejPhoto.value) args.photo = rejPhoto.value
  }
  return args
}

// 3. expiry
function onDateKey(k) {
  if (k === '.') return
  // a date shown from before is replaced by the first digit typed, like the quantity
  const start = freshEntry.value && k !== 'del' ? '' : entry.value
  freshEntry.value = false
  entry.value = k === 'del' ? start.slice(0, -1) : (start + k).slice(0, monthOnly.value ? 4 : 6)
}

function toggleMonthOnly() {
  monthOnly.value = !monthOnly.value
  entry.value = ''
}

function useLastExpiry() {
  monthOnly.value = false
  entry.value = isoToDigits(lastExpiry.value)
  freshEntry.value = true
}

function addDate() {
  if (!entryUsable.value) return
  dates.value.push({ expiry_date: entryIso.value, qty: Math.max(rest.value, 0) })
  entry.value = ''
  monthOnly.value = false
}

function batchesToSend() {
  if (!props.line.has_batch_no || !receivedStock.value) return props.line.has_batch_no ? [] : null
  const list = dates.value.map((b) => ({ expiry_date: b.expiry_date, qty: Number(b.qty) || 0 }))
  if (entry.value) list.push({ expiry_date: entryIso.value, qty: dates.value.length ? rest.value : receivedStock.value })
  return list.filter((b) => b.qty > 0)
}

// The quantity first, then the damaged part of it: the server checks the rejected part against what was received.
async function save() {
  if (rejectedError.value) return
  saving.value = true
  error.value = ''
  const args = {
    session: props.session,
    po_item: props.line.po_item,
    received_qty: receivedStock.value,
  }
  if (props.freeEnabled) args.free_qty = freeStock.value
  const batches = batchesToSend()
  if (batches) args.batches = batches
  const calls = [{ method: 'receiving.set_line', args }]
  if (rejectedChanged.value) calls.push({ method: 'receiving.set_rejected', args: rejectedArgs() })
  let done = 0
  let session = null
  try {
    for (const c of calls) {
      session = await api(c.method, c.args)
      done++
      if (c.method === 'receiving.set_line' && batches && batches.length) {
        remember(`hasr_last_expiry_${props.line.item_code}`, batches[batches.length - 1].expiry_date)
      }
    }
    rejPhoto.value = ''
    emit('saved', session)
  } catch (e) {
    if (isNetworkError(e)) {
      // no connection: kept on the phone and sent in order with the scans. A photo is not kept in the queue:
      // phone storage is small and must keep the scans first, so the photo waits for a connection.
      if (!done && batches && batches.length) remember(`hasr_last_expiry_${props.line.item_code}`, batches[batches.length - 1].expiry_date)
      const left = calls.slice(done).map((c) => {
        if (!c.args.photo) return c
        const { photo, ...rest } = c.args
        return { ...c, args: rest }
      })
      const photoLeft = calls.slice(done).some((c) => c.args.photo)
      if (session) emit('updated', session)
      emit('queued', left, { photoLeft })
    } else {
      // the quantity may be saved and only the damaged part refused: the list shows what the server has
      if (session) emit('updated', session)
      error.value = e && e.messages ? errorMessage(e) : e.message || errorMessage(e)
    }
  } finally {
    saving.value = false
  }
}

// a hardware keyboard works on the keypad steps too
function onKeydown(event) {
  if (!props.line || !props.editable || cameraOpen.value || zoomOpen.value) return
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName)) return
  const key = event.key === 'Backspace' ? 'del' : event.key
  if (!/^[0-9.]$/.test(key) && key !== 'del') return
  if (step.value === 'qty') onQtyKey(key)
  else if (step.value === 'rejected') onRejectedKey(key)
  else if (step.value === 'expiry') onDateKey(key)
  else return
  event.preventDefault()
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>
