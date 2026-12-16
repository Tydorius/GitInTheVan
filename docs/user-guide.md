# GitInTheVan User Guide

This guide walks through every part of the GitInTheVan management interface.

GitInTheVan uses van-themed terminology for the LLM roles in the pipeline:

| Term | Meaning |
|------|---------|
| **Driver** | The primary writing/roleplay LLM |
| **Navigator** | The verification LLM that checks Driver responses |
| **Summarizer** | The LLM that compresses long conversation history |

---

> **About the screenshots**
>
> Screenshots of the main pages were captured on **2026-08-31 against 0.24.0**,
> except the Metrics page, which dates from **2026-11-18 against 0.31.0**, the
> cantrip auto-install admin toggle and the Assistant pane's cantrip drafts
> list, which date from **2026-11-18 against 0.32.0**, the Chat Lexicon
> settings card and the Assistant pane's conversation view, which date from
> **2026-12-10 against 0.55.0**, the Maps
> stage-editor options, which date from **2026-11-18 against 0.33.0**, and the
> lorebook Positions editor, which dates from **2026-11-18 against 0.35.0**.
> A few images of individual dialogs and panels still date from **2026-07-08,
> against 0.16.x** — those show the tool working the same way, but the
> surrounding UI may have moved on.
>
> Where a screenshot and the surrounding text disagree, **the text is correct**.

---

## Table of Contents

