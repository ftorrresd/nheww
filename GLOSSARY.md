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

**Memória**:
A lasting fact or preference of the casa that somebody asked nheww to remember, such as "o mercado é sempre no
crédito". It counts in all that nheww does from then on, until a person erases it.
_Avoid_: nota, lembrete (nheww reminds nobody of it)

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
and the comprovante give different days; also a movimento that nobody told, or that may be several things,
until somebody says what it is. It is in no total. It
waits until someone gives the detail, and becomes a lançamento, or until someone discards it.
"Pending entry" is its English rendering.
_Avoid_: draft, previsto (that one has not happened yet), pending movimento

**Dúvida**:
What nheww cannot say by itself of a movimento, with the reason why: it may be a lançamento that was told, or somebody of the casa,
or nobody knows what for it was. People answer it, and until then the movimento is a lançamento pendente. One question may be about
several. "Doubt" in the code; "Por responder" in the app.
_Avoid_: error, exception, question (what a person sees of one or more of them)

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

**Transferência interna**:
A lançamento for money that only changed place: between two contas of the casa, to pay a fatura, into an investment or
out of a conta as cash. It is neither spending nor income. "Transfer" is its English rendering, and "transferência" alone
is short for it in these documents.
_Avoid_: "Transferência" alone in the app (there it is a payment method); a Pix or a TED to somebody outside the casa,
which is a gasto

**Categoria**:
What a lançamento was for, from the list that the casa keeps. A lançamento may have several, and its whole amount
counts in each: so the categorias of a month can add up to more than was spent in it. A gasto or an estorno always has
at least one; what came in, or was moved between accounts, may have none.
_Avoid_: kind (that is expense, income, transfer or refund)

**Painel**:
What came in, what went out and what is left in a period, with the spending by month, categoria,
person and payment method. Every figure is the sum of lançamentos that can be seen behind it, and
nheww's answers give the same figures.
_Avoid_: dashboard, relatório

**Relatório**:
What the casa asked nheww to tell in the conversa again and again, every day, week or month, in the words of whoever asked.
It only reads the lançamentos.
_Avoid_: Painel (figures that are always there), extrato (a bank's), resumo

### Planning

**Cota**:
The most the casa means to spend in a calendar month on one or more categorias. A categoria is in
at most one cota. A lançamento counts once in a cota, also when two of its categorias are there, and whole in each cota that
has one of them. A cota warns and never blocks, and what is left over does not carry over.
_Avoid_: budget, orçamento, limit

**Cota que junta cotas**:
A cota with a name and a limit of its own over other cotas, which go on with theirs ("Lazer" over the one of Restaurantes and
the one of Viagem). A lançamento that is in two of them counts once in it. It joins only cotas that join no others. "Joint cota"
in the documents in English.
_Avoid_: grupo, fusão (the cotas it joins stay as they are)

**Fixo**:
Something the casa pays or receives every month, such as rent, electricity or a salary, with its
usual day. Each month it gives one previsto, whose amount may be an estimate.
_Avoid_: recurring entry, subscription

**Previsto**:
One amount the casa expects on a day and that has not happened yet. It becomes a lançamento only
when someone confirms it, or an extrato shows it, with the amount that was really paid.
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
An account at a bank, for spending, saving or investing, that one or more people of the casa have, registered
with its bank, agência and number. Its lançamentos are the casa's, and everyone sees them.
_Avoid_: account (also means a login); "conta" for a bill, as in "conta de luz"

**Conta principal**:
The conta of a person that a lançamento gets when nobody says which. Everybody with a conta corrente has one, and only
people choose it. One that two people have may be the principal one of both, of one or of neither.
_Avoid_: default, conta padrão

**Extrato**:
What a bank gives of one conta or one cartão for a period: its movimentos and, nearly always, what they
add up to. Of a cartão it is the fatura. "Statement" is its English rendering.
_Avoid_: relatório, planilha (one may come in it)

**Movimento**:
One line of an extrato, exactly as the bank gives it. Nobody edits it.
_Avoid_: transaction, bank transaction, statement line

**Conciliação**:
The link between a movimento and the one lançamento it is, whether that lançamento was created
from the movimento or reported earlier in chat. A lançamento may have several: a transferência is a movimento in each of
the two contas, and what a conta yields in a month is one lançamento. Money that went into a meta is linked to that
instead. Where a movimento and its lançamento differ, the amount is the movimento's.
So is the day, unless somebody told it, or a comprovante shows it, up to three days before the one on which the
bank put it in the conta. On a fatura the day is always the bank's. What it was, its categoria and its notes stay as people have them.
_Avoid_: matching, dedupe, conferência (the whole work)

**Conferência**:
The work of going through one or more extratos until every movimento has its conciliação: what is
wrong is corrected, what is missing is added, and people are asked about what is not clear. The casa has
one at a time, and an extrato that arrives meanwhile joins it. Undone, it is as if it had never been,
but for what people changed since.
_Avoid_: reconciliação, importação, conciliação (the link of one movimento)

### Cards

**Cartão**:
A credit card of the casa, with the conta that pays it, the day its fatura closes and the day it is due.
_Avoid_: conta (that one has the money)

**Fatura**:
One credit card bill: what was charged to the card between two closing days and is paid together,
with the day it is due. Until the bank's arrives it is worked out from the days of the cartão. From then on the bank's
is what counts: its purchases, its total and its days.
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
