import { useId } from "preact/hooks";

/** The logo, as in assets/logo/nheww-logo.svg: the mark and the name side by side. Its colours are the style
 * sheet's, for each mode. */
export function Logo() {
  const id = useId();
  return (
    <svg class="logo" viewBox="0 0 556 160" preserveAspectRatio="xMinYMid" role="img" aria-label="nheww">
      <clipPath id={id}>
        <rect x="300" y="-9.5" width="300" height="119" />
      </clipPath>
      <g transform="scale(0.3125)">
        <circle class="disc" cx="256" cy="256" r="256" />
        <path class="arch" d="M152 388V124M152 260A104 104 0 0 1 360 260V388" />
        <circle class="coin" cx="256" cy="344" r="44" />
      </g>
      <g class="name" transform="translate(200 49) scale(0.62)">
        <path d="M0 109.5V-9.5M0 34A34 34 0 0 1 68 34V109.5" />
        <path d="M116 109.5V-58M116 34A34 34 0 0 1 184 34V109.5" />
        <path d="M226 50H302A38 50 0 1 0 293.1 82.1" />
        <path clip-path={`url(#${id})`} d="M325.4-20L359 100L387 34L415 100L443 0L471 100L499 34L527 100L560.6-20" />
      </g>
    </svg>
  );
}

/** What stands for nheww beside its name: a red circle with one corner. */
export const Symbol = () => <span class="symbol" aria-hidden="true" />;

/** The drawing at the foot of the rail and of the login page, from the design guide (docs/look/). */
export function Art() {
  return (
    <svg class="art" aria-hidden="true" viewBox="0 0 300 200">
      <path fill="#244fba" d="M0 0h100v100A100 100 0 0 1 0 0" />
      <circle cx="150" cy="50" r="50" fill="#ea4124" />
      <path fill="currentColor" d="M200 100 300 0v100Z" />
      <path fill="#f5bb27" d="M0 200a100 100 0 0 1 200 0Z" />
      <path fill="currentColor" d="M50 200a50 50 0 0 1 100 0Z" />
      <path fill="#244fba" d="M200 100h100v100H200z" />
      <path
        stroke="#f8f6ef"
        stroke-width="5"
        stroke-linecap="round"
        d="M200 120l20-20m-20 40 40-40m-40 60 60-60m-60 80 80-80m-80 100 100-100m-80 100 80-80m-60 80 60-60m-40 60 40-40m-20 40 20-20"
      />
    </svg>
  );
}
