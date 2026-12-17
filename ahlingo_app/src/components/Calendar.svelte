<script lang="ts">
  // Practice calendar: 7 rows (Monday first), one column per week.
  import type { CalendarCell } from '../lib/activity';

  let { cells, label }: { cells: CalendarCell[]; label: string } = $props();
</script>

<div class="cal" role="img" aria-label={label}>
  {#each cells as c (c.day)}
    <i class="l{c.level}" class:future={c.future} title="{c.day}: {c.n} answered"></i>
  {/each}
</div>
<div class="cal__legend muted"><span>Less</span><i class="l0"></i><i class="l1"></i><i class="l2"></i><i class="l3"></i><i class="l4"></i><span>More</span></div>

<style>
  .cal { display: grid; grid-template-rows: repeat(7, auto); grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); gap: 4px; }
  .cal i, .cal__legend i { display: block; aspect-ratio: 1; border-radius: 4px; background: var(--soft-2); }
  .cal i.future { visibility: hidden; }
  .l1 { background: color-mix(in srgb, var(--frost) 35%, var(--surface)) !important; }
  .l2 { background: color-mix(in srgb, var(--frost) 60%, var(--surface)) !important; }
  .l3 { background: var(--frost) !important; }
  .l4 { background: var(--frost-deep) !important; }
  .cal__legend { display: flex; align-items: center; justify-content: flex-end; gap: 4px; margin-top: .6rem; font-size: .78rem; }
  .cal__legend i { width: .8rem; }
  .cal__legend span { margin: 0 .3rem; }
</style>
