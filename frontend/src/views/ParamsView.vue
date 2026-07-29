<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'

const api = useApi()
const toast = useToast()

const searchQuery = ref('')
const allParams = ref<Record<string, { value: number; meta: any }>>({})
const totalCount = ref(0)
const isComplete = ref(true)
const isLoading = ref(false)
const isRefreshing = ref(false)

const loadedCount = computed(() => Object.keys(allParams.value).length)
const isIncomplete = computed(
  () => !isComplete.value && totalCount.value > loadedCount.value,
)

// Editing state
const editingParam = ref<string | null>(null)
const editValue = ref('')
const modifiedParams = ref<Set<string>>(new Set())
const isSaving = ref(false)

// Group view toggle
const viewMode = ref<'search' | 'groups'>('search')
const expandedGroup = ref<string | null>(null)

const filteredParams = computed(() => {
  const q = searchQuery.value.toUpperCase()
  if (!q) return allParams.value
  const result: Record<string, { value: number; meta: any }> = {}
  for (const [name, data] of Object.entries(allParams.value)) {
    if (name.toUpperCase().includes(q)) {
      result[name] = data
    }
  }
  return result
})

const filteredCount = computed(() => Object.keys(filteredParams.value).length)

const groupedParams = computed(() => {
  const groups: Record<string, Record<string, { value: number; meta: any }>> = {}
  for (const [name, data] of Object.entries(allParams.value)) {
    const prefix = name.includes('_') ? name.split('_')[0] : 'OTHER'
    if (!groups[prefix]) groups[prefix] = {}
    groups[prefix][name] = data
  }
  return Object.fromEntries(
    Object.entries(groups).sort((a, b) => a[0].localeCompare(b[0]))
  )
})

async function loadParams() {
  isLoading.value = true
  try {
    const res = await api.get('/api/params')
    allParams.value = res.params
    totalCount.value = res.total || res.count
    isComplete.value = res.complete ?? true
  } catch (e: any) {
    toast.error(`Failed to load params: ${e.message}`)
  } finally {
    isLoading.value = false
  }
}

async function refreshFromVehicle() {
  isRefreshing.value = true
  try {
    toast.info('Fetching parameters from vehicle...')
    await api.get('/api/params/refresh')
    await loadParams()
    if (isIncomplete.value) {
      toast.error(`Loaded ${loadedCount.value} of ${totalCount.value} — some params missing`)
    } else {
      toast.success(`Loaded ${loadedCount.value} parameters`)
    }
  } catch (e: any) {
    toast.error(`Refresh failed: ${e.message}`)
  } finally {
    isRefreshing.value = false
  }
}

function startEdit(name: string) {
  editingParam.value = name
  editValue.value = String(allParams.value[name].value)
}

function cancelEdit() {
  editingParam.value = null
  editValue.value = ''
}

async function saveParam(name: string) {
  const numValue = parseFloat(editValue.value)
  if (isNaN(numValue)) {
    toast.error('Invalid number')
    return
  }
  isSaving.value = true
  try {
    const res = await api.put(`/api/params/${name}`, { value: numValue })
    allParams.value[name].value = res.confirmed
    modifiedParams.value.delete(name)
    editingParam.value = null
    toast.success(`${name} = ${res.confirmed}`)
  } catch (e: any) {
    toast.error(`Failed to set ${name}: ${e.message}`)
  } finally {
    isSaving.value = false
  }
}

function toggleGroup(group: string) {
  expandedGroup.value = expandedGroup.value === group ? null : group
}

onMounted(async () => {
  await loadParams()
  // The cache-backed GET returns whatever the last fetch stored, which may be empty
  // or partial. Pull the full set from the vehicle when it isn't already complete.
  if (loadedCount.value === 0 || isIncomplete.value) {
    refreshFromVehicle()
  }
})
</script>

