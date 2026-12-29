import type { Person } from "./api-types";
import { Icon } from "./icons";

/** The wordmark, as in assets/logo/nheww-light.svg. Its two colours are the style sheet's, for each mode. */
export const Logo = () => (
  <svg class="logo" viewBox="0 -6 119 31" role="img" aria-label="nheww">
    <path d="M1.8 22L1.8 4.42L7.94 4.42L7.94 6.87Q8.31 6.29 8.91 5.71Q9.52 5.12 10.46 4.73Q11.39 4.34 12.77 4.34Q14.33 4.34 15.72 4.95Q17.14 5.54 18.02 6.87Q18.9 8.18 18.9 10.32L18.9 22L12.7 22L12.7 11.15Q12.7 10.15 12 9.62Q11.3 9.1 10.44 9.1Q9.88 9.1 9.3 9.34Q8.74 9.56 8.36 10Q8.01 10.44 8.01 11.09L8.01 22L1.8 22ZM20.34 22L20.34-3.26L26.53-3.26L26.53 6.94Q26.95 6.39 27.51 5.82Q28.09 5.22 28.99 4.81Q29.89 4.39 31.27 4.39Q32.94 4.39 34.33 5.07Q35.72 5.73 36.56 7.02Q37.41 8.31 37.41 10.2L37.41 22L31.2 22L31.2 11.02Q31.2 10.07 30.49 9.59Q29.77 9.1 28.91 9.1Q28.34 9.1 27.78 9.34Q27.24 9.57 26.88 10.03Q26.54 10.47 26.54 11.12L26.54 22L20.34 22ZM47.34 22.34Q44.64 22.34 42.58 21.23Q40.52 20.13 39.37 18.12Q38.23 16.12 38.23 13.43Q38.23 10.88 39.28 8.76Q40.34 6.63 42.31 5.36Q44.28 4.08 47.07 4.08Q49.89 4.08 51.79 5.25Q53.7 6.43 54.65 8.48Q55.6 10.54 55.6 13.14L55.6 14.64L44.33 14.64Q44.31 15.76 44.67 16.51Q45.05 17.24 45.69 17.61Q46.35 17.97 47.19 17.97Q48.17 17.97 48.95 17.58Q49.74 17.19 50.15 16.12L55.64 16.12Q55.36 18.06 54.11 19.45Q52.85 20.84 51.05 21.59Q49.26 22.34 47.34 22.34M44.3 11.12L49.86 11.12Q49.86 10.36 49.53 9.71Q49.23 9.06 48.6 8.67Q47.99 8.28 47.07 8.28Q46.27 8.28 45.64 8.69Q45.03 9.08 44.65 9.73Q44.3 10.37 44.3 11.12ZM60.98 22L55.1 4.42L60.5 4.42L63.41 13.55L63.45 13.55L66.18 4.42L70.52 4.42L73.22 13.57L73.25 13.57L76.09 4.42L81.65 4.42L75.57 22L71.01 22L68.24 12.94L65.33 22L60.98 22ZM85.99 22L80.11 4.42L85.52 4.42L88.42 13.55L88.46 13.55L91.19 4.42L95.53 4.42L98.23 13.57L98.27 13.57L101.11 4.42L106.67 4.42L100.58 22L96.02 22L93.25 12.94L90.34 22L85.99 22Z" />
    <circle cx="112.39" cy="17.5" r="4.5" />
  </svg>
);

/** What stands beside nheww's name in the conversa. */
export const Star = () => (
  <span class="star" aria-hidden="true">
    <Icon of="conversa" size={28} />
  </span>
);

const TINTS = ["leaf", "plum", "blue", "teal"] as const;

/** The first letter of somebody's name, which is always beside it: a drawing, and no text that is read or copied. */
export const Avatar = ({ of: { id, name } }: { of: Person }) => (
  <span class="avatar" data-tint={TINTS[id % TINTS.length]} data-letter={[...name][0]?.toUpperCase()} aria-hidden="true" />
);
