# Changelog

All notable changes to GitInTheVan are documented in this file.

## [0.55.3] - 2026-12-15

Fixes reasoning showing up as part of the reply, and makes Debug downloads a tenth of the size.

### Fixed

- **A model's reasoning no longer shows up as part of the reply.** GitInTheVan holds a streamed reply until it is complete, so it can extract memories and run its checks, then replays it to your client. When the endpoint returned the reasoning apart from the reply (OpenWebUI and llama.cpp do, for models such as Gemma 4), the replay sent that reasoning as plain text in front of the reply, with nothing to tell the client it was reasoning. It now goes inside a `<think>` block, which chat clients fold away. With **Preserve Thinking** off, it is still left out entirely.
- **A Debug run's JSON download no longer repeats the prompt for every stage.** Each stage records the messages before and after it, and the download wrote all of them in full: on a 12,000-token request with a 53 KB prompt that was 1.9 MB, for a run stored in 190 KB. A snapshot that is the same as an earlier one is now one line naming the stage where it last changed, with the snapshot's hash, and a `*_unchanged_since` field holding that stage's number. The same download is now 198 KB. The run as stored and as shown in Debug is unchanged. The export version is now 2.

## [0.55.2] - 2026-12-14

Fixes two things found on **Saucepan**: a system message after the player's started a new chat every turn, and Debug runs too big to show their own stages.

### Fixed

- **A system message after the player's no longer starts a new chat every turn.** Saucepan's post-history slot puts a system message after the player's newest message. GitInTheVan recognizes a chat by hashing the messages before the player's, and it took that system message as the player's. So the hash never matched from one turn to the next, every request got a new chat id, turn 2 included, and chat_data, memories and summaries started empty each time. Trailing system messages are now left out on both sides of the match. A chat without one hashes exactly as before.
- **A cantrip's `context.chat.last_message` is the player's message again** when a system message follows it. It was that instruction: on Saucepan, KoK's cantrips were reading the 15 KB post-history prompt as what the player said. `context.chat.last_messages` still lists every message, with its role.
- **Debug runs keep their stages.** A run stored every fired cantrip's whole source code on every request, twice for a cantrip that runs both before and after the reply, plus two full copies of the messages for every stage. A KoK request on Saucepan came to about 10 MB. The size limit then dropped the snapshots and metadata of nearly every stage, and the run still stored 2.9 MB, because it never trimmed the code. Now a run stores each cantrip version's code once, and a message snapshot only where a stage changed the messages. When it's still over the limit, the code goes first (its hash stays), then the largest snapshots. The stored run stays within the limit, or says it couldn't. On the same request a 2,000 KB limit keeps 27 of its 30 stage snapshots, where before it kept none at any limit below 3 MB. Older runs read as before.
- **Compare no longer shows a code diff against missing code.** When a run kept a cantrip's hash but not its source, it says so instead of showing the whole cantrip as added or removed.

## [0.55.1] - 2026-12-12

Fixes **OpenAI-compatible endpoints**, whose chat requests ignored the API Base Path and whose Fetch from provider returned nothing. It also fixes the findings of an adversarial review of 0.45.2–0.55.0: a call sent with a model nobody chose, steps that failed without a word, a strip rule that rewrote messages it did not match, and two tests that guarded nothing. Imports now say when something you import expects an endpoint you don't have.

### Added

- **Importing something that expects an endpoint you don't have now says so.** A map stage's Endpoint Tag, or the Role Tag a cantrip's script passes to `context.passenger.call`, comes in without the endpoint it was built for. A tag none of your enabled endpoints carries doesn't fail: those calls quietly go to your default endpoint instead. Importing a cantrip or a map, installing one from a content pack, and creating a cantrip from pasted code now list each such tag, with the model the script asks for if it names one. They tell you to create an endpoint with that Role Tag (a Custom tag works), or to change the tag after import:
  `Cantrip 'KoK Chronicle' uses Role Tag 'validation' and asks for model 'gemma4:12b', but none of your enabled endpoints has that tag. Create an endpoint with Role Tag 'validation' (a Custom tag works) that serves that model, or change the tag in the cantrip's script after import. Until then those calls go to your default endpoint.`
  - The script is read, not run. A tag written as text, or as a name set once to text (`const TAG = "validation"`), is found. A tag the script works out while it runs is not.

### Fixed

- **Chat and Passenger calls on an OpenAI-compatible endpoint ignored the API Base Path, and never added `/v1`.** With the provider set to `openai_compatible` (or `custom_openai`), the request went to `{base}/chat/completions`, whatever the API Base Path said. A server that answers under `/v1`, such as llama-swap, returned 404, even with the field left blank as its label says ("leave blank for /v1"). The model list, meanwhile, asked `{base}/v1/models`, so no base URL worked for both. **Every call now uses the same address**: the base URL, then the API Base Path, or `/v1` when it is blank. This covers chat, streaming, Passenger calls, verification, map stages, the model list and the Diagnostics connection test.
  - **If you made chat work by ending the Base URL in `/v1`, the upgrade moves that `/v1` into the empty API Base Path for you** (migration 078). It applies only to OpenAI-compatible endpoints whose API Base Path is blank, and every call goes to the same address as before. Without it they would now go to `/v1/v1/...`.
  - The API Base Path placeholder now reads `e.g. /api`, so it no longer looks like a value already filled in.
- **An OpenAI-compatible endpoint with no API key could never chat.** The OpenAI client GitV uses for these refuses to send a request without a key (`Missing credentials`), so a keyless server such as llama-swap failed every chat and Passenger call. Such an endpoint now sends a stand-in key, which a server that needs no key ignores.
- **Run Diagnostics no longer reports a broken endpoint as working.** Its connection test passed on any status but 401 and 403, with "Connection and auth verified": an OpenAI-compatible endpoint whose every chat got a 404 showed OK. Only an answer passes now. A rate limit (429) or a gateway timeout (504) still counts as reachable. A 404 fails with the URL it tried, `Nothing answered at http://host:8080/v1/chat/completions. Check the Base URL and API Base Path …`, and any other status fails with the endpoint's own reason. A keyless endpoint is now tested without an empty `Authorization` header, which made the test fail to connect at all.
- **A failed request to an OpenAI-compatible endpoint now names the URL it was sent to.** LiteLLM's error, like `NotFoundError: … Error code: 404`, never said which address it tried. The log and the failure note now start with it: `POST http://host:8080/v1/chat/completions: …`.
- **A failed Passenger call whose tag matched no endpoint now says so.** The call had gone to your default endpoint, and the note named only the failure. A script's tag, such as `validation`, was easy to read as GitV's own Verification feature. The note now adds: `No enabled endpoint has Role Tag 'validation', so it went to your default endpoint instead.`

- **Fetch from provider returned nothing for an endpoint whose provider is `openai_compatible` or `custom_openai`.** Since 0.45.2 every endpoint with a provider asked LiteLLM for its models, and LiteLLM does not know these two names (`'openai_compatible' is not a valid LlmProviders`), so the list was empty whatever URL was entered. They now ask the server itself at `{base}/v1/models`, as an endpoint with no provider does. Chat requests were not affected.
  - Any other provider still asks LiteLLM first, and when LiteLLM has nothing for it the same `/v1/models` request is tried before the list falls back to the endpoint's saved models.
