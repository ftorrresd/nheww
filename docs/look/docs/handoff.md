# Implementation brief for another coding assistant

Open this folder as the project root. Use [the design guide](../design-guide.md) and [mobile specification](mobile.md), then inspect the affected pages in both themes. Keep the scope on personal and family finance chat.

## Files to read

| Source | Responsibility |
| --- | --- |
| index.html and js/review.js | Reviewer gallery. Preview mode selects screenshots. Opening a screen uses the current browser width. |
| login.html and assistant.html | Sample account entry and main product surface |
| Other root HTML files | Standalone routes loading shared assets and feature scripts |
| css/tokens.css and [tokens.json](tokens.json) | Runtime semantic variables and machine-readable interchange data |
| css/font.css and css/OFL.txt | Embedded Public Sans and license |
| css/base.css and css/shell.css | Typography, common controls, navigation, breakpoints and safe areas |
| js/theme.js, js/icons.js, js/data.js, js/ui.js | First paint, icon paths, sample record store and shared components |
| js/finance.js and css/finance.css | Shared record editor, transaction rows, spending limits and goals |
| js/composer.js and css/chat.css | Text input, attachment name, emoji and keyboard behavior |
| js/assistant.js and js/samples.js | Current ledger conversation and separate example threads |
| js/messages.js | Family inbox and direct conversations |
| js/profile.js | Personal and member profile variants |
| library.html | Interactive component examples using the same assets and functions |
| assets, logo and previews | Local generated photographs, supplied wordmarks and browser captures |

Each route uses classic scripts loaded in order. Keep theme initialization in the head and feature scripts deferred. Use relative paths for offline review. The same document can be served from a static host. For local HTTP testing from this folder, run the following and open the printed loopback address.

```sh
python3 -m http.server 8080 --bind 127.0.0.1
```

## How to extend the app

1. Identify the task, actor, read or write scope and return destination. Reuse the closest screen. Use the assistant for a short question, an inline draft for one proposed change, and a full screen for comparisons or repeated edits.
2. Read the relevant [flow](flows.md), [component contract](components.md) and [calculation rules](conversation.md). Use shared functions. Do not replicate household records in feature scripts.
3. Add a small HTML route with the common includes. Keep feature behavior in its own script and isolated styles. Register the destination in the shell and preview list when appropriate. Reuse the semantic palette. Add tokens to both CSS and JSON if needed.
4. Handle narrow, wide and long-content states. Choose what moves to a sheet and how the user gets back. Include accessible names, keyboard operation, text equivalents and explicit confirmation for financial changes.
5. Run the [review checklist](qa.md). Compare dark and light, desktop and phone. Replace the affected preview captures using a fresh sample household. Document any behavior that is intentionally simulated.

## Data and state

Keep money in integer cents. A household owns members, entries, category limits per month, savings targets, reminders, assistant threads and family conversations. The prototype stores this snapshot under nheww.preview.2. Appearance uses nhewwTheme. Do not place credentials or real financial data in either key.

Use textContent or escape untrusted values through encode before generating markup. Apply access checks outside the model in a production service. Replace local member indexes with stable server identifiers, and move all authorization, private storage, reconciliation and audit logging behind authenticated APIs. Do not treat the prototype’s local storage or the demo sign-in screen as an identity boundary.

## Copyable task brief

> Extend the nheww finance assistant for the requested user task. Read design-guide.md, docs/mobile.md and docs/conversation.md. Preserve both themes, editable financial proposals and the distinction between household and personal totals. Reuse shared tokens and controls. Keep unrelated routes unchanged. Verify keyboard and touch flows, calculate the expected totals independently and show the resulting phone and desktop states. Identify any simulated behavior in the delivery notes.
