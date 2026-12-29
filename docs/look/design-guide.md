# nheww design and implementation guide

Use this brief to reproduce or extend the family finance assistant. Open nheww.html in a modern browser as the visual reference. It contains the complete working UI, including the font. Preserve the current conversation and all three appearance settings when changing components.

## Visual direction

Use Swiss typography to organize the numbers and Bauhaus geometry to identify the product. Keep the central reading column quiet. Concentrate saturated color in the sidebar artwork, conversation markers, logo dot and assistant symbol. Use flat surfaces, tight alignment and generous gaps between exchanges. Avoid gradients, patterned backgrounds, cartoon mascots, heavy shadows, decorative emoji and oversized headings inside conversations.

## Build in this order

1. Copy the embedded Public Sans font face and its license from the HTML. Define the theme variables below on the page root. Set the page margin to zero and use border-box sizing.
2. Lay out the fixed conversation rail and offset the rest of the page by its exact width. Build the header, main column and footer as one viewport. Make the log the scroll container. Keep the composer in normal flex flow so it never overlaps messages.
3. Build the shared button and icon styles, then implement the composer and the two main views. Use the same composer instance for both views.
4. Wire up chat selection, prompt suggestions, keyboard behavior and appearance persistence. Finish with the responsive checks at the end.

## Color tokens

Use the CSS names in the first column. Assign colors by role so one theme change updates every surface.

| Token | Light | Dim | Dark | Role |
| --- | --- | --- | --- | --- |
| --bg | #fcfbf7 | #c5b8a7 | #20201f | Page |
| --side | #f1efe8 | #b5a795 | #292927 | Rail, user messages, theme track |
| --paper | #ffffff | #d5cabb | #30302e | Composer, menus, selected theme |
| --ink | #191916 | #201c18 | #f7f5ee | Text, primary button fill |
| --dim | #696862 | #3d362e | #c3bfb6 | Secondary text and placeholders |
| --edge | #dcdad2 | #a09180 | #52524d | Borders |
| --active | #e3e0d7 | #a99a87 | #41413d | Selected conversation and hover |
| --red | #e83d20 | #cb391c | #ff6347 | Wordmark dot and assistant symbol |

Light is the fallback. Dim keeps dark ink on warm tan. Dark uses warm charcoal with pale type. Set color-scheme to dark only in Dark. Use a 250 ms background transition. Keep layout, type and dimensions identical across modes.

## Identity and typography

- Use logo/nheww-light.svg on light or dim surfaces and logo/nheww-dark.svg on dark surfaces. Both are outlined and transparent. PNG equivalents are 1904 × 496. Preserve the aspect ratio and allow at least one dot diameter of clear space. Give the image alt text “nheww”.
- To reproduce the live wordmark in HTML, set lowercase nheww in Public Sans at 34 px, weight 850, tracking −2 px. Append a 9 px red circle with a 3 px gap, shifted down 8 px from center.
- Use Public Sans at 16 px with 1.55 line height for messages. Use 700 for amounts, 750 with −0.6 px tracking for the assistant name, 20 px bold with −0.65 px tracking for the conversation title, 14 px at 550 for controls and 13 px for metadata. Use the system sans-serif fallback.
- Copy the inline SVG with class art from the HTML. It uses a 300 × 200 coordinate system, two rows of three equal squares, cobalt #244fba, red #ea4124, yellow #f5bb27 and ink. Scale it uniformly to the rail width and anchor it to the bottom. Keep it decorative and hidden from assistive technology. Dim it to 86% brightness in Dim. Use #10100f for its ink shapes in Dark.

## Desktop geometry

| Element | Specification |
| --- | --- |
| Rail | Fixed left, full height, width clamp(248px, 21vw, 324px), 22 px horizontal padding, 1 px right border |
| Brand and action | 86 px brand row, then 45 px full-width New chat button with plus icon |
| History | 38 px before Conversations, 12 px before the list. Use 44 px rows, 9 px geometric markers, ellipsis for long titles and strong text on the active surface |
| Header | 76 px high, 4% horizontal inset, bottom hairline, title left and three-way theme switch right |
| Main | Center within remaining width. Use min(760px, 92%) and height calc(100dvh - 120px) |
| Footer | 44 px high, centered 12 px muted disclosure that replies are samples |

Use a red circle for Weekend trip, blue square for Grocery budget, yellow triangle for Shared bills and ink semicircle for Monthly budget. Keep text labels and aria-current on the selected chat. The history list scrolls independently. Hide the illustration below 561 px viewport height.

## Conversation and controls

- Open on Weekend trip. Keep the four sample threads and their arithmetic intact. Render messages as text nodes and wrap dollar amounts in assistant responses with strong elements. Preserve line breaks. Never interpolate user input into HTML.
- Right-align user messages at up to 85% width. Use 12 × 17 px padding and 16 px corners except the 3 px bottom-right corner. Leave 25 px above and 18 px below.
- Left-align replies on the page, up to 94% width. Reserve 34 px for a 22 px red circle with a square lower-right corner. Place nheww above the answer with a 4 px gap.
- Put up to three relevant follow-up buttons below the latest answer. Align to the text, wrap with 8 px gaps and use a thin outline, 35 px height and small diagonal arrow. Append a scripted exchange on activation, preserve the draft and hide used suggestions.
- Give the composer a 17 px radius, 1 px border, 14 px padding and a faint shadow. Darken its border on focus. Start with a 58 px textarea and grow to 20dvh. Align attachment and model controls left and emoji, microphone and Send right. Use 20 px line icons with 1.8 px rounded strokes. Send is a 40 px ink circle with an upward arrow.
- New chat clears the log and focuses the composer. Show the heading “Let’s plan your family budget” in 32–49 px type at weight 630 and −0.05em tracking. Offer Budget, Savings, Split bills and Groceries. Each shortcut fills an editable prompt.
- Enter sends, Shift+Enter inserts a line break and IME composition must not trigger a send. Ignore empty submissions without files. Scroll to the newest reply after rendering and after fonts load. Keep earlier messages accessible by scrolling.

## State and accessibility

Use native buttons, a labeled textarea, a polite chat log, a modal history dialog and a dismissible emoji popover. Label icon-only controls. Keep visible focus rings, Escape dismissal, focus return and reduced-motion support. Theme buttons use sun, half-circle and moon icons, aria-pressed and the localStorage key nhewwTheme with values light, dim or dark. Fall back gracefully when storage is unavailable.

This is an offline UI demonstration. Keep chats in memory. The model selector changes its label, attachments show the filename only, and the microphone displays an unavailable notice. The emoji picker inserts at the caret. No AI, voice recording, file upload, account integration or financial service is connected. Keep the sample disclosure visible.

## Responsive acceptance checks

1. Compare at 1440 × 900 and 1024 × 768. Verify the rail stays fixed, the message column is centered in the space beside it and the last action is fully visible.
2. At 850 px and below hide the rail, remove its offset and use a 62 px header with history and compact New chat buttons. Set main height to calc(100dvh - 106px). Open history in a dialog.
3. At 550 px and below use 15 px messages, full-width assistant text with only the name indented, 10 px composer padding and 35 px circular controls. At 370 px and below reduce theme buttons to 30 px and the title to 15 px. Test 390 and 320 px widths for horizontal overflow.
4. Switch through all three modes, reload, and check the saved mode. Try a long chat title, a wrapped message, an empty send, a keyboard submission, an emoji insertion and a follow-up with a draft in progress.
5. Test offline with only the HTML present. If distributing the font separately, retain OFL.txt. Keep the embedded license when exporting a standalone file.