- **Fetch from provider returned nothing for an endpoint with no API key.** The model request carried `Authorization: Bearer ` with nothing after it, which the HTTP client refuses, so a keyless server (llama-swap, a LAN gateway) always came back empty. Such an endpoint now gets no Authorization header, as its chat requests already did.
- **A call with no model is no longer sent as `gpt-4`.** A lexicon compile, a summary, a map stage's check, a cantrip draft, a Passenger call or a verification judge that named no model, on an endpoint with no Default Model, went out asking for `gpt-4`. On a provider without that model it failed, with a note blaming `gpt-4`; on OpenAI it answered, at gpt-4's price, and nothing said so. Since 0.55.0 a lexicon compile starts on the default endpoint, the one least likely to carry a Default Model, so this reached every compile on such a setup.
  - **Such a call now takes the model the player's request named**, which is right for the endpoint the main reply uses. When the call goes to another endpoint and that model is wrong there, the note names the model that was sent. **Set a Default Model on the endpoint** to give its calls a model of their own.
  - With no model in the request either (the Cantrip Tester's sample request, say), nothing is sent, the endpoint's linked failover is tried, and the note says why: `… failed: endpoint 'Local' failed (no model was named for it, the request named none, and the endpoint has no Default Model). Nothing was written.]`
- **A verification run or a Navigator cantrip pass that crashes now says so in the reply.** The error was logged, and the reply went out unchecked, or without the cantrips' changes, looking as if it had been through them. It now carries `[OOC: GitV: Verification could not finish (…). The reply was not checked.]`, or `The pre-navigator cantrips` / `The post-navigator cantrips could not finish (…). The reply was sent without them.`
- **A streamed request whose verification settings cannot be read says so.** Verification was skipped with nothing logged and nothing in the reply. It is now logged, and the reply carries `Verification could not run: its settings could not be read (…). The reply was not checked.` Nothing is said when the player forced verification on or off with a command tag.
- **A `forward` strip rule no longer rewrites messages it does not match.** With any forward rule set, every message in every request had its blank-line runs collapsed and its ends trimmed: a card's layout was lost, an assistant prefill lost the trailing space the model continues from, and the Debug "Request Strip" step listed every message as changed. Only a message a rule matched is tidied now.
- **A failover link's model reaches only the endpoint it links to.** A map stage or a Passenger call that picks its endpoints by tag tries each tagged endpoint in turn. When one of them linked to an endpoint that is now disabled, the next tagged endpoint was sent the model meant for the disabled one, and the failure note blamed it.
- **The Assistant's lorebook dry run uses the real context window.** It always budgeted for 8,192 tokens, ignoring the Context Window set on the endpoint or the model (0.54.0), and reported entries as cut that the live request injects. It now budgets as the main reply does, on the default endpoint and its Default Model, and its first result says which window it used.

### Tests

- `test_summarization_degraded_does_not_poison_cache` never reached the code it is named for: its stand-in summary lacked `message_count`, the summarizer raised before the branch, and the catch-all returned. It passed with that branch disabled. The stand-in is complete now, and the test checks that the summarizer was reached.
- The 0.54.0 fix that sends each failover endpoint its own Default Model on a request that names no model could be deleted with every test passing: the proxy-path tests used an API key bound to an endpoint, the one route where it makes no difference. A test on the user's own GitV key, the one setup hands out, now covers it.

## [0.55.0] - 2026-12-10

Failure-behaviour release. What happens when a call fails was decided by the endpoint's Role Tag: any failure moved the request to the next endpoint with the same tag, and a request whose every attempt had failed came back as an HTTP 503. Both are replaced. An endpoint now answers for itself, its own settings say what a failure does, and a failure the player needs to see arrives as the chat reply.

### Changed

- **Endpoints no longer stand in for one another because they share a Role Tag.** An endpoint hands a call over only to the endpoint picked as its **Failover endpoint**. One endpoint may be set up for writing and another for judging, and a shared tag is not a statement that one may answer for the other.
  - **If you relied on the old behaviour, link your endpoints.** Edit the endpoint that takes your requests and pick the endpoint under **On failure → Failover endpoint** that used to take over. Until then a failure on that endpoint ends the request, and the failure is returned to the chat.
  - **Existing installs are not migrated.** Every **Failover endpoint** starts blank. Before the upgrade, endpoints sharing a tag took over from one another; after it, none does until you link them.
  - It reaches every call GitInTheVan makes: the main reply and its tool rounds, the verification retry, the verification judge, a map stage and the check of its output, a Passenger call, both summarizers, a lexicon compile, a cantrip draft and the Assistant. A map stage or a Passenger call that picks its endpoints **by tag** still tries each endpoint carrying that tag in Priority order, because the tag is the choice made for that call.
  - **The lexicon compile uses the lexicon endpoint, else the default endpoint, and nothing else.** It used to start on the summarizer's endpoint whenever no lexicon endpoint was picked, and to move on to the summarizer's and the default endpoint when its own failed. Neither now. The compile starts where every other call does that has no pick of its own, and a failure does what that endpoint's **On failure** settings say. The setting's blank option reads **Use the default endpoint**. **If you relied on the summarizer's endpoint taking a lexicon compile, pick it as the lexicon endpoint or link the two.**
- **Every feature picks its endpoint the same way.** Each uses the endpoint picked for it. With none picked it uses the **default endpoint**, the one the main reply goes to — your first enabled endpoint by Priority when you have not chosen one. Three features run only on the endpoint picked for them and never use the default: the verification judge, the chat summarizer and the Assistant.
  - **A Passenger call with no tag, or a tag no endpoint carries, used to go to the first enabled endpoint by Priority.** It now goes to the default endpoint. Nothing changes where those are the same endpoint.
  - **A scenario rule with no endpoint of its own did not run when no default endpoint was chosen.** It now runs on the endpoint the main reply uses.
- **Every failed attempt is reported, on every call, whether or not a later attempt answered.** A Passenger call said nothing when a later attempt answered it. It now adds the note every other call adds: `… fell back to endpoint 'Tools B' for a Passenger call (tag 'tool_use')`. The same note is not repeated in one reply.
- **A failed call is tried once more with the endpoint's Default Model.** On for every endpoint, existing ones included, until **Also try the Default Model** is turned off. The retry is skipped when the request already used the Default Model, and when the endpoint has none.
  - **If an endpoint should stop rather than spend on a second model** — one used for judgement calls, say — turn **Also try the Default Model** off on it.
- **A request whose every attempt has failed returns the failure as the chat reply.** An HTTP 503 reaches a chat client as a generic failure of its own. The reply is now an assistant message that names each attempt, with the provider's reason: `[OOC: GitV: The main reply failed: model 'gpt-4o' failed on endpoint 'OpenAI' (HTTP 401: invalid api key)]`. GitInTheVan strips its own notes out of the history the client sends back, so no model reads it. For a map, the note names the stage and the map. The client keeps that message as the bot's reply; a player who types on instead of swiping sends it back, and GitInTheVan removes it from the next request, so the chat carries on with its stored data, memories and summaries.
  - A verification judge that cannot run still does not block the reply, and a Passenger call that fails still resolves to `null`. Both now say so in the reply; see **A step that could not run says so** below.
- **A reply that arrived after a failure carries a note.** `[OOC: GitV: model 'claude-sonnet-4' failed on endpoint 'OpenRouter' (HTTP 402: insufficient credits); fell back to default model 'gpt-4o-mini' for the main reply]`. The note says which model failed where and why, what answered in its place, and for which call — the main reply, the verification retry, a rule's check, a map stage, the summary, a scenario rule's summary, a lexicon compile, a Passenger call. It is added after verification, so it is never judged, and the same note is not repeated.
- **A step that could not run says so in the reply.** A judge that cannot run, a Passenger call that fails and a summary that never arrives do not stop the reply, and none of them left a trace in it. Each now adds a note naming what failed and what happens instead: `[OOC: GitV: The 'No purple prose' check failed: model 'gpt-4o' failed on endpoint 'OpenAI' (HTTP 401: invalid api key). The reply was not checked.]`, `… The conversation went on without a new summary.]`, `… The script that asked for it got nothing.]`. The same note is not repeated.
  - It covers the verification judge, a Passenger call, the chat summarizer, a scenario rule's summary, the check of a map stage's output (`The stage's output was kept unchecked.`) and a lexicon compile (`Nothing was written for 'Ironhold'.`).
  - An empty reply from a summarizer or from a lexicon compile counts as a failed attempt, and the endpoint's On failure attempts follow. Before, the call ended there.
  - A lexicon compile whose reply cannot be read as an entry says so as well: `… failed on endpoint 'Lex' (it replied, but not in a form that could be read as an entry). Nothing was written for 'Ironhold'.]` It used to be skipped without a trace.
  - The Assistant reports its failures in its own pane, as before. Its error now names every attempt that failed, and when an answer comes from a later attempt the pane says so, because the turn's header names the endpoint and model it started with. The summary that folds an older conversation is reported the same way: said when a later attempt answered it, and named when it could not run (`Could not summarise the earlier part of this conversation (model 'x' failed on endpoint 'A' (HTTP 500: down)); continuing with older tool results elided.`).
  - These two are notices, not errors that ended the turn, and each now sits in the conversation where it happened instead of in the red line above it. The reply that follows a notice is the one it announces.
  - A cantrip draft's notice says why the call failed: `cantrip draft failed (drafting model call failed (HTTP 500: …)); see the Assistant pane.`
- **A step with no endpoint set at all says so too.** Nothing was attempted there, so nothing could fail, and each of these left no trace. None of them changes what the request does; each goes on exactly as it did.
  - **Verification that is on, with no endpoint for any of its rules, used to read as verification off.** You had turned it on, and no reply was ever checked. The reply now carries `[OOC: GitV: Verification did not run: it is on, but no endpoint is set for any of its rules. No rule checked the reply.]`, and the same note says `the endpoint picked for it is missing or disabled` when the judge picked on the Verification page has since been turned off or deleted.
  - One rule with no endpoint, beside rules that do check: `[OOC: GitV: The 'Length' check did not run: no endpoint is set for it. The reply was not checked.]`
  - The check of a map stage's output with no endpoint for it: `… The check of stage 'Plan' did not run: no endpoint is set for it. The stage's output was kept unchecked.]` A check that an exception cut short says so in the same words.
  - **A summary that is due while summarization is on and no endpoint is picked** (or the one picked is turned off or deleted): `… The summary did not run: no endpoint is picked for it. The conversation went on without a new summary.]` The conversation grows as if it were being summed up, and nothing said that it never was. Nothing is said while no summary is due, or when summarization is off.
  - A Passenger call, a scenario rule's summary and a lexicon compile say the same when no endpoint is enabled at all.
  - A rule that checks by its **Regex Pre-Check** alone needs no endpoint and says nothing. So does a reply carrying `<VERIFY:off>`: a check you asked not to run is not a failure.
- **The rounds of a model using tools take the endpoint's On failure attempts.** Each round is forwarded like the first call. Before, a round that failed ended the request, whatever the endpoint was set to do.
- **The endpoint dialog's Role Tag help text, and the Maps page's Endpoint Tag help text**, described the removed behaviour. Both now say what a tag and Priority are for.

### Added

- **On failure** in the endpoint dialog (Endpoints → Edit):
  - **Also try the Default Model** — on by default.
  - **Failover endpoint** — None, or one of your other enabled endpoints. The endpoint picked follows its own On failure settings, so it can name a failover of its own. No endpoint is tried twice; a failover endpoint that has been disabled or deleted ends the chain there.
  - **Model to use on the failover endpoint** — blank sends the model the request named, else that endpoint's Default Model.
- The endpoint card shows `Fails over to: <name>`, and `No Default Model retry` where that is turned off. **Duplicate** copies all three settings.
- Four steps on the **Debug** timeline: **Endpoint Fallback** (the note that was queued), **Call Failure** (a call that could not run, and what happens instead), **Upstream Failure** (the failure that became the reply) and **Conversation Anchor** (a failed request's anchor, recorded so the chat goes on).
- The Assistant's `report_routing` reports what each endpoint does on failure, and names a link to a disabled or deleted endpoint as a finding. `update_endpoint` documents the three fields.
- The user guide has an **On Failure: Retries and Failover** section, and its Assistant section has its first screenshot of the pane's conversation view: a fallback notice where it happened, followed by the tool call and the backup endpoint's reply.

### Fixed

- **A map stage sent the wrong model, or none, when the request names none.** The stage used to forward whatever model the request's own endpoint had filled in. It now sends its own endpoint's Default Model, and no model when that endpoint has none.
- **A map stage sent its first endpoint's parameters to every later attempt.** A stage's parameters were resolved once, for the endpoint it started on. An endpoint tried later carries its own. Each attempt now gets its endpoint's and its model's parameters, with the user's and the stage's layers the same for all of them, as every other call already did.
- **A later attempt was rebuilt from the original request.** A verification retry carries correction instructions and a tool round carries the tool results; on a failover those were dropped and the model was sent the original conversation instead. Every attempt is now built on the body that was sent.
- **A reply that was only a GitV note went back to the provider as an empty message.** The failure reply is such a note: the client keeps it, and on the next request GitInTheVan stripped the note and forwarded an empty assistant message, which some providers refuse. A message the strip leaves with no text is now dropped, and so is a text part of a multimodal message that it empties.
- **A failed request started a new chat.** The failure is the bot's reply, so a player who typed on instead of swiping sent it back in the history. The failed request had recorded no conversation anchor, so that next request matched no chat and lost the one before it: stored data, memories and summaries. Every failed request now records its anchor.
- **A fallback in a map stage's tool round was not announced.** A stage's tool round forwards a copy of the request. The note queued on that copy stayed there and never reached the reply.
- **A cantrip draft's notice could leave text in the chat's history.** A note is stripped from the history the client resends up to its closing `]`. The draft's notice carries a smoke-run error, which is text a script controls, and nothing replaced a bracket in it. Brackets are now replaced where every GitV note is made.
- **The Assistant pane looked finished while its turn was still running.** The pane treated every error event as the end of the turn, the non-terminal ones too — "could not summarise the earlier part of this conversation" was already sent that way. It now stays busy until the stream ends, and a new message clears what the last turn reported.
- **A tool call's row in the Assistant pane showed no name until the conversation was reopened.** The row was built from fields the message that carries a call does not have, so it read as a bare chevron while the turn ran. It is now read the way a reopened conversation reads it.
- **The Assistant pane's token counters stood still during a turn.** The pane read two field names the server does not send, so the header showed the last saved totals until the conversation was reopened. It now shows the turn's tokens when the turn ends.
- **Notes queued on the way out were missing from some streamed replies.** A request that asks for a stream is buffered only while GitInTheVan has work to do on the reply; otherwise it passes straight through. Verification that cannot run was decided where the choice to buffer is made, so a streamed reply never reached the place that would have said so. The note is queued there now, after the command tag is read, so `<VERIFY:off>` still leaves no note. The notes a Passenger call and a lexicon compile queue on the way out were already in the buffered stream; a test holds that so.

### Tests

- `tests/test_failover.py` is rewritten to the new rule and `tests/test_endpoint_failure.py` is new: 149 tests between them, for the main reply end to end, the judge, a map stage (its tool round and the check of its output included), Passenger, the main reply's tool rounds, both summarizers, a lexicon compile, a cantrip draft, the Assistant, the body a retry carries, the Debug timeline, the attempt order, the endpoint fields, the reply's place in its conversation and the upgrade path — the table as an install at 0.54.0 has it, the migrations, then the query routing runs. Each of the four exits that turn a failure into the reply has a test of its own. So does each thing this release makes uniform: which endpoint a Passenger call, a lexicon compile and a scenario rule start on when nothing is picked for them, a Passenger call answered by a later attempt (through the proxy, into the reply), a lexicon reply that cannot be read, and the Assistant's context summary — reported when answered by a later attempt, and named when it could not run.
- `TestAStepWithNoEndpoint` (19) holds every note a step leaves when nothing was attempted, each with its exact words: verification on with no endpoint for any rule, the judge picked and then turned off, one rule with no endpoint beside one that checks, a rule's own endpoint gone, a stage's check with no endpoint and one cut short by an exception, Passenger with a tag and without, a scenario rule's summary, a lexicon compile, and a summary due with no endpoint picked and with the picked one turned off. The controls matter as much: a regex-only rule says nothing, so does `<VERIFY:off>` on a streamed reply and on a plain one, nothing is said while no summary is due, and nothing when summarization is off.
- The cross-user cases create a real second user: a foreign failover id is a 404 on create and on update, the user's own id is accepted, and a foreign id stored directly in the database never enters a chain. That last case is made for the main reply's chain and for each of the summarizers, the lexicon compile, a map stage's check and the Assistant: each call is made for real, its own endpoint failing, and none reaches the other user's endpoint. `tests/test_endpoint_owner_reads.py` (8) covers the five reads scoped under **Security**: a foreign id stored in the settings row is shown by none of them, calls none of their endpoints, and a foreign id supplied to the tester is a 404. Its last two tests keep the sweep that found them: a statement anywhere in the application that reads an endpoint row without an owner filter fails the suite, unless a comment on it says why it needs none. Kept, it earned its place at once. Its first run found a read the one-off sweep had missed — the admin's server-log tool, which loads every user's keys so that each can be redacted from the log text and returns none of them — which now says so. Taught to look at relationship loaders too, it found the fifth read.
- Four older tests that relied on same-tag failover now link their endpoints. Three tests in `tests/test_phase29.py` cover what the notice strip leaves empty.
- 131 mutations, each caught by the test aimed at it: the attempt order, the link walk's owner and enabled filters (against the other calls' cross-user test as well as the main reply's), the write-time owner check, the self-reference refusal, each of the four exits (the failure becoming the reply, and the anchor recorded there), what the notice strip drops, each of the three migration columns, the bracket replacement in notes; then, for each call that now follows the setting, its Default Model retry, its link, its failure note and what the note says happens instead; the parameters of a later attempt on a summarizer and on a map stage; the metrics row of a failed attempt; the Assistant's fallback event, said once a turn, the model its header names, and its tool fields being written after the parameters; the five owner filters and the tester's owner check; two of the sweep's reasons and one relationship loader removed, and the routing report's filter removed — each of those noticed by the kept sweep; which endpoint a Passenger call, a lexicon compile and a scenario rule start on; the Passenger fallback note; the lexicon note for a reply that cannot be read; and the Assistant's context summary being reported, under its own name. Then one for each note a step leaves with no endpoint set — verification with none for any rule, a rule with none, the body not reaching the place that decides to buffer a stream, the command tag read after that place instead of before it, a Passenger call, a stage's check and each of its two callers, a scenario rule's summary, a lexicon compile, the summary's note and the same note made before any summary is due — and one for the words every one of them is built from; then two for the release helper's line endings — the notes written through `print` again, and the comparison that set none aside.
- The Assistant pane's changes have no test in the repository — the frontend has no test runner — so they were watched in a browser on a throwaway instance: a tool-using turn that fails over shows the notice in the conversation, keeps the pane working until the turn ends, and then shows the backup endpoint's own reply after it; the tool call's row is named; the token counters move.
- Three mutations survived their first run, and each named a test that was missing: none read the metrics row of a failed attempt on the calls that now share a walk, none covered the Assistant with no model of its own, and the third had been aimed at Passenger tests, which run a walk of their own. One of the no-endpoint mutations survived its first run too: the `<VERIFY:off>` control ran on a plain reply, while the order it guards matters on a streamed one. The control runs on both now.
- The mutation helper reports a file it cannot read as a mutation that could not be applied (exit 2). It said so with a traceback and exit 1, which a batch reads as a test having failed. Its tests give their one-file project a rootdir of its own. Without one, pytest — started in the repository and asked to collect a file on Temp — walks the whole of Temp, and fails when another program removes an entry mid-walk.
- **`release_steps.py notes` wrote the platform's own line endings.** On the helpers' first live use, publishing 0.54.0, a notes file saved with `>` on Windows carried CRLF into the release body, and `notes-verify` reported that body as not the changelog section. The text was identical. `notes` writes LF on every platform now, and `notes-verify` sets line endings aside and says when a body carries CR, so 0.54.0's release verifies as it was published. The test runs the command as a real process with its output redirected to a file, the way its docstring shows it, because a function called under pytest writes no line ending and could not see the fault.

### Database

- Migration `077` adds `retry_with_default_model` (true), `failover_endpoint_id` (blank) and `failover_model` (blank) to `endpoints`. Runs automatically at startup. No data is read or rewritten.

### Security

- A **Failover endpoint** must be one of your own endpoints: another user's endpoint id is a 404 on create and on update, the chain lookup filters by owner as the backstop, and an endpoint cannot be named as its own failover (422). Cross-user tests create a real second user, and each was run against the check removed.
- **Square brackets are replaced in GitV notes.** A note is stripped from the history the client resends up to its closing `]`. A bracket in a provider's error text — which a failure note now carries, and which the upstream controls — would have ended the note early and left the rest of that text in the history, where the next request sends it to the model. The replacement is made where every note is made, so no call can build an unsafe one.
- Every endpoint a call moves to is the user's own. The calls that now follow a link — the two summarizers, a lexicon compile, a map stage's check and the Assistant — walk it through the same owner-filtered lookup as the main reply, so a stored link to another user's endpoint resolves to nothing on each of them.
- **Five more places looked up a stored endpoint without checking whose it is.** The Assistant's self-check read the summarization endpoint (its parameter explanation and its summarizer probe) and the verification endpoint (its judge probe) that way, and so did the verification tester on the Verification page, which also took a supplied endpoint id unchecked. The two probes and the tester then call that endpoint with its stored key. The fifth was the Assistant's routing report, which named the endpoint an API key is pinned to, whoever owns it, where routing itself falls back to the default endpoint. Only an id stored before 0.49.0 and 0.49.1 can point at another user's endpoint, and nothing in the app writes one any more. A foreign id supplied to the tester is now a 404, and a stored one resolves to nothing: the probes report the endpoint as not found and make no call, and the report says the key routes to the default endpoint.
- **The sweep that found them is a test now.** Every statement in the application that reads an endpoint row — a query for the model or one of its columns, or a relationship loader that leads to it — filters by owner, or carries a comment saying why it does not. Four say why: three re-read a row the route has just written for its caller, and the admin's server-log tool loads every user's keys so that each can be redacted from the text it shows an admin. None of the keys is returned.

## [0.54.0] - 2026-12-10

Context window release. The injection budget for cantrips, lorebooks and memory is a share of the model's context window, and GitInTheVan could only read that window from the model's name. A name it did not recognise — every model behind llama-swap, Ollama or vLLM — was budgeted as an 8K model: about 819 tokens for everything you inject, and nothing said so.

### Added

- **Context Window on each endpoint, and on each model in its list** (Endpoints → Edit):
  - The endpoint's **Context Window (tokens)** is the window of the models it serves. A model in the endpoint's **Models** list can carry its own **Context window** when it differs from the rest, a long-context variant for instance. Both take `0` as "not set".
  - **Where the window comes from.** The first line that applies wins:
    1. The **Context Window Override** in Settings. Unchanged: it still applies to every request.
    2. The model's own entry.
    3. The endpoint's **Context Window**.
    4. The model's name, as before.
    5. 8,192 tokens.
  - **The model is the one actually sent**: the one the request names, or the endpoint's **Default Model** when it names none.
  - The window is read once per request, before anything is injected, from the endpoint that takes the request. An endpoint that takes over on failover, or a map stage that calls a different endpoint, does not re-size it. If one of those runs a much smaller model, the override in Settings is the control that covers the whole request.
  - **Duplicate** copies both windows. The Assistant's `update_endpoint` tool can set them.
- **The 8,192 fallback is no longer silent.** Every request that lands on it writes a warning to the server log, naming the model and the endpoint and what to set, and the **Budget Preparation** step in Debug carries the same line. The Debug capture also records which of the five sources supplied the window (`window_source`). Requests that were budgeted at 8,192 before are budgeted exactly the same now; what is new is that it is said, once per request, until a window is entered.
- **User guide**: a Context Window section, a window on each model in the Model lists section, and two new screenshots.

### Changed

- **Endpoint dialog**: each model's **Context window** sits on its own line under the model's name and description, with a one-line note on what `0` means.

### Fixed

- **Default Model is the fallback it was documented to be.** An endpoint with a **Default Model** sent that model on every request and dropped the model the client asked for. The endpoint dialog, the user guide and the README all said it is used "when the client does not specify a model". The model the client names is now sent as named. The Default Model is used only when the request names none, and then each endpoint in a failover chain still uses its own. **If you relied on the old behaviour** — picking one model in your client and counting on GitV to send the endpoint's Default Model instead — set the client's model to the one you want sent. The context window and the model's own parameters follow the model that is sent, on the main request and in map stages.
- **The server starts again after an abnormal exit on Windows.** `python -m app.main` refuses to run while the number in `data/gitv.pid` belongs to a running process. A server that was killed leaves the file behind, and Windows keeps answering for that process while anything still holds a handle to it, so the next start was refused with "GitInTheVan is already running" — for a server that was not running. A process that has ended is now recognised as ended. The update scripts were not affected: they remove the file themselves.
- The user guide printed the *Adding an Endpoint* heading twice.

### Database

- Migration `076` adds `context_window` to `endpoints` and to `endpoint_models`. Existing rows read `0`, so an upgraded install behaves as before until a window is entered. Runs automatically at startup.

### Test harness

- The helpers the release procedure had been rebuilding by hand each time are in the repository: `testing/remote/release_steps.py` (release notes and the changelog check, the `data/` before-and-after snapshot, the port-holder check, the manual backup, the release zip against the released commit, the live-install tree against main, and the updater's command line), with its tests in `tests/test_remote_helpers.py`. The harness's upgrade step builds that command line through the same function.
- `testing/remote/mutate.py` runs a mutation: breaks one line, runs the tests, puts the line back, and reports the verdict and which tests noticed.
- The test suite no longer writes its install-health probe into the checkout's `data/backups/`, so the `data/` check comes out clean after a full run.
- `testing/live_playtest.py` gained a ninth scenario — the context-window check, with the budget compared against the model actually sent — and `--only <n>` to run a subset. Scenario 9 needs no model server.
- `testing/README.md` states the rule for these helpers: they are updated in place, never rebuilt as throwaways.

## [0.53.2] - 2026-12-08

Bug-fix release for two reports from the field. Every stored timestamp was shown as though it were UTC unless the wrong timezone was selected, and the Storage page's row actions could not be reached when a stored value was long.

### Fixed

- **Timestamps are shown in the timezone you selected.** On SQLite, the default database, and on MySQL and MariaDB, timestamps were sent to the browser without their zone, and a browser reads such a value as local time. Every stored time in the interface therefore read as the UTC clock face — five hours ahead on the US East coast in winter, for example. The **Display Timezone** setting from 0.49.0 could not correct this: it applied the zone's offset to an instant that was already wrong. PostgreSQL keeps the zone in the column and was not affected.
  - **If you selected a timezone you do not live in to make the times look right, set it back to your own.** A user in Eastern time who had selected `Pacific/Honolulu` — exactly double their offset, which cancels the error — is what identified the fault. That selection now shows Honolulu time, as it says.
  - Every timestamp the API returns now carries its offset (`+00:00`): Debug runs and sandboxes, the Debug exports, Storage, Metrics, the audit log, API keys, the user list, backups, snapshots, skills, verification rules and logs, content packs, cantrip exports, summaries, memory and scenario rules, tag groups, assistant conversations and the certificate dates on the admin Network tab. A test refuses any serializer that drops the offset again.
  - Pages that show your browser's own time (Storage, Memories, Verification logs, the admin Users and Backup tabs, Packs and the snapshot history) are corrected by the same change. They do not follow the Display Timezone setting and still show browser-local time.
- **Storage rows: Edit, Copy and Delete are reachable.** One long value made every row in its list wider than the card, and the card cut the buttons off at its right-hand edge. A row now shrinks to fit its card and trims the value preview with an ellipsis.

## [0.53.1] - 2026-12-01

Updater data-safety release. The update scripts' own backups were incomplete on every platform. No application code changed.

### Fixed

- **The updaters' backups now hold the whole database.** All three update scripts (`update-windows.bat`, `update-linux.sh`, `update-macos.sh`) backed up only `data/gitinthevan.db`. The database keeps its changes in `gitinthevan.db-wal` until a checkpoint, and the updater force-kills the server first, so that file still held everything written since the last checkpoint. The copy was a valid database that passed an integrity check, so nothing looked wrong.
  - **How much was missing: everything since the last checkpoint.** Nothing in GitInTheVan ever runs a checkpoint, so that means everything since the server was last stopped cleanly, or since the log last reached SQLite's automatic limit (about 4 MB of changed pages). Measured in the test harness on a freshly installed instance: every table in the old updater's backup was empty, users and migrations included. The 0.53.0 release test saw a milder 76 migrations against 79 only because that install had been restarted at some point.
  - **The fix.** The scripts now back up through SQLite's own backup API, the same call the in-app scheduled backups use, which reads through the log and writes one complete file. If the install's Python cannot run, they copy the main file together with its log and shared-memory files instead, so a broken install still gets a usable backup; restore those three together.
  - **Backups made by earlier updaters** (`data/gitinthevan_backup_*.db` from before this release) **were made the old way.** One opens without a complaint; what it holds is the database as it was at its last checkpoint. Check what is in one before restoring from it, and take a fresh backup first (Admin → Backup). The in-app backups under `data/backups/` were never affected.
- **Pruned updater backups take their side-car files with them.** Only backups made by the fallback above have side-cars.
- **Test harness:**
  - The upgrade step now compares the updater's backup with the database and fails the run when rows are missing. It says so when the check could not tell anything (nothing un-checkpointed in the log), and warns instead of failing when the install being upgraded still has an updater from before this release.
  - `remote/db_counts.py` gained a `verify` mode for checking a real install's update by hand: it compares the updater's backup with a reading saved before the update and exits non-zero when a row is missing.
  - `upgrade` could never finish on the Linux and macOS targets. The update scripts end by running the server in the foreground, and the harness ran them over SSH in the foreground as well, so the session stayed open until the harness timed out, after the update itself had completed. A remote helper (`testing/remote/run-updater-posix.sh`) now backgrounds the script, returns once the server has restarted, and stops whatever the script left running when it did not.

## [0.53.0] - 2026-11-30

Cantrip import release. A cantrip could be exported but never imported back. The Cantrips page now has an **Import** button that takes a GitInTheVan cantrip export, a pack file or a bare JanitorAI script; exports carry the cantrip's pipeline positions; and three settings that were silently dropped on the way through a content pack now survive every path. Two reports from the field are fixed as well: an endpoint's error message now reaches Debug, and a cached-token count the provider never gave no longer reads as zero.

### Added

- **Cantrip Import** (`POST /api/cantrips/import`; Cantrips page → **Import**):
  - Accepts a GitInTheVan cantrip export, a `cantrips/*.json` pack file, or a bare script — a JanitorAI `.js` file has no JSON wrapper. Which one the text is gets decided server-side, so the same box takes a chosen file or a pasted script.
  - A bare script is kept byte for byte and named after its file (`Dice Roller.js` becomes "Dice Roller"). The **Name** field is optional and overrides it, and the import opens the new cantrip for editing so anything can be changed afterwards.
  - Every import arrives **inactive and private**, whatever the file says.
  - The code is **always** safety-scanned, in either format. Critical findings block until the user overrides after seeing them (the existing `override_scan` flow); non-blocking warnings are shown after the import.
  - **No setting in a file can fail an import.** An unreadable position flag, timeout, execution order, reserved-token count, user-data prefix list or standing-edits flag becomes its default, so a file from an older or newer version imports rather than being refused. A file that is valid JSON of some other kind (a lorebook export chosen by mistake) is refused with a reason.
  - `name`, `description` and `llm_instructions` are sanitized on the way in; the code never is.
  - The dialog shows what will be imported and what it will be named, and **Check Syntax** runs the editor's syntax check before anything is stored.

### Changed

- **Cantrip exports now carry the pipeline positions, timeout and execution order.** `GET /api/cantrips/{id}/export` used to leave the four `run_*` flags, `timeout_ms` and `execution_order` behind by design (0.30.0), so a Pre- or Post-Navigator cantrip exported from one install arrived on another as Pre-Driver only. The map exporter had already taken the opposite position. `tag`, Active and Public still stay behind — arriving content does not switch itself on — as do lorebook reads and response tags (they name the exporting user's objects) and `budget_weight`.
- **One cantrip file shape everywhere** (new `app/services/cantrip_transfer.py`). Per-object Export, Create Pack, map export, the pack installer, map import and the new Import share one serializer and one row builder instead of six hand-kept field lists.
- **Create Pack's cantrip files are now the per-object export**, so their `updated` stamp is the cantrip's last update rather than its creation time.
- **A pack cantrip file with no readable name** is named "Imported Cantrip" (it was "Imported" when the key was absent).

### Fixed

- **Three cantrip settings were dropped on the way through a content pack.** The pack installer still had the field list it was written with, so `reserved_tokens`, `user_data_prefixes` and `card_edits_standing` — added in 0.45.0 and 0.50.0 — reached an export and were discarded on install. A blank `user_data_prefixes` means *every* `user_data` key, so a cantrip shared as scoped came back with access to the whole store (it did still arrive inactive). Create Pack left the same three out of its zip files. Both carry them now.
- **Map export dropped `card_edits_standing`** from embedded cantrips, and map import did not restore it. Both fixed.
- **Lorebook writes could stall for about five seconds and then fail with `database is locked`.** Every lorebook-entry write had the same flaw: adding or editing an entry, lorebook import, the `<LEXICON:name>` compiler, cantrip-driven `context.lorebook` writes, and restoring any snapshot. Each ran the sanitizer before the safety scan. The sanitizer records its audit row on the request's own database session and the scanner logs on a separate one, and on SQLite (the default) the first open write locks the second out. It took a sanitizer finding (a zero-width character, a blocklisted URL or an injection-pattern phrase) *and* a scanner finding to trigger, so it was rare. The scan still reads the sanitized text, which is the stronger check; only the sanitizer's audit row now waits until the scanner has logged. One visible difference: a write refused by the size check no longer leaves a sanitizer audit row. Every path but the cantrip-driven one already discarded it.
- **An endpoint's error message now reaches Debug and the failure message** (request N14). A non-200 response used to be recorded as a bare status — `400`, with nothing to say what it was — and the error returned when every endpoint had failed read only `'Gemini 4' returned HTTP 400`. The provider's reason is now read from the response body (`error.message`, a bare-string `error`, `message`, or a string `detail`), recorded on the failed call in Debug for every kind of call (the Driver, map stages, verification judges, summarizers, Passenger, tool-loop rounds), and repeated in the failure message, cut to 200 characters. An endpoint that failed with an exception names it there too. Failover itself is unchanged.
- **A cached-token count the provider never reported no longer reads as 0.** Run totals carry blank instead of `0` when no upstream call reported a count, and the Debug **Cached** tile reads *Not reported*. A zero is now always a count a provider actually gave. Saved runs from before 0.46.0, which never had a count, now read blank as well. The Metrics page is unchanged.

## [0.52.1] - 2026-11-26

Resource duplication (Endpoints, Cantrips, Lorebooks, Maps) and backend housekeeping release: lets users one-click duplicate endpoints (preserving the real stored API key and curated per-model parameters) as well as cantrips, lorebooks (with entries), and maps (with stages and resources), scopes `user_data_prefixes` in the single-run Cantrip Tester, fixes no-op `history_control` accounting, validates `regex_pattern` on verification-rule snapshot restore, and removes dormant `forward_llm_chain()` parameters.

### Added

- **One-click Duplicate for Endpoints, Cantrips, Lorebooks, and Maps**:
  - Server-side `POST /api/endpoints/{id}/duplicate`, `POST /api/cantrips/{id}/duplicate`, `POST /api/lorebooks/{id}/duplicate`, and `POST /api/maps/{id}/duplicate` endpoints (HTTP 201, strictly owner-scoped per Rule 23 — foreign IDs return 404 even for public items).
  - Endpoint duplication copies the real stored `api_key`, provider/routing/tag settings, `parameters_json`, and deep-copies all curated `EndpointModel` rows (including per-model parameters) so users can spin up per-use-case endpoint variants without re-pasting keys.
  - Lorebook duplication deep-copies all `LorebookEntry` rows; Map duplication deep-copies all `MapStage` and `MapStageResource` rows; Cantrip, Lorebook, and Map copies start with `is_active=False` and `is_public=False` so duplicates never double-fire before editing.
  - Added **Duplicate** buttons in the Endpoints, Cantrips, Lorebooks, and Maps pages (`frontend/src/pages/*.svelte`) that duplicate and open the new copy immediately for editing.

### Fixed

- **Single-run Cantrip Tester now honors `user_data_prefixes`** (`app/routers/cantrips.py`): `POST /api/cantrips/{id}/test` and `POST /api/cantrips/test` now apply `select_user_data_seed` using the cantrip's `user_data_prefixes` (or explicit request prefixes) over explicit `user_data` or the user's persisted `UserData`, matching live-pipeline scoping.
- **No-op `history_control` ops no longer inflate `ops_applied`** (`app/services/cantrip.py`): `apply_history_ops()` only increments `ops_applied` when an operation actually removes/mutates messages, avoiding spurious `"1 op(s) applied (0 dropped)"` debug entries.
- **Snapshot restore validates `verification_rule` `regex_pattern`** (`app/services/snapshots.py`): `guard_content()` now enforces the 1024-character cap and `re.compile()` check on both `restore-as-new` and `restore-in-place` for verification-rule snapshots (HTTP 422 on invalid stored patterns).

### Changed

- **Removed dormant `forward_llm_chain()` kwargs** (`app/services/upstream.py`): deleted unused `extra_layers_fn`, `default_params`, and `base_messages` parameters and their dead branches.

## [0.52.0] - 2026-11-25

Request strip rules (feature-request N1): user-configurable regex rules that repair conversation matching when a client platform appends per-request notes to message text — JanitorAI's banned-words SYSTEM NOTE being the confirmed case (three requests from one chat each resolved as a brand-new chat, fragmenting chat_data, memories and summaries every turn). Ships with a one-click JanitorAI example rule; empty configuration changes nothing.

### Added

- **Request strip rules** (Settings → *Conversation Matching*): a list of `{pattern, scope}` regexes under a new `request_strip_patterns` user setting (migration 075). Scope **hash** normalizes conversation identity only — the same compiled set runs inside `compute_hash` for `resolve_conversation`, both `record_post_hash` call sites, and the `note_request_shape` regenerate fingerprint, so a client-appended note that vanishes from the resent history no longer breaks matching on either side. Scope **forward** also strips matches from the outbound request body (implies hash) — a new *Request Strip* pipeline stage before budgeting, injections, cantrips and forwarding, with a rule-16 debug capture (`request_strip`). The forwarded request is untouched by hash-scope rules: JanitorAI's note exists so the model avoids the banned words, and removing it would defeat the feature. Rules mirror the response strip pattern machinery (max 20, 256 chars each, must compile, 422 on bad input); empty/absent rules leave the hash byte-identical to pre-0.52.0.
- **JanitorAI example rule**: an *Add JanitorAI Example* button in the new Settings card fills in `\n?SYSTEM NOTE: Do not include the following words/phrases in your output under any circumstances:.*` (hash scope), captured verbatim from a 2026-11-25 user sample (`gitv-n1-samples`). The same sample drives the test suite: the three-request scenario (Post 1 → Post 2 → byte-identical regenerate) now resolves to a single chat id, and without rules the three-ids failure is asserted as the vacuity check.
- **Forward strip helper** (`app/services/request_strip.py`): `strip_forward_messages` strips string content and per-text-part content lists without mutating the input (the pre-injection hash anchor stays raw by construction), `compile_request_strip_rules` groups hash/forward with forward implying hash, and `normalize_for_hash` reuses the response-side strip behavior so both scopes clean up identically.
- **Upgrade path**: a 0.51.0-era database gains the column via migration 075 (dialect-aware; MySQL TEXT nullable per the 060 precedent) and existing rows read as no rules.
- **Guide section** "Conversation Matching (Request Strip Rules)" under Settings, linked from the new card's help link (`#conversation-matching`).

## [0.51.0] - 2026-11-24

Phase D2 sandbox, pack security, and frontend hygiene release: retires the dead pre-0.47.0 Deno template path, unifies map pack critical scan-gating with direct map imports, tightens frontend TypeScript interfaces, adds `in_chat_system` to the Lorebook Position dropdown, and adds cross-feature regression tests.

### Changed

- **Retired dead pre-0.47.0 Deno template path.** Removed `app/services/deno_template.mjs` and the unused legacy cold-runner helpers (`_TEMPLATE_PATH`, `_build_runner_script`, `_run_deno_sync`, `_execute_deno`, `_execute_deno_interactive`, `_run_deno_interactive`) from `app/services/deno_runner.py`, eliminating the duplicate Passenger stderr-pump copy now that all cantrips run through the `deno_worker.mjs` pool.
- **Map pack installs now enforce `gate_scan_findings` (behavior change).** `POST /api/packs/install` previously bypassed `gate_scan_findings` for `resource_type == "map"`, allowing embedded cantrips or lorebooks with critical safety findings to install without `override_scan=True`. Map pack installs now reject critical findings with HTTP 422 (unless `override_scan=True`), matching `POST /api/maps/import`.

### Added

- **`in_chat_system` option in Lorebooks Position dropdown** (`frontend/src/pages/Lorebooks.svelte`) so all four backend-supported `INJECTION_POSITIONS` (`system_start`, `before_last_message`, `in_chat_system`, `user_tail`) are selectable in the UI.
- **Large `summarization_block_size` UI hint** (`frontend/src/pages/Settings.svelte`): displays a non-blocking note when `summarization_block_size > 20` explaining that compaction waits until at least that many older messages accumulate past the Keep Recent window.
- **Strict frontend TypeScript interfaces** (`frontend/src/api.ts`): removed `[key: string]: any` from `MapStage` and `UserSettings` and added explicit `MapStageResource` and `PipelineOrderPlan` types.
- **Cross-feature regression tests** (`tests/test_phase51_d2_cleanup.py`) covering map-pack critical scan-gating parity, lorebook + cantrip `user_tail` coexistence in both orders, `context.history.drop` relative to `history_window` inside a Map stage, and dead-template removal.

## [0.50.0] - 2026-11-24

Phase D1 routing, reasoning parameter, response observability, and caching polish release: fixes custom `role_tag` routing and failover isolation (N10), adds an `"object"` (JSON) LLM parameter type for `chat_template_kwargs` and nested provider options (N11), captures OpenRouter/nano-GPT `reasoning` and empty-content/Navigator-skip diagnostics in Debug (N12), adds a per-cantrip `card_edits_standing` toggle for Cache-Friendly Mode (N13), and fixes uncompilable stored regex verification reporting.

### Fixed

- **Custom `role_tag` endpoints now match Passenger and Map-stage tags and isolate failover chains (N10).** `resolve_endpoints_by_tag` and `_build_failover_chain` in `app/services/routing.py` previously compared `Endpoint.role_tag` only, ignoring `Endpoint.custom_tag` when `role_tag == "custom"`. Both now match on `custom_tag` (strictly user-scoped per Rule 23), keeping different custom tags on separate failover chains, and `passenger.py` / `map_pipeline.py` now emit a `passenger_tag_fallback` / `map_stage_tag_fallback` Debug capture when a requested tag matches no enabled endpoint and falls back to the default chain.
- **OpenRouter / nano-GPT `reasoning` field extraction and empty-content Debug diagnostics (N12).** `upstream.py` and `response_pipeline.py` now read `reasoning` alongside `reasoning_content` and `thinking` (both streaming and non-streaming). When a status 200 response yields empty `content`, `_save_debug_exchange` now records `empty_content_diagnostics` (`finish_reason`, `choice_keys`, `message_keys`, and a truncated `raw_snippet`) on `llm_response`, and `finalize_response` emits a `navigator_cantrips_skipped` Debug capture explaining why response-side cantrips did not run.
- **Uncompilable stored `regex_pattern` rules with no judge endpoint now report `errored=True`.** In `app/services/verification.py`, `check_response` now tracks rules whose `regex_pattern` raised `re.error` during pre-check so the no-candidates fallback records an error note instead of reporting a clean pass.

### Added

- **`"object"` (JSON) LLM parameter type (N11).** `PARAM_TYPES` in `app/services/llm_params.py` and `ParameterEditor.svelte` now support `"object"`, validated as a JSON object at save time (422 on invalid JSON or non-object values) and applied as a nested dict in `apply_to_body` / LiteLLM `extra_body` — enabling vLLM/Featherless `chat_template_kwargs` (e.g. `{"thinking": true}` for DeepSeek V4, `{"enable_thinking": false}` for GLM 5.x) and nested Anthropic `thinking` configs.
- **Per-cantrip `card_edits_standing` toggle for Cache-Friendly Mode (N13).** Cantrips now expose `card_edits_standing` (default `false`) in the Cantrips UI, API, export/import, and Assistant tools. When `cache_friendly_mode` is enabled, a standing cantrip's appends to `personality`, `scenario`, or `example_dialogs` stay in `messages[0]` (the cached system prompt) while dynamic cantrips' appends still redirect to `user_tail` — accurately in both default and manual pipeline ordering regardless of cantrip order.

### Schema

- `074_cantrip_card_edits_standing`: adds `card_edits_standing BOOLEAN NOT NULL DEFAULT FALSE` to `cantrips`.

## [0.49.1] - 2026-11-24

Completes the user-isolation policy (no user data crosses user boundaries; content packs are the only cross-user channel) across every endpoint-id field, closing one live leak found by the sweep.

### Security

- **The summarization endpoint was a live cross-user leak.** `summarization_endpoint_id` was stored without an ownership check and resolved without a user filter, so a user who knew another user's endpoint id could send their summarizer calls — and, because the lexicon endpoint chain lists the summarizer id as a candidate and resolved candidate ids with **no user filter at all**, their `<LEXICON:name>` side calls too — using that endpoint's stored API key. The write now owner-checks (404 on a foreign id), and both reads (the summarizer config and the lexicon chain) are scoped to the requesting user. Ids stored before this release resolve to nothing; nothing is deleted.
- **Api-key pins, map-stage endpoint pins, and scenario-rule endpoints no longer accept another user's endpoint id** (404 on save). Their runtime resolution was already user-scoped, so nothing leaked at runtime — but foreign ids were storable. Map packs are unaffected: imported endpoint ids dangle by design and the scoped stage resolver ignores them.
- All checks share one helper (`assert_owned_endpoint_id` in `app/routers/_helpers.py`), which the 0.49.0 verification-judge checks now use too. The policy is codified as project rule 23 with matching test standards.

## [0.49.0] - 2026-11-24

Adds global and per-user IANA timezone settings for server logs, audit logs, Debug, Compare, and Metrics, and catches the AI Assistant Pane up to full `0.44.0–0.49.0` feature parity (Phase C).

### Added

- **Global & per-user log/output timezone (`AdminSettings.log_timezone`, `UserSettings.timezone`).**
  - Admins can set a global IANA timezone (e.g. `America/New_York`, `UTC`, or blank for server/browser local) directly in **Admin → Server Logs** (or `PUT /api/admin/settings`). Changes apply live via `TimezoneFormatter` across root file and console log handlers without restarting, and format **Admin → Audit Logs** timestamps.
  - Users can override their display timezone in **Debug** or **Settings → Proxy Configuration** (or `PUT /api/settings`), inheriting the admin's global timezone automatically when left blank (`effective_timezone = timezone || global_timezone || local`). Applied across **Debug**, **Compare**, and **Metrics** via shared `formatTimestamp()`.
  - Validated server-side via Python stdlib `zoneinfo.ZoneInfo` (returning 422 on invalid IANA names).
- **AI Assistant Pane parity with `0.44.0–0.49.0` (Phase C).**
  - Tool schemas and docs in `app/services/assistant/registry.py` and `docs/*.md` now expose and document `regex_pattern`, `final_verification_enabled`, `history_window`, `reserved_tokens`, `user_data_prefixes`, `user_tail`, `context.history`, `summarization_block_size`, `cache_friendly_mode`, `auto_cache_control`, `cached_tokens`, `cache_analysis`, Gemini 4 `thinking_level`, and `timezone` / `log_timezone`.
  - `admin_reads.py` (`install_health`) now reports `deno_pool_*` settings + live `deno_pool.status()` and `log_timezone`.
  - `selfcheck.py` (`lint_configuration` & `probe_judge`) validates `regex_pattern` compilation, stops falsely flagging missing judge endpoints when active rules are regex-only, and surfaces a non-failing informational prompt-caching tip when `cache_friendly_mode` is off with dynamic lorebooks/memories.

### Security

- **Verification judge endpoints must belong to the user naming them.** A rule's **Verification Endpoint Override** and the global **Verification Endpoint** are owner-checked on save (a foreign id is rejected with 404 `Endpoint not found`, the same behavior as the driver's default-endpoint field), and both runtime lookups are scoped to the requesting user. Previously, a user who knew another user's endpoint id could point a judge at it, and the judge call was sent out with that endpoint's stored API key. Ids stored before this release simply stop resolving at runtime; nothing is deleted or rewritten.

### Schema

- `073_timezone_settings`: adds `log_timezone VARCHAR(64) NOT NULL DEFAULT ''` to `admin_settings` and `timezone VARCHAR(64) NOT NULL DEFAULT ''` to `user_settings`.

### Dependencies

- Added `tzdata==2026.6` (official IANA timezone database for `zoneinfo` on Windows and minimal containers); regenerated `requirements/main.txt`, `requirements/dev.txt`, and `requirements/docker.txt` with `--universal --generate-hashes --python-version 3.12 --upgrade`. `pip-audit` reports 0 known vulnerabilities.

## [0.48.1] - 2026-11-23

Phase B token-saving verification and summarization hardening: enables zero-LLM regex-only verification without a Navigator judge endpoint, hardens incremental summarization against degraded or empty-delta passes, and adds config-time validation for Gemini `thinking_level`.

### Fixed

- **Regex-only verification rules now run without a Navigator judge endpoint.** `load_verification_config`, `is_verification_enabled`, `run_verification_loop`, `check_response`, and Map final-output verification previously skipped verification whenever no global judge endpoint was configured — even when active rules had deterministic `regex_pattern` pre-checks. Active regex rules now run and pass/reject cleanly with zero LLM token cost when no judge endpoint is configured (LLM-only rules without a judge endpoint still record an error note as before).
- **What that changes for existing setups.** A regex rule that was being skipped now runs for real: a match rejects the reply and resubmits the Driver request as usual. No judge tokens are spent, but that resubmission costs Driver tokens, and — as with any active verification — streaming responses are buffered until the check completes. Rules with a **Verification Endpoint Override** now also run when no global verification endpoint is set; they were skipped before, so each such rule now makes real judge calls on the endpoint it names. To keep a rule dormant, deactivate it or send `<VERIFY:off>`.
- **Incremental summarization no longer drops newly-aged messages on degraded or empty-delta passes.** When an incremental summarizer call degrades (times out or errors) or encounters an empty-text delta, `maybe_summarize()` now compresses only the already-covered prefix (`existing.message_count`) under `existing.summary` — keeping newly-aged delta messages verbatim in the prompt and never promoting the stored `boundary_hash` / `message_count`.
- **Config-time validation for `thinking_level`.** `ParameterDef` in `app/services/llm_params.py` now validates non-blank `thinking_level` values against `minimal`, `low`, `medium`, `high`, `xhigh`, `disable`, and `none` (case-insensitive) at save time (422) rather than letting typos reach the provider as a 400.

## [0.48.0] - 2026-11-23

Automatic prompt caching and cache diagnostics release (Phase A): adds Cache-Friendly Injection Mode (moving dynamic memories, non-constant lorebooks, and appended cantrip card deltas to `user_tail`), automatic Anthropic / OpenRouter `cache_control` breakpoint stamping, a Debug Prefix-Diff ("Cache Buster") detector, and unified Lorebook `total_budget` enforcement on Map stages and manual Pre-Forward Order slots.

### Added

- **Cache-Friendly Injection Mode (`UserSettings.cache_friendly_mode`, opt-in, default off).** Configurable under **Settings → Prompt Caching**. When enabled:
  - **Dynamic Memory tail injection**: persistent `[MEMORY]` blocks are sorted deterministically by key and appended to the newest `role == "user"` message (`user_tail`) via shared multimodal-safe `append_user_tail()` instead of mutating `messages[0]`.
  - **Non-constant lorebook redirection**: non-constant `before_last_message` and `in_chat_system` lorebook entries are automatically redirected to `user_tail` while `is_constant` and `system_start` entries stay pinned at the top of the prompt.
  - **Legacy cantrip delta redirection**: appended deltas on `context.character.personality`, `scenario`, and `example_dialogs` (when the mutated value starts with its seeded base value) are routed to `user_tail` instead of rewriting `messages[0]`; full replacements still apply normally.
- **Automatic Anthropic / OpenRouter `cache_control` breakpoints (`UserSettings.auto_cache_control`, opt-in, default off).** Configurable under **Settings → Prompt Caching**. When enabled and forwarding to Anthropic, OpenRouter, or Claude models, stamps up to 2 `cache_control: {"type": "ephemeral"}` breakpoints (last `system` message + second-to-last non-system message) per failover candidate without mutating `_gitv_messages_for_hash` or non-Claude endpoints, emitting a `cache_control` Debug timeline entry.
- **Debug Prefix-Diff / "Cache Buster" detector (`app/services/cache_diagnostics.py`).** `GET /api/debug/{exchange_id}` now computes `cache_analysis` against the immediately preceding debug exchange in the same chat: shared prefix token count & stability percentage, first diverging message index/role, culprit pipeline stage attribution, and a plain-English summary surfaced in a **Prompt Cache Analysis** banner on the Debug page.
- **Lorebook `total_budget` enforcement on Map stages and manual Pre-Forward Order slots.** `_inject_stage_lorebooks` (`app/services/map_pipeline.py`) and `_inject_book_now` (`app/services/pipeline_order.py`) now enforce each lorebook's allocated budget cap (`lorebook_budget_chars`), matching the default global pass.

### Schema

- `072_user_settings_prompt_caching`: adds `cache_friendly_mode BOOLEAN NOT NULL DEFAULT FALSE` and `auto_cache_control BOOLEAN NOT NULL DEFAULT FALSE` to `user_settings`.

## [0.47.1] - 2026-11-23

Adds an auto-selected **Approve all** option to the update confirmation flow so multi-version updates run unattended through the entire batch and only stop on an actual error (or when the admin explicitly unchecks batch approval to review each version individually).

### Added

- **Batch "Approve all" option for multi-version updates.** Clicking **Update Now** in **Admin → Update** now opens a confirmation modal with **"Approve all updates in this batch automatically (only stop on error)"** checked by default (`auto_approve: true`). When checked, multi-release chains proceed through every hop unattended and halt only on actual errors (`failed`, `stalled`, `version_mismatch`, `expired`). When unchecked (`auto_approve: false`), the chain pauses after each installed hop in `awaiting_approval` until the admin clicks **Approve Next Step** or **Approve All & Continue** (`POST /api/admin/update/execute` and `POST /api/admin/update/chain/resume` accept optional `{ "auto_approve": bool }`, defaulting to `true` for backward compatibility).

## [0.47.0] - 2026-11-23

Adds a warm single-use Deno worker pool with dynamic burst scaling (configurable live from the Admin panel) plus cantrip hot-path DB and context batching, cutting chained cantrip latency dramatically while preserving full per-cantrip process isolation.

### Added

- **Warm single-use Deno worker pool (`app/services/deno_worker.mjs`, `app/services/deno_runner.py`).** Replaces per-cantrip `deno_template.mjs` base64 substitution and temp `.mjs` file writes with a static single-use worker booted ahead of time under the exact same 8 `--deny-*` sandbox flags. Each warm worker blocks on `stdin` for one newline-delimited JSON job frame, executes the cantrip (supporting both plain and Passenger interactive modes), writes JSON to `stdout`, and exits immediately — zero cross-cantrip state, zero temp files, zero base64 overhead, and zero per-cantrip antivirus scans.
- **Dynamic burst scaling & Admin UI controls.** Admins can configure `deno_pool_min_idle` (default `1`, range `0–16`), `deno_pool_max_idle` (default `4`, range `0–32`), and `deno_pool_idle_ttl_seconds` (default `60`, range `10–600`) live in **Admin → Caps & Limits → Cantrip Sandbox Pool** (or `PUT /api/admin/settings`) without restarting, and inspect live `deno_pool_status` (`idle_count`, `total_warm_hits`, `total_cold_spawns`). Setting both min and max to `0` disables pre-warming. `app/main.py` lifespan starts baseline warm-up on boot and cleanly terminates/reaps all idle workers on shutdown.
- **Pre-emptive warm-up and cantrip hot-path batching.** `process_cantrips`, `process_cantrips_post_driver`, and `run_pre_forward_ordered` now trigger `deno_pool.ensure_warm(len(cantrips))` as soon as active cantrips are resolved (overlapping warm-up with DB loads), batch-load and batch-save `CantripData` in one query/commit per pass, pass `before=` diffs in `pipeline_order.py` to skip no-op `chat_data`/`user_data` writes, and skip redundant `build_context()` rebuilds when intervening steps did not mutate `messages`.

### Schema

- `071_admin_deno_pool_settings`: adds `deno_pool_min_idle INTEGER NOT NULL DEFAULT 1`, `deno_pool_max_idle INTEGER NOT NULL DEFAULT 4`, and `deno_pool_idle_ttl_seconds INTEGER NOT NULL DEFAULT 60` to `admin_settings`.

## [0.46.1] - 2026-11-23

Fixes manual runs of the update scripts on non-default-port installs by reading `GITV_PORT` from `.env`, and adds a repeatable `upgrade` subcommand to the cross-platform test harness.

### Fixed

- **Update scripts now read `GITV_PORT` from `.env` before falling back to `8000`.** `scripts/update-windows.bat`, `scripts/update-macos.sh`, and `scripts/update-linux.sh` previously ignored `.env` and defaulted straight to port `8000` unless a port was passed on the command line, causing manual runs on non-default-port installs to target whatever was running on `8000`. Port precedence is now: explicit CLI `<port>` argument → numeric `GITV_PORT` from `.env` → `8000`. `update-windows.bat` also now logs the resolved `Port:` in `data/updater.log`.

### Added

- **In-place upgrade testing in `testing/harness.py`.** Added an `upgrade` subcommand and `-upgrade-to <ref>` flag (e.g. `up upgrade test logs down`) that archives the target ref into `data/gitinthevan.zip`, invokes the target's real update script with `--auto <isolated_port>`, waits for `/health`, and refreshes `.server.pid` so dependency jumps and migrations can be verified repeatably on isolated ports.

## [0.46.0] - 2026-11-22

Token-efficiency and local-model offload release: adds cache-friendly `user_tail` prompt injection, surfaces provider `cached_tokens` across Debug/Compare/Metrics, upgrades LiteLLM to `1.110.2` with Gemini 4 `thinking_level` support, adds cantrip message-level history control (`context.history`), adds per-stage `history_window` and stage-cantrip strip/history support on Maps, and upgrades conversation summarization to incremental, block-aligned compaction.

### Added

- **Cache-friendly `user_tail` injection position (G1).** Lorebook entries, dynamic lorebook entries, and cantrip `context.inject(text, "user_tail")` now support `"user_tail"`, appending dynamic per-turn content onto the newest `role == "user"` message instead of inserting an extra `role: "system"` message (multimodal-safe; falls back to appending a `user` message if none exists). Keeping dynamic injections at the tail leaves the static prompt prefix intact for Gemini, Claude, and OpenAI prompt caching.
- **Provider `cached_tokens` visibility across Debug, Compare, and Metrics (G2).** Usage extraction now records `cached_tokens` from `usage.prompt_tokens_details.cached_tokens` (OpenAI / Gemini / LiteLLM) with fallback to `usage.cache_read_input_tokens` (Anthropic) and flat `usage.cached_tokens`. Persisted on `llm_call_metrics`, aggregated in `DebugRunTotals` and Metrics summaries, and displayed alongside `prompt_tokens` with cache hit percentages in `MetricsBar`, `RunColumn`, `Debug`, `Compare`, and `Metrics`.
- **Gemini 4 `thinking_level` support & LiteLLM `1.110.2` (G3).** Upgraded pinned `litellm` from `1.100.4` to `1.110.2` (and `pydantic` to `2.14.4`, with all three hash-locked `requirements/*.txt` files regenerated and `pip-audit` clean). On Gemini/Vertex LiteLLM endpoints, configured or client-supplied `thinking_level` (`minimal`, `low`, `medium`, `high`, `xhigh`) is translated to LiteLLM's `reasoning_effort` (which LiteLLM `1.110.2` maps to Gemini 3/4 `thinkingConfig.thinkingLevel`) when `reasoning_effort` is not explicitly set, without leaking `thinking_level` into `extra_body`. An explicit `reasoning_effort` — client-supplied or configured — outranks the `thinking_level` alias.
- **Cantrip message-level history control (`context.history`) (G4).** Pre-driver cantrips can now call `context.history.keep_recent(n)` and `context.history.drop(indices)` to trim or prune messages forwarded to the upstream model without ever mutating `_gitv_messages_for_hash` (preserving chat identity). All `system` messages are preserved by `keep_recent(n)`, and the newest `role == "user"` message is always protected from being dropped. History mutations emit a `history_control` Debug timeline entry and work in both default and manual pipeline ordering. Ops apply in collection order and `drop` indices resolve against the list as mutated by earlier ops in the same request; a single `drop` carries at most 200 indices. The Sequence Tester applies history ops within each turn, so its token-delta counters reflect the trim.
- **Per-stage `history_window` and stage-cantrip prompt strips/history ops on Maps (N8).** `MapStage` now supports `history_window` (`0` = full history, `N > 0` = keep newest `N` non-system messages while preserving system messages and the newest user message), exposed in the Maps API, Maps UI, and Map export/import packs. Stage pre-driver cantrip `_gitv_prompt_strips` and `_gitv_history_ops` now also apply inside `run_map_pipeline`. Note the two windows differ by one message when the newest user message falls outside: a stage's `history_window` keeps exactly `N` non-system messages (swapping the oldest out), while `context.history.keep_recent(n)` keeps `n` plus the protected user message.
- **Incremental, block-aligned conversation summarization (N9).** `UserSettings` now exposes `summarization_block_size` (`0` = legacy per-turn compaction, `N > 1` = align compression boundary down to multiples of `N` messages so the prompt prefix stays cache-stable between compactions), configurable via Settings UI and `/api/summarization/settings` / `/api/settings`. When an existing summary's prefix hash still matches `to_compress[:existing.message_count]`, summarization now sends only the newly-aged delta `to_compress[existing.message_count:]` plus `existing.summary` instead of re-sending all older messages every compaction (falling back cleanly to full compaction if earlier history diverged).

### Schema

- `068_llm_call_metrics_cached_tokens`: adds nullable `cached_tokens INTEGER` to `llm_call_metrics`.
- `069_map_stage_history_window`: adds `history_window INTEGER NOT NULL DEFAULT 0` to `map_stages`.
- `070_user_settings_summarization_block_size`: adds `summarization_block_size INTEGER NOT NULL DEFAULT 0` to `user_settings`.

### Dependencies

- Bumped `litellm==1.100.4` → `litellm==1.110.2` and `pydantic==2.13.4` → `pydantic==2.14.4`; regenerated `requirements/main.txt`, `requirements/dev.txt`, and `requirements/docker.txt` with `--universal --generate-hashes --python-version 3.12 --upgrade`. `pip-audit` reports 0 known vulnerabilities. Transitive changes ride along with the LiteLLM bump, most notably `openai` `2.54.0` → `3.57.0` (a major version; GitInTheVan never imports `openai` directly — LiteLLM does), plus `pydantic-core`, and `httpx[http2]` extras (`h2`); `distro` was dropped.

### Behavior changes

- **Lorebook entry `position` is now validated on create and update.** Requests with a value outside `system_start`, `before_last_message`, `in_chat_system`, `user_tail` are rejected with `422`; previously any string was stored as-is and treated at runtime as a catch-all inserted before the last message. Importing a lorebook with an unrecognized position (for example SillyTavern's numeric `"2"`) now coerces the entry to `before_last_message` instead of storing the raw value. Entries already stored with other values keep their catch-all behavior at runtime, but saving such an entry now requires choosing one of the valid positions.

## [0.45.2] - 2026-11-21

Fixes provider model listing ("Fetch from provider") for Gemini and other LiteLLM endpoints, updates context-window recognition for Gemini 3/4, and hardens response-tag stripping against truncated replies.

### Fixed

- **"Fetch from provider" now works for Gemini and other LiteLLM provider endpoints.** `_list_models_litellm` in `app/routers/endpoints.py` previously called a nonexistent `litellm.alist_models` method (and sent a dummy `"model": "test"` completion probe beforehand), silently failing and falling back to `default_model`. It now calls `litellm.get_valid_models(check_provider_endpoint=True, ...)` in a worker thread (with fallback to `litellm.models_by_provider`) and strips provider/`models/` prefixes so newly released models appear directly in the picker.
- **Truncated tail response tags no longer leak on `max_tokens` cutoffs.** `strip_tags()` in `app/services/response_tags.py` now also strips unclosed registered tags cut off at the end of a reply (e.g. `<mud_move>E</m` or `<deed>partial...`), preventing partial hidden tag markup from reaching the client.
- **Gemini 3 and Gemini 4 context-window estimation.** `estimate_context_window()` in `app/services/budget.py` now recognizes `gemini-3*` and `gemini-4*` models as 1M-token windows instead of falling back to the 8,192-token default.

## [0.45.1] - 2026-11-21

Targeted fixes for map-turn hidden reply tags and macro name resolution, plus a reusable live end-to-end playtest harness.

### Fixed

- **Map turns now deliver hidden reply tags (`response_tags`) to Post-Navigator cantrips.** The map branch in `proxy.py` previously extracted and stripped registered response tags but left `run_post_navigator=False`, discarding the captured tags before any Post-Navigator cantrip could read `context.response_tags`. Map turns now run both `run_response_capture=True` and `run_post_navigator=True`, matching non-map turns.
- **Macro expansion (`{{user}}` / `{{char}}`) no longer substitutes `"User"` when no user name is known, and no longer treats `Persona:` trait lines as character names.** `resolve_macro_names()` in `app/services/macros.py` now leaves `user_name` empty (keeping `{{user}}` intact) when no explicit `X-User-Name` header, `<UserPersona>` block, or `User:` line is present, and restricts character-line matching to `Character:` / `Character Name:` so non-JanitorAI card lines like `Persona: shy` are never mistaken for `{{char}}`.

### Added

- **Live end-to-end playtest suite (`testing/live_playtest.py`).** Boots a throwaway GitInTheVan instance against an OpenAI-compatible local LLM server (such as `llama-swap`) and runs 8 full multi-turn roleplay scenarios covering chat continuity, store deletes, N6 `user_data_prefixes`, lorebooks (whole-word punctuation, `reserved_tokens`, dynamic lorebooks), hidden response tags (JSON & SSE streaming), macro expansion safety, hybrid verification + Navigator judge, 2-stage maps with final verification & Post-Navigator tag capture, tag groups + manual pipeline order, and the MUD Spatial World Engine.

### Behavior changes

- **Unknown `{{user}}` macros** are now left untouched instead of expanding to the literal fallback `"User"`, and bare `Persona:` lines in system prompts no longer resolve `{{char}}`.
- **Map turns** now execute active Post-Navigator cantrips on the map's final response (matching non-map requests) so registered `response_tags` captured from map outputs are delivered to cantrips.

## [0.45.0] - 2026-11-20

Context-budgeting fixed token reservations, opt-in cantrip `user_data` prefix scoping, and token-delta counters for both the single-run Cantrip Tester and Sequence Tester.

### Added

- **Fixed token reservation alongside weighted budget shares.** Cantrips, lorebooks, and skills now support an optional `reserved_tokens` setting (`0` = use weighted share, preserving existing behavior). Reserved resources receive their exact token share first, and the remaining injection budget is divided proportionally among weighted resources; if total reservations exceed the injection budget, reservations scale proportionally so total shares never exceed the cap. Lorebooks with `reserved_tokens > 0` enforce their allocated cap even when `budget_weight == 0`. A cantrip's `context.budget.detail_level` is now derived from its final share after remainder distribution (previously computed just before, so a share bumped across the 1500/4000-token thresholds by the remainder could report the lower detail level).
- **Opt-in `user_data` prefix scoping on cantrips (N6).** Cantrips now support an optional `user_data_prefixes` list (blank = all keys, preserving existing behavior). When configured (e.g. `["kok:"]`), only matching `user_data` keys are serialized and seeded into the Deno sandbox across pre-driver, Navigator, and driver-callable passes. Scoping is enforced on writes too: writes to and deletes of keys outside every configured prefix are dropped with a warning log line — a scoped cantrip cannot touch the rest of the store, by name or otherwise. New keys inside a prefix are legitimate writes.
- **Tester token-delta counters.** Both the single-run Cantrip Tester (`/api/cantrips/test`, `/api/cantrips/{id}/test`) and the multi-turn Sequence Tester (`/api/cantrips/test-sequence`) now return estimated `tokens_before`, `tokens_after`, and `token_delta` (plus `total_token_delta` on sequences), surfaced in the Cantrips UI as estimated values. The two testers measure different windows (the single-run tester counts card-field output and requested injections; the Sequence Tester measures real message mutation including strips/activations), so the same script can report different deltas in each.
- Cantrip, lorebook, and map export payloads now embed `reserved_tokens` (and cantrips `user_data_prefixes`), and the Skills form now exposes the existing `budget_weight` field. Exports carry the new fields into resource content hashes, so re-exporting an unchanged resource after upgrading produces a new content hash.

### Schema

- `066_budget_reserved_tokens`: adds `reserved_tokens INTEGER NOT NULL DEFAULT 0` to `cantrips`, `lorebooks`, and `skills`.
- `067_cantrip_user_data_prefixes`: adds `user_data_prefixes` (`TEXT DEFAULT '[]' NOT NULL` on SQLite/PostgreSQL; `TEXT NOT NULL` on MySQL — TEXT columns cannot carry a literal default on MySQL, existing rows backfill `''`, which parses as `[]`) to `cantrips`.

## [0.44.0] - 2026-11-20

Feature & hygiene release adding `{{user}}`/`{{char}}` macro expansion, hybrid regex pre-check verification, optional map final-output Navigator verification, and an honest Lorebook UI.

### Added

- **Macro expansion (`{{user}}` / `{{char}}`).** Request-side case-insensitive expansion runs before forwarding (after lorebooks, cantrips, and skills inject) so macros inside lorebook entries and `context.inject()` expand cleanly — on map requests too (the map branch returns before the non-map expansion site, so the map path carries its own expansion call and every stage sees expanded text). Names resolve from `X-User-Name` / `X-Char-Name` / `X-Character-Name` headers, persona tags, or `User:` / `Character:` lines (`Name:` is trusted only inside `<UserPersona>`, since card-style prompts use a bare `Name:` line for the character); unknown `{{char}}` tokens stay untouched, `<jslorebook>` blocks are skipped, multimodal messages are supported, and expansions appear in the Debug timeline (`macro_expansion`).
- **Hybrid verification (optional regex pre-check).** Verification rules now support an optional `regex_pattern` (validated on save and capped at 1024 characters — the pattern runs against every full reply — surfaced in the Verification UI with a `Regex` badge). Matching replies are rejected and logged to `VerificationLog` + Debug (`verification_regex_precheck`) before calling the Navigator LLM, avoiding unnecessary judge API calls.
- **Map final-output Navigator pass (per-map opt-in, default off).** Maps now have a `final_verification_enabled` toggle that runs active verification rules once on the map's final output (report-only, respects `<VERIFY:off>`, never re-runs the map, preserves rule-level judgments in Debug/Metrics). The pass logs under the client's `X-Conversation-Id` header like the main verification loop, and an internal failure of the pass itself returns the map's output unverified with a log line rather than failing the request — every stage has already been paid for by then.

### Changed

- **Honest Lorebook UI.** Removed the four inert lorebook position checkboxes (`run_pre_driver`, `run_driver_callable`, `run_pre_navigator`, `run_post_navigator`) from the Lorebooks Positions modal and stopped carrying the unused `character_limit` field in runtime lorebook entry dicts (database columns remain intact for backward compatibility).
- **Hygiene & dedup polish.** Applied the N6 `user_data` seeding skip to driver-callable tool execution (`driver_callable.py`, carrying the same unnamed-write propagation safety net as the cantrip passes); made `jslorebook._desanitize_content` comment-aware (`//` and `/* ... */`) so apostrophes in comments don't disrupt newline restoration; passed the admin script cap to `packs.py`'s `scan_file`; finished folding remaining inline lorebook entry-dict builders and token estimators in `proxy.py`, `pipeline_order.py`, and `map_pipeline.py` into `book_entries_to_dicts()` and `estimate_tokens()`; deduplicated `_resolve_proxy_override`; restricted `api.ts` `crud().export` to exportable resources; cleared `TagBadge`'s copy timer on destroy; and kept Admin's active update-chain badge polling across tab switches.

### Schema

- `064_map_final_verification`: adds `maps.final_verification_enabled` (`BOOLEAN NOT NULL DEFAULT FALSE`).
- `065_verification_regex_pattern`: adds `verification_rules.regex_pattern` (`TEXT NOT NULL DEFAULT ''`).

## [0.43.1] - 2026-11-20

### Fixed

- **Windows updater could delete its own database backup.** The keep-newest-10 backup prune in `update-windows.bat` sorted by file modification time, but Windows `copy` preserves the source database's timestamp and WAL mode leaves the main database file's timestamp stale — every backup could share one modification time, so the prune kept the oldest ten and deleted the backup the same run had just created. The prune now sorts by filename (which embeds the timestamp), so the newest ten backups — including the one just written — always survive.

## [0.43.0] - 2026-11-20

Internal architecture simplification, deduplication, and dead-code cleanup across backend and frontend, plus a performance improvement for cantrip `user_data` seeding. No schema migrations or breaking API changes.

### Changed

- **Core proxy modularized (`proxy.py`: 2,821 → 1,844 LOC).** Outbound LLM transport, SSE accumulation/conversion, response-text extraction, and the failover chain (now exposed as `forward_llm_chain()`) live in `app/services/upstream.py`. Response-side post-processing (post-driver cantrips, verification, response tags, post-navigator, memory handling, bypass decoding, debug capture, metrics) is unified in `app/services/response_pipeline.py` (`finalize_response()`), eliminating the four duplicated response tails while preserving full re-export compatibility from `proxy.py`. The shared `extract_response_text()` also hardens extraction: malformed upstream responses (empty `choices` lists, missing message objects) that previously surfaced as 500 errors now degrade to an empty response text.
- **Cantrip `user_data` seeding skips unused stores (perf).** Cantrips whose source code does not reference `user_data` no longer serialize and base64-embed the full `user_data` store into the Deno sandbox on every pass. A script that reaches the store without the literal name (introspection, runtime-built keys) still has its writes propagated, with a warning logged — the skip never silently drops writes.
- **Shared backend helpers.** Unified cantrip KV store persistence (`chat_data`, `user_data`, `cantrip_data`) behind generic dirty-key `_load_kv_store` / `_save_kv_store` helpers; centralized multimodal-safe message utilities in `app/services/messages.py`; added `lorebook.book_entries_to_dicts()`; standardized token estimation on `budget.estimate_tokens()`; consolidated `response_tags.process_response_capture()` into a single DB session; extracted `app/routers/_helpers.py` (`check_tag_unique`, `get_owned_or_404`) across five routers; simplified `app/routers/packs.py` model dispatch (`1,318 → 1,106 LOC`); and reduced `app/services/assistant/registry.py` (`2,379 → 2,149 LOC`) via a `_crud_tools` factory.
- **Frontend modularization (`Admin.svelte`: 1,184 → 59 LOC).** Decomposed `Admin.svelte` into seven tab components under `frontend/src/pages/admin/` (each tab loads its data on activation); added shared `<Modal>` and `<TagBadge>` components; unified FastAPI error parsing (`parseApiError`) between `api.ts` and `lib/sse.ts`; added a `crud()` factory in `api.ts` (`952 → 862 LOC`); and replaced raw `fetch()` calls in `Dashboard.svelte` and `TagGroups.svelte` with `api.ts` methods.

### Removed

- **Dead code cleanup.** Removed unused `frontend/src/pages/Users.svelte`, unused `api.ts` / `stores.ts` / `download.ts` exports and dead component state, six unused pre-Deno functions in `app/services/memory.py` (`~200 → 32 LOC`), and unreferenced helpers across `verification.py`, `prefill.py`, `bypass.py`, `driver_callable.py`, `llm_params.py`, `conversation.py`, `command_tags.py`, `deno_template.mjs`, `budget.py`, `debug_sandbox.py`, `ssl_manager.py`, `safety_scanner.py`, `git_sync.py`, `proxy.py`, and `map_pipeline.py`.

## [0.42.1] - 2026-11-20

Stability, security, and UI bug-fix batch following the 0.42.0 release.

### Fixed

- **SQLite `database is locked` deadlock on cantrip and lorebook entry updates.** Saving a cantrip or lorebook entry that triggered any safety-scanner finding (including the 50,000-character warning) deadlocked SQLite when `snapshots.capture()` autoflushed before `log_scan_findings()` opened a second session. Validation, sanitization, and scanning now complete before snapshot capture, and the scanner's large-content warning respects the admin-configured script size cap.
- **Lorebook budget cap and `budget_weight` UI.** Lorebook matching now sorts matched entries by `insertion_order` before applying budget truncation, books with `budget_weight <= 0` are exempt from budget capping, `budget_weight` is now editable on the Lorebooks page, and `allocate_budget` no longer dumps 100% of the injection budget onto a single zero-weight resource. Books with "Run pre-Driver" disabled now count toward budget allocation, matching what actually injects (the injection path never filtered on that flag).
- **Lorebook whole-word matching with punctuation keys.** Word-boundary matching now uses `(?<!\w)...(?!\w)` instead of `\b` so punctuation-bearing keywords (such as `Bram,`, `C++`, or `@user`) continue to match when whole-word mode is enabled.
- **Manual pipeline order no longer wipes injections on card edits.** `run_pre_forward_ordered` now applies character-field edits to the live post-loop `messages` list instead of the stale pre-loop copy.
- **Failover auth and parameter isolation.** `_forward_with_failover` now updates/strips the `Authorization` header per candidate for raw HTTP endpoints and merges candidate overrides against the pure user-settings parameter layer instead of leaking Candidate 0's endpoint/model parameters.
- **Streaming, driver-callable, and `<MEMORY:off>` parity.** Streaming responses now run `apply_bypass_decode`, strip registered response tags even when `streaming_post_processing` is disabled, save debug traces on non-200 responses, and forward `simulated_streaming_speed` / `gitv_status`. `<MEMORY:off>` now strips `<memstore>` tags, keeps pending OOC notices, records the conversation anchor, and is respected across streaming, driver-callable, and map paths. Driver-callable loops preserve upstream non-200 HTTP statuses, pass `configured` LiteLLM parameters, and enforce Rule 19 activation filtering.
- **Map pipeline reliability.** Stage verification retries now regenerate the stage output with violation feedback instead of re-judging unchanged content (regenerated output now appears in the Debug timeline as its own `map_stage_regenerated` capture); skipping all stages via `condition_json` no longer raises `UnboundLocalError`; the wasted post-map scenario summarization call was removed; non-200 stage statuses propagate cleanly, and a failed map stage now returns the upstream error as JSON even when the client asked for streaming instead of a malformed SSE stream; empty `choices: []` stage responses no longer crash the map pipeline; and stage lorebooks respect `word_boundary_keys`.
- **Cantrip store & memory persistence.** `chat_data`, `user_data`, and `cantrip_data` savers now perform dirty-key writeback instead of rewriting unchanged keys (preventing concurrent lost updates). `context.memory.delete(key)` now persists, Navigator-position cantrips seed and save `context.memory`, replay runs no longer write memories to the database, and `context.response.content = ""` is preserved.
- **Dynamic lorebooks.** Cross-conversation dynamic books seeded as writable can now be written via `context.lorebook.get(name)`; empty `conversation_id` no longer leaks cross-conversation books; same-batch multi-book creates and upsert-then-delete / add-delete-add sequences no longer collide or inject deleted entries; and `add()` matches existing entries by exact case-sensitive name only (removing the key-fallback clobber), with the RAG Executor template aligned to match.
- **Verification, summarization, and supporting services.** Verification's `"rewrite"` resubmission strategy now shows the violating draft instead of duplicating the previous turn's reply; empty `choices: []` responses no longer crash `verification.py` or `summarization.py`; degraded summarization no longer poisons the summary cache with a new `boundary_hash`; `scenario_summarizer.py` honors `api_base_path` and records endpoint metrics; `passenger.py` measures latency per attempt; `llm_params.py` normalizes booleans/floats against `options`; `routing.py` honors `user_settings.default_endpoint_id`; `skills.py` handles multimodal messages and uses a `ContextVar` instead of a shared `_last_loaded` dict; `jslorebook.py` preserves escaped `\n`/`\t` inside JS string literals; `response_tags.py` strips empty registered tags; `conversation.py` handles concurrent `record_post_hash` races; and `sequence_tester.py` passes `user_name`, runs tag-group resolution / prompt strips, and clears per-turn keys.
- **HTTP redirect listener task leak.** `_redirect_handler` in `app/main.py` now calls `writer.close()` before `await writer.wait_closed()`, eliminating lingering pending tasks on shutdown.
- **Security & router correctness.** SQLite backup restore removes stale `-wal`/`-shm` files before/after copying and MySQL backups pass credentials via `MYSQL_PWD`; pack installs log scan findings, enforce `max_map_stages`, gate non-map critical findings unless overridden, sanitize zip/header slugs, run `git_sync` in a worker thread with branch + token scrubbing, and enforce ownership + snapshots on toggle/uninstall; clearing a cantrip or lorebook tag to `""` no longer returns `409 Conflict`; Admin Audit Logs now show all users' logs with an accurate total; `storage.py`, `settings.py`, and `assistant/selfcheck.py` enforce resource ownership; `assistant/registry.py` strips `api_key` on `create_endpoint`; `assistant/loop.py` re-checks tool permissions on resume and cleans up locks; `sanitization.scan_urls` matches parsed hostnames instead of arbitrary substrings; `schema_repair.py` emits SQL booleans cleanly; `map_transfer.py` captures snapshots before overwrite and defaults imported cantrips to `run_driver_callable=False`; and user deletion cascades across all user-owned tables. Admin Audit Logs now show all users' logs with per-row user attribution and an accurate total. Metrics rows for lorebook-activation deltas are recorded in tokens (the column's actual unit), zero-removal prompt strips are no longer recorded as empty rows, and the verification retry flag no longer sticks to post-verification metrics rows.
- **Frontend & API fixes.** Fixed the 401 redirect loop (`isAuthenticated` / `isAdmin` reset on 401), moved misplaced `History`/`Export` buttons from Memories to Memory Rules, fixed Lorebook Manual JSON mode to replace rather than duplicate entries, added `data-entry-id` deep-link targets and `markdown` syntax mode, fixed Dashboard's "Override model" checkbox double-toggle, added `type="button"` to Cancel buttons across 7 pages so Cancel never submits forms, fixed clearing `Default Map` in Settings and synced assistant `context_tokens` min (`4000`), added `map` to `getResourceForSnapshot` for snapshot diffs, fixed `TagEditModal` reopen after Cancel, kept the initial admin setup API key visible until dismissed, cleared `Verification.svelte`'s polling interval on unmount and wired the Forbidden Words `is_regex` toggle, debounced `StorageRows` search with offset reset, and fixed `Compare.svelte` diff counts, `ModelSelect` resync, `Admin` banner refresh / step numbering, and `App.svelte` logout state reset.

### Behavior changes

- **Dynamic lorebook `add()` matches by exact name only** (case-sensitive) and no longer falls back to matching another entry's `keys` list. `update()` and `delete()` continue to support key lookup.
- **Imported map cantrips** that omit `run_driver_callable` now default to `False` (matching the Cantrip model) instead of `True`.
- **Non-map pack installs** with critical safety-scanner findings now return `422` unless explicitly submitted with `override_scan=True` (map packs continue to install disabled with per-object scan reports).
- **Lorebooks with `budget_weight <= 0`** are now exempt from per-book budget truncation.

## [0.42.0] - 2026-11-20

The KoK bug-fix batch: every verified issue from the 0.41.1 known-issues
list, plus two opt-in features. **This release changes some behavior on
purpose** — each change is listed under "Behavior changes" below, even
where it corrects a previous bug.

### Fixed

- **Tag groups activate from their copied tag.** A group whose tag
  collides with a resource-type prefix (`taggroup-kok`, `lore-kok`,
  `kok-lore-set`) could never activate: the tag parser strips the prefix
  and the resolver matched only the stripped name. The raw embedded
  string now identifies the group as well.
- **Store deletes persist.** `context.chat_data` / `user_data` /
  `cantrip_data` `.delete(key)` used to remove the key for the current
  run only; the save step was upsert-only, so the key resurfaced on the
  next request. Deleted keys are now transported and their rows removed.
  A key deleted then re-set in the same run keeps its new value.
- **`<MEMORY:off>` no longer orphans the conversation.** On
  non-streaming requests it also skipped recording the conversation for
  matching, so the next request started a new chat. Identity recording
  is decoupled from memory extraction.
- **The Pre-Navigator debug capture showed identical before/after text**
  even when cantrips changed the reply — both snapshots were read after
  the overwrite. Capture order fixed; both Navigator captures also store
  the full text now instead of cutting at 500 characters.
- **Navigator-position cantrip runs appear in the Debug trace** (and run
  comparison) with their console output, instead of only at debug log
  level.
- **Over the per-run debug size cap, snapshots shed progressively**
  (largest stage first, re-checking after each) instead of dropping
  every stage's snapshots at once.
- **Dynamic lorebooks:** an entry that is keyword-matched and updated in
  the same turn no longer injects twice (the rewrite serves from the
  next turn's main pass); an `add` that overwrites an existing entry now
  leaves a pre-edit snapshot in History; and a `delete` sees an entry
  added earlier in the same run instead of refusing while the add lands.
- **Context budgeting is honest:** only skills and samples attached to
  the endpoint in use count toward the share split (previously every
  owned skill diluted the shares), and the budget is computed before
  anything is injected, with each lorebook's matched entries stopping at
  its share (the cap existed but was never applied).

### Added

- **Tag groups: "Activate members directly"** (opt-in per group, default
  off). When the group fires, every member runs regardless of its own
  tag or Active flag — the way to reach members with no tag of their
  own. The group editor lists untagged members so the default
  (shortcut) mode's limit is visible.
- **Lorebooks: "Whole-word keywords only"** (opt-in per book, default
  off). Keywords match on word boundaries instead of anywhere inside a
  word — "Rook" stops firing on "rookie". Punctuation-suffix workaround
  keys (`Crow,`, `Crow.`) can be retired on books that enable it.

### Behavior changes

Corrective or opt-in, listed so every behavior change is visible:

- Colliding-tag groups (`taggroup-*`, `lore-*`, `map-*`… prefixes, at
  the start or middle of the tag) that silently never fired **now fire**
  when tagged.
- `add({name: "tavern"})` on a dynamic lorebook **no longer overwrites**
  an entry named `Tavern` — name matching is case-sensitive, so a new
  entry is created instead. (The keys fallback still folds case.)
- With budgeting enabled, lorebook entries beyond a book's share **stop
  matching** (previously every matching entry injected unbounded), and
  shares grow for users owning unattached skills/samples.
- Debug rows can be larger: Navigator captures are no longer cut to 500
  characters, and navigator runs now write trace records. The admin
  per-run size cap still bounds traces.
- A same-turn dynamic-lorebook update of an entry the main pass already
  injected no longer double-injects; the new content arrives next turn.

### Schema

- Migration 062: `tag_groups.activate_members` (additive, default off).
- Migration 063: `lorebooks.word_boundary_keys` (additive, default off).

## [0.41.1] - 2026-11-19

User guide restructured; long-standing frontend type errors fixed.

### Changed

- **User guide reorganized** to follow the app's sidebar order instead of
  the release order sections accreted in. The Pre-Forward Order
  documentation moved to the Settings section (where the card lives);
  Dynamic Lorebooks and jslorebook scripts moved to the Lorebooks
  section; the hand-numbered table of contents now links alias anchors,
  so future sections can be inserted without renumbering anything; the
  duplicated environment-variable table was consolidated into the Admin
  reference; release-version tags were removed from headings; and a
  duplicated line in the HTTPS certificate instructions was fixed.
- **Frontend type errors fixed** (svelte-check reports 0 errors, down
  from 2): `CodeEditor` accepts an `id` prop so the Maps stage editor's
  label actually associates with the editor, and a closure-narrowing
  `string | null` error in the lorebook entry form was fixed by capturing
  the entry id before the callback.

### Known issues — planned for 0.42.0

This release is documentation and type fixes only. The following
reported issues are verified in the code, not yet fixed, and planned for
0.42.0:

- **Tag groups** do not activate when the group's tag begins with (or
  contains) a resource-type prefix such as `taggroup-`, `lore-` or
  `cantrip-`. A group member whose own tag is blank also never activates
  through its group, even when the group is Active. Workaround until
  fixed: give group tags a prefix-free name and give every member its
  own tag.
- **`context.chat_data` / `user_data` / `cantrip_data` `.delete(key)`**
  removes the key for the current run only; it reappears on the next
  request. Workaround: `set(key, null)`, or delete the row on the
  Storage page.
- **`<MEMORY:off>`** on a non-streaming request also skips recording the
  conversation for matching, so the next request starts a new chat.
- **Debug**: the Pre-Navigator capture shows identical before/after text
  even when cantrips changed the reply; over the per-run size cap every
  stage snapshot is dropped at once rather than progressively;
  Navigator-position console output appears only at debug log level; and
  Navigator captures are cut to 500 characters.
- **Lorebook keywords match inside words** — "Rook" fires on "rookie",
  "Crow" on "crowd".
- **Dynamic lorebooks**: an entry that is both keyword-matched and
  updated in the same turn injects twice; an `add` that overwrites an
  existing entry is not always undoable from History; and a `delete`
  cannot see an entry added earlier in the same run.
- **Context budgeting** counts every skill and writing sample you own
  (not only the ones attached to the endpoint in use), and lorebook text
  is injected before the budget is computed.

One report — a Windows "cannot reuse already awaited coroutine" log line
— was investigated against this codebase and could not originate from
it; if you see it, please report the exact log line and version.

## [0.41.0] - 2026-11-19

Pipeline ordering: drag cantrips and lorebooks into one exact interleaved
pre-forward order, plus the prompt-strip cantrip output it enables.

### Added

- **Pre-Forward Order (Settings → Pre-Forward Order).** By default the
  pipeline runs all lorebook injections, then all pre-Driver cantrips.
  Manual ordering replaces that window with a dragged list — Cantrip 1,
  Lorebook 1, Lorebook 2, Cantrip 2, any interleaving. Each step's outputs
  land before the next step runs, so a lorebook keyword-matches against
  the text an earlier cantrip stripped or injected. Off/empty is
  byte-identical to today's behavior. The list orders, it never activates
  (rule 19: a listed resource still needs its tag or Active flag);
  unlisted-but-activating resources run after the list in their default
  order, so nothing is silently dropped and new resources self-append.
  `inject_after_cantrips` is ignored in manual mode — position is the
  truth. Non-map requests only; map stages keep their own attachment
  order. Cantrips execute through the same per-cantrip step code as the
  default pass (extracted, not duplicated), and lorebook activation runs
  through the same loader as the default injection pass.
- **`context.strip(pattern, scope)` — the missing prompt-rewrite output.**
  Cantrips could add prompt text (`context.inject`) but never remove it;
  the slot-1 "strip the platform's system note" cantrip was impossible.
  Strips are collected like inject() requests and applied host-side at
  the cantrip's step in manual order (or right after the pre-Driver pass
  by default, before deferred lorebook entries match). Scope `all`
  (default) / `system` / `messages`; caps mirror response strip patterns
  (20 per request, 256 chars each); a pattern that does not compile
  degrades to skipped-with-capture. Every applied strip is debug-captured
  (scope, chars removed) and recorded as a negative prompt-object delta.
  Strips deliberately never touch the conversation-hash anchor — the same
  request strips the same bytes every turn, so conversation continuity is
  unaffected (pinned by test).
- **Prompt Janitor template** (ships disabled): the worked example of the
  above — strips configurable regex patterns from the prompt before later
  steps see them. Its pattern list lives in the cantrip's data (Storage →
  Cantrip Data → Prompt Janitor, key `strip_patterns`), editable at
  runtime with no reinstall; drag it to the first slot in Pre-Forward
  Order and lorebooks match the cleaned prompt.

## [0.40.0] - 2026-11-19

Tooling package: the multi-turn Sequence Tester and a Storage browser
over the cantrip persistent stores.

### Added

- **Sequence Tester (Cantrips → Sequence Tester).** A script of turns —
  each a user message plus a canned model reply — driven through the
  *real* cantrip passes with store state chained turn-to-turn entirely in
  memory: ladders, clocks and chains (the "thirty in-world days" case)
  are testable with zero LLM calls and zero persistence. Every turn runs
  the proxy's own order (tag/command/jslorebook strip → pre-Driver →
  pre-Navigator → response-tag capture → post-Navigator), so tag
  activation (`<#...#>` in script messages), card-field splicing,
  `context.chat.turn_index`, `context.request.is_regenerate` and
  same-turn `context.response_tags` all behave exactly as live. State
  threads through the three stores (`chat_data`, `user_data`,
  `cantrip_data`) via a new `store_seeds` mechanism on the pass functions
  — no rows are written to or read from the database, Passenger calls are
  sandbox-flagged, and dynamic-lorebook ops drop. Per-turn results show
  every cantrip considered (triggered or not, with reason), extracted
  response tags, the client-visible reply and store snapshots. Caps: 50
  turns, 64 KB per message/reply, a 600 s total wall-clock budget that
  returns partial results with `stopped_at_turn` rather than erroring.
  Scope (deliberate, shape-1 decision): maps/stages, verification and the
  driver-callable tool loop are not exercised — the tester runs the
  cantrip passes, not the forward path.
