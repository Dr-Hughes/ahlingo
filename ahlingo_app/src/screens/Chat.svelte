<script lang="ts">
  import { api, type ChatDetail, type ChatMessage } from '../lib/api';
  import { router } from '../lib/router.svelte';
  import { session } from '../lib/session.svelte';
  import { streamChat, tutorPrompt } from '../lib/chat';
  import Icon, { topicIcon } from '../components/Icon.svelte';

  const s = session.settings;
  const configured = !!(s.apiUrl && s.model);

  let chats = $state<ChatDetail[]>([]);
  let chatId = $state<number | null>(null);
  let messages = $state<ChatMessage[]>([]);
  let draft = $state('');
  let streaming = $state(false);
  let error = $state<string | null>(null);
  let controller: AbortController | null = null;
  let log: HTMLElement | undefined = $state();
  let listOpen = $state(false);

  // Conversation starters from this level's topics: the ones in progress first.
  let starters = $state<string[]>([]);
  if (configured) api.topicsWithProgress(session.userId, s.language, s.difficulty, null).then(ts => {
    starters = [...ts].sort((a, b) => b.attempted - a.attempted).slice(0, 4).map(t => t.topic);
  });

  async function loadChats() {
    chats = await api.chatList(session.userId);
  }

  async function open(id: number) {
    chatId = id;
    listOpen = false;
    messages = await api.chatMessages(id);
    scroll();
  }

  function newChat() {
    chatId = null;
    messages = [];
    listOpen = false;
  }

  function starter(topic: string) {
    draft = `Can we practise talking about ${topic.toLowerCase()}?`;
    send();
  }

  function scroll() {
    queueMicrotask(() => log?.scrollTo({ top: log.scrollHeight, behavior: 'smooth' }));
  }

  async function send(e?: SubmitEvent) {
    e?.preventDefault();
    const text = draft.trim();
    if (!text || streaming) return;
    error = null;
    draft = '';
    if (chatId === null) {
      chatId = await api.chatCreate(session.userId, s.language, s.difficulty, s.model, text.slice(0, 40));
      await loadChats();
    }
    const id = chatId;
    await api.chatAddMessage(id, 'user', text);
    messages = [...messages, { role: 'user', content: text }, { role: 'assistant', content: '' }];
    scroll();
    streaming = true;
    controller = new AbortController();
    try {
      const history: ChatMessage[] = [{ role: 'system', content: tutorPrompt(s.language, s.difficulty) }, ...messages.slice(0, -1)];
      const reply = await streamChat(s, history, delta => {
        messages[messages.length - 1].content += delta;
        scroll();
      }, controller.signal);
      await api.chatAddMessage(id, 'assistant', reply);
    } catch (err) {
      if (!controller.signal.aborted) error = String(err);
      const partial = messages[messages.length - 1].content;
      if (partial) await api.chatAddMessage(id, 'assistant', partial);
      else messages = messages.slice(0, -1);
    } finally {
      streaming = false;
      controller = null;
    }
  }

  async function remove(id: number) {
    await api.chatDelete(session.userId, id);
    if (chatId === id) newChat();
    await loadChats();
  }

  if (configured) loadChats();
</script>

