# Verification and release checklist

[Guide](../design-guide.md) · [Gallery](../index.html) · [Component states](../library.html#states)

Use a fresh browser profile or a disposable copy of the demo. Confirm before clearing any existing sample edits. Capture the screen name, viewport, theme, initial state, action, expected result and observed outcome for each issue.

## Functional checks

| Action | Expected result |
| --- | --- |
| Sign in with the prefilled account | Chat opens. No credential request leaves the browser. |
| Send “Spent $42 on groceries” | A draft appears. March spending stays $2,628.40 until confirmation. |
| Confirm once | March spending is $2,670.40. Groceries are $414.60. Budget remaining is $629.60. Sofia’s expenses are $1,216.70. |
| Delete that record after confirmation | Household spending returns to $2,628.40. Its old receipt shows a removed entry. |
| Change the March grocery limit from $600 to $720 | Household limit becomes $3,420. Remaining amount is $791.60 with original expenses. |
| Add $25 to the first savings goal | $505 saved of $900. Spending does not change. |
| Mark water service paid | Remaining checklist drops from $105.99 to $67.99. No expense is added. |
| Change a profile name | Rail, member directory and related labels use the new value. |
| Search for an absent payee | An explicit empty result offers Clear filters. |
| Send a direct message, switch away and return | Local message stays in that conversation only. |
| Switch to Dark, enable compact lists, reload | Both values persist. Resetting demo data preserves appearance. |

## Responsive review

Inspect 320, 390, 768, 1024 and 1440 CSS px. Also check 620/621, 760/761 and 940/941 at layout boundaries. Use both themes and one long name. Check for clipped amounts, overlapping controls, trapped scrolling, doubled navigation, incorrect safe areas and keyboard overlap. Verify group chat, a member chat, the transaction sheet, a long chat history and the empty composer. Review all screens with device font scaling and the physical keyboard hidden and shown.

## Accessibility targets

Use [WCAG 2.2](https://www.w3.org/TR/WCAG22/) at level AA for web review and [the APG modal interaction pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/) for dialogs. Automated layout checks do not certify accessibility.

- Check [contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) with rendered colors. Target 4.5:1 for normal text and 3:1 for large text. Check required graphical boundaries and state cues at 3:1. Do not rely on color alone.
- Test keyboard-only navigation, visible focus, skip link, native field labels and Escape. A modal contains focus and restores it to the initiating control or a sensible replacement. Ensure fixed UI does not obscure focus.
- Test [reflow at 320 CSS px](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html), 200% text zoom, browser zoom to 400%, custom spacing, forced colors and reduced motion. Check for loss of information, not just overflow.
- Use a screen reader to check announced message order, sender identity, signed amounts, current navigation item, validation errors and save confirmation. Avoid re-announcing full transcripts on each send. Verify the chart’s numerical alternative.
- Test mobile browser and native expectations from [mobile.md](mobile.md). VoiceOver, TalkBack, actual touch precision and real device keyboards need manual testing.

## Before real financial use

Require authenticated sessions, role and household isolation, an accessible sign-in recovery flow, idempotent writes, secure storage, explicit consent for sharing, and recovery after offline or concurrent edits. Test deleted members, zero or missing limits, refunds, date boundaries, long currencies, stale snapshots, uncertain assistant interpretations and rejected requests. Keep a visible distinction between proposed, posted and failed actions.
