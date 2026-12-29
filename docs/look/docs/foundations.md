# Foundations

[Guide](../design-guide.md) · [Component examples](../library.html) · [Token data](tokens.json)

## Identity

Use **nheww** in lowercase. The supplied [light-surface](../logo/nheww-light.svg) and [dark-surface](../logo/nheww-dark.svg) wordmarks are outlined. PNG equivalents have transparent backgrounds. Keep the red period, original proportions and at least one period diameter of breathing room. Do not stretch, rotate or add a decorative backdrop. The desktop rail uses a 116 × 30 px mark area. The phone header uses an approximately 100 px wide mark with a larger hit area. Give the brand link an accessible destination name.

Use portraits to identify people. The supplied image atlas has four fictional adult portraits, positioned by the avatar class. The beach image identifies the shared trip, household and login. Use a 70–75% vertical focal point for compact crops so the people remain visible. Keep text on a separate surface. Both image assets were generated for this prototype.

## Semantic color

| CSS role | Light | Dark | Use |
| --- | --- | --- | --- |
| bg | #faf9f6 | #1c1c1a | Reading surface |
| paper | #ffffff | #282826 | Composer, panels, dialogs |
| side | #f2f1ec | #242422 | Rail, user prompts, tracks |
| ink | #1d1d1b | #f8f6f1 | Primary text, filled buttons |
| on-solid | #ffffff | #1c1c1a | Content on ink |
| muted | #666560 | #bebcb5 | Secondary text, timestamps |
| line | #e4e2dc | #40403c | Decorative separation |
| border | #86847c | #8d8d85 | Field boundaries |
| active | #e5e3db | #393935 | Hover and tracks |
| accent | #e54325 | #ff674a | Brand and assistant icon |
| positive | #166e4b | #8edbb4 | Incoming amount, supported status |
| negative | #ae321b | #ff9b82 | Destructive action, overage, error |
| focus | #245cb4 | #9ac1ff | Focus outline |
| link | #a4321b | #ff9d81 | Emphasized links |
| outgoing | #d9ede0 | #234438 | Authored family messages |
| plot | #fb552d | #ff795a | Spending curve, progress |

Apply only Light and Dark. Read the preference before paint, fall back to Light and update every theme selector in the active view. Preserve hierarchy when switching. Use text, signs and icons alongside color. Keep secondary dividers decorative. Never use pale dividers alone to identify an input. Test foreground and background together, including hover and active states. For small text on color, prefer ink or the semantic link role.

## Type and numbers

Use the included Public Sans variable face, followed by system UI and sans serif. Keep [the font license](../css/OFL.txt) attached. The default weight is 400. Use 530–600 for controls and 650 for section titles. Below are nominal CSS pixels at default text size.

| Role | Size | Line height | Treatment |
| --- | --- | --- | --- |
| Page title | 28–36 | 1.18 | −0.05 em, balance longer titles |
| Conversation title | 23 desktop, 18 phone | 1.18 | Single line with accessible full label |
| Section heading | 18–20 | 1.18 | Strong, left-aligned |
| Key figure | 26–38, up to 50 on chart | 1.16 | Compact tracking, no decorative prefix |
| Reply | 16 desktop, 15 phone | 1.58 | Short paragraphs and explicit scope |
| Control | 13–14 | 1.3 | Sentence case, verb first |
| Metadata | 12–13 | 1.45 | Secondary details only |

Use tabular numerals in amount columns. Keep cents to two places when present. Compact whole-dollar limits can omit both zeros. Right-align comparable numbers. Prevent sign separation and accidental clipping. Expand a row or move its amount below the label before truncating money. Use locale-aware display formatting and never infer currency from a symbol in a multi-currency product.

## Space and finish

Use a 4 px base with 8, 12, 16, 20, 24 and 32 px steps. Keep dense label pairs within 4–8 px. Separate unrelated tasks by 20–32 px. Controls have a 10 px radius, fields 9 px and panels 18 px, reduced to 15 px on phones. Use full rounding for avatars, small options and circular icon controls. Use a 1 px divider in lists. Save stronger shadows for floating surfaces.

Use 20 px line icons on a 24 unit grid with rounded joins and a 1.75 unit stroke. Let icons inherit the text color. Keep category accents local to category icons and bars. Avoid ornamental artwork, background patterns and gradients outside analytical charts. Emoji belong in user messages or the optional picker.

## Motion

Use 160 ms for control feedback and up to 250 ms for value changes. Animate the affected property, preserve the reader’s place and avoid moving adjacent targets. A reduced-motion preference removes transitions and animated scrolling. Do not use a typing animation for an immediate local reply.