<header class="page-head">
  <span class="page-head__icon"><Icon name="tutor" size={34} /></span>
  <div class="page-head__text">
    <h1>Tutor</h1>
    <p>Chat in {s.language} at {s.difficulty.toLowerCase()} level.</p>
  </div>
  {#if configured}
    <button class="button chats-toggle" aria-expanded={listOpen} onclick={() => (listOpen = !listOpen)}>Earlier chats{chats.length ? ` (${chats.length})` : ''}</button>
  {/if}
</header>

{#if !configured}
  <section class="panel setup">
    <Icon name="chat" size={44} />
    <div>
      <h2>Connect an AI server first</h2>
      <p class="muted">The tutor needs an OpenAI-compatible server to talk to. Add its address in Settings and you're ready to go.</p>
    </div>
    <button class="button button--primary" onclick={() => router.push({ name: 'settings' })}>Open Settings</button>
  </section>
{:else}
  <div class="layout">
    <aside class="panel chats" class:chats--open={listOpen} aria-label="Chats">
      <button class="button button--primary new" onclick={newChat}>New chat</button>
      {#if chats.length}
        <ul class="list">
          {#each chats as c (c.id)}
            <li class:active={c.id === chatId}>
              <button class="open" onclick={() => open(c.id)}>
                <span class="open__text"><b>{c.chat_name ?? 'Chat'}</b><small class="muted">{c.language}</small></span>
              </button>
              <button class="del" aria-label="Delete chat" title="Delete chat" onclick={() => remove(c.id)}><Icon name="delete" size={18} /></button>
            </li>
          {/each}
        </ul>
      {:else}
        <p class="muted none">Your chats will be kept here.</p>
      {/if}
    </aside>

    <section class="conversation">
      <div class="log" bind:this={log} aria-live="polite">
        {#if !messages.length}
          <div class="hello">
            <Icon name="tutor" size={64} />
            <p>Say hello in {s.language}, or ask something in English if you get stuck. The tutor will try to keep things at {s.difficulty.toLowerCase()} level.</p>
            {#if starters.length}
              <div class="starters">
                {#each starters as topic (topic)}
                  <button class="starter" onclick={() => starter(topic)}><Icon name={topicIcon(topic)} size={20} />{topic}</button>
                {/each}
              </div>
            {/if}
          </div>
        {/if}
        {#each messages as m, i (i)}
          <div class="msg msg--{m.role}">{m.content}{#if streaming && i === messages.length - 1}<span class="cursor">▍</span>{/if}</div>
        {/each}
      </div>
      {#if error}<p class="error">{error}</p>{/if}
      <form onsubmit={send}>
        <input bind:value={draft} placeholder="Write a message…" aria-label="Message" disabled={streaming} />
        {#if streaming}
          <button type="button" class="button" onclick={() => controller?.abort()}>Stop</button>
        {:else}
          <button class="button button--primary" disabled={!draft.trim()}>Send</button>
        {/if}
      </form>
    </section>
  </div>
{/if}

<style>
  .setup { display: flex; align-items: center; gap: 1rem 1.2rem; flex-wrap: wrap; }
  .setup > div { flex: 1; min-width: 14rem; }
  .setup h2 { margin: 0; } .setup p { margin: .2rem 0 0; }
  .chats-toggle { display: none; }

  .layout { display: grid; grid-template-columns: 15rem minmax(0, 1fr); gap: 1.2rem; align-items: start; }
  .chats { display: flex; flex-direction: column; gap: .8rem; padding: .9rem; position: sticky; top: 1rem; max-height: calc(100vh - 10rem); overflow-y: auto; }
  .new { display: flex; align-items: center; justify-content: center; gap: .4rem; }
  .chats .list li { display: flex; align-items: center; border-radius: 12px; }
  .chats .list li.active { background: var(--surface); }
  .chats .list li > .open { flex: 1; min-width: 0; padding: .5rem .6rem; }
  .open__text { display: flex; flex-direction: column; min-width: 0; }
  .open__text b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: .92rem; }
  .open__text small { font-size: .75rem; }
  .chats .list li > .del { width: auto; flex: none; padding: .4rem; opacity: 0; }
  .chats .list li:hover > .del, .chats .list li > .del:focus-visible { opacity: .8; }
  .none { margin: 0; font-size: .85rem; text-align: center; }

  .conversation { display: flex; flex-direction: column; height: calc(100vh - 12rem); min-height: 24rem; border-radius: var(--r-card); background: var(--soft); padding: 1rem; }
  .log { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: .6rem; padding: .2rem .2rem .6rem; }
  .hello { margin: auto; max-width: 28rem; text-align: center; display: flex; flex-direction: column; align-items: center; gap: .6rem; }
  .hello p { margin: 0; color: var(--ink-soft); }
  .starters { display: flex; flex-wrap: wrap; justify-content: center; gap: .5rem; margin-top: .6rem; }
  .starter { display: inline-flex; align-items: center; gap: .45rem; padding: .5rem .85rem; border: 0; border-radius: 999px; background: var(--surface); color: var(--ink); font: inherit; font-size: .88rem; font-weight: 700; cursor: pointer; }
  .starter:hover { background: var(--soft-2); }
  .msg { max-width: 80%; padding: .65rem .95rem; border-radius: 18px; white-space: pre-wrap; line-height: 1.45; }
  .msg--user { align-self: flex-end; background: var(--frost-deep); color: var(--on-accent); border-bottom-right-radius: 6px; }
  .msg--assistant { align-self: flex-start; background: var(--surface); border-bottom-left-radius: 6px; }
  .cursor { opacity: .6; }
  form { display: flex; gap: .5rem; padding-top: .6rem; }
  form input { flex: 1; background: var(--surface); }
  .error { color: var(--stop); font-size: .9rem; }

  @media (max-width: 720px) {
    .chats-toggle { display: inline-flex; }
    .layout { grid-template-columns: minmax(0, 1fr); }
    .chats { display: none; position: static; max-height: none; }
    .chats--open { display: flex; }
    .chats .list li > .del { opacity: .8; }
    .conversation { height: calc(100dvh - 14rem); margin-inline: -.4rem; padding: .7rem; }
    .msg { max-width: 88%; }
  }
</style>