- **Storage browser (new Storage page).** CRUD over the three persistent
  stores that previously had no API at all: chat data grouped by
  conversation, per-cantrip data, and global user data. Search,
  pagination, inline JSON-validated editing (values must parse — every
  stored value is JSON by construction), delete, copy a row or a whole
  conversation to another conversation (existing keys skipped and
  reported), clear a conversation, and export/import as JSON bundles
  (upsert-only import with per-row refusal reporting). Writes are content
  writes: size-checked against the admin memory-rule cap with a hard
  60 000-char ceiling (inside every dialect's TEXT bound) and run through
  the sanitizer. Export filenames are allow-listed — quotes and emoji in
  a conversation id cannot break the download header. All routes are
  owner-scoped; another user's row is a 404, never visible.

## [0.39.0] - 2026-11-19

Package 3 — Response Capture & Data Access: response tags, script
activation, prompt injections, strip patterns, swipe-aware request facts.

### Added

- **Response tags (no more one-turn wait).** A cantrip registers tag names
  (Cantrips editor → *Response Tags*, or the API's `response_tags` list);
  GitV extracts those tags from the model's **final** reply, strips them
  before the client, and delivers the contents to post-Navigator scripts
  **the same turn** via `context.response_tags` — the hidden-link format
  the World Ledger needed (and its no-apostrophes rule) retire. Both
  grammars mirror memstore (`<deed>...</deed>` and `<deed value="..."/>`),
  matching is case-insensitive, names are lowercase `[a-z0-9_-]{1,32}` and
  unique per user (409 on collision, 422 on invalid/reserved names).
  Ownership drives both sides: a tag nobody registered passes through to
  the client untouched. Extraction runs on all four authenticated paths
  after verification — rejected drafts are never seen — with a
  `response_tags` Debug capture and per-name Metrics rows. The registry
  ignores activation state deliberately: a disabled ledger still wants its
  tags out of the visible reply.
- **`context.activate(name)`** — a cantrip turns one of the user's
  existing lorebooks on for the current request only, regardless of the
  book's Active flag or tag. A new **union activation source** (the
  sixth): proximity-shaped like a tag, only ever adds, request-scoped,
  nothing persists. Entries are keyword-matched (honoring the book's scan
  depth) with full provenance and injected this turn; a missing name
  degrades to a Debug note. Documented in the Activation Hierarchy and
  covered by `tests/test_activation_hierarchy.py`.
- **`context.inject(text, position)`** — prompt text at
  `system_start`, `before_last_message`, or the new **`in_chat_system`**
  (its own system message at the very end of the prompt). Bounded: 20 per
  request, 32k chars each, 64k total; refusals drop the single injection,
  never the request. `INJECTION_POSITIONS` gained the third value —
  lorebook entries and dynamic books can use it too.
- **Response strip patterns** (Settings → *Response Cleanup*): regexes
  applied to every final reply at the same point as response tags — pure
  cleanup for site footers and artifacts. Max 20 patterns, 256 chars each,
  validated on write (422 on a non-compiling pattern); nothing is captured
  or stored. Patterns are deliberately exempt from the prose sanitizer —
  they are code-like, like cantrip code under rule 18.
- **Swipe-aware request facts:** `context.request.id` (stable per request),
  `context.request.is_regenerate` (true when this request repeats the
  previous one's message count and trailing user message — what a swipe
  regeneration looks like), and `role` on every
  `context.chat.last_messages` entry. The heuristic's fingerprint lives on
  the turn-counter table; sandbox and replay read the flag but never write
  it.

### Migration

One additive migration (`060_package3_response_capture`) adds
`cantrips.response_tags`, `user_settings.response_strip_patterns` and
`conversation_turn_counters.last_request_fingerprint`. All three default
empty; existing installs see zero behavior change until a cantrip opts in.
Upgrade-path tested with a vacuity check; the MySQL columns are nullable
per the 055/059 TEXT-default precedent.

## [0.38.0] - 2026-11-19

Phase 20b — the passenger-driven RAG half of Dynamic Lorebooks.

### Added

- **Dynamic Lorebook RAG Executor template** (Cantrips → Templates), the
  companion to the Dynamic Lorebook Creator: as a chat runs long and raw
  notes pile up, the Executor condenses the chat's dynamic lorebook with
  one Passenger call — merging duplicate entries, tightening wording,
  sharpening keywords — and writes the consolidated entries back through
  `context.lorebook`. The lorebook engine keeps injecting as usual; the
  template only maintains the book (it deliberately injects nothing
  itself). This completes Phase 20 as refreshed: 20a shipped in 0.37.0,
  and the compliance half of 20b (every Passenger call through the
  unified transport, parameter layers and `record_llm_call`) already
  shipped inside Phase 17 (0.36.0).
- **Bounded by design:** the condense pass fires only when the book has
  grown by 800+ characters since the last successful pass (roughly one
  extra LLM call every few turns, never one per response), sends at most
  12 entries, and needs Passenger enabled plus a `tool_use`-tagged
  endpoint. When Passenger is off, or a call fails or returns unparseable
  text, nothing happens that turn — and a *failed* pass does not advance
  the growth throttle, so the next qualifying turn retries. All
  thresholds are constants at the top of the template's code, editable
  after install.
- Writes ride the existing guards (size limits, sanitizer, safety
  scanner), the 50-ops-per-request cap, sandbox/replay isolation, and the
  rule-22 Passenger call budget. Deletes happen only for entries the
  model explicitly names in a `replaces` list — nothing is ever dropped
  silently, and the consolidated book stays inspectable and undoable from
  the Lorebooks page like any other.

No database changes; existing installs need no migration step for this
release.

### Fixed

- **`deploy-windows.bat` probed a hard-coded port 8000 for its
  already-running check, ignoring `GITV_PORT` from `.env`.** A custom-port
  install was checked against a port it never binds, and anything else
  occupying 8000 — another service, or a second GitInTheVan on its default
  port — made a fresh deploy print the "port already in use" warning and
  exit without starting the server (exit code 0, so scripts and the test
  harness saw success). The probe now resolves the configured port from
  `.env` and checks the port the server will actually bind. Found by the
  cross-platform harness with a live instance holding 8000; pinned by a
  static guard in `tests/test_dependency_pinning.py`. Existing installs are
  unaffected until they next run the deploy script.

## [0.37.1] - 2026-11-19

### Fixed

- **The Windows auto-update script aborted at [4/6] on every run since
  0.20.0.** `update-windows.bat` sets `GITV_REQ` inside one parenthesised
  `if exist` block but read it back in percent form — and cmd expands
  `%VAR%` for the whole block at *parse* time, before the `set` runs. The
  dependency-lockfile existence check therefore tested an empty string,
  failed, and exited: every unattended Windows update ended at "ERROR: not
  found" with the maintenance page left holding the port. Fresh installs
  were unaffected (deploy-windows.bat's copy of the same lines sits at top
  level, outside any block), which is why the harness never caught it.
  Found by running the real update path against a real install. All
  post-set uses now use delayed expansion (`!GITV_REQ!`), and a static guard
  in `tests/test_dependency_pinning.py` pins the pattern. macOS and Linux
  update scripts are unaffected (no parse-time expansion in sh).
  If your Windows install has been stuck on an old version, this is why:
  update to 0.37.1 manually once (download the release zip over your
  install), and in-app updates work again from there.

## [0.37.0] - 2026-11-18

Phase 20 — Dynamic Lorebooks: scripts create and edit lorebooks at runtime.

### Added

- **`context.lorebook` — the dynamic lorebook API.** Cantrips (and
  `<jslorebook>` scripts) create conversation-scoped lorebooks at runtime:
  `context.lorebook.create({name, description, tag})` / `get(name)` return a
  book handle with `add`, `update`, `delete`, `entries()` and `search()`.
  `create` is get-or-create (scripts run every turn; a re-run reuses its
  book), and `add` upserts by name — a re-mentioned fact replaces its entry
  instead of duplicating it. Entries written this turn are injected this
  turn (same-turn injection, mechanism B), and every turn after via the
  conversation binding — the same fifth activation source as lexicon books,
  so a script-created book injects in its own chat and in no other.
  `create({tag})` instead creates a **cross-conversation** book: unbound,
  inactive, activated wherever its own `<#lore-tag#>` appears (rule 19
  source 3).
- **Guarded writes (rule 18).** Every op runs the same guards as the
  lorebook editor and the lexicon compiler — sanitize, aggregate size limit,
  safety scan — and a critical scan finding or an oversize entry **refuses
  that op** with an audit line and a Debug capture; the request itself never
  fails. Updates and deletes snapshot first (Phase 25 undo works on dynamic
  books). A per-request cap of 50 ops (sandbox and host halves) bounds a
  runaway script. Sandbox and replay runs drop all ops.
- **Read access to static books: `lorebook_reads`.** A cantrip config field
  (editor: "Lorebook Reads", comma-separated names) seeds named static
  lorebooks read-only into the sandbox — `context.lorebook.get(name)` then
  serves `entries()`/`search()` against them. Seeded size is capped per book
  by the admin lorebook size limit (oversize books truncate from the end,
  noted in the Debug timeline). The chat's own dynamic books and its lexicon
  book are always seeded.
- **`<jslorebook>` scripts now execute** (previously extracted and stripped
  for prompt hygiene only). They run sandboxed at their detected position
  (`<pre-user>`/`<post-llm>` comments) through the cantrip machinery, with
  `context.lorebook` available — the JanitorAI-compat route to dynamic
  lorebooks. Same guards, same isolation, one `jslorebook_execution` Debug
  capture.
- **Dynamic Lorebook Creator template** (Cantrips → Templates): files
  `<memstore key="name">content</memstore>` tags from the response into the
  chat's dynamic book as keyword-triggered entries, and strips the tags from
  the visible reply. Template installs now honor position flags (this one
  runs pre-Navigator).
- **Debug + metrics**: three new timeline stages (`lorebook_seeding`,
  `dynamic_lorebook_ops`, `dynamic_lorebook_injection`, plus
  `map_stage_dynamic_lorebook` inside maps), per-entry prompt metrics with
  real lorebook/entry provenance for dynamic entries, and cantrip records
  carry their lorebook ops. Dynamic books are ordinary lorebooks: they
  appear in the Lorebooks page, are snapshot-undoable, and export normally.

### Migration

- **059_phase20_dynamic_lorebooks** (additive): creates the
  `conversation_dynamic_lorebooks` companion table (script-created books are
  multi-book-per-conversation, which the lexicon binding table's one-book
  constraint cannot hold) and adds `cantrips.lorebook_reads` (JSON name
  list). On MySQL the column is nullable — stock MySQL rejects literal TEXT
  defaults — and both NULL and malformed values read as "none configured".
- Existing installs gain the two schema objects with **zero behavior change
  until a script opts in**: nothing seeds, nothing injects, no cantrip
  changes.
- Existing lexicon lorebooks and their bindings are untouched and keep
  working unchanged.
- The original plan's `__dynamic_lorebook_{name}` chat_data keys are **not
  migrated** — that storage mechanism never shipped, so there is no data to
  carry over.

### Fixed

- **Post-driver cantrips lost four body keys on the non-map path** (both
  Navigator passes): the `_gitv_`-stripped body copy dropped
  `_gitv_chat_id` (header-less clients' response-side `chat_data` writes —
  the exact thing 0.33.0 claimed to fix), the sandbox/replay isolation
  flags (a sandboxed response-side cantrip wrote live `user_data`), the
  shared Passenger handler (response-side positions never had Passenger),
  and the metrics/debug accumulator (their cantrip records and prompt
  deltas were silently discarded). Both call sites now pass the full body.

## [0.36.0] - 2026-11-18

Phase 17 — Passenger: scripted LLM calls.

> **Headline change: Passenger's built-in disabled/failure fallback is gone.**
> The original design injected an `<ADDITIONAL INSTRUCTIONS>` block and
> stripped it before the next LLM stage when Passenger was off or a call
> failed. Nothing is injected or stripped now, on any path. Before: a failed
> call silently altered the prompt. After: `context.passenger.enabled` tells
> the script whether calling is possible (`false` → `call()` returns `null`
> with zero protocol traffic) and the script decides its own fallback. No
> shipped script can depend on the old behavior (Phase 17 never shipped
> before); the note stands because the original design was published.

### Added

- **`context.passenger.call()` — the sanctioned LLM egress from cantrips.**
  A script calls `await context.passenger.call({tag, instructions, context,
  model})`; the host resolves an endpoint chain, holds the credentials, and
  returns the generated text (or `null` on any failure — disabled, no
  endpoint, all candidates failed, over cap, oversized payload, timeout,
  empty output). Every failure mode forwards the request untouched. Top-level
  `await` now works in cantrips (async wrapper; synchronous scripts
  unaffected), and the syntax validator parses the same wrapper so errors
  surface at write time. Protocol: sentinel-framed JSON lines on
  stderr/stdin with id-matched replies — Deno diagnostics can never be
  mistaken for protocol traffic.
- **Phase 24 transport everywhere**: every Passenger call goes through
  `_do_forward` over a failover chain (any status ≠ 200 or exception advances
  to the next candidate), provider/LiteLLM endpoints work, and parameters
  re-resolve **per attempt** — user Passenger layer (new
  `passenger_parameters_json`, rule 20) → endpoint layer → per-model layer,
  with `stream: false` owned by the pipeline.
- **Rule-22 budgets**: per-request call cap = `min(admin
  max_passenger_calls_per_request`, user `passenger_call_budget` when set)`,
  one budget shared by every cantrip at every position including each map
  stage — the cap is what stops stage-bound cantrips from multiplying side
  call cost N+1 times. The effective cap is shown next to the user's budget
  field. Per-call timeout is admin-set (`passenger_timeout_seconds`, 60s
  default); the cantrip process watchdog extends to
  `timeout_ms + cap × timeout + slack` so a default 5s cantrip is not killed
  mid-call.
- **Instrumentation (rules 16, 30)**: `passenger` is the seventh LLM purpose
  (`PURPOSE_PASSENGER`); every attempt records a metrics row (failover index,
  per-map-stage attribution via `stage_index`) and the Debug timeline gains
  `passenger_call_N` / `passenger_result_N` / `passenger_error_N` captures on
  every path. Injection-flag auditing applies to call payloads (same
  flag-only treatment as lorebook injections).
- **Settings & Admin UI**: Settings → *Passenger (Scripted LLM Calls)*
  (enable toggle, call budget with visible clamp, parameter editor) and
  Admin → Global Caps (kill switch, call cap, timeout).
- **Cantrip Tester support**: the Tester runs Passenger against the user's
  real gates and endpoints on a sandbox-marked body — test calls are recorded
  but excluded from default aggregates. Auto-install smoke runs stay
  Passenger-off by design (no LLM side effects during install).
- **Metrics page**: `lexicon` and `passenger` purpose labels added (the
  lexicon label was missing since 0.32.0).

### Migration

058 adds three `user_settings` and three `admin_settings` columns
(dialect-aware; PostgreSQL boolean defaults as TRUE). Both gates default on
— installing a cantrip is the opt-in. Upgrade-path test with vacuity check
included; `user_settings` is on the proxy hot path.

### Documentation

- User guide: Passenger section with the call API and semantics (Settings
  card captured 2026-11-18), the three admin caps documented under Global
  Caps (captured 2026-11-18), and the Cantrip Context API section updated
  for `context.passenger` and top-level `await`.

### Fixed

- **Chat continuity broke whenever an injection landed in the hash window
  (since 0.33.0).** The conversation post-hash anchor was captured *after*
  lorebook injection and cantrips — messages the client never stores — so a
  lorebook entry at `before_last_message` (or writing samples) inside the
  4-message hash window made every following request resolve as a brand-new
  conversation: `chat_data`, memories and summaries silently lost each turn.
  The anchor is now captured from the pre-injection message list, exactly
  what `resolve_conversation` hashes from the client's raw history. E2E
  regression test included (memory written in turn 1 must surface in turn 2
  while a tail-position entry injects); mutation-verified.
- **Non-ASCII cantrip code and stored data were mojibake.** The runner
  template decoded its base64 payloads with `atob()` alone, which yields a
  Latin-1 byte string — every multi-byte UTF-8 character corrupted. Curly
  quotes and em-dashes in cantrip code (common LLM-authored punctuation)
  were the everyday hit; emoji and accents in `chat_data` likewise. All five
  payloads now decode through `TextDecoder`. Round-trip test included;
  mutation-verified.
- Cantrip execution no longer risks hanging on inherited stdin: the reply
  reader only exists when Passenger is enabled for the run, and the template
  closes stdin when user code completes so the process can always exit.

## [0.35.0] - 2026-11-18

Lorebook & Chat Context bundle — the second feature-request batch (evaluation
addendum in the project planning docs), three requests in one release.

### Added

- **Lorebooks can inject after cantrips** (`inject_after_cantrips`, in the
  Pipeline Positions editor). Cantrips read the message list through
  `context.chat.last_messages` before it reaches the model; with this on, the
  book's entries are injected *after* the cantrip pass — they still reach the
  model in the same request, but cantrips cannot read them. Entries with
  spoilers or mechanics scripts should not see are the use case. The deferred
  injection runs before conversation summarization and before map stage
  snapshots, applies to map stage attachments the same way, and is
  debug-captured as *Lorebook Injection (Post-Cantrip)*. Per-install setting:
  map exports and packs do not carry it (matching every other book-level
  setting). Budget-neutral; ordering only, not activation.
- **Lorebooks can scan only the newest N messages** (`scan_depth`, off by
  default, pre-fills 10). Keyword matching for the book runs against the
  newest N messages only — a keyword mentioned in ancient history no longer
  triggers the entry, and long chats stop paying a full-history regex scan
  per key per request. Constant entries always apply. Matching is now
  per-book (was one flattened pass); cross-book ordering by insertion order
  is unchanged.
- **`context.chat.turn_index`** — a monotonic per-conversation request
  counter. `message_count` is `len(messages)` of the client request and stops
  growing the moment the client trims history; `turn_index` counts client
  requests and only ever goes up: one per request, never during internal
  rounds (verification retries, driver-callable loops, map stages), held
  still during replays, per-fork in sandboxes. Read-only server-side state
  (new `conversation_turn_counters` table, migration 057) keyed by the
  Phase-29 conversation identity — the same id lexicon bindings use.
  Supersedes the "request turn id" half of the old swipe-awareness cheap
  slice in the feature-request roadmap.

### Migration

057 adds the two lorebook columns and creates
`conversation_turn_counters`. Backward-compatible and additive; upgrade-path
test with vacuity check included, and the lorebook hot-path query is
exercised against an upgraded database.

### Documentation

- User guide: both lorebook options documented with a screenshot of the
  Positions editor (captured 2026-11-18), and `context.chat.turn_index`
  added to the Cantrip Context API section with its semantics.

## [0.34.0] - 2026-11-18

Security review (dependency wave 2). Every pip-audit and npm-audit finding is
resolved — nothing accepted this pass. Full detail, including reachability
notes, in `Planning/security-control-document.md` (2026-11-18 section).

### Security

- **python-jose retired** (PYSEC-2026-4298, critical, no fix upstream) —
  replaced by **PyJWT 2.15.1**. HS256 tokens are standard JWS, so existing
  login sessions survive the swap; the decode allowlist is unchanged. Its
  departure also removes `ecdsa` (retiring the 2026-08-17 accepted-risk
  entry), `rsa` and `pyasn1` from the tree entirely.
- **litellm 1.89.4 → 1.100.4** (PYSEC-2026-4066, GHSA-g5ff-637f-6q2m,
  GHSA-7hp6-4w63-5g45). The intermediate 1.96.2 cleared the first two but
  sat inside the third — a regression introduced after 1.89.4; re-auditing
  after the bump caught it.
- **dulwich 1.2.6 → 1.2.9** — path traversal class (GHSA-35mr et al.);
  directly relevant to Local Repos, which parse repositories from arbitrary
  sources.
- **aiohttp 3.14.3 → 3.14.4** (11 advisories; the client path against
  upstream LLM endpoints is the reachable one).
- **aiomysql 0.2.0 → 0.3.0** (PYSEC-2026-1110, docker extra). MariaDB/MySQL
  users: please smoke-test your instance after updating — this dependency
  has no local test coverage here.
- **vite 8.0.16 → 8.3.8** — clears five high advisories including
  launch-editor arbitrary command execution on Windows; new `overrides` pin
  `devalue` 5.9.4 (three advisories, via svelte) and `source-map-js` 1.2.3
  (event-loop DoS, via vite). `npm audit`: 0.
- **Deno v2.8.3 → v2.9.8** in the Dockerfile and all three deploy scripts —
  the deploy-path binary no local auditor sees.
- Vulnerable transitives (filelock, certifi, urllib3, multidict) and the
  idna 3.18/3.19 lockfile drift resolved by full lockfile regeneration;
  pip bootstrap in all six deploy/update scripts moved to 26.3 to match.

### Fixed

- **Every internal LLM call failed on keyless endpoints** (local LLMs, LAN
  gateways): the judge, both summarizers, the scenario summarizer, lexicon
  compiles and both map-stage forwards built
  `Authorization: Bearer <key>` unconditionally, and `Bearer ` with an empty
  credential is an illegal header value — httpcore rejected it before the
  request left the machine. Since Phase 24 unified these calls, keyless
  endpoints silently lost summarization, verification judging and lexicon
  compiles, and keyless map stages failed their whole chain. All six sites
  now share one guarded `auth_headers()` helper (the driver path always had
  the guard). Found by the cross-platform harness log scan — its first run
  since 0.20.2; keyless endpoints are now part of its coverage by
  construction. Mutation-verified; keyless + keyed control pairs added for
  the summarizer and the judge.
- **`cryptography` was an undeclared direct dependency** — `ssl_manager.py`
  imports it directly, but it only rode in via
  `python-jose[cryptography]`. Removing jose surfaced it; it is now a
  declared, pinned dependency (50.0.2).
- Rule 17's lockfile-regeneration commands now include `--upgrade`:
  without it, `uv pip compile` reuses the versions already in the output
  file, so regeneration silently retained old transitive versions (found
  when four vulnerable transitives survived the first regeneration).

## [0.33.2] - 2026-11-18

### Documentation

- Promoted the Maps stage-editor screenshot (Base Prompt, Output Mode
  including Capture, Run Condition — captured 2026-11-18 against 0.33.0)
  into the user guide's Maps section after human review. The older
  stage-editor image predates the 0.33.0 options and remains for the fields
  it still shows accurately; the guide's screenshot-dating note now covers
  the new capture.

## [0.33.1] - 2026-11-18

### Fixed

- **The Admin rate-limit fields were a silent no-op since they shipped.** The
  UI wrote `rate_limit_proxy_per_min`/`rate_limit_api_per_min` to
  `admin_settings`, but the rate limiter reads the runtime config on every
  request — so changing the values in the Admin panel changed nothing. Both
  values now apply immediately on save and are re-applied from the database
  at startup, making an admin's change durable while the `.env` values
  remain the seed. Found while writing the new admin-controls reference
  documentation.
- The runtime log-level override now also survives restarts (re-applied at
  startup when set), instead of silently reverting to `GITV_LOG_LEVEL`.

### Documentation

- **New "Every admin control and its default" reference** in the user
  guide's Admin section: one table for all in-app limits, switches and caps
  with their defaults (global limits, content sizes, debug runs, metrics
  retention, assistant gates, backup schedule), the admin-cap × user-budget
  lower-of-the-two rule, and a second table for the install-time-only
  `GITV_*` settings.

## [0.33.0] - 2026-11-18

Maps QoL bundle: the three existing map TODOs plus request items 6, 7, the
map half of 1, with item 5's request context riding along.

### Added

- **Stage base prompt mode** (`base_prompt_mode`): **Full** (default) keeps
  today's behavior — every stage rebuilds from the client's snapshot
  including the persona and pre-map injections. **Blank** drops every
  system-role message from the stage's copy, so lightweight utility stages
  (summarize, extract, judge) run without persona/scenario noise; the stage
  instructions become the system message.
- **Stage run conditions** (`condition_json`): a stage can run only when the
  chat's stored data satisfies a small condition — `{"path": "world.day",
  "op": ">=", "value": 30}` against `context.chat_data`. Checked before
  anything the stage could spend (endpoint resolution, injections, the LLM
  call); a skipped stage contributes nothing and is debug-captured as *Map
  Stage Skipped*. The evaluator never raises (a malformed condition fails
  open to running, with the reason in the timeline) and the write path
  rejects anything it would fail open on.
- **Capture output mode**: a stage whose output goes to its own cantrips
  instead of the prompt. They run post-driver with the stage output as
  `context.response.content`; their store writes persist (the ledger-capture
  pattern — a "World" stage filing its output into `chat_data`), and like
  discard the output never feeds later stages. Embedded pack cantrips now
  round-trip their run-position flags (capture cantrips live or die by
  `run_pre_navigator`).
- **Driver-callable inside map stages** — the warned no-op is real wiring: a
  stage with `driver_callable_turns > 0` offers **its own** attached
  cantrips as tools (the model is told they exist before the first forward),
  and the tool loop runs on an injected stage forwarder so every round goes
  through the stage's failover chain and parameters and is recorded as a
  map-stage LLM call.
- **Cantrip-nominated maps** — `context.maps.activate(tag)`: a pre-driver
  cantrip can ask for a map by tag. The nomination is shaped like a tag and
  competes in normal map selection (rule 19: maps pick exactly one winner —
  a nomination never stacks, and `<MAP:off>` suppresses it). The global
  cantrip pass now runs before final map resolution; a warning is logged
  when a nomination switches to a map whose stage cantrips already ran
  globally this request.
- **`context.request`** for cantrips — read-only request facts: `model`,
  `stream`, and inside a map `is_map` / `map_name` / `map_stage_index` /
  `map_stage_name` / `map_stage_endpoint`. Stage cantrips can branch on
  which stage they are in instead of guessing from timing.

### Fixed

- **Post-driver cantrip store writes no longer vanish for header-less
  clients.** `extract_context_params` read the conversation id from
  `x-conversation-id`/`x-chat-id` headers only and the store save is skipped
  on an empty id, so pre-driver cantrips persisted (their caller passes the
  internal id) while pre/post-Navigator cantrips silently dropped every
  `chat_data` write for clients that send no header. The internal rolling-
  hash chat id is now the fallback, and the proxy sets `_gitv_chat_id` on
  every authenticated path rather than only the map branch.

### Migration

- `056_map_stage_base_prompt_and_condition`: adds
  `map_stages.base_prompt_mode` + `map_stages.condition_json`. Additive,
  valid on all three dialects.

## [0.32.0] - 2026-11-18

Phase 29 — Chat Lexicon & Cantrip Drafts. Two in-chat action commands:
`<LEXICON:name>` compiles a lorebook entry for any named thing in the
conversation via one side LLM call, and `<CANTRIP:description>` queues a
cantrip draft for the Assistant pane (or, doubly gated and off by default,
drafts and installs it in-request).

### Added

- **Action commands** (`command_tags.py`): a second command class that carries
  free text (`<LEXICON:name>`, `<CANTRIP:description>`), parsed and stripped on
  every request. First occurrence per request wins. The argument may not
  contain angle brackets.
- **Chat Lexicon compiler** (`app/services/lexicon.py`): one side LLM call on a
  failover chain (dedicated lexicon endpoint → summarizer endpoint → default →
  first enabled), recorded under the new `lexicon` LLM-call purpose and
  debug-captured. Output is brace-slice-parsed JSON (`{name, aliases, type,
  keys, secondary_keys, content}`); inferred detail is marked. Every failure —
  unreachable endpoint, unparseable output, guard refusal — degrades to
  "forward untouched, write nothing".
- **Conversation binding as the fifth activation source**: one lorebook per
  chat (`conversation_lorebook_bindings`, unique per user+conversation),
  created inactive and untagged so it never blanket-runs elsewhere, and
  included at lorebook injection regardless of tag or Active flag. A union
  source: it only adds. Documented in the user guide and the assistant concept
  docs.
- **Cantrip draft queue**: `cantrip_requests` rows with a pending/started/
  installed/dismissed/failed status; drafts list, badge and seeding in the
  Assistant pane (starting a draft seeds a conversation with the request, a
  conversation snapshot and a pointer at the cantrip docs; the existing
  validate/test/create tools and permission grid do the work). New routes
  `GET /api/assistant/drafts` and `PATCH /api/assistant/drafts/{id}` live
  under the pane's own hard-denied prefix.
- **OOC notices**: pipeline results reach the player as `[OOC: GitV: ...]`
  lines appended to the reply (after all response-side processing, so nothing
  judges the notice) and stripped from the resent history on the next request.
  Only notices carrying the GitV marker are stripped — player-authored
  `[OOC: ...]` notes always reach the model.
- **Cantrip auto-install** (doubly gated, both halves default off): admin
  `assistant_cantrip_auto_install_allowed` + user
  `cantrip_auto_install_enabled`. With both on, `<CANTRIP:...>` drafts via one
  LLM call, then a Deno syntax parse, the size cap and safety scanner (critical
  findings refuse outright), and a sandbox smoke run with a synthetic context
  (failure installs the cantrip disabled with findings attached). The outcome
  is recorded on a `cantrip_requests` row and reported in the OOC notice.
- **Lexicon settings**: `lexicon_enabled` (default on — typing the command is
  the opt-in), `lexicon_endpoint_id`, `lexicon_parameters_json` (a rule-20
  parameter layer, closest-wins over the endpoint's), on a new Settings card
  alongside the auto-install toggle.

### Changed

- **Tag/command stripping now handles content-parts lists.** Clients that send
  structured content (image/tool parts) had activation and command tags inside
  part dicts leak upstream, because both strippers rewrote string content
  only. All three strip paths (activation tags, command tags, GitV notices)
  now rewrite `text` fields inside part lists too. Load-bearing since action
  commands started carrying free text.
- **Lorebook entry writes share one guarded path.** The sanitize → size →
  scan → log sequence moved from the lorebook router into
  `app/services/lorebook_writes.py`, called by both the router (refusal is a
  413/422) and the lexicon pipeline (refusal degrades). The cantrip syntax
  validator similarly moved from the router into `deno_runner.py` and is shared
  with auto-install.

### Fixed (post-release adversarial review, same branch)

- **PostgreSQL upgrades no longer fail on integer boolean defaults — a
  20-migration class, not two.** `BOOLEAN DEFAULT 0/1` is rejected by
  PostgreSQL ("column is of type boolean but default expression is of type
  integer") and the failure is not a tolerable migration error, so startup
  raised. The first fix on this branch covered migrations 054/055's
  postgresql blocks; the real-backup upgrade-path validation (2026-11-18)
  then proved a PostgreSQL database cannot upgrade across almost any modern
  version boundary: **18 plain-string migrations (001, 003–050, 053) carried
  the same defect**, and a plain string executes on every dialect.
  PostgreSQL users who updated across any affected boundary hit a hard
  startup failure and are repaired by this release (their failing migrations
  never applied, so they now run corrected DDL). Fresh installs never
  noticed: `create_all` pre-builds the schema, so the broken ALTERs were
  skipped as duplicates — and SQLite accepts integer boolean defaults
  anyway, which is why every test passed. All boolean defaults that can
  reach PostgreSQL are now TRUE/FALSE, and the static guard in
  `test_migrations.py` covers plain strings as well as postgresql blocks.
  Found by the Phase 17 design-refresh review and the upgrade-path
  validation run; the SQLite chain (real July backup through six version
  hops) passed clean throughout.
- **The action-command stage and the OOC-notice append are now debug-captured**
  (rule 16). Both shipped invisible to the Debug timeline. `init_debug` runs
  before the action-command strip so the original-messages snapshot predates
  it and the capture shows a real before/after delta; the notice append
  captures its failure case (notices the player will never see) too.
- **Migration 055's upgrade path is genuinely tested.** The upgrade test now
  drops the four droppable 055 columns before migrating (`lexicon_endpoint_id`
  cannot be dropped on SQLite — FK-referenced — documented in the test) and
  exercises all of them through the ORM post-migration. Previously skipped
  with a false "cannot be dropped on SQLite" justification — the exact
  `skills.budget_weight` bug class, since `user_settings` is not covered by
  `TestMigrationCoverage`. Mutation-verified.
- **Local pack repos list `memory_rules/` again.** 0.30.1 fixed the remote
  auto-scan but not the local one, so the headline feature was invisible when
  browsing a local repo. Both scanners now share one folder map
  (`FOLDER_RESOURCE_TYPES` in `resource_identity.py`) from which the install
  allow-list derives; both scanners' outputs are tested.
- **Rule 19 reconciled with its intent.** Provenance: the four principles are
  the maintainer's mandate; the "routes through `should_activate_resource()`"
  sentence was the enforcement mechanism against that day's subtractor bugs.
  The conversation binding is now documented in the rule as the fifth
  activation source (a pure union source, like the selection-resources
  exception it follows), the rule's executable test covers it, and the
  lorebook loop calls `should_activate_resource()` unconditionally — the last
  `if resource.tag and tags:` pre-check is gone. `tags=None` is normalized
  first (the removed guard had hidden that None raised inside the try and
  silently disabled all lorebook injection).

### Migration

- `055_phase29_lexicon_and_drafts`: creates `conversation_lorebook_bindings`
  and `cantrip_requests`, adds the lexicon and auto-install columns to
  `user_settings`/`admin_settings`. Additive only, dialect-aware.

## [0.31.0] - 2026-11-18

Token metrics tracking: which lorebooks, cantrips and pipeline stages bloat
the prompt budget over time, and what each LLM role actually costs in tokens
and latency. Two new tables ship as one feature, plus a dedicated Metrics
page and an admin retention cap.

### Added

- **Per-object prompt metrics.** One row per triggered object per request:
  lorebook entries (per entry, with the book id carried so aggregates roll
  up), cantrips (character-field and response-content deltas measured between
  loop iterations, attributed to the cantrip that made the change),
  driver-callable tool results, conversation and scenario summaries, memory
  injections, skills, writing samples, and map stage instructions. Map stage
  rows carry the map id on `parent_id`. Rows record on every authenticated
  request -- debug mode is not required.
- **Per-LLM-call metrics.** One row per upstream call, fed from the existing
  `record_llm_call` hook: purpose (driver / judge / summarizer / map stage),
  endpoint, model, status, latency, failover attempt, tokens with an explicit
  `usage`-vs-`estimate` source (never blended silently), the verification
  rule id on judge calls, and `context`/`is_retry` flags. Sandbox and replay
  runs are recorded but flagged; default aggregates exclude them without
  losing the rows.
- **Metrics page** (nav: Metrics): a 7/30/90-day window with a chat filter,
  prompt-object aggregates (fires, sum and average delta, top offenders), and
  LLM aggregates per role/endpoint/model (call count, success rate, retries,
  failovers, mean/median latency, token sums split by source). Recent-rows
  views show the raw last 20 of each table.
- **Admin retention setting** (`metrics_retention_days`, default 30): rows
  older than the cap are pruned at startup and every six hours. Clamped at
  1 day, like every other cap.
- Migration `054` creates both tables (dialect-aware) and the admin column.

### Fixed

- **Five upstream LLM calls were never recorded anywhere**: both
  driver-callable loop forwards, the two non-failover fallback forwards
  (verified non-streaming and buffered streaming), the verification retry
  forward on its raw path, and the map stage judge. All now pass through
  `record_llm_call`, so debug runs and the metrics tables see them. A
  driver-callable tool round was previously invisible to cost accounting.
- **Lorebook entry provenance was always empty.** The proxy and the map stage
  injector built entry dicts without `lorebook_id`/`entry_id`, so
  `MatchedEntry` carried empty strings and the debug trace's matched-entry
  metadata could never name the book or entry an injection came from. The
  per-entry metrics rows exposed it immediately.

### Changed

- **One token estimator.** `summarization.estimate_tokens` now delegates to
  `budget.estimate_messages_tokens` instead of keeping its own +4/message
  variant. The conversation-summary threshold estimate drops accordingly
  (about four tokens per message); every other estimate is unchanged.
- Verification judge rows in the debug trace now carry the `rule_id` they
  judged.

## [0.30.1] - 2026-11-17

### Added

- **Memory rules are packable.** The one resource type the pack system could
  not carry now round-trips: serializable into a pack (`memory_rules/`
  folder), installable from a repo (created disabled, like every pack
  install), toggleable, uninstallable, and deduplicated by a type-aware
  content hash (`summarization_enabled` counts as behavior, not cosmetics).
  The Pack Creator lists memory rules alongside the other types — filter to
  Memory Rules and **Select All** exports every one in a click.
- Repo auto-scan (the no-manifest fallback) now also recognizes the `skills`
  and `scenario_rules` folders, which Pack Creator has always written but the
  scanner never listed.

## [0.30.0] - 2026-11-17

Phase 28: Snapshot Completion. Maps join the version-history system, and the
four resource types that could be snapshotted but never downloaded can now be
exported. Plus one map-update bug found by the new tests.

### Added

- **Maps keep version history.** Every map update and delete stores the
  previous version — all stages, their endpoint references and their
  cantrip/lorebook/skill attachments. The History button on the Maps page
  lists versions; restoring rebuilds stages and attachments. A restore that
  finds a referenced endpoint gone clears it (matching the schema's own
  `ON DELETE SET NULL`), and an attachment whose target is gone is dropped;
  every such decision is stated in the restore's notes. Snapshots outlive the
  map, so a deleted map is recoverable as a restore-as-new copy.
- **Per-object export for cantrips, skills (and samples), verification rules
  and memory rules.** One **Export** button per card downloads the object as
  JSON in the same shape a content pack publishes — local wiring (tags,
  activation flags, run positions) deliberately stays behind. Ownership is
  enforced: another user's object is a 404, not a download.

### Fixed

- **A map update that replaced the stages answered with the old ones.** The
  post-commit re-select returned the pre-edit `stages` collection from the
  identity map, so a stage list edit looked like it had not applied (a fresh
  GET showed the truth). The response is now built with `populate_existing`.
  Pre-existing since maps shipped; found by Phase 28's snapshot tests.

### Upgrade notes

- No migration this release: map snapshots store their tree in the existing
  `resource_snapshots.content_json` column.

## [0.29.0] - 2026-11-17

Streaming responses, end to end. The headline fix returns content to clients
that were receiving empty streams; the rest makes the response-side pipeline
honest about what runs on a streamed request.

### Fixed

- **Authenticated streaming against a raw endpoint returned an empty response.**
  Every authenticated streaming request buffers the response for `<memstore>`
  extraction — but the buffered forward kept `stream: true` in the upstream
  body, so a raw (non-LiteLLM) endpoint answered with SSE that could not be
  parsed, and the client received one empty delta and `[DONE]`. Broken since
  the buffered path was introduced (0.9.x era); survived because the only
  streaming proxy test used the unauthenticated fixture, which passes through
  untouched. The upstream call is now made non-streaming — the client still
  receives SSE, re-emitted from the buffered response.
- **Verification retries are re-scanned for forbidden words.** The scan ran
  once on the first Driver response and its findings were fed to every judge
  call after that: a retry introducing a *new* forbidden phrase passed on the
  stale empty context, and a clean retry kept being judged against findings it
  had already fixed. Each retry is now scanned before it is judged.

### Changed

- **Response checks now run on buffered streams (default on).** The
  forbidden-words scan and pre-/post-Navigator cantrips previously never ran
  on a streaming request unless verification was also enabled — silently, with
  no setting and no log line. Streaming responses are already buffered for
  memory extraction, so enabling these costs only the checks themselves. New
  per-user setting **Settings > Streaming and Status > Run Response Checks on
  Streams** turns them back off for latency-sensitive setups. This is a
  behavior change for streaming users with forbidden words or post-response
  cantrips configured: those checks now actually execute.

### Documentation

- The Forbidden Words section no longer claims the forbidden check alone
  triggers the verification loop when no rules are configured; the loop has
  always required at least one rule (the guide was describing an unreachable
  code path — the ruleless branch of `check_response` is dead code).
- Streaming and Status section rewritten around how delivery actually works
  (buffered, then re-emitted), including the new toggle.

### Upgrade notes

- Runs migration `053_streaming_post_processing` (new
  `user_settings.streaming_post_processing_enabled` column, default on).
- The Settings page screenshot (`gitv-settings.png`) predates the new toggle;
  a re-shoot is queued for the next capture pass.

## [0.28.0] - 2026-11-07

Phase 27: every item in this release is a gap that had already been found and
verified — nothing failed, so nothing reported it. The theme is that content
guards, secrets and conversation overrides now behave the way their
documentation always claimed they did.

### Security

- **The safety scanner can block.** A critical finding on a cantrip create or
  update, a lorebook entry create/update/import, a map import, or a snapshot
  restore now refuses the write with HTTP 422 and lists the findings; the
  client shows them and can re-send once with `override_scan` after an explicit
  confirm. Findings are still audit-logged either way. This closes the oldest
  open security item (since 0.21.0): the scanner existed but only ever
  observed.
- **`maps.py` and `tag_groups.py` now run content guards.** Map names,
  descriptions, global and per-stage instructions are sanitized and
  size-checked against the rule cap on create and update; a map import is
  decomposed and scanned object-by-object exactly like a pack install. Tag
  group names and tags are sanitized. Both routers previously ran no checks on
  any path.
- **Provider API keys are no longer returned by the endpoints list.** The list
  and object responses carry `api_key_set` instead; the key is handed back only
  by the new `POST /api/endpoints/{id}/reveal`, and every reveal is audited. In
  the UI the key field starts blank when editing (blank keeps the current key)
  and the card has a Reveal button. The assistant projection already assumed
  this shape.
- **The management-API rate limiter is per-user again.** The bucket key hashed
  only the first 16 characters of the credential, which is the constant
  `Bearer eyJhbGciO` for every HS256 JWT — every user behind one NAT shared a
  single 120/min bucket. The whole credential is hashed now.

### Fixed

- **`<VERIFY:off>` now works on non-streaming requests.** The override was only
  consulted on the streaming branch; both non-streaming paths ran the
  verification loop regardless. The check now lives at the top of
  `run_verification_loop`, which covers every path including driver-callable.
- **Sandboxes and replays no longer write the user-scoped cantrip stores.** A
  cantrip writing `user_data` or `cantrip_data` during a sandbox or replay run
  used to mutate the same live rows a real request writes; a replay also wrote
  the live `chat_data`. Reads still see real state, so what the guide claimed
  ("writes nothing") is now simply true.
- **`<MAP:off>` works.** The consumption code existed but the command grammar
  excluded `MAP`, so the branch was unreachable; the docs that mentioned it
  were describing something that did not exist. The command is now part of the
  grammar and documented in the guide's command table.

### Documentation

- The Activation Hierarchy section no longer shows a `<#gitv-...#>` command
  syntax that never existed.
