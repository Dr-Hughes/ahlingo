<script lang="ts">
  // Progress ring: a big number in the middle and a short label under it.
  import { percent } from '../lib/util';

  let { value, total, label, size = '8.5rem', color = 'var(--frost)' }: {
    value: number; total: number; label: string; size?: string; color?: string;
  } = $props();

  const C = 2 * Math.PI * 52;
</script>

<svg class="ring" style="width: {size}; height: {size}; --ring: {color}" viewBox="0 0 120 120" role="img" aria-label="{value} of {total} {label}">
  <circle class="ring__bg" cx="60" cy="60" r="52" />
  {#if value > 0}<circle class="ring__fg" cx="60" cy="60" r="52" stroke-dasharray="{(C * percent(value, total)) / 100} {C}" transform="rotate(-90 60 60)" />{/if}
  <text class="ring__n" x="60" y="62">{value}</text>
  <text class="ring__of" x="60" y="80">of {total} {label}</text>
</svg>

<style>
  .ring { flex: none; }
  .ring__bg { fill: none; stroke: var(--soft-2); stroke-width: 11; }
  .ring__fg { fill: none; stroke: var(--ring); stroke-width: 11; stroke-linecap: round; transition: stroke-dasharray .6s ease; }
  .ring__n { font: 800 28px var(--font-ui); fill: var(--ink); text-anchor: middle; }
  .ring__of { font: 700 9.5px var(--font-ui); fill: var(--ink-soft); text-anchor: middle; }
</style>
