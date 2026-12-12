<script lang="ts">
  import { api } from '../api'
  import { onMount } from 'svelte'
  import { withScroll } from '../lib/scroll'
  import CollapsibleCard from '../lib/CollapsibleCard.svelte'
  import ParameterEditor from '../lib/ParameterEditor.svelte'
  import ModelSelect from '../lib/ModelSelect.svelte'
  import { CollapseController } from '../lib/collapse'

  let collapse = new CollapseController('endpoints', ['default-keys'])

  let collapsedCards: { [key: string]: boolean } = {}
  let collapsedKeys: { [key: string]: boolean } = {}

  function toggleCard(id: string) {
    collapsedCards[id] = !(collapsedCards[id] ?? false)
    collapsedCards = { ...collapsedCards }
  }

  function toggleKeys(id: string) {
    collapsedKeys[id] = !(collapsedKeys[id] ?? false)
    collapsedKeys = { ...collapsedKeys }
  }

  function expandAllAll() {
    const expanded: { [key: string]: boolean } = {}
    const expandedK: { [key: string]: boolean } = {}
    for (const ep of endpoints) {
      expanded[`endpoint-${ep.id}`] = false
      expandedK[`keys-${ep.id}`] = false
    }
    collapsedCards = expanded
    collapsedKeys = expandedK
  }

  function collapseAllAll() {
    const collapsed: { [key: string]: boolean } = {}
    const collapsedK: { [key: string]: boolean } = {}
    for (const ep of endpoints) {
      collapsed[`endpoint-${ep.id}`] = true
      collapsedK[`keys-${ep.id}`] = true
    }
    collapsedCards = collapsed
    collapsedKeys = collapsedK
  }

  let endpoints: any[] = []
  let apiKeys: any[] = []
  let loading = true
  let error = ''
  let successMsg = ''
  let successTimer: ReturnType<typeof setTimeout> | null = null
  let showForm = false
  let editingId: string | null = null
  let duplicatingId: string | null = null

  function showSuccess(msg: string) {
    successMsg = msg
    if (successTimer) clearTimeout(successTimer)
    successTimer = setTimeout(() => { successMsg = '' }, 4000)
  }

  let form: any = { name: '', base_url: '', api_key: '', api_base_path: '', provider: '', default_model: '', bypass_method: 'none', enabled: true, role_tag: 'default', priority: 1, custom_tag: '', parameters: [], models: [], context_window: 0, retry_with_default_model: true, failover_endpoint_id: '', failover_model: '' }
  let showApiKey = false
  let copiedKeyId: string | null = null
  let revealedKeys: Record<string, string> = {}

  const providers = [
    { value: '', label: 'Custom (raw passthrough)' },
    { value: 'gemini', label: 'Google Gemini' },
    { value: 'openai', label: 'OpenAI' },
    { value: 'anthropic', label: 'Anthropic' },
    { value: 'openrouter', label: 'OpenRouter' },
    { value: 'openai_compatible', label: 'OpenAI-Compatible (OpenWebUI, vLLM, etc.)' },
    { value: 'deepseek', label: 'DeepSeek' },
    { value: 'ollama', label: 'Ollama' },
    { value: 'xai', label: 'xAI' },
  ]

  let showKeyForm = false
  let keyFormEndpointId: string | null = null
  let keyFormIsDefault = false
  let keyFormLabel = ''
  let newKeyResult = ''

  function autoParseUrl() {
    const url = form.base_url.trim()
    if (!url) return
    const proto = url.indexOf('://')
    if (proto === -1) return
    const hostEnd = url.indexOf('/', proto + 3)
    if (hostEnd === -1) return
    const path = url.substring(hostEnd)
    form.base_url = url.substring(0, hostEnd)
    if (path.endsWith('/chat/completions')) {
      form.api_base_path = path.substring(0, path.length - '/chat/completions'.length)
    } else if (path.length > 1) {
      form.api_base_path = path
    }
  }

  // The curated model list is edited as part of the endpoint form and saved
  // with it, matching how maps handle stages.
  function addModel() {
    form.models = [...form.models, { name: '', description: '', parameters: [], context_window: 0 }]
  }

  function removeModel(idx: number) {
    form.models = form.models.filter((_: any, i: number) => i !== idx)
  }

  let probing = false
  let probeError = ''

  // Populates the curated list from a live probe. The probe is a suggestion,
  // not the list itself: names already present are kept, so a hand-entered
  // model the provider does not advertise is never dropped.
  async function fetchModels() {
    if (!editingId) return
    probing = true
    probeError = ''
    try {
      const res = await api.listEndpointModels(editingId)
      const existing = new Set(form.models.map((m: any) => m.name))
      const added = (res.models || [])
        .filter((n: string) => !existing.has(n))
        .map((n: string) => ({ name: n, description: '', parameters: [], context_window: 0 }))
      if (!added.length) {
        probeError = res.models?.length ? 'No new models found.' : 'The endpoint returned no models.'
      }
      form.models = [...form.models, ...added]
    } catch (e: any) {
      probeError = e.message
    } finally {
      probing = false
    }
  }

  async function load() {
    loading = true
    try {
      const [data, keys] = await Promise.all([api.listEndpoints(), api.listApiKeys()])
      endpoints = data.endpoints
      apiKeys = keys.keys
    } catch (e: any) { error = e.message }
    finally { loading = false }
  }

  function resetForm() {
    form = { name: '', base_url: '', api_key: '', api_base_path: '', provider: '', default_model: '', bypass_method: 'none', enabled: true, role_tag: 'default', priority: 1, custom_tag: '', parameters: [], models: [], context_window: 0, retry_with_default_model: true, failover_endpoint_id: '', failover_model: '' }
    editingId = null
  }

  function failoverName(ep: any): string {
    const target = endpoints.find((e: any) => e.id === ep.failover_endpoint_id)
    if (!target) return ''
    return target.name + (target.enabled ? '' : ' (disabled)')
  }

  // Every other enabled endpoint. The server refuses an endpoint as its own
  // failover. One that was linked and disabled afterwards stays listed, marked,
  // so the dialog shows what is stored rather than silently dropping it.
  $: failoverTargets = endpoints.filter(
    (e: any) => e.id !== editingId && (e.enabled || e.id === form.failover_endpoint_id)
  )
  $: failoverTarget = endpoints.find((e: any) => e.id === form.failover_endpoint_id) || null
  $: failoverModels = failoverTarget
    ? [...new Set([failoverTarget.default_model, ...(failoverTarget.models || []).map((m: any) => m.name)].filter(Boolean))]
    : []

  function startEdit(ep: any) {
    editingId = ep.id
    // A link to an endpoint deleted since resolves to nothing on every call.
    // Showing it as none, and so clearing it on save, spares the user a
    // "Not found" on the next save for a link that was already doing nothing.
    const storedFailoverId = endpoints.some((e: any) => e.id === ep.failover_endpoint_id) ? ep.failover_endpoint_id : ''
    // The list no longer carries the key; editing starts blank and a blank
    // field means "keep the current key" (see handleSubmit).
    form = { name: ep.name, base_url: ep.base_url, api_key: '', api_base_path: ep.api_base_path || '', provider: ep.provider || '', default_model: ep.default_model || '', bypass_method: ep.bypass_method || 'none', enabled: ep.enabled, role_tag: ep.role_tag || 'default', priority: ep.priority || 1, custom_tag: ep.custom_tag || '', context_window: ep.context_window || 0,
      retry_with_default_model: ep.retry_with_default_model !== false, failover_endpoint_id: storedFailoverId, failover_model: ep.failover_model || '',
      parameters: structuredClone(ep.parameters || []),
      models: (ep.models || []).map((m: any) => ({ name: m.name, description: m.description || '', parameters: structuredClone(m.parameters || []), context_window: m.context_window || 0 })) }
    showForm = true
  }

  async function handleSubmit() {
    error = ''
    successMsg = ''
    try {
      // A cleared number input binds to undefined, which JSON drops. Send the 0,
      // or an update could not tell a cleared field from a client without the field.
      const payload = {
        ...form,
        context_window: form.context_window || 0,
        models: form.models.map((m: any) => ({ ...m, context_window: m.context_window || 0 })),
      }
      if (editingId) {
        if (!payload.api_key) delete payload.api_key
        await api.updateEndpoint(editingId, payload)
      } else {
        await api.createEndpoint(payload)
      }
      showForm = false
      resetForm()
      await withScroll(load)
    } catch (e: any) { error = e.message }
  }

  async function handleDuplicate(ep: any) {
    if (duplicatingId) return
    duplicatingId = ep.id
    error = ''
    try {
      const copy = await api.duplicateEndpoint(ep.id)
      await withScroll(load)
      const fresh = endpoints.find((e: any) => e.id === copy.id) || copy
      startEdit(fresh)
      showSuccess(`Duplicated "${ep.name}" — provider API key preserved.`)
    } catch (e: any) {
      error = e.message
    } finally {
      duplicatingId = null
    }
  }

  async function revealKey(ep: any) {
    error = ''
    try {
      const result = await api.revealEndpointKey(ep.id)
      revealedKeys[ep.id] = result.api_key
      setTimeout(() => { delete revealedKeys[ep.id]; revealedKeys = { ...revealedKeys } }, 15000)
    } catch (e: any) { error = e.message }
  }

  async function handleDelete(id: string) {
    if (!confirm('Delete this endpoint?')) return
    try { await api.deleteEndpoint(id); await withScroll(load) }
    catch (e: any) { error = e.message }
  }

  function getKeysForEndpoint(epId: string) {
    return apiKeys.filter((k: any) => k.endpoint_id === epId)
  }

  function openKeyForm(epId: string | null) {
    keyFormEndpointId = epId
    keyFormIsDefault = epId === null
    keyFormLabel = ''
    newKeyResult = ''
    showKeyForm = true
  }

  async function handleCreateKey() {
    error = ''
    try {
      const result = await api.createApiKey({ label: keyFormLabel || 'default', endpoint_id: keyFormEndpointId })
      newKeyResult = result.api_key
      await withScroll(load)
    } catch (e: any) { error = e.message }
  }

  async function deleteKey(keyId: string) {
    if (!confirm('Delete this API key? It will stop working immediately.')) return
    try { await api.deleteApiKey(keyId); await withScroll(load) }
    catch (e: any) { error = e.message }
  }

  async function toggleKey(keyId: string) {
    try { await api.toggleApiKey(keyId); await withScroll(load) }
    catch (e: any) { error = e.message }
  }

  function copyKey(text: string, id: string) {
    navigator.clipboard.writeText(text)
    copiedKeyId = id
    setTimeout(() => copiedKeyId = null, 2000)
  }

  onMount(load)