- The Lorebooks section no longer claims lorebooks support the four cantrip
  pipeline positions; the columns exist but were never wired (they cannot be
  dropped — migrations are additive only).
- The guide documents jslorebook blocks as stripped-not-executed and the
  sandbox section spells out which stores a sandbox or replay never writes.

## [0.27.0] - 2026-10-13

Cantrips can finally do what JanitorAI scripts do: read the character card's
real fields and replace them. Until now the three mutable fields were always
seeded empty and cantrip output was injected as extra blocks alongside the
untouched card text, so a script that *replaces* a card's personality,
scenario or example dialogs left the original in place — the model saw both,
contradicting itself.

### Changed

- **Card fields are seeded with the card's real values on JanitorAI-shaped
  requests.** JanitorAI flattens the card into tagged sections at the tail of
  the system message — `<Char's Persona>`, `<Scenario>`, `<example_dialogs>`
  (verified against wire captures; a legacy variant with inner
  `<Start Personality>`-style markers is tolerated). The three mutable fields
  and `character.name` now start from those values, so `+=` appends to the
  real card text and scripts can branch on what the card actually says.
- **Cantrip output splices into the card's own sections (replace semantics).**
  Assignment (`=`) replaces the section body in place, clearing a field
  removes the section (JanitorAI omits empty sections), and setting a field
  the card left empty inserts the section at its canonical position. No extra
  blocks are added alongside the card on such requests.
