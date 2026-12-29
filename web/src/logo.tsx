/** The mark, as in assets/logo/nheww-mark.svg. Its size and its colours are the style sheet's. */
export function Mark() {
  return (
    <svg class="mark" viewBox="0 0 512 512" aria-hidden="true">
      <circle class="disc" cx="256" cy="256" r="256" />
      <path class="arch" d="M152 388V124M152 260A104 104 0 0 1 360 260V388" />
      <circle class="coin" cx="256" cy="344" r="44" />
    </svg>
  );
}
