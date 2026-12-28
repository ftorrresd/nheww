# nheww

A household's shared money ledger, kept through each person's private chat with an assistant
and fed by the household members' own banks.

## Language

### The household

**Casa**:
The group of people who share one ledger.
_Avoid_: family, group

### The ledger

**Lançamento**:
One item of the household's ledger: an amount on a day, with its contraparte, category, payment
method and the person it belongs to. "Entry" is its English rendering.
_Avoid_: transaction (ambiguous between lançamento and movimento), record

**Contraparte**:
The shop, company or person on the other side of a lançamento: who was paid, or who paid. Every
lançamento has one.
_Avoid_: merchant, payee

### Banks

**Conta**:
A bank account or a credit card of one person, connected so that its movimentos reach nheww.
Every conta is either da casa or pessoal.
_Avoid_: account (also means a login); "conta" for a bill, as in "conta de luz"

**Conta da casa**:
A conta whose movimentos belong to the casa: they become lançamentos everyone sees and that
count in the casa's reports.

**Conta pessoal**:
A conta whose movimentos are seen only by its owner and are left out of the casa's reports and
notices.

**Movimento**:
One line exactly as the bank reports it for a conta. Nobody edits it; it can still change while
the bank reports it as pending.
_Avoid_: transaction, bank transaction, statement line

**Conciliação**:
The link between a movimento and the one lançamento it is, whether that lançamento was created
from the movimento or reported earlier in chat. Where the two differ, the movimento's amount and
day are the true ones.
_Avoid_: matching, dedupe

### Cards

**Fatura**:
One credit card bill: the card's movimentos that are paid together, with the day it is due.
_Avoid_: invoice, bill

**Parcela**:
One installment of a card purchase: a lançamento of its own, for its own amount, on the fatura it
falls on.
_Avoid_: installment count