- **Cantrips now chain.** Each cantrip sees the previous cantrip's field
  output, and the final value is what reaches the LLM — matching JanitorAI's
  sequential script execution. Previously each cantrip's output was
  concatenated independently, which under replace semantics would duplicate
  the card text.
- The Driver-Callable `[TOOL RESULT]` fallback only uses `scenario`/
  `personality` values the script actually changed, so a seeded (untouched)
  card field can no longer leak into a tool result.

### Compatibility notes

- Requests **without** card sections (SillyTavern, OpenWebUI, or any
  non-JanitorAI client) keep the previous behavior exactly: fields start
  empty and output is injected as separate `[Personality]`/`[Scenario]`/
  `[Example Dialogs]` system-message blocks.
- If JanitorAI changes its flatten format again, parsing fails safe to that
  same inject-block behavior — never a corrupted prompt. The marker
  definitions live in one place (`app/services/cantrip_context.py`) so a
  format change is a one-line update.
- `description`, `first_message` and `alternate_greetings` remain unseeded in
  live runs: JanitorAI provably never sends the description to the LLM at
  all, and greetings exist as messages, not card sections.
- Cantrips run both in JanitorAI (client-side) and in GitInTheVan will apply
  their effect twice; disable one side.

### Added

- `parse_character_sections()` and splice application in
  `app/services/cantrip_context.py`; pure-Python coverage in
  `tests/test_cantrip_context.py` plus Deno end-to-end tests for seeding,
  replace and chaining in `tests/test_cantrips.py`.

## [0.26.0] - 2026-09-02

A way back. Every change to a cantrip, lorebook, skill, sample, verification
rule, memory rule or scenario rule now stores the version it replaced, and any
stored version can be restored as a copy or over the live object.

### Added

- **Per-object snapshots and restore.** A **History** button on every object
  that keeps versions, listing what was stored and diffing any version against
  what you have now, with **Restore as a copy** and **Restore over this**.

  - Versions are stored automatically, immediately before every update and
    every delete. There is nothing to remember to switch on.
  - **The capture lives in the routers, not in any one caller.** The Assistant
    Pane executes its tools through those same routes, so an assistant write
    gets an undo with no assistant-specific code, and so does an edit made by
    hand in the UI. That is what makes the assistant's Normal default
    defensible: before this, an approved write was previewed but unrecoverable.
  - **Restoring over an object snapshots what it replaces first**, so a restore
    is itself undoable. A mis-clicked restore is one click from being reversed.
  - **Restore as a copy works on an object that has been deleted.** Snapshots
    carry no foreign key to the resource, deliberately: a cascade would delete
    exactly the version a user needs after a mistaken delete.
  - Repeated saves that change nothing store one version, not one per save.
    Automatic versions are trimmed to a new admin cap,
    `max_snapshots_per_object` (default 20); versions saved by name are pinned
    and never pruned, the model saved debug runs already use.
  - Six assistant tools under a new **Snapshots** group, with
    `restore_snapshot_in_place` tiered DESTRUCTIVE so Normal asks first and
    shows the diff.
  - `resource_snapshots` (migration 051), `max_snapshots_per_object` on
    `admin_settings` (052), `app/services/snapshots.py`, `app/routers/snapshots.py`,
    `frontend/src/lib/SnapshotHistoryModal.svelte`, guide section 20.

  Maps are not covered: a map is three tables with foreign keys to endpoints and
  cantrips, so its restore has dangling-reference cases the others do not.
  Forbidden words and tag groups are not covered either.

### Notes

- **The serializer reads `__table__.columns` rather than a field list.** Every
  existing resource-to-dict function in the codebase -- `_content_of_row` and
  `serialize_map_to_export` in `map_transfer.py`, `_serialize_resource` in
  `routers/packs.py` -- is *export*-shaped and drops `tag`, `is_active`,
  `is_public`, `budget_weight` and the `run_*` routing flags, because a
  published resource does not carry a local install's wiring. Restoring through
  one of those would produce an object that looks right and behaves
  differently. Introspection also means a column added in a later phase is
  captured without anyone remembering to add it, and a test asserts that only
  identity and bookkeeping columns are ever left out.
- **Snapshots are keyed by a hash of the stored JSON, not by
  `resource_identity.content_hash`.** That function deliberately ignores
  description, tag and the activation flags, because re-tagging a cantrip is
  not a new cantrip for *deduplication*. For version history it is exactly a new
  version.
- **Restore is a content write.** Both restore routes run the same size limits,
  sanitizer and safety scanner as create and update, on the same terms: size is
  a hard refusal, scanner findings are logged to the audit trail. A stored
  version is not trusted input just because this install wrote it -- if an
  admin has since lowered a limit, the restore is refused and says so.
- **A restore that cannot put something back says which.** Restoring as a copy
  always clears the copy's tag, because a tag activates exactly one resource;
  restoring in place keeps the current tag if the stored one now belongs to
  something else. Both report it rather than restoring quietly and differently.
- **`capture()` adds without flushing, deliberately.** Several of these handlers
  call `get_admin_settings()` between the capture and their commit, which opens
  a session of its own; on SQLite that session shares one connection through
  StaticPool, so closing it rolls back anything flushed but not committed. The
  first version of this feature lost every snapshot it took to exactly that. The
  snapshot's id is assigned in Python rather than at flush time so callers can
  still identify the row, and the module reads admin caps through the caller's
  own session for the same reason.

### Known gaps recorded

- `maps.py` and `tag_groups.py` run no `content_guard` checks on any path --
  no size limit, no sanitizer, no scanner, on neither create nor update. Every
  other content router does. This predates this release.
- Snapshot screenshots are outstanding, as are the Assistant Pane's from 0.25.0.
  Both guide sections carry a dated "screenshots pending" note.

## [0.25.0] - 2026-09-02

An assistant that lives in the app, runs on the user's own endpoint, and can
only ever do what the user has allowed it to do.

### Added

- **The Assistant Pane.** A persistent right-hand pane where one of the user's
  own configured endpoints acts as an assistant over GitInTheVan itself: it can
  read and change the user's own resources, navigate to the page or object
  under discussion, answer from the shipped documentation, and run live checks
  against the install. It collapses to a rail when not in use.
- **Assistant engine.** `app/services/assistant/` (registry, schema,
  permissions, executor, llm, compaction, prompt, docs, store, selfcheck,
  admin_reads, loop) plus the `/api/assistant` router with two SSE routes.

  The engine behind it: `app/services/assistant/` (registry, schema, permissions,
  executor, llm, compaction, prompt, docs, store, loop) plus the
  `/api/assistant` router with two SSE routes. The pane's UI arrives in 26c;
  the backend is complete and drivable with curl today.

  - An explicit allow-list registry of 118 tools over the user-scoped
    management API, grouped by the page they belong to, each carrying a risk
    tier (read / write / destructive / external cost). Anything not listed does
    not exist to the assistant.
  - Page-grouped permission modes (Deny / Always Ask / Normal / Always Allow,
    plus Inherit per tool). Deny is absolute. Content-only yolo collapses
    Normal's asks for content groups and never for configuration.
  - A hard boundary that is mechanical rather than prompted: no tool may sit on
    `/api/admin`, `/api/users`, `/api/auth`, `/api/api-keys` or
    `/api/assistant`, nor on `POST /api/packs/repos/local`.
    `tests/test_assistant_boundary.py` walks `app.routes` and fails if one
    does, including a vacuity check that the walk can fail.
  - Tools execute in-process against the app with the caller's own JWT, so
    ownership, validation and content guards apply unchanged. Endpoint reads
    carry a mandatory `api_key` projection and every result is scrubbed of the
    user's live keys and truncated to the admin's limit.
  - Automatic context compaction: old tool results are elided in the outbound
    copy, and only if that is not enough is a rolling summary taken through the
    user's own endpoint. A failed summary degrades to elision alone and says so
    rather than silently sending a thinner context.
  - Conversations rotate the oldest unsaved one rather than refusing a new
    one, with the evicted title reported so the pane can name it.

- **Self-checks, in place of a test runner.** Live checks modelled on what the
  test suite verifies, runnable from the pane on a real install: an activation
  dry run that answers "why did this not fire?" across every resource type, a
  lorebook match dry run (the first one in the product), a parameter-layer
  explainer, a configuration linter, a routing and failover report, a Deno
  sandbox smoke test, and probes for an endpoint, the verification judge, the
  summarizer and a map.
- **Admin reads, opt-in and read-only.** With `assistant_admin_reads_enabled`
  on, an admin's assistant can read a schema-drift report, redacted server
  logs, and an install health check (signing key, backups, TLS, `.env` drift,
  update chain, self-reachability). Never a write, and never through
  `/api/admin`.
- **Assistant Security page** with the permission grid, and an Assistant card
  in Settings for the endpoint, model and parameters.

### Fixed

- **Client-sent `tools` were dropped on every provider endpoint.**
  `LITELLM_NATIVE_PARAMS` did not list `tools`, `tool_choice` or
  `parallel_tool_calls`, so native function calling reached a raw passthrough
  endpoint intact and vanished the moment the endpoint had a provider set --
  the same class of silent loss as `reasoning_effort` before 0.24.0.
- **A disabled account's token kept working.** `get_current_user` never checked
  `is_disabled`, so a token minted before an admin disabled the account stayed
  valid on the management API until it expired, up to 24 hours.
- **The diagnostics connectivity check could not report an unexpected status.**
  The direct-endpoint branch referenced an unbound `status_code`, so any status
  outside the handled set was reported as an internal name error instead of the
  status the endpoint actually returned.
- `rate_limit_middleware` now skips requests carrying the `gitv_internal` ASGI
  scope flag, which only the assistant's in-process executor can set. Without
  it one assistant turn could rate-limit the user's own browser.

## [0.24.0] - 2026-08-31

Every place that can name a model can now say how to call it -- and every call
it makes now goes out the same way.

### Added

- **Model Parameters.** A typed parameter list attaches at every scope that can
  already name a model, and merges closest-wins at request time:

  | Layer | Source |
  |---|---|
  | 1 (broadest) | whatever the client sent |
  | 2 | Settings, per role (default / verification / summarization) |
  | 3 | the endpoint |
  | 4 | the endpoint's entry for the model in play |
  | 5 (closest) | the verification rule, map stage, or scenario rule making the call |

  So `reasoning_effort: max` on an endpoint and `low` on a verification rule
  sends `max` on the driver call and `low` on that rule's judge call, and a
  client that asked for `high` is overridden in both. A parameter nobody
  configures is passed through from the client untouched.

  Each parameter has a name, a type (`string`, `string[]`, `number`, `float`,
  `integer`, `boolean`), a value, an optional description, an optional list of
  allowed options, and a required flag. Options turn the value field into a
  picker and are validated on save; `required` blocks saving a blank value.
  `messages`, `model`, `stream` and anything starting with `_gitv` are reserved
  and refused -- `stream` is owned by the pipeline, which forces it off for
  verification and driver-callable runs.

- **A curated model list per endpoint.** Name the models an endpoint offers,
  optionally seeded from the provider by the existing live probe, and give each
  its own parameters. The list drives model pickers on Maps, Verification,
  Memory and Settings. Every model field keeps a free-text escape hatch, so
  existing configs and unlisted models keep working.

- Map stages carry their parameters through pack export and import. A pack is
  untrusted input, so its parameters are re-validated on install rather than
  stored as written; a list that fails validation is dropped with a warning
  rather than failing the whole install. Packs published before 0.24 install
  unchanged.

- An **LLM Parameters** stage in the Debug timeline showing the resolved set and
  which layer supplied each value.

### Fixed

- **The Provider setting only ever applied to the Driver call.** Selecting a
  provider on an endpoint is documented as "enables LiteLLM compatibility", and
  it was read in exactly one of seven places that call an LLM. The verification
  judge, the verification retry, the conversation summarizer and both map-stage
  calls each built an OpenAI-shaped body and POSTed it straight at the
  endpoint's Base URL, whatever provider was selected.

  So an endpoint set to Google Gemini or Anthropic worked as the Driver and
  could not work as a judge, a summarizer or a map stage -- Gemini's API is not
  OpenAI-shaped, which is the reason LiteLLM was adopted in the first place.

  **The failure was silent, which is why it went unreported.** A judge that
  cannot be reached returns "no violation" and lets the response through, so
  verification appeared to run and approved everything. Summarization degraded
  the same way, forwarding the conversation unsummarized. Only maps failed
  visibly, with the stage exhausting its endpoints and returning 503.

  Every outbound call now goes through the one forwarder, so the Provider
  setting means the same thing everywhere. **An endpoint left on
  `Custom (raw passthrough)` -- the default, and what every pre-LiteLLM endpoint
  still is -- is unaffected: it sends the same request to the same URL it always
  did**, and that is pinned by tests at each site.

- **A verification rule that did not run looked exactly like one that passed.**
  An unreachable judge approves by default, which is the right call -- an
  endpoint outage must not block your reply -- but nothing said so. The
  Verification Logs page wrote an approved row with a blank reason, and *Run
  Verification Check* printed the green "Response approved - no violations
  detected."

  A skipped rule now says so, in the same words everywhere it appears -- the run
  in Debug, the log row, and the test panel: *"Verification resulted in a 404
  error, so rule 'No Purple Prose' did not process. The response was returned
  unchecked."* Map stages get the same treatment: a stage whose judge failed is
  reported as "not checked" rather than approved.

- **Judge and summarizer calls were invisible to the run metrics.**
  `verification_judge` and `summarizer` have been defined as call purposes since
  0.22.0 and no call site ever emitted either, so the Debug metrics bar counted
  the Driver's tokens and latency and silently omitted everything verification
  and summarization spent. Both are now recorded, per failover candidate, along
  with the scenario summarizer.

- **A replay dropped the parameters the client originally sent.** Replay and
  sandbox rebuilt the request as model, messages and stream only, so a run that
  arrived with `reasoning_effort: high` was replayed without it -- a replay that
  diverges from the run it claims to reproduce. The client's own parameters are
  now captured on the trace and sent again. Runs captured before this release
  replay exactly as they did.

- **Streamed calls recorded no endpoint id.** `_record_stream_call` has read
  `_gitv_endpoint_id` since 0.22.0 and nothing ever wrote it, so every streamed
  run attributed its call to an empty endpoint -- a field the comparison view
  groups by.

- **`reasoning_effort` was silently dropped on every provider endpoint.**
  `_do_forward_litellm` builds its call from a fixed list of named kwargs, and
  `reasoning_effort` was not among them -- so a client that sent it reached a
  raw-httpx endpoint intact and lost it the moment the endpoint had a `provider`
  set. `reasoning_effort` and `max_completion_tokens` are now forwarded, and a
  configured parameter LiteLLM has no opinion about rides in `extra_body`
  instead of vanishing.

- The judge, both summarizers and the map-stage verifier hard-coded their
  sampling values (`max_tokens: 200, temperature: 0.1` for judges,
  `temperature: 0.2` for the conversation summarizer, `max_tokens: 4096,
  temperature: 0.3` for scenario summarization). These are now defaults that any
  configured layer can override.

- A failover candidate re-resolves its own endpoint and model parameters instead
  of inheriting the first candidate's, matching the existing rule that
  candidates may differ in model, key and provider.

### Changed

- **The verification judge and the verification retry now fail over.** Both took
  a single endpoint; if it did not answer, that was the end of it. They now walk
  the same candidate chain the Driver and map stages already use -- the
  configured endpoint first, then its tag-mates by priority. A judge that used to
  fail the check will now try the next tagged endpoint before giving up. Map
  stage verification is unchanged and still uses a single endpoint.

- A judge call with no model configured anywhere used to send the literal
  `gpt-4`. It now sends the endpoint's default model, falling back to `gpt-4`
  only when there is no default either.

### Notes

- No migration in this half: the "did not run" flag lives on the in-memory
  judgment and rides to the UI on fields that already existed.
- The debug trace gains an `original_params` key. It is additive -- every reader
  reaches it through a default and nothing branches on its presence -- so
  `schema_version` stays at 2 and older traces stay readable.
- Migrations `047_llm_parameters` and `048_create_endpoint_models`. Additive
  only; existing rows backfill to an empty list. Verified against an upgraded
  database, not just a fresh one (`TestParameterColumnUpgradePath`).
- `parse_params` is deliberately tolerant: a corrupt blob, an uncoercible value
  or an unknown type degrades to "that parameter is absent" with a log line.
  This runs on every proxied request and must never become a 500.

## [0.23.0] - 2026-08-24

The Activation Hierarchy is now a fixed, documented, tested contract, and debug
runs can be forked into sandboxes that are re-runnable in place.

### Fixed