<template>
  <div class="h-full flex flex-col">
    <!-- Header with search -->
    <div class="shrink-0 bg-drone-surface border-b border-drone-border px-3 py-2 space-y-2">
      <!-- Search input -->
      <div class="flex items-center gap-2">
        <div class="flex-1 relative">
          <input
            v-model="searchQuery"
            type="text"
            placeholder="Search parameters..."
            class="w-full bg-drone-bg border border-drone-border rounded-lg px-3 py-2 text-sm text-drone-text placeholder-drone-muted focus:border-drone-accent focus:outline-none"
          />
          <button
            v-if="searchQuery"
            class="absolute right-2 top-1/2 -translate-y-1/2 text-drone-muted text-xs"
            @click="searchQuery = ''"
          >
            &#10005;
          </button>
        </div>
        <button
          class="px-3 py-2 rounded-lg text-xs font-bold border"
          :class="isRefreshing ? 'text-drone-muted border-drone-border' : 'text-drone-accent border-drone-accent/50'"
          :disabled="isRefreshing"
          @click="refreshFromVehicle"
        >
          {{ isRefreshing ? '...' : 'Refresh' }}
        </button>
      </div>

      <!-- View mode + count -->
      <div class="flex items-center justify-between text-xs text-drone-muted">
        <span v-if="isIncomplete" class="text-drone-warning">
          {{ loadedCount }} of {{ totalCount }} loaded — incomplete, tap Refresh
        </span>
        <span v-else>
          {{ filteredCount }} / {{ loadedCount }} params
        </span>
        <div class="flex gap-2">
          <button
            class="px-2 py-0.5 rounded"
            :class="viewMode === 'search' ? 'bg-drone-accent/20 text-drone-accent' : ''"
            @click="viewMode = 'search'"
          >
            List
          </button>
          <button
            class="px-2 py-0.5 rounded"
            :class="viewMode === 'groups' ? 'bg-drone-accent/20 text-drone-accent' : ''"
            @click="viewMode = 'groups'"
          >
            Groups
          </button>
        </div>
      </div>
    </div>

    <!-- Loading state -->
    <div v-if="isLoading && Object.keys(allParams).length === 0" class="flex-1 flex items-center justify-center text-drone-muted">
      <div class="text-center">
        <div class="animate-spin w-8 h-8 border-2 border-drone-accent border-t-transparent rounded-full mx-auto mb-3" />
        <p class="text-sm">Loading parameters...</p>
      </div>
    </div>

    <!-- Empty state -->
    <div v-else-if="Object.keys(allParams).length === 0" class="flex-1 flex items-center justify-center text-drone-muted">
      <div class="text-center">
        <p class="text-sm mb-3">No parameters loaded</p>
        <button
          class="px-4 py-2 rounded-lg bg-drone-accent text-white text-sm font-bold"
          @click="refreshFromVehicle"
        >
          Fetch from Vehicle
        </button>
      </div>
    </div>

    <!-- Search/List view -->
    <div v-else-if="viewMode === 'search'" class="flex-1 overflow-y-auto">
      <div
        v-for="(data, name) in filteredParams"
        :key="name"
        class="flex items-center gap-2 px-3 py-2.5 border-b border-drone-border/30"
        :class="modifiedParams.has(String(name)) ? 'bg-drone-warning/5' : ''"
      >
        <!-- Param name -->
        <div class="flex-1 min-w-0">
          <div class="text-sm font-mono truncate">{{ name }}</div>
          <div v-if="data.meta?.description" class="text-[10px] text-drone-muted truncate">
            {{ data.meta.description }}
          </div>
        </div>

        <!-- Value / Edit -->
        <div class="shrink-0 flex items-center gap-1">
          <template v-if="editingParam === name">
            <input
              v-model="editValue"
              type="text"
              inputmode="decimal"
              class="w-20 bg-drone-bg border border-drone-accent rounded px-2 py-1 text-sm text-center text-drone-text font-mono"
              @keyup.enter="saveParam(String(name))"
              @keyup.escape="cancelEdit"
            />
            <button
              class="text-drone-success text-sm px-1"
              :disabled="isSaving"
              @click="saveParam(String(name))"
            >
              &#10003;
            </button>
            <button
              class="text-drone-danger text-sm px-1"
              @click="cancelEdit"
            >
              &#10005;
            </button>
          </template>
          <template v-else>
            <button
              class="text-sm font-mono text-drone-accent px-2 py-1 rounded bg-drone-bg border border-drone-border min-w-[72px] text-center"
              @click="startEdit(String(name))"
            >
              {{ typeof data.value === 'number' ? (Number.isInteger(data.value) ? data.value : data.value.toFixed(4)) : data.value }}
            </button>
          </template>
        </div>
      </div>

      <!-- No results -->
      <div v-if="filteredCount === 0 && searchQuery" class="p-6 text-center text-drone-muted text-sm">
        No parameters matching "{{ searchQuery }}"
      </div>
    </div>

    <!-- Group view -->
    <div v-else class="flex-1 overflow-y-auto">
      <div v-for="(params, group) in groupedParams" :key="group">
        <button
          class="w-full flex items-center justify-between px-3 py-2.5 bg-drone-surface border-b border-drone-border text-sm font-bold"
          @click="toggleGroup(String(group))"
        >
          <span>{{ group }}</span>
          <span class="text-xs text-drone-muted font-normal">
            {{ Object.keys(params).length }} params
            <span class="ml-1">{{ expandedGroup === group ? '&#9650;' : '&#9660;' }}</span>
          </span>
        </button>
        <div v-if="expandedGroup === group">
          <div
            v-for="(data, name) in params"
            :key="name"
            class="flex items-center gap-2 px-3 py-2 border-b border-drone-border/30 pl-6"
          >
            <div class="flex-1 min-w-0">
              <div class="text-sm font-mono truncate">{{ name }}</div>
            </div>
            <div class="shrink-0">
              <template v-if="editingParam === name">
                <div class="flex items-center gap-1">
                  <input
                    v-model="editValue"
                    type="text"
                    inputmode="decimal"
                    class="w-20 bg-drone-bg border border-drone-accent rounded px-2 py-1 text-sm text-center text-drone-text font-mono"
                    @keyup.enter="saveParam(String(name))"
                    @keyup.escape="cancelEdit"
                  />
                  <button class="text-drone-success text-sm px-1" @click="saveParam(String(name))">&#10003;</button>
                  <button class="text-drone-danger text-sm px-1" @click="cancelEdit">&#10005;</button>
                </div>
              </template>
              <template v-else>
                <button
                  class="text-sm font-mono text-drone-accent px-2 py-1 rounded bg-drone-bg border border-drone-border min-w-[72px] text-center"
                  @click="startEdit(String(name))"
                >
                  {{ typeof data.value === 'number' ? (Number.isInteger(data.value) ? data.value : data.value.toFixed(4)) : data.value }}
                </button>
              </template>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
