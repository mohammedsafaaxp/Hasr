<template>
  <div v-if="queue && queue.paused.value && queue.pending.value.length" class="flex items-start gap-2 rounded-hasr bg-hasr-warning-bg p-3 text-sm text-hasr-warning" role="alert">
    <LucideLock class="mt-0.5 size-4 shrink-0" />
    <span class="flex-1">{{ __('Sign in again. {0} scans are kept on this phone.', [queue.pending.value.length]) }}</span>
    <a href="/hasr/login" class="font-medium underline">{{ __('Sign in') }}</a>
  </div>
  <div v-if="storageFull" class="flex items-start gap-2 rounded-hasr bg-hasr-danger-bg p-3 text-sm text-hasr-danger" role="alert">
    <LucideTriangleAlert class="mt-0.5 size-4 shrink-0" />
    <span>{{ __('The phone storage is full. Waiting scans are kept only while the app stays open: do not close it, connect to send them.') }}</span>
  </div>
</template>

<script setup>
import { storageFull } from '../scanQueue'

defineProps({ queue: { type: Object, default: null } })
</script>
