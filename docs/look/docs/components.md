# Component contracts

[Live library](../library.html) · [Foundations](foundations.md) · [Main guide](../design-guide.md)

Use native semantics first. Each interactive control needs a clear name, visible focus, active and inactive states, and a recovery path. Prefer links for navigation, buttons for mutations, select for a list of named choices and a switch for a preference that applies immediately.

## Shared components

| Component and file | Inputs | Behavior |
| --- | --- | --- |
| App shell · js/ui.js | Active page, household, members, unread count | Render one destination as current. Keep the full menu available on narrow viewports. Never use a portrait as the only accessible name. |
| Theme picker · js/ui.js | Light or Dark | Exclusive pressed buttons. Persist immediately. Reflect changes in every picker. No reflow. |
| Identity · js/ui.js | Member index, name, relationship, portrait | Use 25–32 px for metadata, 40–52 px in lists and 104 px on web profiles. Give the enclosing link a readable name. |
| Reporting month · js/ui.js | Available months and selected month | Keep the selected month in state. Recompute the entire view in that scope and retain keyboard focus. |
| Primary action · css/base.css | Verb, optional icon, enabled state | Use ink fill on consequential actions and neutral outline for alternatives. Keep destructive actions distinct and explicit. |
| Dialog · js/ui.js | Heading, form fields, submit label, validation callback | Open a native dialog. Keep required fields visible. Preserve input on errors. Escape and Cancel dismiss without change. Restore focus to a stable target. |
| Status · js/ui.js | Short result message | Announce with role=status. A toast supplements persistent feedback. Put errors beside the action and never rely on an expiring message for recovery. |
| Message input · js/composer.js | Conversation type, draft, filename, send callback | Ignore blank submissions. Insert emoji at the caret. Keep AI model controls exclusive to the assistant. |
| Expense proposal · js/assistant.js | Amount, category, description, member, date | Confirm, edit or discard. Replace the action row after a decision. Use the receipt for corrections. |
| Ledger row · js/finance.js | Stable transaction ID and current values | Amount at right, category and date under description. Open one detail editor. Use text and sign alongside color. |
| Limit bar · js/finance.js | Spent, cap, category | Provide a text equivalent. Clamp drawn fill to 0–100% while preserving actual overage in text. |
| Spending chart · js/dashboard.js | Current and preceding period | Current series is solid, comparison dashed. Label each series and offer the Daily totals button. No prior period means no comparison. |
| Setting · js/settings.js | Name, explanation, checked value | Use switch semantics. Keep the label stable. Persist the change and update related indicators or density immediately. |

## Screen anatomy

**Assistant.** Align an authored bubble to the trailing edge at up to 85% width. Keep the reply aligned to the leading edge with a small assistant icon, wordmark, short answer and one supporting financial block. A web reply card caps at 490 px. Place shortcuts below the answer and the composer outside the log. Connect summary links to their corresponding records. Keep the demo disclosure visible with ordinary viewport heights.

**Family message.** Use sender names in group threads, a subtle outgoing tint, timestamps, profile links and a composer without model controls. Use a shared goal as a linked preview. Check marks are illustrative in this local demo. A connected service must derive delivery state from its real acknowledgements.

**Forms.** Always give controls persistent labels. Use appropriate autocomplete, keyboard and input types for the platform. Present unit, valid range and downstream effect before submit. Keep amount and category adjacent on wide screens. On phones stack fields in reading order. Preserve drafts when validation fails. Disallow whitespace-only descriptions.

## State model for implementation

| State | Render | Interaction and exit |
| --- | --- | --- |
| Initial | Sample question or empty composer with examples | Allow the first action without onboarding overlays |
| Loading | Reserve final content space and display task-specific progress | Keep navigation usable. Use aria-busy on the region and announce completion once. |
| Empty | Explain the missing scope | Offer a direct action, such as Clear filters |
| Draft | Show parsed values and their owner | Edit, discard or explicitly commit |
| Saving | Keep values visible, disable duplicate commit | Use the same operation identifier on retry |
| Error | Explain what failed beside the action | Preserve values, return focus to the invalid field and offer retry |
| Offline | Show last synced time and mark stale data | Explain which writes are queued. Never describe an unacknowledged save as synced. |
| Conflict | Display both versions and the affected total | Reload or resolve intentionally. Prevent silent overwrite. |
| Success | Replace draft with receipt and refresh totals | Offer the saved row for review |
| Access denied | Suppress protected content, including cached summaries | Explain the available action without revealing someone else’s balance |

The local implementation is synchronous. Loading, network failures, authorization and conflict resolution above describe the production contract. The [live reference](../library.html#states) shows selected visual examples.
