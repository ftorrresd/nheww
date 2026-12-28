function Drawing() {
  return (
    <>
      <circle class="disc" cx="256" cy="256" r="256" />
      <path class="arch" d="M152 388V124M152 260A104 104 0 0 1 360 260V388" />
      <circle class="coin" cx="256" cy="344" r="44" />
    </>
  );
}

/** The mark alone. */
export function Mark() {
  return (
    <svg class="mark" viewBox="0 0 512 512" aria-hidden="true">
      <Drawing />
    </svg>
  );
}

/** assets/logo/nheww-logo.svg, with its colours from the style sheet so that it follows light and
 * dark. The name next to it is drawn, not typed. */
export function Logo() {
  return (
    <svg class="logo" viewBox="0 0 556 160" aria-hidden="true">
      <clipPath id="x-height">
        <rect x="300" y="-9.5" width="300" height="119" />
      </clipPath>
      <g transform="scale(0.3125)">
        <Drawing />
      </g>
      <g class="name" transform="translate(200 49) scale(0.62)">
        <path d="M0 109.5V-9.5M0 34A34 34 0 0 1 68 34V109.5" />
        <path d="M116 109.5V-58M116 34A34 34 0 0 1 184 34V109.5" />
        <path d="M226 50H302A38 50 0 1 0 293.1 82.1" />
        <path
          clip-path="url(#x-height)"
          d="M325.4-20L359 100L387 34L415 100L443 0L471 100L499 34L527 100L560.6-20"
        />
      </g>
    </svg>
  );
}
