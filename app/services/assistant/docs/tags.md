# Tags

Three distinct tag-like systems live in GitInTheVan's message text. They look similar and are easy to conflate; they do different jobs.

## Activation tags vs tag groups vs command tags

**Activation tags** — `<#type-name#>` — name one specific resource (a lorebook, cantrip, verification rule, map, or memory rule) and feed the Activation Hierarchy's rule 3 (proximity wins). See `activation-hierarchy.md` for the full rule set and the `TAG_TYPES` list (`memory-rule`, `taggroup`, `cantrip`, `verify`, `lore`, `map`).

**Tag groups** — `<#taggroup-name#>` — one tag that stands in for several activation tags at once. A group is a saved collection of member lorebooks and cantrips; embedding its tag is equivalent to embedding every member's own tag. Groups are always private to their owner, cannot nest (a group cannot contain another group), and can themselves be marked Active to blanket-apply without needing the tag at all.

**Command tags** — `<COMMAND:setting>` / `<COMMAND:setting:persist>` / `<COMMAND:reset>` — switch a pipeline *feature* on or off for a request; they do not name or activate a resource at all. Commands: `VERIFY`, `SUMMARY`, `FORBIDDEN`, `MEMORY`, `DRIVER` (case-insensitive). This is the one system in GitInTheVan where deactivation genuinely exists — `<VERIFY:off>` turns verification off outright, which no activation tag can do. Three-tier precedence per request: one-off override (this message only) beats a persisted override (`:persist`, saved to conversation memory as a `__cmd_persist_` entry, applies until `<COMMAND:reset>`), which beats the GUI default setting. All command tags are stripped before the request reaches any LLM.

Note: `docs/user-guide.md`'s Activation Hierarchy section (`#activation`) describes command tags with the syntax `<#gitv-...#>`; that does not match the implementation. `app/services/command_tags.py` (`COMMAND_TAG_PATTERN`) and the guide's own `#command-tags` section agree on the real syntax, `<VERIFY:off>` etc. — use that form.

## Group expansion

Tag groups expand at pipeline entry, in `resolve_group_tags()`, before any activation decision is made — so by the time `should_activate_resource()` runs, a `<#taggroup-castlescene#>` tag has already become the individual `<#lore-...#>`/`<#cantrip-...#>` tags of its members. Expansion is deduplicated: if a resource is reachable both by its own tag and via a group in the same request, it activates once, not twice. If a member of a group has since been deleted, the resolver logs a warning and continues with the remaining members rather than failing the request.

## Endpoint role tags

Separate from resource activation tags. Every endpoint carries a **Role Tag** — `default`, `driver`, `navigator`, `writing`, `validation`, `rules`, `tool_use`, or `custom` (with a free-text **Custom Tag Name** when `custom` is selected) — plus a numeric **Priority**. A role tag is for being picked: a map stage, a Passenger call or a verification rule asks for endpoints by role, and **Priority** orders the ones that carry it (ties break on creation order). Candidates can differ in model, API key, and provider.

A shared tag does not make one endpoint another's backup (0.55.0). What a failed call does is the endpoint's own **On failure** setting, in the endpoint dialog: a retry with its Default Model (**Also try the Default Model**, on unless turned off), then the endpoint picked as its **Failover endpoint**, which follows its own settings. A link must be to one of the user's own enabled endpoints; a disabled or deleted one ends the chain there. The attempt list is `attempts_for()` in `routing.py`, and the setting reaches every call GitInTheVan makes — the Driver call and its tool rounds, map stages and the check of their output, the verification judge and the verification retry, Passenger calls, both summarizers, the lexicon compile, a cantrip draft and this Assistant. A map stage or a Passenger call that picks its endpoints by tag still starts on each endpoint carrying the tag, in Priority order; each then follows its own On failure settings.

When every attempt has failed, the reply says so: the main reply and a map stage return the failure as the chat reply (`[OOC: GitV: The main reply failed: …]`), a judge lets the reply through unchecked with a note, a Passenger call resolves to `null` with a note, a summarizer goes on without a new summary with a note, and the Assistant reports it in its pane. A reply that arrived from a later attempt carries a note naming what failed and what answered — on every call, a Passenger call included; the same note is not repeated in one reply. The notes are built by `build_notice()` and stripped from the history the client sends back.

A step with no endpoint set at all says so in the same shape — `… did not run: <why>. <what happens instead>`, built by `_note_did_not_run()` in `upstream.py` — because nothing was attempted and the step used to leave no trace: the verification judge (a rule with no endpoint, and verification on with no endpoint for any rule, which read as verification off), the check of a map stage's output, a Passenger call, both summarizers and a lexicon compile. A rule that checks by its regex alone needs no endpoint and says nothing, and `<VERIFY:off>` leaves no note. Nothing changes in what the request does: each step still degrades as it did.

Which endpoint a call starts on (0.55.0): each feature uses the endpoint picked for it. With none picked it uses the **default endpoint**, the one the main reply goes to — the user's `default_endpoint_id` setting, else their first enabled endpoint by Priority (`_resolve_user_default_endpoint()` in `routing.py`, one function for every caller). That covers a map stage, a Passenger call, a scenario rule's summary, a lexicon compile and a cantrip draft. The verification judge, the chat summarizer and this Assistant run only on the endpoint picked for them and never use the default.

## Where tags appear in the UI

- **Tags tab** (Tags and Groups page): every lorebook and cantrip in one table with its activation tag and Public/Private visibility toggle.
- **Groups tab** (Tags and Groups page): create/edit tag groups, pick member lorebooks/cantrips, toggle group Active.
- Per-resource cards (Lorebooks, Cantrips, Verification Rules, Maps, Memory Rules) each show and let you edit that resource's own tag directly.
- **Endpoints page**: Role Tag and Priority fields per endpoint, and the **On failure** section of the Edit Endpoint dialog (Also try the Default Model, Failover endpoint, Model to use on the failover endpoint).

## See also

- `#tags-and-groups`
- `#activation`
- `#command-tags`
- `#endpoints`
- `#cantrips`
- `#lorebooks`
- `#verification`
- `#maps`
