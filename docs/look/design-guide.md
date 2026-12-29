# nheww application design guide

**Scope** · Personal and family finance tracking through conversation. Mobile and desktop web share one responsive prototype, two themes and one local demo household.

[Open the app](assistant.html) · [Compare screens](index.html) · [Try components](library.html) · [Mobile guide](docs/mobile.md) · [Verification](docs/qa.md)

## Start with the conversation

A person should be able to record a purchase without thinking about the structure of a ledger. Start in **Chat**. Turn a short message into an editable proposal, let the person approve it, and show the exact saved entry. Give every total a route to the entries behind it. Keep the assistant separate from conversations with relatives.

The first question is “How are we doing this month?” The answer identifies the household and month, states the spend, shows the remaining amount and links to supporting records. “My spending” switches to entries attributed to the current member. Use explicit nouns like “your family” and “you” to make that change visible.

| Reader | Start here | Then check |
| --- | --- | --- |
| Product designer | [Screen flows](docs/flows.md) | [Foundations](docs/foundations.md), [mobile adaptations](docs/mobile.md) |
| UI engineer | [Component contracts](docs/components.md) | [Tokens](docs/tokens.json), [live examples](library.html) |
| Conversation designer | [Assistant and money rules](docs/conversation.md) | [Draft example](assistant.html?preview=draft) |
| Another coding assistant | [Implementation brief](docs/handoff.md) | [Review checklist](docs/qa.md) |
| Reviewer | [Visual gallery](index.html) | [Interactive sign-in](login.html), [family thread](messages.html#chat-0) |

## One reference task

Use a fresh sample household. The snapshot date is March 24, 2026. The values below are test data in US dollars.

1. Start in [Ask nheww](assistant.html). The household spent **$2,628.40** out of **$3,300**. The remaining amount is **$671.60**.
2. Send “Spent $42 on groceries”. Inspect the category, amount, member and date. The draft changes no totals.
3. Choose **Confirm**. The receipt opens the recorded transaction. Check **Activity**, **Dashboard** and **My profile**. Spending is now **$2,670.40**, leaving **$629.60**. Sofia’s total is **$1,216.70**.
4. Open the saved row and edit its amount or delete it through the confirmation dialog. Verify that every reading of that record updates.
5. For independent examples, use **History**. The four scripted scenarios are labeled and keep their own numbers. For the live sample ledger, use **New chat**.

## Product boundaries

This is an interactive UI specification with a small local parser. The sample login is read-only. No credentials are validated, no messages leave the app, no files are uploaded, and no accounts or funds are connected. The model picker is illustrative. Voice capture is unavailable. Use fictional information only.

Open the HTML files in a modern browser with their sibling folders intact. No build or external resources are required. For consistent cross-page storage, serve this directory on a single local origin if your browser isolates local files. Use one editing tab at a time. Settings → Reset restores the financial sample, profiles, preferences and chats after confirmation. Appearance persists separately.

## Design and implementation contract

- Keep the assistant first after login and as the first navigation item. Give families an obvious path to message people without entering a finance prompt.
- Preserve the full visible amount, sign, scope and date before shortening secondary labels. Use native controls and meaningful focus order. Keep keyboard and touch alternatives for interactive graphics.
- Use the semantic roles in [tokens.css](css/tokens.css). Share components between platforms. Adapt density and navigation to the space available.
- Show editable financial intent before committing it. Keep uncertainty visible and never claim a real payment, message delivery, authentication or model call in this prototype.
- When changing a component, update its example, screen references, mobile behavior, tests and affected image captures together. Compare Light and Dark with identical sample data.

## Authority and maintenance

The app is the reference for current interactions. The guides distinguish implemented behavior from production requirements. CSS defines runtime measurements. The JSON token export is for tools. Screenshots record initial states at fixed viewports. If a live value differs because of local edits, compare against a fresh sample household before revising a layout.

The accessibility target is [WCAG 2.2 Level AA](https://www.w3.org/TR/WCAG22/). Use [WAI-ARIA Authoring Practices](https://www.w3.org/WAI/ARIA/apg/) for interaction patterns and the [Design Tokens Community Group format](https://www.designtokens.org/tr/2025.10/format/) for token interchange. These are review criteria. Full conformance and native device behavior still require manual evaluation.