</script>

<div class="page-header">
  <h2>Endpoints <a class="help-link" href="/help/user-guide.html#endpoints" target="_blank" title="Open documentation">?</a></h2>
  <div style="display: flex; gap: 4px;">
    <button onclick={collapseAllAll}>Collapse All</button>
    <button onclick={expandAllAll}>Expand All</button>
    <button class="primary" onclick={() => { resetForm(); showForm = true; }}>+ Add Endpoint</button>
  </div>
</div>

{#if error}<div class="error-msg">{error}</div>{/if}
{#if successMsg}<div class="success-msg">{successMsg}</div>{/if}

{#if loading}<div class="loading">Loading...</div>
{:else if endpoints.length === 0 && !showForm}
  <div class="empty-state">No endpoints configured. Click "Add Endpoint" to get started.</div>
{:else}
  {#each endpoints as ep}
    <div class="card" data-scroll-anchor={ep.id}>
      <div class="card-header">
        <div>
          <strong>{ep.name}</strong>
          <span class="badge {ep.enabled ? 'active' : 'inactive'}" style="margin-left: 8px;">
            {ep.enabled ? 'Enabled' : 'Disabled'}
          </span>
        </div>
        <div>
          <button onclick={() => startEdit(ep)}>Edit</button>
          <button onclick={() => handleDuplicate(ep)} disabled={duplicatingId !== null}>
            {duplicatingId === ep.id ? 'Duplicating…' : 'Duplicate'}
          </button>
          <button class="danger" onclick={() => handleDelete(ep.id)}>Delete</button>
          <button onclick={() => toggleCard(`endpoint-${ep.id}`)} style="padding: 2px 4px; font-size: 14px; border: none; background: none; cursor: pointer;" title={(collapsedCards[`endpoint-${ep.id}`] ?? false) ? 'Expand' : 'Collapse'}>
            {(collapsedCards[`endpoint-${ep.id}`] ?? false) ? '▶' : '▼'}
          </button>
        </div>
      </div>
      {#if !(collapsedCards[`endpoint-${ep.id}`] ?? false)}
        <div style="color: var(--text-dim); font-size: 12px; margin-bottom: 12px;">
          <div>URL: {ep.base_url}</div>
          <div>API Path: {ep.api_base_path || '/v1 (default)'}</div>
          <div style="display: flex; gap: 6px; align-items: center;">
            <span>Provider Key:</span>
            {#if revealedKeys[ep.id]}
              <code style="user-select: all;">{revealedKeys[ep.id]}</code>
            {:else if ep.api_key_set}
              <span>set (hidden)</span>
            {:else}
              <span>none</span>
            {/if}
            {#if ep.api_key_set && !revealedKeys[ep.id]}
              <button style="padding: 2px 8px; font-size: 12px;" onclick={() => revealKey(ep)}>Reveal</button>
            {/if}
          </div>
          <div>Provider: {ep.provider ? providers.find(p => p.value === ep.provider)?.label || ep.provider : 'Custom (passthrough)'}</div>
          <div>Bypass: {ep.bypass_method || 'none'}</div>
          <div>Role: {ep.role_tag || 'default'}{ep.role_tag === 'custom' && ep.custom_tag ? ` (${ep.custom_tag})` : ''} · Priority: {ep.priority || 1}{failoverName(ep) ? ` · Fails over to: ${failoverName(ep)}` : ''}{ep.retry_with_default_model === false ? ' · No Default Model retry' : ''}</div>
        </div>

        <div style="border-top: 1px solid var(--border); padding-top: 12px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
            <strong style="font-size: 13px;">GitInTheVan API Keys</strong>
            <div style="display: flex; gap: 4px;">
              <button onclick={() => toggleKeys(`keys-${ep.id}`)} style="font-size: 14px; padding: 2px 4px; border: none; background: none; cursor: pointer;" title={(collapsedKeys[`keys-${ep.id}`] ?? false) ? 'Expand Keys' : 'Collapse Keys'}>
                {(collapsedKeys[`keys-${ep.id}`] ?? false) ? '▶' : '▼'}
              </button>
              <button onclick={() => openKeyForm(ep.id)} style="font-size: 11px; padding: 2px 8px;">+ Add Key</button>
            </div>
          </div>
          {#if !(collapsedKeys[`keys-${ep.id}`] ?? false)}
            {#each getKeysForEndpoint(ep.id) as k}
              <div style="display: flex; gap: 8px; align-items: center; margin-bottom: 6px; font-size: 12px;">
                <span class="badge {k.is_active ? 'active' : 'inactive'}" style="font-size: 10px;">{k.is_active ? 'ON' : 'OFF'}</span>
                <span style="color: var(--text-dim); min-width: 80px;">{k.label}</span>
                <span style="flex: 1; font-size: 10px; padding: 2px 6px; color: var(--text-dim);">
                  gitv_•••••••• (shown only at creation)
                </span>
                <button onclick={() => toggleKey(k.id)} style="padding: 2px 8px; font-size: 11px;" title="Enable/Disable">{k.is_active ? 'Disable' : 'Enable'}</button>
                <button class="danger" onclick={() => deleteKey(k.id)} style="padding: 2px 8px; font-size: 11px;">Delete</button>
              </div>
            {/each}
            {#if getKeysForEndpoint(ep.id).length === 0}
              <p style="color: var(--text-dim); font-size: 11px;">No endpoint-specific keys. Requests using your default key will route here based on your Settings default.</p>
            {/if}
          {/if}
        </div>
      {/if}
    </div>
  {/each}

  <CollapsibleCard title="Default API Keys" cardKey="default-keys" {collapse}>
    <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 12px;">
      <p style="color: var(--text-dim); font-size: 12px; margin: 0;">Routes to your default endpoint when no endpoint-specific key matches.</p>
      <button onclick={() => openKeyForm(null)} style="font-size: 11px;">+ Add Default Key</button>
    </div>
    {#each apiKeys.filter((k: any) => !k.endpoint_id) as k}
      <div style="display: flex; gap: 8px; align-items: center; margin-top: 8px; font-size: 12px;">
        <span class="badge {k.is_active ? 'active' : 'inactive'}" style="font-size: 10px;">{k.is_active ? 'ON' : 'OFF'}</span>
        <span style="color: var(--text-dim); min-width: 80px;">{k.label}</span>
        <span style="flex: 1; font-size: 10px; padding: 2px 6px; color: var(--text-dim);">
          gitv_•••••••• (shown only at creation)
        </span>
        <button onclick={() => toggleKey(k.id)} style="padding: 2px 8px; font-size: 11px;">{k.is_active ? 'Disable' : 'Enable'}</button>
        <button class="danger" onclick={() => deleteKey(k.id)} style="padding: 2px 8px; font-size: 11px;">Delete</button>
      </div>
    {/each}
  </CollapsibleCard>
{/if}

{#if showForm}
  <div class="modal-overlay" role="dialog" tabindex="-1" onclick={(e) => { if (e.target === e.currentTarget) showForm = false; }}>
    <div class="modal">
      <h3>{editingId ? 'Edit Endpoint' : 'Add Endpoint'}</h3>
      {#if error}<div class="error-msg">{error}</div>{/if}
      {#if successMsg}<div class="success-msg">{successMsg}</div>{/if}
      <form onsubmit={(e) => { e.preventDefault(); handleSubmit(); }}>
        <div class="form-group">
          <label for="ep-name">Name</label>
          <input id="ep-name" autocomplete="off" bind:value={form.name} placeholder="OpenWebUI" required />
        </div>
        <div class="form-group">
          <label for="ep-url">Base URL <span style="color: var(--text-dim);">(paste full URL for auto-detect)</span></label>
          <input
            id="ep-url"
            autocomplete="off"
            spellcheck="false"
            bind:value={form.base_url}
            oninput={autoParseUrl}
            placeholder="https://owui.example.com or https://owui.example.com/api/chat/completions"
            required
          />
        </div>
        <div class="form-group">
          <label for="ep-key">Provider API Key</label>
          <div style="display: flex; gap: 8px; align-items: center;">
            <input
              id="ep-key"
              autocomplete="off"
              spellcheck="false"
              type={showApiKey ? "text" : "text"}
              style="flex: 1; -webkit-text-security: {showApiKey ? 'none' : 'disc'}; text-security: {showApiKey ? 'none' : 'disc'};"
              bind:value={form.api_key}
              placeholder={editingId ? 'Leave blank to keep the current key' : 'sk-...'}
            />
            <button
              type="button"
              onclick={() => showApiKey = !showApiKey}
              style="flex-shrink: 0; padding: 8px 12px;"
            >{showApiKey ? '🙈' : '👁'}</button>
          </div>
        </div>
        <div class="form-group">
          <label for="ep-path">API Base Path <span style="color: var(--text-dim);">(leave blank for /v1)</span></label>
          <input id="ep-path" autocomplete="off" spellcheck="false" bind:value={form.api_base_path} placeholder="e.g. /api" />
        </div>
        <div class="form-group">
          <label for="ep-bypass">Content Bypass</label>
          <select id="ep-bypass" bind:value={form.bypass_method}>
            <option value="none">None (disabled)</option>
            <option value="space_separation">Space Separation (zero-width spaces)</option>
            <option value="dot_separation">Dot Separation (periods between characters)</option>
            <option value="character_replacement">Character Replacement (homoglyph substitution)</option>
          </select>
          <p style="color: var(--text-dim); font-size: 11px; margin-top: 4px;">
            WARNING: May violate your provider's ToS. Use at your own risk.
          </p>
        </div>
        <div class="form-group">
          <label for="ep-provider">Provider <span style="color: var(--text-dim);">(enables LiteLLM compatibility)</span></label>
          <select id="ep-provider" bind:value={form.provider}>
            {#each providers as p}
              <option value={p.value}>{p.label}</option>
            {/each}
          </select>
          {#if form.provider}
            <p style="color: var(--text-dim); font-size: 11px; margin-top: 4px;">
              LiteLLM handles parameter compatibility, auth format, and response normalization automatically.
            </p>
          {:else}
            <p style="color: var(--text-dim); font-size: 11px; margin-top: 4px;">
              Raw HTTP passthrough. Use API base path for path rewriting if needed.
            </p>
          {/if}
        </div>
        <div class="form-group">
          <label for="ep-model">Default Model <span style="color: var(--text-dim);">(used for diagnostics and as fallback)</span></label>
          <ModelSelect
            id="ep-model"
            bind:value={form.default_model}
            models={form.models.map((m: any) => m.name).filter(Boolean)}
            emptyLabel="None"
            placeholder="e.g. gemini-2.0-flash"
          />
          <p style="color: var(--text-dim); font-size: 11px; margin-top: 4px;">
            Used when the client doesn't specify a model and for connectivity tests.
          </p>
        </div>
        <div class="form-group">
          <label for="ep-ctx">Context Window (tokens) <span style="color: var(--text-dim);">(0 = not set)</span></label>
          <input id="ep-ctx" type="number" bind:value={form.context_window} min="0" step="1" style="width: 140px;" placeholder="e.g. 32768" />
          <p style="color: var(--text-dim); font-size: 11px; margin-top: 4px;">
            The context window of this endpoint's models. It sizes the injection budget for
            cantrips, lorebooks and memory; a model listed below can carry its own. At 0 the
            window is read from the model's name, and falls back to 8,192 with a warning in the
            server log. The Context Window Override in Settings still wins.
          </p>
        </div>

        <div class="form-group">
          <div class="param-head">
            <label>Models</label>
            <div style="display: flex; gap: 8px;">
              {#if editingId}
                <button type="button" onclick={fetchModels} disabled={probing}>
                  {probing ? 'Fetching…' : 'Fetch from provider'}
                </button>
              {/if}
              <button type="button" onclick={addModel}>+ Add Model</button>
            </div>
          </div>
          <p style="color: var(--text-dim); font-size: 11px; margin: 0 0 8px 0;">
            Naming models here populates the model pickers everywhere else and gives
            each one its own parameters, and its own context window where it needs one.
            Optional — every model field still accepts
            a name that is not listed.
            {#if !editingId} Save the endpoint first to fetch models from the provider.{/if}
          </p>
          {#if probeError}<p style="color: var(--danger); font-size: 12px; margin: 0 0 8px 0;">{probeError}</p>{/if}
          {#if form.models.length === 0}
            <p style="color: var(--text-dim); font-size: 12px;">No models listed.</p>
          {/if}
          {#each form.models as m, midx}
            <div class="model-row">
              <div class="form-row">
                <div style="flex: 2;">
                  <label for="ep-m-name-{midx}">Model name</label>
                  <input id="ep-m-name-{midx}" autocomplete="off" spellcheck="false" bind:value={m.name} placeholder="gpt-5" />
                </div>
                <div style="flex: 3;">
                  <label for="ep-m-desc-{midx}">Description (optional)</label>
                  <input id="ep-m-desc-{midx}" bind:value={m.description} placeholder="Flagship" />
                </div>
                <div style="flex: 0 0 auto; align-self: flex-end;">
                  <button type="button" class="danger" onclick={() => removeModel(midx)}>Remove</button>
                </div>
              </div>
              <div class="form-row" style="margin-top: 10px; align-items: flex-end;">
                <div style="flex: 0 0 140px;">
                  <label for="ep-m-ctx-{midx}">Context window (tokens)</label>
                  <input id="ep-m-ctx-{midx}" type="number" bind:value={m.context_window} min="0" step="1" placeholder="endpoint's" />
                </div>
                <span style="color: var(--text-dim); font-size: 11px; padding-bottom: 11px;">0 = the endpoint's window, else the model's name.</span>
              </div>
              <div style="margin-top: 10px;">
                <ParameterEditor
                  bind:params={m.parameters}
                  title="Parameters for this model"
                  scopeNote="This model inherits the endpoint's parameters."
                />
              </div>
            </div>
          {/each}
        </div>

        <div class="form-group">
          <ParameterEditor
            bind:params={form.parameters}
            title="Endpoint Parameters"
            hint="Sent on every call routed through this endpoint. These override whatever the client sent, and are in turn overridden by a model, rule or map stage that sets the same name."
            scopeNote="Whatever the client sends is passed through untouched."
          />
        </div>
        <div class="form-group">
          <label for="ep-roletag">Role Tag</label>
          <select id="ep-roletag" bind:value={form.role_tag}>
            <option value="default">default</option>
            <option value="driver">driver</option>
            <option value="navigator">navigator</option>
            <option value="writing">writing</option>
            <option value="validation">validation</option>
            <option value="rules">rules</option>
            <option value="tool_use">tool_use</option>
            <option value="custom">custom</option>
          </select>
          <p style="color: var(--text-dim); font-size: 11px; margin-top: 4px;">
            A tag lets map stages, Passenger calls and verification rules ask for endpoints by role.
            Endpoints never stand in for one another unless one is named as the other's failover under On failure.
          </p>
        </div>
        <div class="form-group">
          <label for="ep-priority">Priority <span style="color: var(--text-dim);">(1 = first among endpoints sharing a tag)</span></label>
          <input id="ep-priority" type="number" min="1" bind:value={form.priority} style="width: 80px;" />
        </div>
        {#if form.role_tag === 'custom'}
          <div class="form-group">
            <label for="ep-customtag">Custom Tag Name</label>
            <input id="ep-customtag" autocomplete="off" spellcheck="false" bind:value={form.custom_tag} placeholder="e.g. free-tier" />
          </div>
        {/if}

        <div class="form-group">
          <div style="margin-bottom: 4px; color: var(--text-dim); font-size: 12px;">On failure</div>
          <label for="ep-retry-default" style="font-weight: normal; display: flex; gap: 8px; align-items: center;">
            <input id="ep-retry-default" type="checkbox" bind:checked={form.retry_with_default_model} style="width: auto;" />
            Also try the Default Model
          </label>
          <p style="color: var(--text-dim); font-size: 11px; margin-top: 4px;">
            When a call fails on this endpoint, try it once more with the Default Model above.
            Nothing is added when the request already used it. The reply carries a note naming the model that failed.
          </p>
        </div>
        <div class="form-group">
          <label for="ep-failover">Failover endpoint</label>
          <select id="ep-failover" bind:value={form.failover_endpoint_id} onchange={() => { if (!form.failover_endpoint_id) form.failover_model = '' }}>
            <option value="">None</option>
            {#each failoverTargets as e (e.id)}
              <option value={e.id}>{e.name}{e.enabled ? '' : ' (disabled)'}</option>
            {/each}
          </select>
          <p style="color: var(--text-dim); font-size: 11px; margin-top: 4px;">
            Where a call goes when this endpoint cannot answer it. That endpoint follows its own On failure settings,
            and may name a failover of its own. With none, a call that fails here ends the request: the failure is
            returned to the chat as a GitV note saying which model failed and why.
          </p>
        </div>
        {#if form.failover_endpoint_id}
          <div class="form-group">
            <label for="ep-failover-model">Model to use on the failover endpoint</label>
            <ModelSelect
              id="ep-failover-model"
              bind:value={form.failover_model}
              models={failoverModels}
              emptyLabel="Blank: the model the request named"
              placeholder="e.g. gemma-4-31b"
            />
            <p style="color: var(--text-dim); font-size: 11px; margin-top: 4px;">
              Blank sends the model the request named, or that endpoint's Default Model when it named none.
            </p>
          </div>
        {/if}
        <div class="form-group">
          <label for="ep-enabled">
            <input id="ep-enabled" type="checkbox" bind:checked={form.enabled} style="width: auto;"> Enabled
          </label>
        </div>
        <div class="modal-actions">
          <button type="button" onclick={() => { showForm = false; resetForm(); }}>Cancel</button>
          <button type="submit" class="primary">{editingId ? 'Update' : 'Create'}</button>
        </div>
      </form>
    </div>
  </div>
{/if}

{#if showKeyForm}
  <div class="modal-overlay" role="dialog" tabindex="-1" onclick={(e) => { if (e.target === e.currentTarget && !newKeyResult) showKeyForm = false; }}>
    <div class="modal">
      {#if newKeyResult}
        <h3>API Key Created</h3>
        <div class="success-msg" style="margin-bottom: 12px;">
          Copy this key now — for security, only a hash is stored and the full key cannot be recovered.
        </div>
        <div class="form-group">
          <div class="api-key-display" style="cursor: pointer; user-select: all;" onclick={() => copyKey(newKeyResult, 'new')}>
            {copiedKeyId === 'new' ? 'Copied!' : newKeyResult}
          </div>
        </div>
        <div class="modal-actions">
          <button class="primary" onclick={() => { showKeyForm = false; newKeyResult = ''; }}>Done</button>
        </div>
      {:else}
        <h3>{keyFormIsDefault ? 'Add Default API Key' : 'Add Endpoint API Key'}</h3>
        {#if error}<div class="error-msg">{error}</div>{/if}
        <form onsubmit={(e) => { e.preventDefault(); handleCreateKey(); }}>
          <div class="form-group">
            <label for="key-label">Label</label>
            <input id="key-label" autocomplete="off" bind:value={keyFormLabel} placeholder={keyFormIsDefault ? 'Default' : 'JanitorAI'} />
          </div>
          <div class="modal-actions">
            <button type="button" onclick={() => showKeyForm = false}>Cancel</button>
            <button type="submit" class="primary">Create Key</button>
          </div>
        </form>
      {/if}
    </div>
  </div>
{/if}

<style>
  .param-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 6px;
  }
  .param-head label {
    margin: 0;
  }
  .model-row {
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 12px;
    margin-bottom: 10px;
    background: var(--bg);
  }
</style>
