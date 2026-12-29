# Screen map and interaction flows

[Guide](../design-guide.md) · [Screen gallery](../index.html) · [Mobile](mobile.md)

## Navigation

The desktop rail groups chat and finance tools first, then family communication and people. Preferences and the signed-in profile sit at the bottom. The household link opens the directory. The top-right link returns to the assistant from support screens. On the assistant it opens Dashboard. The five phone destinations are Chat, Overview, Activity, Family and More.

| Screen | Route | Main action and return |
| --- | --- | --- |
| Sign in | [login](../login.html) | Enter the sample account, land in finance chat. Read-only fields prevent accidental real credentials. |
| Ask nheww | [assistant](../assistant.html) | Review spending, create a transaction, reopen chat history or start fresh. |
| Dashboard | [dashboard](../dashboard.html) | Change month, compare spending, open the ledger, budget or shared trip. |
| Transactions | [transactions](../transactions.html) | Search by description, member and category. Edit or remove a row. |
| Budgets | [budgets](../budgets.html) | Edit a category cap. Preview remaining capacity and the new household limit together. |
| Savings goals | [goals](../goals.html) | Set a target, edit a goal or record a contribution. Keep contributions independent of spending. |
| Bills | [bills](../bills.html) | Add a March reminder or confirm a checklist status change. |
| Family messages | [messages](../messages.html) | Search the inbox. Open a group or individual thread. Send a local message. |
| Household | [household](../household.html) | Rename the group, inspect a member or open the shared conversation. |
| My profile | [profile](../profile.html) | Edit sample identity and inspect attributed expenses. |
| Member profile | [member](../member.html?id=1) | Review activity and open the corresponding direct conversation. |
| Settings | [settings](../settings.html) | Switch theme, change indicators and density, restore sample data or sign out. |

## Desktop construction

Above 940 px, pin the rail at 18% of viewport width, clamped to 226–270 px. Offset content by the same amount. Keep the 78 px header and center the page inside a 1440 px maximum with 22–54 px side gutters. The chat column caps at 776 px. Keep the composer outside the scrollable conversation. Dashboard gives spending the wider column and places budgets in the narrower column. Keep long ledger views in native page flow.

At a planned break, switch the whole layout together. Split-pane messages use a 264–342 px list with the rest for conversation until 760 px. Use [the mobile guide](mobile.md) below that. Keep the selected message thread distinct from the route-level selection.

## Deep links and state

- [Review an expense](../assistant.html?preview=draft) creates a fresh, unsaved chat example. Confirm creates a real entry in the local sample. Reopening this demonstration starts another draft.
- [Budget question](../assistant.html?ask=overview) opens the family finance conversation and asks for the selected period. Other example keys are groceries, personal, recent and goal.
- [Groceries](../transactions.html?category=Groceries) and [Daniel’s transactions](../transactions.html?member=1) preselect ledger filters. A period is shared by the ledger, budgets, assistant summaries, dashboard and profile totals.
- [Group thread](../messages.html#chat-0) shows all four people. Direct threads use #chat-1, #chat-2 and #chat-3, matching the member index. The thread header routes to the relevant profile. The trip message opens Savings goals.
- Settings reset replaces local records, threads and profile details. Sign out only returns to the sample entry screen. A production sign-out must end the session and remove protected content.

## Cross-screen acceptance

When a transaction changes, locate it by ID across views. Recalculate the category, total, personal share, chart and remaining amount. A previous receipt should reference the current entry or report deletion. A bill status and a savings contribution must never double-count an expense. Family chat has no financial side effects. Details of access control and authenticated synchronization are production work.
