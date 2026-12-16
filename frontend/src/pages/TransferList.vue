<template>
  <main class="flex-1 pt-4">
    <div class="px-4 pb-3">
      <button type="button" class="flex h-12 w-full items-center justify-center gap-2 rounded-hasr bg-hasr-ink text-[16px] font-medium text-white" @click="openNew">
        <LucideArrowLeftRight class="size-5" />{{ __('New transfer to another warehouse') }}
      </button>
    </div>
    <p v-if="error" class="m-4 rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ error }}</p>

    <section>
      <div class="flex items-center justify-between border-b border-hasr-line px-4 pb-3 text-[15px] text-hasr-secondary">
        <span>{{ __('On the way to us') }}</span>
        <span class="tabular">{{ incoming.length }}</span>
      </div>
      <p v-if="loaded && !incoming.length" class="px-4 py-5 text-center text-[15px] text-hasr-muted">{{ __('Nothing is on the way.') }}</p>
      <ul>
        <li v-for="t in incoming" :key="t.name">
          <component
            :is="canOpenIncoming(t, session.user) ? 'button' : 'div'"
            :type="canOpenIncoming(t, session.user) ? 'button' : undefined"
            class="flex w-full items-center gap-3 border-b border-hasr-line px-4 py-4 text-start"
            :class="canOpenIncoming(t, session.user) ? 'active:bg-hasr-surface2' : 'bg-hasr-surface2/40'"
            @click="canOpenIncoming(t, session.user) && open(t)"
          >
            <LucideTruck class="size-6 shrink-0 text-hasr-secondary" />
            <div class="min-w-0 flex-1 space-y-1">
              <div class="flex items-center justify-between gap-2">
                <span class="truncate text-[17px]" dir="auto">{{ __('From {0}', [t.from_warehouse_name]) }}</span>
                <Pill :theme="transferBadge(t, session.user).theme">{{ transferBadge(t, session.user).label }}</Pill>
              </div>
              <p class="truncate text-[15px] text-hasr-muted">
                <span class="ltr-text">{{ t.name }}</span> · {{ t.to_warehouse_name }}
                <template v-if="t.received_by && t.received_by !== session.user"> · {{ t.received_by_name || t.received_by }}</template>
                <template v-else-if="t.vehicle_plate"> · <span class="ltr-text">{{ t.vehicle_plate }}</span></template>
              </p>
            </div>
            <LucideChevronRight v-if="canOpenIncoming(t, session.user)" class="size-5 shrink-0 text-hasr-muted rtl:-scale-x-100" />
          </component>
        </li>
      </ul>
    </section>

    <section class="mt-4">
      <div class="flex items-center justify-between border-b border-hasr-line px-4 pb-3 text-[15px] text-hasr-secondary">
        <span>{{ __('To send') }}</span>
        <span class="tabular">{{ toSend.length }}</span>
      </div>
      <p v-if="loaded && !toSend.length" class="px-4 py-5 text-center text-[15px] text-hasr-muted">
        {{ __('Goods for another branch are loaded here, scanned onto the truck.') }}
      </p>
      <ul>
        <li v-for="t in toSend" :key="t.name">
          <button type="button" class="flex w-full items-center gap-3 border-b border-hasr-line px-4 py-4 text-start active:bg-hasr-surface2" @click="open(t)">
            <div class="min-w-0 flex-1 space-y-1">
              <div class="flex items-center justify-between gap-2">
                <span class="truncate text-[17px]" dir="auto">{{ __('To {0}', [t.to_warehouse_name]) }}</span>
                <Pill :theme="transferBadge(t, session.user).theme">{{ transferBadge(t, session.user).label }}</Pill>
              </div>
              <p class="truncate text-[15px] text-hasr-muted">
                {{ t.from_warehouse_name }} · {{ t.lines === 1 ? __('1 item') : __('{0} items', [t.lines]) }}
                <template v-if="t.material_request"> · <span class="ltr-text">{{ t.material_request }}</span></template>
              </p>
            </div>
            <LucideChevronRight class="size-5 shrink-0 text-hasr-muted rtl:-scale-x-100" />
          </button>
        </li>
      </ul>
    </section>

    <Sheet v-model:open="newOpen" :label="__('New transfer to another warehouse')">
      <div class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('New transfer to another warehouse') }}</h2>
        <div v-if="requests.length" class="space-y-2">
          <span class="text-sm text-hasr-secondary">{{ __('Requested by a branch') }}</span>
          <ul class="max-h-48 divide-y divide-hasr-line overflow-y-auto rounded-tile border border-hasr-line">
            <li v-for="r in requests" :key="r.name">
              <button
                type="button"
                class="flex w-full items-center gap-2 px-3 py-3 text-start text-[15px]"
                :class="request === r.name ? 'bg-hasr-info-bg font-medium' : 'active:bg-hasr-surface2'"
                @click="pickRequest(r)"
              >
                <LucideCheck v-if="request === r.name" class="size-4 shrink-0 text-hasr-info" />
                <span class="min-w-0 flex-1 truncate"><span class="ltr-text">{{ r.name }}</span> · {{ r.to_warehouse }}</span>
                <span class="tabular text-[13px] text-hasr-muted">{{ r.item_count === 1 ? __('1 item') : __('{0} items', [r.item_count]) }}</span>
              </button>
            </li>
          </ul>
        </div>
        <label class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('From warehouse') }}</span>
          <select v-model="fromWarehouse" :disabled="!!request" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 text-[15px]">
            <option value="">{{ __('Choose a warehouse') }}</option>
            <option v-for="w in warehouses" :key="w.name" :value="w.name">{{ w.warehouse_name }}</option>
          </select>
        </label>
        <label class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('To warehouse') }}</span>
          <select v-model="toWarehouse" :disabled="!!request || !fromWarehouse" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 text-[15px]">
            <option value="">{{ __('Choose a warehouse') }}</option>
            <option v-for="w in destinations" :key="w.name" :value="w.name">{{ w.warehouse_name }}</option>
          </select>
        </label>
        <p v-if="startError" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ startError }}</p>
        <button
          type="button"
          class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50"
          :disabled="starting || !(request || (fromWarehouse && toWarehouse))"
          @click="start"
        >
          {{ __('Start loading') }}
        </button>
      </div>
    </Sheet>
  </main>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Pill from '../components/Pill.vue'
