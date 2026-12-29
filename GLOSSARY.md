# nheww

A household's shared money ledger, kept through one chat its members share with an assistant
and fed by their own banks.

## Language

### The household

**Casa**:
The group of people who share one ledger.
_Avoid_: family, group

**Conversa**:
The one chat everyone in the casa shares with nheww. Everyone sees all of it.
_Avoid_: private chat, group

**When a message was written**:
The moment somebody sent it on their aparelho, stopped recording it, or tapped an option, however much later
it reached nheww. What comes through an atalho waits nowhere, so it is when it arrived. "Hoje" and "ontem"
count from it. Its place in the conversa is by arrival.
_Avoid_: input time

**Aparelho**:
A browser or installed app one person is logged in with. Each is disconnected on its own.
_Avoid_: session, dispositivo

**Atalho**:
The way in for files a person shares from the other apps of an iPhone. It sends in that person's name and
reads nothing, and each person has at most one. Nobody is logged in with it, so it is not an aparelho.
_Avoid_: integração, API key, shortcut

**The casa's clock**:
The one time zone of the casa, whatever the clock of the server, of an aparelho or of the place where a
person is. "Hoje", "ontem", the day of a lançamento, the months of the Painel and every hour that is
shown are on it.
_Avoid_: local time (of whom?), the user's time zone

**Backup**:
The database as it was at one moment, encrypted and kept away from the server. The one that is brought
to a person's computer also has the files people sent; those on Google Drive do not. "Copy" in the
documents in English.
_Avoid_: cópia de segurança, export

**Recovery key**:
What opens the backups. It belongs to a person of the casa, and the server does not have it.
_Avoid_: password, encryption key

### The ledger

**Lançamento**:
One item of the household's ledger: an amount on a day, with its contraparte, category, payment
method and the person it belongs to. "Entry" is its English rendering.
_Avoid_: transaction (ambiguous between lançamento and movimento), record. Names in the program that are older than
this word keep it (the table `transactions`, `record_transaction`, `transaction_id`): they are in the database and in what
the model was tested with, and always mean a lançamento.

**When it happened**:
The moment of the purchase, payment or receipt that a lançamento is about. It always has its day, by which every
figure, period and search goes, and an hour only when it is known: somebody gave it, the comprovante prints it, or it
happened on the day it was told, and then the hour is that of the message. People can correct both and take the hour
away. "Data" and "Hora" in the app.
_Avoid_: transaction date, when it was recorded

**When it was recorded**:
The moment nheww put a lançamento in the ledger, by the server's clock. Nobody sets or changes it, and no
figure uses it. All the parcelas of a purchase have the same one. "Registrado por Ana", with the moment, in the app.
_Avoid_: input time, created at, when the message was written (that is about a message)

**Comprovante**:
A picture or a document (a PDF, a text, a Word document, the XML of a nota fiscal) that shows a payment. Its day, and its hour if it prints one, are those of the lançamento, on the casa's clock,
unless a person says another. "Receipt" is its English rendering.
_Avoid_: nota, anexo (any file somebody sends)

**Lançamento pendente**:
What somebody told and cannot be a lançamento yet, because a detail is missing or because what they said
and the comprovante give different days. It is in no total. It
waits until someone gives the detail, and becomes a lançamento, or until someone discards it.
"Pending entry" is its English rendering.
_Avoid_: draft, previsto (that one has not happened yet), pending movimento

**Contraparte**:
The shop, company or person on the other side of a lançamento: who was paid, or who paid. Every
lançamento has one.
_Avoid_: merchant, payee

**Estorno**:
A lançamento for money that a shop or a company gave back for something bought from it. It lowers the
spending of its categoria, person and payment method in the month the money came back, and is not
income. What somebody else pays back, such as a friend's share or an employer, is income.
"Refund" is its English rendering.
_Avoid_: reembolso (also what an employer pays), devolução (also what a person does with the thing)

**Categoria**:
What a lançamento was for: one of the list that the casa keeps. A gasto or an estorno always has
exactly one; what came in, or was moved between accounts, may have none.
_Avoid_: kind (that is expense, income, transfer or refund)

**Painel**:
What came in, what went out and what is left in a period, with the spending by month, categoria,
person and payment method. Every figure is the sum of lançamentos that can be seen behind it, and
nheww's answers give the same figures.
_Avoid_: dashboard, relatório

### Planning

**Cota**:
The most the casa means to spend in a calendar month on one or more categorias. A categoria is in
at most one cota. A cota warns and never blocks, and what is left over does not carry over.
_Avoid_: budget, orçamento, limit

**Fixo**:
Something the casa pays or receives every month, such as rent, electricity or a salary, with its
usual day. Each month it gives one previsto, whose amount may be an estimate.
_Avoid_: recurring entry, subscription

**Previsto**:
One amount the casa expects on a day and that has not happened yet. It becomes a lançamento only
when someone confirms it, with the amount that was really paid.
_Avoid_: future lançamento, scheduled entry

**Comprometido**:
What a month that did not begin already has to pay: its previstos, its parcelas and whatever else is
recorded for it, less the estornos. A fatura is not part of it, because its purchases already are.
"Committed" is its English rendering.
_Avoid_: gasto (that one happened), cota (a limit, which commits nothing)

**Livre**:
What is expected to come in during a month that did not begin, less what is committed. "Free" is its English
rendering.
_Avoid_: sobra (of a month that is over, or will be), saldo

**Meta**:
Something the casa is saving for: a name, an amount and perhaps a date. Money put into a meta is
not spending, but it is no longer free to spend that month.
_Avoid_: goal, cota (that one is a ceiling on spending)

**Guardar**, **tirar**:
Putting money into a meta, and taking it out again. Neither is a lançamento. In code each one is a "saving".
_Avoid_: depósito, retirada, transferência (that is a lançamento), movimento (that is a bank's)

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

**Cartão**:
A credit card the casa registered by hand, with the day its fatura closes and the day it is due.
It needs no connected bank.
_Avoid_: conta (that one is connected to a bank)

**Fatura**:
One credit card bill: what was charged to the card between two closing days and is paid together,
with the day it is due.
_Avoid_: invoice, bill

**Compra parcelada**:
A purchase paid in several months: the parcelas that belong together. It is told, shown in the
conversa, corrected and excluded as one, or one parcela at a time.
_Avoid_: parcelamento, plan

**Parcela**:
One installment of a purchase: a lançamento of its own, for its own amount, that knows which one it
is ("2 de 10"). The first counts in the month of the purchase and the others in the months that
follow, whichever fatura each one falls on. One of a month that did not begin is committed, not spent.
_Avoid_: installment count
