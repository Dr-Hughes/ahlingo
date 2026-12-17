<script lang="ts" module>
  // Fluent Emoji (MIT, src/assets/emoji/LICENSE), bundled so icons look the
  // same on every platform and work offline. Shown as <img>, never inlined.
  const files = import.meta.glob('../assets/emoji/*.svg', { eager: true, query: '?url', import: 'default' }) as Record<string, string>;
  const urls: Record<string, string> = Object.fromEntries(
    Object.entries(files).map(([path, url]) => [path.split('/').pop()!.replace(/\.svg$/, ''), url]),
  );

  // Topics are data, so match them on keywords; anything else gets the books icon.
  const TOPIC_ICONS: [RegExp, string][] = [
    [/greet|introduc/i, 't-greetings'], [/question|polite/i, 't-questions'], [/number|time|date/i, 't-numbers'],
    [/colou?r|weather/i, 't-weather'], [/food|drink|restaurant/i, 't-food'], [/shop|money/i, 't-shopping'],
    [/direction|transport/i, 't-directions'], [/health|body/i, 't-health'], [/family|relation/i, 't-family'],
    [/work|school/i, 't-work'], [/hobb|entertain/i, 't-hobbies'], [/techn|communicat/i, 't-technology'],
    [/home|daily/i, 't-home'], [/travel|accommod/i, 't-travel'], [/cultur|custom/i, 't-culture'], [/game/i, 't-games'],
  ];

  export function topicIcon(topic: string): string {
    return TOPIC_ICONS.find(([re]) => re.test(topic))?.[1] ?? 'books';
  }
</script>

<script lang="ts">
  let { name, size = 24, dim = false }: { name: string; size?: number; dim?: boolean } = $props();
</script>

<img class="icon" class:icon--dim={dim} src={urls[name] ?? urls.books} width={size} height={size} alt="" aria-hidden="true" draggable="false" />

<style>
  .icon { display: inline-block; flex: none; vertical-align: middle; user-select: none; }
  .icon--dim { filter: grayscale(.6); opacity: .85; }
</style>