1. [Login and Admin Setup](#login)
2. [HTTPS and LAN Access](#https)
3. [Dashboard](#dashboard)
4. [Endpoints](#endpoints)
5. [Cantrips](#cantrips)
6. [Lorebooks](#lorebooks)
7. [Skills & Samples](#skills)
8. [Tags and Groups](#tags-and-groups)
9. [The Activation Hierarchy](#activation)
10. [Command Tags](#command-tags)
11. [Verification](#verification)
12. [Memories](#memories)
13. [Storage](#storage)
14. [Maps](#maps)
15. [Content Packs](#content-packs)
16. [Debug and Comparing Runs](#debug)
17. [Metrics](#metrics)
18. [Settings](#settings)
19. [Model Parameters](#model-parameters)
20. [Assistant](#assistant)
21. [Snapshots and Restore](#snapshots)
22. [Admin](#admin)


---

<a id="login"></a>

## 1. Login and Admin Setup

![Login Screen](media/gitv-login.png)

On first launch, the login page appears. If no admin account exists yet, click **"First run? Setup admin"** at the bottom to create the initial administrator account.

- **Username**: Choose any username (e.g., `admin`)
- **Password**: Choose a secure password

After setup, log in with your new credentials. Your **API key** (prefixed with `gitv_`) is managed from the **Endpoints** page after logging in. This key is what you configure in JanitorAI or other clients as the API key.

On subsequent visits, use the standard login form with your username and password.

---

<a id="https"></a>

## 2. HTTPS and LAN Access

GitInTheVan uses a self-signed SSL certificate to enable HTTPS, which is required when accessing the proxy from other devices on your network. Browsers block HTTP requests from HTTPS sites (like JanitorAI) — a restriction called *mixed content blocking*. HTTPS bypasses this restriction.

### Trusting the Certificate

On **every device and browser** that will connect to GitInTheVan:

1. Open your GitInTheVan URL directly in the browser address bar (e.g. `https://10.0.0.187:8000`)
2. You'll see a security warning about the self-signed certificate
3. Click **Advanced** → **Accept the Risk and Continue** (Firefox) or **Proceed to site** (Chrome)
4. The GitInTheVan login page will load — the certificate is now trusted

> **Why this is necessary**: Browsers silently block background API requests (like JanitorAI's chat generation calls) to servers with untrusted certificates. Unlike direct navigation, there is no warning dialog — the request simply fails with a CORS error. You must accept the certificate via direct navigation first, on each device.

> **"Unable to connect" instead of a cert warning?** This means the server is not running or not reachable on the network — not a certificate problem. Verify the server process is running and the host machine's firewall allows port 8000. On macOS 15+, also check [Local Network permissions](#macos-15-sequoia-local-network-permissions) below.

#### Platform-Specific Notes

**Firefox (all platforms):**
Firefox uses its **own certificate store**, separate from the OS. Installing the CA in Windows Certificate Manager or macOS Keychain does NOT help Firefox. You must either:

**Option A** — Import the CA into Firefox directly:
1. Go to `about:preferences#privacy` → scroll to **Certificates** → **View Certificates** → **Authorities** tab
2. Click **Import** → select `ca.pem` (or `ca.crt`) from `data/ssl/`
3. Check **Trust this CA to identify websites** → **OK**
4. Restart Firefox

**Option B** — Enable enterprise root reading (uses the OS trust store):
1. Go to `about:config`
2. Set `security.enterprise_roots.enabled` to `true`
3. Restart Firefox

**Chrome / Edge (desktop):**
Uses the OS trust store. After installing the CA certificate (see below), restart the browser. Alternatively, type `thisisunsafe` on the warning page to bypass.

**Firefox on Android:**
Works via the standard warning page → **Accept the Risk**.

#### macOS 15 (Sequoia) Local Network Permissions

macOS 15 introduced a privacy feature requiring apps to request permission before connecting to local network devices. Non-Safari browsers (Firefox, Chrome, Edge) are blocked at the OS level — they never reach the server and cannot display the certificate warning. Safari works because it is granted local network access by default as a native Apple app.

**Symptoms**: "Unable to connect" or "No Information Available" in Firefox, but Safari connects fine.

**Fix — grant Local Network access to your browser:**

1. Open **System Settings** (Apple menu → System Settings)
2. Go to **Privacy & Security** → **Local Network**
3. Find your browser (Firefox, Chrome, etc.) in the list
4. Toggle the switch to **ON**
5. Quit and reopen the browser completely (Cmd+Q, then relaunch)

After this, navigate to `https://YOUR-LAN-IP:8000` — the browser will reach the server and display the self-signed certificate warning with the "Accept the Risk" option.

#### Windows: Importing the CA Certificate

Windows doesn't show a trust prompt for self-signed certs. Import the CA certificate into the trust store:

1. Navigate to `data\ssl\` in your GitInTheVan folder
2. Double-click **`ca.crt`** — this opens the Windows Certificate wizard
3. Click **Install Certificate** → **Local Machine** → **Next**
4. Select **Place all certificates in the following store** → **Browse** → **Trusted Root Certification Authorities** → **OK**
5. **Next** → **Finish**
6. Restart your browser

Alternatively, from an admin command prompt:
```cmd
certutil -addstore -f "ROOT" "data\ssl\ca.crt"
```

#### Safari (macOS): Keychain Import

Safari does not offer a self-signed cert bypass. Import the certificate into Keychain Access:
1. Copy `data/ssl/cert.pem` from the server machine to the Mac
2. Double-click the file to open it in **Keychain Access**
3. Select the **login** keychain and click **Add**
4. Find "GitInTheVan", right-click → **Get Info**
5. Expand **Trust** → set to **Always Trust**
6. Enter your macOS password to confirm
7. Restart Safari

**Safari / Chrome (iOS):**
iOS requires installing the root CA certificate:
1. On the GitInTheVan server, go to **Admin** → **Network** → download the CA certificate, or download `ca.pem` from `data/ssl/ca.pem`
2. Get `ca.pem` onto the iOS device (AirDrop, email, or a web link)
3. Open **Settings** → **Profile Downloaded** → **Install**
4. Go to **Settings** → **General** → **About** → **Certificate Trust Settings**
5. Enable trust for the GitInTheVan Local CA
6. iOS requires a CA-signed certificate — a bare self-signed leaf cert cannot be trusted on iOS

### Configuring JanitorAI for LAN Access

1. Complete the certificate trust steps above on the device running JanitorAI
2. In JanitorAI settings, go to API configuration
3. Set API to "OpenAI" mode
4. Set the Reverse Proxy URL to `https://YOUR-LAN-IP:8000/v1/chat/completions`
5. Set the API key to your `gitv_` key

### Configuring Wyvern Chat

Wyvern Chat dispatches custom-provider requests **from your browser**, not through its server-side proxy. HTTPS is
therefore mandatory — an `http://` LAN address is blocked as mixed content and cannot be made to work. Complete the
certificate trust steps above first.

Follow these steps in order; several are counter-intuitive.

1. Delete any existing GitInTheVan connections in Wyvern (do not edit them — see the note below)
2. Create a new custom provider, with the API URL set to `https://YOUR-LAN-IP:8000/v1`
3. Leave **No API Key Required** *off* — the key is supplied separately in step 6, not embedded here
4. Turn **Local Network / Browser-Only** *on*
5. Save the provider
6. Click the **Needs key** badge beside the provider name and enter your `gitv_` key
7. Click the provider, then **Fetch Models**
8. If model listing is unsupported, type a model ID manually, save, and test it in a chat

> **Wyvern stale connection state (as of 2026-08-24)**
>
> Wyvern stores its browser-versus-proxy routing decision on the *connection* record and does not recompute it when
> the connection's provider is edited. A connection that was ever bound to a Browser-Only provider keeps that
> behaviour, and the Edit Provider dialog shows no sign of it — the settings look right while the connection behaves
> otherwise.
>
> In practice, **editing an existing connection may silently have no effect.** If a GitInTheVan connection
> misbehaves, delete it and create a new one instead of adjusting it in place.

### Managing Certificates

Go to **Admin** → **Network** tab to:
- View certificate status and validity period
- Regenerate the certificate with additional IP addresses
- Check whether HTTPS is active

The deploy scripts automatically detect your LAN IP and include it in the certificate.

### When Your IP Address Changes

A certificate is tied to the IP addresses it was issued for. If your machine's
address changes -- most often after a power cut or router reboot hands out new
DHCP leases -- the certificate no longer matches, and every device that connects
over HTTPS will fail certificate validation. The server itself still starts
normally, which is what makes this confusing to diagnose.

Admins now see a red banner at the top of every page when this happens, naming
both the address the certificate was issued for and the address the machine
currently has.

**The easiest fix is usually to put the machine back on its old address**, using
a static IP or a DHCP reservation in your router. The existing certificate then
matches again and every device that already trusts it keeps working -- nothing
needs to be re-trusted.

Regenerating from **Admin** → **Network** also works, but it costs you more:
every device that connects over HTTPS has to accept the new certificate again,
one at a time. Regenerating does not clear the banner until you restart the
server, because the old certificate is still the one being served until then.

If you cannot deal with it immediately, tick the acknowledgement checkbox in the
banner and press **Acknowledge** to hide it. It stays hidden until the server
restarts -- so if the problem is still there next time you start up, you get
reminded again rather than forgetting about it. If the address changes a second
time, the banner returns even if you dismissed the first one.

---

<a id="dashboard"></a>

## 3. Dashboard

![Dashboard](media/gitv-dashboard.png)

The dashboard provides a quick overview of your GitInTheVan instance:

- **Stat cards**: Count of configured Endpoints, Cantrips, Lorebooks, and Verification Rules
- **System Status**: Proxy health check status
- **Quick Start**: Step-by-step links to configure and run your proxy

The sidebar on the left navigates to all management pages. The logo is at the top and the logout button is at the bottom. The sidebar is responsive — on narrow screens it collapses to a hamburger menu.

![Dashboard Diagnostic Result](media/gitv-dashboard-diagnostic-result-example.png)

The **Diagnostics** tool runs an automated check of your endpoints and configuration. It reports connectivity, model availability, and configuration issues. Run it whenever a connection is not working as expected.

The connection test sends one short request to the endpoint, to the same address a real chat uses, with its Default Model. It passes only when the endpoint answers. A rate limit (429) or a gateway timeout (504) counts as reachable. A 404 fails and names the URL it tried, which usually means the Base URL or API Base Path is wrong (see [API Base Path](#endpoints)). Any other status fails with the endpoint's own reason.

### Debug Tab

*Available to all users. Enable Debug Mode in Settings first.*

The **Debug** tab sits beside **Overview** at the top of the Dashboard. It
captures recent requests with every pipeline stage preserved, plus token and
latency accounting, run comparison, replay and sandboxes.

**See [Debug and Comparing Runs](#debug) for the full description.** The summary
below covers the timeline only.

The left panel shows recent captured exchanges, newest first. Each entry shows the model, timestamp, stage count, and a verified badge.

Select an exchange to see the **Pipeline Timeline**:

- Each pipeline stage appears as a numbered row, showing its label, a short detail summary, and a **changed** badge if it modified the messages
- Click any stage to expand it and see the before/after message snapshots, metadata (matched keywords, memory keys, budget allocation, cantrip debug logs, tool calls, etc.), and the setting that controls it
- Response-side stages (verification, cantrips, forbidden words, memory extraction) show content before/after
- The final response content and verification details (if enabled) appear at the bottom

Tags detected in the original request are shown at the top of the timeline.

Use **Clear All** to wipe captured exchanges. Captures are automatically pruned to the most recent 20 per user.

---

<a id="endpoints"></a>

## 4. Endpoints

![Endpoints List](media/gitv-endpoints.png)

The Endpoints page manages your LLM backend connections. Each endpoint represents a destination where proxy requests are forwarded.

### Endpoint List

Each endpoint card shows the **name**, **enabled/disabled status**, **base URL**, **API base path**, whether a **provider API key is set** (the key itself is never listed — the **Reveal** button fetches it on demand, and every reveal is written to the audit log), the **provider** (or "Custom (passthrough)"), the **content bypass method**, and the endpoint's **role tag and priority**. **Edit**, **Duplicate** and **Delete** buttons are on each card, and **Collapse All** / **Expand All** fold the cards when you have many.

When editing an endpoint, leaving the key field blank keeps the current key.

### Duplicating an Endpoint

![Endpoint Duplicate button](media/gitv-endpoints-duplicate.png)

**Duplicate** copies the endpoint — including the stored API key, provider and routing settings, endpoint parameters, and every curated model row with its per-model parameters — into a new endpoint named `... (Copy)`, then opens it for editing. Nothing is sent to the provider. The copy inherits the source's **Enabled** state (cantrips, lorebooks and maps always duplicate inactive); turn it off if you don't want the variant joining the failover chain yet. Useful for per-use-case variants of one provider: same key and models, different role tag, priority or parameters. Foreign endpoints never duplicate — the route answers 404 outside your own list.

### Adding an Endpoint

![Edit Endpoint, upper half](media/gitv-endpoints-edit-endpoint-1-top.png)

![Edit Endpoint, lower half](media/gitv-endpoints-edit-endpoint-2-bottom.png)

Click **"+ Add Endpoint"** to open the endpoint form:

- **Name**: A friendly label (e.g., "OpenWebUI", "OpenRouter")
- **Base URL**: The root URL of your LLM provider. You can paste the full URL (e.g., `https://your-provider.com/api/chat/completions`) and the system auto-detects the base URL and API path
- **API Key**: Your provider's API key. Click the eye icon to toggle visibility
- **API Base Path**: Most providers use `/v1` (leave blank). OpenWebUI and some others use `/api`. Auto-filled if you pasted a full URL above
- **Content Bypass**: Per-endpoint content bypass encoding (None, Space Separation, Dot Separation, Character Replacement). See [Content Bypass](#content-bypass-per-endpoint) below
- **Provider**: Selects LiteLLM compatibility for this endpoint (Gemini, OpenAI, Anthropic, OpenRouter, DeepSeek, Ollama, xAI, or OpenAI-compatible). Leave it on **Custom (raw passthrough)** to forward raw HTTP, which is the default and what every pre-LiteLLM endpoint uses. The setting applies to *every* call this endpoint serves — the main request, a verification judge, a summarizer, a map stage
- **Default Model**: Used for connectivity tests and as a fallback when the client does not name a model. A model the client names is sent as named
- **Context Window**: The context window of this endpoint's models, in tokens. It sizes the injection budget for cantrips, lorebooks and memory. `0` leaves it to the model's own entry in **Models**, then to the model's name. See [Context Window](#context-window)
- **Models**: An optional curated list of the models this endpoint offers. Add them by hand or press **Fetch from provider**. The list feeds the model pickers on Verification, Maps, Memory and Settings, and gives each model somewhere to carry its own parameters, and its own context window where it needs one. Every model field still accepts a name that is not listed
- **Endpoint Parameters**: Request parameters sent on every call routed through this endpoint. See [Model Parameters](#model-parameters)
- **Role Tag**: A role that map stages, Passenger calls and verification rules can ask for by name. Endpoints never answer for one another unless one is named as the other's failover. See [On Failure](#on-failure)
- **Priority**: Order among endpoints that share a tag when a stage or a call picks them by it (1 is first). It also decides which endpoint is the default when none is set
- **On failure**: What a call does when it fails on this endpoint. See [On Failure](#on-failure)
- **Enabled**: Toggle whether this endpoint is active

<a id="context-window"></a>

### Context Window

*The Edit Endpoint dialog from Default Model down to the first curated model: the endpoint's Context Window, and the model's own. Invented endpoints on a throwaway instance. Captured 2026-12-08.*

![Endpoint context window](media/gitv-endpoints-context-window.png)

The injection budget for cantrips, lorebooks and memory is a percentage of the model's context window, so GitInTheVan has to know how large that window is. It takes the first answer from this list:

1. **Context Window Override** in [Settings](#settings), if you have set one. It applies to every request.
2. The model's own entry under **Models** on its endpoint, matched by its exact name. The model is the one the request named, or the endpoint's **Default Model** when the request names none.
3. The endpoint's **Context Window**.
4. The model's name, when GitInTheVan recognises it (GPT-4o, Claude, Gemini, Llama 3 and a few others).
5. 8,192 tokens, with a warning.

Set the endpoint's **Context Window** when your provider serves a model whose name is not on that list. Every model behind llama-swap, Ollama or vLLM is one. Without it a 128K model is budgeted as an 8K one: about 819 tokens for everything you inject, and nothing left once the chat passes 8,192 tokens. A model that differs from its endpoint's other models, a long-context variant for instance, carries its own window in its entry.

When the last line applies, the **Budget Preparation** step in [Debug](#debug) says so, and the server log carries a warning on each such request that names the model and the endpoint. The warning stops once a window is set.

The window is read once per request, before anything is injected, from the endpoint that will take the request. An endpoint that takes over on failover, or a [map](#maps) stage that calls a different endpoint, does not re-size it. If one of those runs a much smaller model, set the **Context Window Override** in [Settings](#settings) to that smaller window: it applies to the whole request.

### GitInTheVan API Keys

Each endpoint card displays its associated `gitv_` API keys. These are the keys clients (JanitorAI, SillyTavern, etc.) use to connect to GitInTheVan:

- **+ Add Key**: Creates a new API key mapped to this endpoint. The key is shown once — save it immediately
- **Enable/Disable**: Toggle a key without deleting it
- **Delete**: Permanently revokes the key (it stops working immediately)

Default keys (not mapped to a specific endpoint) route to your configured default endpoint. These are listed in a separate card below the endpoint cards.

<a id="on-failure"></a>

### On Failure: Retries and Failover

Every endpoint answers for itself. When a call fails on it — any HTTP status
other than 200, or a connection error — the endpoint's own **On failure**
settings decide what happens next, in this order:

1. **Also try the Default Model** (on unless you turn it off). One more call
   on the same endpoint with its **Default Model**. Nothing is added when the
   request already used it.
2. **Failover endpoint**. The call moves to the endpoint you picked. It is
   sent the **Model to use on the failover endpoint** when you entered one,
   else the model the request named, else that endpoint's own **Default
   Model**. That endpoint follows *its* **On failure** settings, so it can
   name a failover of its own. No endpoint is tried twice, and a failover
   endpoint that has been disabled or deleted ends the chain there.

![Endpoint On failure](media/gitv-endpoints-on-failure.png)

*The On failure section of the Edit Endpoint dialog, with invented endpoints, captured 2026-12-09.*

When a call arrives that way, the reply carries a note saying what failed
and what answered:

```
[OOC: GitV: model 'claude-sonnet-4' failed on endpoint 'OpenRouter' (HTTP 402: insufficient credits); fell back to default model 'gpt-4o-mini' for the main reply]
```

The note is added after verification, and GitInTheVan strips its own notes
out of the history the client sends back, so no model ever reads one. Every
call adds the same note, naming the call: `for the 'No purple prose'
check`, `for stage 1 'Plan' of map 'Routed'`, `for the summary`, `for a
Passenger call (tag 'tool_use')`. The same note is not repeated in one reply.

**When every attempt has failed, the failure is the reply.** A chat client
shows an HTTP error as a generic failure of its own, so GitInTheVan answers
with an assistant message instead:

```
[OOC: GitV: The main reply failed: model 'gpt-4o' failed on endpoint 'OpenAI' (HTTP 401: invalid api key); model 'gpt-4o-mini' failed on endpoint 'OpenAI' (HTTP 401: invalid api key)]
```

For a [map](#maps), the note names the stage and the map. The client keeps
that message as the bot's reply. If you type on instead of swiping,
GitInTheVan takes it back out of the next request, and the chat carries on
with its stored data, memories and summaries.

The setting applies to every call GitInTheVan makes: the main reply
(including the rounds of a model using tools), the verification retry, the
verification judge, map stages and the check of their output, Passenger
calls, the chat summarizer, a scenario rule's summarizer, the lexicon
compile, a cantrip draft and the Assistant.

**Which endpoint a call starts on.** Each feature uses the endpoint picked
for it. With none picked it uses the **default endpoint**, the one the main
reply goes to — your first enabled endpoint by Priority when you have not
chosen one. That is true of a map stage, a Passenger call, a scenario rule's
summary, a lexicon compile and a cantrip draft. Three features run only on
the endpoint picked for them and never use the default: the verification
judge, the chat summarizer and the Assistant.

**A step that could not run says so.** A few calls do not stop the reply when
they fail, and none of them used to leave a trace in it. Each now adds a note
naming what failed and what happens instead:

```
[OOC: GitV: The 'No purple prose' check failed: model 'gpt-4o' failed on endpoint 'OpenAI' (HTTP 401: invalid api key). The reply was not checked.]
[OOC: GitV: The summary failed: model 'gpt-4o' failed on endpoint 'OpenAI' (HTTP 401: invalid api key). The conversation went on without a new summary.]
```

**A step with no endpoint set at all says so too.** Nothing was attempted
there, so nothing could fail, and these used to leave no trace:

- **Verification is on and no rule has an endpoint.** This looked exactly
  like verification being off: you had turned it on, and no reply was ever
  checked. `[OOC: GitV: Verification did not run: it is on, but no endpoint is
  set for any of its rules. No rule checked the reply.]` The same note says
  `the endpoint picked for it is missing or disabled` when the judge you
  picked has since been turned off or deleted.
- **One rule has no endpoint, beside rules that do check.** `… The 'Length'
  check did not run: no endpoint is set for it. The reply was not checked.]`
- **A map stage's check has no endpoint.** `… The check of stage 'Plan' did
  not run: no endpoint is set for it. The stage's output was kept unchecked.]`
- **A summary is due while summarization is on and no endpoint is picked**
  (or the one picked is turned off or deleted). `… The summary did not run:
  no endpoint is picked for it. The conversation went on without a new
  summary.]` Nothing is said while no summary is due, or when summarization
  is off.
- A Passenger call, a scenario rule's summary and a lexicon compile say the
  same when no endpoint is enabled at all.

None of this changes what the request does; each goes on as it did. A rule
that checks by its [Regex Pre-Check](#verification) alone needs no endpoint
and says nothing, and so does a reply carrying `<VERIFY:off>`.

Three things are as they were:

- A **verification judge** that cannot run does not block the reply. The
  reply is returned unchecked, the note says so, and the
  [Verification](#verification) log marks the rule as not having run.
- A **Passenger** call that fails resolves to `null`. The script that asked
  for it gets nothing, the request goes on, and the note says so.
- A **tagged** map stage or Passenger call still tries each endpoint that
  carries its tag, in **Priority** order. The tag is the choice you made for
  that call; each endpoint then follows its own **On failure** settings.

A **lexicon** compile that fails writes nothing, and the note says so —
whether the call failed on every attempt or answered with text that could
not be read as an entry.

The **Assistant** reports its failures in its own pane, not in a chat: the
error names every attempt that failed, and when an answer comes from a later
attempt the pane says so.

**Role Tag** and **Priority** are for being picked: a stage, a Passenger call
or a verification rule asks for endpoints by role, and **Priority** orders
the ones that answer. Sharing a tag does not make one endpoint another's
backup — **Failover endpoint** does.

### Content Bypass (Per-Endpoint)

![Endpoint Content Bypass](media/gitv-endpoints-edit-endpoint-1-top.png)

Content bypass encoding is configured per endpoint, so different providers can use different strategies. Available methods:

| Method | Behavior |
|--------|----------|
| **None** | Disabled (default) |
| **Space Separation** | Inserts zero-width spaces between characters in sensitive words |
| **Dot Separation** | Inserts periods between characters (more aggressive) |
| **Character Replacement** | Replaces Latin characters with visually similar homoglyphs (most aggressive) |

**WARNING**: Content bypass may violate your provider's Terms of Service. Use at your own risk.

### API Base Path

The API Base Path goes after the Base URL in every request to the endpoint: chat, streaming, Passenger calls, verification, map stages, **Fetch from provider** and the Diagnostics test. Left blank, it means `/v1`. A value you enter replaces `/v1`, with nothing added or removed. This applies to the **Custom (raw passthrough)** and **OpenAI-Compatible** providers alike.

| Server | Base Path | Chat goes to | Models are listed from |
|--------|-----------|--------------|------------------------|
| Standard OpenAI-compatible (llama-swap, vLLM, LM Studio) | *(blank, means /v1)* | `http://host:8080/v1/chat/completions` | `http://host:8080/v1/models` |
| OpenWebUI | `/api` | `https://your-provider.com/api/chat/completions` | `https://your-provider.com/api/models` |

Put the path here, not on the end of the Base URL: a Base URL ending in `/v1` with this field blank sends requests to `/v1/v1/…`. Pasting a full URL into Base URL splits it for you. Upgrading to 0.55.1 moved a trailing `/v1` off any OpenAI-compatible endpoint's Base URL into this field, so those endpoints kept their address.

---

<a id="cantrips"></a>

## 5. Cantrips

![Cantrips List](media/gitv-cantrips.png)

Cantrips are sandboxed JavaScript snippets that modify request context at specific points in the pipeline. They are compatible with existing JanitorAI scripts and add GitInTheVan-specific extensions like persistent per-chat data storage.

### Pipeline Positions

Cantrips can run at multiple positions in the request pipeline. Each cantrip has four independent checkboxes (not radio buttons — a cantrip can run at multiple positions):

| Position | When It Runs | Use Case |
|----------|-------------|----------|
| **Pre-Driver** | Before the writing LLM call | Inject lore, modify persona/scenario, roll dice |
| **Driver-Callable** | Available for the LLM to invoke during generation | LLM-initiated dice rolls, stat lookups (notification-based, turn-tracked) |
| **Pre-Navigator** | After Driver responds, before verification | Regex/keyword checks, content cleanup, response modification via `context.response.content` |
| **Post-Navigator** | After verification completes, before returning to client | Final cleanup, format correction, markdown repair |

Pre-Driver is enabled by default. The other positions are opt-in per cantrip.

### Driver-Callable Tools

Driver-Callable cantrips are invoked by the writing LLM during generation. When any active cantrip has Driver-Callable checked and turns are greater than 0, a `[TOOL ACCESS]` block is injected listing available tools. The LLM calls them with `<call:tool_name arg="value">` tags, the cantrip executes, and the result returns as a `[TOOL RESULT]` message.

Configure the maximum tool-call rounds per request in **Settings > Driver-Callable Tools** (default 1). When turns reach 0, the notification stops — no tools visible, no infinite loop. Auto-disables when no Driver-Callable resources are active for a request.

### LLM Instructions

Each cantrip has an **LLM Instructions** field. This text is shown to the writing LLM in the tool notification when the cantrip is in the Driver-Callable position. It should describe the tool's purpose, arguments, and expected output format. Falls back to Description if empty.

Example:
```
Call this tool to roll dice. Args: count (number of dice, default 1), sides (number of sides per die, default 6). Example: <call:dice_roll count="2" sides="6">
```

### Cantrip List

Each cantrip card shows:
- **Name** and **Public** badge (if shared)
- **ON/OFF toggle**: Enable or disable without editing
- **Test**: Open the cantrip tester
- **Edit** / **Duplicate** / **History** / **Export** (download as JSON) / **Delete**

**Duplicate** copies the cantrip — code, instructions, positions, tag, timeout, budget weight, reserved tokens, lorebook reads, response tags and `user_data` prefixes — into a new cantrip named `... (Copy)` that starts **inactive**, then opens it for editing.

**Export** downloads the cantrip as JSON: its code, description, LLM instructions, pipeline positions, execution order, timeout, reserved tokens, user data prefixes and the standing-card-edits setting. It does not include the tag, the Active or Public state, lorebook reads or response tags, because those belong to the install it came from.

### Importing Cantrips

![Import Cantrip](media/gitv-cantrips-import.png)

*The Import dialog with a script file loaded, captured 2026-11-30.*

Click **Import** in the Cantrips page header to bring a cantrip in from a file:

1. **Load from File**: choose a GitInTheVan cantrip export, a `cantrips/*.json` pack file, or a JanitorAI script (`.js`).
2. **Or paste** the script, or the file's JSON, into the box.
3. Read the line under the box. It says what you are importing and what it will be named. **Check Syntax** runs the same syntax check as the editor.
4. **Name** is optional and overrides the name in the file. A script file is named after the file (`Dice Roller.js` becomes "Dice Roller"); a pasted script with no name becomes "Imported Cantrip".
5. Click **Import**. The new cantrip opens for editing, so you can rename it or change anything else.

- **Imported cantrips start inactive and private.** Review the code, then turn it on.
- **The code is always safety-scanned**, whichever format it arrived as. Critical findings block the import until you choose to proceed anyway; warnings are shown after the import.
- **Nothing in a file can make the import fail.** A position, timeout or other setting this version does not recognise becomes its default. A bare script carries no position, so it runs Pre-Driver until you set one.
- **A file that is JSON but not a cantrip file** (a lorebook export, for instance) is refused with a reason rather than imported as code.
- **You are told when the script expects an endpoint you don't have.** A script that passes a Role Tag to `context.passenger.call` was written against an endpoint carrying that tag. If none of your enabled endpoints has it, the import says so, with the model the script asks for if it names one, for example: *Cantrip 'KoK Chronicle' uses Role Tag 'validation' and asks for model 'gemma4:12b', but none of your enabled endpoints has that tag.* Create an endpoint with that Role Tag (a Custom tag works) that serves the model, or change the tag in the script. Until you do, those calls go to your default endpoint. Creating a cantrip from pasted code, and installing one from a content pack, check the same way. The script is read, not run, so a tag it works out while running is not found.

To install from a git repository or a linked folder, use [Content Packs](#content-packs) instead. A cantrip keeps its reserved tokens, user data prefixes and standing-card-edits setting through a pack as well as through Import.

The card footer displays the active pipeline positions, execution order, and timeout.

### Cantrip Tester

![Cantrip Test Panel](media/gitv-cantrips-test-example.png)

*The test panel with the token-delta readout, captured 2026-11-21.*

The test panel lets you run a cantrip against sample context without forwarding anything to an LLM:

1. **Select a cantrip** from the dropdown
2. **Enter test messages** in JSON format (e.g., `[{"role": "user", "content": "Hello"}]`)
3. Optionally set a **character name** and **chat data** (JSON key-value pairs)
4. Click **Run Test**

The results show:
- **Scenario Output**: The final value of `context.character.scenario` (seeded from the test messages' card sections when present)
- **Personality Output**: The final value of `context.character.personality`
- **Debug Logs**: Output from `console.log()` calls in the cantrip
- **Chat Data Result**: The final state of `context.chat_data` after execution
- **Tokens (est.)**: The estimated prompt-token change the cantrip caused (card-field output plus requested injections; the Sequence Tester below measures real message mutation and can differ for the same script)

### Sequence Tester

![Sequence Tester](media/gitv-cantrips-sequence-tester.png)

*The Sequence Tester card with a script run: per-turn cantrip records, extracted response tags, the final store state, and per-turn plus total estimated token deltas. Captured 2026-11-21.*

The one-shot tester runs a single cantrip against a single context. The
**Sequence Tester** runs a whole *script of turns* through the real cantrip
pipeline — the tool for stateful scripts that only misbehave on turn 30:

1. Open **Cantrips → Sequence Tester**
2. Choose **Cantrips to Run** — "All" exercises real tag/Active activation
   across everything, or narrow to one cantrip
3. Optionally set a **conversation label** and a **start turn index**
4. Write the **turns** as a JSON array — each turn is a user message plus
   the canned reply that stands in for the LLM:

```json
[
  {"user_message": "Good morning.", "reply": "The innkeeper nods. <deed>served breakfast</deed>"},
  {"user_message": "What day is it?", "reply": "The twelfth."},
  {"user_message": "Same question again.", "reply": "Still the twelfth.", "is_regenerate": true}
]
```

5. Optionally seed **chat data** the script should start from
6. Click **Run Sequence**

Each turn runs exactly what a live request runs, in the live order: tag and
command-tag stripping, the pre-Driver pass, the pre-Navigator pass, response
tag extraction (registered `<deed>`-style tags in your canned replies are
extracted and stripped, and delivered to post-Navigator scripts the same
turn), and the post-Navigator pass. `context.chat.turn_index` increments per
turn, `is_regenerate` seeds `context.request.is_regenerate`, and
`<#cantrip-...#>` tags in your script messages activate tag-gated cantrips
exactly as live.

**Nothing is persisted.** State chains from turn to turn in memory only —
`chat_data`, `user_data` and `cantrip_data` thread through the run, no rows
are written to the database, and your live stores are untouched. Passenger
calls made by the script are real (recorded as sandbox traffic); the driver
itself makes zero LLM calls because replies are canned.

The per-turn results show every cantrip that was *considered* (with its
trigger/skip reason and any error), the extracted response tags, the
client-visible reply, and the store state after the turn. A run that exceeds
the total time budget (600 s) stops and returns partial results.

**Not covered** (the canned replies never reach a forward): maps and map
stages, verification, and Driver-Callable tool loops. Those need the real
endpoint path.

### Adding/Editing a Cantrip

- **Name**: A label for the cantrip
- **Description**: Optional notes for the user
- **LLM Instructions**: Text shown to the writing LLM in tool notifications (for Driver-Callable cantrips). Describe the tool's purpose, arguments, and call syntax
- **Pipeline Positions**: Checkboxes for Pre-Driver, Driver-Callable, Pre-Navigator, Post-Navigator
- **JavaScript Code**: The cantrip code. Uses the JanitorAI `context` object API
- **Execution Order**: Lower numbers run first (when multiple cantrips are active)
- **Timeout**: Maximum execution time in milliseconds
- **Budget Weight**: Proportional weight for context budget allocation (default 1.0). Higher weights receive a larger share of the injection budget
- **Reserved Tokens** (default 0 = weighted share): a fixed token share this cantrip's output is budgeted for, taken off the top before weighted resources split the rest (see [Context Budgeting](#settings))
- **User Data Prefixes** (default blank = all keys): an optional comma-separated list of `user_data` key prefixes (e.g. `kok:`). When set, the cantrip only sees matching keys in `context.user_data`, and its writes/deletes are confined to those keys — everything else in the store is invisible and untouchable to it. Use it to hand a third-party cantrip exactly the slice of state it needs
- **Card edits are standing** (default off): only meaningful with [Cache-Friendly Injection Mode](#prompt-caching) on. A standing cantrip's *appended* text on `personality`, `scenario` or `example dialogs` stays in the system prompt (the cached prefix), while other cantrips' appends still move to the end of your newest message. Turn it on only for appends that are byte-identical every request — a standing append that changes between requests busts the cache just like any other prefix change. Full replacements of a field are never treated as appends; they apply in place
- **Active**: Whether the cantrip is enabled
- **Public**: Whether other users can see and use this cantrip

![Card edits are standing](media/gitv-cantrips-standing.png)

*The Card edits are standing toggle in the cantrip editor, captured 2026-11-24.*

![Cantrip Editor](media/gitv-cantrips-edit.png)

*The cantrip editor with Reserved Tokens and User Data Prefixes, captured 2026-11-21.*

### Cantrip Context API

Cantrips have access to the JanitorAI context object:

```javascript
// Your newest message. A system message the platform puts after it
// (Saucepan's post-history prompt) is not it: that one is still in
// context.chat.last_messages, with role "system".
const lastMessage = context.chat.last_message;
const messageCount = context.chat.message_count;

// A turn counter that only ever goes up, unlike message_count:
// clients that trim history stall message_count, but every client
// request still advances turn_index by one.
const turn = context.chat.turn_index;

// Append to the card's fields...
context.character.scenario += " Additional world context.";
context.character.personality += ", additional trait";

// ...or replace them wholesale, exactly like on JanitorAI
context.character.scenario = "The storm has arrived.";
```

**`turn_index` details.** It counts client requests in this conversation: one per
request, whether or not the model regenerated, and never during internal rounds
(verification retries, driver-callable tool loops, map stages). Replays hold it
still; sandbox forks have their own counter starting at 1. It is `0` when no
conversation identity could be resolved. The counter is server-side state —
cantrips cannot write it.

**How character fields behave.** On requests from JanitorAI, the system prompt carries the character card in tagged sections (`<Char's Persona>`, `<Scenario>`, `<example_dialogs>`). GitInTheVan seeds the three mutable fields with the card's **real values** — your cantrip reads the actual personality/scenario/example dialogs, and its final value is spliced back into the card's own section:

- `context.character.scenario += " text"` appends to the card's scenario
- `context.character.scenario = " text"` **replaces** it (the original is removed)
- Setting a field to `""` removes the section from the prompt entirely
- `context.character.name` is filled in from the card

Multiple cantrips run in order, and each one sees the previous cantrip's output; the final value is what reaches the LLM — the same way JanitorAI runs scripts.

Requests from **other clients** (whose prompts have no card sections) keep the classic behavior: the fields start empty and cantrip output is injected as separate system-message blocks after the original prompt.

GitInTheVan extensions — persistent storage, memory, budget, response modification, and tool calls:

```javascript
// Per-chat persistent state (survives across cycles)
const day = context.chat_data.get('day') || 1;
context.chat_data.set('day', day + 1);

// Persistent memory (LLM-managed key/value store, per-conversation)
const location = context.memory.get('location');
context.memory.set('weather', 'stormy');

// Context budget (when budgeting is enabled in Settings)
const budget = context.budget;  // {total, remaining, weight, share, detail_level}

// Read-only facts about the current request (which model, streaming, and
// inside a map: which map and stage)
if (context.request.is_map) {
    console.log(`Running in stage ${context.request.map_stage_name}`);
}

// Ask for a map by tag (pre-driver positions); a nomination competes in
// normal map selection, it never stacks maps
context.maps.activate('world');

console.log('Debug output visible in cantrip tester');
```

Pre-Navigator and Post-Navigator cantrips can modify the Driver's response:

```javascript
if (context.response) {
    context.response.content = context.response.content.replace("badword", "***");
}
```

Driver-Callable cantrips read tool call arguments and produce results:

```javascript
if (context.tool_call) {
    const sides = parseInt(context.tool_call.args.sides) || 6;
    const count = parseInt(context.tool_call.args.count) || 1;
    let results = [];
    for (let i = 0; i < count; i++) {
        results.push(Math.floor(Math.random() * sides) + 1);
    }
    context.tool_result = `${count}d${sides} = [${results.join(", ")}] = ${results.reduce((a, b) => a + b, 0)}`;
}
```

<a id="response-tags"></a>

### Response Tags, activate(), inject() and strip()

**Response tags** remove the one-turn wait that forced ledger-style scripts
through hidden links. A cantrip registers tag names (Cantrips editor →
*Response Tags*); GitV extracts those tags from the model's **final** reply,
strips them before the client ever sees them, and hands the contents to
post-Navigator scripts **the same turn**:

```javascript
// Post-Navigator cantrip. The model wrote <deed>Hero slew the wolf</deed>
// in its reply; the client never sees that tag.
const deeds = (context.response_tags || {})["deed"] || [];
if (deeds.length) {
    context.cantrip_data.set("last_deed", deeds[0]);
}
```

Tags register per cantrip (`<deed>…</deed>` paired, or
`<deed value="…"/>` self-closing), are unique per user, and ownership rules
both sides: a tag nobody registered passes through to the client untouched.
Extraction happens after verification (rejected drafts are never seen), and
each capture appears in the Debug timeline and Metrics as `response_tag`
rows.

![Cantrip response tags](media/gitv-cantrips-response-tags.png)

*The cantrip editor's Response Tags field, captured 2026-11-19.*

**`context.activate(name)`** turns one of your existing lorebooks on for
the current request only — regardless of its Active flag or tag — by
name. Its entries are keyword-matched against the current conversation and
injected this turn. Nothing persists; the next request is back to normal.
A union source: it only ever adds.

**`context.inject(text, position)`** places text in the prompt at one of
four positions: `system_start` (appended to the system message),
`before_last_message` (a system message before your last message),
`in_chat_system` — a system message at the very end of the prompt, the
classic end-of-prompt directive slot — or `user_tail` (the end of your newest
message, the cache-friendly slot described under
[Lorebooks](#lorebooks)). Bounded at 20 injections per request
and 64k characters total; refusals degrade, never fail the request.

```javascript
if (context.request.is_regenerate) {
    context.inject("The player regenerated: keep continuity with the prior attempt.", "in_chat_system");
}
```

**`context.strip(pattern, scope)`** removes regex matches from the
prompt's message text — the inverse of `inject()`, and previously
impossible: cantrips could add prompt text but never remove it. Scope is
`all` (default), `system` (system-role messages only) or `messages`
(everything else). Applied at the cantrip's step in the manual pre-forward
order, or right after the pre-Driver pass otherwise — so later steps,
lorebook keyword matching especially, see the cleaned prompt. Strips never
touch conversation identity (the same request strips the same bytes every
turn), max 20 per request / 256 characters each, and an invalid pattern
degrades to a skipped-with-note entry in Debug. The **Prompt Janitor**
template is the worked example, with its pattern list editable at runtime
from the Storage page.

```javascript
context.strip("\[system note\][\s\S]*?\[/system note\]", "messages");
```

**`context.history.keep_recent(n)`** and **`context.history.drop(indices)`**
let a pre-Driver cantrip trim the messages sent to the model without touching
conversation identity:

- `keep_recent(n)` keeps every `system` message plus the newest `n` other
  messages. Your newest message is always kept, even when `n` is 0 — so you may
  end up with one more message than you asked for.
- `drop(indices)` removes messages at the given positions — a single number or
  a list, negative counts from the end — and silently skips your newest
  message.

```javascript
// Long-winded clients: keep the prompt small without losing the scene.
context.history.drop([0, 1]);       // counted on the list before any trimming
context.history.keep_recent(12);
```

Operations apply in the order the cantrips produced them, and a `drop` position
refers to the list as the earlier operations left it — so drop first and trim
second, or count from the trimmed list. Limits: 20 operations per request and
200 positions per `drop`; anything invalid is ignored, never fails the request.
The trim lasts for this request only — your client's history is untouched, so a
cantrip has to ask again each turn. Each change shows in the Debug timeline as
*History Control*.

**New request facts:** `context.request.id` (a stable id for this request)
and `context.request.is_regenerate` — true when this request has the same
message count and trailing user message as the previous one in the chat,
which is what a swipe regeneration looks like. `context.chat.last_messages`
entries now also carry a `role` field, so swipe-aware scripts can tell
assistant from user turns.

**Response strip patterns** (Settings → *Response Cleanup*) are regexes
applied to every final reply at the same point as response tags — pure
cleanup, nothing captured. Site footers, watermark lines, artifacts: one
pattern per line, max 20.

![Response cleanup settings](media/gitv-settings-strip-patterns.png)

*The Response Cleanup card, captured 2026-11-19.*

### Cantrip Snippets

Copy-paste examples for common patterns.

**Day counter (persistent state via `chat_data`):**

```javascript
let day = context.chat_data.get('day') || 1;
context.character.scenario += `\n\nCurrent day: ${day}.`;
context.chat_data.set('day', day + 1);
```

**Status tracker (persistent memory via `memory`):**

```javascript
const mood = context.memory.get('mood') || 'neutral';
context.character.scenario += `\nThe character's current mood is ${mood}.`;
// The LLM can update mood via <memstore key="mood">happy</memstore> in its response
```

**Budget-aware scaling:**

```javascript
const budget = context.budget;
if (!budget) {
    context.character.scenario += ' Full detailed lore description here...';
} else if (budget.detail_level === 'bullets') {
    context.character.scenario += '- Key fact one\n- Key fact two';
} else if (budget.detail_level === 'summary') {
    context.character.scenario += ' Condensed summary of the lore.';
} else {
    context.character.scenario += ' Full detailed lore description here...';
}
```

**Response modification (Pre-Navigator):**

```javascript
if (context.response) {
    // Collapse repeated whitespace
    context.response.content = context.response.content.replace(/\n{3,}/g, '\n\n');
    // Replace an unwanted phrase
    context.response.content = context.response.content.replaceAll("As an AI", "");
}
```

**Dice roller (Driver-Callable):**

```javascript
if (context.tool_call) {
    const sides = parseInt(context.tool_call.args.sides) || 6;
    const count = parseInt(context.tool_call.args.count) || 1;
    const rolls = Array.from({length: count}, () =>
        Math.floor(Math.random() * sides) + 1);
    context.tool_result = `Rolled ${count}d${sides}: [${rolls.join(', ')}] = ${rolls.reduce((a, b) => a + b, 0)}`;
}
```

**Multi-position cantrip:** A single cantrip can run at several positions by checking multiple boxes. For example, a weather system might roll weather at Pre-Driver and clean up weather tags from the response at Post-Navigator. Guard each branch by position so the code stays correct regardless of which position triggered it:

```javascript
if (context.response) {
    // Pre-Navigator or Post-Navigator branch
    context.response.content = context.response.content.replace(/<weather:.*?>/g, '');
} else {
    // Pre-Driver branch
    const weather = ['sunny', 'rainy', 'stormy'][Math.floor(Math.random() * 3)];
    context.character.scenario += `\nThe weather is ${weather}.`;
}
```

<a id="passenger"></a>

### Passenger: Scripted LLM Calls

Cantrips run in a sandbox with no network access — that is what makes them
safe to install. **Passenger** is the one sanctioned exception: a script can
ask GitV itself to make a side LLM call on its behalf. The host holds the
credentials, picks the endpoint, applies your parameter layers and records
the call in Debug and Metrics; the script only ever handles text.

```javascript
if (!context.passenger.enabled) {
    // Script's own fallback — the host injects nothing when Passenger is off.
    context.character.personality = 'quiet and watchful';
} else {
    const npc = await context.passenger.call({
        tag: 'tool_use',                        // endpoint role tag; '' = your default chain
        instructions: 'Generate a one-line NPC description.',  // becomes the system message
        context: 'A fantasy tavern on a stormy night.',        // becomes the user message
        model: '',                              // '' = the endpoint's default model
    });
    // npc is the generated text, or null when the call could not run.
    context.character.personality = (npc === null) ? '' : npc;
}
```

Top-level `await` works in cantrips (the runner wraps your code in an async
function); purely synchronous scripts are unaffected.

![Passenger settings card](media/gitv-settings-passenger.png)

*The Settings → Passenger card, captured 2026-11-18.*

How calls behave:

- **Every failure resolves to `null`** — Passenger off, no enabled endpoint,
  all endpoints failing, over the per-request cap, oversized payloads, a
  timeout, or empty model output. The request always forwards; nothing is
  injected or stripped when a call fails. When every attempt of a call has
  failed, the reply carries a note saying so. So does a call that could not
  start because no endpoint is enabled for it (see
  [On Failure](#on-failure)). Check `context.passenger.enabled` before calling
  if you want your own fallback text.
- **One budget per request**, shared by every cantrip at every position
  (including each map stage). The cap is the lower of the admin's
  *Max Passenger Calls Per Request* (Admin → Global Caps, default 3) and
  your own *Call Budget Per Request* (Settings → Passenger, 0 = no
  self-imposed limit).
- **Endpoint resolution by tag**: the call goes to your enabled endpoints
  carrying that role tag, in priority order. Each of them then follows its
  own [On Failure](#on-failure) settings — its Default Model, its failover
  endpoint. An empty or unmatched tag falls back to your default endpoint.
  If a call with an unmatched tag then fails, its note says so: *No enabled
  endpoint has Role Tag 'validation', so it went to your default endpoint
  instead.*
- **A wait is a wait**: a call you never `await` cannot deliver its result.
  Results are capped at 64 KB (truncated with a marker).
- **Fully instrumented**: every attempt appears in the Debug timeline
  (`passenger_call_N` / `passenger_result_N` / `passenger_error_N`) and in
  Metrics under the *Passenger* purpose, with per-map-stage attribution.

The Cantrip Tester runs Passenger too, against your own endpoints and
budgets; those test calls are recorded as sandbox traffic so they never
pollute your live Metrics aggregates. A worked end-to-end example lives in
the **Dynamic Lorebook RAG Executor** template (see
[Dynamic Lorebooks](#dynamic-lorebooks)).

Scripts can also create and edit **real lorebooks at runtime** via
`context.lorebook`, and `<jslorebook>` blocks embedded in messages run
sandboxed at their declared position. Both are lorebook machinery first
and cantrip API second, so they are documented with the rest of it in the
[Lorebooks](#lorebooks) section.

---

<a id="lorebooks"></a>

## 6. Lorebooks

![Lorebooks List](media/gitv-lorebooks.png)

Lorebooks are JSON worldbook entries that inject context into requests based on keyword matching.

### Lorebook List

The table shows each lorebook with:
- **Name**: Click to manage entries
- **Entries**: Count of keyword entries
- **Active**: ON/OFF toggle to enable/disable injection without deleting
- **Visibility**: Public or Private
- **Actions**: Manage, Duplicate, Export (download JSON), Delete

**Duplicate** copies the lorebook and every entry in it (keys, secondary keys, content, positions, options) into a new lorebook named `... (Copy)` that starts **inactive**.

### Importing Lorebooks

![Import Lorebook](media/gitv-lorebooks-import-lorebook-example.png)

Click **"Import JSON"** to import a lorebook from an external source:

- **Load from File**: Click to open a file browser and select a `.json` file
- **Or paste JSON**: Manually paste lorebook JSON into the text area
- **Lorebook Name**: Optional, defaults to the name in the JSON

Supported formats include:
- GitInTheVan native format
- SillyTavern world info format
- Chub lorebook format
- JanitorAI lorebook exports

The import handles both array and dictionary-keyed entry formats, and maps common alternative field names automatically.

### Managing Entries

![Manage Lorebook](media/gitv-lorebooks-manage-lorebook-example.png)

Click **Manage** on a lorebook to view and edit its entries:

Each entry has:
- **Entry Name**: A label for the entry
- **Keywords**: Comma-separated trigger words (e.g., `castle, throne, keep`)
- **Secondary Keywords**: Additional keywords for selective matching
- **Content**: The text to inject when keywords match
- **Position**: Where in the prompt to inject. `before_last_message` (default) adds a system message before your last message; `system_start` appends to the system message; `in_chat_system` adds the entry as its own system message at the very end of the prompt; `user_tail` appends to the end of your newest message. Any other value is rejected when you save, and on import an unrecognized value becomes `before_last_message`
- **Insertion Order**: Sort order when multiple entries match (lower = first)
- **Always Include (Constant)**: Entry always fires regardless of keywords
- **Selective**: Requires both a primary AND secondary keyword to match
- **Disabled**: Temporarily disable this entry without deleting it

![Lorebook entry editor](media/gitv-lorebooks-entry-in-chat-system.png)

*The entry editor's Position dropdown with all four positions, `in_chat_system` selected, captured 2026-11-24.*

**`user_tail` is the cache-friendly position.** Everything before your last
message stays byte-identical from turn to turn, which is what lets Gemini,
Claude and OpenAI prompt caches keep serving the earlier part of the prompt at
the cached price. It works with image-and-text messages (the text is added as a
new text part), and if the request has no user message it is added as one
instead. The [Metrics](#metrics) page's **Cached Tokens** figure shows whether
it is paying off.

### Lorebook Pipeline Positions

Lorebooks inject at one point in the pipeline: **Pre-Driver**, before the request is forwarded.
Older installs showed four position toggles here (Pre-Driver, Driver-Callable, Pre-Navigator,
Post-Navigator) that were never wired up for lorebooks; they were removed from the editor
entirely — only cantrips run at the other positions.

![Lorebook Positions Editor](media/gitv-lorebooks-word-boundary.png)

*The Positions editor with its options (Inject After Cantrips, Scan only the newest N, Whole-word keywords only, Budget Weight, Reserved Tokens), captured 2026-11-21.*

Two options on the Pipeline Positions editor (the **Edit Positions** button on a lorebook)
*are* wired:

- **Inject After Cantrips**: cantrips read the message list (via `context.chat.last_messages`)
  before it reaches the model. With this on, the book's entries are injected *after* cantrips
  run — the entries still reach the model in the same request, but cantrips cannot read them.
  Use it for entries with spoilers or mechanics that scripts should not see. The injection
  happens before conversation summarization and before map stage snapshots, so nothing else
  changes. The option is per-install: map exports and packs do not carry it (imported copies
  start with it off), matching every other book-level setting.
- **Scan only the newest N messages**: off by default (the whole conversation is scanned).
  When on (the field pre-fills 10), this book's keywords match against only the newest N
  messages — a keyword mentioned in ancient history no longer triggers the entry, and long
  chats stop paying a full-history scan per key. Constant entries always apply regardless of
  the window. The window counts messages of the request as the book sees it, including
  earlier injections on map stages.
- **Whole-word keywords only**: off by default — keywords match anywhere inside a word
  ("Rook" fires on "rookie", "Crow" on "crowd"). When on, keywords match on word
  boundaries only, which retires punctuation-suffix workaround keys like `Crow,` and
  `Crow.`.
- **Budget Weight** (default 1.0): how large a share of the context budget this
  book's entries may claim when budgeting is on. Books with a weight of 0 or less
  are exempt from per-book budget caps entirely — their matched entries inject
  uncapped (the whole-instance context limit still applies).
- **Reserved Tokens** (default 0 = weighted share): a fixed token share for this
  book, taken off the top of the injection budget before weighted resources
  split the rest. A book with `Reserved Tokens > 0` is capped at its reservation
  even when its Budget Weight is 0 — reservation is the one way to cap a
  weight-exempt book.

<a id="dynamic-lorebooks"></a>

### Dynamic Lorebooks

`context.lorebook` lets a cantrip create and edit **real lorebooks** at
runtime — same tables, same keyword engine, same guards as the editor. What
a script writes this turn is injected this turn, and every turn after, in
that conversation. One exception: an entry the main lorebook pass already
injected this turn is not injected a second time by a same-turn update —
the rewritten content serves from the next turn's main pass.

```javascript
// Conversation-scoped by default: the book lives in this chat only.
const lb = context.lorebook.create({ name: 'Chat Notes' });
lb.add({
    name: 'dragon',            // entries upsert by name — a re-run replaces, never duplicates
    keys: ['dragon'],
    content: 'The dragon fears silver.',
    position: 'before_last_message',
    is_constant: false,        // keyword-triggered, like any lorebook entry
});

lb.update('dragon', { content: 'The dragon was slain in chapter 3.' });
const all = lb.entries();
const hits = lb.search('dragon weakness');
// lb.delete('dragon');
```

How it behaves:

- **`create` is get-or-create.** Scripts run every turn; a re-run gets its
  existing book back instead of making a second one.
- **Writes are guarded**: every add/update runs the same size limit,
  sanitizer and safety scan as the lorebook editor. A refused op is dropped
  with an audit line and a Debug capture — the request never fails because a
  script wrote something it should not have.
- **50 ops per request**, shared across every cantrip and map stage; beyond
  that, ops are refused.
- **Cross-conversation books**: pass a tag —
  `context.lorebook.create({ name: 'World Codex', tag: 'codex' })` — and the
  book is unbound: it activates in any chat whose prompt carries
  `<#lore-codex#>`, exactly like a tagged static lorebook.
- **Reading static books**: list lorebook names in the cantrip's *Lorebook
  Reads* field (comma-separated, in the cantrip editor). Those books are
  seeded read-only into the script's sandbox — `context.lorebook.get(name)`
  then serves `entries()` and `search()` against them. Writes to them are
  refused. This chat's dynamic books and its lexicon book are always seeded.
- **Same guards as everything else**: updates and deletes are undoable from
  the lorebook's History panel; dynamic books appear on the Lorebooks page
  like any other.
- **Debug timeline**: `lorebook_seeding` (what the script could read),
  `dynamic_lorebook_ops` (applied/refused with reasons) and
  `dynamic_lorebook_injection` (what reached the prompt this turn).

The **Dynamic Lorebook Creator** template (Cantrips → Templates) is a ready
example: it files `<memstore key="name">content</memstore>` tags from each
response into the chat's dynamic book and strips the tags from the visible
reply.

The **Dynamic Lorebook RAG Executor** template is its companion. Raw
notes pile up as a chat runs long; the Executor periodically condenses them
with **one Passenger call** — merging duplicate entries, tightening wording,
sharpening keywords — and writes the consolidated entries back through
`context.lorebook`. The engine keeps injecting as usual; the script only
maintains the book. It fires when the book has grown by 800+ characters
since the last successful pass (roughly one extra LLM call every few turns,
not one per response), needs Passenger enabled and a `tool_use`-tagged
endpoint, and does nothing at all when Passenger is off or the call fails.
The thresholds are constants at the top of the template's code — edit them
after install to taste.

![Cantrip templates](media/gitv-cantrips-templates-rag.png)

*The Cantrips → Templates list with both Dynamic Lorebook entries,
captured 2026-11-19.*

### jslorebook Scripts

`<jslorebook>...</jslorebook>` blocks embedded in messages run sandboxed —
no network, no filesystem — with `context.lorebook` available, at the
position their code declares via a comment (`<pre-user>` or `<post-llm>`;
default pre-driver). The block itself is stripped from the forwarded
prompt either way. Ops pass through the same guards and caps as
cantrip-written lorebooks.

---

<a id="skills"></a>

## 7. Skills & Samples

![Skills and Samples](media/gitv-skills.png)

Skills and Writing Samples are reusable instruction blocks that can be attached to specific endpoints. They allow you to define behavioral directives and style references that are automatically injected into requests.

### Skills vs Writing Samples

**Skills** are behavioral instructions injected into the system message alongside character definition and lorebooks. They shape *what* the model does:

- "You are an expert at writing vivid combat scenes"
- "Always use third-person limited perspective"
- "Never break character during emotional moments"

Skills are wrapped in `<skills>` tags and appended to the system message, after lorebook injection but before cantrip processing.

**Writing Samples** are style references injected before the last user message. They shape *how* the model writes:

- "Match this prose style: [example text]"
- "Here is an example of the desired descriptive density"

Samples are wrapped in `<writing_sample>` tags and inserted as a system message immediately before the last user message, after summarization but before prefill. This keeps the style reference fresh in context.

### Creating Skills and Samples

1. Navigate to **Skills & Samples** in the sidebar
2. Use the **Skills** / **Writing Samples** tabs to switch between types
3. Click **New Skill** or **New Writing Sample**
4. Fill in name, description, and content (markdown supported)
5. Select the type if needed (Skill or Writing Sample)
6. Optionally set **Budget Weight** and **Reserved Tokens** — skill content is always injected in full; these only shape how the injection budget is divided among other resources (see [Context Budgeting](#settings))

![Skill Editor](media/gitv-skills-editor.png)

*The skill editor with Budget Weight and Reserved Tokens, captured 2026-11-21.*

Each row also carries **History** (version history) and **Export** (download as JSON) buttons.

### Attaching to Endpoints

1. Create or edit a skill/sample
2. In the edit modal, check the boxes next to endpoints you want to attach to
3. A skill/sample can be attached to multiple endpoints
4. Each endpoint can have multiple skills and samples

When a request comes through an endpoint, all attached skills are injected into the system message, then all attached samples are injected before the last user message.

---

<a id="tags-and-groups"></a>

## 8. Tags and Groups

![Tags and Groups](media/gitv-tags-and-groups.png)

The Tags and Groups page provides centralized management of all your lorebook and cantrip tags, plus the ability to create group collections activated by a single tag.

### Groups Tab

Groups let you activate multiple lorebooks and cantrips with a single tag. Instead of embedding five separate tags in your persona or scenario, create a group with tag `castlescene` and embed `<#castlescene#>`.

**Creating a Group:**

1. Click **+ Create Group**
2. Enter a **Name** and **Group Tag**
3. Check the lorebooks and cantrips to include
4. Optionally enable **Active** (blanket-applied on every message without needing the tag)
5. Optionally enable **Activate members directly** — when the group fires, every member runs regardless of its own tag or Active flag

**Group behavior:**

- Groups are always private (only the owner can use them)
- Groups activate in the normal pre-LLM phase
- Groups cannot nest into each other
- If a member lorebook or cantrip is deleted, the group logs a warning and continues
- If a resource is called multiple times in the same pipeline stage (e.g., via both its own tag and a group), only one instance activates

**Two activation modes.** By default a group is a *shortcut*: when it fires, it injects each member's own tag, so a member with no tag of its own is never reached — the editor lists such members so you can give them tags. With **Activate members directly** on, membership itself turns members on when the group activates (by its tag or its Active flag) — the mode for untagged members. Both modes only ever add; nothing can switch a member off.

![Tag group direct activation](media/gitv-taggroups-direct-activation.png)

*The group editor with direct activation on; the hint names the member that has no tag of its own. Captured 2026-11-20.*

### Tags Tab

The Tags tab shows all your lorebooks and cantrips in one table with their tags and visibility settings.

- **Tag**: Click the edit icon to change the tag. Shows the full activation tag (e.g., `<#lore-mytag#>`)
- **Visibility**: Toggle between Public and Private. Private tags only work for the owner. Public tags work for all users.

---

<a id="activation"></a>

## 9. The Activation Hierarchy

Five kinds of resource — lorebooks, cantrips, verification rules, maps and memory
rules — all answer the same question: *is this on for this request?* They answer
it the same way.

1. **Off is the default.** A resource participates only if something turns it on.
2. **Activation is a union. Sources add, never subtract.** There is deliberately
   no way to express "off", so no source can countermand another.
3. **Proximity wins.** A tag in the system prompt, the persona or the message
   text activates the resource **regardless of its Active flag**. The closer a
   source is to the message, the more authority it has.
4. **Active is the blanket source**, used when no tag has spoken. Active means
   "apply to everything", so an Active resource runs even when the request
   carries unrelated tags.

So a resource switched off in the UI still runs if a tag names it, and that is
correct — you asked for it by name, in the message.

One more union source: a tag group with **Activate members directly** on
turns its members on when the group fires, regardless of their own tags —
see [Tags and Groups](#tags-and-groups).

### Maps and memory rules are chosen, not stacked

Exactly one map and one memory rule can win, so rule 4 works differently for
them: Active cannot also mean "apply to everything", because blanket-running a
multi-stage map would silently multiply what every request costs.

They match on **their own tag** only, plus one explicit default — the **Default
Map** in Settings, or the untagged default memory rule. Rules 1-3 apply to them
unchanged.

### Tag format

Tags are written inline and stripped before the request is forwarded:

```
<#lore-worldbuilding#>  <#cantrip-dice#>  <#verify-tone#>
<#map-poker#>           <#memory-rule-longform#>
<#taggroup-mygame#>
```

A **tag group** activates several resources at once — see
[Tags and Groups](#tags-and-groups).

### Conversation binding (lexicon lorebooks)

Lorebooks have one more activation source: a **conversation binding**. The
`<LEXICON:name>` command creates one lorebook per chat and binds it to that
conversation (see [Action Commands](#command-tags)). A bound lorebook injects
in its own conversation regardless of its tag or Active flag — it is created
inactive and untagged precisely so it never blanket-runs anywhere else. The
binding only ever adds: no prompt tag can switch it off, and it touches no
other resource type.

One known limit: exporting and re-importing the chat on the client side
produces a new conversation id and orphans the binding. The lorebook still
exists and can be re-bound by running another `<LEXICON:...>` command in the
new chat.

### Command tags are separate

`<COMMAND:setting>` tags (e.g. `<VERIFY:off>`) control the pipeline for one
request rather than activating a resource. They are covered in
[Command Tags](#command-tags).

---

<a id="command-tags"></a>

## 10. Command Tags

Command tags are inline directives placed in the user's message text that override pipeline behavior. They are automatically stripped before the request reaches the LLM — the writing LLM never sees them.

### Syntax

```
<COMMAND:setting>          One-off override (this request only)
<COMMAND:setting:persist>  Persistent override (saved to conversation memory)
<COMMAND:reset>            Clears persistent override for this command
```

Tags are case-insensitive: `<verify:off>` works the same as `<VERIFY:OFF>`.

### Available Commands

| Command | Controls | What `off` Does | What `on` Does |
|---------|----------|-----------------|----------------|
| `VERIFY` | Verification (Navigator) | Skip verification for this message | Force verification even if GUI setting is off |
| `SUMMARY` | Conversation summarization | Skip compression for this message | Force summarization check |
| `FORBIDDEN` | Forbidden words scanner | Skip forbidden word scan | Force scan even if GUI setting is off |
| `MEMORY` | Memory injection + extraction | Skip memory injection and `<memstore>` extraction | Force memory processing |
| `DRIVER` | Driver-callable tools | Disable tool access for this message | Force tool access if tools are available |
| `MAP` | Map pipelines | Run the standard single-stage pipeline for this message instead of any map | Force map resolution if a map is available |

### Precedence

Three tiers, highest to lowest:

1. **One-off** (no `:persist`) — applies to the current request only, then reverts
2. **Persistent** (`:persist`) — saved to conversation memory, applies to all subsequent messages until reset
3. **GUI setting** — the default configured in the web UI (used when no override exists)

A one-off always overrides a persistent override for that single request. The persistent override resumes on the next message.

### Example Session

```
Message 1: "Fight the dragon <VERIFY:off:persist>"   -> Verification off, saved to chat memory
Message 2: "Continue"                                -> Verification still off (persistent)
Message 3: "Keep going <VERIFY:on>"                  -> Verification on for THIS message only
Message 4: "More"                                    -> Verification off again (persistent resumes)
Message 5: "Done <VERIFY:reset>"                     -> Persistent cleared, GUI setting resumes
```

Persistent overrides are scoped per-conversation. Different chats have independent override state. Overrides appear as memory entries with the `__cmd_persist_` prefix on the Memories page.

### Action Commands

Action commands look like command tags but carry free text instead of on/off. They are stripped before the request reaches the LLM, and the first occurrence per request wins.

| Command | Effect |
|---------|--------|
| `<LEXICON:name>` | Compiles a lorebook entry for the named thing — a character, creature, item, spell, place or faction — from the conversation via one side LLM call, and files it in a **per-chat lexicon lorebook**. The entry surfaces in later scenes when its keys are mentioned. Re-running the command for the same name revises the entry. |
| `<CANTRIP:description>` | Queues a cantrip draft for the **Assistant pane** (a badge appears on the pane). Starting a draft seeds an assistant conversation with your description and a snapshot of the conversation; from there the assistant drafts, validates and creates the cantrip under the normal permission flow. |

**Lexicon settings** (Settings → Chat Lexicon & Cantrip Drafts): the compiler defaults to on — typing the command is the opt-in — and starts on the endpoint picked for it, else on the [default endpoint](#on-failure), like every other feature with no pick of its own. An endpoint that fails does what its [On Failure](#on-failure) settings say; the compile moves on to no other endpoint by itself. A compile that fails writes nothing and the request forwards untouched, and the reply carries a note saying so (`Nothing was written for 'Ironhold'.`) — whether the call failed on every attempt or answered with text that could not be read as an entry. A safety-scan refusal or the size cap is still skipped without a note. The entry simply does not exist until a compile succeeds.

![Chat Lexicon settings card](media/gitv-settings-lexicon.png)

*The Chat Lexicon & Cantrip Drafts card in Settings, captured 2026-12-10.*

**Cantrip auto-install** is doubly gated, and both switches default to off: an admin allows it under Admin → Global Caps, and you enable your half in Settings. With both on, `<CANTRIP:...>` drafts, validates, smoke-tests and installs the cantrip inside the request instead of queueing it — a draft that fails validation or the safety scan is refused, and one that fails only its sandbox smoke test is installed **disabled** with the findings recorded. Either way you get a one-line `[OOC: GitV: ...]` note in the reply. These notes are stripped from the history on the next request, and they are the only `[OOC: ...]` blocks GitV removes — your own OOC notes always reach the model.

![Cantrip auto-install: the admin half of the gate](media/gitv-admin-cantrip-auto-install.png)

*The Assistant card on the Admin page's Global Caps tab, with the auto-install switch, captured 2026-11-20.*

---

<a id="macros"></a>

## Macro Expansion

`{{user}}` and `{{char}}` in the outgoing prompt are replaced with the user's and character's names before the request is forwarded — case-insensitively, in every message, after lorebooks, cantrips and skills have injected (so macros inside injected lorebook entries work). Map requests expand too: every stage sees expanded text.

**Name resolution, in order:**

1. `X-User-Name` / `X-Char-Name` (or `X-Character-Name`) request headers
2. The character's name from JanitorAI persona sections, or a `Character:` / `Persona:` line in the system prompt
3. The user's name from `<UserPersona>` (`User:` / `Name:` inside it) or a `User:` line

A `Name:` line on its own is deliberately not trusted — card-style prompts use it for the *character*. When the character's name cannot be resolved, `{{char}}` is left untouched rather than blanked out. `<jslorebook>` blocks are skipped (their code sees the raw macros), the response side is never rewritten, and expansions appear in the Debug timeline as **Macro Expansion**.

---

<a id="verification"></a>

## 11. Verification

Verification uses a separate LLM (the **Navigator**) to check the writing LLM's (the **Driver's**) responses against configurable rules. If a response violates a rule, the system automatically resubmits with corrective instructions.

The Verification page has five tabs: **Rules**, **Settings**, **Logs**, **Forbidden Words**, and **Test**.

### Rules Tab

![Verification Rules](media/gitv-verification-rules.png)

*The rules list — the **Regex** badge marks rules carrying a pre-check pattern, captured 2026-11-20.*

Each rule contains:
- **Name**: A label for the rule
- **Description**: Optional notes
- **Verification Prompt**: Instructions for the Navigator (e.g., "The response must contain the string MARKER:")
- **Regex Pre-Check** (optional): a regular expression checked against the reply *before* the Navigator LLM is called — a match rejects the reply immediately, saving a judge call on obviously-violating output. Validated on save (must compile; capped at 1024 characters). Rules with a pattern show a **Regex** badge on their card. A rule that carries only a pattern needs no judge endpoint: the pattern is the whole check, so it runs even when no **Verification Endpoint** is set and costs no judge tokens. A match still triggers the rule's normal resubmission of the Driver request.
- **Max Retries**: How many times to resubmit before giving up (default 2)
- **Execution Order**: Sort order when multiple rules are active
- **Resubmission Strategy**: How to handle violations:
  - **Add Instructions**: Appends a corrective system message to the request
  - **Rewrite**: Sends the bad response back with rewrite instructions
- **Verification Endpoint Override**: Use a specific endpoint for this rule (leave as "Use global setting" for the default). A rule with an override is judged there even when no global **Verification Endpoint** is set
- **Verification Model Override**: Use a specific model for this rule (leave blank for the global setting)

Each rule card has an **ON/OFF toggle** to enable/disable without editing. Rules are taggable and activate via `<#verify-tag#>` in persona or message text.

![Edit Verification Rule](media/gitv-verification-rules-edit-rule-example.png)

*The rule editor with the Regex Pre-Check field, captured 2026-11-20.*

### Settings Tab

![Verification Settings](media/gitv-verification-settings.png)

Configure the Navigator:
- **Verification Enabled**: Master toggle for response verification
- **Verification Endpoint**: Which endpoint to use for Navigator checks (can be the same or different from your Driver endpoint). It can be left unset when every active rule carries a **Regex Pre-Check** or its own endpoint override; a rule that needs the Navigator LLM cannot run without one
- **Verification Model**: Which model to use for checking (a fast, instruction-following model is recommended)

**Note:** When verification is enabled, streaming requests are automatically converted to non-streaming to allow the full response to be checked before returning to the client.

### Logs Tab

![Verification Logs](media/gitv-verification-logs.png)

The logs tab shows the history of verification checks:
- **Rule**: Which rule was evaluated
- **Result**: Approved or Rejected
- **Severity**: How serious the violation was (none, low, medium, high)
- **Retries**: How many resubmission attempts were made
- **Reason**: Why the response was rejected (if applicable)
- **Time**: When the check occurred

Use the **Refresh** button to update the list, or toggle **Auto** for automatic refresh every 15 seconds.

### Forbidden Words Tab

![Forbidden Words](media/gitv-verification-forbidden-words.png)

*The Forbidden Phrases card with the Regex toggle (one regex entry showing its Yes badge), captured 2026-11-20.*

The Forbidden Words tab provides a fast, string-matching check that runs before the Navigator. This is more efficient than using an LLM for simple word/phrase filters.

**How it works:**

1. After the Driver responds, the response is scanned against your list of forbidden phrases — on every request type, including buffered streaming responses (see [Streaming and Status](#streaming-and-status) to disable that)
2. Any matches are collected into a violation summary
3. If matches are found and the Navigator is enabled, the summary is prepended to the verification prompt as a `[FORBIDDEN CONTENT DETECTED]` block
4. When the Navigator rejects a response and regenerates it, the retry is re-scanned before it is judged — a retry that swaps one forbidden phrase for another does not pass on the previous response's stale findings
5. If the Navigator has no rules configured, matches are logged but the response is still returned; the retry loop requires at least one verification rule

**Settings:**
- **Enable Forbidden Words Check**: Master toggle
- **Case Sensitive**: Whether to match case-sensitively (default: off, matching is case-insensitive)

Add forbidden words or phrases via the input field. Each phrase is checked literally against the response text; tick the **Regex** checkbox to enter a phrase as a regular expression instead (its row shows a Yes badge in the Regex column). Use the **Test Scanner** to paste any text and see which forbidden phrases would match, with positions and occurrence counts.

### Test Tab

![Verification Test](media/gitv-verification-test.png)

The test panel lets you check sample responses against a verification rule without sending traffic through the proxy:

1. Enter or paste **response content** to evaluate
2. Select a saved **rule** from the dropdown to auto-load its prompt, or enter a **custom verification prompt**
3. Select an **endpoint** and **model** for the check
4. Click **Run Verification Check**

The result shows whether the response was approved or rejected, along with the reason and severity. If the verification model returns thinking/reasoning output, it is displayed in a highlighted **Model Thinking** section. The raw LLM response is available in a collapsible **Raw LLM Response** section.

### When a Rule Does Not Run

If the verification endpoint cannot be reached, the check is **skipped and the
response is returned unchecked**. That is deliberate — an endpoint outage must
not block your reply — but it is reported rather than silently passing:

> Verification resulted in a 404 error, so rule 'No Purple Prose' did not
> process. The response was returned unchecked.

The same sentence appears in three places: the run's Verification stage in
Debug, the reason column on the **Logs** tab, and an amber banner on the
**Test** tab. A rule that did not run never shows as approved. The reply
carries a note as well: `[OOC: GitV: The 'No Purple Prose' check failed:
model 'gpt-4o' failed on endpoint 'OpenAI' (HTTP 404: not found). The reply
was not checked.]`

If you see this, check that the endpoint on **Verification -> Settings** (or the
rule's own override) is reachable, and that its **Provider** setting matches the
API it actually speaks. A **Regex Pre-Check** is not held up by any of this: it
runs before the endpoint is consulted.

A rule can also have nothing set to run it. With verification on and no
endpoint for any rule — none picked on **Verification -> Settings**, none on
the rule — no reply is checked, and until 0.55.0 that looked the same as
verification being off. The reply now says so: `[OOC: GitV: Verification did
not run: it is on, but no endpoint is set for any of its rules. No rule
checked the reply.]` A rule with a **Regex Pre-Check** and no endpoint runs on
the regex alone and says nothing.

---

<a id="memories"></a>

## 12. Memories

![Memories Page](media/gitv-memories.png)

The Memories page shows persistent data and summarization overrides.

### Persistent Memory (Flags)

Persistent memories are discrete key/value facts the LLM chooses to remember across turns:

1. The LLM includes `<memstore>` tags in its response:
   ```
   <memstore key="location">Dragon's Breath Tavern</memstore>
   ```
2. GitInTheVan extracts these tags, stores them per-conversation, and strips them from the response
3. On the next request, stored memories are injected as a `[PERSISTENT MEMORY]` system block

The memories table shows each memory's key, value, conversation, and last-updated time. Memories can be edited or deleted manually.

### Conversation Summaries

When summarization is enabled (see [Settings](#settings)), long conversations are automatically compressed. The summaries section shows:

- **Chat**: Internal conversation identifier
- **Messages**: How many messages were compressed into the summary
- **Tokens**: Estimated token count at time of summarization
- **Updated**: When the summary was last generated

Click **View** to expand and read the full summary text. Click **Delete** to remove a summary (the conversation will be re-summarized next time it exceeds the threshold).

### Memory Rules

![Add Memory Rule](media/gitv-memories-add-rule.png)

Memory Rules override summarization behavior for specific conversations. Rules are taggable — they activate via `<#memory-rule-tag#>` in persona or message text. A rule with no tag acts as the default fallback. Each rule can also be exported as JSON (**Export**) and keeps version history (**History**).

Each rule can override:
- **Summarization Enabled**: Turn summarization on or off for matching conversations
- **Token Threshold**: Override the global threshold (0 = use global)
- **Keep Recent**: Override the global keep-recent count (0 = use global)
- **Custom Prompt**: Override the summarization prompt (empty = use global)

Rules are evaluated in execution order. The first matching tagged rule wins. If no tagged rules match, the default (untagged) rule applies. If no rules exist, global settings are used.

To create a memory rule:
1. Click **+ Add Rule** in the Memory Rules section
2. Enter a **Name** and optional **Tag**
3. Configure which settings to override (set to 0 or empty to inherit global)
4. Click **Create**

Use **Edit** to modify a rule and the **ON/OFF** toggle to enable/disable without deleting. **Export** downloads the rule as JSON (the **History** button keeps its version history).

### Scenario Summarization Rules

Scenario summarization automatically compresses the system message (character definition + scenario + lorebooks) when it exceeds a token threshold. This is critical for large lorebooks or complex character cards that can consume thousands of tokens.

**Two firing positions:**

- **Pre** — Fires after memory injection, before lorebooks and cantrips. Controls the size of the author-provided scenario (character card, OOC instructions, stored memories).
- **Post** — Fires after cantrips, skills, and lorebooks have been applied. Controls the final system message size before it reaches the model.

Both positions can fire on the same request. Each position independently picks the highest-triggered rule (sorted by threshold descending). For example:
- A Pre rule at 3,000 tokens summarizes a bloated 6,000-token character card down to 2,500
- GITV adds lorebooks and skills bringing it to 5,000 tokens
- A Post rule at 6,000 tokens does not trigger (5,000 < 6,000) — good, it's within budget

**Rule fields:**
- **Token Threshold**: Summarize when system message exceeds this
- **Fire Position**: Pre or Post
- **Endpoint**: Which LLM endpoint to use (default = main endpoint)
- **Model**: Specific model for summarization (default = endpoint's default model)
- **Prompt**: Custom summarization prompt (empty = use built-in default)

> Use a fast, cheap model for low-threshold rules and a more capable model for high-threshold rules. Scenario summarization only sends the system message (never chat messages) to the summarization LLM.

Scenario rules can be shared via content packs in the `scenario_rules/` folder.

---

<a id="storage"></a>

## 13. Storage

The **Storage** page is a direct window onto the cantrip persistent
stores — `context.chat_data` (per conversation), `context.cantrip_data`
(per cantrip) and `context.user_data` (global to you). Scripts read and
write them; this page lets you see what has accumulated, fix a value,
export or import bundles, and move a conversation's state elsewhere.

![The Storage page](media/gitv-storage-page.png)

*The Storage page: the chat-data card with a conversation selected, the cantrip-data card and the global user-data card. Each row keeps its Edit, Copy and Delete in view however long the value is; a long preview is trimmed with an ellipsis — click the row to expand the full value. Captured 2026-12-08.*

### Chat Data

Grouped by conversation. Pick a conversation to see its keys and values;
each row shows its size and last-update time. Click a row to expand its full
value, **Edit** to change the key or value (values are JSON — an edit that
does not parse is refused), **Copy** to duplicate the row into another
conversation, **Delete** to remove it.

Conversation-level actions: **Export** downloads the conversation's rows as
a JSON bundle, **Copy To…** duplicates every row into a target conversation
(keys that already exist there are skipped and reported), and **Clear**
deletes every row for that conversation.

### Cantrip Data

Pick a cantrip to browse its per-cantrip store — the one that persists
across all chats. Same row actions; **Export** downloads that cantrip's
rows.

### User Data

Your global store, shared across all chats and cantrips. Same row actions,
plus **Export All**.

### Import

Each card's **Import…** accepts a previously exported bundle. Imports are
upserts: a row whose key already exists is updated, never duplicated, and
anything refused (too large, invalid key) is reported per-row rather than
silently dropped. Chat bundles that carry no conversation id import into the
conversation id you name in the field beside the button; cantrip bundles
import into the cantrip selected on the card.

### Limits and safety

Values are content: edits are size-checked against the admin memory-rule cap
and sanitized like every other content write. Every stored value is JSON by
construction, so the editor validates before saving — a broken value cannot
corrupt a store a script later reads. All routes are scoped to your account;
another user's rows are invisible.

---

<a id="maps"></a>

## 14. Maps

![Maps List](media/gitv-maps.png)

Maps are workflow presets that chain multiple LLM stages into a single request. Each stage can have its own lorebooks, cantrips, LLM endpoint, verification, and output handling. For example: a Writing LLM that produces a scene, a Gamemaster LLM that evaluates rules, and a Narrator LLM that polishes the final output.

When no map is active, the standard single-stage pipeline runs.

### Map List

The table shows each map with:
- **Name** and description
- **Stages**: Number of LLM stages in the chain
- **Tag**: Activation tag (click to copy the `<#map-tag#>` string)
- **Active**: ON/OFF toggle
- **Actions**: Edit, Duplicate, History, Export, Delete

**Duplicate** copies the map — every stage with its instructions, endpoint pins, verification settings, output modes and conditions, and each stage's attached lorebooks/cantrips — into a new map named `... (Copy)` that starts **inactive**.

### Map Activation

Maps activate via `<#map-tag#>` tags in persona or message text, the same tag system used by lorebooks, cantrips, and verification rules. One map per request (first match wins). When no map tag is present, the standard pipeline runs.

### Map Editor

The editor is a vertical series of cards. The first card configures the map itself:

- **Name**: A label for the map
- **Description**: Optional summary
- **Tag**: Activation tag for `<#map-tag#>` matching
- **Version** and **Author**: Metadata for sharing
- **Public**: Whether other users can see and use this map
- **Global LLM Instructions**: Text shown to every LLM stage in the chain
- **Final-Output Navigator Pass** (default off): when enabled, active verification rules are checked once against the map's **final** output. This pass is **report-only** — a failing rule is logged and shown in the Debug timeline but never re-runs the map or changes the reply (you have already paid for every stage by then). It respects `<VERIFY:off>`. For retries and regeneration, use per-stage verification instead; enabling both judges the same content twice.

![Map Editor - Settings](media/gitv-maps-edit-1.png)

*The map settings card with the Final-Output Navigator Pass toggle, captured 2026-11-20.*

Each subsequent card is a **stage**:

![Map Editor - Stage](media/gitv-maps-edit-2.png)

*The stage editor with History Window, captured 2026-11-22.*

- **Stage Name**: A label for the stage
- **System Instructions**: Instructions specific to this stage's LLM (prepended to its call)
- **Endpoint**: Which endpoint to use for this stage (blank = your default endpoint)
- **Model Override**: Force a specific model for this stage (blank = endpoint default)
- **Driver-Callable Turns**: Maximum tool-call rounds for this stage (0 = disabled). The stage offers **its own** attached cantrips as tools: the model is told they exist, a `<call:tool_name>` tag executes the tool, and the loop re-forwards through the stage's endpoint until the model answers without calling.
- **Output Mode**: How this stage's output feeds the next stage (see below)
- **Base Prompt**: **Full** (default) rebuilds the stage from the client's prompt and all pre-map injections. **Blank** drops every system message from the stage's copy — the stage instructions become the system message — so lightweight utility stages (summarize, extract, judge) run without persona/scenario noise.
- **History Window**: `0` (default) sends the stage the full conversation. A number `N` sends only the newest `N` non-system messages; every system message and your newest message are always kept, so a window that would cut your newest message off keeps exactly `N` messages by dropping its oldest instead. It applies to this stage's copy only — later stages and the final reply still see the full history. (A cantrip's `context.history.keep_recent(n)` is the per-request version, and keeps one more message in that case.) A stage's attached pre-Driver cantrips can trim further with `context.strip` and `context.history`.
- **Run Condition**: Optional. The stage runs only when the chat's stored data (`context.chat_data`) satisfies a small condition: a dot-path (`world.day`), an operator (`exists`, `is missing`, `==`, `!=`, `>=`, `>`, `<=`, `<`) and a value. Checked before anything the stage would spend — a skipped stage costs nothing and shows as *Map Stage Skipped* in the Debug timeline. Blank runs always.
- **Attached Lorebooks**: Lorebooks injected before this stage's LLM call
- **Attached Cantrips**: Cantrips run before this stage's LLM call (with a **Sticky** option)

![Map Editor - Stage Options](media/gitv-maps-stage-qol.png)

*The stage editor with its extra options (Base Prompt, Output Mode including Capture, Run Condition), captured 2026-11-18.*

![Map Editor - Verification](media/gitv-maps-edit-3.png)

Each stage can optionally enable **Verification** with its own Navigator instructions, endpoint, model, and max retries. When enabled, the stage's response is checked before passing to the next stage.

**"+ Add Stage"** adds stages to the chain (up to the maximum). Use **Remove Stage** to delete a stage.

### Output Modes

Each stage's output is handled before the next stage runs:

| Mode | Behavior |
|------|----------|
| **Persist** (default) | Stage output is added to the conversation as an assistant message before the next stage runs |
| **Sanitize** | Stage output is converted to a system context block (e.g., `[STAGE N OUTPUT]`) and stripped from message history |
| **Discard** | Stage output is dropped entirely (only used for verification within its own stage) |
| **Capture** | Stage output goes to this stage's own cantrips instead of the prompt: they run post-driver with the output as `context.response.content`, and whatever they write to their stores persists — the ledger-capture pattern (a "World" stage that files its output into `chat_data`). Like discard, the output never feeds later stages. |

### Cantrip-Nominated Maps

A pre-driver cantrip can ask for a map by tag: `context.maps.activate("world")`. The nominated tag competes in normal map selection — it can select a tagged (even inactive) map nothing else would have chosen, but it never stacks maps, and `<MAP:off>` suppresses it like any other map activation. One caution: the nomination is resolved after the global cantrip pass, so a cantrip that both runs globally and is bound to a stage of the nominated map will run twice in that request.

### Request Facts for Cantrips

Every cantrip context now carries `context.request` — read-only facts about the current request: `model`, `stream`, and, inside a map, `is_map`, `map_name`, `map_stage_index`, `map_stage_name` and `map_stage_endpoint`. A stage cantrip can branch on which stage it is in instead of guessing from timing.

### Sticky vs Stage-Only Resources

Cantrip and lorebook attachments have a **Sticky** option:
- **Sticky**: The injection persists through all subsequent stages
- **Stage-only** (default): The injection is stripped after this stage completes

This lets a shared world-setting lorebook remain active across the whole chain while a stage-specific cantrip runs only once.

### Import and Export

Maps export as a single JSON file containing all stages, resource contents, and configuration. Imported maps create copies of embedded lorebooks and cantrips owned by the importing user, so maps are fully self-contained.

Endpoints are not part of the export. A stage keeps its **Endpoint Tag**, and an embedded cantrip keeps the Role Tags its Passenger calls use. When none of your enabled endpoints carries one of those tags, the import lists it, so you can create an endpoint with that Role Tag or change the tag afterwards. Until then that stage, or those calls, run on your default endpoint.

Maps also keep version history like every other resource type: every update and delete stores the previous version (all stages and their attachments), and the **History** button lists them. A restore recreates the stages and attachments; if a stage referenced an endpoint, cantrip or lorebook that no longer exists, the restore drops that reference and says so in its notes rather than recreating wiring that can never load.

![Map Import](media/gitv-maps-edit-4.png)

When importing, choose a **Resource Handling** mode:

| Mode | Behavior |
|------|----------|
| **Keep Both** | Always create new copies of resources |
| **Reuse Existing** | Link to same-named resources you already have |
| **Overwrite** | Update same-named resources with the imported versions |

### Content Pack Integration

Maps integrate with the content pack system. A `maps/` folder in a git repository is auto-discovered, and map files can be installed or forked like other resources. The safety scanner checks map JSON and any embedded cantrip code before installation.

### Example Map

A complete example map — the Gambling Hall (a 3-stage casino game with driver-callable card dealing, money tracking, and personality assignment) — is included in `docs/examples/map/`. It contains individual cantrip/lorebook components with build instructions, plus a pre-exported `map_gambling_hall.json` you can import directly. See the [example map guide](examples/map/README.md) for setup instructions.

---

<a id="content-packs"></a>

## 15. Content Packs

![Content Packs](media/gitv-content-packs.png)

The Content Packs page lets you browse and install resources from git repositories or local folders. GitInTheVan works with any standard git endpoint (GitHub, Gitea, GitLab) plus admin-linked local folders.

The page has two tabs: **Browse** (link, browse, sync, and install from repos) and **Create Pack** (export your own resources as a git-ready pack).

**WARNING**: Content from external repositories is not verified by GitInTheVan. Download and install at your own risk.

### Linking a Repository

![Link Repository](media/gitv-content-packs-link-repository.png)

1. Click **"+ Link Repository"**
2. Enter a **Name** for the repo
3. Enter the **Git URL** (HTTPS only)
4. Optionally set the **Branch** (defaults to main)
5. Optionally enter a **Token** for private repos
6. Click **Link**

GitInTheVan clones the repo and reads `descriptions.json` (the manifest). If no manifest exists, it auto-discovers files from the `cantrips/`, `lorebooks/`, `rules/`, `scenario_rules/`, `skills/`, and `maps/` folders.

### Linking a Local Folder (Admin Only)

Admins can link a local filesystem path as a content pack source:

1. Click **"+ Link Local Folder"** (visible to admins only)
2. Enter a display name and the folder path on the server
3. Optionally uncheck "Global" if you don't want all users to see it
4. Click **Link**

Global repos are visible to all users. Non-admin users can browse and install from them but cannot remove them. Only the admin who created a global repo can remove it.

### Creating a Content Pack

The **Create Pack** tab lets you export your own resources as a git-ready pack:

1. Switch to the **Create Pack** tab
2. Enter pack name, author, and description
3. Filter by type and check the resources you want to include — **Select All** acts on the filtered list, so filtering to one type and clicking it selects every object of that type (a one-click "export all my cantrips")
4. Click **Export Pack**

Cantrips, lorebooks, skills and samples, verification rules, memory rules, scenario rules and maps are all packable.

The downloaded zip contains:
- Serialized JSON files for each resource (in type folders)
- `descriptions.json` manifest
- `README.md` with deployment and sharing instructions

The README includes notes about NSFW-friendly platforms (Gitea, Forgejo) since some platforms like GitHub may not be suitable for adult content packs.

### Browsing Files

![Browse Files](media/gitv-content-packs-browse.png)

After linking or syncing, the browser shows all available files with:

- **Filter by Type**: All, Cantrips, Lorebooks, Skills, Rules, Memory Rules, Scenario Rules, Maps
- **Filter by Author**: Filter to specific creators
- **Sort by**: Name, Recently Updated, or Type

Each file shows its name, type, author, version, and description.

### Install vs Fork

- **Install**: Creates a linked copy in your account. Tracks the repo for update notifications. You can update to the latest version or pin to a specific commit.
- **Fork**: Creates an independent copy. No link to the repo. You own and edit it freely.

Both options install the resource in a **disabled** state. You must manually enable it after reviewing.

### Safety Scanner

Before installation, every file is scanned for potential risks:

| Severity | What It Detects | Behavior |
|----------|----------------|----------|
| Critical | Network access (fetch, WebSocket), filesystem access, process execution, dynamic imports | Blocks installation |
| Warning | eval(), external URLs, infinite loops, oversized content | Allows install with alert |
| Clean | No issues found | Installs normally |

All installed items start disabled regardless of scan result.

### Managing Installed Items

The installed items panel shows everything you've installed from repos:

- **Enable/Disable**: Toggle the resource on/off
- **Uninstall**: Removes the resource from your account entirely
- **Scan badge**: Shows the scan result (Clean, Warning, Critical)

### Syncing Repos

Click **Sync** on a repo to re-fetch the latest `descriptions.json` and file list. This checks for new files and updates.

---

<a id="debug"></a>

## 16. Debug and Comparing Runs

*Available to all users. Enable **Debug Mode** in Settings first, then send a
message through the proxy.*

The **Debug** tab sits beside **Overview** at the top of the Dashboard. It is a
passive tap: it records what the pipeline did, and changes nothing about what it
does. Streaming and non-streaming requests are both captured.

![Debug run detail](media/gitv-debug-run.png)

*The run detail with the metrics bar, including Cached, captured 2026-11-22.*

### Recent Runs

Newest first, each showing the model, timestamp, stage count, token total and
wall-clock time — plus cached tokens when the provider reported them. Runs are pruned to a limit set by your administrator, so a run
you want to keep needs **Save** — saved runs are exempt from pruning and are
what the save-slot counter at the top refers to. **Rename** gives a run a label
you will recognise later; **Delete** removes one; **Clear All** empties the list.

A run close to being pruned is marked *near eviction — save it to keep it*.

**Large runs.** Each run is stored within the *Max Size Per Debug Run* limit your
administrator sets. A run stores each cantrip's code once, and a message snapshot only
where a stage changed the messages. When a run is still over the limit, the cantrips'
source code goes first: each cantrip keeps its code hash, so Compare still shows that
the code changed, but not the line-by-line diff. Then the largest message snapshots go.
The run says what it lost, and a stage without its snapshots says *Message snapshots
were dropped to fit the trace size limit*. A request carrying a lot of lore, plus big
cantrips like the KoK kit's, needs about 2,500 KB to keep every snapshot.

### Run detail

**Metrics.** Tokens (split into prompt and completion), how many tokens the
pipeline injected, total time, pipeline overhead — the share of the wall clock
not spent waiting on an LLM — tokens per second, and the number of upstream LLM
calls.

**Cached** is the part of the prompt the provider served from its prompt cache
(OpenAI and Gemini report it as `cached_tokens`, Anthropic as
`cache_read_input_tokens`), shown as a count and as a share of the prompt. A
high share means the start of your prompt is staying identical from turn to
turn — the `user_tail` injection position and summarization **Block Size** are
the two settings that most affect it. When no upstream call reported a
count, the tile reads **Not reported**. That is not a zero: a zero means the
provider said that nothing was cached.

![Cached: Not reported](media/gitv-debug-cached-not-reported.png)

*The Run detail for a provider that gives no cached count, captured 2026-11-30.*

Token counts come from the provider's own `usage` object where one is returned,
and from an estimate where it is not. The two are never mixed silently: a run
whose calls disagree is badged so a comparison cannot quietly compare a
measurement against a guess.

**Upstream calls.** One row per call, labelled by purpose — `MAIN` for the
Driver, `VERIFICATION_JUDGE`, `SUMMARIZER`, `MAP_STAGE` — with the endpoint,
model, latency and token split. Failed failover attempts appear here too, since
a run that tried two endpoints spent both latencies. A failed attempt also
shows the provider's own reason, such as `no router for requested model` or
`Your prepayment credits are depleted`, so you can see why GitInTheVan moved on
to the next endpoint.

**Cantrips.** Every cantrip considered, whether it ran, and if not, why — most
often that its tag was not present in the request.

**Pipeline timeline.** Each stage in order, with a **changed** badge when it
modified the messages. Expand one for the before/after message snapshots, the
metadata behind it (matched keywords, memory keys, budget allocation, cantrip
console output, tool calls, resolved LLM parameters and which layer supplied
each), and the setting that controls it.

### Comparing runs

![Comparing runs](media/gitv-debug-compare.png)

*Two saved runs compared, each column showing its Cached figure, captured 2026-11-22.*

**Compare runs** puts up to four side by side. One is the **baseline** — set it
with the radio button — and the others are expressed as differences from it:
token and timing deltas with direction and percentage, and a word-level diff of
the response text.

This is the loop the feature exists for: change a cantrip or a parameter, replay,
and read what actually moved.

Differences in model, endpoint or provider are called out explicitly, because a
run served by a different endpoint is not really comparable to the baseline.

### Replay

**Replay** re-sends a run's original messages through the *current*
configuration and links the result back to the run it came from. It is a
one-shot "same input, today's config" check that writes nothing.

Replays go through the real pipeline — the same code path a client hits — because
a replay that took a shortcut would stop being evidence.

### Sandbox copies

**Create sandbox copy** forks a run into something you can iterate on. The fork
copies the request *and* the conversation state it read — memories, chat data,
summary — into a conversation of its own, so repeated runs accumulate there and
the original thread is never touched. Cantrip stores scoped to you rather than
the chat (`user_data`, `cantrip_data`) are read so the run sees real state, but
a sandbox or replay never writes them.

From a sandbox you can run it, edit the prompt, reset it to the state it was
forked from, or delete it and its state entirely.

**Nothing is sent back to the service the original request came from.** A
sandbox run starts inside GitInTheVan and its response is displayed here, so a
chat platform that is not expecting a reply never receives one.

Sandboxes complement replay rather than replacing it: replay is one-shot and
writes nothing, a sandbox is a scenario you keep.

### Exporting

**Export .md** and **Export .json** save a run — or a whole comparison — to a
file. The JSON export is the full trace, which is what to attach to a bug report.
A message snapshot that is the same as an earlier one is written once. Each later
copy is a single line, such as
`Unchanged since stage 9 (Dynamic Lorebook Injection), sha 1a2b3c4d5e6f`, and
the stage's `messages_before_unchanged_since` or `messages_after_unchanged_since`
field holds that stage's number (0 means `original_messages`). A run whose prompt
changes in only a few stages downloads at a tenth of the size or less.

---

<a id="metrics"></a>

## 17. Metrics

![Metrics page](media/gitv-metrics.png)

*Captured 2026-11-22, against 0.46.0.*

The **Metrics** page shows what your pipeline costs over time: which lorebook entries, cantrips
and other injected content bloat your prompt budget, and what each LLM role (driver, judge,
summarizer, map stage) actually costs in tokens and latency. Where the [Debug page](#debug)
shows one run, Metrics shows the trend.

Recording is always on. Every authenticated request through the proxy writes one row per
prompt-mutating object that fired and one row per upstream LLM call — debug mode is not required.
Sandbox and replay runs are recorded too, but flagged; they are excluded from the default view so
they cannot skew live-traffic statistics, and the **Include sandbox/replay** checkbox brings them
back.

### Reading the page

- **Window** (7 / 30 / 90 days), **Chat** filter and the sandbox/replay toggle apply to both
  tables. **Refresh** reloads.
- **Prompt Objects** lists every object that changed a prompt in the window: how many times it
  fired, the total and average token delta it caused, and which book (for lorebook entries) or
  map (for stage objects) it belongs to. A positive delta adds to your prompt; a negative one
  (a cantrip that trims content, a summarizer that compresses it) takes away. Sorted by impact.
- **LLM Calls** groups upstream calls by role, endpoint and model: call count, success rate,
  retry and failover counts, median latency, and token totals. Judge rows carry the verification
  rule that ran. The **Cached Tok** column is the part of each group's prompt that the provider
  served from its prompt cache.
- **Recent Rows** shows the raw last 20 rows of each table, including flagged ones, for
  checking exactly what one request recorded.

The totals along the top — **LLM Calls**, **Prompt Tokens**, **Cached Tokens** and
**Completion Tokens** — sum the window. **Cached Tokens** carries the share of prompt tokens
it represents. Cached figures come only from providers that report caching (OpenAI, Gemini and
Anthropic do); calls that do not report it count as zero, so a low share may mean your provider
is silent rather than that nothing was cached.

### About the numbers

Token counts come from the upstream `usage` object when your provider returns one, and from a
chars-per-4 estimate when it does not. The two are never blended silently — the tables say which
source each row used, and a group whose calls disagree is marked *mixed*. Estimates are close
enough to spot a lorebook entry that adds a thousand tokens per message; they are not an invoice.

Rows are kept for the admin-configured retention period (**Metrics Retention**, default 30 days,
on the Admin page) and pruned automatically. Metrics are per-user: your tables show your traffic
only.

![Metrics retention setting on the Admin page](media/gitv-admin-metrics-retention.png)

*The Debug Runs card on the Admin page's Global Caps tab, captured 2026-11-20.*

---

<a id="settings"></a>

## 18. Settings

![Settings Page](media/gitv-settings.png)

The Settings page configures your default proxy behavior, streaming UX, summarization, and pipeline features.

### Proxy Configuration

- **Default Endpoint**: Which endpoint to use when no specific routing applies
- **Debug Mode**: Capture pipeline stage data for the last 20 exchanges. View captured data on the Debug tab under Dashboard.

Model configuration is per-endpoint — there is no model override here. Set the **Default Model** on each endpoint in the Endpoints page; it is used as a fallback when the client doesn't specify one.

**Default Parameters** blocks appear here for each role — all requests, verification calls, and summarization calls. They are the broadest layer of the parameter system; anything set on an endpoint, a model, a rule or a map stage overrides them. See [Model Parameters](#model-parameters).

### Timezone

![Display Timezone setting](media/gitv-settings-timezone.png)

*The Display Timezone control under Settings → Proxy Configuration, captured 2026-11-24.*

The **Display Timezone** dropdown (here under Proxy Configuration, and on the Debug page) chooses the timezone your own timestamps are shown in — **Debug**, **Compare** and **Metrics** all follow it. Leave it on **Global default** to inherit the admin's instance-wide setting (set in [Admin → Server Logs](#admin)); when neither is set, timestamps render in your browser's local time. Values are IANA timezone names (`Europe/Berlin`, `America/New_York`, `UTC`…), validated when saved.

The admin's global setting also — and separately — controls the timezone written into the server's log files and the audit log's timestamps, so logs and displays can agree without forcing every user onto one clock.

Timestamps are stored in UTC and converted when they are displayed; the setting changes how a time reads, never what is stored. Pages that do not offer the setting (Storage, Memories, Verification logs, the admin **Users** and **Backup** tabs, Packs) always show your browser's local time.

### Pre-Forward Order

![Pre-Forward Order](media/gitv-settings-pipeline-order.png)

*The Pre-Forward Order card with an interleaved order: the Prompt Janitor cantrip first, then a lorebook, then another cantrip. Captured 2026-11-19.*

By default the pipeline runs all lorebook injections, then all pre-Driver
cantrips — two batches. This card replaces that window with **one exact
interleaved order you define**: Cantrip 1, Lorebook 1, Lorebook 2,
Cantrip 2, anything you like. Drag rows (or use the arrows); each step's
outputs — strips, injections, activations — land before the next step
runs, so a lorebook keyword-matches against text an earlier cantrip
stripped or wrote.

- **Off (or an empty list) keeps the default behavior exactly.** Enabling
  offers to populate the list from your current active resources, in the
  default order; reorder from there.
- **The list orders, it never activates.** A resource still needs its tag
  or Active flag to fire; listing something inactive does nothing.
- **Unlisted resources are not dropped.** Anything that activates but is
  not listed (including resources you create later) runs after the list
  in its default order.
- A lorebook's *Inject After Cantrips* setting is ignored in manual mode
  — its position in the list is the truth.
- Applies to non-map requests; maps keep their own stage ordering.

Pair it with the **Prompt Janitor** template (Cantrips → Templates): a
disabled-by-default cantrip that strips configurable regex patterns from
the prompt — platform-injected system notes, watermark lines — before
anything else sees them. Its patterns live in the cantrip's data and are
editable at runtime from the Storage page.

### Streaming and Status

These settings affect how responses are delivered. Streaming responses are buffered by the proxy (memory extraction needs the full response) and then re-delivered to your client as streaming output — these options control what runs before that delivery:

- **Run Response Checks on Streams**: Run the forbidden-words scan and pre-/post-Navigator cantrips on buffered streaming responses (on by default). The response is already buffered, so these cost only the checks themselves; turn this off to deliver the response the moment memory extraction finishes.
- **GITV Status Block**: Includes a `<think><gitv>` status block before the response showing pipeline activity
- **Preserve Thinking**: Include the LLM's reasoning/thought process in the final response. It is sent inside a `<think>` block ahead of the reply, which chat clients fold away or hide
- **Simulated Streaming Speed**: When the response is buffered (verification or response checks), simulate streaming output at this speed (tokens/min, 0 = instant)

### Conversation Summarization

![Summarization Settings](media/gitv-settings-2.png)

*The Summarization card with Block Size, captured 2026-11-22.*

Automatically compresses long conversations to reduce token usage while preserving narrative context:

- **Enable Summarization**: Master toggle
- **Summarization Endpoint**: Which LLM endpoint to use (can be a cheaper/faster model)
- **Model Override**: Override the model name for summarization calls
- **Token Threshold**: When estimated tokens exceed this, summarization triggers (default 8000)
- **Keep Recent Messages**: Number of recent messages always sent verbatim (minimum 3)
- **Block Size**: `0` (default) compacts as soon as the threshold is crossed. A number greater than `1` compacts only on multiples of that many messages, so the point where old dialogue folds into the summary moves less often and the start of your prompt stays identical between compactions — which keeps provider prompt caches warm. There is no upper limit, and a block larger than the messages available to compress never lines up, so summarization would stop triggering: keep it well below your typical conversation length (the card shows a reminder note above 20)
- **Summarization Prompt**: System prompt for the summarization LLM

When summarization triggers, older dialogue is removed from the request and replaced with a single `[CONVERSATION SUMMARY]` system block. The most recent messages are always forwarded verbatim. Summaries are cached per conversation — rerolls and forks reuse the cached summary without re-calling the LLM.

Compaction is incremental: when the history covered by the existing summary has not changed, the summarizer is sent only the newly aged messages plus that summary, instead of the whole history again. If earlier history has diverged (an edited or trimmed turn), the summary is rebuilt in full. A summarizer call that fails keeps the previous summary and leaves the stored one untouched, so the next turn retries rather than trusting a half-built summary, and the reply carries a note saying the summary did not run. The summarizer's endpoint follows its own [On Failure](#on-failure) settings. When an incremental pass fails, only the messages the existing summary already covers are folded under it; the newer messages that pass was meant to summarize stay in the prompt word for word instead of being hidden under a summary that never saw them.

With summarization on and no endpoint picked — or the one picked turned off or deleted — there is nothing to send a summary to. Once a summary is due, the reply says so, and the conversation goes on uncompressed: `[OOC: GitV: The summary did not run: no endpoint is picked for it. The conversation went on without a new summary.]` Nothing is said while no summary is due.

<a id="conversation-matching"></a>

### Conversation Matching (Request Strip Rules)

Some platforms append per-request notes to the text of your messages. JanitorAI's
banned-words **SYSTEM NOTE** is the documented example: it is glued onto your newest
message only, so on your next request that same message comes back without it — and
GitInTheVan, which recognizes your conversation by hashing the recent messages, sees
two different messages. Every turn then resolves as a brand-new chat, and per-chat
state (chat_data, memories, summaries) fragments: nothing carries over. Turns longer
than ~2,000 characters hid the note inside the hash's truncation, which is why the
breakage looked intermittent.

**Request strip rules** (Settings → *Conversation Matching*) fix this generally, for
any platform that does the same thing. Each rule is a regex plus a scope:

| Scope | What it does | Use it for |
|---|---|---|
| **Hash only** | Removes matches from the conversation identity hash only — the model still sees the text | Platform notes the model is meant to act on (JanitorAI's banned-words list) |
| **Hash + outgoing request** | Also removes matches from the request the model receives | Platform-injected junk you never want seen or hashed |

A **hash + outgoing request** rule implies the hash part — junk text should never be
hashed either, and keeping both sides symmetric is what makes the rules work. Rules
are capped at 20, 256 characters each, and must compile (they are regexes, so write
them accordingly).

The card ships an **Add JanitorAI Example** button that fills in a rule for the note
as observed on 2026-11-25 — appended after one newline, no wrapper, word list to the
end of the line:

```regex
\n?SYSTEM NOTE: Do not include the following words/phrases in your output under any circumstances:.*
```

Keep that one on **Hash only** — the note exists so the model avoids the banned words;
stripping it from the outgoing request would defeat the feature.

**A system message after yours needs no rule.** Some platforms put a system message
after your newest message: Saucepan's post-history prompt does, and so does an
author's note at depth 0. GitInTheVan leaves trailing system messages out when it
recognizes the conversation, so the chat keeps its id from turn to turn. (Before
0.55.2, every turn started a new chat.)

![Conversation Matching settings](media/gitv-settings-conversation-matching.png)

*The Conversation Matching card with the JanitorAI example rule added, captured 2026-11-25.*

With no rules configured, conversation matching behaves exactly as before. When you
first add a rule, each affected chat picks up one new conversation id on its next
request (previously stored hashes still contain the note); from that point the chat
chains correctly. The stage appears in the Debug timeline as *Request Strip*.

### Prompt Caching

![Prompt Caching settings](media/gitv-settings-prompt-caching.png)

*The Prompt Caching card with both modes enabled, captured 2026-11-23.*

Two opt-in settings (both off by default) that keep the static prefix of your prompts identical
across turns, so upstream providers can reuse cached KV state — lower latency and lower
input-token cost on long conversations:

- **Cache-Friendly Injection Mode**: moves everything that changes turn-to-turn to the end of
  your newest message instead of the top of the prompt. Persistent `[MEMORY]` blocks are sorted
  by key and appended to the newest user message; non-constant lorebook entries set to
  `before_last_message` or `in_chat_system` are redirected to the newest user message (constant
  entries and `system_start` entries stay pinned at the top); and cantrip card edits that merely
  *append* to the seeded fields ride the tail instead of rewriting the card (full replacements
  still apply normally). Combined with the `user_tail` lorebook position and summarization
  **Block Size**, this keeps everything before the current turn byte-identical between requests.
- **Auto-Place Anthropic / OpenRouter Cache Breakpoints**: when forwarding to Anthropic,
  OpenRouter, or Claude models, automatically stamps up to two
  `cache_control: { type: 'ephemeral' }` breakpoints (the last system message and the
  second-to-last non-system message). The breakpoints are added to the wire request only —
  they never change what is stored, hashed, or shown in Debug, and non-Claude endpoints are
  never touched. A `cache_control` entry appears in the Debug timeline whenever breakpoints
  are stamped.

The Debug page helps you verify all of this is working: selecting a run shows a
**Prompt Cache Analysis** banner comparing that request's final prompt with the previous turn of
the same chat — how many tokens of prefix were shared, a stability percentage, which message
first diverged, and which pipeline stage caused it. A green banner with "all previous turns
cache-eligible" is the goal; an early-diverging prefix with a named culprit stage tells you
exactly what is busting your cache.

![Prompt Cache Analysis banner](media/gitv-debug-cache-banner.png)

*The Debug run view with its Prompt Cache Analysis banner, captured 2026-11-23.*

### Driver-Callable Tools

Controls whether the writing LLM (Driver) can invoke cantrips as tools during generation:

- **Driver-Callable Turns**: Maximum number of tool-call rounds per request (0 = disabled). Default 1. Auto-disables when no active resources have the Driver-Callable position checked.

When enabled, a `[TOOL ACCESS]` block listing available tools is injected into the system prompt. The LLM calls tools with `<call:tool_name arg="value">` tags. Each call decrements the turn counter. When turns reach 0, the notification stops — preventing infinite loops.

### Prefill Normalization

When enabled and a trailing assistant message is detected (the "prefill" pattern), GitInTheVan converts it to a system instruction for OpenAI-compatible providers that don't support native prefill. Anthropic and Google endpoints pass through as-is since they support prefill natively.

Provider is auto-detected from the endpoint URL and model name.

### Context Budgeting

![Context Budgeting](media/gitv-settings-3.png)

Allocates a percentage of the model's context window for injected content (cantrips, lorebooks, memory). Cantrips can access their allocation via `context.budget` to dynamically scale their output.

- **Injection Budget (%)**: Percentage of the context window reserved for injections (default 10). Set to 0 to disable budgeting entirely.
- **Context Window Override**: Sets the context window for every request, ahead of each endpoint's own. `0` = use the endpoint's **Context Window**, then the model's own entry, then its name. See [Context Window](#context-window)

When enabled, each active cantrip and lorebook receives a proportional share of the budget based on their **Budget Weight** field (found on each cantrip/lorebook edit form). Cantrips can read `context.budget.detail_level` to choose between full, summary, or bullet-point output. The budget is computed **before** anything is injected, and each lorebook's matched entries stop at its share (later entries stop matching once the share is spent). Only skills and samples attached to the endpoint in use count toward the share split.

**Fixed reservations** sit alongside the weights: any resource with **Reserved Tokens** > 0 (cantrips, lorebooks, skills) receives its exact token share first, and the weighted resources split whatever remains. If total reservations exceed the injection budget, reservations scale down proportionally so shares never exceed the cap — over-reserving is safe. Skill content is always injected in full; a skill's weight or reservation only shapes how the rest of the budget is divided.

### Security Settings

Server-level security — CORS origins, rate limits, request size cap, JWT
lifetime, password strength — is set at install time via `.env`
environment variables, and the runtime knobs (rate limits, log level,
caps) live on the Admin page. The complete table of every variable and
its default is in [Admin → Every admin control and its
default](#every-admin-control-and-its-default); admin actions are
recorded in the audit log viewable there.

---

<a id="model-parameters"></a>

## 19. Model Parameters

Naming a model says *which* model to call. Parameters say *how* to call it —
`reasoning_effort`, `max_tokens`, `temperature`, or anything else your provider
accepts.

A parameter can be attached anywhere a model can be named, and the layers merge
per key, with the layer closest to the message winning:

| Layer | Where you set it |
|-------|------------------|
| 1 (broadest) | Whatever your client sent |
| 2 | **Settings** → per role (default / verification / summarization) |
| 3 | An endpoint, on the **Endpoints** page |
| 4 | A specific model in that endpoint's model list |
| 5 (closest) | The verification rule, map stage, or scenario rule making the call |

So if your endpoint sets `reasoning_effort: max` and a cheap verification rule
sets `reasoning_effort: low`, the writing call gets `max` and that rule's check
gets `low`. A client that asked for `high` is overridden in both.

**Anything you do not configure is passed through from your client untouched.**
Configuring a name is what makes GitInTheVan override it.

### Gemini `thinking_level`

On Gemini and Vertex endpoints served through LiteLLM, a parameter named
`thinking_level` — `minimal`, `low`, `medium`, `high` or `xhigh`, plus `disable`
or `none` for the lowest level with no thoughts returned — is how you set
Gemini 3 and 4 thinking. GitInTheVan translates it to `reasoning_effort`, which
LiteLLM maps to the model's thinking level; `thinking_level` itself is never
forwarded to Google, which rejects unknown fields. The value is checked when you
save it: anything outside that list is rejected with a 422, so a misspelt level
is caught by GitInTheVan rather than by the provider. A value saved before this
check existed is left as it is and still forwarded.

> **Note: this behaves differently from every other parameter.** An explicit
> `reasoning_effort` outranks `thinking_level` wherever each comes from. So a
> client that sends `reasoning_effort` overrides a `thinking_level` you configured
> on your endpoint — the opposite of the layering above, where your settings
> beat the client's. To pin the thinking level regardless of what the client
> sends, configure `reasoning_effort` instead of `thinking_level`; it follows the
> normal layering and also blocks any `thinking_level` from applying.

### Parameter Fields

| Field | Meaning |
|-------|---------|
| **Name** | The key sent upstream, e.g. `reasoning_effort` |
| **Type** | `string`, `string list`, `integer`, `float`, `number`, `boolean`, or `object`. The value is converted before sending, so an integer arrives as `128000`, not `"128000"` |
| **Value** | What to send |
| **Required** | Stops you saving the parameter with an empty value, and marks it in the UI. It does not change what is sent — every parameter you define is sent |
| **Options** | Optional comma-separated list of allowed values. Setting it turns Value into a dropdown and rejects anything outside the list |
| **Description** | Optional note to yourself |

`messages`, `model` and `stream` cannot be used as parameter names. `model` has
its own field at every scope, and `stream` is controlled by the pipeline —
verification and driver-callable runs force it off, so overriding it would break
the request.

A parameter whose value cannot be converted to its type, or whose value is not in
its own options list, is dropped with a log line rather than sent upstream. A bad
parameter never fails the request.

The **`object`** type carries a JSON object (validated when you save it) and is
sent as a nested value rather than a string — on provider endpoints it rides
LiteLLM's `extra_body`. Its main use is `chat_template_kwargs` on vLLM-style
backends, e.g. `{"thinking": true}` for DeepSeek V4 or
`{"enable_thinking": false}` for GLM 5.x, and nested provider options such as
Anthropic's `thinking` configuration.

### Where to set them

| Scope | Where |
|-------|-------|
| Every request | Settings → Proxy Configuration → *Default Parameters (all requests)* |
| Every verification check | Settings → *Default Parameters (verification calls)* |
| Every summarization call | Settings → Conversation Summarization → *Default Parameters (summarization calls)* |
| One endpoint | Endpoints → Edit → *Endpoint Parameters* |
| One model on an endpoint | Endpoints → Edit → *Models* → the model's own parameters |
| One verification rule | Verification → Rules → Edit → *Parameters for this rule* |
| One map stage | Maps → Edit → the stage's parameters (generation and verification are separate) |
| One scenario rule | Memory → Scenario Summarization Rules |

### Model lists

![Per-model parameters on an endpoint](media/gitv-endpoints-models.png)

*Two curated models on a throwaway instance, each with its own context window; the second also carries a parameter. Captured 2026-12-08.*

Each endpoint can carry a list of the models it offers. On the Endpoints page,
add them by hand or press **Fetch from provider** to seed the list from the
endpoint's own model listing, then give each model its own parameters, and its
own [context window](#context-window) where it needs one.

The list populates the model dropdowns on Maps, Verification, Memory and
Settings. It is entirely optional: every model field keeps an escape hatch for
typing a name that is not listed, and a model you use without listing simply
contributes no parameters of its own.

### Seeing what was applied

Turn on Debug Mode and the pipeline timeline gains an **LLM Parameters** stage
showing the resolved set and which layer supplied each value. That is the fastest
way to answer "why did this call get `temperature: 0.1`?".

---

<a id="assistant"></a>

## 20. Assistant

*The pane's conversation view was captured 2026-12-10 against 0.55.0; the drafts list
below was captured 2026-11-18.*

The Assistant Pane is a persistent panel on the right edge of the management UI where one of
your own configured endpoints acts as an assistant for GitInTheVan itself. It can read and
change your cantrips, lorebooks, maps, verification rules, memory rules, tags, skills, and
settings; navigate you to the right page; and explain why a resource did or did not fire. It
runs as native tool calls against the same API this UI uses — nothing about it is a separate
integration.

A `<CANTRIP:description>` command queues its draft here, under **Cantrip drafts**, with
**Start** (seeds an assistant conversation for drafting and validating it) and **Dismiss**:

![Assistant pane: cantrip drafts list](media/gitv-assistant-drafts.png)

Collapsed, it is a slim rail on the right edge with a small badge when it needs your attention.
Click the rail (or the floating button on narrow screens) to open it, pick or start a
conversation, and type. Enter sends; Shift+Enter inserts a newline.

### Choosing an endpoint

Pick the assistant's endpoint and model on the **Settings** page, in the **Assistant** card —
this is separate from the Driver, verification and summarization endpoints, and has its own
parameter layer. Endpoints tagged `tool_use` (set on the Endpoints page) are marked as such in
the picker. Native tool calling depends on the model actually supporting it; if the chosen
endpoint is not tagged `tool_use`, the pane shows a one-line warning on a new conversation. This
is advisory, not a block — a model can support tools without the tag having been set, and the
warning just flags where to look first if tool calls come back garbled.

The Assistant's calls follow that endpoint's [On Failure](#on-failure) settings. When every
attempt fails, the pane's error names each one; when an answer comes from a later attempt, the
pane says which endpoint or model answered. The summary that folds an older conversation is
reported the same way — said when a later attempt answered it, and named when it could not run.

Those two are notices, not errors: they sit in the conversation where they happened, and the
reply that follows one is the reply it announces. An error that ended the turn keeps its place
in the red line above the conversation.

![Assistant pane with a fallback notice](media/gitv-assistant-fallback.png)

*A fallback notice in the conversation: the first endpoint failed, the backup answered, the
tool call ran, and the reply names the cantrip it found. Invented data on a throwaway
instance, captured 2026-12-10 against 0.55.0.*

### Permission modes

Tools are grouped by the UI page they act on (Cantrips, Lorebooks, Verification, Settings, and
so on), and every group and tool has one of four modes on the **Assistant Security** page:

| Mode | Meaning |
|---|---|
| **Deny** | The tool does not exist to the assistant. It is left out of what the model is offered, and the system prompt lists it as forbidden along with the page where you can turn it back on, so the model does not waste a turn trying. |
| **Always Ask** | Every call to this tool shows a confirmation card, even under yolo. |
| **Normal** | The tool's built-in default: a read runs immediately; a write, a delete, or anything that spends tokens on an upstream call asks first. |
| **Always Allow** | Runs immediately, no confirmation. |

A tool left on **Inherit** (the default) takes its group's mode. Setting a tool explicitly always
wins over its group — including un-denying a single tool inside an otherwise Denied group, or
locking down one tool inside an otherwise Normal group. **Deny is absolute** at whatever level it
applies: nothing — not Allow for session, not yolo — overrides a tool whose effective mode is
Deny. Each group has a **Reset children to Inherit** button to clear per-tool overrides in bulk.

When a tool asks, the confirmation card shows the tool name, its risk tier, the arguments it
would run with, and — for anything that would change an existing value — a line diff against
what is there now. Three choices: **Approve once**, **Allow for session** (skips future asks for
that exact tool for the rest of this conversation only), or **Reject**, optionally with a note
the model sees so it can correct course.

### Yolo

Each conversation has its own **Yolo** toggle, labelled in red because it changes what gets
asked. It collapses Normal's asks, but only for tools whose group is in the **content** category
(cantrips, lorebooks, skills, tags, verification, memories, maps, debug, self-checks, docs,
navigation) — configuration tools (endpoints, settings, packs, diagnostics) and admin tools
always ask under Normal regardless of yolo. An explicit Always Ask still asks under yolo too.
There is no yolo "kill switch" — see Runaway protection below for what actually bounds it.

### The hard boundary

Regardless of permissions or yolo, the assistant cannot reach anything under admin accounts,
user management, authentication, or API keys, and it cannot change its own configuration or
permissions. This is not a setting you can turn off — the routes it is allowed to call are an
explicit allow-list; anything not on that list does not exist to it, the same way a page you
never link to does not exist to a visitor. Content packs (linking repos, installing files) are
off by default too, gated behind an admin flag, since the assistant has no web search of its own
and a repository name it suggests could simply be invented.

### Soft limits

No conversation limit is ever a hard wall:

- **Compaction happens automatically.** As a conversation grows, the pane summarizes older tool
  results and, if needed, rolls the older half of the transcript into a rolling summary through
  the assistant's own endpoint. A thin **"Context compacted"** divider marks where this happened;
  the full transcript is still there underneath, just condensed for what gets sent to the model.
- **Rotation, not refusal, for the conversation count.** Past the configured limit, the oldest
  conversation you have not saved is quietly removed to make room for a new one, and the pane
  tells you which one and its title. Click **Save** (the star) on anything worth keeping to
  exempt it from rotation. **Download** (JSON or Markdown) and **Delete** are available from the
  picker at any time, and **New from summary** starts a fresh conversation seeded with a summary
  of the current one.

### Runaway protection

Rather than a yolo kill switch, an admin-configured cap on tool calls per turn ends a turn
outright when it is hit — the pane shows a **Continue** button, which starts a fresh turn with a
fresh counter. This means a person in the chair can keep going as long as they keep clicking
Continue, but nothing can loop unattended past the cap.

### Admin controls

Admins configure the assistant's availability and limits in **Admin → Global Caps**: whether the
pane is enabled at all; whether it may read server logs and schema state (off by default, and
read-only even when on); whether it may link repos and install content packs (also off by
default); the per-turn tool-call cap; the per-user conversation limit; and the maximum size of a
single tool result before it is truncated.

<a id="assistant-security"></a>

### Security

The **Assistant Security** page is where every tool's permission mode lives — one card per group,
each with its own mode selector, a link to the page it acts on, and a table of its tools with
their own mode and a computed **Effective** column showing what actually applies once group and
tool settings are combined. Changes here take effect on the assistant's next tool call; nothing
needs a restart.

---

<a id="snapshots"></a>

## 21. Snapshots and Restore

*Screenshots pending (2026-09-02) — this section shipped with the feature, before a capture pass.*

Every time you change or delete a cantrip, lorebook, skill, sample, verification rule, memory
rule, scenario rule or map, GitInTheVan stores the version you had immediately before. You do
not have to remember to do anything: the history is there when you need it. For a map, the
version includes every stage and its attachments.

Open it with the **History** button on the object's card or row. The panel lists every stored
version newest first, and selecting one shows exactly what changed between it and what you have
now.

### What is captured

| Source | When |
|---|---|
| **Automatic** | Immediately before every update and every delete, including changes made for you by the [Assistant](#assistant). |
| **Saved** | When you press **Save a version** and give it a name. |

A version is stored only when something actually changed — pressing Update three times without
editing anything stores one version, not three. Automatic versions are trimmed to the limit an
admin sets (**Max snapshots per object**, default 20, on the Admin page). Versions you saved by
name are never trimmed.

Maps are covered too — a map version includes every stage and attachment, and a
restore that finds a referenced endpoint, cantrip or lorebook gone drops the reference and
says so in its notes. Forbidden words and tag groups are still not covered.

### Restoring

Two ways, and the difference matters.

**Restore as a copy** creates a new object from the stored version and leaves what you have
alone. This is the safe one, and it is the only option for an object you deleted — the history
survives the delete, so a cantrip removed by mistake can be brought back. The copy's tag is
always cleared, because a tag activates exactly one resource and two objects cannot share one;
the copy arrives inactive as far as tags are concerned, and you can give it the tag yourself
once you are happy with it.

**Restore over this object** replaces the current content with the stored version. Before it
does, it stores what it is about to replace — so if you restore the wrong version, the version
you were on is now the newest entry in the list and you can go straight back.

If the stored version's tag has since been given to a different object, the restore keeps the
tag you have now and tells you it did. Everything else is restored.

### What a restore checks

A restore is a content write like any other, so it goes through the same checks as typing the
content in yourself: the size limits an admin has set, and the safety scanner for cantrip code
and lorebook entries. A version stored months ago is not trusted just because this install
wrote it — if the limits have tightened since, the restore is refused and tells you why.

If the scanner finds critical patterns in the stored version, the restore is refused until you
confirm you want to proceed. The dialog lists exactly what was found; the same gate applies to
saving cantrips, lorebook entries and importing maps.

### From the Assistant

The assistant can list versions, save one, and restore one, under the **Snapshots** group on the
[Assistant Security](#assistant) page. Restoring over an object is treated as a destructive
action, so under Normal it asks first and shows you the difference.

---

<a id="admin"></a>

## 22. Admin

*Admin only. The Admin link in the sidebar is only visible to admin accounts.*

![Admin](media/gitv-admin-global-caps.png)

The Admin page provides system-wide management with seven tabs: **Global Caps**, **Users**, **Update**, **Audit Logs**, **Server Logs**, **Network**, and **Backup**. Debug is available as a tab on the Dashboard. A red badge appears on the Admin sidebar button when an update is available.

### Global Caps Tab

Prevents users from causing internal denial-of-service by setting absurdly high turn or retry counts. The effective limit is the lower of the user's setting and the global cap — user preferences are not overwritten.

![Admin Global Caps](media/gitv-admin-passenger-caps.png)

*The Global Limits card with the Passenger caps, captured 2026-11-18.*

- **Max Driver-Callable Turns**: Global cap for driver-callable tool turns per request (default 2)
- **Max Verification Retries**: Global cap for verification resubmission retries (default 3)
- **Rate Limit: Proxy**: Max proxy requests per minute (default 60)
- **Rate Limit: Management API**: Max management API requests per minute (default 120)
- **Passenger Calling Enabled**: Server-wide kill switch for scripted LLM calls from cantrips (default on). With it off, `context.passenger.call()` returns null for every user — see [Passenger](#passenger)
- **Max Passenger Calls Per Request**: Ceiling shared by every cantrip and map stage in one request (default 3). A user's own budget in Settings can lower it, never raise it
- **Passenger Call Timeout**: Per-call upstream timeout in seconds (default 60)

### Cantrip Sandbox Pool

The same card also holds the **Cantrip Sandbox Pool** controls. Every cantrip runs in its own
fresh Deno process that exits the moment it finishes — the pool just keeps a few processes
pre-warmed (already booted, waiting for a job) so a request doesn't pay the ~50 ms process
start-up cost per cantrip. A warmed worker is never reused: each cantrip still gets
single-use OS-process isolation exactly as before.

![Cantrip Sandbox Pool](media/gitv-admin-deno-pool.png)

*The Cantrip Sandbox Pool block with its live status line, captured 2026-11-23.*

- **Min Warm Processes** (default 1, 0–16): how many workers to keep warm at all times
- **Max Warm Processes** (default 4, 0–32): ceiling for burst warm-up — when a request is about
  to run N cantrips, the pool pre-warms up to this many ahead of it; surplus workers idle out
  after the burst timeout
- **Burst Idle Timeout** (default 60 s, 10–600): how long a burst-warmed worker stays warm
  before being trimmed back down to the minimum
- The status line under the fields shows live counters: how many workers are warm right now,
  how many cantrips have run on a warm worker, and how many had to start cold
- Setting both min and max to **0** disables pre-warming entirely (every cantrip spawns cold,
  as before 0.47.0)
- Changes take effect immediately on save — no restart

### Runtime Log Level

The Global Caps tab also includes a Runtime Log Level override. Temporarily change the server log level without restarting — changes take effect immediately.

- Select a level from the dropdown (DEBUG through CRITICAL)
- Click **Apply** to change the level at runtime
- Leave blank to use the startup default (from `GITV_LOG_LEVEL`)
- Click **Reset to Default** to clear the override

### Users Tab

![Users](media/gitv-admin-users.png)

Full user management. Each user row shows:
- **Username**
- **Role**: Admin or User
- **Status**: Active or Disabled
- **Created**: Account creation timestamp

**Actions (non-admin users only):**

- **Edit**: Rename the user
- **Password**: Reset the user's password
- **New Key**: Regenerate the user's API key (the old key stops working immediately; the new key is shown once)
- **Disable/Enable**: Block or unblock the user. Disabled users cannot log in and their proxy requests are rejected
- **Delete**: Permanently delete the user and **all** their data (endpoints, cantrips, lorebooks, memories, summaries, forbidden words, verification rules/logs, settings, chat data)

Admin users cannot be disabled or deleted.

Click **"+ Add User"** and enter a username and password. After creation, the user's API key is shown once — save it immediately.

### Audit Logs Tab

![Audit Logs](media/gitv-admin-audit-logs.png)

Read-only view of admin actions. Each entry shows the action type, target, details, and timestamp. Logs are auto-pruned to 1000 entries. Use **Refresh** or toggle **Auto** for automatic refresh every 15 seconds.

### Server Logs Tab

![Server Logs](media/gitv-admin-server-logs.png)

Read-only view of recent server log output (last 200 lines). Logs are read from the file configured by `GITV_LOG_FILE` (auto-creates `data/logs/gitinthevan.log` if unset). Use **Refresh** or toggle **Auto** for automatic refresh every 15 seconds.

![Log Timezone setting](media/gitv-admin-log-timezone.png)

*The Log Timezone control on the Server Logs tab, captured 2026-11-24.*

The **Log Timezone** field on this tab sets the instance-wide IANA timezone for the server's log files and the audit log's timestamps — applied live on save, no restart. Leave it blank for the server's own local time; each user can separately override the timezone their own Debug, Compare and Metrics displays use (see [Timezone](#timezone)).

### Update Tab

The Update tab checks for new releases from the official GitHub repository. It automatically checks on page load and every 5 minutes.

When an update is available:

- A red notification banner shows the current and latest version numbers
- Release notes are available in a collapsible section
- A **Download Update (.zip)** link and **View on GitHub** link are provided
- Step-by-step update instructions are displayed for local installs (stop server, backup database, extract zip, run platform-specific update script)
- Docker/container update instructions are also provided

#### Approving an update

Pressing **Update Now** opens a confirmation dialog. **Approve all updates in this batch** is
checked by default — the whole chain then runs unattended, restarting the server after each
version, and only stops if a step actually fails (failed, stalled, version mismatch, or expired).
Uncheck it to pause after each installed version: an **Approval Needed** card then offers
*Approve Next Step*, *Approve All & Continue* (its own "approve all remaining updates" checkbox
is also checked by default), and *Discard plan*.

![Update confirmation](media/gitv-update-confirm.png)

*The update confirmation dialog with batch approval pre-selected, captured 2026-11-23.*

**GitV can only gate its own prompts.** The operating system may still show its own dialogs
while the update scripts run — UAC, SmartScreen, or firewall prompts on Windows are the usual
ones. Those belong to the OS, not to GitInTheVan, and nothing in the app can suppress them. If
an update seems paused and no Approval Needed card is showing, look for an OS dialog behind the
browser window.

When you're up to date, a green confirmation banner is shown with the current version.

The platform-specific update scripts (`scripts/update-windows.bat`, `scripts/update-macos.sh`, `scripts/update-linux.sh`) handle:

1. Stopping the running server
2. Backing up the database to a timestamped file
3. Reinstalling Python dependencies
4. Rebuilding the frontend
5. Starting the server

### Network Tab

![Admin Network](media/gitv-admin-network.png)

Regenerates the HTTPS certificate used for LAN access.

GitInTheVan issues its own certificate covering the hostnames and addresses it
knew about when it was created. If the machine's LAN address changes — a new
DHCP lease, a second network interface, a move between networks — the
certificate no longer matches and clients refuse to connect. An admin banner
warns when that drift is detected.

- **Include IP addresses in certificate**: comma-separated extras to add as
  subject alternative names, for devices that reach the server by address rather
  than name.
- Regenerating replaces the certificate immediately. **Every device that trusted
  the old one has to trust the new one**, so plan it for when you can revisit
  each client.

### Backup Tab

![Admin Backup](media/gitv-admin-backup.png)

Scheduled database backups, and restore.

- **Enable scheduled backups**, with **Days** (comma-separated, e.g.
  `mon,wed,fri`; blank means every day), **Time** (24h, UTC) and **Retention
  Count** — how many to keep before the oldest is pruned.
- The **Backups** list shows what exists, with a restore action on each.

**Restore replaces the entire database.** It is the whole-system counterpart to
per-object restore, and everything created since that backup is lost. The
confirmation step is there because there is no undo.

### Every admin control and its default

The complete reference for admin-configurable limits, switches and caps —
what each does, and the default a fresh install starts with. Everything here
is changed on the Admin page and takes effect without a restart unless noted.

**Budgets with two halves.** Turn and retry budgets follow one rule: the admin
value is the ceiling for the instance, a user may set their own lower value,
and the *effective limit is always the lower of the two*. A user cannot raise
a budget above the admin cap, and users who never touch their half simply get
the cap (see the rule-22 design note in the project docs).

| Control | Default | What it limits |
|---|---|---|
| Max Driver-Callable Turns | **2** | Tool-call rounds per request (min with the user's own setting) |
| Max Verification Retries | **3** | Verification resubmissions per request (min with the user's setting) |
| Max Map Stages | **3** | LLM stages a map may chain |
| Rate Limit: Proxy | **60** /min | Proxy requests per client per minute |
| Rate Limit: Management API | **120** /min | Management-UI/API requests per client per minute |
| Max Memory Store | **50 MB** / user | Total `chat_data`/`user_data`/`cantrip_data` a user may hold |
| Max Cantrip Code | **50 KB** | A cantrip's script size (checked on write and pack install) |
| Max Verification Rule | **25 KB** | A verification rule's prompt/instructions size |
| Max Lorebook | **500 KB** | A lorebook and its entries |
| Max Saved Debug Runs | **10** / user | Runs pinned as comparison baselines (pruning exempts them) |
| Max Size Per Debug Run | **512 KB** | Stored size of one Debug run. Over it, cantrip source goes first (its hash stays), then the largest message snapshots, and the run is marked truncated |
| Max Snapshots Per Object | **20** | Edit/delete history per resource (manual pins are never pruned) |
| Metrics Retention | **30 days** | Token-metrics rows, pruned at startup and every 6 hours |
| URL Blocklist | *(empty)* | Domains user content may not reference and endpoints may not target |
| Enable the Assistant Pane | **ON** | Server-wide switch for the pane |
| Allow assistant admin reads | **OFF** | Server logs / schema state reading (admins only, still asks) |
| Allow assistant repo + pack installs | **OFF** | Repo linking and content-pack installation from the pane |
| Allow in-chat cantrip auto-install | **OFF** | Admin half of the `<CANTRIP:...>` double gate (user half also defaults off) |
| Max Assistant Tool Calls / Turn | **16** | Ends the turn with a **Continue** prompt rather than looping |
| Max Assistant Conversations | **20** / user | Unsaved pane conversations |
| Max Assistant Tool Result | **32 KB** | One tool result fed back to the model |
| Runtime Log Level | *(blank)* | Blank = startup default (`GITV_LOG_LEVEL`); override applies immediately |
| Site Banner | *(blank)* | Blank hides it; level Info / Warning / Danger |
| Scheduled Backups | **OFF** | Days blank = every day, time **03:00** UTC, keep **7** |

Not caps but admin-owned: the **Update** tab (release checks apply the
update-chain), **Users** tab (disable/enable accounts, reset passwords,
promote admins), and **Audit Logs** (every mutation, who and when).

**Install-time only (`.env` / `GITV_*` environment variables).** These seed
the instance and are not editable from the web UI — change them in `.env` and
restart. The ones that matter day-to-day:

| Variable | Default | Purpose |
|---|---|---|
| `GITV_SECRET_KEY` | *(must change)* | JWT signing key |
| `GITV_DATABASE_URL` | SQLite at `data/gitinthevan.db` | SQLite / PostgreSQL / MariaDB connection |
| `GITV_PORT` / `GITV_HOST` | 8000 / 0.0.0.0 | Bind address |
| `GITV_REQUEST_TIMEOUT` | 300 s | Upstream call timeout |
| `GITV_CORS_ORIGINS` | `*` | Allowed browser origins |
| `GITV_RATE_LIMIT_ENABLED` | true | Master switch (the per-minute values above live in the Admin panel) |
| `GITV_MAX_REQUEST_BODY_SIZE` | 10 MB | Largest accepted request |
| `GITV_JWT_EXPIRATION_HOURS` | 24 | Session token lifetime |
| `GITV_MIN_PASSWORD_LENGTH` | 8 | Password strength floor |
| `GITV_LOG_LEVEL` | INFO | Startup log level (runtime override in Admin) |
| `GITV_LOG_FILE` / `GITV_LOG_MAX_SIZE_MB` / `GITV_LOG_RETENTION_DAYS` | off / 1 / 30 | File logging with rotation |
| `GITV_SSL_CERTFILE` / `GITV_SSL_KEYFILE` / `GITV_GENERATE_CERTS` | blank / blank / true | HTTPS; self-signed generation |
| `GITV_BEHIND_PROXY` | false | Trust `X-Forwarded-*` headers |
| `GITV_DENO_PATH` | *(autodetect)* | Cantrip sandbox binary |
| `GITV_AUTO_UPDATE_CHAIN_ENABLED` | true | Resume chained updates on startup |

The two rate-limit values have both an env seed and an Admin setting: the
Admin value wins once changed, so the running instance always has one source
of truth.
