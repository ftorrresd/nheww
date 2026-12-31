# nheww

A household finance assistant. Everyone in the household shares one conversa with it, and one
ledger. You tell it what you spent or received (a photo of a receipt, a sentence, or a voice
note) and it keeps the ledger, asks when something is unclear, and answers questions about your
money. It talks in Brazilian Portuguese.

It is an app of its own, which installs from the browser. In it people write to each other and to nheww, with words, audio,
pictures and documents, see where the money goes in the Painel, and are notified of what the others did.

```
Bruno:  busca as crianças às 17h?
Ana:    busco. paguei 45 no almoço, pix
nheww:  Onde foi o almoço, Ana?
Ana:    no Sabor Mineiro
        ● Sabor Mineiro  Restaurantes, Pix                    45,00

Bruno:  pix de 160 pra ronalda
        ● Ronalda  Diarista, Pix                             160,00
nheww:  Mantive em Diarista, como das outras vezes.
```

Ana did not say where the lunch was. Every entry says who was paid, so nheww asked before
recording anything. Bruno did not say what his payment was for: Ronalda had been paid before,
always as the diarista, and nheww filed this one the same way (see "Who was paid" below).

Under the reply comes the entry itself, whenever one is recorded, changed or restored. The
program shows it, not the model, and it is the ledger's: correct the entry later, and it is
correct everywhere it was shown. The day is the one you said or the receipt shows; with nothing
said, the day you sent the message. When it is not the day of the message, the entry says so next to the
name ("Sabor Mineiro ontem, Restaurantes, Pix"), and so does its notification ("de 30 de novembro").

