# Assistant behavior and financial data

[Guide](../design-guide.md) · [Start chat](../assistant.html) · [Example proposal](../assistant.html?preview=draft)

## Intent and response

Understand who, what, how much and when before proposing a write. The current implementation matches simple English examples with local rules. A production parser should emit structured intent, resolve references against authorized records and then let application code calculate money.

| Input to try | Expected result |
| --- | --- |
| How are we doing this month? | Current household spend, limit, remainder and recent expenses |
| What did I spend this month? | Signed-in member total and link to filtered activity |
| What did Daniel spend? | Daniel’s entries for the active month |
| How much is left for groceries? | Household grocery total compared with its category limit |
| Show our latest transactions. | Most recent rows with a link to the ledger |
| How close are we to our trip goal? | First shared goal, progress and remaining amount |
| Spent $42 on groceries | Unsaved proposal for the current member |
| Daniel spent $16.90 on lunch | Dining proposal for Daniel |
| Received $100 from Studio North | Income proposal, with a positive display sign |
| Two purchases in one message | Request one entry at a time |

The active sample period controls “this month”. A draft defaults to the last available day of that period. Use Edit for other dates, members and ambiguous categories. In a real service, ambiguous identities, relative dates and currency assumptions should trigger clarification before a write. Example history threads are independent of the shared ledger.

## A transaction is a state transition

1. **Compose.** Preserve the exact user text. A question should remain read-only. List the interpreted fields in an editable block for a logging request.
2. **Review.** Keep the draft separate from posted entries. Show sign or transaction type, amount, description, owner, category and date. Never infer consent from a model response.
3. **Commit.** Confirm accepts one proposal. Edit opens an explicit form and commits only on Add transaction. Discard removes the proposal’s actions without creating a record. Production writes require an idempotency key, server authorization and a stable receipt ID.
4. **Reconcile.** Refresh totals, category limits, dashboard, profile and recent rows. The receipt points to the record ID. Deleting an entry must not cause an old receipt to attach to a later purchase.
5. **Correct.** Edit in place, show the new spending and income after expenses. Confirm deletion separately. In a connected build keep a revision trail and resolve stale edits before retrying.

## Calculation rules

Use integer minor units. The demo uses USD. Amounts in js/data.js are positive for expenses and negative for income. Display a minus sign on spending and a plus sign on income. Convert exactly once at the boundary. Keep transaction date and reporting month consistent. The sample has three periods, January and February in full and March through the 24th.

- Spending = sum of positive amounts. Income = absolute sum of negative amounts. Net after expenses = income minus spending.
- Monthly allowance = sum of the six category caps. Left to spend = allowance minus spending. If negative, display its magnitude as “Over budget”. A negative balance must stay visible even when the bar reaches its maximum.
- Member spend = expense rows owned by the selected member. The sum across all members must equal household spend. Apply month, text, category and member filters before computing the result summary.
- Show cumulative spending at the end of each day. Compare with the available days in the previous month and label the exact comparison interval. Hide percentage change if the denominator is zero or no prior period exists.
- Contributions update saved progress only. Marking a bill paid updates the checklist only. A family message creates no ledger entry. Keep these distinctions visible in confirmations.

## Wording and trust

Lead with the result and label its scope. Use a sentence like “Your family spent $372.60 on groceries in March.” Follow with the relevant record or control. Use neutral wording for overspend. Avoid guilt, sales language, vague reassurance and claims about future outcomes.

If a question cannot be answered, explain the limitation and offer a supported prompt. Never invent a transaction, account connection, approval or payment. If a production model is used, treat message text and attachments as untrusted data. Keep model output separate from authorized actions. A personal query must respect actual household permissions. Profile filters in this demo only demonstrate attribution.