import Sheet from '../components/Sheet.vue'
import { api, errorMessage } from '../api'
import { cachedApi } from '../offline'
import { canOpenIncoming, transferBadge } from '../transfers'
import { session } from '../session'
import { feedbackError } from '../sound'

// the warehouses the worker may use, and the one chosen on the home page
const props = defineProps({ warehouses: { type: Array, default: () => [] }, warehouse: { type: String, default: '' } })
const router = useRouter()
const toSend = ref([])
const incoming = ref([])
const loaded = ref(false)
const error = ref('')
const newOpen = ref(false)
const requests = ref([])
const request = ref('')
const fromWarehouse = ref('')
const toWarehouse = ref('')
const destinations = ref([])
const starting = ref(false)
const startError = ref('')

async function load() {
  try {
    const r = await cachedApi('my_transfers', 'transfers.my_transfers')
    toSend.value = r.data.to_send
    incoming.value = r.data.incoming
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loaded.value = true
  }
}

function open(t) {
  router.push({ name: 'Transfer', params: { session: t.name } })
}

async function openNew() {
  request.value = ''
  fromWarehouse.value = props.warehouse || ''
  toWarehouse.value = ''
  startError.value = ''
  newOpen.value = true
  try {
    requests.value = await api('transfers.list_material_requests')
  } catch (e) {
    requests.value = []
  }
}

function pickRequest(r) {
  if (request.value === r.name) {
    request.value = ''
    return
  }
  request.value = r.name
  fromWarehouse.value = r.from_warehouse || ''
  toWarehouse.value = r.to_warehouse || ''
}

watch(fromWarehouse, async (w) => {
  if (!request.value) toWarehouse.value = ''
  destinations.value = []
  if (!w) return
  try {
    destinations.value = await api('transfers.list_destinations', { from_warehouse: w })
  } catch (e) {
    startError.value = errorMessage(e)
  }
  // a request's target is shown even when it is not in the list (it is checked on the server)
  if (toWarehouse.value && !destinations.value.some((d) => d.name === toWarehouse.value)) {
    destinations.value = [{ name: toWarehouse.value, warehouse_name: toWarehouse.value }, ...destinations.value]
  }
})

async function start() {
  starting.value = true
  startError.value = ''
  try {
    const s = await api('transfers.start_transfer', {
      from_warehouse: fromWarehouse.value || null,
      to_warehouse: toWarehouse.value || null,
      material_request: request.value || null,
    })
    newOpen.value = false
    router.push({ name: 'Transfer', params: { session: s.name } })
  } catch (e) {
    feedbackError()
    startError.value = errorMessage(e)
  } finally {
    starting.value = false
  }
}

const onVisible = () => document.visibilityState === 'visible' && load()
onMounted(() => {
  document.addEventListener('visibilitychange', onVisible)
  load()
})
onBeforeUnmount(() => document.removeEventListener('visibilitychange', onVisible))
defineExpose({ load })
</script>