nheww talks as an assistant would, not as a system: in the first person, calling you by your
name now and then, in short natural sentences ("Registrei", "Anotei", "Não consegui ler o
comprovante"). It stays serious: no slang, no jokes, no exclamation marks. The only emojis are
three status marks at the start of a line: ✅ done, ⚠️ something is missing or needs
attention, ❌ failed. The voice is set in the part "Write" of
`src/nheww/prompts.py`; the fixed messages (errors, notices) are written the same way.

How it is built and why: [docs/DESIGN.md](docs/DESIGN.md).

## Using it

The conversa works like the chats you know: your messages on the right, everyone else's on the left,
and new ones appear by themselves. On a computer Enter sends and Shift+Enter breaks the line; on a
phone the button sends. On a computer the up key in an empty field brings back what you sent, one message
further back at each press, to send it again or change it a little; the down key comes forward until the field is empty.
It is a new message when you send it. Without a connection you can go on writing: a message with a small clock is
waiting, and goes by itself when the connection is back, also if you closed the app meanwhile: open
it again. It counts from when you wrote it: "hoje" in it is that day, and a purchase you wrote on the 31st is
of that month, even if it only goes on the 1st. The clock of your phone may be wrong. Without internet the app opens with the last messages and says "Sem conexão". "Mensagens não lidas" marks where you stopped reading, on any of your devices.

The marks on your own messages say what became of them: a clock while it waits, one tick when nheww
has it, two when it reached the other person's phone or computer, and two in bold blue when it was on their
screen. With more people, two ticks mean all of them. While you are the only one who uses the app
there is only ever one. When someone is writing, the top says "Ana está digitando…". Nobody sees what you write until you send it.

To reply to one message, slide it to the right, or on a computer press the arrow that appears beside
it. With the keyboard, Shift+Tab from the text field reaches the arrow of the last message, and the
up and down keys the others. The message you reply to is quoted above yours; tap a quote to go to
the original.

**React, copy, delete.** Hold a message, or click it with the right mouse button, or use the button with the
arrow on it. Choose an emoji, or type any other in the "+"; the same one again takes it back. Tap the
reactions under a message to see who reacted. nheww takes no notice of reactions. "Copiar" copies the whole
text; to copy a part of it, hold the words again in the menu. "Apagar para todos" deletes what you wrote,
with its pictures and documents, for everyone and for good. nheww does not read it again, and does
nothing about it if it had not begun. A lançamento made from it stays, with its receipt: exclude it by itself.
A message that waits with the small clock can be taken back with "Cancelar envio".

**Pictures and documents.** The clip chooses any file from the device, several at once if you
like; the camera takes a picture. What you chose is shown above the text field, where each one can be
taken out, and what you write goes with it as one message (up to 10 files of 25 MB). A picture is
made smaller before it leaves the device, without where it was taken. If the connection drops, what
you sent waits with a small clock and goes when it is back, also if you closed the app: open it again.
What you chose and did not send is still there when you open the app again. Tap a picture to see it large; a
document is saved or opened by the device. The receipt of an entry is among its details: tap its line.
Long paper receipt? Fill the picture with it from side to side, and take two if it does not fit.

nheww looks at what is in a file, and not at its name, to decide what to do with it:

| It is | nheww |
|---|---|
| A picture: JPEG, PNG, WebP, GIF, HEIC, AVIF, TIFF, BMP | Reads it. One in TIFF with several pages is refused |
| A PDF | Reads its text, and its scanned pages as photos |
| An extrato of a conta, in any of the formats below, a photo or a screenshot of one, or an OFX | Compares it with what is registered: see "The conferência" below. An OFX without a transaction that can be read is read as text |
| The fatura of a cartão, in any of those formats | Compares it with what is registered too: see "The conferência" below |
| Any other table in CSV, such as a list of purchases | Goes through it row by row. A CSV that is no table is read as text |
| A spreadsheet from Excel, Google Sheets or LibreOffice: XLSX, XLS, ODS | Goes through it row by row, sheet by sheet, as its cells show. It does not read hidden sheets, and names them. What a bank calls `.xls` and is text inside is read as what it is |
| A Word document: DOCX, or ODT, which LibreOffice and Google make | Reads its text and its tables, but not the pictures inside it: the reply says how many there are, so that you send a photo of one that matters |
| An XML or a JSON, such as the XML of a nota fiscal or the purchases another program exports | Reads what is in it, whatever its layout, without the signatures and other long codes that only programs use. One that is damaged is read as text |
| Text: a TXT, a web page | Reads it as it is written |
| A spreadsheet of another kind (XLSB), a document in the old format of Word (.doc), one with nothing but pictures, a video, an audio from another app, a compressed file, a program, a file with a password, an OFX that was cut on its way, an empty one, one over 25 MB, or anything else | Refuses it, says why and what to send instead, and keeps nothing of it. The other files and what you wrote stay ready to be sent |

On an Android phone with the app installed, nheww is also in the Share menu of the other apps, such as
the bank's. What you share waits above the text field, with what you were writing, until you send it.
An iPhone does not offer this to web apps. There each person has an *atalho*, a way in of their own: they build a shortcut once, in Apple's app Atalhos, with the
steps and the code that "Sua conta" gives. From then on "Enviar ao nheww" is in the share list: it sends the file at once,
with a few words if you like, and the iPhone shows "Recebido" or why it was not taken. With notifications on, it then tells you
what came of the file.
Several files become one message each, up to 30 a day. The code sends in your name and reads nothing. It works until
you turn it off in "Sua conta", make another, or your password is reset on the server.
[docs/INSTALAR.md](docs/INSTALAR.md) has the steps for both.

They are kept for 6 months, and until which day is said where they are opened: see "What is kept, and for how long".

**Audio.** Hold the microphone, speak, and let go to send. Slide to the side to cancel, or up to go on
without holding. A tap works too: tap to start, and tap again to send; on a keyboard, Enter and Esc. The
browser asks for the microphone the first time. What you said appears as the text of your message, and
the audio itself is erased. If it cannot be transcribed, nheww tries twice more in the next quarter of an hour or so and
then asks for another one. It lasts up to 2 minutes, and stops if you leave the app: what was recorded waits
there for you to send it.

**The Painel.** The line at the top of the conversa says what was spent this month (or how the cotas
are, below), and opens the Painel: what came in, what went out and what is left, the spending of each month as columns, and by
category, person and payment method. An entry in two categories counts whole in both, and once in every total. Tap a month to see it, go to the one before or after with the arrows, or choose a week, a year or two dates. Tap
any figure to see the entries behind it, which add up to it, and tap one of those to correct or
exclude it. Transfers ("transferência interna" in the app), such as paying the card
bill or saving, are neither spending nor income. An estorno, money that a shop gave back, lowers what was
spent in its categories in the month it came back, and is no income; when more came back than was spent, the
Painel says so in words ("voltou 120,00"). "Lançamentos" is the full list: look for words of the
description, the shop or the notes ("acai" finds "Açaí"), choose a period, category, person, payment
method or kind, or several of them, and see what it all adds up to. "Baixar" there gives all that was found as a spreadsheet (XLSX), CSV
or JSON; the column "Efeito no saldo" adds up to what was left. An entry that still
waits for a detail is in no figure, and joins the day you told it once it is complete. A month begins and ends in the casa's time zone, and
every day and hour in the app is in it too, also on a phone that is travelling. It
changes by itself when an entry does, on every device, and nheww's answers give the same figures.
**The coming months.** Go on past this month and the Painel shows what should come in, what is already committed and what is
free. Committed is what the fixos will ask for, the parcelas, and anything else recorded for that month. Amounts that vary are marked
"cerca de". This month shows what happened and, apart from it, what is still expected until its end. Tap a figure
to see what it is made of. The faturas of your cartões are never added to it, because their purchases already are.

**The menu.** On a computer it is always at the left: Conversa, Painel, Lançamentos, then the cotas, metas, fixos, categorias, contas e cartões, and relatórios, and
your account. On a phone the first three are at the foot of the screen, and "Mais" has the others. The conversa stays where you left it. Without internet it shows the last figures seen and when they are from.

**Light and dark.** nheww follows the setting of the device. "Claro" and "Escuro", in the menu on a
computer and in "Mais" on a phone, change it on that device only; "Aparência", in "Sua conta", goes back to following
the device.

| You do | nheww does |
|---|---|
| Write an expense or income, in your own words, or say it in a voice note | Records it: amount, when, who, who was paid or who paid, method (Pix, TED, crédito, débito, dinheiro, boleto...), category, notes. If it cannot tell who was paid or what it was for, it asks first and records when you answer. An amount in another currency is asked for in reais |
| Send a receipt as a photo, a PDF, a Word document or a text | Reads the receipt and records it, on the day and hour printed on it; the receipt stays linked to the entry |
| "almoço de ontem", with a receipt of another day | Records nothing yet: it asks which day is right, with the two as buttons |
| Send a scanned PDF | Reads its pages as it reads photos, up to 10 in one file, and names the others |
| Send the extrato of a conta: an OFX, a PDF, a CSV, a spreadsheet, a Word document, a photo or a screenshot | Reads it and shows the conferência of it, which begins with a tap or after ten minutes: see "The conferência" below. Several go into one |
| Send it with a question, "quanto saiu neste extrato?" | Answers, and compares and records nothing |
| Add "ignora as compras da Loja Azul" to it | Leaves those out of the lançamentos, lists them apart, and still counts them in the sum |
| Send a list of purchases in CSV or in a spreadsheet, short or long | Records each row on its own day, recognises the ones that are recorded already (also when the days of two lists overlap), and leaves out balances and totals. Two equal purchases are two. A row it could not record is quoted with its number, "linha 12", as a spreadsheet program shows it; in a spreadsheet the sheet is named too ("aba Dezembro, linha 12"). It also names the rows with a formula that was saved without its result |
| Send the XML of a nota fiscal, or a JSON | Records a nota as one lançamento, with its total, day and hour, and a list of purchases as one for each. When the file is about something else, it says what it seems to be and records nothing. One it could not read to the end is told by the words where it stopped |
| Send a long PDF, Word document or text, such as a list of the month's purchases | Reads it from the first line to the last, in parts, and lists the entries it made. The reply names the pages, or the line from which on, it did not read (past 60 pages, 1,500 lines or 150,000 characters, or that it could not read) and quotes the lines it could not record |
| Answer nheww's question by tapping an option, by replying, or by just typing the answer | Completes the entry it asked about |
| "geladeira 3.000 em 10x no cartão", "10x de 300", "faltam 4 de 10" | Records one lançamento a month, each in its month, and shows the purchase as one line. Months to come are outlined in the Painel: committed, not spent |
| "a loja devolveu 200 do casaco", or an estorno on a list | Records an estorno, in the category of the purchase when it finds it, and asks when it cannot tell. Money that somebody else pays back (a friend, your employer) is income |
| "devolvi a geladeira que foi em 10x" | Asks what the shop did: a credit is one estorno and the parcelas go on; parcelas that were cancelled leave the purchase |
| Tap "Adicionar lançamento" (on a phone, the "+" at the top) and fill in the form | Records it, also when the model is out of reach. Its line appears in the conversa with who added it. It warns when the entry looks like one already recorded, and you decide |
| "aluguel 2.400 todo dia 5", "o aluguel vai pra 2.600 em março", "a internet acaba em maio" | Creates or changes the fixo at once, and asks for what is missing. To end one it shows a button, for one of you to press. If you only mention it ("todo mês pago 90 de academia"), it shows a button too |
| "cria a categoria Viagem", "no máximo 800 por mês com restaurantes", "a cota do mercado agora é 900" | Creates the category or the cota, or changes it. A line says what was done, with the values before and after, and "Editar" on it opens the form. The same goes for fixos and metas |
| "cadastra minha conta corrente do Banco Lua", "cadastra o cartão do Banco Lua, fecha dia 3 e vence dia 10" | Registers it, and asks for what is missing. It never asks for the agência, the number or the digits of the card, and does not keep an agência or a number written in the conversa: "Editar" on the line opens the form where they go |
| "tira a cota de restaurantes", "não quero mais a meta da viagem" | Shows a "Remover" button, for a conta or a cartão too. A conta that pays a cartão cannot be removed. nheww removes nothing itself: a person taps, reads what goes with it and confirms |
| "todo domingo me conta quanto gastamos com mercado", "passa o relatório de domingo para as 10", "pausa o relatório do mercado" | Creates the relatório, changes it or pauses it. The line says when the first one comes, and "Editar" on it opens the form. Without a day or an hour it comes at 8:00: every day, on Sunday, or on the 1st |
| "queremos juntar 5.000 pra viagem até julho", "guardei 300 pra viagem", "tirei 100 da meta da viagem" | Creates the meta, puts money in it or takes it out. It is not a lançamento |
| "não teve faxina este mês" | Takes it that there is nothing to pay this month. The fixo goes on |
| "jantar no Sabor Mineiro, 100, foi na viagem" | Records it in Restaurantes and in Viagem. It chooses one category by itself, and adds others only when you, or something it was asked to remember, name them |
| "o almoço de ontem também foi na viagem", "esse não foi na viagem" | Adds that category, or takes it away, and leaves the others |
| "quanto gastamos em restaurantes na viagem?" | Counts what is in both. By category each has its whole figure, so they are never added up |
| Say what was wrong ("foi no débito", "foi 54, não 45") | Corrects the entry. For an older one, give the number ("o #42 foi no crédito") |
| Say any of this in a voice note | The same as in writing |
| Tap a lançamento and then "Editar" or "Excluir" | Corrects it or excludes it, for everyone (see below) |
| "apaga o almoço de ontem" | Shows it with an "Excluir" button. nheww excludes nothing itself: a person taps and confirms |
| "como fica janeiro?", "quanto deve sobrar este mês?" | Says what should come in, what is already committed (fixos, parcelas and what is recorded for that month) and what is free, as the Painel shows them |
| Ask anything: "quanto gastamos em outubro?", "compara com setembro", "manda o comprovante do #41" | Answers from the ledger, in text. It does not send charts: asked for one, it gives the figures and points to the Painel |
| "me manda os lançamentos de março em Excel", "os gastos do Bruno no Sabor Mineiro em CSV" | Says how many there are and gives a "Baixar" button. Without a period it is this month, and without a format a spreadsheet (XLSX). The file has what the ledger has when you download it, and only opens for someone who is logged in |
| "o que lançamos ontem?" | Lists what was recorded yesterday, whatever day it happened. "O que gastamos ontem?" goes by when it happened, like every figure |
| "lembra que mercado é sempre no crédito do Bruno" | Remembers it for next time |
| "anota no #41 que foi presente da mãe" | Adds a note to the entry; notes are searchable later |
| Write to each other about anything else: "busco às 17h", "o encanador cobra 200", "te devo 50" | Nothing. It stays out of it |
| Call it, with "@nheww" or by replying to it | It always answers, if only to say that it looks after the household's finances and nothing else |

**When it speaks.** People use the conversa to talk to each other, and nheww reads it to find what
is for it: money that was spent or received, what is left of a purchase in parcelas ("a TV é 200 por
mês, faltam 4 de 10"), corrections, and questions about the ledger. A recorded
entry appears as a line; tap it for the date, the person and the number. If nheww is not sure
that money changed hands, it asks. If it is not sure that it was spoken to, it stays quiet, and
"@nheww" calls it. While it works on a message, the top of the conversa says "nheww está digitando…" too.

**Everyone sees everything.** There is one conversa, so what someone records, changes or restores
is there for all, with who did it. A category, a cota, a meta, a fixo, a conta, a cartão or a relatório that nheww created or changed, or something it was asked to remember, is
said there too, in a line.

**Who was paid.** Every entry has a counterparty: the shop, company or person on the other
side ("iFood", "Ronalda", "Padaria Pão Quente"). nheww takes it from your message or from the
receipt. When neither names it, it uses the only one your ledger points at ("a conta de luz",
when the only company ever filed under energy is Amazonas Energia) and says which one it
used. Otherwise it asks ("Onde foi o almoço de R$ 45,00, Ana?") and records the entry when
you answer. For things that have no name to give (parking in the street, a street vendor) it
uses a plain one: "Estacionamento", "Ambulante". Each counterparty is kept under a single
name, however it is written the next time ("ifood", "IFOOD"), so you can ask "quanto já
pagamos pra Ronalda?". A counterparty can be corrected, never removed.

**What it was for.** nheww files each expense under one of the categories on your list. A new
household starts with eleven: Mercado, Restaurantes, Delivery, Casa, Contas, Transporte, Saúde,
Educação, Diversão com a criança, Assinaturas and Outros. When none fits, the entry waits and nheww
asks, with the closest ones and a new one to tap ("Criar a categoria Animais"). It adds no category
that nobody chose, and puts nothing in Outros by itself. Money that came in or was moved may have no
category. In the form of an entry or of a fixo you can choose as many as you want: a dinner on a trip is in Restaurantes and in
Viagem. "Categorias", in the menu, is where either of you adds and renames them, says what
belongs in each (nheww goes by it), merges two, and removes one. An entry that has another category only loses the one
you remove; you choose where the rest go, and only for expenses and refunds that would have none left. An entry that had both of two merged
categories has the one that stays, once. Neither has an undo, and both say how many entries it is about before you confirm.
In "Lançamentos", under "Filtros", two chosen categories show what has both.

Nobody sets up what each counterparty is. Before every answer nheww is shown what
the entries with each counterparty have been so far. If Ronalda was always filed under "Casa"
and iFood was always "Restaurantes", then "pix de 160 pra ronalda" and "ifood 38,50" are filed
that way without a question. What you say wins over the history ("comprei remédio pelo iFood"
goes to health, not to restaurants), and a correction ("o #42 é Mercado") changes the history
too, because the history is just the ledger counted again. When neither your message nor the
history says what a payment was for ("pix de 150 pra Ronalda", the first time), nheww asks
before recording: "Esse Pix de R$ 150,00 para a Ronalda foi referente a quê?".

**Pending entries.** What nheww asks before recording is shown as a row that is not filled in, the
question and answers to tap:

```
Ana:    pix de 150 pra Ronalda
        Ronalda  Ainda não registrado                        150,00
        Esse Pix foi referente a quê?
        ( Diarista ) ( Jardinagem ) ( Outra resposta )
```

It is in no total until somebody answers. It waits as long as it takes, and several can wait at once.
Either of you can answer, by tapping, by replying to the line, or in words that say which one it is
("o pix da Ronalda foi a faxina"). Then the row fills with colour, in the same place, and the entry has the day
it was told. If both answer, the first counts and nheww tells the other. "Deixa pra lá", or
"Descartar" inside the line, gives it up.

The other details are asked after recording (the payment method, usually), so those
entries exist even if you never answer.

**Cotas.** A cota is how much you mean to spend in a month on one or more categories. Tell nheww, or create one in the
Painel, under "Cotas", with "Nova cota"; tap it to see its lançamentos, change it or remove it. A category
can be in one cota only. A lançamento with categories in two cotas counts whole in each, and once in a cota
that has both. The bar shows how much was used, with a mark for how far the month is, and says it
in words from 80% on. nheww never refuses a lançamento because of a cota: at 80% and at 100% it notifies you both, once
each in a month. A change counts from this month on, and the months before keep the limit they had. Once
there is a cota, the same line shows all of them together, with each lançamento once. With "Juntar cotas" you make one that joins
others: "Lazer" over the cotas of Restaurantes and Viagem, say. They keep their limits, and Lazer has a name, a limit and
warnings of its own; the form suggests the sum of theirs. A lançamento that is in both counts once in it. When you remove a cota it
leaves the ones that join it, and one with none left ends. Ask "quanto ainda dá pra
comer fora?" and nheww answers with the same number.

**Fixos.** What you pay or receive every month (rent, electricity, a salary) is a fixo. Tell nheww, or use "Editar fixos" in
the Painel. On its day it appears in the conversa:

```
        Aluguel  Previsto para hoje                        2.400,00
        ( Já paguei ) ( Não teve este mês )
```

It is in no figure until an extrato shows it (see "The conferência") or one of you taps "Já paguei" ("Já caiu" for an income); then the line becomes the lançamento, once, even if
both tap, on the day and at the hour of the tap. If it was paid on another day, say so ("paguei o aluguel dia 31") or edit it. An amount that changes every month is shown as last time's ("cerca de") and the real one is asked for. If you tell
nheww of the payment instead, or send the receipt, it knows that it was that one and says so, and asks when it is not sure. What
nobody confirms, and no extrato shows, stays there as late, and nheww does not insist. The Painel shows the fixos of each month, those to come
included. An expense is notified the day before, at 10:00. A change, or the end of a fixo, counts from the month
you choose, and leaves the months before and every lançamento as they are.

**Relatórios.** What you want to hear again and again, nheww tells by itself in the conversa. Ask for it there ("todo domingo me conta quanto gastamos com mercado"), or open "Relatórios", in the menu, which has them all: with "Novo
relatório" you write what you want to know in your own words ("Quanto gastamos ontem, por categoria"), and choose every day, week or month, and the
hour. It is about the day before, the week from Sunday to Saturday that ended, or the month before, unless your text says otherwise ("este mês até
agora"). It comes for all of you, with one notification, also when there is nothing to tell, and you can reply to it to ask more. "Testar agora"
shows you what it would say, and nobody else. Any of you can change, pause or remove one, and at most 10 can be on. A relatório only
tells: it never records or changes anything. If nheww was off or without credits at the hour, it comes later on the same day, or not at all.

**Contas.** "Contas e cartões", in the menu, has the accounts you have at banks, each with the credit cards it pays. Register
one by asking, or with "Nova conta": a name, the bank, the type and whose it is, one of you or both. The agência, the number and
the holders' names as the bank writes them can wait. The conta of a child has the child's name as holder, and one of you as owner. Ask
"quais contas a gente tem?" at any time. The model is told the name, the bank, the owners and the last four digits of each,
and never the agência or the whole number. Each lançamento can have its conta, and a transferência has two, "De" and "Para". Say it if
you like ("45 no pix do Banco Lua"): when you do not, nheww fills in the principal conta of whoever paid or received,
and never asks. That is the first conta corrente of each person, until you choose another: edit the one that is to be it and tick
"Principal de ...". The page shows whose principal conta each is. When you remove it, the oldest of that person's other contas correntes takes its place and the app says so.
Whoever has no conta corrente and chose no other gets none filled in. What is bought by credit card has its cartão instead. Ask "quanto saiu do Banco Lua este
mês?" and the answer also says how many lançamentos have no conta. A conta that pays a cartão cannot be removed before the cartão is moved or removed.

**Cartões.** Register a credit card by asking, or in "Contas e cartões", with "Novo cartão" under the conta that pays its fatura: a name, the day
the fatura closes, the day it is due and, if you like, the last four digits of each card that buys on it, with who uses it: also the
additional and the virtual ones. What was bought before the closing day is on the fatura that closes then;
what was bought on that day or later is on the next one, and each parcela goes on the fatura of its month. The
Painel shows the open fatura and the next one of each cartão, and the closed one until it is due; tap one to see
what is on it. A fatura covers other days than the month, so its total is not what you spent in the month. With
one cartão, what you buy "no crédito" goes on it. With more than one, say which ("80 de gasolina no Lua Azul"),
or nheww asks. When you pay, say so ("paguei a fatura do Lua Azul, 1.890"): it is a transfer, and the purchases
are not counted twice. New days leave the faturas that already closed as they were. Removing a cartão keeps its
lançamentos. The totals are of what you told nheww until you send the bank's fatura (see "The conferência"). Ask "quanto está a
fatura do Lua Azul?" at any time.

**Metas.** A meta is what you save for: a trip, a repair, a reserve. Create it in the Painel, under "Metas", or tell nheww
("queremos juntar 5.000 pra viagem até julho"). It shows how much was saved, how much is missing and, if it has a date,
how much a month that takes. Put money in with "Guardar" or "guardei 300 pra viagem", and take it out with "Tirar", never
more than there is. That money is not a lançamento: it is not spending, and it only leaves what is left of the month.
Each time has its line in the conversa, where it can be corrected or excluded, and the other person is notified. nheww asks
when it is not clear which meta it was for, and says once that a meta was reached. Removing a meta makes the money in it free again
in the current month; it asks first, and cannot be undone. Money you move to savings without naming a meta is a transfer, as before.

**Subjects.** An expense and what follows from it, or a question and its answer, is a subject. Once
nheww has recorded the entry or answered the request, the subject is over; the next message starts a
new one.

**Follow-ups.** A subject that is over is still remembered for a while. For 10 minutes
(`NHEWW_THREAD_MINUTES`) after an answer, the next messages are read with it in mind, whoever writes
them, so nobody has to repeat it:

```
Ana:    quanto gastei com ifood em novembro?
nheww:  Em novembro você gastou R$ 1.263,97 no iFood, Ana, em 21 pedidos.
Ana:    e em outubro?
nheww:  Em outubro você gastou R$ 1.241,65 no iFood, Ana, em 19 pedidos.
Ana:    paguei 45 no almoço no Sabor Mineiro, pix
        ● Sabor Mineiro  Restaurantes, Pix                    45,00
Ana:    foi 54, não 45
nheww:  ✅ Corrigi o valor do almoço no Sabor Mineiro, Ana. (...)
```

nheww keeps the last three subjects in mind that way, and a message that has nothing to do with
them is read by itself. After the 10 minutes, reply to the message you want to go on from,
however old and whoever it was said to: its whole subject comes along.

A question about an entry that is already recorded, such as how it was paid, waits 10 minutes
(`NHEWW_THREAD_MINUTES`). Then nheww gives it up and says so: "⚠️ Ninguém respondeu até 21:40. O
que já registrei continua valendo." The entry stays, and "o #42 foi no pix" completes it later.

You can have several subjects open at once (three receipts in a row, each with a question
pending). nheww works out which one a message belongs to. A reply settles it for
certain: a reply to any message of an open subject continues it, and a reply to anything else
(someone's entry, an old message) starts a new subject about the
message you replied to, with the conversation that message was part of in mind.

**Several people at once.** People are served at the same time: one person's long request does
not make anyone else wait. Your own messages are worked one after the other, in the order you
sent them.

**Editing and excluding.** Tap an entry to see all of it: who recorded, edited or excluded it, when,
and what changed. "Data" is the day it happened, which you can correct and which every figure goes by; "Hora" is there when it is
known, and the form can change it or leave it empty;
"Registrado por Ana" has when nheww put it in the ledger, which nobody can change. "Editar" opens a form. If someone else changes the same entry while you type,
the form shows what they changed, keeps what you wrote and lets you choose. Of a purchase in
parcelas you choose between one parcela and all of it, and the form says which months that are over
would change too. "Excluir" asks once more and leaves the entry out of every answer and total. For
30 days anyone can bring it back as it was, with "Restaurar" or by asking nheww ("restaura
o #2"). It cannot be corrected while excluded. After that the entry, its history and its receipt are
erased for good; what you wrote about it in the conversa stays
(see "What is kept, and for how long"). Both need a connection.

Asked to merge two categories, nheww puts a "Juntar" button in the conversa, asked to remove a category, a cota, a meta, a conta, a cartão or a relatório, a
"Remover" button, and asked to end a fixo, one that ends it. A person taps and confirms. It cannot forget something it was asked to remember either: "Memórias", in "Sua conta", has the list, where anyone
takes back what no longer holds.

**At the daily limit** (`NHEWW_DAILY_RUN_LIMIT`) people also go on writing, and a message that needed
nheww is answered with a notice to send it again the next day.

**When the DeepSeek credits are running low** (less than 1.00 in the currency of your account, or
`NHEWW_LOW_CREDITS`), nheww says in the conversa how much is left, with a link to add more, and everyone is
notified. It says so once, and again only after credits were added and ran low again. It looks once a
day, and at most once an hour while it is used.

**When they run out**, nheww says so in the conversa, once, notifies everyone, and stops reading.
People go on writing; messages are kept in a queue, in order, and whoever calls nheww is told so. Every minute
nheww tries one of them; once credits are added that one goes through, nheww says it is back, and
the rest of the queue is worked from where it stopped.

**When it happened.** Every entry has its day, and an hour only when it is known. nheww takes them from the
receipt or from what you say ("ontem", "às 20h"). With nothing said, it happened when you wrote the
message. Of another day without an hour ("ontem paguei 45 no almoço"), and of a line of a list, the hour
stays empty: nheww never makes one up. Asked about hours, it counts the entries that have one and says
how many have none. When each was recorded is kept apart.

**The clock of a receipt.** Banks often print Brasília time. A receipt that says so ("horário de Brasília",
"-03:00") is put on your clock (`NHEWW_TIMEZONE`), and so is one that seems to be from after the message it came
with, by no more than the difference to Brasília. One that does not say it and is sent later than that is
taken as printed, so it may be an hour ahead: "foi às 13h35" corrects it.

Categories can also be renamed by asking. Audios can be up to 2 minutes.

## Install the app

**[docs/INSTALAR.md](docs/INSTALAR.md) is for the people of the casa**, in Portuguese: from an address and a
login to the app installed on an Android phone or an iPhone, with notifications that arrive, and how to
send a receipt from the bank's app. It also
says what to do when the app was removed, the phone was changed or lost, or the address changed. Send
them that page, with nheww's address, their login and their password.

nheww is a web page that installs like an app: its icon on the Home Screen, no browser bars, and it
opens without internet. The app itself says how to install it, until "Agora não"; afterwards that is
in "Sua conta". New versions arrive by themselves, and never while you are
writing.

What a device keeps (the last messages, the last Painel, and what was not sent) is removed when you log out of it,
when it is disconnected, and when your password is reset. If it is offline at that moment, it is
removed when it next connects. Logging out always asks first, and says how many messages were not sent yet.

## Notifications

Each device can tell you what the others did while the conversa is not on its screen: what they write,
the lançamentos they record, edit, exclude or restore, and the money they put into a meta or take out. You are never told of what you did
yourself, except for a file you sent through an atalho: then nheww tells you what it recorded, what it asks, or why it could make nothing of the file. A reaction is told only to whoever wrote the message. Everyone is told when the model's credits are running low and when they run out, and when a cota reaches 80% and 100%. Everyone is told of a fixo that is due the next day, at 10:00, unless it was confirmed, and of a fatura, unless it was paid. A conferência tells everyone that it has questions, and that it is over. If a question of nheww's still holds up a lançamento, everyone is reminded once, at 10:00 the next
morning.

- **Turn them on** with "Ativar", above the conversa, or later in "Sua conta", under "Notificações". Say
  yes to the phone's question. "As notificações estão ativas neste aparelho." arrives at once: if it
  does not, look at the phone's own settings for nheww.
- **On an iPhone or iPad** they need the app on the Home Screen and iOS 16.4 or later.
- **Turn them off** in the same place, for that device only. Logging out, or disconnecting the device,
  does it too.
- **If the phone says they are blocked**, allow them in its settings (or the browser's) and open the app
  again.

Tapping one opens the conversa at what it is about. They need nothing set up on the server, which
must be able to reach the internet over HTTPS.

## Run it on your computer

You need [uv](https://docs.astral.sh/uv/) and [Node](https://nodejs.org) 26.

```sh
make dev
```

This is dev mode. The app is at <http://localhost:8000>, for the browsers of this computer
(`NHEWW_PORT` chooses another port). Two invented people, Ana and Bruno, are there to log in with:
the terminal and the login page say their password. Ctrl+C stops it.

- **It needs no settings.** For nheww to answer, put a DeepSeek API key
  (<https://platform.deepseek.com>) in `.env`, as `DEEPSEEK_API_KEY`. Without it the app opens and
  people can log in, and it says that nheww is unavailable.
- **Its database is its own**, `data/dev/nheww-dev.db`, whatever the settings say, and is never
  backed up, not even before an upgrade. `make dev-clear` deletes it, after saying what goes and
  asking; `make dev-sql` opens a SQL prompt on it.
- **Only this computer reaches it**, and no setting turns it on: it is a command of its own,
  `nheww dev`. If you also deploy from here, `.env` can be a link to `.env.prod`
  (`ln -s .env.prod .env`): dev mode does not use the server's address.
- **What it cannot show you** is nheww on a phone: installing the app, opening it without internet, notifications and the
  microphone need HTTPS there, so try those on a real phone after deploying. In a browser on this
  computer notifications do work, through that browser's push service, if it is online. HTTPS itself and
  backups are not part of it either.

The tests need no keys, and each makes its own database:

```sh
make test          # every test, over HTTP and in a real browser, which it downloads the first time
make test-docker   # the same without the browser tests, inside Docker, which is all it needs
make flood         # apart from the others: two people go on writing while strangers flood the production setup
```

`make flood` makes its own server on this computer, in containers with no way out, and takes 2 to 3
minutes, of which 40 seconds of flood. It needs [podman](https://podman.io), or a Docker your user
can reach.

How well nheww follows its instructions is tried apart from the tests, on the real model, with 139
short invented conversas (`tests/examples/cases.py`), each with what should come of it. This
needs the key in `.env` and spends credits (US$0.65 for the whole set at the list price, less with what the provider has cached):

```sh
make examples                                          # all of them, once
uv run python -m tests.examples where-is-missing       # one, with what was said
uv run python -m tests.examples --times 3 --against    # three times each, against the last result
```

It says which ones held, and shows the others: what was expected, what happened, and the reply. Each
result is kept in `data/examples/`; `--help` has the rest.

## The database

The database is one SQLite file next to nheww: `/data/nheww.db` in the volume `data` in production,
`data/dev/nheww-dev.db` in dev mode. nheww creates it, with every table, the first time it starts.
There is nothing to install, sign up for or connect to, and no network between nheww and its
data: a message's queries take milliseconds in all.

One nheww per database: a running nheww holds a lock on `nheww.db.lock` next to the file, and a
second one (`nheww init` counts too) refuses to start with "Cannot start:
another nheww is already running on ...". Short visits from other programs are fine while it
runs: `make prod-sql`, `make backup`, a script. Their writes and nheww's wait for each other for
up to 5 seconds; nothing is ever read half-written.

Pictures and documents are in the folder `files` next to the database (`/data/files` in production), for 6 months. The
nightly copies do not have them, neither on the server nor on Google Drive (see "Backups").

## The conferência

An extrato says what really happened in a conta. Send it as the app or the site of the bank gives it (OFX, PDF, CSV, spreadsheet, Word), or a photo or a screenshot of it, and nheww shows a "Conferência de extratos"
with how far it has read, and then the conta, the days and how many movimentos there are. It begins when somebody taps "Pode conferir", or by itself ten minutes after the last file.

- **Send as many as you like**, in one message or one after the other, by either of you, also from Android's share menu or the atalho of an iPhone. They are one conferência until it ends. One that arrives while it asks joins too, and what you
  answered stays.
- **It finds the conta** by its agência and number, or by the bank and what you write ("extrato da minha conta do Banco Lua"). When it can be more than one, it
  asks which, with a button for each. It also asks when it cannot tell whether a file is an extrato.
- **A conta that is not registered** is offered to you: "Cadastrar a conta" opens the form with what the file says, and you confirm it. With "Agora não" that extrato waits, and the others go on.
- **One can be taken out** with its "Descartar", until it is compared.
- **An OFX is the surest**, because nothing in it has to be understood. Of any other file the model says what is what, and the program takes each amount and day from the text itself.
- **What is right already:** a movimento with exactly one lançamento that can be it, by the amount, whether it came in or went out, the conta and
  the day. The bank may enter it up to three days later: then the names must have a word in common, or nheww looks closer, and may ask. That lançamento gets the conta of the extrato, unless it was already
  told. Nothing else of it changes.
- **What is nearly right is corrected:** a lançamento of the same place, up to 10% or R$ 5,00 off (whichever is more), gets the amount of the
  extrato. It gets its day too, unless the bank entered it up to three days later. The description, the categoria and the notes stay. The page
  shows what it was and what it is, and so does the history of the lançamento.
- **What nobody told is added**, tarifas, juros and IOF included, with the categoria that place always has. nheww remembers what the bank calls each one.
- **A fixo that was expected** is confirmed by its movimento, a salary too, with the real amount and day, and its line in the conversa becomes the lançamento. If one of you had confirmed it already, on another day or with an estimate, that
  lançamento is corrected. When the amount or the day leaves a doubt, nheww asks.
- **What the conta yields** in a month is one lançamento, "Rendimento de novembro", less the tax the bank took, on the day of the last yield. Another extrato of that month adds only what was not there. If you change its amount, it stays as you left it.
- **Money you put into a meta**, or took out of it, is recognised by its amount and day when the bank says it was invested or moved between your contas. The meta does not change. Any other investment is a transferência and changes no figure. When there are many of them, the page shows them as one line that opens.
- **Money between your contas** is one transferência, with the conta it left and the one it reached, and is neither spending nor income. nheww finds both sides on the extratos, together or months apart. With one extrato alone it goes by the name that the bank wrote. If the other person has
  several contas, that side stays empty until the extrato of the right one arrives. "Pix pro Bruno, 500" that one of you told as a gasto becomes a transferência, under "Corrigidos". If both of you told it, nheww asks before one goes. A Pix to a relative who has no conta here is not one: nheww asks what it was for.
- **A saque** is a transferência to cash. The gastos you tell as paid in cash are apart from it and stay.
- **What the bank cancelled** by itself, such as a Pix that was refused and came back, is left out.
- **What only you can say** waits under "Por responder": a Pix to a person, an amount too far from the one told, the payment of a fatura, a name that
  may be of one of you or not. These are in no total until somebody answers.
- **It asks you**, one question at a time in the conversa and all of them on its page, in any order. Tap an answer, write it in your own words ("foi a faxina, ela vem toda semana"), or
  fill in the form with "Completar". "Não registrar" leaves it out. Three Pix to the same person are one question, and one of them can be answered alone. The first answer counts. Next month it
  is not asked again.
- **It ends** when nothing is left, when somebody taps "Encerrar", or after three days without an answer. What was left can still be answered on its page.
  What you tell in the conversa meanwhile, or correct, is compared too.
- **It can be undone**, with "Desfazer conferência" on its page, while it is open and for 30 days after it ended. It says first how many lançamentos go back to what they were, how many go away
  and how many stay. What one of you corrected since stays as it is, and the page lists it. So does what another conferência has too. What nheww learned from your answers is forgotten, and the same extrato
  can be sent again. Only a person can do it: asked to, nheww says where the button is.
- **What came from the extrato can still be changed.** The form says so, under the amount and the day.
- **Two notifications**, for both of you: that it has questions, and that it is over. If it still waits on the next morning, the reminder at 10:00 says so once.
- **Nothing is counted twice** when you send the same extrato again, or one that has some of the same days. Two equal purchases on one day stay two.
- **"Contas e cartões" says up to which day** each conta was checked ("Conferida até 30/11"), as far as its extratos go on without a missing day.
- **What it costs:** reading one takes no call as OFX, one or two as a table, and one for every 50 lines otherwise. Comparing takes one run for every 10 movimentos that are not clear by themselves, and seldom a second one. They think for longer than
  the others. The daily limit is looked at before it begins, and a conferência takes nothing of it.
- **The sum** of the movimentos is checked with the balance before and after. Few OFX have the one before, so it is taken from the extrato
  that ends the day before, if you sent it. A sum that is wrong makes nheww read the file again. When it stays wrong, you see what the bank says, what nheww read and the
  difference, and choose "Continuar assim mesmo" or "Descartar". The page also names the lines and pages that were not read.
- **What the extrato does not have** is listed last, when nothing else is left to ask: what one of you told that the bank would have by now. For each one "Excluir", which asks once more and can be brought back until 30 days after the conferência ended, "Manter", or "Era de outra
  conta ou cartão", and it is looked for there at once. "Manter todos" keeps them all in one tap. Without an answer they stay, and no later extrato asks again. nheww takes none out by itself, and does not list what was paid in cash, what is
  on the last three days of an extrato or on an open fatura, or anything when it could not read the whole file.
- Only contas in reais.

**The fatura of a cartão** goes the same way, alone or together with extratos. From then on the bank's is the one that counts:

- **Its total and its days** are the ones on the page of the fatura and in the notification of the day before it is due. The page says that it was checked, or how much still waits for an answer. A fatura that was not sent
  goes on being worked out, and says so.
- **A purchase is on the fatura that the bank put it on**, with the day of the bank, and is of whoever uses that card.
- **Send the open one** whenever you like, and the closed one later: nothing is there twice, and the closed one counts.
- **Paying it** is one transfer, also when it is on the extrato of the conta and on the next fatura. Paid in part, the page says how much is missing. When the extrato has the payment of a fatura that you did not send, nheww asks for it.
- **Juros, multa, IOF and the yearly fee** are spending. A purchase in another currency counts in reais. An estorno is an estorno, and leads to its purchase when there is only one it can be of.
- **Parcelas.** "3/10" on the fatura is the third parcela of the purchase you told, also when the bank calls the shop something else. Of a purchase that nobody told, that parcela and those after it are registered, each in its month, so the coming months already
  count them; an earlier one enters when you send its fatura. The amount on the fatura is the one of that parcela. When a parcela that was expected is not on the closed fatura, nheww asks what happened: it is still to come, it was paid before, or the purchase was cancelled.

## What is kept, and for how long

These are all the rules. "Sua conta" in the app has them in Portuguese.

| What | How long |
|---|---|
| Lançamentos | Forever. One that a person excludes can be restored for 30 days, or for as long as the conferência that asked about it can be undone, and is then erased for good |
| Contas and cartões | Forever, with their numbers, also after somebody removes one: lançamentos go on naming it |
| Movimentos of an extrato that was compared | Forever, also when the conferência was undone: day, amount and the words of the bank, where a CPF and the number of a conta are not whole. The file goes after 6 months, like the others |
| Messages | Forever, until whoever wrote one deletes it |
| Relatórios | The name and the text until somebody removes the relatório. What it said is a message like the others, and stays, as does the line that says what changed in one. A try is not kept |
| Pictures and documents | 6 months from the day they were sent, also as the receipt of a lançamento. Sooner if their message is deleted, or, for a receipt, when its lançamento is erased for good |
| What nheww read in a file | Stays with the message, so the search still finds it, until the message is deleted or the lançamento is erased |
| Audio | Until it is transcribed. Its words are the text of the message |
| Backups on the server and on Google Drive | 30 days. They have the database and no pictures or documents |
| Copies on your computer (`make backup-pull`) | Until you delete them. nheww does not reach them |

The 6 months are of the calendar, on the household's clock: what was sent on 31 August can be opened until the last day
of February. The same file sent again counts from the last time. One that nheww has yet to read, because the
credits ended, waits until it is read. To have a file for longer, open it and save it.

What was deleted or erased is still in the backups made before that, until the last of them goes, and a file is
still in the copies on your computer.

## People

A person exists because someone on the server created their login. Nothing on the web can:

```sh
make prod-login NAME=Ana
```

It asks for the password, which has at least 10 characters. The same command on a login that exists
resets its password, logs out all of that person's devices and turns off their atalho. nheww may be running meanwhile. The
name is the login, however it is capitalized; it is also how nheww and the others refer to that
person, and two people cannot have the same one. (Dev mode makes its own two people.)

Each browser or phone logs in once, and stays logged in until it goes 90 days without use. In
"Sua conta" you log out with "Sair da conta", at the top, see your devices, disconnect one you lost, and change
your password. Logging out is for the device in use only, and needs a connection.

After three wrong passwords in a row each attempt takes longer, and after ten that login is
refused for 15 minutes, from anywhere; an address is refused after thirty. Devices already logged
in are not affected. When many people try passwords at the same moment, a login may be told to try again
in a few seconds.

## Deploy

One small server (2 GB of memory is plenty) runs two containers: nheww, with its database in a
Docker volume on the same machine, and [Caddy](https://caddyserver.com) in front of it, which gets
the HTTPS certificate, renews it, and is all that the internet reaches. It is made to go on working
for whoever is logged in while strangers flood it; docs/SERVER.md says what to do if that is not
enough.

**[docs/SERVER.md](docs/SERVER.md) goes from an empty server to a working address**, one command
at a time, copies on Google Drive included. Deploying needs three lines in `.env.prod` on your computer (`DEEPSEEK_API_KEY`,
`NHEWW_ADDRESS` and `SERVER`) and:

```sh
make deploy
```

This builds the images on the server over SSH, starts them and waits until nheww works. Run it
again after any change to update, or after changing `NHEWW_ADDRESS` to move to another address. If
the new version needs a different database schema, it upgrades the database itself (see
"Upgrades" below). `.env.prod` is never copied to the server or baked into the image.

```sh
make prod-status      # is it up and healthy?
make prod-logs
make prod-sql         # a SQL prompt on the production database
make backup-setup     # once: the recovery key, and the approval of Google Drive
make backup           # copy the database right now, as every night
make backup-pull      # an encrypted copy, made now, with the pictures and documents, in ./backups on your computer
make restore          # put a copy back, from Google Drive or from your computer (FROM=backups)
make prod-stop        # stop everything; the database and the certificates are kept
```

Each of them also takes another server: `make prod-status SERVER=nheww@192.0.2.10`.

### Backups

Every day at 03:00 (household clock) nheww makes two copies of its database, while it works. The lançamentos, the
messages and the text it read in each file are in it:

- **On the server**, in `backups/` next to the database: the database as it is, `nheww-YYYY-MM-DD_HHMM.db`,
  not encrypted. It is for undoing something quickly, and is lost with the server.
- **On your Google Drive**, once `make backup-setup` was done: the same, encrypted before it leaves the server.
  Nothing else goes there.

Both are kept 30 days (`NHEWW_BACKUP_KEEP_DAYS`; "Sua conta" says 30 whatever you set). If a copy fails, or nheww was off that night, it
says so in the conversa, and what to do.

**The pictures and documents people sent are in neither, and are lost with the server.** `make backup-pull`
is the one way to have them somewhere else: it brings the database and the files, encrypted, to the
`backups` folder of your computer. After a restore without them, the app says where each one was that it is
no longer there.

**The recovery key** opens the copies. The server has only the half that encrypts, so whoever takes the
server or gets into the Drive cannot read them. The key is shown once, during `make backup-setup`.
**Whoever loses it loses every copy**: keep it in a password manager or on paper, away from both.

`make restore` puts a copy back, on the same server or an empty one: from Google Drive, or with
`FROM=backups` from your computer, files included. The files that are still on the server stay either way. It checks the copy first, asks before
replacing anything, and keeps what was there aside for 30 days. [docs/SERVER.md](docs/SERVER.md)
sets all of this up, step by step, and says how to open a copy without nheww.

What was deleted or erased is still in the copies made before that (see "What is kept, and for how long").
Restoring one of them brings it back as it was in that copy, but for the pictures and documents whose 6 months are over.

A copy from an earlier version of nheww is upgraded when it is restored. One from a newer version is
refused, and so is one made before nheww began again on a new schema ("Starting from scratch", below). Dev mode makes no copies and never contacts Google.

### Upgrades

When a new version of nheww starts on a database from an earlier one, it upgrades it: it copies
the database into the backup folder (`nheww-YYYY-MM-DD_version-N.db`, N being the version it was
at; kept as long as the daily copies), then runs the migrations that are missing. A start with
nothing to upgrade makes no copy.

- **An upgrade that fails** changes nothing. nheww stops with `Cannot start: The migration ...
  failed`, and the previous version of nheww still runs on the database.
- **Going back to an earlier version** after an upgrade that worked: the earlier version refuses
  the database (`Cannot start: The database is at version ...`). Put back the copy taken before the
  upgrade, as below; what was recorded since is lost.

```sh
make prod-stop
DOCKER_HOST=ssh://nheww@192.0.2.10 docker run --rm -v nheww-prod_data:/data alpine sh -c \
  'cd /data && rm -f nheww.db-wal nheww.db-shm && cp backups/nheww-2026-12-02_version-9.db nheww.db && chown 10001:10001 nheww.db'
make deploy
```

### Starting from scratch

In December 2026 nheww began again on one new schema, and nothing is carried over to it: no lançamentos,
messages, logins, devices or files. A database from before is refused (`Cannot start: An earlier version of nheww
made this database`) and left exactly as it was, and so is a copy of one. Put it aside, and the next start
creates a new one.

- Dev mode: `make dev-clear`, which erases the dev database, then `make dev`.
- Production: [docs/SERVER.md](docs/SERVER.md), "Beginning again with an empty nheww", step by step. It moves the old
  data into a folder of its own on the server and deletes nothing.

`nheww init` creates the database, or upgrades it, without starting nheww.

## What it costs

| | |
|---|---|
| DeepSeek (model, receipt reading, voice) | about US$1–3 a month at ~30 messages a day |
| Server (nheww and its database) | US$0–5 a month |

**A run** is the unit of cost: one time nheww puts the model to work on one thing, which is
a message or a tapped option. In a run the program
builds the context from the database and calls the model; the model either answers or asks
for a tool (record an entry, query the ledger, ask a question), the program carries that out
and calls the model again with the result, and so on until there is an answer (at most
`NHEWW_MAX_STEPS` calls, 10 by default). Each run is one row in the table `runs`. Measured
against the real API: a "valeu" to nheww is a run of one call, about 11,000 input tokens, US$0.0017; an
expense is a run of two calls, about US$0.0035, and less when the provider still has the instructions in its cache. A subject has one run
per message in it: the expense is one run, your answer to its question is another. An expense
that nheww has to ask about before recording (who was paid, what it was for) costs one more
run of one call, the question itself; the more history the ledger has, the less often that
happens.

The model cost is an estimate from DeepSeek's price list and the size of nheww's prompts. Every
message is first read by a small call that decides whether it is for nheww, some 900 tokens,
US$0.00014; a message people write to each other costs that and no more. It is not a run. A document of
more than 50 lines or 6,000 characters (24,000 of an XML or a JSON) costs one more run for every 50 lines or so, a CSV or a
spreadsheet of any length at least one, and a receipt photo or a voice note
one more call, to read or hear it; so does each scanned page of a PDF, up to 10 in one file. Each relatório is a run whenever it comes, and so is each "Testar agora". The notices call no model; neither does the history of who was
paid, which is a database query. `NHEWW_DAILY_RUN_LIMIT` (default 300) is the most runs in one day,
everyone's together; past it nheww says that the daily limit was reached and answers again the
next day. To see real usage:

```sql
SELECT substr(started_at, 1, 7) AS month, count(*) AS runs,
       sum(prompt_tokens) AS input_tokens, sum(completion_tokens) AS output_tokens
FROM runs GROUP BY 1 ORDER BY 1;
```

## Settings

Everything is configured through environment variables; `.env.example` explains the ones a casa may
need, and `src/nheww/config.py` has them all. The ones you may want to change:

| Variable | Default | |
|---|---|---|
| `NHEWW_THREAD_MINUTES` | `10` | how long nheww waits for the answer to a question that holds up no entry (a pending entry waits as long as it takes), and how long a settled subject stays in mind for a follow-up |
| `NHEWW_AGENT_MODEL` | `deepseek-flash` | currently DeepSeek V4.1 Flash; `deepseek-v4-pro` is stronger and about 4x the price |
| `NHEWW_REASONING_EFFORT` | `high` | `low` or `off` is faster and cheaper |
| `NHEWW_CREDIT_RETRY_SECONDS` | `60` | while the model has no credits, how often nheww tries again |
| `NHEWW_LOW_CREDITS` | `1.00` | everyone is warned when less than this is left of the model's credits, in the currency of the DeepSeek account; `0` = never |
| `NHEWW_STT_PROVIDER` | `deepseek` | `openai` + the `NHEWW_STT_*` settings to use Whisper elsewhere |
| `NHEWW_TIMEZONE` | `America/Manaus` | the household's clock: what "hoje" means (counted from when the message was written), the day of each entry, every day and hour the app shows on any device, the hour of the backup. The open apps follow a change after the restart |
| `NHEWW_DATABASE` | `data/nheww.db` (`/data/nheww.db` in Docker) | the database file (dev mode has its own) |
| `NHEWW_HOST`, `NHEWW_PORT` | `127.0.0.1`, `8000` | where the app listens, for HTTP (Docker sets them) |
| `NHEWW_ADDRESS` | none | the address of the app in production, such as `example.duckdns.org`; push services are given it as the contact of who sends |
| `SERVER` | none | the server the `make` commands of production go to, `user@host`; nheww itself never sees it |
| `NHEWW_TRUSTED_PROXIES` | none | the address or network of the proxy with HTTPS in front of nheww, whose word is taken for who the client is (Docker sets it) |
| `NHEWW_BACKUP`, `NHEWW_BACKUP_KEEP_DAYS` | `true`, `30` | the nightly copies, and how many days they are kept |
| `NHEWW_GOOGLE_CLIENT_ID`, `NHEWW_GOOGLE_CLIENT_SECRET` | none | the "Desktop app" client of your Google project, for the copies on Google Drive (docs/SERVER.md, step 8) |

A settings file from an earlier version keeps working: settings that no longer exist are ignored
and can be deleted.

## Code map

```
src/nheww/
  web/           the HTTP interface: guard.py (every request passes it), account.py (login,
                 password, devices), conversa.py (messages and the live feed), files.py (sending and
                 opening files), atalho.py (files shared from an iPhone), form.py, notifications.py, wire.py (what is sent and received), strangers.py
                 (what requests without a login may take), entries.py (the forms of a lançamento),
                 painel.py, remembered.py, one for each part of the Painel, app.py, server.py
  cli.py         the commands            config.py    the settings
  identity.py    logins, passwords, devices, limits on guessing
  dev.py         dev mode: what it refuses, its database, its two people
  conversa.py    the one way nheww writes in the conversa
  files.py       the files people sent: taking them in, keeping, listing and erasing them
  audio.py       what an audio has to be, and how long it is
  apart.py       opening those files, in a process of its own   confine.py  how little one may use
  model_query.py a query the model wrote, in such a process too
  downloading.py, download_file.py   the lançamentos as XLSX, CSV or JSON, made in one as well
  engine.py      the queue (people in parallel, each person in order) -> the first step -> one
                 agent run -> the reply, the entries, the question
  router.py      the first step: is a message for nheww, and which thread does it continue?
  happened.py    the day and hour of an entry, from what is said and what a receipt prints
  formats.py     what a file is, what it is called, and why one is not taken
  perception.py  receipt photo / voice note / document -> text
  pending.py     which pending entry a message may settle
  documents.py   a document too long for one run: its parts, and what is said of it
  tables.py      rows of a table into lines, each cell under its heading; CSV
  extrato.py     an extrato in its one form, whatever file it came in
  ofx.py         an OFX, into that form
  recognising.py  is a file an extrato, and of which conta?
  reading.py     any other file into an extrato, a part at a time, until the sum is right
  linereading.py  the lines of one: what the model says they are, and the check of it
  columns.py     the table of one: what its columns are, and its rows read by them
  printed.py     amounts, days and years as banks print them
  leaving.py     what somebody asked to leave out of one
  one_call.py    a call of one tool, sent back until it is right
  comparing.py   which lançamento a movimento is, or nearly is, and the sum of an extrato: only the rule
  bankwords.py   what the words of a bank say without a model
  sides.py       the two sides of a transferência, and whose name the bank wrote: only the rule
  bankdays.py    working days, with the national holidays
  cancelled.py   what the bank took back itself
  absent.py      what people told and the extrato does not have
  transfers.py   money that only changed place, as one lançamento
  conferencias.py  the conferência of an extrato: its steps, and what each movimento came to
  reconciling.py  what a conferência does to the ledger, and in which order
  undoing.py     takes all of that back. Only a person can
  yields.py      what a conta yields in a month, as one lançamento
  settling.py    what the model is asked about the movimentos, and the check of its answer
  questions.py   what a conferência asks people, and the answers that a tap gives
  answering.py   an answer to it in somebody's own words
  sheets.py      the sheets of an XLSX, an XLS or an ODS, as tables
  word.py        a Word document, DOCX or ODT, into lines: its text and its tables
  unfold.py      XML and JSON into lines, a record to each
  package.py     the outside of an office document: a ZIP with XML in it
  places.py      where a line of a document is: its page, its number in the file (and its sheet), or what
                 it stands in
  agent.py       the model loop          llm.py      DeepSeek client
  tools.py       what the model may do   prompts.py  what the model is told (in English)
  store.py       most of the SQL         db.py       SQLite: types, upgrades, the
                                                     model's queries (the ledger, read-only,
                                                     and nothing else), backups
  notifications.py  who is told of what, and when   push.py  Web Push: encrypting and delivering
  showing.py     which devices have the conversa on their screen
  copies.py      what a copy is: how it is made, and opened with the recovery key
  nightly.py     the copy of every night     drive.py     Google Drive, and its approval
  restore.py     putting a copy back         backup_commands.py  the commands about copies
  health.py      what Docker asks to know whether nheww works
  previstos.py   what the fixos make each month expect   confirming.py  what becomes of it
  money.py       every figure, of the Painel and of nheww's answers     parcelas.py  dividing a purchase
  filing.py      the categorias of a lançamento and of a fixo: a list of each (web/filed.py: as a form sends them)
  search.py      the search of the conversa     categories.py  merging and removing categories
  removing.py    what goes with a category that is removed, and what needs another
  ahead.py       what the coming months have committed and free, and what this one still expects
  asked.py       the amounts and days that somebody said     ending.py  the end of a fixo, which only a person decides
  fixos.py       creating and changing a fixo    cotas.py  the limits by category, and who is told
  contas.py      the accounts at banks           banks.py  the banks, and their names
  cartoes.py     the credit cards, and what is on each fatura     faturas.py  the ones that the bank gave
  paying.py      the payment of a fatura        refunding.py  which purchase an estorno is of
  inparcelas.py  the parcelas on a fatura, and the ones that did not come
  cardfile.py, cardwords.py   how banks write a fatura
  relatorios.py  what is told every day, week or month, and when     telling.py  what each one says
  metas.py       what the casa saves for, and the money put into it and taken out
  exclusion.py   what a person excludes, and what is erased 30 days later
  keeping.py     how long pictures and documents are kept
  deletion.py    a message its writer deletes for everyone     reactions.py  reactions to messages
  credits.py     the warning before the model's credits run out
  scheduler.py   expiry, credit retries, reminders, relatórios
  text.py        amounts, days and entries in words             models.py  what goes between the parts
  migrations/    the database schema, and each change to it since
server/          what docs/SERVER.md installs on the server: firewall, SSH, kernel, updates
Caddyfile        the proxy in front of nheww
web/             the web app: TypeScript and Preact, built by build.mjs into src/nheww/web/static
  worker/        the service worker: opens the app without internet, shows notifications, takes
                 what other apps share
  src/app.tsx    what is open, and the forms over it
  src/chat.ts    the conversa as the device has it; conversa.tsx, messages.tsx and writing.tsx show it
  src/picture.ts reducing a picture           src/attach.tsx  choosing and taking them
  src/recorder.ts the microphone: samples.ts takes the sound, wav.ts makes the file, audio.tsx shows it
  src/menu.tsx   what holding a message opens  src/gestures.ts  telling a hold, a slide and a scroll apart
  src/opening.tsx the forms that a line of the conversa opens
  src/edit.tsx   the form of a lançamento      src/filing.tsx  choosing its categorias
  src/search.tsx  the full list: words and filters      src/download.tsx  "Baixar"
  src/finder.ts, finding.tsx   the search of the conversa
  src/form.tsx   what the forms of the Painel share
  src/account.tsx  "Sua conta": logging out, password, devices, what nheww remembers
  src/painel-page.tsx the Painel (its data: painel.ts), with ahead.tsx, cotas.tsx, fixos.tsx, metas.tsx, contas.tsx, cartoes.tsx, categories.tsx and relatorios.tsx
  src/early.ts   what cannot wait for the app: light or dark, and who is logged in
  src/kept.ts    what a device keeps          src/update.ts  changing to a new version
scripts/         api_types.py writes the web app's types from wire.py; one-ssh/ makes Docker use one
                 connection to the server; flood/ is `make flood`
tests/           unit tests, database tests, a conversa that records, and a fake DeepSeek;
                 most are over HTTP, as a phone would (phones.py), and test_browser*.py and
                 test_installed.py in a browser
  examples/      conversas for the real model, with what should come of each (`make examples`)
```
