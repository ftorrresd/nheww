# nheww · Design references for the existing app

The existing app keeps a single **Conversa**. Use the following adaptations when translating the visual studies into that interface. The examples are design annotations. Claude owns production implementation. No new routes, domain model or integrations are implied.

## Reference map

| Surface | HTML example | CSS | JavaScript visual behavior |
| --- | --- | --- | --- |
| Common frame | [Component library](../library.html) | [Tokens](../css/tokens.css), [base](../css/base.css), [shell](../css/shell.css) | [Theme before paint](../js/theme.js), [dialogs and shell](../js/ui.js), [line icons](../js/icons.js) |
| Conversa · assistant reply | [Assistant](../assistant.html) | [Answer and receipt](../css/assistant.css) | [response and snapshot](../js/assistant.js) |
| Conversa · household replies | [Group conversation](../messages.html#chat-0) | [Sender and bubble](../css/messages.css) | [messages](../js/messages.js) |
| Conversa · single composer | [Message input](../assistant.html) | [Input sizing](../css/chat.css) | [composer and bindComposer](../js/composer.js) |
| Painel | [Dashboard](../dashboard.html) | [Dashboard](../css/dashboard.css) | [chart](../js/dashboard.js) |
| Lançamentos | [Transactions](../transactions.html) | [Ledger](../css/finance.css) | [transactionRows and editor](../js/finance.js), [filters](../js/transactions.js) |
| Mais · Contas and goals | [Bills](../bills.html), [goals](../goals.html) | [Finance](../css/finance.css) | [Bill layout](../js/bills.js), [goal layout](../js/goals.js) |
| Mais · profiles and settings | [Profile](../profile.html), [settings](../settings.html) | [Account](../css/account.css) | [Profile view](../js/profile.js), [preference states](../js/settings.js) |

In the HTML studies, the feature scripts construct most of the markup. Read the paired scripts to see the full elements. Use [mobile behavior](mobile.md), [component contracts](components.md), [foundations](foundations.md) and [category tints](category-tints.json) for measurements. The English-language prototype has additional routes and simulated behavior. In the existing app retain Brazilian Portuguese, BRL, initials, one conversation and the four destinations below. Do not adopt the sample parser, storage, authentication, stock imagery or extra tabs.

## Conversa · 390 px phone and 1366 px web

Use a shared transcript with a single composer. The assistant has a leading star, bold nheww name, plain response and paper receipt. People have initials, sender name and time. Own messages use the trailing tint. On a shared device never rely on tint alone to identify the author. Give the visible name priority over the avatar. Use a 32 px initials circle in the transcript and 40 px in member lists.

At 390 px use 16 px gutters, a 358 px conversation column, 15 px replies, and 14 px internal receipt padding. At 1366 px cap the reading column at 776 px, replies at 16 px and receipts at 490 px, with 18 × 20 px padding. The composer sits outside the scrolling transcript. On phones preserve the 66 px bottom bar plus safe inset, or collapse navigation while the keyboard needs that space.

### Markup study · a purchase already recorded

Use this state only after the existing app reports a successful save. Names and amounts below are fictional. The icon slot uses the shared assistant glyph. Keep the real app’s handling of immediate saves for unambiguous purchases.

```html
<article lang="pt-BR" class="response" aria-label="Resposta de nheww">
  <div class="author"><strong>nheww</strong></div>
  <div class="reply-card">
    <strong>Despesa registrada</strong>
    <div class="entry-line">
      <span>Mercado Central</span>
      <b class="number">−R$&nbsp;42,00</b>
    </div>
    <p>Alimentação · Ana · 24 de março</p>
    <div class="actions">
      <button type="button">Editar</button>
      <button type="button">Desfazer</button>
    </div>
  </div>
</article>
```

### Markup study · waiting for a missing field

```html
<section lang="pt-BR" class="reply-card" aria-labelledby="category-prompt">
  <small>Falta um detalhe · R$&nbsp;42,00</small>
  <p id="category-prompt">Em qual categoria entra essa compra?</p>
  <div class="actions" role="group" aria-labelledby="category-prompt">
    <button type="button" class="secondary">Mercado</button>
    <button type="button" class="secondary">Restaurante</button>
    <button type="button" class="secondary">Outra</button>
  </div>
</section>
```

### CSS study · layout and tap targets

```css
.entry-line {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: baseline;
  gap: 4px 12px;
}
.entry-line .number {
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
  margin-inline-start: auto;
}
.reply-card .actions { display: flex; flex-wrap: wrap; gap: 8px; }
@media (max-width: 940px) {
  .tabs { grid-template-columns: 1fr 1fr 1.35fr .8fr; }
  .tabs > *, .reply-card button { min-block-size: 44px; }
}
```

Tab order is **Conversa · Painel · Lançamentos · Mais**. Preserve the full label at 320 px before reducing secondary decoration. Show a selected label and icon, with a programmatic current state.

### JavaScript study · display only

```js
const reais = new Intl.NumberFormat('pt-BR', {
  style: 'currency', currency: 'BRL', minimumFractionDigits: 2
})
// The caller supplies already-signed display cents for this example.
const label = signedCents => reais.format(signedCents / 100)
const receiptStates = {
  posted:   { text: 'Registrado', emphasis: 600 },
  question: { text: 'Falta um detalhe', emphasis: 400 },
  expected: { text: 'Previsto', emphasis: 400 },
  refund:   { text: 'Estorno', emphasis: 600 },
  removed:  { text: 'Excluído', emphasis: 400 }
}
```

Use the app’s existing amount convention and locale helpers. The display examples express hierarchy only. Do not attach write logic to a text label or use formatters to infer accounting semantics.

## Additional states

- **Expected** — outlined clock, date, normal weight and “Previsto”. Offer “Já paguei” and “Não teve este mês” in detail.
- **Installment** — calendar icon, “Parcela 3 de 10”, due month and installment amount. Keep a visible distinction between future and posted entries.
- **Refund** — plus sign, “Estorno”, original category and link to purchase. Use positive color with text.
- **Deleted** — strike only the amount and description. Keep the restore action and deadline legible. Use “Desfazer” immediately and “Restaurar” during recovery.
- **Goal movement** — use the goal name and “Adicionado à meta” or “Retirado da meta”. Do not imply a new salary or purchase.
- **Card statements** — Contas groups ordinary bills and credit cards. Lead with the nearest unpaid closed statement’s remaining amount and due date. Identify the open cycle separately. In detail, show closing day, due day, total, paid, remaining and purchase rows.
- **Future months** — below the budget on Painel, pair each month with “Comprometido” and “Saldo estimado”. Label estimates. Missing data displays “Sem estimativa”.

For review send the screen, width, theme and actual state. Compare 320, 390, 768 and 1366 px in Light and Dark. Use Portuguese examples, including a long category name, initials and a four-digit BRL amount with cents. Confirm that the keyboard and tab bar leave the latest response and primary action reachable.