- **Four of the five resource types could not be activated by their own tag.**
  Tagging is the mechanism the whole product rests on, and it only worked for
  lorebooks and verification rules. Two independent causes:

  - `parse_tag` recognised only `lore`, `cantrip`, `verify` and `taggroup`, so
    `<#map-...#>` and `<#memory-rule-...#>` parsed as type `unknown` and matched
    nothing — no error, no log line. Tag types are now a declared list, matched
    longest-first so a multi-word type like `memory-rule` resolves correctly.
  - The cantrip, map and memory-rule loaders filtered `is_active` in SQL, so a
    resource that was off could never reach the tag check that would have turned
    it on. Loaders now select candidates and let the hierarchy decide.

- **`<#map-...#>` was not what selected a map.** Because the tag never matched,
  selection fell through to the Active flag, so the first active tagged map won
  on *any* request carrying *any* tag — including an unrelated cantrip tag. Maps
  and memory rules now match on their own tag only, with the user's explicit
  default as the fallback.

- **The `if resource.tag and tags:` pre-check bypassed the hierarchy.** When a
  request carried no tags at all, the `else` branch activated the resource
  unconditionally, ignoring its Active flag. Every activation site now calls
  `should_activate_resource()` with no pre-check.

### Added

- **The Activation Hierarchy**, documented in the README's "Activation
  Hierarchy" section and pinned by `tests/test_activation_hierarchy.py`
  for every resource type:

  1. Off is the default.
  2. Activation is a union — sources add, never subtract. There is deliberately
     no way to express "off", so no source can countermand another.
  3. Proximity wins: a tag in the system prompt, persona or message text
     activates the resource regardless of its Active flag.
  4. Active is the blanket source, used when no tag has spoken.

  Maps and memory rules are the one documented exception, to rule 4 only: exactly
  one can win, so Active cannot also mean "apply to everything" — blanket-running
  a multi-stage map would silently multiply what every request costs. They use
  `tag_matches_resource()` plus an explicit single-valued default.

- **Sandbox copies.** A debug run can be forked into a sandbox that is re-runnable
  from inside GitInTheVan, so iterating no longer means going back to the chat
  client to resend. The fork copies the request *and* the conversation state it
  read — memories, chat data, summary — into a conversation of its own, so runs
  accumulate there and the original thread is never touched. Run, edit the
  prompt, reset to the original state, or delete it and its state entirely.

  Nothing is sent to the service the request originally came from: a sandbox run
  starts here and its response is displayed here, so a chat platform that is not
  expecting a response never receives an unsolicited one. The only outbound call
  is to the user's own LLM endpoint.

  Cantrip side effects are deliberately *not* suppressed — a dice roll should
  happen, and it lands in the fork where it can be inspected and re-run.

- **Per-cantrip persistent-store deltas.** Each cantrip now records what it wrote
  to `chat_data`, `user_data` and `cantrip_data` as a before/after delta, and the
  comparison view diffs them. Cantrips at one position run in sequence against a
  shared store, so recording only the final state would attribute every change to
  whichever ran last.

### Changed

- Debug runs carry `source` of `live`, `replay` or `sandbox`, shown in the run
  list and in every comparison column, since a sandbox run reads a forked
  conversation and a replay reads a throwaway one — neither is directly
  comparable to live traffic without saying so.

## [0.22.0] - 2026-08-24

Phase 22, stages A-D. Debug records what it always appeared to record, and up to
four runs can be compared side by side.

### Added

- **Per-run token, latency and endpoint accounting**
  (`app/services/debug_metrics.py`). Every upstream call is recorded with its
  endpoint, provider, requested and *resolved* model, failover attempt, latency,
  status and token counts. Totals include **pipeline overhead** -- wall clock
  minus time spent waiting on upstreams, which is what this proxy's own
  processing costs and is not visible anywhere else. Also injected tokens,
  tokens per second, and injection overhead as a percentage of the original
  prompt.
- **Token counts come from the upstream `usage` object**, which the app parsed
  nowhere before now; it passed `usage` through to the client without reading
  it. Endpoints that return no usage fall back to the char/4 estimator and the
  run is labelled `estimated`. A run whose calls disagree reports `mixed`. The
  UI and both exports always show which, because comparing an estimate against a
  measurement without saying so makes the comparison lie.
- **Cantrip execution is recorded.** Name, id, position, trigger, execution
  order, timeout, duration, a content hash of the code, the code itself, the
  fields the cantrip changed, its `console.log` output, its tool result and any
  error. Cantrips that were *considered and did not run* are recorded too --
  "fired in run A, silent in run B" is the most useful cantrip comparison there
  is, and it is invisible if only executions are stored.
- **Map stages are recorded.** Per stage: index, resolved endpoint, endpoint
  tag, model override, output mode, sticky flag, attached resources, the stage's
  LLM call, its output, its reasoning and its verification result.
- **Object identity on injections.** Lorebook injection now records which
  entries matched, which lorebook each came from and their token cost; skills
  and writing samples record ids, names and sizes instead of bare counts.
- **Streaming requests produce a debug run.** They previously produced nothing
  at all unless verification or driver-callable forced a stream-to-buffered
  conversion, so a user whose client streams saw an empty Debug tab while the
  pipeline worked normally.
- **Saved runs.** A run can be pinned and named; pinned runs are exempt from the
  rolling retention prune and from Clear All, so a comparison baseline cannot be
  evicted by later traffic. Capped by a new admin setting, default 10.
- **Replay.** Re-send a run's original messages through the current
  configuration and compare the result against the original, without going back
  to the chat client. The replay uses a synthetic conversation id so summaries,
  conversation hashes and memory extraction cannot touch the real conversation,
  and memory writes are skipped so a second replay does not read back what the
  first one stored. Cantrip side effects are **not** sandboxed -- a cantrip that
  writes user data or rolls dice runs again -- and the UI says so rather than
  implying a safety that is not there.
- **Side-by-side comparison** of two to four runs (`#/debug/compare`). A radio at
  the top of each column selects the baseline; choosing a new one moves that run
  to the first column and recomputes every diff against it without re-running
  anything, which is what makes iterative A/B testing cheap. The selection and
  baseline live in the URL, so a comparison is reloadable and shareable.
- **Diffs** for the non-LLM components: cantrips added, removed, code-changed,
  output-changed or trigger-changed; lorebook entry, skill and sample sets with
  token deltas; pipeline stages present in only one run; verification pass/fail,
  retries and per-violation changes; model, endpoint and provider differences;
  and per-metric deltas. Text diffing adapts its granularity -- words for short
  prose, lines for code and long output -- because a one-line response diffed by
  line is a whole-block replace that reports 0% similarity and explains nothing.
  All of it is computed server-side with `difflib`, so the screen, the Markdown
  export and the JSON export share one implementation and none of it needs a new
  dependency in either language.
- **Export** a run or a comparison as JSON or Markdown
  (`app/services/debug_export.py`). JSON is lossless and re-readable; Markdown
  is a report. Code fences widen when the content contains fences of its own, so
  a cantrip that emits Markdown does not break the document.
- **GITV links.** Debug and comparison views link to the cantrips, lorebook
  entries, skills, samples and maps a run touched, opening in a new tab so the
  comparison survives. This also repairs the Packs page, which has always
  written `#/cantrips?id=...` links that no page ever read.
- **Admin controls for settings that had none.** `max_memory_size_mb`,
  `max_script_size_kb`, `max_rule_size_kb` and `max_lorebook_size_kb` were
  enforced but had no input. `url_blocklist` was enforced in two places but
  appeared in neither the request nor the response model, so nothing could ever
  set it and the check was dead on every install.
- Runs are auto-labelled from what they activated (`map:Overthink + 3 cantrips`)
  rather than being a column of identical timestamps. Single-run delete and
  rename were added alongside the existing clear-all.

### Fixed

- **Reasoning and response content are no longer truncated.** Reasoning was cut
  at 500 characters and stored response content at 10,000, so a comparison could
  not show where two runs diverged -- the point of having one. Size is bounded
  by a new admin cap on the serialized run instead, and when it bites the run is
  *marked* as truncated with the reason, shedding the reconstructible per-stage
  message snapshots first. A silent trim in a diffing tool is worse than none.
- **Map runs stored empty verification data.** The map branch called
  `_save_debug_exchange` without a verification result, so every map run
  reported `has_verification: false`. The pipeline now returns its per-stage
  results and the flag checks for an `approved` key rather than a truthy dict.
- **Verification violations were stored as Python reprs.** `c.violations` is a
  list of `VerificationJudgment` dataclasses serialized with
  `json.dumps(default=str)`; the UI printed the repr raw and a diff would have
  compared repr strings character by character.
- `_do_forward_litellm` reported a hardcoded `0.0` elapsed time on both its
  streaming and non-streaming paths.

### Changed

- `debug_capture`'s `item_id` and `item_name` parameters are populated. They
  have existed since the stage system shipped and no call site had ever passed
  either, so every stage stored `item_id: null`.
- The trace carries `schema_version: 2`. Runs captured before this release are
  read back with an empty run block rather than failing, and compare and export
  handle them.
- `Debug.svelte`'s stage timeline moved to a shared `RunColumn` component used
  by both the single-run view and every comparison column, so the two cannot
  drift apart. The metrics bar is likewise shared, as the same figures are shown
  in both places.
- One `downloadBlob` helper replaces the object-URL snippet that had been
  copy-pasted into Admin, Lorebooks, Maps and Packs, one of which forgot to
  revoke the URL.
- `tests/conftest.py` drives its session-swapping from a single list instead of
  two hand-maintained ones. A service module added to one and not the other
  failed at query time with "no such table", a long way from the cause.

### Known issues

- **A tag on an active cantrip restricts nothing.** `_load_active_cantrips`
  filters `is_active is True`, and `should_activate_resource` falls back to
  `resource_is_active` when no tag matches, so every cantrip reaching the
  activation loop activates. Lorebooks behave as the user guide describes --
  `_apply_lorebook_injection` loads them with no `is_active` filter, so a tagged
  inactive lorebook is switched on by its tag. The cantrip loader is the odd one
  out. Pinned by a test rather than changed, since it alters behaviour for
  existing installs.
- Driver-callable turns still do nothing on map stages (carried from 0.20.3).

## [0.21.0] - 2026-08-24

Resource identity for content packs: a map is now installed as the collection of
objects it is, rather than as one opaque blob.

### Added

- **Decentralized resource identity** (`app/services/resource_identity.py`).
  Two keys, no central registry. **Origin** is `(normalized repo URL, resource
  path)` -- `git@github.com:x/y.git`, `https://github.com/x/y/` and
  `https://github.com/x/y.git` all reduce to one string, and a local repo
  reduces to a resolved absolute path. **Content hash** is sha256 over the
  fields that decide whether two resources are the same thing, so re-tagging a
  cantrip is not a new cantrip.
- **Composite resource paths.** Not every cantrip is published as its own file.
  One embedded in a map is addressed through it --
  `maps/pipeline.json:Dice Controller` -- which gives it a stable origin, so
  re-installing that map matches instead of creating another copy. The same
  grammar lets one map link a resource that lives inside another map.
- **Deduplication on install.** Resolution runs origin, then content hash, then
  the legacy name-based modes. Installing a dozen maps that share one dice
  cantrip now yields one dice cantrip. `smart` is the new default resource mode
  for map import; `keep_both`, `reuse` and `overwrite` still behave as before.
- **Linked map resources.** A stage resource may carry a `source` with no
  `resource_content`, resolved from the repo at install time, so a pack author
  maintains each cantrip in one place instead of re-exporting every map that
  uses it. `GET /api/maps/{id}/export?mode=linked` produces that form; the
  shipped Overthink map exports at 7.5 KB linked against 18 KB embedded.
  Repos are read with a single clone via `fetch_files_content` rather than one
  clone per file.
- **Per-object security scanning.** `decompose_map` breaks a map into its
  objects and each goes through the same `scan_json_content` a direct install
  uses, so a finding names the cantrip it came from instead of only the map.
  Each object's result is stored on its own installed-item row.
- **Reference counting.** A map's objects get their own `installed_items` rows,
  several of which can point at one resource. Uninstalling a map removes its
  rows and then collects only what nothing else refers to.

### Fixed

- **Arbitrary JSON file read through a local pack repo.**
  `_fetch_local_file_content` joined `Path(repo.url) / file_path` with no
  containment check, and `file_path` is caller-supplied.
  `Path("C:/repo") / "C:/Windows/win.ini"` returns the absolute path, `..`
  walks out, and `_resolve_repo_access` lets any user reach a repo marked
  global -- so a non-admin could have any server-readable JSON installed as a
  resource and read it back. `safe_repo_join` now refuses absolute paths, `..`
  escapes, symlink escapes, and anything outside the published resource
  folders.
- **Embedded cantrip code in a map was never scanned.** `scan_json_content`
  returned `safe=True` for `map` unconditionally, so JS flagged on a direct
  cantrip install passed unexamined inside a map. Only reachable since map
  install began working in 0.20.3.
- **Writing samples were never deleted.** A sample is a `Skill` row with
  `type="sample"`, but `_create_local_resource` and `_delete_local_resource`
  matched only `"skill"`, so samples accumulated with no way to remove them.
- **Map export dropped every cantrip execution setting.** `timeout_ms`,
  `execution_order` and `run_driver_callable` were not serialized, so a round
  trip silently reset them to defaults.
- **A resource inside a map is no longer counted as a separate install.** The
  Installed list nests them under their map and the per-repo install counts
  ignore them; enabling a map enables what it brought with it.
- Update checks compare a composite path against the file that carries it, so a
  map-embedded resource no longer reports "(removed from repo)".

### Security

An origin match **never overwrites**. If a map declares a trusted origin but
ships a different payload, the installed copy is linked and left byte-identical
and the mismatch is reported -- a map cannot swap out code the user has already
vetted by claiming a trusted path. A repo the user has not linked is never
cloned on the strength of a path claimed inside a map; the install reports
`requires_repos` instead.

## [0.20.3] - 2026-08-24

### Fixed

- **Maps were completely non-functional.** `run_map_pipeline` reads
  `caps["max_map_stages"]` on its first line, but `get_caps()` never returned that
  key -- migration 026 added the column and the admin router surfaced it, and
  `get_caps()` was not updated. Every request that resolved to a map raised
  `KeyError` and returned 500. `get_caps()` has never carried the key in its
  history, so Maps have been dead since the feature shipped in `dcb7ab6`
  (2026-06-23); there were no map tests, so nothing caught it. A side effect is
  that the two behaviour changes below cannot break an existing map -- no map has
  successfully run.
- **Stage attachments leaked into later stages, and `sticky` did nothing.** The
  between-stage cleanup only removed `[STAGE INSTRUCTIONS]` system messages, but
  `inject_skills` appends into `messages[0]["content"]` and `inject_samples`
  inserts a free-standing system message -- neither is reachable by that filter.
  So every stage inherited every earlier stage's skills, samples and lorebooks
  regardless of the `sticky` flag, which made stage-only and sticky attachments
  behave identically. Each stage now builds its request from a snapshot of the
  pre-stage message list, and `sticky` is honoured as documented.
- **Stage cantrip attachments did nothing, and every cantrip ran once per
  stage.** The pipeline never read `MapStageResource` rows of type `cantrip`, so
  a cantrip attached to a stage was decorative while *every* active cantrip ran
  in the global pass and again on each stage. Anything with side effects -- a
  dice roll, a balance change, a counter -- fired N+1 times per user message.
  The two passes are now split as the design doc describes: the global pass
  excludes stage-bound cantrips, and each stage runs only its own.
- **Endpoint-level writing samples never reached a map.** `_gitv_sample_contents`
  is injected further down the non-map path, after the map branch has already
  returned, so a sample attached to an endpoint silently vanished under Maps.
- **A map published to a content pack could not be installed back.** The
  pack-push serializer emitted its own lossy shape -- no resources, no
  verification settings, no endpoint tags, no global instructions, and a local
  `endpoint_id` UUID meaningless on another install. Both directions now share
  one format in `app/services/map_transfer.py`.
- **Prior stage output was re-appended once per remaining stage.** The whole
  sticky-context list was appended on every pass over a message list that already
  carried it, so in a four-stage map the first stage's output reached the last
  stage three times. Invisible at two stages, quadratic beyond that.

### Added

- **Content packs can install maps and skills.** The pack browser has always
  listed `maps/` and `skills/`, but `_create_local_resource` had no branch for
  either: install recorded an `InstalledItem` pointing at nothing and created no
  resource. Map install now runs the same builder the Maps import endpoint uses,
  so a packaged map arrives with its stages, endpoint tags, verification settings
  and embedded lorebooks/cantrips/skills intact -- installed inactive, like every
  other pack resource.
- **Embedded cantrip code in a map is scanned.** `scan_json_content` returned
  `safe=True` for `map` unconditionally, so JS that would be flagged on a direct
  cantrip install passed unexamined when it arrived inside a map. Findings are
  now prefixed with the stage and resource they came from. This only became
  reachable once map install worked, and the Maps design doc always called for
  it.
- **Per-stage forbidden-word flagging.** Each stage's output is scanned and any
  hits are handed to the *next* stage as a `[FORBIDDEN WORDS FLAGGED IN STAGE N
  OUTPUT]` block naming the phrases. Earlier stages are never shown the list --
  a model spending attention dodging banned words writes stilted prose -- so an
  editing stage fixes them instead. Honours `<FORBIDDEN:off>`. A hit in the final
  stage is logged, since nothing downstream can act on it.
- **`endpoint_tag` on map stages is now settable.** Phase 16 shipped the resolver
  (`_resolve_stage_endpoint` treats the tag as priority 1) but no surface: the
  column could not be set through the API, the Maps UI, or map export/import. A
  shared map can now name the *role* a stage needs -- `planner`, `drafter`,
  `critic` -- and the importer points those tags at whatever models they run,
  with Phase 16 failover applying per stage.
- `tests/test_maps.py`, `tests/test_maps_stage_resources.py` -- first tests for
  the map pipeline. Cover stage routing by tag, export/import round trips, output
  ordering, per-stage isolation, sticky attachments, stage-bound cantrips,
  forbidden-word flagging, pack transfer, and the map safety scan.

### Known issues

- **Driver-callable turns on a map stage still do nothing.** The stage sets
  `_gitv_driver_callable`, but only `_run_driver_callable_loop` in `proxy.py`
  reads it and the map branch never reaches it; `build_tool_notification` is
  never called either, so the model is not told the tools exist. Wiring it up
  means teaching the loop to forward through a stage's failover chain rather
  than one url/headers pair. A configured stage now logs a warning instead of
  silently doing nothing.

## [0.20.2] - 2026-08-18

### Fixed

- **The docker target had no working mock upstream, so it had never passed.** Three
  gaps stacked on each other. `provision-docker.sh` never started the mock at all --
  that block existed only in the posix provisioner. `mock_upstream.py` binds loopback,
  and its docstring assumes the instance reaches it *at* 127.0.0.1, which is true for
  a native install and false from inside a container, where 127.0.0.1 is the
  container. And the seeded endpoint hardcoded 127.0.0.1 whatever the target was. The
  result was 30 x `proxy connection error` against a port nothing was listening on. The
  docker provisioner now starts the mock on `0.0.0.0` and the seeded endpoint points at
  an address the container can route to, rather than adding `extra_hosts` to a shipped
  compose file for the convenience of testing it.
- **Docker teardown left work behind.** It only ran `compose down`, which never touches a
  host-side process, so the mock upstream would have been orphaned on every run --
  the same thing that let a stale mock silently serve an entire green macos run. A
  failed `compose up` also left a container in state `Created`, plus its network, behind
  after teardown reported success. Both are now cleaned up.
- **The docker target could never start while the linux target existed.** Both took
  their port from a single global `GITV_PORT`, but the linux test box is a container
  running on the docker host and publishes that port on the host network, so compose
  failed with "port is already allocated". That is structural, not a stale process:
  no teardown could clear it. Ports are now resolvable per target via `<TARGET>_PORT`,
  the same precedence `<TARGET>_SSH_JUMP` already used.
- **flow_test could fail on a connection the server had already closed.** uvicorn
  retires an idle keep-alive connection after 5s; the client held no such limit, so a
  request could be written into a socket nobody was reading and then wait out its full
  read timeout for a reply that could not arrive. Seen once on linux, where
  `POST /api/endpoints` was absent from uvicorn's access log entirely while the server
  stayed healthy and served every later request. The client now expires idle connections
  after 2s, so it gives up on them before the server does.
- **The certificate/LAN-address check could block for 35 seconds on macOS.**
  `get_local_ips()` resolves the machine's own hostname, and a Mac's default hostname
  is an mDNS `.local` name. Under a Homebrew Python that lookup spends 35 real seconds
  before failing with EAI_NONAME, because that interpreter does not resolve `.local`
  through the system resolver; Apple's own python3 answers the identical call instantly,
  so whether it blocked depended on which interpreter the deploy script found. 35s is
  longer than the status cache's 30s TTL, so every poll from the admin UI re-entered
  the block and the cache could never get ahead of it. `getaddrinfo` takes no timeout
  and `socket.setdefaulttimeout` does not apply to it, so the lookup now runs in a
  daemon thread and is abandoned after 2s. Nothing is lost when it is: the lookup only
  adds interfaces off the default route, and the UDP probe already returns the primary
  address. Measured on the affected machine: 35.01s to 2.01s, same result.
- **The certificate-generation failure branch was unreachable in `deploy-linux.sh` and
  `deploy-macos.sh`.** `... || true` forces the enclosing `if` compound to exit 0, so
  the `CERT_STATUS=$?` on the next line always read 0 and the `else` branch that
  reports a failed certificate could never run -- which is exactly the bug the comment
  directly beneath it claimed to have fixed in 0.20.0. The status is now seeded and set
  by the failing command itself, which still keeps `set -e` from aborting the install.
- **The test harness could not start on the interpreter it documents as its fallback.**
  `harness.py` states it is stdlib-only so it can run before any virtualenv exists, and
  `remote-test.bat` falls back to whatever `python` is on PATH -- but it imported
  `datetime.UTC`, which is 3.11+. On a machine whose PATH python is 3.10 the harness
  died on import before doing anything. Uses `timezone.utc`, equivalent and available
  since 3.2.
- **A run could pass green while being served by an orphan from a different run.**
  When a stale mock upstream already holds the mock port, the one the run starts dies
  with `Address already in use`, provisioning still reports success, and every test
  then exercises the older process. A macos run went 14/14 and 8/8 against an orphan
  from an aborted run five hours earlier; only the log scan noticed, and only because
  the dead process left a traceback. `up` now refuses to provision when the mock port
  is already serving, and says which run to tear down.

## [0.20.1] - 2026-08-18

### Changed

- **The lockfile regeneration commands are documented in `README.md` itself** rather
  than by cross-reference to an internal document end users never receive. The deploy
  and update scripts told an operator to regenerate a lockfile by pointing at a file
  that is not in the distribution, so the error message was unactionable for exactly
  the person seeing it. `README.md` > Dependency Lockfiles now carries all three
  `uv pip compile` invocations -- including the one for `main.txt`, which had never
  been written down anywhere but the lockfile's own header comment.
- `.dockerignore` excludes root-level Markdown by pattern instead of naming files one
  at a time, keeping `README.md`, the only one the image copies.
- **An expanded `\t` escape had corrupted the documented harness command.**
  `.\testing\harness.env` was written with a real tab, which also ate the
  `t`, in both `CHANGELOG.md` and `README.md` -- the published command did not work if
  copied. `tests/test_harness.py` now asserts no shipped document contains a literal tab.
  Same corruption class as the stray CR caught in 0.20.0, in prose rather than in a script.

## [0.20.0] - 2026-08-18

### Added

- **Admin banner when the HTTPS certificate no longer covers this machine's LAN address.** A certificate is pinned to the IP addresses it was issued for, so a router reboot that reissues DHCP leases silently breaks every client — the server still starts normally, and nothing reported the cause. On startup and every 5 minutes thereafter, GitInTheVan compares the IP SANs of the certificate uvicorn is actually serving against the host's current private IPv4 addresses, and shows admins a banner when they no longer intersect. Also logged as a startup `WARNING`, alongside the existing firewall check.
- The banner leads with the remedy that **preserves existing trust**: putting the machine back on its old address via a static IP or DHCP reservation makes the current certificate valid again. Regenerating is presented as the fallback it is, with the cost stated — every client device has to trust the new certificate again. Nothing about this feature generates, rotates, or modifies a certificate.
- **One-time acknowledgement.** A checkbox gates an *Acknowledge* button; dismissing hides the banner for the life of the process. The acknowledgement is deliberately in-memory rather than persisted, so a restart that still finds the problem raises it again. It is also scoped to one specific mismatch by fingerprint — if the address changes *again* after being dismissed, the banner returns rather than staying silenced.
- New endpoints `GET /api/admin/ssl/ip-check` and `POST /api/admin/ssl/ip-check/acknowledge` (admin-only; the acknowledgement is audit-logged).

### Added — Cross-platform test harness

- **`testing/` provisions a throwaway install on any target, tests it, archives the logs, and deletes itself.** `deploy-macos.sh` and `deploy-linux.sh` had never actually been executed — syntax-checked only, an open item since July — and the Dockerfile's hash-verified build had never been run either. Verifying a branch was a manual afternoon per platform, on machines holding real work. It is now one command per target:

  ```
  remote-test.bat -env .\testing\harness.env -target linux -branch main all
  ```

- Targets are `macos`, `linux`, `docker` (image build + compose, run directly on a Docker host — nothing nested), and `windows` (where `TARGET_WINDOWS=localhost` skips SSH entirely). Configuration lives in a gitignored `testing/harness.env`; `testing/harness.env.example` is committed.
- **One orchestrator with chained subcommands**, not a pile of scripts: `up`, `test`, `hold`, `logs`, `down`, and `all`. `up test hold` leaves the instance running so it can be exercised by hand from anywhere on the network; `logs down` finishes the job, from a later session if need be — run state is persisted to `testing/runs/`.
- **The real deploy scripts are called, unmodified.** The end-user install path is what is under test, so the harness backgrounds them and decides readiness by polling `/health` until it answers twice, rather than adding a CI-only flag that would test a different code path. Two responses, not one: the updater's maintenance page binds the same port and answers every path. The deploy exit code is not trusted alone either — it exits `0` when the port is already in use.
- **A mock upstream is the default.** `testing/remote/mock_upstream.py` is a stdlib-only OpenAI-compatible stub (streaming and non-streaming) started on the target. `Endpoint.api_key` is plaintext at rest, so replicating real endpoints would copy live billable credentials onto throwaway machines; `-replicate` remains available when a real provider is genuinely needed, and archived logs are scrubbed of credential-shaped strings either way.
- **Teardown is gated four ways**, because it deletes directories on machines holding real repositories. A run directory is always `<FOLDER>/_gitv-testruns/<run-id>/`, and `down` refuses unless the path contains that marker directory, contains its own run id, is not the configured parent/drive root/`/`/`~`, and carries a `.gitv-testrun` file **on the target** whose contents match the run id — verified immediately before removal, so a stale local state file cannot aim a delete at the wrong directory. Archived logs are never touched.
- 29 tests in `tests/test_harness.py` covering config parsing, every teardown refusal path, log redaction and scanning, and run-state round-tripping. Also asserts that the example config's `ADMIN_PASSWORD` satisfies the app's own password rules, and that shipped scripts keep their line endings.

### Fixed — deploy-linux.sh / deploy-macos.sh never started the server

Found on the first ever real execution of these scripts, via the harness's `linux` target. Neither had been run before — they were syntax-checked only — so nothing had caught any of this.

- **The server was never started on a clean machine.** Both scripts run `set -e`, then ran the "is port 8000 already in use" probe as a *bare command* and inspected `$?` on the following line. Under `set -e` that line is unreachable: a bare command exiting non-zero terminates the shell immediately — and non-zero is what this probe returns when the port is **free**, i.e. the normal case. The script printed `GitInTheVan is starting…`, printed the full "open this URL in your browser" banner, and then exited silently without ever running `app.main`. The probe now lives inside the `if` itself.
- **Deno and Node download failures killed the script instead of reporting.** The same pattern appeared four more times: a bare `curl … -o …` followed by `if [ $? -ne 0 ]`. A failed download terminated the script before its own error branch — including the portable-Node fallthrough added in the 2026-07-12 resilience pass, which could therefore never have run. All four are now `if ! curl …; then`.
- **The port check and the startup banner both hardcoded 8000** while the app binds `GITV_PORT` from `.env`, so any non-default install probed the wrong port and printed a URL that did not work. Both now read the configured port.
- `tests/test_harness.py::TestShellScriptErrorHandling` fails on any `[ $? -eq ]` or `[ $? -ne ]` in a `set -e` script, and asserts the deploy scripts read `GITV_PORT` and end by starting the server.

### Fixed — test harness

- **A `~` in a target folder broke provisioning.** Remote paths are quoted for the shell, and quoting defeats tilde expansion: `mkdir -p '~/github/x'` created a directory literally named `~`, while `scp` performed its own expansion and wrote to the real `$HOME`. The two disagreed and the upload failed. The harness now resolves `~` against the target's `$HOME` once, up front, so a single absolute path is used everywhere.
- **The SSH destination is no longer assumed to be the HTTP host.** An `ssh_config` alias is not resolvable by anything but `ssh`, and an instance running inside a container is published on that container's *host*. `<TARGET>_HTTP_HOST` covers both.
- **Jump hosts are resolved per target** (`<TARGET>_SSH_JUMP`, or `-jump` on the command line, falling back to `SSH_JUMP`). A single global jump would have routed directly reachable machines through the bastion.

### Fixed — docker-compose

- **The published port was hardcoded at `8000:8000` in all four compose files**, so the container could not run on a host already using that port without editing the file. This is the same limitation the deploy scripts shed in 0.19.0 when they gained a port argument; compose kept it. Now `${GITV_PORT:-8000}:8000` — the default is unchanged, so existing users see no difference.
- **`GITV_SECRET_KEY` defaulted to the public placeholder** (`${GITV_SECRET_KEY:-change-me-in-production}`), handing every container the signing key that is published in this repository. It now defaults to empty, which lets the app generate and persist a real key into `data/` — a volume all four files already mount, so it survives container recreation.
- 13 tests in `tests/test_compose.py` cover both, plus the `./data` mount that the generated key and the database depend on. Found by running the real container rather than by reading the files.

### Fixed — found by the first real harness runs

- **`set_env_value()` crashed on any Windows path containing a regex escape sequence.** `re.sub` parses its replacement as a *template*, so the `\g` in `E:\github\...` was read as the start of a `\g<name>` group reference and raised `re.error: missing <`. The deploy scripts call this to record `GITV_DENO_PATH`, so on an affected machine the write failed and the `.env` plumbing added in 0.17.1 silently did nothing — the app kept working only because `_find_deno` falls back to the local `.deno/` directory. A backslash followed by a digit was worse than a crash: it would have expanded to a capture group and written a corrupted path. The replacement is now a callable, which `re` substitutes literally. Found by the cross-platform harness on its first successful Windows deploy, in a code path the unit suite had covered only with POSIX-style values.
- **The harness hung indefinitely on Windows after a successful provision.** `subprocess.run(capture_output=True)` reads its pipes until EOF, and EOF only arrives once *every* inherited copy of the handle is closed — the deliberately-detached server and mock upstream held them open forever. The instance was healthy and the provisioner had exited cleanly, but the orchestrator never returned. Command output now goes to temporary files, which carry no such requirement. The same inherited handles then blocked temp-directory cleanup, so that is now non-fatal.
- **PowerShell aborted a successful `git clone`.** Under `$ErrorActionPreference = 'Stop'`, Windows PowerShell 5.1 turns *any* stderr output from a native command into a terminating error, and `git` writes ordinary clone progress to stderr. Native commands are now invoked through a wrapper that judges them by exit code alone.

### Fixed

- **`scripts/flow_test.py` reported success no matter how many test groups failed.** `main()` printed a summary and returned, never calling `sys.exit`, so the exit code was always `0`. Any automation reading that code — including the new harness — would have treated a total failure as a pass.
- **Two corrupted paths in the Windows deploy and update scripts.** `"%GITV_ROOT%
equirements\dev.txt"` had been written as `"%GITV_ROOT%equirements\dev.txt"`: the `
` was consumed as a carriage-return escape while the file was being edited, silently eating the `r`. Both scripts would have failed their dependency install. `tests/test_harness.py` now asserts no shipped script contains a stray CR — the usual checks did not catch this, because the file still reported CRLF endings and had no bare LF lines.

### Changed

- **End users no longer receive the development dependency tree.** The deploy and update scripts install `requirements/main.txt` (71 packages); `--dev` selects `requirements/dev.txt` (97) for contributors. Verified safe: nothing in `app/` imports `pytest`, `ruff` or `pip-audit`, the admin-facing Diagnostics endpoint is pure Python and database queries, and the only subprocess the app spawns is the Deno cantrip sandbox. `scripts/flow_test.py` needs only `httpx` plus the standard library, so the harness can exercise the full pipeline against a genuine end-user install.

