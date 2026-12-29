# Mobile app specification

[Back to guide](../design-guide.md) · [Phone chat](../previews/assistant-phone.jpg) · [Draft](../previews/draft-phone.jpg) · [Dark group thread](../previews/thread-phone-dark.jpg)

Use this specification for responsive web and as a starting point for iOS and Android implementation. The supplied app runs in a browser. Native builds require their own controls, accessibility semantics, device checks and navigation stack.

## Layout map

| Available width | Shell | Content |
| --- | --- | --- |
| Above 940 CSS px | Persistent rail, 78 px header | One reading column for chat, wide dashboard and split inbox |
| 761–940 | Bottom tabs and navigation drawer, 66 px header | Keep the list and conversation side by side when possible |
| 621–760 | Same tab shell | Stack dashboard and account views. Inbox and thread become distinct views |
| 361–620 | 60 px header, 16 px gutters, compact rows | Single-column content, bottom sheets, full-width conversation |
| 320–360 | Same hierarchy | Shorten labels, keep accessible action names, remove nonessential icons and the voice shortcut |

At 390 × 844 start from a 358 px content width. Reserve 66 px plus the bottom safe inset for tabs. Account for the top inset in the header. Use the remaining height for chat, subtracting its title, input and disclosure. Use dynamic viewport height on web. Pin only controls needed throughout the task. Never let a last row, focused field or confirmation sit under a fixed bar.

### Navigation and return

- **Chat** opens the assistant. **Overview** opens dashboard. **Activity** opens transactions. **Family** opens messaging. **More** opens the full navigation drawer. Preserve text labels and announce the current destination.
- The menu and More expose the same drawer. Keep the background inert while open. Support Close, Escape and tapping the scrim. Restore focus to the invoking control. The rail lists the full set of tools, household, settings and personal profile.
- On a phone, start messaging on the list. Selecting a chat opens a full-height conversation. Back returns to the inbox. A contact name opens a member profile. Keep drafts per conversation while switching within the inbox.
- In a native implementation, give each tab a navigation stack. System Back dismisses the keyboard, picker, sheet or drawer before popping a detail view. Preserve scroll, search and unfinished drafts across ordinary tab changes. Do not reopen the keyboard merely because a user returned.

### Touch and input

Use 44 × 44 CSS px as the preferred primary touch area. Small visual icons can use transparent hit padding. Keep distinct tap regions for Edit, Confirm and Discard. Phone toolbar actions with short names should retain an accessible label if the visible text is removed. For Android, target [48 × 48 dp touch areas](https://developer.android.com/guide/topics/ui/accessibility/apps). Use [platform accessibility guidance](https://developer.apple.com/design/human-interface-guidelines/accessibility) for iOS sizing and text scaling. Web WCAG AA [minimum target size](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) is a separate 24 CSS px criterion with defined exceptions.

- Give monetary fields a decimal keyboard. Keep a visible currency unit and a persistent label. Do not infer cents from a bare integer. Format on completion to avoid cursor jumps. Accept locale decimal separators in production.
- Grow the composer up to 20% of the visible height, then scroll the draft. A dedicated Send button remains available. Preserve IME composition. Respect multiline input. The demo maps Enter to send and Shift+Enter to newline on hardware keyboards.
- When a soft keyboard reduces space, prioritize the draft, Send and the latest reply. In the prototype, a focused draft at 560 px height or less hides the app bars. For iOS browsers that overlay the layout viewport, listen for visual viewport changes and retest on hardware. Native clients should use keyboard insets.
- A sheet is a labeled modal. Keep its title and escape route visible. Place the primary action after the fields and above the home indicator. The compact web dialog scrolls within 92dvh. Always offer buttons alongside gestures.
- Use platform text scaling. Stack label, value and secondary metadata when one row cannot contain them. Preserve cents, minus signs, amounts and the member name on financial review. Avoid relying on hover.

## Adapt each task

| Task | Phone behavior to preserve |
| --- | --- |
| Sign in | Shallow photo crop, vertically stacked fields, visible demo explanation. Hide the photo if height is tight. |
| Assistant | Put the question and response in a single scroll region. Keep suggestions wrapped. Show draft details and all three decisions together. |
| Dashboard | Put the total first. Show fewer axis labels, keep the date range, offer daily totals as text. Scroll to budget, recent entries, then the goal. |
| Ledger | Place search above member and category filters. Keep amount at the trailing edge. Use detail for secondary information. |
| Budget or bill | Place remaining amount before the list. Edit in a sheet. Show the financial effect before commit. |
| Goal | Use a single column, a restrained image crop, readable progress and a contribution action. |
| Family chat | Keep Home and Family visually distinct. Label senders in groups. Let the correct thread survive rotation and return. |
| Profile and settings | Stack identity above activity. Wrap appearance controls below their description. Keep destructive reset separate from preferences. |

## Hardware release gate

Check a small phone, large phone and tablet, including landscape, split screen, display zoom and both themes. Exercise long names, currency expansion, large text, VoiceOver and TalkBack. Test with keyboard open, background and restore, loss of connection and returning from the system picker. Verify that financial content is obscured in app-switcher snapshots before enabling real accounts. Browser resizing alone does not verify these behaviors.
