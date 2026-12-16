<template>
  <Sheet :open="!!item" :label="item ? item.item_name : ''" @update:open="!$event && $emit('close')">
    <div v-if="item" class="space-y-4 pb-2">
      <div class="flex items-start gap-3">
        <ItemThumb :src="item.image" :size="72" />
        <div class="min-w-0 flex-1 space-y-0.5">
          <h2 class="text-lg font-semibold leading-snug" dir="auto">{{ item.item_name }}</h2>
          <p class="ltr-text text-[14px] text-hasr-muted">{{ item.item_code }}</p>
        </div>
        <IconButton :label="__('Close')" @click="$emit('close')"><LucideX class="size-5" /></IconButton>
      </div>

      <div v-if="step === 'batch'" class="space-y-3">
        <p class="text-center text-[15px] text-hasr-secondary">{{ receiving ? __('Which batch arrived?') : __('Which batch goes on the truck?') }}</p>
        <ul class="divide-y divide-hasr-line rounded-tile border border-hasr-line">
          <li v-for="b in batches" :key="b.batch_no">
            <button type="button" class="flex w-full items-center gap-3 px-3 py-3 text-start active:bg-hasr-surface2" @click="pickBatch(b.batch_no)">
              <span class="min-w-0 flex-1">
                <span class="ltr-text block text-[16px] font-medium">{{ b.batch_no }}</span>
                <span v-if="b.expiry_date" class="block text-[13px] text-hasr-muted">{{ __('Expires {0}', [displayDate(b.expiry_date)]) }}</span>
              </span>
              <span v-if="b.max !== undefined" class="tabular text-[14px] text-hasr-muted">{{ __('up to {0}', [formatNumber(b.max)]) }}</span>
              <LucideChevronRight class="size-5 text-hasr-muted rtl:-scale-x-100" />
            </button>
          </li>
          <li v-if="!batches.length" class="px-3 py-3 text-[15px] text-hasr-muted">
            {{ receiving ? __('This item has no batches in ERPNext.') : __('No batch of this item is on the shelf.') }}
          </li>
        </ul>
      </div>

      <div v-else class="space-y-3">
        <button v-if="item.has_batch_no" type="button" class="flex w-full items-center justify-between rounded-hasr bg-hasr-surface2 px-3 py-2 text-[15px]" @click="step = 'batch'">
          <span>{{ __('Batch') }} <b class="ltr-text">{{ batchNo }}</b><template v-if="batch && batch.expiry_date"> · {{ displayDate(batch.expiry_date) }}</template></span>
          <span class="text-hasr-info">{{ __('Change') }}</span>
        </button>

        <div v-if="receiving" class="flex justify-center gap-2" role="radiogroup" :aria-label="__('Condition')">
          <button
            v-for="k in ['good', 'damaged']"
            :key="k"
            type="button"
            role="radio"
            :aria-checked="k === kind"
            class="h-10 rounded-full px-4 text-[15px]"
            :class="k === kind ? 'bg-hasr-ink text-white' : 'bg-hasr-surface2'"
            @click="setKind(k)"
          >
            {{ k === 'good' ? __('In good condition') : __('Damaged') }}
          </button>
        </div>

        <p class="text-center text-[15px] text-hasr-secondary">
          {{ !receiving ? __('How many go on the truck?') : kind === 'damaged' ? __('How many arrived damaged?') : __('How many arrived in good condition?') }}
        </p>
        <p v-if="previous" class="-mt-2 text-center text-[13px] text-hasr-muted">
          {{ __('{0} {1} are recorded. Type the total again to change it.', [formatNumber(previous), __(item.stock_uom)]) }}
        </p>
        <p class="tabular text-center text-[44px] font-semibold leading-tight" dir="ltr">{{ qtyText || '0' }}</p>
        <div v-if="item.uoms && item.uoms.length > 1" class="flex justify-center">
          <div class="inline-flex gap-0.5 rounded-hasr bg-hasr-surface2 p-1" role="radiogroup" :aria-label="__('Unit')">
            <button
              v-for="u in item.uoms"
              :key="u.uom"
              type="button"
              role="radio"
              :aria-checked="u.uom === uom"
              class="rounded-[8px] px-3 py-1.5 text-[15px]"
              :class="u.uom === uom ? 'bg-white font-semibold shadow-sm' : ''"
              @click="uom = u.uom"
            >
              {{ __(u.uom) }}
            </button>
          </div>
        </div>
        <p class="min-h-5 text-center text-sm text-hasr-muted">
          <template v-if="cf !== 1">= {{ formatNumber(stockQty) }} {{ __(item.stock_uom) }}</template>
          <template v-if="cf !== 1 && limit !== null"> · </template>
          <template v-if="limit !== null">{{ __('up to {0} {1}', [formatNumber(limit), __(item.stock_uom)]) }}</template>
        </p>
        <p v-if="problem" class="text-center text-sm text-hasr-danger" role="alert">{{ problem }}</p>
        <Keypad :decimal="!item.whole_units || cf !== 1" @key="onKey" />

        <template v-if="kind === 'damaged'">
          <div class="flex flex-wrap gap-2" role="radiogroup" :aria-label="__('Why?')">
            <button
              v-for="r in reasons"
              :key="r"
              type="button"
              role="radio"
              :aria-checked="r === reason"
              class="h-10 rounded-full px-4 text-[15px]"
              :class="r === reason ? 'bg-hasr-ink text-white' : 'bg-hasr-surface2'"
              @click="reason = r"
            >
              {{ __(r) }}
            </button>
          </div>
          <input v-model="note" type="text" maxlength="140" :placeholder="__('Note (optional)')" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 px-3 text-[15px]" />
          <label class="flex h-12 cursor-pointer items-center gap-3 rounded-hasr bg-hasr-surface2 px-3 text-[15px]">
            <img v-if="photo" :src="photo" alt="" class="size-9 rounded object-cover" />
            <LucideCamera v-else class="size-5 text-hasr-secondary" />
            <span class="flex-1">{{ photo ? __('Photo taken') : hadPhoto ? __('Photo (optional)') : __('Take a photo of the damage') }}</span>
            <input type="file" accept="image/*" capture="environment" class="sr-only" @change="pick" />
          </label>
        </template>

        <button type="button" class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50" :disabled="!canSave" @click="save">
          {{ receiving ? __('Record') : __('Put on the truck') }}
        </button>
        <button v-if="previous" type="button" class="h-11 w-full rounded-hasr bg-hasr-surface2 text-[15px] text-hasr-danger" @click="remove">
          {{ receiving ? __('Clear this quantity') : __('Take off the truck') }}
        </button>
      </div>
    </div>
  </Sheet>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import Sheet from './Sheet.vue'