### Added — Supply chain: hash-pinned dependency lockfiles

- **The transitive dependency tree is now locked and hash-verified.** Direct dependencies were pinned with `==`, but that constrains nothing below them: `pip install -e .` re-resolved the whole tree against PyPI on every deploy and every update, on every user's machine. `litellm` alone pulls in ~90 packages. That is precisely the surface a compromised or typo-squatted transitive package relies on, and it was the one place this project's otherwise strict pinning did not reach. The frontend never had the problem — `package-lock.json` carries integrity hashes and every script uses `npm ci`.
- `requirements/dev.txt` (97 packages, used by all six deploy/update scripts) and `requirements/docker.txt` (74 packages, used by the `Dockerfile`) pin every package in the tree to an exact version and sha256. Installs use `--require-hashes`, which fails closed on any artifact whose hash does not match. Generated with `uv pip compile --universal`, so one lockfile carries environment markers valid on Windows, macOS and Linux — without `--universal`, a lock generated on Windows silently drops `uvloop` and every Linux/macOS install loses it.
- Because `--require-hashes` cannot be combined with an editable install, the app installs in a second step as `-e . --no-deps`, which also stops pip re-resolving the tree it just verified. The Dockerfile drops `-e ".[postgres,mysql]"` for the same two-step pattern, so dev tooling (pytest, ruff, pip-audit) no longer ships in the image.
- Scripts now invoke pip as `python -m pip` rather than the `pip` executable. `pip-audit` pulls `pip` itself into the dev lock, and on Windows a running `pip.exe` cannot overwrite itself — the lockfile install failed with `To modify pip, please run...` on every Windows deploy and update. The bootstrap pin was also raised to `pip==26.2.1` to match the lock so no self-modification is attempted at all.
- Verified by building a throwaway virtualenv, installing entirely through `--require-hashes`, and running the full suite against it: 748 passed. Both lockfiles are byte-for-byte reproducible from the commands documented in README.md.
- 9 new tests in `tests/test_dependency_pinning.py`: locks exist and are populated, every entry carries a sha256, lock and `pyproject.toml` agree (so a stale lock cannot silently reinstate a version we patched), no script installs extras editably, editable installs use `--no-deps`, the bootstrap pip pin equals the locked pip, and no script calls the pip executable directly. The bootstrap-pip test was confirmed to fail when the bug is reintroduced.

### Security

- **The JWT signing key defaulted to a value published in this repository.** `GITV_SECRET_KEY` fell back to the literal `change-me-in-production`, and `.env.example` shipped that same value, so any install that followed the documented setup without editing it signed session tokens with a key anyone can read off GitHub. Not an instant takeover — `require_admin` re-checks the database rather than trusting the token's `is_admin` claim, and user ids are UUID4 — but anyone who learned a single user id could then mint tokens for that user, with an expiry of their choosing, surviving password changes. The server now generates a random key on first start and persists it to `data/secret_key` (inside the Docker volume, excluded from release zips); an explicitly set `GITV_SECRET_KEY` always takes precedence and is never overridden. **Existing sessions are invalidated once on upgrade — everyone must log in again.** `.env.example` now ships blank.
- **Dependency audit (`pip-audit`, `npm audit`) — 10 Python and 1 npm advisory resolved.** `cryptography` 48.0.1 → 50.0.0, `aiohttp` 3.14.1 → 3.14.3 (newly pinned; reachable as an HTTP client against upstream endpoints), `pyasn1` 0.6.3 → 0.6.4 (newly pinned), and `nanoid` pinned to 3.3.18 via `overrides`, matching the existing `postcss` treatment rather than `npm audit fix`, which would re-resolve ranges. `ecdsa` PYSEC-2026-1325 remains: upstream has no planned fix, and no ECDSA path is reachable because JWTs are HS256 with an explicit algorithm allowlist — documented as accepted risk in `Planning/security-control-document.md`.

### Fixed

- **`generate_self_signed_cert()` overwrote the live CA and its private key regardless of the path it was asked to write to.** The leaf honoured the `cert_path` argument but the CA was written to the module-level `data/ssl/ca.pem` and `ca-key.pem` unconditionally — so any call with an explicit path, which is every call the test suite makes, replaced the real CA. Because clients trust the *CA*, this silently invalidated every device that had already been provisioned, and left `data/ssl/` holding a CA that had not signed the leaf being served, so the `ca.pem` offered for download no longer validated the connection. The CA is now written beside the leaf it signed; in production `cert_path` defaults to `data/ssl/cert.pem`, so the destination is unchanged. `tests/test_ssl.py` asserts the live CA files are byte-identical after a generate call targeting a temp directory.

### Notes

- Detection only fires when the certificate *has* IP SANs and none of them is an address the host currently holds. A hostname-only certificate is never flagged (LAN IP coverage was never requested), and a certificate listing addresses the host no longer has is fine as long as one still matches — this keeps virtual adapters (Hyper-V, WSL, Docker) from producing false alarms.
- The certificate's SANs are snapshotted once per process, because uvicorn holds the certificate it started with. Regenerating therefore does *not* clear the banner until the server is restarted onto the new certificate — which is correct, since the old one is still being served until then.

## [0.19.1] - 2026-08-07

### Fixed

- **`'netstat' is not recognized` left the server unable to restart after an update (Windows).** The maintenance page added in 0.17.0 binds the server's port for the whole update, and the only code that ever released it was a bare `netstat` call in the final step. `netstat` lives in `C:\Windows\System32`, and on a machine whose `PATH` no longer contains that directory the lookup fails, the maintenance page keeps the port, and the real server can never bind it again — on that run or any later one. The same failure silently skipped the "stop the old server" step, so extraction ran against a live install. 0.16.1 was unaffected only because it had no maintenance page. The update and deploy scripts now prepend the Windows system directories to their **own process** `PATH` (this is the `cmd.exe` environment block — not `setx`, no registry key, and nothing outside the running script), the maintenance page records its PID and is stopped by PID rather than by scanning, and the port scan that remains as a fallback calls `netstat`, `findstr`, and `taskkill` by absolute path. GitInTheVan has never modified the system `PATH`; if `C:\Windows\System32` is missing from yours, that predates this app and is worth repairing separately.
- **The same single point of failure on macOS and Linux.** The maintenance page was torn down with `lsof`, which is not installed on many minimal distributions. Teardown is now PID-based, and the fallback scan tries `lsof`, `ss`, then `fuser` instead of treating one missing tool as fatal.
- **A port scan could kill an unrelated process.** `findstr ":8000.*LISTENING"` is a substring match, so with `GITV_PORT=800` a listener on `8001` also matched and was killed. The pattern is now anchored to the local-address column.
- **`kill` failed outright when a server listened on both IPv4 and IPv6.** `PID=$(lsof -ti:...)` returns two PIDs in that case and `kill "$PID"` rejects the multi-line argument, killing neither. The Unix scripts now iterate over every PID returned.

### Recovering an install already stranded by this bug

The updater always runs the *currently installed* version's script, so an install sitting on 0.18.0 will run 0.18.0's broken script on its next update. Those installs need one manual pass. Both a stale server and the maintenance page may be holding the port:

1. Stop them. `netstat` is unavailable on these machines, so use CIM by absolute path:
   ```
   C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*_maintenance_server.py*' -or $_.CommandLine -like '*app.main*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
   ```
   Task Manager → Details → enable the *Command line* column works too.
2. Delete `data\_maintenance_server.py`, `data\auto-update.bat`, and any stale `data\gitv.pid`. **Do not delete `data\update-chain.json`** — it holds the frozen upgrade plan.
3. Check whether the update actually landed: the top `## [x.y.z]` header of `CHANGELOG.md`, and the tail of `data\updater.log`. Files are extracted before the step that fails, so the new version is usually already on disk.
4. Start the server (`.venv\Scripts\python -m app.main`). A pending hop resumes on its own, or use Admin → Update → *Retry this step*.

## [0.19.0] - 2026-08-06

### Fixed

- **`no such column: skills.budget_weight` on any database upgraded from before 0.18.0.** 0.18.0 added `budget_weight` to `app/models/skill.py` without a migration. `Base.metadata.create_all` only creates *missing tables* and never alters an existing one, and the `skills` table is created by migration `032` (shipped in 0.15.x), so the column existed on fresh installs and was absent on every upgrade — failing on the proxy hot path via `load_skills_for_endpoint`. Migration `042_add_skill_budget_weight` adds it. This was initially misdiagnosed as a multi-version-jump problem; it was not, it broke a single-hop 0.16.1 → 0.18.0 upgrade too.

### Added — Chained upgrades

- **Multi-release upgrades install one release at a time.** Each release only guarantees it can migrate the database from the release immediately before it, so `POST /api/admin/update/execute` now freezes an ordered plan of single-release hops and works through it, restarting after each. 0.15.42 → 0.18.0 becomes 0.16.1 then 0.18.0.
- **The plan is frozen at confirmation time and never re-resolved.** An admin who approves an upgrade to 0.18.0 is not carried to 0.19.0 because it was published mid-chain. Stored in `data/update-chain.json`, which survives extraction because `data/` is gitignored and absent from the release zip.
- **Resume is driven by the newest installed code**, from the app lifespan after `init_db()`. Hop 1 uses the previously installed version's script; every later hop is launched by the version that just booted, so a bug in the chaining logic is fixable rather than frozen into every affected user's install.
- Readiness is detected by self-polling `/health` and requiring a JSON `{"status": "ok"}` twice. A listening port proves nothing — the update script's maintenance page binds the same port and serves HTML for every path.
- Safety rails: one attempt counter per hop persisted *before* launch (a hop that kills the process still burns an attempt), halt on a version that did not advance, 7-day idle expiry, refusal to start a second chain, and refusal to interpret a chain file written by a newer schema version.
- New endpoints `GET`/`DELETE /api/admin/update/chain` and `POST /api/admin/update/chain/resume`; the Admin → Update tab shows live step progress and, on failure, the log tail with *Retry this step* / *Discard plan*.
- `GITV_AUTO_UPDATE_CHAIN_ENABLED=false` disables automatic resume (useful under `uvicorn --reload`).

### Added — Schema repair and recovery

- **`app/services/schema_repair.py`** runs once per database on startup, reflecting the live schema against `Base.metadata` and additively repairing missing columns, so drift we have not found is caught too. It takes a backup first and aborts if the backup fails, verifies before recording completion, and records its marker in the `_migrations` table rather than a file — making the flag database-scoped, so restoring a pre-0.18.0 backup correctly re-triggers it. Read-only status at `GET /api/admin/schema-repair`.
- **`scripts/chain-update.py`** — a stdlib-only, single-file upgrader for installs on 0.15.x–0.18.0, whose frozen updater cannot chain itself. Backs up, downloads each pinned release in order, applies its migrations, and verifies the version advanced. Also the repair path for a stalled in-app chain.

### Changed

- `get_current_version()` reads `CHANGELOG.md` (with `importlib.metadata` as a required fallback — the Docker image does not ship the changelog). The changelog reflects the code actually on disk; editable-install metadata is stale until `pip install -e` re-runs.
- The updater lists releases via `/releases?per_page=100` with `Link`-header pagination and a 15-minute cache, replacing `/releases/latest`. Drafts and prereleases are excluded.
- `FastAPI(version=...)` is derived from the changelog; it had been hardcoded at `0.16.1` and published on `/openapi.json` three releases out of date.
- Update scripts: `--auto` flag (suppresses the Windows `pause` calls, which block forever under `CREATE_NEW_CONSOLE` with stdin detached), a port argument replacing hardcoded `8000` (chaining was broken on any non-8000 install), an `ERR` trap so a `set -e` abort is recorded instead of leaving the maintenance page up forever, `updater.log` rotation into `data/update-logs/` so each hop keeps the previous hop's evidence, per-hop database backups pruned to the newest 10, and `copy /Y` plus seconds in the Windows backup filename. New arguments have defaults so a new app version driving an old script — which happens on hop 1 of every upgrade — still works.
- The server's stdout no longer inherits the update script's `tee`, so `updater.log` stops collecting every line the server prints for its entire lifetime.

### Changed — Supply chain (dependency pinning)

- **`frontend/package.json` pinned exactly.** All eight dependencies used `^`/`~` ranges. Versions are unchanged — every range already resolved to its floor.
- **All deploy and update scripts use `npm ci`, not `npm install`.** `npm install` re-resolves ranges against the live registry and rewrites the lockfile, so the committed lock gave no protection on the path that runs unattended on every user's machine. `npm ci` failures fall back to the existing build rather than to `npm install`.
- `postcss` pinned to `8.5.26` via `overrides` (GHSA-r28c-9q8g-f849, GHSA-fxqj-rqcc-2cmp; was 8.5.15 transitively via vite). `npm audit` now reports 0 vulnerabilities.
- The `pip install --upgrade pip` in all six scripts is pinned to an exact version.
- `tests/test_dependency_pinning.py` enforces all of the above, including that no script uses `npm install` and that Deno is never fetched from `releases/latest`.

### Added — Tests

- `tests/test_migrations.py::TestMigrationCoverage` statically asserts that every model column on a migration-created table has a migration. Verified to fail on exactly `skills.budget_weight` with `042` removed.
- `tests/test_skills.py::TestSkillQueryOnUpgradedDatabase` and `tests/test_schema_repair.py` build the schema the way an *upgrade* produces it (migration DDL as shipped) rather than via `create_all`, then run the real failing query. Both include a vacuity check asserting the fixture still reproduces the broken state — the existing `create_all`-based fixtures structurally could not catch this bug.
- `tests/test_updater.py` covers chain planning (including the reported 0.15.42 case), state-file handling, `execute_update()`'s previously untested happy path, startup reconciliation, readiness detection, and plain-text guard rails over the shell scripts.

### Fixed — Test suite gaps found by mutation testing

Twenty-two behaviours were deliberately broken to check the suite noticed. Nine did not, and are now covered:

- **Failover chain selection had no direct coverage.** `_build_failover_chain` could be stripped of its `user_id`, `enabled` and `role_tag` predicates, and have its ordering reversed, with the suite still green — the existing tests only ever used endpoints that were all enabled, all one user's, and all one tag. The `user_id` gap meant a cross-user endpoint leak would not have been caught. `tests/test_failover.py::TestFailoverChainConstruction` covers all four.
- **`require_admin` had no coverage.** Admin-route tests used an unauthenticated client, which `get_current_user` rejects with 401 before the admin check runs, so removing the `is_admin` gate entirely broke nothing. `tests/test_auth.py::TestAdminAuthorization` now drives a logged-in non-admin against nine admin routes.
- **Forbidden-word scanning had no coverage.** `test_forbidden_words.py` tested only CRUD; `_scan` — case folding, regex handling, occurrence counts, invalid-pattern tolerance — was entirely untested. Twelve tests added.
- **Skill endpoint scoping was untested.** `test_attach_and_detach` asserted `len(skills) == 1` against a single endpoint, so it passed with the `endpoint_id` filter removed. Now covered with two endpoints, two users, and at the service layer as well as the route.
- **Schema repair could mark itself complete over unrepaired drift** without any test objecting, which would have permanently stranded a database. Now covered, including that a withheld marker lets the next boot retry and succeed.

Also: 22 local `client`/`admin_client` fixtures that merely duplicated `tests/conftest.py` were removed (project testing standards); six that genuinely yield a different shape were left. Test-suite runs no longer write into the real `data/` directory — `schema_repair.py`'s log path is module-relative and was appending to the developer's live install.

### Migration

- `042_add_skill_budget_weight`: `ALTER TABLE skills ADD COLUMN budget_weight REAL DEFAULT 1.0 NOT NULL`. Additive, cross-dialect. Chain state is a file, not a table, so nothing else is added.
- Manual verification matrix (not automatable in CI): restore a real 0.15.42 install with a populated database on Windows and Linux and run `scripts/chain-update.py`; drive a 3-hop chain from 0.19.0 and confirm each hop fires and each hop's log is preserved; kill the machine mid-hop and confirm the chain reconciles rather than loops; hand-corrupt `data/update-chain.json` and confirm the server still boots; run with `GITV_PORT=8443` to exercise the port argument.

## [0.18.0] - 2026-07-15

### Added — Phase 16: Endpoint Tagging & Failover

- **Role tags and priority on endpoints**: each endpoint now carries a `role_tag` (`default`/`driver`/`navigator`/`writing`/`validation`/`rules`/`tool_use`/`custom`), a `priority` integer (1 = tried first), and an optional `custom_tag`. Endpoints sharing a tag form a failover chain
- **Automatic failover**: when an upstream endpoint fails — any HTTP status ≠ 200 (including 401, 404, 429, 500) or any exception (timeout, connection error) — the next endpoint in priority order is tried silently. Only total chain exhaustion returns a 503. Each candidate carries its own model, API key, provider, and bypass method, so a free OpenRouter key can fall through to a paid endpoint with a different model. The failover chain is eager-loaded (one DB query, session released before any upstream call) to protect the connection pool across long (up to 300s) upstream calls
- **Map tag-based endpoint resolution**: map stages can reference endpoints by `endpoint_tag` instead of a fixed `endpoint_id`. When a map is shared/imported, stages resolve to the importing user's endpoints matching the tag — no manual endpoint reassignment needed. Specific `endpoint_id` pin still honored for power users
- **Map stage failover**: `_forward_stage_llm` now has exception handling (ConnectError/Timeout) and iterates the candidate list with the same any-failure→next failover logic

### Added — Quick Wins

- **Skills/samples in Maps**: `MapStageResource.resource_type` now accepts `"skill"` and `"sample"`. Skills and samples attached to a map stage are injected per-stage via the existing `inject_skills`/`inject_samples` engine. Validator tightened to `Literal["lorebook","cantrip","skill","sample"]`; export/import branches added
- **Skills in context budget**: `Skill` model gains `budget_weight` (Float, default 1.0, matching cantrip/lorebook). `load_weighted_resources` returns a third list; `allocate_budget` accounts for skills in the weighted allocation. Skill router exposes `budget_weight` in create/update/response
- **Scenario summarization POST in Maps**: `run_map_pipeline` now calls `maybe_summarize_scenario(body_json, user_id, "post")` after the stage loop completes, matching the non-map pipeline. Maps previously skipped POST entirely (proxy early-returned); PRE already ran correctly

### Changed

- `RoutingResult` converted to a `@dataclass` with a `failover_chain: list[FailoverEndpoint]` field; the scalar fields (base_url, api_key, etc.) remain as the first candidate's values for backward compatibility
- `_resolve_default_endpoint` now orders by `priority ASC, created_at ASC` (was `created_at` only)
- `_apply_resubmission_strategy` strips `_gitv_*` keys before deep-copying (the failover chain holds non-serializable `FailoverEndpoint` objects)
- 11 new tests in `tests/test_failover.py` covering dataclass behavior, proxy failover (500→next, 401→next, all-exhausted→503, success-first→no-extra-calls, single-endpoint backward-compat), and endpoint tag/priority CRUD

### Migration

- `041_endpoint_tagging_failover`: adds `role_tag`, `priority`, `custom_tag` to `endpoints`; adds `endpoint_tag` to `map_stages`. Additive-only, cross-dialect `ADD COLUMN ... DEFAULT`

## [0.17.1] - 2026-07-15

### Fixed

- **Verification rules could not be activated by in-prompt `<#verify-name#>` tags**: `VerificationRule.tag` existed and the activation-tag parser supported the `verify` type, but `load_verification_config` filtered `is_active=True` at the DB level and never consulted message tags — so a tag-gated rule (`is_active=False` + tag) never loaded, and an untagged rule fired regardless of the prompt. The loader now follows the same pattern as lorebooks/cantrips: load all candidate rules, then filter via `should_activate_resource`. Tags are threaded from `proxy.py` (`body_json["_gitv_tags"]`) through `is_verification_enabled` and `run_verification_loop`
- **`GITV_DENO_PATH` in `.env` was inert**: pydantic-settings populates `Settings` fields only (it does not inject into `os.environ`), and there was no `deno_path` field to receive the value — so `_find_deno`'s `os.environ.get` always returned empty. Added a `deno_path` field to `Settings` (`config.py`) and `_find_deno` now consults `settings.deno_path` first, keeping the local `.deno/` fallback

### Added

- **Deploy scripts record the resolved Deno path in `.env`**: `deploy-windows.bat`, `deploy-linux.sh`, `deploy-macos.sh` now write `GITV_DENO_PATH=<resolved path>` to `.env` after installing Deno, via a new `set_env_value` helper in `app/services/env_sync.py` (also exposed as `python -m app.services.env_sync --set KEY=VALUE`). Both the running service and `pytest` now resolve Deno via this field
- **Fixture cantrips for portable testing**: `tests/fixtures/cantrips/keyword_lorebook.js` and `persistent_state.js` (repo-relative) replace the former hard-coded external `JanitorScripts` path. Real JanitorAI backward-compat is now opt-in via `GITV_JANITOR_SCRIPTS_DIR`
- **Real verification-loop integration test**: `test_verification_loop_runs_real_path` mocks only upstream HTTP (not `check_response`), so the real parse → strategy → retry path executes. Tag-activation is covered by `TestVerificationTagActivation` (tag-present fires, tag-absent does not)

### Changed

- **Test hygiene**: removed `try/except: pass` swallowed-setup fixtures across 6 test files (now reuse the shared `client` fixture with an asserted setup). All `update_admin_settings` size-limit tests now restore via `try/finally` so a failing assertion cannot leave global caps mutated

## [0.17.0] - 2026-07-12

### Added

