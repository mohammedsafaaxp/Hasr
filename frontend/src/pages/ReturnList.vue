<template>
  <main class="flex-1 pt-4">
    <div class="px-4 pb-3">
      <button type="button" class="flex h-12 w-full items-center justify-center gap-2 rounded-hasr bg-hasr-ink text-[16px] font-medium text-white" @click="openNew">
        <LucidePackageMinus class="size-5" />{{ __('New return to a supplier') }}
      </button>
    </div>
    <div class="flex items-center justify-between border-b border-hasr-line px-4 pb-3 text-[15px] text-hasr-secondary">
      <span>{{ __('Your returns') }}</span>
      <span class="tabular">{{ sessions.length }}</span>
    </div>
    <p v-if="error" class="m-4 rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ error }}</p>
    <p v-else-if="loaded && !sessions.length" class="p-8 text-center text-[15px] text-hasr-muted">
      {{ __('Expired, damaged or rejected goods that go back to a supplier are prepared here.') }}
    </p>
    <ul>
      <li v-for="s in sessions" :key="s.name">
        <button
          type="button"
          class="flex w-full items-center gap-3 border-b border-hasr-line px-4 py-4 text-start active:bg-hasr-surface2"
          @click="router.push({ name: 'Return', params: { session: s.name } })"
        >
          <div class="min-w-0 flex-1 space-y-1">
            <div class="flex items-center justify-between gap-2">
              <span class="truncate text-[17px]" dir="auto">{{ s.supplier_name || s.supplier }}</span>
              <Pill :theme="badge(s).theme">{{ badge(s).label }}</Pill>
            </div>
            <p class="truncate text-[15px] text-hasr-muted">
              {{ s.warehouse }} · {{ s.lines === 1 ? __('1 item') : __('{0} items', [s.lines]) }}
            </p>
          </div>
          <LucideChevronRight class="size-5 shrink-0 text-hasr-muted rtl:-scale-x-100" />
        </button>
      </li>
    </ul>

    <Sheet v-model:open="newOpen" :label="__('New return to a supplier')">
      <div class="space-y-4 pb-2">
        <h2 class="text-lg font-semibold">{{ __('New return to a supplier') }}</h2>
        <label v-if="rejectedWarehouse" class="flex items-center gap-3 rounded-hasr bg-hasr-surface2 p-3 text-[15px]">
          <input v-model="fromRejected" type="checkbox" class="size-5 rounded" />
          <span>{{ __('Rejected goods (from {0})', [rejectedWarehouse]) }}</span>
        </label>
        <label v-if="!fromRejected" class="block space-y-1">
          <span class="text-sm text-hasr-secondary">{{ __('From warehouse') }}</span>
          <select v-model="chosenWarehouse" class="h-11 w-full rounded-hasr border-0 bg-hasr-surface2 text-[15px]">
            <option value="">{{ __('Choose a warehouse') }}</option>
            <option v-for="w in warehouses" :key="w.name" :value="w.name">{{ w.warehouse_name }}</option>
          </select>
        </label>
        <div class="space-y-2">
          <span class="text-sm text-hasr-secondary">{{ __('Supplier') }}</span>
          <label class="flex h-11 items-center gap-2 rounded-hasr bg-hasr-surface2 px-3">
            <LucideSearch class="size-5 text-hasr-secondary" />
            <input
              v-model="search"
              type="search"
              :placeholder="__('Search suppliers')"
              class="h-full w-full min-w-0 border-0 bg-transparent p-0 text-[15px] placeholder:text-hasr-muted focus:ring-0"
            />
          </label>
          <ul class="max-h-64 divide-y divide-hasr-line overflow-y-auto rounded-tile border border-hasr-line">
            <li v-for="sup in suppliers" :key="sup.name">
              <button
                type="button"
                class="flex w-full items-center gap-2 px-3 py-3 text-start text-[15px] disabled:opacity-50"
                :class="chosen === sup.name ? 'bg-hasr-info-bg font-medium' : 'active:bg-hasr-surface2'"
                @click="chosen = sup.name"
              >
                <LucideCheck v-if="chosen === sup.name" class="size-4 shrink-0 text-hasr-info" />
                <span class="min-w-0 flex-1 truncate" dir="auto">{{ sup.supplier_name || sup.name }}</span>
              </button>
            </li>
            <li v-if="!suppliers.length" class="px-3 py-3 text-[15px] text-hasr-muted">{{ __('No suppliers match.') }}</li>
          </ul>
        </div>
        <p v-if="startError" class="rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger">{{ startError }}</p>
        <button
          type="button"
          class="h-12 w-full rounded-hasr bg-hasr-ink text-[16px] font-medium text-white disabled:opacity-50"
          :disabled="starting || !chosen || !(fromRejected || chosenWarehouse)"
          @click="start"
        >
          {{ __('Start the return') }}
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
import { __ } from '../i18n'
import { feedbackError } from '../sound'

// the warehouses the worker may use, and the one chosen on the home page
const props = defineProps({ warehouses: { type: Array, default: () => [] }, warehouse: { type: String, default: '' } })
const router = useRouter()
const sessions = ref([])
const rejectedWarehouse = ref('')
const loaded = ref(false)
const error = ref('')
const newOpen = ref(false)
const fromRejected = ref(false)
const chosenWarehouse = ref('')
const search = ref('')
const suppliers = ref([])
const chosen = ref('')
const starting = ref(false)
const startError = ref('')

function badge(s) {
  if (s.status === 'Pending Approval') return { theme: 'orange', label: __('Waiting for approval') }
  if (s.review_note && s.status === 'In Progress') return { theme: 'red', label: __('Sent back') }
  if (s.status === 'In Progress') return { theme: 'blue', label: __('In progress') }
  return { theme: 'gray', label: __('Draft') }
}

async function load() {
  try {
    const r = await cachedApi('my_returns', 'returns.my_sessions')
    sessions.value = r.data.sessions
    rejectedWarehouse.value = r.data.rejected_warehouse || ''
    error.value = ''
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loaded.value = true
  }
}

async function findSuppliers() {
  try {
    suppliers.value = await api('returns.list_suppliers', { search: search.value })
  } catch (e) {
    startError.value = errorMessage(e)
  }
}

function openNew() {
  chosenWarehouse.value = props.warehouse || ''
  fromRejected.value = false
  chosen.value = ''
  startError.value = ''
  newOpen.value = true
  findSuppliers()
}

async function start() {
  starting.value = true
  startError.value = ''
  try {
    const s = await api('returns.start_session', {
      supplier: chosen.value,
      warehouse: fromRejected.value ? rejectedWarehouse.value : chosenWarehouse.value,
    })
    newOpen.value = false
    router.push({ name: 'Return', params: { session: s.name } })
  } catch (e) {
    feedbackError()
    startError.value = errorMessage(e)
  } finally {
    starting.value = false
  }
}

let timer = null
watch(search, () => {
  clearTimeout(timer)
  timer = setTimeout(findSuppliers, 300)
})

const onVisible = () => document.visibilityState === 'visible' && load()
onMounted(() => {
  document.addEventListener('visibilitychange', onVisible)
  load()
})
onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', onVisible)
  clearTimeout(timer)
})
defineExpose({ load })
</script>