import Keypad from './Keypad.vue'
import ItemThumb from './ItemThumb.vue'
import IconButton from './IconButton.vue'
import { displayDate } from '../expiry'
import { __, formatNumber } from '../i18n'
import { resizePhoto } from '../photo'
import { fieldOf, lineKey, qtyProblem } from '../transfers'

// item: as the server describes it for the phone (loading: batches and max carry what may still be sent);
// entry: what opened it ({ batch_no, uom, kind, scanned }); lines: the transfer's lines as shown;
// stage: 'dispatch' or 'receipt'; reasons: why goods are damaged
const props = defineProps({ item: Object, entry: Object, lines: Array, stage: String, reasons: Array })
const emit = defineEmits(['close', 'save'])

const step = ref('qty')
const batchNo = ref('')
const kind = ref('good')
const uom = ref('')
const qtyText = ref('')
const fresh = ref(true)
const reason = ref('')
const note = ref('')
const photo = ref('')

const receiving = computed(() => props.stage === 'receipt')
const batches = computed(() => (props.item?.batches || []).filter((b) => b.max === undefined || b.max > 1e-6 || b.batch_no === batchNo.value))
const batch = computed(() => (props.item?.batches || []).find((b) => b.batch_no === batchNo.value) || null)
const line = computed(() => (props.lines || []).find((l) => (l.key || lineKey(l.item_code, l.batch_no)) === lineKey(props.item?.item_code, batchNo.value)))
const previous = computed(() => (line.value ? Number(line.value[fieldOf(props.stage, kind.value)]) || 0 : 0))
const hadPhoto = computed(() => !!(line.value && line.value.damage_photo))
// loading: what the shelf still has for this line (the server's figure counts the line's own quantity in)
const limit = computed(() => {
  if (receiving.value) return null
  const max = props.item?.has_batch_no ? batch.value?.max : props.item?.max
  return max === undefined || max === null ? null : Math.max(Math.round(max * 1e6) / 1e6, 0)
})
const cf = computed(() => props.item?.uoms?.find((u) => u.uom === uom.value)?.conversion_factor || 1)
const stockQty = computed(() => Math.round((Number(qtyText.value) || 0) * cf.value * 1e6) / 1e6)
const problem = computed(() => qtyProblem(stockQty.value, limit.value, props.item?.whole_units, props.item?.stock_uom))
const canSave = computed(
  () =>
    stockQty.value > 0 &&
    !problem.value &&
    (!props.item?.has_batch_no || batchNo.value) &&
    (kind.value !== 'damaged' || (reason.value && (photo.value || hadPhoto.value))),
)