- **Database Backup & Restore (Phase 21)**: Admin-initiated and scheduled database backups. Dialect-aware — SQLite uses the online backup API (`sqlite3.Connection.backup()`), PostgreSQL uses `pg_dump`, MariaDB/MySQL uses `mariadb-dump`/`mysqldump`. New Admin > Backup tab: configurable schedule (days, time, retention count), backup list with download/restore/delete, "Run Backup Now" button. Restore requires a two-step confirmation (short-lived token) and a manual server restart afterward — this is a best-effort convenience feature, not a production backup strategy for PostgreSQL/MariaDB deployments. New `backup_runs` table and `admin_settings` schedule columns (migrations 039-040). New `app/services/backup.py`; scheduler runs as a background `asyncio` task started in `lifespan()`
- **Admin Sitewide Banner**: `admin_settings.site_banner`/`site_banner_level` (info/warning/danger), new public `GET /api/site-banner` endpoint (no auth required — needed on the login page), new Admin > Global Caps > Site Banner card. Banner renders above all pages including Login via a new `siteBanner` Svelte store (migration 038)
- **Maintenance page during updates**: `update-windows.bat`/`update-linux.sh`/`update-macos.sh` now serve a minimal auto-refreshing "Update in progress" HTML page on port 8000 (via Python's `http.server`) between stopping the old server and starting the new one, so users see a clear status page instead of a connection error mid-update
- **Portable Python for deploy scripts**: all three `deploy-*` scripts now attempt a no-admin-required portable Python download (via [python-build-standalone](https://github.com/astral-sh/python-build-standalone), pinned release `20260623`/`3.12.13`) to `.python/` before falling back to a system package-manager install — mirrors the existing `.deno`/`.node` pattern. Verified end-to-end on real Windows and Ubuntu 26.04. If this download itself fails (e.g. no network access to GitHub), Ubuntu/Debian users may still need the deadsnakes PPA to get a working `python3.12` package, since it's no longer in Ubuntu 26.04+'s default repos — see `Planning/installation-guide.md` for the exact commands

### Fixed

- **Python 3.14+ silently accepted, then failing deep in pip's resolver**: all three deploy scripts previously accepted any `python3 >= 3.12` with no upper bound. `litellm` (pinned dependency) has no PyPI release supporting Python 3.14+, so a system defaulting to 3.14+ (confirmed: fresh Ubuntu 26.04) would pass detection and then fail with a confusing multi-hundred-line pip error. Scripts now check `3.12 <= version < 3.14` and print a clear message pointing at the real cause
- **`$INSTALLER_LOG` undefined variable** (`deploy-linux.sh`/`deploy-macos.sh`): env-sync and SSL-cert-generation output was redirected to a variable that was never set (the real log variable is `$LOG_FILE`); fixed at all 8 call sites
- **`unzip` not present on minimal Linux installs**: Deno download extraction and `update-linux.sh`'s zip extraction now fall back to the venv's Python `zipfile` module when `unzip` is unavailable (confirmed: fresh Ubuntu 26.04 does not ship `unzip` by default)
- **npm/vite child processes couldn't find `node`** when using the portable `.node/` install with no system-wide Node.js: all four scripts (`deploy-linux.sh`, `deploy-macos.sh`, `update-linux.sh`, `update-macos.sh`) now prepend the portable Node's `bin/` directory to `PATH` before invoking npm, instead of relying on the absolute path used to launch npm itself (which isn't inherited by npm's own child processes, e.g. vite's `env node` shebang). Removed a silent fallback-to-bare-`npm` in the deploy scripts that could mask this error or pick up an unrelated npm (e.g. a Windows install visible through WSL interop)
- **`create_log` → `log_action`**: a pre-existing bug in `app/routers/admin.py`'s `/ssl/generate` endpoint called a function (`create_log`) that doesn't exist in `app/services/audit.py` (the real function is `log_action`) — found while adding audit logging to the new backup endpoints, which had copied the same mistake. Fixed at all 4 call sites

### Verified this session

- `deploy-linux.sh` and `update-linux.sh` executed end-to-end (not just syntax-checked) for the first time, against a scratch copy in a real Ubuntu 26.04 environment — full cycle from Python detection through server startup and `/health` confirmed working
- Site banner and backup/restore UI exercised end-to-end in a real browser session against a scratch database

## [0.16.1] - 2026-07-12

### Fixed

- **`deploy-windows.bat` line endings**: the file was stored with LF-only line endings, which certain non-interactive `cmd.exe` invocations parse incorrectly, corrupting execution from line 1 onward (`SETLOCAL`, `cd /d`, etc. misread as broken commands). Converted to CRLF, matching the standard format for Windows batch files. This was the actual root cause of a reported "Python not detected" failure — the Python-detection code itself was not the problem
- **Blocking prompts in all three `deploy-*` scripts**: the Python-install-offer prompt (`set /p` / `read -p`) and the Node.js install-method menu had no timeout, so a script run with no attached console/TTY hung indefinitely. `deploy-windows.bat` now uses `choice /t 20 /d N`; `deploy-linux.sh`/`deploy-macos.sh` now use `read -t 20`; both default to declining on timeout. The Node.js menu is now fully automatic (portable download, then package manager, then existing build) with no prompt
- **Unterminated quotes in `deploy-linux.sh`/`deploy-macos.sh` startup banners**: three consecutive `echo` lines were missing closing quotes, causing the following lines to be swallowed as literal text into one string instead of executing as separate commands

### Changed

- All three `deploy-*` scripts now check for an existing `.venv` first before running system-wide Python discovery, matching the simpler pattern already used by the `update-*` scripts — skips the more failure-prone discovery path entirely on any machine that's already been set up once

## [0.16.0] - 2026-07-12

### Added

- **Content write-path hardening (Phase 19)**: admin-configurable size limits for memory (`max_memory_size_mb`), cantrip code (`max_script_size_kb`), rules/skills (`max_rule_size_kb`), and lorebooks (`max_lorebook_size_kb`, enforced as aggregate content per lorebook); new `app/services/sanitization.py` (control-character stripping, zero-width-character/blocklisted-URL/prompt-injection-marker flagging on write and again immediately before LLM injection); new `app/services/content_guard.py` shared helper wiring size checks, sanitization, and audit logging into lorebook, cantrip, verification rule, memory, scenario rule, skill, memory rule, and forbidden-word write endpoints
- **Safety scanner coverage extension**: `app/services/safety_scanner.py` gains obfuscation/smuggling pattern detection (`atob()`, chained hex/unicode escapes, chained `String.fromCharCode()`, long base64-like blobs, prototype-pollution patterns, `new Worker()`/`serviceWorker` sandbox-escape attempts) and is now wired into direct cantrip/lorebook create/update endpoints, not just content-pack installs
- **Deno sandbox explicit deny flags**: cantrip execution now passes `--deny-net --deny-read --deny-write --deny-run --deny-env --deny-ffi --deny-sys --deny-import` explicitly instead of relying on the absence of `--allow-*` flags — behaviorally unchanged, auditability improvement
- **CORS deployment-mode warning**: startup log warning when `GITV_CORS_ORIGINS=*` is combined with `GITV_BEHIND_PROXY=true` or `GITV_GENERATE_CERTS=false`
- **Admin > Security URL blocklist**: `admin_settings.url_blocklist` (comma-separated domains) used by the sanitization checks above
- New `Planning/security-control-document.md` — living record of every security control, why it exists, and what alternatives were rejected

### Changed

- Dependency version pinning policy: every dependency in `pyproject.toml`/`frontend/package.json` pinned to an exact version; Deno binary version pinned (`v2.8.3`) in `Dockerfile` and all deploy scripts instead of tracking `releases/latest`
- Dependency audit remediation (`pip-audit`): bumped `starlette` (transitive, DoS + host-header issues), `cryptography` (transitive, bundled OpenSSL CVE), `pydantic-settings` (symlink traversal, feature not in use here) to patched versions. `ecdsa`'s known timing-attack CVE has no upstream fix and is accepted as a risk — this app signs JWTs with HS256, never exercising the vulnerable code path
- Migrations 036 (`add_content_size_limits`) and 037 (`add_url_blocklist`) added to `admin_settings`
- Deleted `Planning/Dependency Supply Chain Security Review.md` — contained fabricated CVE citations and irrelevant sources, replaced by the real `pip-audit`/`npm audit` results above

### Fixed

- **Test isolation gap**: `tests/conftest.py` was missing `app.services.scenario_summarizer` from its list of modules patched to use the isolated in-memory test database — the only one of 15 service modules with this gap. Tests exercising scenario summarization were silently querying whatever database `DATABASE_URL`/`.env` pointed at instead of the test database

## [0.15.42] - 2026-07-09

### Added

- **Collapsible cards**: Cards on Settings, Admin (Global Caps tab), Memories, Verification (Forbidden Words tab), Dashboard (Quick Start), Endpoints, and Cantrips can be individually collapsed/expanded. State persists across sessions via localStorage. Expand All / Collapse All buttons on applicable pages
- **Per-card collapse for Cantrips**: Each cantrip card has a toggle that hides description and hook/order/timeout details
- **Nested collapse for Endpoints**: Each endpoint card collapses details, with a separate toggle for API keys list. Expand/Collapse All controls both levels
- **Scroll position preservation**: All list pages (Lorebooks, Cantrips, Endpoints, TagGroups, Skills, Verification, Memories, Maps) preserve scroll position after mutations (toggle, delete, save) using anchor-based tracking
- **Multi-line syntax highlighting fix**: CodeEditor now highlights the full code block at once instead of per-line, correctly rendering multi-line comments, template literals, and other multi-line tokens

### Fixed

- **Auto-update process launch**: Fixed `CREATE_NEW_CONSOLE` flag for Windows so the update batch file gets a real console window (previous flags caused silent hangs)
- **Auto-update self-deletion**: Fixed batch file crash when deleting itself while still executing — server now starts in a detached process before cleanup
- **Auto-update delay command**: Replaced `timeout` with `ping` for no-console compatibility
- **Verification tester rule_id**: Fixed `rule_id` not being sent in test requests, causing "Either prompt or rule_id must be provided" error

### Changed

- Project rules: Added Svelte 5 Frontend Guidelines section documenting `children` snippet pattern, prop naming rules, reactive dependency tracking, and collapsible card patterns

## [0.15.2] - 2026-07-07

### Added

- **One-click auto-update**: "Update Now" button in Admin Update tab downloads the zip, copies the update script to `data/`, and launches it as a detached process that handles the full update cycle (stop server, backup DB, extract, reinstall, rebuild, restart)
- **Changelog-driven release notes**: Update check now fetches CHANGELOG.md from the repo and extracts the relevant sections between the current and latest version headers, showing full release notes for multi-version jumps
- **Update tab badge**: Red alert symbol on the Update tab button in Admin panel when an update is available (matches the sidebar badge)
- **Auto-update scripts**: `update-windows.bat`, `update-macos.sh`, `update-linux.sh` now handle zip extraction (including GitHub zipball nested-folder format), 3-second startup delay for HTTP response, and self-cleanup of staged script

### Fixed

- **Update script crash**: `update-windows.bat` line 66 had a missing `REM` prefix causing `'reinstall' is not recognized as an internal or external command` error

## [0.15.0] - 2026-07-07

### Added

- **Tags and Groups**: Centralized tag management and group collections for multi-resource activation
  - **Groups tab**: Create named collections of lorebooks and cantrips activated by a single `<#grouptag#>` tag
  - Groups can be blanket-active (applied every message) or tag-activated (activated when group tag appears in messages)
  - Groups are always private to the owner, activate in pre-LLM phase, and cannot nest
  - Missing members are silently skipped with a console warning
  - Deduplication: resources called multiple times in the same stage only activate once
  - **Tags tab**: Centralized view of all lorebook/cantrip tags with inline editing and public/private toggle
  - `tag_groups` + `tag_group_members` tables (migration 035)
  - API: `/api/tag-groups` CRUD + `/api/tag-groups/{id}/members`
  - Debug capture for tag group resolution stage (rule 16)
  - 16 tests covering API CRUD, group resolution, pipeline integration, deduplication, missing members

- **End-to-End Debug Mode**: Full pipeline stage tracking with timeline UI
  - Stage-based capture system: every pipeline step records before/after message snapshots, metadata, and settings
  - 16 capture points: memory injection, scenario summarization (pre/post), lorebook injection, skills, budget preparation, cantrip processing, conversation summarization, writing samples, driver-callable, prefill, bypass encoding, final messages, verification, bypass decoding, LLM response, memory extraction
  - Response-side stages track content transformations (cantrips, forbidden words, verification results)
  - Each stage shows what changed (with "changed" badge), relevant setting, and metadata (keywords matched, budget allocation, tool calls, debug logs, memory keys)
  - LLM thinking/reasoning content captured in debug metadata for models that return `reasoning_content` or `thinking` fields
  - New Debug.svelte with expandable timeline: click any stage to see before/after diff
  - Debug moved from Admin tab to Dashboard tab (visible to all users, gated by debug_mode)
  - Debug Mode toggle moved from Context Budgeting to Proxy Configuration in Settings
  - Backward compatible: old-format debug exchanges auto-migrated to stage-based format
  - 18 tests covering capture logic, API endpoints, and legacy migration

- **Thinking/Reasoning Output Support**: `preserve_thinking` setting now functional
  - SSE conversion (`_convert_to_sse`) now passes `preserve_thinking` to strip or keep `<think>` tags
  - LiteLLM streaming path captures `reasoning_content` deltas alongside `content` deltas
  - Verification tester displays model thinking output and raw LLM response in collapsible sections
  - Verification check history includes thinking content from each judgment

- **Update System**: In-app update notifications and update scripts
  - Backend: `GET /api/admin/update/check` checks GitHub releases API for newer versions
  - Backend: `GET /api/admin/update/download-info` returns zip URL and update instructions
  - Frontend: Red badge on Admin sidebar button when update is available
  - Frontend: "Update" tab in Admin page with version comparison, release notes, download link, and step-by-step instructions
  - Auto-checks for updates on page load and every 5 minutes (admin users only)
  - Update scripts: `scripts/update-windows.bat`, `scripts/update-macos.sh`, `scripts/update-linux.sh`
  - Scripts: stop server, backup database, reinstall dependencies, rebuild frontend, restart server
  - 13 tests for version parsing and update check API

### Changed

- Debug moved from standalone sidebar page to a tab under Dashboard (visible to all users)
- Debug mode toggle relocated from Context Budgeting section to Proxy Configuration in Settings
- Verification tester now sends `rule_id` in test requests (bug fix)

### Fixed

- CodeEditor multi-line syntax highlighting: highlight.js now processes the full code block instead of per-line, correctly highlighting multi-line comments (`/* ... */`), template literals, and other multi-line tokens
- Verification tester "Either prompt or rule_id must be provided" error: `rule_id` was collected in the dropdown but not sent in the API request

### Also includes all features and fixes from the unreleased 0.14.5 cycle:

- Local Folder Repos, Content Pack Creator, Scenario Summarization, Skills & Writing Samples, Deployment Modes, Local Root CA + Leaf Certificate, Per-Endpoint Default Model, HTTP→HTTPS Redirect, LiteLLM Provider Compatibility, Expanded Memory System (`user_data`/`cantrip_data`), Multi-Database Support (PostgreSQL/MariaDB), Docker Distribution, Deploy Script Hardening
- Fixes: Lorebook bare-array import, duplicate diagnostics results, LiteLLM error log noise, .env file loading/corruption, deploy script LAN_IP detection, startup banner

## [0.14.0] - 2026-06-23

### Added

- **Maps (Multi-Stage Pipelines)**: Workflow presets that chain multiple LLM stages (e.g., Writing LLM > Gamemaster LLM > Narrator LLM) into a single request. Each stage has its own lorebooks, cantrips, endpoint, model, driver-callable turns, and verification. Three output modes (persist/sanitize/discard) control how stage output feeds forward. Sticky vs stage-only resource attachments. Activated via `<#map-tag#>` tags. Global cap for max map stages in Admin settings.
  - `map_pipeline.py` stage execution engine (`resolve_map`, `run_map_pipeline`)
  - `maps` table, `map_stages` table, `map_stage_resources` table with migrations
  - Maps CRUD API and Maps editor UI (stages as cards, resource selectors, per-stage verification)
  - Export/import as self-contained JSON with resource dedup modes (keep_both/reuse/overwrite)
  - Content pack integration (`maps/` folder auto-discovery, safety scanner for map files)
- **In-App Documentation**: User guide now served as HTML at `/help`. Each management page has a `?` icon linking to the relevant guide section. HTML mirror of the markdown user guide with anchored section headers.
- **File Logging**: Auto-creates `data/logs/gitinthevan.log` when `GITV_LOG_FILE` is unset. Log rotation by size (`GITV_LOG_MAX_SIZE_MB`, default 1MB) and retention by age (`GITV_LOG_RETENTION_DAYS`, default 30 days). Server Logs tab reads from this file.
- **Mobile Responsive Sidebar**: Sidebar collapses to a hamburger menu on narrow screens.
- **Menu Icons**: Navigation items now have icons.

### Changed

- Admin page now has five tabs: Global Caps, Users, Debug, Audit Logs, Server Logs. Users and Debug are no longer standalone sidebar pages.
- Debug Mode toggle moved to Settings > Context Budgeting card; Debug viewer is the Admin > Debug tab.
- User guide rewritten with all 12 sections, correct screenshot paths, and Cantrip Snippets section.
- Cantrip authoring guide updated to document database-backed persistence (`context.chat_data`, `context.memory`, `context.budget`, `context.response`, `context.tool_call`) and Maps integration.
- Verification Test tab now has a rule dropdown to auto-load rule prompts.

## [0.13.1] - 2026-06-22

### Added

- **Per-Endpoint API Keys**: Create multiple `gitv_` API keys per user, each mapped to a specific endpoint. Enables multi-platform routing from a single GitInTheVan instance (e.g., one key for JanitorAI routing to endpoint A, another for SillyTavern routing to endpoint B). Each endpoint card shows its associated keys with enable/disable/delete controls. Default keys (no endpoint mapping) shown in a separate section
- **Admin Panel**: New Admin page (visible to admins only) with three tabs:
  - **Global Caps**: Set max driver-callable turns (default 2), max verification retries (default 3), and per-server rate limits. Uses `min(user_setting, global_cap)` — doesn't overwrite user preferences
  - **Audit Logs**: Read-only view of admin actions (user creation, deletion)
  - **Server Logs**: Read-only view of recent server log output with runtime log level override (DEBUG/INFO/WARNING/ERROR/CRITICAL). Takes effect immediately without restart
- **Per-Endpoint Content Bypass**: Bypass method moved from a global user setting to individual endpoint configuration. Each endpoint card shows its bypass method. The global Content Bypass card has been removed from Settings
- **Rate Limiting**: In-memory sliding window rate limiter on proxy endpoints (default 60/min) and management API (default 120/min). Configurable via `GITV_RATE_LIMIT_ENABLED`, `GITV_RATE_LIMIT_PROXY_PER_MIN`, `GITV_RATE_LIMIT_API_PER_MIN`. Returns HTTP 429 with `Retry-After` header when exceeded
- **Request Body Size Limit**: Rejects requests exceeding configurable maximum (default 10MB) with HTTP 413. Set via `GITV_MAX_REQUEST_BODY_SIZE`
- **Password Strength Validation**: Passwords must be at least 8 characters (configurable via `GITV_MIN_PASSWORD_LENGTH`) and contain at least one letter and one number. Enforced on setup, user creation, and password reset
- **Audit Logging**: Admin actions (user creation, user deletion, password reset) are logged with timestamp, action type, and target. Viewable via `/api/audit` endpoint. Auto-pruned to 1000 entries per user
- **CORS Configuration**: Origins are now configurable via `GITV_CORS_ORIGINS` environment variable (comma-separated, default `*`). When non-wildcard, `allow_credentials` is properly enforced
- **JWT Expiration Configuration**: Token lifetime now configurable via `GITV_JWT_EXPIRATION_HOURS` (default 24)

### Changed

- Content bypass is now resolved per-endpoint via routing, not from UserSettings
- `_resolve_target` returns `bypass_method` from the endpoint record
- Rate limit values from admin settings override env var defaults at runtime
- CORS middleware now uses configurable origins instead of hardcoded wildcard
- API key table (`api_keys`) now wired into routing — checked before legacy `User.gitv_api_key` fallback

### Fixed

- Deploy scripts: pip upgrade before install, Python version enforcement, auto-install prompt

### Security

- Default secret key warning: deployments should set `GITV_SECRET_KEY` to a strong value
- Rate limiting prevents brute-force attacks on proxy and management API
- Password strength requirements prevent weak passwords
- CORS origins are configurable instead of hardcoded wildcard

## [0.12.0] - 2026-06-22

### Added

- **Context Budgeting System**: Weighted token budget allocation across cantrips and lorebooks. Cantrips access their allocation via `context.budget` (total, remaining, weight, share, detail_level). Dynamic detail scaling (full/summary/bullets) based on remaining tokens. Configurable per-user budget percentage and context window override. Per-resource budget weight on cantrips and lorebooks.
- **Memory Rules System**: Taggable per-conversation summarization rules with override thresholds, keep_recent, and custom prompts. Rules activate via `<#memory-rule-tag#>` tags. UnTagged rules act as defaults. First matching rule wins (tagged > default).
- **Debug Mode**: Captures last 20 pipeline exchanges with full visibility (original messages, modified messages, response, verification results). Toggle in Settings. Dedicated Debug page with side-by-side pipeline view.
- **Per-Rule Verification Endpoints**: Each verification rule can specify its own endpoint and model, falling back to global settings when unset.
- **Deploy Script Python Auto-Install**: Windows (winget), macOS (Homebrew), and Linux (apt/dnf/pacman) deploy scripts now offer to install Python 3.12+ if not found or outdated.
- **Jump to Top/Bottom Buttons**: Code editor now has floating navigation buttons for scrolling to the start or end of long files.
- **Python Version Enforcement**: Deploy scripts now check for Python 3.12+ and refuse to continue with older versions.

### Fixed

- **Deploy Script Dependency Installation**: Scripts now upgrade pip before installing dependencies, preventing silent failures with hatchling/pyproject.toml editable installs on systems with bundled old pip.
- **Deploy Script Error Handling**: Windows script now checks pip install exit code and reports errors instead of silently continuing.

### Changed

- Node.js minimum version updated from 20+ to 24+ in deploy scripts (Vite 8/Rolldown requirement).

## [0.11.4] - 2026-06-22

### Fixed

- **Content Pack repo linking on Windows**: Dulwich leaves `.git/objects/pack/*.idx` file handles locked on Windows, causing `tempfile.TemporaryDirectory.__exit__` to raise `PermissionError` which propagated as 500 Internal Server Error. Replaced with custom `_WinTempDir` using `shutil.rmtree(ignore_errors=True)` to suppress cleanup errors.

## [0.11.3] - 2026-06-22

### Fixed

- **Session expiry redirect**: When JWT expires, the page now properly redirects to Login instead of showing a stale Dashboard with login URL. `initializeAuth()` in stores.ts properly validates the token and triggers `logout()` when 401 is received
- **Admin sidebar on first login**: `checkAdmin()` now called immediately after login in Login.svelte, no longer requires F5 refresh
- **Dashboard active state on first login**: Login redirects to `#/` explicitly so the hashchange fires and the Dashboard nav item highlights
- **Lorebook pipeline positions**: Pipeline position checkboxes now visible in the lorebook detail view with an "Edit Positions" modal
- **Content Pack repo linking**: Removed unsupported `depth=1` parameter from dulwich clone (caused Internal Server Error). Added better error messages for auth failures and 404s
- **API key lost on logout**: API key is no longer cleared from localStorage on logout. It's a proxy key (not auth credential) and the server only stores the hash, so clearing it forces regeneration on every session
- **Svelte 5 event syntax**: Fixed `on:blur` → `onblur` for Vite 8 / Svelte 5 compiler compatibility

### Added

- **Repo name autofill**: When linking a content pack repo, if the Name field is blank it auto-fills from the URL (e.g., `https://github.com/Tydorius/GitInTheVan-Public` → `Tydorius/GitInTheVan-Public`)

## [0.11.2] - 2026-06-22

### Security

- **Vite upgraded to 8.0.16**: Now on the latest Vite release with Rolldown bundler. Resolves all CVEs identified in the supply chain audit. 0 npm vulnerabilities
- Node.js 24.17.0 detected — full compatibility with Vite 8 and @sveltejs/vite-plugin-svelte 7

## [0.11.1] - 2026-06-22

### Security

- **Frontend toolchain upgraded**: Vite 5.4.21 → 7.3.5 (resolves CVE-2026-39365 path traversal, CVE-2025-32395 request bypass, CVE-2025-58751 symlink bypass). @sveltejs/vite-plugin-svelte 3.1.2 → 6.2.4 (resolves Svelte 5 compilation peer dependency conflicts, eliminates --force/--legacy-peer-deps bypasses)
- **Vite dev server hardened**: Server explicitly bound to `127.0.0.1` (prevents lateral network access). Filesystem strict mode enabled with deny list for `.env`, `package.json`, `package-lock.json`
- **Python dependencies pinned**: All dependencies changed from `>=` floor to exact `==` pins to prevent supply chain attacks via transitive dependency updates. Pinned: fastapi 0.136.3, uvicorn 0.49.0, httpx 0.28.1, sqlalchemy 2.0.50, aiosqlite 0.22.1, pydantic 2.13.4, pydantic-settings 2.14.1, python-jose 3.5.0, bcrypt 5.0.0, dulwich 1.2.6
- **API key regeneration**: New `POST /api/auth/regenerate-key` endpoint for self-service key rotation. Settings page shows "not available" message with regenerate button when key isn't in localStorage (after login, which only stores JWT)
- Fixed TypeScript optional parameter syntax incompatible with new Svelte 5 compiler

### Note

Vite 8 (latest) requires Node.js 20.19+. Currently on Vite 7 (Node 20.17 compatible). Upgrade to Vite 8 when Node.js is updated.

## [0.11.0] - 2026-06-22

### Added

- **Content Discovery and Sync (Phase 11)**: Link any git repository as a content pack and browse, install, or fork resources
- **Git repository linking via dulwich**: Pure-Python git library — no system binary dependency, works with any git endpoint (GitHub, Gitea, GitLab, local repos). Supports HTTPS clone with token authentication for private repos
- **Content pack format**: `descriptions.json` manifest with pack metadata and per-file descriptions. Auto-discovery when manifest is absent (scans type folders: `cantrips/`, `lorebooks/`, `rules/`, `maps/`)
- **Safety scanner**: Pre-install scan for cantrip JavaScript (network access, filesystem, process execution, eval, external URLs, infinite loops), lorebook entries (script tags, oversized content), and JSON validation. Three severity levels: critical (blocks), warning (allows with alert), info. All installs start disabled
- **Install vs Fork**: Install creates a linked copy (tracks repo for update notifications). Fork creates an independent copy the user owns and edits freely
- **Content browser UI**: New "Content Packs" page with repo management, browser panel (filter by type/author, sort by name/updated/type), installed items management (enable/disable, uninstall)
- **"Download at your own risk" disclaimer**: Prominent warning on every page and API response
- 21 new safety scanner tests (cantrip network/filesystem/process detection, eval/URL/loop warnings, lorebook script tags, JSON validation, file scanning)
- Migration 016 creates `linked_repos` and `installed_items` tables
- Dulwich dependency added

### Changed

- Bumped version to 0.11.0

## [0.10.0] - 2026-06-22

### Added

- **`<jslorebook>` Extraction**: Embedded JavaScript lorebook tags in character card scenario content are automatically extracted, desanitized (HTML entity decoding, newline unescaping), and stripped before forwarding to the LLM. Extracted scripts are available for execution alongside user cantrips
- **Prefill Normalization**: Provider-specific assistant message prefilling. When enabled and a trailing assistant message is detected, converts it to a system instruction for OpenAI-compatible providers (which don't support native prefill). Anthropic and Google endpoints pass through as-is (native support). Provider auto-detected from endpoint URL and model name
- **Content Bypass Plugins**: Three encoding methods to work around provider content filters:
  - Space Separation: inserts zero-width spaces between characters in sensitive words
  - Dot Separation: inserts periods between characters (more aggressive)
  - Character Replacement: replaces Latin characters with visually similar Cyrillic homoglyphs (most aggressive)
  - Includes prominent ToS violation warning in both the UI and API
  - Encoding applied to outgoing user messages; decoding applied to responses before returning to client
- Migration 016: `bypass_method` and `prefill_enabled` columns on `user_settings`
- 31 new Phase 10b tests covering jslorebook extraction (HTML unescaping, multiple blocks, message extraction, position detection), prefill normalization (provider detection, trailing assistant detection, OpenAI conversion, Anthropic passthrough), and bypass plugins (all three methods encode/decode round-trip, message-level application, ToS warning verification)
- Flow test expanded to 13 test groups: added jslorebook extraction, prefill normalization, and content bypass tests

### Changed

- Proxy pipeline stage 1 now extracts `<jslorebook>` blocks alongside tag/command tag extraction
- Prefill normalization and bypass encoding applied before forwarding; bypass decoding applied after response
- Settings API and UI now expose bypass method selector (with ToS warning) and prefill toggle
- Bumped version to 0.10.0

## [0.9.0] - 2026-06-21

### Added

- **Command Tags**: Inline tags for per-request pipeline overrides, parsed from user messages and stripped before forwarding to the LLM
- **Five controllable commands**: `<VERIFY:on|off>`, `<SUMMARY:on|off>`, `<FORBIDDEN:on|off>`, `<MEMORY:on|off>`, `<DRIVER:on|off>`
- **Persist flag**: Optional third parameter (`<VERIFY:off:persist>`) saves the override to the conversation's persistent memory. Applies to all subsequent messages in that chat until reset
- **Reset command**: `<VERIFY:reset>` clears any persistent override for that command in the current chat
- **Three-tier precedence**: One-off commands (no persist) supersede persistent commands, which supersede GUI settings. One-off applies to current request only; persistent applies until reset
- **Per-conversation isolation**: Persistent overrides are scoped to each conversation (tracked via rolling hash). Different chats have independent override state
- Command tags stored in `memories` table as `memory_type="command_override"` with prefixed keys (`__cmd_persist_*`)
- 25 new tests covering parsing (on/off/reset/persist, case-insensitive, duplicates), stripping (text and messages), extraction from user/assistant messages, and full resolve precedence (one-off > persistent > GUI, persistence across requests, reset, isolation between chats)
- Flow test: command tag test group verifying one-off override, tag stripping, persist, and reset

### Changed

- Proxy pipeline stage 1 now parses both `<#tag#>` activation tags and `<CMD:setting>` command tags
- Summarization, verification, forbidden words, memory injection/extraction, and driver-callable all check command overrides before running
- `None` (no override) means use the GUI setting; `True`/`False` means force on/off for this request
- Bumped version to 0.9.0

## [0.8.2] - 2026-06-21

### Fixed

- **Streaming memory extraction**: Pure streaming passthrough now buffers the response to extract `<memstore>` tags, strip them, and record the post-hash before re-emitting as SSE. Previously only non-streaming and verification-converted paths extracted memories.
- **Cantrip memory access**: Cantrips can now read and write persistent memory via `context.memory.get(key)`, `context.memory.set(key, value)`, `context.memory.keys()`, `context.memory.delete(key)`, `context.memory.all()`. Memory changes are saved to the database after cantrip execution.

### Changed

- Deno template extended with `context.memory` object (rebuilt in-template from `__memories` dict, same pattern as `context.chat_data`)
- `CantripResult` dataclass extended with `memories` field
- `process_cantrips` accepts optional `internal_chat_id` parameter for loading/saving memories
- Proxy passes `internal_chat_id` to `process_cantrips`
- `_forward_streaming` refactored: split into `_forward_streaming_raw` (passthrough) and `_forward_streaming_with_memory` (buffer + extract + re-emit)
- Bumped version to 0.8.2

## [0.8.1] - 2026-06-21

### Added

- **LLM Instructions field** on cantrips and lorebooks: a dedicated text field for LLM-facing instructions that appear in tool notifications. Used by `build_tool_notification` when available, falling back to Description if empty. Enables richer tool descriptions like argument syntax, usage examples, and expected output format
- Driver-Callable flow test: creates a dice rolling cantrip with `run_driver_callable=true` and `llm_instructions`, enables driver-callable turns, sends a request asking the LLM to roll dice, and verifies the tool loop executes without crashing
- `llm_instructions` field exposed in cantrip and lorebook API responses and create/update endpoints
- `llm_instructions` textarea in the cantrip editor UI

### Changed

- `build_tool_notification` now prefers `llm_instructions` over `description` when building the tool list for the Driver
- Bumped version to 0.8.1

## [0.8.0] - 2026-06-21

### Added

- **Driver-Callable Tool System**: The writing LLM (Driver) can now invoke cantrips as tools during generation using a notification-based, turn-tracked approach that works with any model — no OpenAI function-calling support required
- **Tool notification injection**: Before forwarding to the Driver, a `[TOOL ACCESS]` block is injected into the system prompt listing available tools (name + description) and turns remaining
- **Call tag parsing**: After the Driver responds, the system scans for `<call:tool_name arg="value">` tags. If found, the requested cantrip executes with args available via `context.tool_call`, and the result is returned as a `[TOOL RESULT]` message for the Driver's next turn
- **Turn tracking with auto-disable**: User-configurable turn budget (default 1). Each tool call decrements the counter. When turns reach 0, the tool notification stops being injected — the Driver no longer sees any tools, preventing infinite loops. Auto-disables when no active, tag-matched resources have `run_driver_callable=true`
- **`context.tool_call` and `context.tool_result`**: New cantrip context fields for driver-callable cantrips. `context.tool_call` provides the name and args from the call tag. Cantrips write their output to `context.tool_result` which is sent back to the Driver
- **Streaming compatibility**: When driver-callable is active, streaming requests are internally converted to non-streaming (the tool loop requires buffering to check for call tags), then converted back to SSE for the client
- **Driver-Callable settings**: Configurable turns (0 = disabled) on the Settings page
- 19 new tests covering call tag parsing, stripping, tool notification building, notification injection (append, insert, replace), and tool result formatting (244 tests total)

### Changed

- `CantripResult` dataclass extended with `tool_result` field
- Deno template extended with `context.tool_result` initialization
- Settings API response now includes `driver_callable_turns`
- Proxy pipeline updated: driver-callable loop runs before pre-Navigator/verification/post-Navigator stages when active
- Bumped version to 0.8.0

## [0.7.1] - 2026-06-21

### Added

- User management: edit username, reset password, regenerate API key, disable/enable users, delete users with full cascade cleanup of all user data (endpoints, cantrips, lorebooks, memories, summaries, forbidden words, verification rules/logs, chat data, conversation hashes, settings)
- `is_disabled` field on users — disabled users are blocked from login and proxy routing
- `/api/auth/me` endpoint exposing current user's id, username, and is_admin status
- Admin sidebar link conditionally visible based on `isAdmin` store (was hidden for everyone)
- Protection against deleting or disabling admin users
- Context Budgeting System design (Phase 12 planning): weighted token budget allocation across cantrips/lorebooks with dynamic detail scaling
- Memory Rules System design (Phase 12 planning): taggable per-conversation summarization rules with override thresholds/prompts
- Dependency version pinning added to Phase 13 (Security Hardening) planning

### Fixed

- Users page: invalid date display (created_at was not included in API response)
- Users page: admin sidebar link was hidden from all users including admins (`{#if !item.admin}` excluded everyone)

## [0.7.0] - 2026-06-21

### Added

- **Multi-Position Cantrips and Lorebooks (Phase 10)**: Cantrips and lorebooks now have four independent boolean position flags (checkboxes, not radio buttons) controlling when they execute in the pipeline
- **Pre-Navigator position**: Cantrips and lorebooks can run after the Driver (writing LLM) responds and before the Navigator (verification LLM) checks. Pre-Navigator cantrips have access to `context.response.content` to modify the response (regex cleanup, keyword checks, content formatting). Pre-Navigator lorebooks can inject correction notes into the verification context
- **Post-Navigator position**: Cantrips can run after verification completes for final cleanup (format correction, markdown repair, tag stripping). Also has access to `context.response.content`
- **Forbidden Words/Phrases Macro**: Global per-user list of forbidden phrases checked case-insensitively (or case-sensitively) against the Driver's response before the Navigator runs. Supports plain-text and regex matching. Matches are surfaced to the Navigator LLM as concrete violations in a `[FORBIDDEN CONTENT DETECTED]` block. Works with or without verification rules enabled (triggers verification loop alone if matches found and Navigator configured). Test scanner built into the Verification page
- **Post-Driver cantrip context**: Deno sandbox extended with `context.response.content`, `context.response.original_content`, and `context.response.modified` for cantrips at Pre-Navigator and Post-Navigator positions
- **Driver/Navigator terminology**: Documentation and UI now use "Driver" (writing LLM), "Navigator" (verification LLM), and "Summarizer" (summarization LLM) for clarity
- Position checkboxes in cantrip editor and lorebook CRUD
- Forbidden Words tab on Verification page with settings, phrase management, and test scanner
- 21 new Phase 10 tests covering forbidden word scanning (plain, regex, case sensitivity), forbidden words API CRUD, cantrip/lorebook position flags via API, and migration verification (225 tests total)

### Changed

- Cantrip loader now filters by position flags (`run_pre_driver`, `run_pre_navigator`, `run_post_navigator`) instead of the deprecated `hook_type` field. `hook_type` is retained for backward compatibility
- Verification `check_response` now accepts `forbidden_context` parameter; when forbidden words are matched, the summary is prepended to the Navigator's verification prompt
- Pipeline updated: tags stored in body_json for post-Driver access; pre-Navigator cantrips and forbidden word scan run before verification loop; post-Navigator cantrips run after verification
- Bumped version to 0.7.0

### Migrations

- `010_add_cantrip_position_flags`: Added `run_pre_driver`, `run_driver_callable`, `run_pre_navigator`, `run_post_navigator` to cantrips table
- `011_add_lorebook_position_flags`: Same four position flags added to lorebooks table
- `012_add_user_settings_forbidden_words_fields`: Added `forbidden_words_enabled`, `forbidden_words_case_sensitive`, `driver_callable_turns` to user_settings
- `013_create_forbidden_words_table`: Created `forbidden_words` table for phrase storage

## [0.6.0] - 2026-06-21

### Added

- Chat Memory Summarization (Phase 9): automatically compresses long conversations into a summary when the estimated token count exceeds a configurable threshold
- Conversations exceeding the threshold have their older dialogue summarized by a user-selected LLM endpoint and replaced with a `[CONVERSATION SUMMARY]` context block, while the most recent messages are always forwarded verbatim
- Rolling summary reuse: summaries are cached per conversation keyed by a boundary hash of the summarized messages, so rerolls/forks reuse the cached summary without re-calling the LLM; continuations build on the prior summary for efficiency
- System messages (persona, lorebook constant entries, cantrip scenario additions) are preserved during compression; only user/assistant dialogue turns are summarized
- Conversation-hash continuity preserved: the rolling conversation hash is captured before compression so fork/reroll detection is unaffected
- Summarization runs on the request side, so it works for both streaming and non-streaming requests (no buffering required)
- Configurable summarization settings: enable/disable, endpoint selection, model override, token threshold, number of recent messages to keep, and a customizable summarization prompt
- Summaries management view on the Memories page: list, view full summary text, and delete conversation summaries
- Dedicated `conversation_summaries` table for summary storage with backward-compatible additive migration (008, 009)
- 35 new summarization tests covering token estimation, boundary hashing, transcript formatting, message compression logic, LLM call handling, caching/reuse, threshold gating, settings CRUD, and summaries list/delete API

### Changed

- Edit-tolerant rolling hash: conversation resolution now excludes the current user message AND the preceding assistant message, so editing or swiping the LLM's most recent response no longer breaks the conversation chain or orphans its memories/summaries. The recorded anchor is the request messages exactly as sent (the bot response is no longer part of the hash).
- Backward-compatible legacy fallback: conversations recorded under the previous hashing scheme (which included the bot response) still resolve correctly on their next unedited turn, then transition to the new scheme
- Fork detection preserved: editing an older (non-most-recent) LLM message within the hash window still creates a new conversation chain
- 16 new conversation-hash tests covering the slicing logic, multi-turn chaining, edit tolerance, fork detection, legacy fallback, and record/dedup behavior
- Bumped version to 0.6.0
- Proxy pipeline now includes a summarization stage after cantrip execution (stage order: tag extraction, conversation resolution, memory injection, lorebook injection, cantrip execution, summarization, forward)

## [0.5.0] - 2026-06-19

### Added

- Core proxy engine: OpenAI-compatible request forwarding with streaming and non-streaming support
- Multi-user system with JWT authentication and per-user `gitv_` API key routing
- Endpoint management with custom API base paths (supports `/v1`, `/api`, and full URL auto-detection)
- Lorebook engine with keyword matching, constant/selective entries, position-based injection, and enable/disable toggle per lorebook
- Lorebook import from SillyTavern, Chub, and JanitorAI JSON formats (handles dict-keyed entries, alternative field names, numeric position codes)
- Lorebook JSON file export, file picker import, and manual JSON editing mode
- Cantrip system: sandboxed JavaScript execution via Deno subprocess with full JanitorAI context API compatibility
- GitInTheVan `context.chat_data` extension for per-chat persistent key/value storage across cycles
- Cantrip tester: run cantrips against sample context with custom messages and chat data without forwarding to an LLM
- Cantrip syntax validation via Deno dry-run with error line highlighting in the editor
- Cantrip templates: one-click install of pre-built cantrips (Simple Dice Roller, Status Tracker, Day Counter, Weather System)
- Real-world cantrip compatibility verified: Complex Lorebook, Dice Controller, Multiple Character, Adaptive Lorebook, Hidden Persistent Memory, Context Control, and Property Exploration templates
- Verification system: LLM-based response checking with configurable rules, two resubmission strategies (add_instructions, rewrite), configurable retry limits, and verification logs with auto-refresh
- Verification test endpoint for ad-hoc response checking
- Streaming-to-non-streaming conversion when verification is enabled, with SSE conversion back to client
- Diagnostic /audit endpoint with endpoint selector for troubleshooting connectivity and configuration
- Tagging system: activate lorebooks, cantrips, and verification rules via `<#type-name#>` delimiters in persona or message text; tags are auto-stripped before forwarding to LLM; duplicate tag prevention within each resource type
- Tag edit modal with pencil icon, copy-to-clipboard for full activation tag, and inline error display
- Web management UI built with Svelte 5: login/admin setup, dashboard with diagnostics, endpoints, cantrips (with templates), lorebooks (with manual JSON edit), verification (rules/settings/logs/test tabs), settings (streaming/UX), and user management
- Code editor component with syntax highlighting (JavaScript, JSON, Markdown), line numbers, and error line highlighting
- ON/OFF toggles on all resource list views (lorebooks, cantrips, verification rules)
- Streaming and UX settings: GITV status blocks, preserve thinking, simulated streaming speed
- API key display with show/hide toggle and copy-to-clipboard
- Endpoint API key field with show/hide toggle (avoids browser password manager interference)
- Login redirect when session expires
- Database migration system with backward-compatible schema updates
- Environment variable configuration via `.env` file
- Deploy scripts for Windows, macOS, and Linux (auto-downloads Deno, builds frontend, creates config)
- 152-test automated test suite covering all implemented features