watch(
  () => props.item,
  (item) => {
    if (!item) return
    const e = props.entry || {}
    uom.value = e.uom && item.uoms?.some((u) => u.uom === e.uom) ? e.uom : item.stock_uom
    const open = (item.batches || []).filter((b) => b.max === undefined || b.max > 1e-6)
    batchNo.value = e.batch_no || (item.has_batch_no && open.length === 1 ? open[0].batch_no : '')
    step.value = item.has_batch_no && !batchNo.value ? 'batch' : 'qty'
    kind.value = e.kind === 'damaged' && props.stage === 'receipt' ? 'damaged' : 'good'
    reason.value = ''
    note.value = ''
    photo.value = ''
    resetQty()
  },
  { immediate: true },
)

watch(line, (l) => {
  if (l && kind.value === 'damaged') {
    reason.value = reason.value || l.damage_reason || ''
    note.value = note.value || l.damage_note || ''
  }
})

function setKind(k) {
  kind.value = k
  resetQty()
  if (k === 'damaged' && line.value) {
    reason.value = line.value.damage_reason || ''
    note.value = line.value.damage_note || ''
  }
}

function resetQty() {
  qtyText.value = ''
  fresh.value = true
}

function pickBatch(b) {
  batchNo.value = b
  step.value = 'qty'
  resetQty()
}

function onKey(k) {
  const start = fresh.value && k !== 'del' ? '' : qtyText.value
  fresh.value = false
  if (k === 'del') qtyText.value = start.slice(0, -1)
  else if (k === '.') qtyText.value = start.includes('.') ? start : (start || '0') + '.'
  else qtyText.value = (start === '0' ? '' : start) + k
  qtyText.value = qtyText.value.slice(0, 9)
}

async function pick(event) {
  const file = event.target.files && event.target.files[0]
  event.target.value = ''
  if (file) photo.value = await resizePhoto(file, 1280, 0.8)
}

function payload(qty) {
  const damaged = kind.value === 'damaged'
  return {
    item_code: props.item.item_code,
    item_name: props.item.item_name,
    batch_no: props.item.has_batch_no ? batchNo.value : null,
    qty,
    kind: receiving.value ? kind.value : 'good',
    reason: damaged ? reason.value : null,
    note: damaged ? note.value : null,
    photo: damaged ? photo.value || null : null,
    scanned: props.entry?.scanned ? 1 : 0,
  }
}

function save() {
  emit('save', payload(stockQty.value))
}

function remove() {
  emit('save', payload(0))
}
</script>
